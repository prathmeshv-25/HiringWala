"""
B6.2.2 Regression Tests — Supabase Storage Deletion Error Handling &
DB Clean Read-Transaction Lifetime Before Gemini HTTP I/O.
"""

import asyncio
import io
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path
import tempfile
import uuid
from fastapi.testclient import TestClient
import httpx
import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.api.resumes import delete_resume_atomic
from app.core.database import Base, get_db
from app.core.security import create_access_token, hash_password
from app.db.models.resume import Resume
from app.db.models.storage_deletion_job import StorageDeletionJob
from app.db.models.user import User
from app.main import app
from app.services.consent import (
    CURRENT_AI_CONSENT_POLICY_VERSION,
    ConsentRequiredError,
    ConsentService,
    ConsentVerificationError,
)
from app.services.llm import llm_service
from app.services.llm.extraction_schemas import ParsedCandidate
from app.services.llm.llm_service import extract_candidate_from_text
from app.services.storage import deletion_worker, storage_service
from app.services.storage.storage_service import (
    StorageDeleteError,
    cleanup_uncommitted_upload,
    delete_from_storage,
)


def _make_user(
    db: Session,
    *,
    email: str,
    role: str = "candidate",
    full_name: str = "B6.2.2 Candidate",
) -> tuple[User, str]:
    user = User(
        email=email,
        full_name=full_name,
        role=role,
        password_hash=hash_password("StrongPass@2026!"),
        is_verified=True,
        is_active=True,
    )
    db.add(user)
    db.flush()
    token = create_access_token(user_id=user.id, role=user.role, email=user.email)
    return user, token


def _make_pdf(text: str) -> bytes:
    return (
        f"%PDF-1.4\n1 0 obj\n<<>>\nendobj\n{text}\ntrailer\n<<>>\nstartxref\n0\n%%EOF\n"
    ).encode("utf-8")


def _configure_supabase(monkeypatch) -> None:
    monkeypatch.setattr(storage_service.settings, "supabase_url", "https://example.supabase.co")
    monkeypatch.setattr(storage_service.settings, "supabase_service_role_key", "sb_secret_test_key_never_log")
    monkeypatch.setattr(storage_service.settings, "supabase_key", None)
    monkeypatch.setattr(storage_service.settings, "supabase_anon_key", None)


class _ScriptedSyncClient:
    """Stub for httpx.Client at the delete_from_storage HTTP boundary."""

    def __init__(self, outcomes: list[httpx.Response | Exception], calls: list[dict]):
        self._outcomes = outcomes
        self._calls = calls

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def delete(self, url: str, headers=None):
        idx = len(self._calls)
        self._calls.append({"url": url, "headers": headers})
        outcome = self._outcomes[idx] if idx < len(self._outcomes) else self._outcomes[-1]
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


class _ScriptedAsyncClient:
    """Stub for httpx.AsyncClient verifying DB tx state right at outbound Gemini HTTP I/O."""

    def __init__(self, outcomes: list[httpx.Response | Exception], calls: list[dict], hook=None):
        self._outcomes = outcomes
        self._calls = calls
        self._hook = hook

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def post(self, url: str, json=None, headers=None):
        idx = len(self._calls)
        entry = {"attempt": idx, "url": url, "json": json, "headers": headers}
        if self._hook is not None:
            self._hook(idx, entry)
        self._calls.append(entry)
        outcome = self._outcomes[idx] if idx < len(self._outcomes) else self._outcomes[-1]
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def _gemini_ok_response(skills: list[str] | None = None) -> httpx.Response:
    body = {
        "candidates": [
            {
                "content": {
                    "parts": [
                        {
                            "text": ParsedCandidate(
                                name="Gemini Verified Candidate",
                                skills=skills or ["Python", "FastAPI"],
                                summary="Structured summary from Gemini.",
                            ).model_dump_json()
                        }
                    ]
                }
            }
        ]
    }
    return httpx.Response(200, json=body)


# ── Objective A: Supabase Storage Deletion Error Handling ──────────────────────


@pytest.mark.parametrize("status_code", [200, 204, 404])
def test_b6_2_2_supabase_delete_2xx_and_404_return_true(monkeypatch, status_code: int):
    """Tests 1 & 2: HTTP 2xx and 404 (idempotent absent object) return True."""
    _configure_supabase(monkeypatch)
    calls: list[dict] = []
    monkeypatch.setattr(
        httpx,
        "Client",
        lambda *a, **kw: _ScriptedSyncClient([httpx.Response(status_code)], calls),
    )

    assert delete_from_storage("supabase", "resumes/cand-1/cv.pdf", bucket="resumes", raise_on_error=True) is True
    assert delete_from_storage("supabase", "resumes/cand-1/cv.pdf", bucket="resumes", raise_on_error=False) is True
    assert len(calls) == 2
    assert calls[0]["url"] == "https://example.supabase.co/storage/v1/object/resumes/cand-1/cv.pdf"


@pytest.mark.parametrize("status_code", [401, 403, 500, 503])
def test_b6_2_2_supabase_delete_non_success_status_raises_or_returns_false(
    monkeypatch, caplog, status_code: int
):
    """Tests 3 & 4: HTTP 401/403/500/503 raises StorageDeleteError when raise_on_error=True
    and returns False with sanitized warning log when raise_on_error=False.
    """
    _configure_supabase(monkeypatch)
    calls: list[dict] = []
    monkeypatch.setattr(
        httpx,
        "Client",
        lambda *a, **kw: _ScriptedSyncClient(
            [httpx.Response(status_code, text=f"upstream body secret_body_{status_code}")],
            calls,
        ),
    )

    with caplog.at_level(logging.WARNING, logger="hiringwala.storage"):
        with pytest.raises(StorageDeleteError, match=str(status_code)):
            delete_from_storage(
                "supabase",
                "resumes/cand-err/cv.pdf",
                bucket="resumes",
                raise_on_error=True,
            )

        res_false = delete_from_storage(
            "supabase",
            "resumes/cand-err/cv.pdf",
            bucket="resumes",
            raise_on_error=False,
        )
        assert res_false is False

    assert f"status {status_code}" in caplog.text
    assert "sb_secret_test_key_never_log" not in caplog.text
    assert f"secret_body_{status_code}" not in caplog.text
    assert "cand-err" not in caplog.text


@pytest.mark.parametrize(
    "exc_factory",
    [
        lambda: httpx.ReadTimeout("Timed out reading from Supabase"),
        lambda: httpx.ConnectError("Connection refused"),
        lambda: RuntimeError("Unexpected client error"),
    ],
)
def test_b6_2_2_supabase_delete_network_and_timeout_errors_never_report_success(
    monkeypatch, caplog, exc_factory
):
    """Test 5: Network errors, timeouts, and unexpected exceptions raise StorageDeleteError
    (raise_on_error=True) or return False (raise_on_error=False) with sanitized logs.
    """
    _configure_supabase(monkeypatch)
    calls: list[dict] = []
    monkeypatch.setattr(
        httpx,
        "Client",
        lambda *a, **kw: _ScriptedSyncClient([exc_factory(), exc_factory()], calls),
    )

    with caplog.at_level(logging.WARNING, logger="hiringwala.storage"):
        with pytest.raises(StorageDeleteError):
            delete_from_storage("supabase", "resumes/cand-net/cv.pdf", bucket="resumes", raise_on_error=True)

        assert delete_from_storage(
            "supabase",
            "resumes/cand-net/cv.pdf",
            bucket="resumes",
            raise_on_error=False,
        ) is False

    assert "Supabase storage deletion error:" in caplog.text
    assert "sb_secret_test_key_never_log" not in caplog.text


def test_b6_2_2_cleanup_uncommitted_upload_records_real_http_failure_without_masking_error(
    client: TestClient, db: Session, monkeypatch, caplog
):
    """Test 6: Using the real delete_from_storage() HTTP boundary (no mock on delete_from_storage),
    Supabase HTTP 500 during aborted upload cleanup logs failure, unlinks local staging,
    leaves prior resumes intact, and preserves the original HTTP 503 error.
    """
    _configure_supabase(monkeypatch)
    cand, tok = _make_user(db, email="cleanup_http500@test.com", role="candidate")
    other, _ = _make_user(db, email="cleanup_other@test.com", role="candidate")

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_dir = Path(tmpdir)
        existing_file = tmp_dir / "existing_cand.pdf"
        other_file = tmp_dir / "existing_other.pdf"
        existing_file.write_bytes(_make_pdf("Existing Cand Resume"))
        other_file.write_bytes(_make_pdf("Existing Other Resume"))

        db.add_all([
            Resume(
                candidate_id=cand.id,
                filename="existing_cand.pdf",
                file_type="pdf",
                file_size=50,
                storage_path=str(existing_file),
                storage_provider="local",
            ),
            Resume(
                candidate_id=other.id,
                filename="existing_other.pdf",
                file_type="pdf",
                file_size=50,
                storage_path=str(other_file),
                storage_provider="local",
            ),
        ])
        db.commit()

        # 1. Direct helper call with real delete_from_storage + HTTP 500 -> returns False, unlinks local staging
        direct_stage = tmp_dir / "direct_stage.pdf"
        direct_stage.write_bytes(_make_pdf("Direct staging"))
        delete_calls: list[dict] = []
        monkeypatch.setattr(
            httpx,
            "Client",
            lambda *a, **kw: _ScriptedSyncClient(
                [httpx.Response(500, text="Supabase delete internal error")],
                delete_calls,
            ),
        )
        with caplog.at_level(logging.WARNING, logger="hiringwala.storage"):
            cleaned_ok = cleanup_uncommitted_upload(
                dest_path=direct_stage,
                storage_provider="supabase",
                storage_path=f"resumes/{cand.id}/direct_stage.pdf",
                storage_bucket="resumes",
            )
        assert cleaned_ok is False
        assert not direct_stage.exists()
        assert len(delete_calls) == 1
        assert "Orphaned upload storage cleanup failed (supabase): StorageDeleteError" in caplog.text

        # 2. Full upload route rollback on ConsentVerificationError (503) with real Supabase upload/delete HTTP boundary
        caplog.clear()
        monkeypatch.setattr(storage_service.settings, "storage_dir", str(tmp_dir))
        monkeypatch.setattr(llm_service.settings, "llm_provider", "gemini")
        monkeypatch.setattr(llm_service.settings, "gemini_api_key", "fake-gemini-key")
        monkeypatch.setattr(
            ConsentService,
            "check_consent_with_reason",
            classmethod(lambda cls, *a, **kw: (False, "verification_failed")),
        )

        # Wrap httpx.Client so POST (upload) succeeds with 200 and DELETE (cleanup) fails with 500
        http_ops: list[tuple[str, str]] = []

        class _UploadOkDelete500Client:
            def __init__(self, *args, **kwargs):
                pass

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return False

            def post(self, url: str, content=None, json=None, headers=None):
                http_ops.append(("POST", url))
                return httpx.Response(200, json={"Key": url})

            def delete(self, url: str, headers=None):
                http_ops.append(("DELETE", url))
                return httpx.Response(500, text="Simulated Supabase 500 on cleanup")

        monkeypatch.setattr(httpx, "Client", _UploadOkDelete500Client)

        res = client.post(
            "/api/resumes/upload",
            headers={"Authorization": f"Bearer {tok}"},
            files={"file": ("abort_cleanup.pdf", io.BytesIO(_make_pdf("Python FastAPI 5 years")), "application/pdf")},
        )
        assert res.status_code == 503
        assert res.json()["error_code"] == "CONSENT_VERIFICATION_FAILED"
        assert [op for op, _ in http_ops] == ["POST", "DELETE"]
        assert str(cand.id) in http_ops[1][1]
        # Staging directory contains no leftover new files; pre-existing files untouched
        resumes_subdir = tmp_dir / "resumes"
        assert list(resumes_subdir.glob("*.pdf")) == []
        assert existing_file.exists()
        assert other_file.exists()
        assert "Orphaned upload storage cleanup failed (supabase): StorageDeleteError" in caplog.text


def test_b6_2_2_failed_supabase_deletion_jobs_remain_retryable_and_complete_on_recovery(
    db: Session, monkeypatch
):
    """Test 7: Using the real delete_from_storage HTTP boundary:
    - delete_resume_atomic marks StorageDeletionJob as 'failed' (retry_count=1, next_retry_at set) on HTTP 500.
    - Background worker claim_and_process_jobs keeps failed jobs retryable on HTTP 503 and completes on HTTP 200.
    """
    _configure_supabase(monkeypatch)
    cand, _ = _make_user(db, email="worker_retry_sb@test.com", role="candidate")
    resume = Resume(
        candidate_id=cand.id,
        filename="sb_cv.pdf",
        file_type="pdf",
        file_size=512,
        storage_provider="supabase",
        storage_path=f"resumes/{cand.id}/sb_cv.pdf",
        storage_bucket="resumes",
    )
    db.add(resume)
    db.commit()

    # 1. Immediate deletion on delete_resume_atomic fails with HTTP 500 -> job_status='failed', retryable
    delete_calls: list[dict] = []
    monkeypatch.setattr(
        httpx,
        "Client",
        lambda *a, **kw: _ScriptedSyncClient([httpx.Response(500, text="Server error")], delete_calls),
    )
    delete_resume_atomic(resume=resume, db=db, raise_on_storage_error=False)

    job = (
        db.query(StorageDeletionJob)
        .filter(StorageDeletionJob.storage_path == f"resumes/{cand.id}/sb_cv.pdf")
        .first()
    )
    assert job is not None
    assert job.job_status == "failed"
    assert job.retry_count == 1
    assert job.next_retry_at is not None
    assert "500" in (job.last_error or "")

    # 2. Worker attempt fails with HTTP 503 -> remains 'failed' (NOT 'completed'), retry_count increments
    job.next_retry_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    db.commit()
    job_id = job.id

    worker_calls: list[dict] = []
    monkeypatch.setattr(
        httpx,
        "Client",
        lambda *a, **kw: _ScriptedSyncClient(
            [httpx.Response(503, text="Service unavailable"), httpx.Response(200)],
            worker_calls,
        ),
    )

    stats1 = deletion_worker.claim_and_process_jobs(db, batch_size=10)
    assert stats1["failed"] >= 1
    job_after_503 = db.query(StorageDeletionJob).filter(StorageDeletionJob.id == job_id).first()
    assert job_after_503.job_status == "failed"
    assert job_after_503.retry_count == 2
    assert job_after_503.next_retry_at is not None
    assert "503" in (job_after_503.last_error or "")

    # 3. Worker retry succeeds when Supabase returns HTTP 200 -> transitions to 'completed'
    job_after_503.next_retry_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    db.commit()

    stats2 = deletion_worker.claim_and_process_jobs(db, batch_size=10)
    assert stats2["succeeded"] >= 1
    job_after_200 = db.query(StorageDeletionJob).filter(StorageDeletionJob.id == job_id).first()
    assert job_after_200.job_status == "completed"
    assert job_after_200.last_error is None


# ── Objective B: Clean Read Transaction Lifetime Before Gemini HTTP I/O ────────


def test_b6_2_2_consent_checked_per_attempt_and_read_tx_ended_before_gemini_http_io(
    monkeypatch,
):
    """Tests 8 & 9: Using real file-backed SQLite DBAPI transactions (no nested savepoint masking),
    verifies:
    - Consent check completes BEFORE Gemini attempt 0, retry attempt 1, and AFTER Gemini response.
    - Each consent check leaves a DB read tx open (`in_transaction() == True`), which is closed
      (`in_transaction() == False`) AFTER the consent check and BEFORE Gemini HTTP I/O on both attempts.
    - Verified both at extract_candidate_from_text() and through POST /api/resumes/upload.
    """
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_dir = Path(tmpdir)
        db_file = tmp_dir / "tx_lifetime.db"
        engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
        Base.metadata.create_all(bind=engine)
        SessionMaker = sessionmaker(autocommit=False, autoflush=False, bind=engine)

        setup_sess = SessionMaker()
        cand, tok = _make_user(setup_sess, email="tx_life@test.com", role="candidate")
        setup_sess.commit()
        ConsentService.grant_consent(setup_sess, cand, policy_version=CURRENT_AI_CONSENT_POLICY_VERSION)
        cand_id = cand.id
        setup_sess.close()

        monkeypatch.setattr(storage_service.settings, "storage_dir", str(tmp_dir))
        monkeypatch.setattr(llm_service.settings, "llm_provider", "gemini")
        monkeypatch.setattr(llm_service.settings, "gemini_api_key", "fake-gemini-key")

        # Wrap check_consent_with_reason to record timeline & assert DB read tx starts cleanly
        events: list[tuple[str, bool]] = []
        orig_check = ConsentService.check_consent_with_reason.__func__

        @classmethod
        def _recording_check(cls, db_arg, *args, **kwargs):
            result = orig_check(cls, db_arg, *args, **kwargs)
            events.append(("consent_check", bool(db_arg.in_transaction())))
            return result

        monkeypatch.setattr(ConsentService, "check_consent_with_reason", _recording_check)

        service_sess = SessionMaker()
        try:
            # Start with an open stale read transaction on service_sess to exercise initial reset too
            _ = service_sess.query(User).filter(User.id == cand_id).first()
            assert service_sess.in_transaction() is True

            http_calls: list[dict] = []

            def _record_http_attempt(idx: int, entry: dict):
                in_tx_during_http = bool(service_sess.in_transaction())
                entry["in_transaction"] = in_tx_during_http
                events.append((f"gemini_http_attempt_{idx}", in_tx_during_http))

            monkeypatch.setattr(
                httpx,
                "AsyncClient",
                lambda *a, **kw: _ScriptedAsyncClient(
                    [httpx.Response(503, text="Retryable failure"), _gemini_ok_response(["TxCleanSkill"])],
                    http_calls,
                    hook=_record_http_attempt,
                ),
            )

            meta: dict = {}
            parsed = asyncio.run(
                extract_candidate_from_text(
                    "Candidate Resume with Python, FastAPI and 6 years of distributed backend experience.",
                    db=service_sess,
                    candidate_id=cand_id,
                    allow_local_fallback=False,
                    max_gemini_attempts=2,
                    extraction_meta=meta,
                )
            )
            assert meta["used_gemini"] is True
            assert "TxCleanSkill" in parsed.skills
            # After check -> tx closed -> before HTTP attempt 0 -> after retry check -> tx closed -> HTTP attempt 1 -> post check -> tx closed
            assert events == [
                ("consent_check", True),
                ("gemini_http_attempt_0", False),
                ("consent_check", True),
                ("gemini_http_attempt_1", False),
                ("consent_check", True),
            ]
            assert service_sess.in_transaction() is False

            # Also test through the actual POST /api/resumes/upload endpoint using a real SessionMaker session
            events.clear()
            route_calls: list[dict] = []
            route_sess = SessionMaker()

            def _override_db():
                try:
                    yield route_sess
                finally:
                    pass

            monkeypatch.setattr(
                httpx,
                "AsyncClient",
                lambda *a, **kw: _ScriptedAsyncClient(
                    [_gemini_ok_response(["EndpointTxSkill"])],
                    route_calls,
                    hook=lambda idx, entry: events.append((f"endpoint_http_{idx}", bool(route_sess.in_transaction()))),
                ),
            )

            app.dependency_overrides[get_db] = _override_db
            try:
                with TestClient(app, base_url="https://testserver", raise_server_exceptions=True) as local_client:
                    r_up = local_client.post(
                        "/api/resumes/upload",
                        headers={"Authorization": f"Bearer {tok}"},
                        files={"file": ("tx_ep.pdf", io.BytesIO(_make_pdf("Python FastAPI SQL 4 years experience")), "application/pdf")},
                    )
                assert r_up.status_code == 201, r_up.text
                assert r_up.json()["data"]["used_gemini"] is True
                # Timeline: pre-call consent_check -> clean tx closed -> HTTP attempt 0 -> post-response consent_check -> locked persistence consent_check
                assert events == [
                    ("consent_check", True),
                    ("endpoint_http_0", False),
                    ("consent_check", True),
                    ("consent_check", True),
                ]
                assert not route_sess.new and not route_sess.dirty and not route_sess.deleted
            finally:
                app.dependency_overrides.clear()
                route_sess.close()

            # Fail closed if commit fails while ending the clean read transaction
            def _broken_commit():
                raise SQLAlchemyError("Simulated commit error closing read tx")

            monkeypatch.setattr(service_sess, "commit", _broken_commit)
            fail_calls: list[dict] = []
            monkeypatch.setattr(
                httpx,
                "AsyncClient",
                lambda *a, **kw: _ScriptedAsyncClient([_gemini_ok_response(["NeverCall"])], fail_calls),
            )
            with pytest.raises(ConsentVerificationError):
                asyncio.run(
                    extract_candidate_from_text(
                        "Candidate Resume with Python, FastAPI and 6 years of backend work.",
                        db=service_sess,
                        candidate_id=cand_id,
                        allow_local_fallback=True,
                    )
                )
            assert fail_calls == []
        finally:
            service_sess.close()
            engine.dispose()


def test_b6_2_2_pending_orm_changes_never_committed_or_discarded_and_fail_closed(monkeypatch):
    """Test 10: Pending ORM changes (`new`, `dirty`, `deleted`) are NEVER committed or rolled back
    by end_clean_read_transaction(), and extract_candidate_from_text() fails closed without calling Gemini.
    """
    with tempfile.TemporaryDirectory() as tmpdir:
        db_file = Path(tmpdir) / "dirty_orm.db"
        engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
        Base.metadata.create_all(bind=engine)
        SessionMaker = sessionmaker(autocommit=False, autoflush=False, bind=engine)

        setup_sess = SessionMaker()
        cand, _ = _make_user(setup_sess, email="dirty_owner@test.com", role="candidate", full_name="Initial Name")
        temp_user, _ = _make_user(setup_sess, email="temp_del@test.com", role="candidate", full_name="To Delete")
        setup_sess.commit()
        ConsentService.grant_consent(setup_sess, cand, policy_version=CURRENT_AI_CONSENT_POLICY_VERSION)
        cand_id = cand.id
        temp_id = temp_user.id
        setup_sess.close()

        monkeypatch.setattr(llm_service.settings, "llm_provider", "gemini")
        monkeypatch.setattr(llm_service.settings, "gemini_api_key", "fake-gemini-key")
        calls: list[dict] = []
        monkeypatch.setattr(
            httpx,
            "AsyncClient",
            lambda *a, **kw: _ScriptedAsyncClient([_gemini_ok_response(["NeverRunDirty"])], calls),
        )

        sess = SessionMaker()
        reader = SessionMaker()
        try:
            # 1. Pending INSERT (db.new)
            pending_insert = User(
                email="uncommitted_new@test.com",
                full_name="Pending Insert",
                role="candidate",
                password_hash=hash_password("StrongPass@2026!"),
                is_verified=True,
                is_active=True,
            )
            sess.add(pending_insert)
            assert pending_insert in sess.new
            assert ConsentService.end_clean_read_transaction(sess) is False
            assert pending_insert in sess.new
            assert reader.query(User).filter(User.email == "uncommitted_new@test.com").first() is None

            with pytest.raises(ConsentVerificationError):
                asyncio.run(
                    extract_candidate_from_text(
                        "Candidate Resume with Python, FastAPI and 6 years of experience.",
                        db=sess,
                        candidate_id=cand_id,
                        allow_local_fallback=True,
                    )
                )
            assert pending_insert in sess.new
            assert calls == []
            sess.rollback()

            # 2. Pending UPDATE (db.dirty)
            loaded = sess.query(User).filter(User.id == cand_id).first()
            loaded.full_name = "Dirty Modified Name"
            assert loaded in sess.dirty
            assert ConsentService.end_clean_read_transaction(sess) is False
            assert loaded in sess.dirty
            assert loaded.full_name == "Dirty Modified Name"
            reader.expire_all()
            assert reader.query(User).filter(User.id == cand_id).first().full_name == "Initial Name"

            with pytest.raises(ConsentVerificationError):
                asyncio.run(
                    extract_candidate_from_text(
                        "Candidate Resume with Python, FastAPI and 6 years of experience.",
                        db=sess,
                        candidate_id=cand_id,
                        allow_local_fallback=True,
                    )
                )
            assert loaded in sess.dirty
            assert calls == []
            sess.rollback()

            # 3. Pending DELETE (db.deleted)
            loaded_del = sess.query(User).filter(User.id == temp_id).first()
            sess.delete(loaded_del)
            assert loaded_del in sess.deleted
            assert ConsentService.end_clean_read_transaction(sess) is False
            assert loaded_del in sess.deleted
            reader.expire_all()
            assert reader.query(User).filter(User.id == temp_id).first() is not None

            with pytest.raises(ConsentVerificationError):
                asyncio.run(
                    extract_candidate_from_text(
                        "Candidate Resume with Python, FastAPI and 6 years of experience.",
                        db=sess,
                        candidate_id=cand_id,
                        allow_local_fallback=True,
                    )
                )
            assert loaded_del in sess.deleted
            assert calls == []
            sess.rollback()
        finally:
            reader.close()
            sess.close()
            engine.dispose()


def test_b6_2_2_local_storage_deletion_preserved(monkeypatch):
    """Preserves existing local-storage deletion behavior (existing file, missing file idempotency,
    and error contract when unlink raises PermissionError).
    """
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_path = Path(tmpdir)
        local_file = tmp_path / "local_resume.pdf"
        local_file.write_bytes(_make_pdf("Local file"))

        assert delete_from_storage("local", str(local_file), raise_on_error=True) is True
        assert not local_file.exists()
        # Idempotent on absent file
        assert delete_from_storage("local", str(local_file), raise_on_error=True) is True

        # Unlink failure follows raise_on_error contract
        protected = tmp_path / "protected_resume.pdf"
        protected.write_bytes(_make_pdf("Protected"))

        def _deny_unlink(self):
            raise PermissionError("Locked by OS")

        monkeypatch.setattr(Path, "unlink", _deny_unlink)
        with pytest.raises(StorageDeleteError, match="Failed to delete local file"):
            delete_from_storage("local", str(protected), raise_on_error=True)
        assert delete_from_storage("local", str(protected), raise_on_error=False) is False

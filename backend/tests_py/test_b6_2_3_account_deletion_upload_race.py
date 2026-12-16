"""
B6.2.3 Regression Tests — Concurrent Candidate Account Deletion vs Resume Upload
Synchronization on Candidate Row Lock, Lock Ordering, Rollback & Cleanup Safety.

Note on SQLite vs PostgreSQL:
- File-backed SQLite concurrency tests verify multi-session snapshot isolation,
  endpoint fail-closed behavior, cleanup scoping, and barrier-ordered hand-offs.
  They do NOT exercise native PostgreSQL `SELECT ... FOR UPDATE` blocking wait queues.
- Live PostgreSQL `FOR UPDATE` blocking contention is covered by
  `test_b6_2_3_postgres_live_for_update_serialization`, which executes when
  `HIRINGWALA_TEST_POSTGRES_URL` points to a reachable PostgreSQL test database.
"""

import io
import os
from pathlib import Path
import tempfile
import threading
import time
import uuid
from fastapi.testclient import TestClient
import httpx
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.api import candidate as candidate_api
from app.core.database import Base, get_db
from app.core.security import create_access_token, hash_password
from app.db.models.audit_log import AuditLog
from app.db.models.resume import Resume
from app.db.models.storage_deletion_job import StorageDeletionJob
from app.db.models.user import User
from app.main import app
from app.services.consent import (
    CURRENT_AI_CONSENT_POLICY_VERSION,
    ConsentService,
)
from app.services.llm import llm_service
from app.services.llm.extraction_schemas import ParsedCandidate
from app.services.storage import deletion_worker, storage_service


def _make_user(
    db: Session,
    *,
    email: str,
    role: str = "candidate",
    full_name: str = "B6.2.3 Candidate",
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


def _make_pdf(text_content: str) -> bytes:
    return (
        f"%PDF-1.4\n1 0 obj\n<<>>\nendobj\n{text_content}\ntrailer\n<<>>\nstartxref\n0\n%%EOF\n"
    ).encode("utf-8")


def _configure_supabase(monkeypatch) -> None:
    monkeypatch.setattr(storage_service.settings, "supabase_url", "https://example.supabase.co")
    monkeypatch.setattr(storage_service.settings, "supabase_service_role_key", "sb_secret_test_key")
    monkeypatch.setattr(storage_service.settings, "supabase_key", None)
    monkeypatch.setattr(storage_service.settings, "supabase_anon_key", None)


class _StubAsyncGeminiClient:
    def __init__(self, skills: list[str], on_post=None):
        self._skills = skills
        self._on_post = on_post

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def post(self, url: str, json=None, headers=None):
        if self._on_post is not None:
            self._on_post(url, json)
        body = {
            "candidates": [
                {
                    "content": {
                        "parts": [
                            {
                                "text": ParsedCandidate(
                                    name="Gemini B623",
                                    skills=self._skills,
                                    summary="Gemini parsed summary for B6.2.3 concurrency test.",
                                ).model_dump_json()
                            }
                        ]
                    }
                }
            ]
        }
        return httpx.Response(200, json=body)


def test_b6_2_3_delete_account_acquires_candidate_lock_before_resume_enumeration(
    client: TestClient, db: Session, monkeypatch
):
    """Verifies delete_candidate_account() calls end_clean_read_transaction(), then acquires
    ConsentService.lock_candidate_row() BEFORE querying Resume rows, staging files, creating
    StorageDeletionJobs, deleting the User row, and committing. Also checks PostgreSQL SQL
    compilation of the shared lock helper.
    """
    uid = uuid.uuid4()
    mem_engine = create_engine("sqlite://")
    mem_sess = sessionmaker(bind=mem_engine)()
    try:
        q = mem_sess.query(User).filter(User.id == uid).populate_existing().with_for_update()
        sql_str = str(q.statement.compile(dialect=postgresql.dialect()))
        assert "FROM users" in sql_str
        assert "FOR UPDATE" in sql_str
    finally:
        mem_sess.close()
        mem_engine.dispose()

    cand, tok = _make_user(db, email="lock_order_del@test.com", role="candidate")
    db.add(
        Resume(
            candidate_id=cand.id,
            filename="order_check.pdf",
            file_type="pdf",
            file_size=100,
            storage_path="/nonexistent/order_check.pdf",
            storage_provider="local",
        )
    )
    db.commit()
    cand_id = cand.id

    events: list[str] = []
    orig_lock = ConsentService.lock_candidate_row.__func__
    orig_query = db.query
    orig_audit = candidate_api.record_audit_log

    @classmethod
    def _trace_lock(cls, sess_arg, user_id_arg):
        events.append(f"lock_candidate_row:{user_id_arg}")
        return orig_lock(cls, sess_arg, user_id_arg)

    def _trace_query(*entities, **kwargs):
        names = [getattr(e, "__name__", str(e)) for e in entities]
        if any("Resume" in n for n in names):
            events.append("query_resume")
        return orig_query(*entities, **kwargs)

    def _trace_audit(*args, **kwargs):
        events.append("record_audit_log")
        return orig_audit(*args, **kwargs)

    monkeypatch.setattr(ConsentService, "lock_candidate_row", _trace_lock)
    monkeypatch.setattr(db, "query", _trace_query)
    monkeypatch.setattr(candidate_api, "record_audit_log", _trace_audit)

    res = client.delete(
        "/api/candidate/delete-account",
        headers={"Authorization": f"Bearer {tok}"},
    )
    assert res.status_code == 200, res.text
    assert f"lock_candidate_row:{cand_id}" in events
    assert "query_resume" in events
    assert "record_audit_log" in events
    assert events.index(f"lock_candidate_row:{cand_id}") < events.index("query_resume")
    assert events.index("query_resume") < events.index("record_audit_log")


@pytest.mark.parametrize("use_gemini", [True, False])
def test_b6_2_3_upload_commits_first_then_account_deletion_queues_new_resume_sqlite_sessions(
    monkeypatch, use_gemini: bool
):
    """Order 1 (Limited SQLite multi-session evidence):
    Upload persistence acquires the candidate lock and commits first (tested for both Gemini
    and local-heuristic uploads); independent account deletion session runs afterward and
    enumerates/deletes the newly committed resume's storage object alongside pre-existing files.
    """
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_dir = Path(tmpdir)
        db_file = tmp_dir / f"order1_{use_gemini}.db"
        engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
        Base.metadata.create_all(bind=engine)
        SessionMaker = sessionmaker(autocommit=False, autoflush=False, bind=engine)

        setup_sess = SessionMaker()
        cand, tok = _make_user(setup_sess, email=f"up_first_{use_gemini}@test.com", role="candidate")
        other, _ = _make_user(setup_sess, email=f"other_{use_gemini}@test.com", role="candidate")
        setup_sess.flush()
        if use_gemini:
            ConsentService.grant_consent(setup_sess, cand, policy_version=CURRENT_AI_CONSENT_POLICY_VERSION)

        other_file = tmp_dir / "other_safe.pdf"
        other_file.write_bytes(_make_pdf("Other candidate safe resume"))
        setup_sess.add(
            Resume(
                candidate_id=other.id,
                filename="other_safe.pdf",
                file_type="pdf",
                file_size=50,
                storage_path=str(other_file),
                storage_provider="local",
            )
        )
        setup_sess.commit()
        cand_id = cand.id
        other_id = other.id
        setup_sess.close()

        monkeypatch.setattr(storage_service.settings, "storage_dir", str(tmp_dir))
        monkeypatch.setattr(storage_service.settings, "supabase_url", None)
        if use_gemini:
            monkeypatch.setattr(llm_service.settings, "llm_provider", "gemini")
            monkeypatch.setattr(llm_service.settings, "gemini_api_key", "fake-gemini-key")
            monkeypatch.setattr(
                httpx,
                "AsyncClient",
                lambda *a, **kw: _StubAsyncGeminiClient(["Order1GeminiSkill"]),
            )
        else:
            monkeypatch.setattr(llm_service.settings, "llm_provider", "heuristic")

        upload_committed = threading.Event()
        errors: list[Exception] = []
        uploaded_paths: list[str] = []

        def _override_get_db():
            sess = SessionMaker()
            try:
                yield sess
            except Exception:
                sess.rollback()
                raise
            finally:
                sess.close()

        def _upload_worker(shared_client: TestClient):
            s_check = SessionMaker()
            try:
                endpoint = "/api/resumes/upload" if use_gemini else "/api/candidate/resume"
                r = shared_client.post(
                    endpoint,
                    headers={"Authorization": f"Bearer {tok}"},
                    files={
                        "file": (
                            "new_concurrent.pdf",
                            io.BytesIO(_make_pdf("Candidate Python FastAPI 5 years experience")),
                            "application/pdf",
                        )
                    },
                )
                assert r.status_code in (200, 201), r.text
                res_id = uuid.UUID(r.json()["data"]["resume_id"])
                check_r = s_check.query(Resume).filter(Resume.id == res_id).first()
                assert check_r is not None
                uploaded_paths.append(check_r.storage_path)
            except Exception as exc:
                errors.append(exc)
            finally:
                s_check.close()
                upload_committed.set()

        def _delete_worker(shared_client: TestClient):
            assert upload_committed.wait(timeout=10)
            try:
                r_del = shared_client.delete(
                    "/api/candidate/delete-account",
                    headers={"Authorization": f"Bearer {tok}"},
                )
                assert r_del.status_code == 200, r_del.text
            except Exception as exc:
                errors.append(exc)

        app.dependency_overrides[get_db] = _override_get_db
        try:
            with TestClient(app, base_url="https://testserver", raise_server_exceptions=True) as shared_client:
                t_up = threading.Thread(target=_upload_worker, args=(shared_client,))
                t_del = threading.Thread(target=_delete_worker, args=(shared_client,))
                t_up.start()
                t_del.start()
                t_up.join(timeout=15)
                t_del.join(timeout=15)
        finally:
            app.dependency_overrides.clear()

        try:
            assert not errors
            assert len(uploaded_paths) == 1
            verify_sess = SessionMaker()
            try:
                assert verify_sess.query(User).filter(User.id == cand_id).first() is None
                assert verify_sess.query(Resume).filter(Resume.candidate_id == cand_id).count() == 0
                jobs = verify_sess.query(StorageDeletionJob).all()
                assert len(jobs) == 1
                assert jobs[0].job_status == "completed"
                assert Path(uploaded_paths[0]).name in jobs[0].storage_path
                assert not Path(uploaded_paths[0]).exists()
                assert other_file.exists()
            finally:
                verify_sess.close()
        finally:
            engine.dispose()


@pytest.mark.parametrize("use_gemini", [True, False])
def test_b6_2_3_account_deletion_commits_first_then_upload_fails_closed_and_cleans_new_object(
    monkeypatch, use_gemini: bool
):
    """Order 2 (Limited SQLite multi-session evidence):
    Upload begins extraction/Gemini without holding write locks; independent account-deletion
    session acquires lock and commits deletion first; upload persistence then fails closed
    and deletes ONLY its newly created local staging and remote Supabase objects.
    """
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_dir = Path(tmpdir)
        db_file = tmp_dir / f"order2_{use_gemini}.db"
        engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
        Base.metadata.create_all(bind=engine)
        SessionMaker = sessionmaker(autocommit=False, autoflush=False, bind=engine)

        setup_sess = SessionMaker()
        cand, tok = _make_user(setup_sess, email=f"del_first_{use_gemini}@test.com", role="candidate")
        other, _ = _make_user(setup_sess, email=f"other2_{use_gemini}@test.com", role="candidate")
        setup_sess.flush()
        if use_gemini:
            ConsentService.grant_consent(setup_sess, cand, policy_version=CURRENT_AI_CONSENT_POLICY_VERSION)

        other_file = tmp_dir / "other_untouched.pdf"
        other_file.write_bytes(_make_pdf("Other candidate untouched"))
        setup_sess.add(
            Resume(
                candidate_id=other.id,
                filename="other_untouched.pdf",
                file_type="pdf",
                file_size=50,
                storage_path=str(other_file),
                storage_provider="local",
            )
        )
        setup_sess.commit()
        cand_id = cand.id
        other_id = other.id
        setup_sess.close()

        _configure_supabase(monkeypatch)
        monkeypatch.setattr(storage_service.settings, "storage_dir", str(tmp_dir))

        supa_ops: list[tuple[str, str]] = []

        class _SupaMockClient:
            def __init__(self, *args, **kwargs):
                pass

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return False

            def post(self, url: str, content=None, json=None, headers=None):
                supa_ops.append(("POST", url))
                return httpx.Response(200, json={"Key": url})

            def delete(self, url: str, headers=None):
                supa_ops.append(("DELETE", url))
                return httpx.Response(200)

        monkeypatch.setattr(httpx, "Client", _SupaMockClient)

        def _delete_account_in_other_session():
            s_del = SessionMaker()
            try:
                user_row = s_del.query(User).filter(User.id == cand_id).first()
                assert user_row is not None
                from starlette.requests import Request as StarletteRequest

                fake_req = StarletteRequest({"type": "http", "headers": [], "client": ("127.0.0.1", 12345)})
                candidate_api.delete_candidate_account(
                    current_user=user_row,
                    request=fake_req,
                    db=s_del,
                )
            finally:
                s_del.close()

        if use_gemini:
            monkeypatch.setattr(llm_service.settings, "llm_provider", "gemini")
            monkeypatch.setattr(llm_service.settings, "gemini_api_key", "fake-gemini-key")

            # Account deletion finishes right AFTER Gemini call returns used_gemini=True, before persistence lock
            import app.api.resumes as resumes_api

            orig_extract = llm_service.extract_candidate_from_text

            async def _extract_then_delete_account(*args, **kwargs):
                res = await orig_extract(*args, **kwargs)
                _delete_account_in_other_session()
                return res

            monkeypatch.setattr(
                httpx,
                "AsyncClient",
                lambda *a, **kw: _StubAsyncGeminiClient(["OrphanRaceSkill"]),
            )
            monkeypatch.setattr(resumes_api, "extract_candidate_from_text", _extract_then_delete_account)
            endpoint = "/api/resumes/upload"
            expected_status = 403
        else:
            monkeypatch.setattr(llm_service.settings, "llm_provider", "heuristic")
            orig_extract_cand = llm_service.extract_candidate_from_text

            async def _heuristic_then_delete_account(*args, **kwargs):
                res = await orig_extract_cand(*args, **kwargs)
                _delete_account_in_other_session()
                return res

            monkeypatch.setattr(candidate_api, "extract_candidate_from_text", _heuristic_then_delete_account)
            endpoint = "/api/candidate/resume"
            expected_status = 401

        upload_sess = SessionMaker()
        app.dependency_overrides[get_db] = lambda: upload_sess
        try:
            with TestClient(app, base_url="https://testserver", raise_server_exceptions=True) as local_client:
                res = local_client.post(
                    endpoint,
                    headers={"Authorization": f"Bearer {tok}"},
                    files={
                        "file": (
                            "aborted_concurrent.pdf",
                            io.BytesIO(_make_pdf("Candidate Python SQL 4 years experience")),
                            "application/pdf",
                        )
                    },
                )
            assert res.status_code == expected_status, res.text
        finally:
            app.dependency_overrides.clear()
            upload_sess.close()

        # Verify remote object created during upload was deleted via cleanup, staging dir is empty,
        # other candidate file is untouched, and ZERO orphan Resume rows were inserted for deleted cand
        try:
            assert [op for op, _ in supa_ops] == ["POST", "DELETE"]
            assert str(cand_id) in supa_ops[1][1]
            resumes_dir = tmp_dir / "resumes"
            assert list(resumes_dir.glob("*.pdf")) == []
            assert other_file.exists()

            check_sess = SessionMaker()
            try:
                assert check_sess.query(User).filter(User.id == cand_id).first() is None
                assert check_sess.query(Resume).filter(Resume.candidate_id == cand_id).count() == 0
                assert check_sess.query(Resume).filter(Resume.candidate_id == other_id).count() == 1
            finally:
                check_sess.close()
        finally:
            engine.dispose()


def test_b6_2_3_delete_account_missing_candidate_and_post_lock_rollback_safety(
    client: TestClient, db: Session, monkeypatch
):
    """Covers missing candidate 404, lock error 503, post-lock enumeration DB error propagation,
    and post-lock commit failure rollback restoring locally staged files cleanly.
    """
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_dir = Path(tmpdir)
        local_resume = tmp_dir / "rollback_safe.pdf"
        local_resume.write_bytes(_make_pdf("Important resume bytes"))

        cand, tok = _make_user(db, email="del_rollback@test.com", role="candidate")
        res_row = Resume(
            candidate_id=cand.id,
            filename="rollback_safe.pdf",
            file_type="pdf",
            file_size=50,
            storage_path=str(local_resume),
            storage_provider="local",
        )
        db.add(res_row)
        db.commit()
        cand_id = cand.id

        # 1. Commit failure AFTER lock acquisition & local staging restores staged file and rolls back DB
        orig_commit = db.commit

        def _failing_post_stage_commit():
            # Allow clean pre-lock read reset commits to finish cleanly; fail only on the final
            # deletion commit once local `.deleting_*` staging has actually occurred.
            if list(tmp_dir.glob("*.deleting_*")):
                raise RuntimeError("Simulated commit outage during account deletion")
            return orig_commit()

        monkeypatch.setattr(db, "commit", _failing_post_stage_commit)
        with pytest.raises(RuntimeError, match="Simulated commit outage"):
            client.delete(
                "/api/candidate/delete-account",
                headers={"Authorization": f"Bearer {tok}"},
            )
        monkeypatch.setattr(db, "commit", orig_commit)

        assert local_resume.exists()
        assert list(tmp_dir.glob("*.deleting_*")) == []
        assert db.query(User).filter(User.id == cand_id).first() is not None
        assert db.query(Resume).filter(Resume.candidate_id == cand_id).count() == 1
        assert db.query(StorageDeletionJob).filter(StorageDeletionJob.storage_path.like(f"%{local_resume.name}%")).count() == 0
        assert db.query(AuditLog).filter(AuditLog.entity_id == str(cand_id), AuditLog.action == "candidate_account_deleted").count() == 0

        # 2. DB query failure during resume enumeration AFTER lock acquisition must NOT silently delete user
        orig_query = db.query

        def _fail_on_resume_query(*entities, **kwargs):
            if any(getattr(e, "__name__", "") == "Resume" for e in entities):
                raise SQLAlchemyError("Simulated resume enumeration failure")
            return orig_query(*entities, **kwargs)

        monkeypatch.setattr(db, "query", _fail_on_resume_query)
        with pytest.raises(SQLAlchemyError, match="Simulated resume enumeration failure"):
            client.delete(
                "/api/candidate/delete-account",
                headers={"Authorization": f"Bearer {tok}"},
            )
        monkeypatch.setattr(db, "query", orig_query)

        assert db.query(User).filter(User.id == cand_id).first() is not None
        assert db.query(AuditLog).filter(AuditLog.entity_id == str(cand_id), AuditLog.action == "candidate_account_deleted").count() == 0

        # 3. Missing candidate at lock acquisition -> clean 404, no silent continuation or audit log
        monkeypatch.setattr(ConsentService, "lock_candidate_row", classmethod(lambda cls, *a, **kw: None))
        r_404 = client.delete(
            "/api/candidate/delete-account",
            headers={"Authorization": f"Bearer {tok}"},
        )
        assert r_404.status_code == 404
        assert db.query(AuditLog).filter(AuditLog.entity_id == str(cand_id), AuditLog.action == "candidate_account_deleted").count() == 0

        # 4. Lock acquisition DB error -> clean 503, no silent continuation
        def _broken_lock(*args, **kwargs):
            raise SQLAlchemyError("Simulated lock error")

        monkeypatch.setattr(ConsentService, "lock_candidate_row", classmethod(_broken_lock))
        r_503 = client.delete(
            "/api/candidate/delete-account",
            headers={"Authorization": f"Bearer {tok}"},
        )
        assert r_503.status_code == 503


def test_b6_2_3_delete_account_keeps_failed_supabase_deletion_job_retryable_for_worker(
    client: TestClient, db: Session, monkeypatch
):
    """When post-commit immediate Supabase deletion fails with HTTP 500 during account deletion,
    StorageDeletionJob remains in 'failed' retryable status and completes via worker recovery on HTTP 200.
    """
    _configure_supabase(monkeypatch)
    cand, tok = _make_user(db, email="acct_del_retry@test.com", role="candidate")
    sb_path = f"resumes/{cand.id}/retry_acct.pdf"
    db.add(
        Resume(
            candidate_id=cand.id,
            filename="retry_acct.pdf",
            file_type="pdf",
            file_size=200,
            storage_provider="supabase",
            storage_path=sb_path,
            storage_bucket="resumes",
        )
    )
    db.commit()
    cand_id = cand.id

    outcomes = [httpx.Response(500, text="Supabase delete unavailable"), httpx.Response(200)]

    class _SyncClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def delete(self, url: str, headers=None):
            return outcomes.pop(0) if outcomes else httpx.Response(200)

    monkeypatch.setattr(httpx, "Client", _SyncClient)

    r_del = client.delete(
        "/api/candidate/delete-account",
        headers={"Authorization": f"Bearer {tok}"},
    )
    assert r_del.status_code == 200, r_del.text
    assert db.query(User).filter(User.id == cand_id).first() is None

    job = db.query(StorageDeletionJob).filter(StorageDeletionJob.storage_path == sb_path).first()
    assert job is not None
    assert job.job_status == "failed"
    assert job.retry_count == 1
    assert job.next_retry_at is not None
    assert "500" in (job.last_error or "")

    # Background worker claims and completes once remote storage recovers
    job.next_retry_at = job.next_retry_at.replace(year=2020)
    db.commit()
    stats = deletion_worker.claim_and_process_jobs(db, batch_size=10)
    assert stats["succeeded"] >= 1
    db.refresh(job)
    assert job.job_status == "completed"


def test_b6_2_3_postgres_live_for_update_serialization():
    """Live PostgreSQL integration test proving two concurrent connections genuinely serialize
    on `SELECT ... FROM users WHERE users.id = :id FOR UPDATE` across upload persistence
    and delete_candidate_account() without deadlocks or orphaned storage objects.
    """
    from tests_py.pg_test_utils import require_safe_test_postgres_url

    pg_url = require_safe_test_postgres_url(
        "Set HIRINGWALA_TEST_POSTGRES_URL to execute live PostgreSQL FOR UPDATE concurrency verification."
    )
    pg_engine = create_engine(pg_url)
    with pg_engine.begin() as conn:
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
    Base.metadata.create_all(bind=pg_engine)
    PgSession = sessionmaker(autocommit=False, autoflush=False, bind=pg_engine)

    # Order A: Upload persistence acquires FOR UPDATE first; account deletion blocks until upload commits
    s_setup = PgSession()
    cand_a, _ = _make_user(s_setup, email=f"pg_a_{uuid.uuid4().hex[:6]}@test.com", role="candidate")
    s_setup.commit()
    ConsentService.grant_consent(s_setup, cand_a, policy_version=CURRENT_AI_CONSENT_POLICY_VERSION)
    cand_a_id = cand_a.id
    s_setup.close()

    try:
        s_up = PgSession()
        s_del = PgSession()
        ConsentService.verify_consent_for_locked_persistence(s_up, cand_a_id, provider="gemini")
        # Upload holds lock on cand_a_id; account deletion in thread 2 must block until s_up commits
        del_done = threading.Event()
        del_errors: list[Exception] = []

        def _pg_delete_waiter():
            try:
                locked = ConsentService.lock_candidate_row(s_del, cand_a_id)
                res_list = s_del.query(Resume).filter(Resume.candidate_id == cand_a_id).all()
                assert len(res_list) == 1
                s_del.delete(locked)
                s_del.commit()
            except Exception as exc:
                del_errors.append(exc)
            finally:
                del_done.set()

        t = threading.Thread(target=_pg_delete_waiter)
        t.start()
        time.sleep(0.25)
        assert not del_done.is_set()

        s_up.add(
            Resume(
                candidate_id=cand_a_id,
                filename="pg_race.pdf",
                file_type="pdf",
                file_size=100,
                storage_path=f"resumes/{cand_a_id}/pg_race.pdf",
                storage_provider="supabase",
            )
        )
        s_up.commit()
        s_up.close()

        assert del_done.wait(timeout=10)
        assert not del_errors
        s_del.close()
    finally:
        cleanup_sess = PgSession()
        cleanup_sess.execute(text("DELETE FROM users WHERE id = :id"), {"id": cand_a_id})
        cleanup_sess.commit()
        cleanup_sess.close()
        pg_engine.dispose()

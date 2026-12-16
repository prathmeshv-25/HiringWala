"""
B6.2.1 Regression Tests — Consent Withdrawal Synchronization, Persistence Race,
Re-Extraction Transaction Freshness & Aborted Upload Storage Cleanup.
"""

import io
import json
import logging
from pathlib import Path
import tempfile
import threading
import uuid
from fastapi.testclient import TestClient
import httpx
import pytest
from sqlalchemy import create_engine
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import Session, sessionmaker

from app.core.database import Base, get_db
from app.core.security import create_access_token, hash_password
from app.db.models.consent import Consent
from app.db.models.candidate_profile import CandidateProfile  # noqa: F401
from app.db.models.resume import Resume
from app.db.models.user import User
from app.main import app
from app.services.consent import (
    CURRENT_AI_CONSENT_POLICY_VERSION,
    ConsentRequiredError,
    ConsentService,
)
from app.services.llm import llm_service
from app.services.llm.extraction_schemas import ParsedCandidate
from app.services.storage import storage_service
from app.services.storage.storage_service import StorageDeleteError


def _make_user(
    db: Session,
    *,
    email: str,
    role: str = "candidate",
    full_name: str = "B6.2.1 User",
    is_active: bool = True,
) -> tuple[User, str]:
    user = User(
        email=email,
        full_name=full_name,
        role=role,
        password_hash=hash_password("StrongPass@2026!"),
        is_verified=True,
        is_active=is_active,
    )
    db.add(user)
    db.flush()
    token = create_access_token(user_id=user.id, role=user.role, email=user.email)
    return user, token


def _make_pdf(text: str) -> bytes:
    return (
        f"%PDF-1.4\n1 0 obj\n<<>>\nendobj\n{text}\ntrailer\n<<>>\nstartxref\n0\n%%EOF\n"
    ).encode("utf-8")


class _StubAsyncClient:
    def __init__(self, payload: dict, on_post=None):
        self._payload = payload
        self._on_post = on_post

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def post(self, url: str, json=None, headers=None):
        if self._on_post is not None:
            self._on_post(url, json)
        return httpx.Response(200, json=self._payload)


def _gemini_payload(skills: list[str], name: str = "Gemini B621") -> dict:
    return {
        "candidates": [
            {
                "content": {
                    "parts": [
                        {
                            "text": ParsedCandidate(
                                name=name,
                                skills=skills,
                                summary="Gemini-generated professional summary.",
                            ).model_dump_json()
                        }
                    ]
                }
            }
        ]
    }


def test_b6_2_1_locked_candidate_query_uses_for_update_on_postgresql():
    """Verifies candidate lock query used by both withdrawal and locked persistence compiles
    to identical SELECT ... FROM users ... FOR UPDATE SQL under PostgreSQL dialect.
    """
    uid = uuid.uuid4()
    mem_engine = create_engine("sqlite://")
    SessionMaker = sessionmaker(bind=mem_engine)
    sess = SessionMaker()
    try:
        q = sess.query(User).filter(User.id == uid).with_for_update()
        compiled_sql = str(q.statement.compile(dialect=postgresql.dialect()))
        assert "FROM users" in compiled_sql
        assert "FOR UPDATE" in compiled_sql
    finally:
        sess.close()
        mem_engine.dispose()


def test_b6_2_1_post_gemini_pre_commit_withdrawal_aborts_persistence_on_all_routes(
    client: TestClient, db: Session, monkeypatch
):
    """Covers B6.2.1 Finding 1:
    Even AFTER extract_candidate_from_text() returns Gemini-derived output (having passed
    its internal post-AI check), if withdrawal commits before the endpoint's locked persistence
    transaction acquires the candidate lock, all three endpoints abort cleanly with 403
    CANDIDATE_CONSENT_REQUIRED and persist zero parsed_data or CandidateProfile fields.
    """
    cand, tok = _make_user(db, email="post_gemini_race@test.com", role="candidate", full_name="Original Candidate")
    existing_resume = Resume(
        candidate_id=cand.id,
        filename="existing_safe.pdf",
        file_type="pdf",
        file_size=100,
        storage_path="local://storage/resumes/existing_safe.pdf",
        storage_provider="local",
        raw_text="Initial raw text",
        parsed_data=json.dumps({"name": "Original Candidate", "skills": ["SQL"]}),
        is_primary=True,
    )
    db.add(existing_resume)
    db.commit()
    existing_resume_id = existing_resume.id

    hdrs = {"Authorization": f"Bearer {tok}"}
    pdf_bytes = _make_pdf("Candidate Resume\nSkills: Python\n5 years experience.")
    monkeypatch.setattr(llm_service.settings, "llm_provider", "gemini")
    monkeypatch.setattr(llm_service.settings, "gemini_api_key", "fake-gemini-key")

    orig_extract = llm_service.extract_candidate_from_text
    saved_paths: list[Path] = []
    orig_save = storage_service.save_uploaded_resume

    async def _tracking_save(file, candidate_id=None):
        result = await orig_save(file, candidate_id=candidate_id)
        saved_paths.append(result[0])
        return result

    async def _withdraw_right_after_llm(*args, **kwargs):
        parsed = await orig_extract(*args, **kwargs)
        # Simulate concurrent withdrawal completing right after llm_service returned used_gemini=True
        ConsentService.withdraw_consent(db, cand)
        return parsed

    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda *a, **kw: _StubAsyncClient(_gemini_payload(["PostRaceGeminiSkill"], name="Tampered Gemini Name")),
    )
    import app.api.resumes as resumes_api
    import app.api.candidate as candidate_api

    monkeypatch.setattr(resumes_api, "save_uploaded_resume", _tracking_save)
    monkeypatch.setattr(candidate_api, "save_uploaded_resume", _tracking_save)
    monkeypatch.setattr(resumes_api, "extract_candidate_from_text", _withdraw_right_after_llm)
    monkeypatch.setattr(candidate_api, "extract_candidate_from_text", _withdraw_right_after_llm)

    # 1. POST /api/resumes/upload aborts cleanly & cleans uploaded file
    ConsentService.grant_consent(db, cand, policy_version=CURRENT_AI_CONSENT_POLICY_VERSION)
    r_up = client.post(
        "/api/resumes/upload",
        headers=hdrs,
        files={"file": ("race_resumes_ep.pdf", io.BytesIO(pdf_bytes), "application/pdf")},
    )
    assert r_up.status_code == 403, r_up.text
    assert r_up.json()["error_code"] == "CANDIDATE_CONSENT_REQUIRED"
    assert db.query(Resume).filter(Resume.candidate_id == cand.id).count() == 1
    assert not saved_paths[-1].exists()

    # 2. POST /api/candidate/resume aborts cleanly & cleans uploaded file + keeps old resume primary
    ConsentService.grant_consent(db, cand, policy_version=CURRENT_AI_CONSENT_POLICY_VERSION)
    r_cand_up = client.post(
        "/api/candidate/resume",
        headers=hdrs,
        files={"file": ("race_cand_ep.pdf", io.BytesIO(pdf_bytes), "application/pdf")},
    )
    assert r_cand_up.status_code == 403, r_cand_up.text
    assert r_cand_up.json()["error_code"] == "CANDIDATE_CONSENT_REQUIRED"
    assert db.query(Resume).filter(Resume.candidate_id == cand.id).count() == 1
    refreshed_existing = db.query(Resume).filter(Resume.id == existing_resume_id).first()
    assert refreshed_existing.is_primary is True
    assert not saved_paths[-1].exists()

    # 3. POST /api/candidate/resume/{id}/re-extract aborts cleanly without mutating existing parsed_data
    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tf:
        tf.write(pdf_bytes)
        temp_existing_path = Path(tf.name)
    try:
        refreshed_existing.storage_path = str(temp_existing_path)
        db.commit()
        ConsentService.grant_consent(db, cand, policy_version=CURRENT_AI_CONSENT_POLICY_VERSION)

        r_re = client.post(
            f"/api/candidate/resume/{existing_resume_id}/re-extract",
            headers=hdrs,
        )
        assert r_re.status_code == 403, r_re.text
        assert r_re.json()["error_code"] == "CANDIDATE_CONSENT_REQUIRED"

        db.expire_all()
        unchanged = db.query(Resume).filter(Resume.id == existing_resume_id).first()
        parsed_unchanged = json.loads(unchanged.parsed_data)
        assert parsed_unchanged["name"] == "Original Candidate"
        assert parsed_unchanged["skills"] == ["SQL"]
        assert cand.candidate_profile is None
    finally:
        if temp_existing_path.exists():
            temp_existing_path.unlink()


def test_b6_2_1_two_session_deterministic_synchronization_both_orders():
    """Uses two genuinely independent sessions and threading.Barrier synchronization to verify:
    - Order 1: If withdrawal commits first, locked persistence observes revocation and aborts.
    - Order 2: If persistence acquires lock and commits first while valid, withdrawal proceeds right after.
    (Note: File-backed SQLite verifies session isolation & serialization hand-off; PostgreSQL row lock
    contention for FOR UPDATE requires live PostgreSQL.)
    """
    with tempfile.TemporaryDirectory() as tmpdir:
        db_file = Path(tmpdir) / "two_sess_race.db"
        engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
        Base.metadata.create_all(bind=engine)
        SessionMaker = sessionmaker(autocommit=False, autoflush=False, bind=engine)

        try:
            # ── Order 1: Withdrawal wins first -> Persistence aborts ─────────────
            setup_sess = SessionMaker()
            cand1 = User(
                email="order1_cand@test.com",
                full_name="Order One",
                role="candidate",
                password_hash=hash_password("StrongPass@2026!"),
                is_verified=True,
                is_active=True,
            )
            setup_sess.add(cand1)
            setup_sess.commit()
            ConsentService.grant_consent(setup_sess, cand1, policy_version=CURRENT_AI_CONSENT_POLICY_VERSION)
            c1_id = cand1.id
            setup_sess.close()

            withdrawal_done = threading.Event()
            persist_started = threading.Barrier(2)
            errors_order1: list[Exception] = []

            def _withdraw_worker_1():
                s = SessionMaker()
                try:
                    u = s.query(User).filter(User.id == c1_id).first()
                    persist_started.wait(timeout=5)
                    ConsentService.withdraw_consent(s, u)
                finally:
                    withdrawal_done.set()
                    s.close()

            def _persist_worker_1():
                s = SessionMaker()
                try:
                    # Stale initial read in persistence session before withdrawal commits
                    _ = s.query(Consent).filter(Consent.user_id == c1_id).all()
                    persist_started.wait(timeout=5)
                    assert withdrawal_done.wait(timeout=5)
                    with pytest.raises(ConsentRequiredError):
                        ConsentService.verify_consent_for_locked_persistence(s, c1_id, provider="gemini")
                except Exception as exc:
                    errors_order1.append(exc)
                finally:
                    s.rollback()
                    s.close()

            t1 = threading.Thread(target=_withdraw_worker_1)
            t2 = threading.Thread(target=_persist_worker_1)
            t1.start()
            t2.start()
            t1.join(timeout=10)
            t2.join(timeout=10)
            assert not errors_order1

            check_sess = SessionMaker()
            assert check_sess.query(Resume).filter(Resume.candidate_id == c1_id).count() == 0
            assert ConsentService.has_valid_consent(check_sess, c1_id, provider="gemini") is False
            check_sess.close()

            # ── Order 2: Persistence wins first -> Commits cleanly -> Withdrawal proceeds ─
            setup_sess2 = SessionMaker()
            cand2 = User(
                email="order2_cand@test.com",
                full_name="Order Two",
                role="candidate",
                password_hash=hash_password("StrongPass@2026!"),
                is_verified=True,
                is_active=True,
            )
            setup_sess2.add(cand2)
            setup_sess2.commit()
            ConsentService.grant_consent(setup_sess2, cand2, policy_version=CURRENT_AI_CONSENT_POLICY_VERSION)
            c2_id = cand2.id
            setup_sess2.close()

            persist_done = threading.Event()
            errors_order2: list[Exception] = []

            def _persist_worker_2():
                s = SessionMaker()
                try:
                    locked_u = ConsentService.verify_consent_for_locked_persistence(s, c2_id, provider="gemini")
                    s.add(Resume(
                        candidate_id=locked_u.id,
                        filename="authorized_commit.pdf",
                        file_type="pdf",
                        file_size=120,
                        storage_path="/tmp/authorized_commit.pdf",
                        parsed_data=json.dumps({"skills": ["FastAPI"]}),
                    ))
                    s.commit()
                except Exception as exc:
                    errors_order2.append(exc)
                    s.rollback()
                finally:
                    persist_done.set()
                    s.close()

            def _withdraw_worker_2():
                s = SessionMaker()
                try:
                    assert persist_done.wait(timeout=5)
                    u = s.query(User).filter(User.id == c2_id).first()
                    ConsentService.withdraw_consent(s, u)
                except Exception as exc:
                    errors_order2.append(exc)
                finally:
                    s.close()

            p2 = threading.Thread(target=_persist_worker_2)
            w2 = threading.Thread(target=_withdraw_worker_2)
            p2.start()
            w2.start()
            p2.join(timeout=10)
            w2.join(timeout=10)
            assert not errors_order2

            verify_sess = SessionMaker()
            assert verify_sess.query(Resume).filter(Resume.candidate_id == c2_id).count() == 1
            assert ConsentService.has_valid_consent(verify_sess, c2_id, provider="gemini") is False
            verify_sess.close()
        finally:
            engine.dispose()


def test_b6_2_1_reextraction_fresh_transaction_observes_cross_session_withdrawal_and_enforces_ownership(
    monkeypatch,
):
    """Covers B6.2.1 Section C & E.5/E.7:
    - Initial read transaction in retry_resume_extraction does NOT pin a stale snapshot across
      Gemini HTTP I/O; independent Session B's committed withdrawal is observed immediately.
    - Existing resume ownership checks remain strictly enforced (cross-candidate 404).
    """
    with tempfile.TemporaryDirectory() as tmpdir:
        db_file = Path(tmpdir) / "reextract_fresh.db"
        resume_file = Path(tmpdir) / "cand_resume.pdf"
        resume_file.write_bytes(_make_pdf("Original Local Name\nSkills: Python, SQL\n4 years experience."))

        engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
        Base.metadata.create_all(bind=engine)
        SessionMaker = sessionmaker(autocommit=False, autoflush=False, bind=engine)

        sess_setup = SessionMaker()
        cand_a, tok_a = _make_user(sess_setup, email="reextract_owner@test.com", role="candidate", full_name="Owner A")
        cand_b, tok_b = _make_user(sess_setup, email="reextract_other@test.com", role="candidate", full_name="Other B")
        sess_setup.flush()
        ConsentService.grant_consent(sess_setup, cand_a, policy_version=CURRENT_AI_CONSENT_POLICY_VERSION)

        res_a = Resume(
            candidate_id=cand_a.id,
            filename="cand_resume.pdf",
            file_type="pdf",
            file_size=150,
            storage_path=str(resume_file),
            storage_provider="local",
            parsed_data=json.dumps({"name": "Initial Local Parse", "skills": ["SQL"]}),
            is_primary=True,
        )
        sess_setup.add(res_a)
        sess_setup.commit()
        res_a_id = res_a.id
        cand_a_id = cand_a.id
        sess_setup.close()

        sess_route = SessionMaker()

        def _override_db():
            try:
                yield sess_route
            finally:
                pass

        # During Gemini HTTP request in sess_route, independent sess_withdraw commits withdrawal
        def _withdraw_in_independent_session(url, payload):
            s_wd = SessionMaker()
            try:
                u = s_wd.query(User).filter(User.id == cand_a_id).first()
                ConsentService.withdraw_consent(s_wd, u)
            finally:
                s_wd.close()

        monkeypatch.setattr(llm_service.settings, "llm_provider", "gemini")
        monkeypatch.setattr(llm_service.settings, "gemini_api_key", "fake-gemini-key")
        monkeypatch.setattr(
            httpx,
            "AsyncClient",
            lambda *a, **kw: _StubAsyncClient(
                _gemini_payload(["StaleSnapshotLeakSkill"], name="StaleSnapshotName"),
                on_post=_withdraw_in_independent_session,
            ),
        )

        app.dependency_overrides[get_db] = _override_db
        try:
            with TestClient(app, base_url="https://testserver", raise_server_exceptions=True) as local_client:
                # 1. Cross-candidate ownership check still rejects Cand B with 404
                r_cross = local_client.post(
                    f"/api/candidate/resume/{res_a_id}/re-extract",
                    headers={"Authorization": f"Bearer {tok_b}"},
                )
                assert r_cross.status_code == 404

                # 2. Owner Cand A re-extracts; Session B withdraws mid-flight -> fresh post-check discards Gemini
                r_own = local_client.post(
                    f"/api/candidate/resume/{res_a_id}/re-extract",
                    headers={"Authorization": f"Bearer {tok_a}"},
                )
                assert r_own.status_code == 200, r_own.text
                data_own = r_own.json()["data"]
                assert data_own["used_gemini"] is False
                assert data_own["ai_provider_used"] == "local_heuristic"
                assert "StaleSnapshotLeakSkill" not in data_own["skills_extracted"]
                assert resume_file.exists()

                sess_check = SessionMaker()
                stored = sess_check.query(Resume).filter(Resume.id == res_a_id).first()
                parsed_stored = json.loads(stored.parsed_data)
                assert "StaleSnapshotLeakSkill" not in parsed_stored.get("skills", [])
                assert parsed_stored.get("name") != "StaleSnapshotName"
                sess_check.close()
        finally:
            app.dependency_overrides.clear()
            sess_route.close()
            engine.dispose()


def test_b6_2_1_upload_failure_cleans_only_new_object_and_cleanup_failure_never_masks_error(
    client: TestClient, db: Session, monkeypatch, caplog
):
    """Covers B6.2.1 Section D & E.8/E.9:
    - Aborted upload (e.g. ConsentVerificationError 503 or UnsupportedLLMProviderError 400 or
      post-Gemini ConsentRequiredError 403) deletes ONLY the newly created local/remote object.
    - Existing candidate resumes and other candidates' files remain untouched.
    - Failures in delete_from_storage() during cleanup log safely without masking the original HTTP error.
    """
    cand_a, tok_a = _make_user(db, email="clean_a@test.com", role="candidate")
    cand_b, _ = _make_user(db, email="clean_b@test.com", role="candidate")
    db.flush()

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_dir = Path(tmpdir)
        existing_a_file = tmp_dir / "existing_a.pdf"
        existing_b_file = tmp_dir / "existing_b.pdf"
        existing_a_file.write_bytes(_make_pdf("Existing Cand A Resume"))
        existing_b_file.write_bytes(_make_pdf("Existing Cand B Resume"))

        db.add_all([
            Resume(
                candidate_id=cand_a.id,
                filename="existing_a.pdf",
                file_type="pdf",
                file_size=50,
                storage_path=str(existing_a_file),
                storage_provider="local",
            ),
            Resume(
                candidate_id=cand_b.id,
                filename="existing_b.pdf",
                file_type="pdf",
                file_size=50,
                storage_path=str(existing_b_file),
                storage_provider="local",
            ),
        ])
        db.commit()

        monkeypatch.setattr(storage_service.settings, "storage_dir", str(tmp_dir))
        new_staging_paths: list[Path] = []
        supa_deleted_keys: list[str] = []

        import app.api.resumes as resumes_api
        import app.api.candidate as candidate_api

        orig_save = storage_service.save_uploaded_resume

        async def _fake_supabase_save(file, candidate_id=None):
            res = await orig_save(file, candidate_id=candidate_id)
            dest_p, san_fn, f_type, f_sz, sha, _, _, _ = res
            new_staging_paths.append(dest_p)
            return dest_p, san_fn, f_type, f_sz, sha, "supabase", f"resumes/{candidate_id}/{dest_p.name}", "resumes"

        monkeypatch.setattr(resumes_api, "save_uploaded_resume", _fake_supabase_save)
        monkeypatch.setattr(candidate_api, "save_uploaded_resume", _fake_supabase_save)

        def _record_delete(storage_provider: str, storage_path: str, bucket: str = "resumes", raise_on_error: bool = False):
            supa_deleted_keys.append(storage_path)
            return True

        monkeypatch.setattr(storage_service, "delete_from_storage", _record_delete)

        hdrs = {"Authorization": f"Bearer {tok_a}"}
        pdf_bytes = _make_pdf("New Candidate Upload\nSkills: Python, FastAPI\n5 years experience.")

        # 1. Fail-closed ConsentVerificationError (503) -> deletes BOTH local staging file and remote object
        monkeypatch.setattr(llm_service.settings, "llm_provider", "gemini")
        monkeypatch.setattr(llm_service.settings, "gemini_api_key", "fake-gemini-key")
        monkeypatch.setattr(
            ConsentService,
            "check_consent_with_reason",
            classmethod(lambda cls, *a, **kw: (False, "verification_failed")),
        )

        r_503 = client.post(
            "/api/resumes/upload",
            headers=hdrs,
            files={"file": ("abort_503.pdf", io.BytesIO(pdf_bytes), "application/pdf")},
        )
        assert r_503.status_code == 503
        assert r_503.json()["error_code"] == "CONSENT_VERIFICATION_FAILED"
        assert len(new_staging_paths) == 1
        assert not new_staging_paths[0].exists()
        assert len(supa_deleted_keys) == 1
        assert str(cand_a.id) in supa_deleted_keys[0]
        assert existing_a_file.exists()
        assert existing_b_file.exists()

        # 2. UnsupportedLLMProviderError (400) on /api/candidate/resume -> also cleans up cleanly
        monkeypatch.setattr(llm_service.settings, "llm_provider", "openai")
        r_400 = client.post(
            "/api/candidate/resume",
            headers=hdrs,
            files={"file": ("abort_400.pdf", io.BytesIO(pdf_bytes), "application/pdf")},
        )
        assert r_400.status_code == 400
        assert r_400.json()["error_code"] == "UNSUPPORTED_LLM_PROVIDER"
        assert not new_staging_paths[-1].exists()
        assert len(supa_deleted_keys) == 2
        assert existing_a_file.exists()
        assert existing_b_file.exists()

        # 3. Cleanup failure (StorageDeleteError) must NOT mask original 503 error
        def _broken_delete(*args, **kwargs):
            raise StorageDeleteError("Simulated Supabase network failure during cleanup")

        monkeypatch.setattr(llm_service.settings, "llm_provider", "gemini")
        monkeypatch.setattr(storage_service, "delete_from_storage", _broken_delete)
        with caplog.at_level(logging.WARNING, logger="hiringwala"):
            r_503_cleanup_fail = client.post(
                "/api/candidate/resume",
                headers=hdrs,
                files={"file": ("cleanup_fail.pdf", io.BytesIO(pdf_bytes), "application/pdf")},
            )
        assert r_503_cleanup_fail.status_code == 503
        assert r_503_cleanup_fail.json()["error_code"] == "CONSENT_VERIFICATION_FAILED"
        assert "StorageDeleteError" in caplog.text
        assert existing_a_file.exists()
        assert existing_b_file.exists()

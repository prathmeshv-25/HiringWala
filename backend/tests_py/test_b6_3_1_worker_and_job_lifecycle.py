"""
B6.3.1 Regression Tests — Embedding Worker Integration, Job Lifecycle Reliability,
Mandatory Embedding Scope, and Concurrent Stale-Job Recovery.

Covers:
- H1: Standalone CLI entrypoint (`scripts/run_embedding_worker.py`), worker loop
  session lifecycle, startup + periodic recovery, claim + processing, graceful shutdown,
  production enqueue hooks (upload, re-extract, consent grant) with deduplication,
  and verification that FastAPI does not launch competing worker loops.
- M1 & M2: Distinction between genuine consent denial (terminal) vs transient
  verification infrastructure failures (`ConsentVerificationError` / `verification_failed`
  -> bounded backoff retries, never leaving claimed jobs stuck in `processing`, and safe
  reporting when DB itself cannot record job state).
- M3: Mandatory explicit target scope on EmbeddingService + pre-lock job transition
  race prevention under `users.id` lock.
- Recovery concurrency: PostgreSQL `SKIP LOCKED` + compare-and-set recovery ensuring
  stale `retry_count` increments once, while preserving cancelled, recent, and terminal jobs.
- Live PostgreSQL `HIRINGWALA_TEST_POSTGRES_URL`-gated concurrency tests for SKIP LOCKED
  claims, concurrent recovery, pre-lock transition race, withdrawal, and deletion.
"""

import asyncio
from datetime import datetime, timedelta, timezone
import io
import json
import logging
import os
from pathlib import Path
import tempfile
import threading
import time
from unittest.mock import AsyncMock, MagicMock, patch
import uuid

from fastapi.testclient import TestClient
from google.genai import types
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import OperationalError, SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.core.database import Base, get_db
from app.core.redis import redis_manager
from app.core.security import create_access_token, hash_password
from app.db.models.consent import Consent
from app.db.models.embedding import EmbeddingJob, ResumeSectionEmbedding
from app.db.models.resume import Resume
from app.db.models.user import User
from app.main import app
from app.services import embedding_pipeline, embedding_worker
from app.services.consent import (
    CURRENT_AI_CONSENT_POLICY_VERSION,
    ConsentRequiredError,
    ConsentService,
    ConsentVerificationError,
)
from app.services.embedding_pipeline import process_job_embeddings, process_resume_embeddings
from app.services.embedding_service import EmbeddingService, EmbeddingServiceError
from app.services.embedding_worker import (
    claim_and_process_embedding_jobs,
    enqueue_resume_embedding_job,
    recover_crashed_embedding_jobs,
    run_embedding_worker_cycle,
    run_embedding_worker_loop,
)
from scripts import run_embedding_worker as cli_worker
from tests_py.conftest import MockRedisClient


_PASS = "StrongPass@2026!"
_DIM = 768


def _make_user(
    db: Session,
    *,
    email: str,
    role: str = "candidate",
    full_name: str = "B6.3.1 User",
    is_active: bool = True,
) -> tuple[User, str]:
    user = User(
        email=email,
        full_name=full_name,
        role=role,
        password_hash=hash_password(_PASS),
        is_verified=True,
        is_active=is_active,
    )
    db.add(user)
    db.flush()
    token = create_access_token(user_id=user.id, role=user.role, email=user.email)
    return user, token


def _make_resume(
    db: Session,
    candidate_id: uuid.UUID,
    *,
    skills: list[str] | None = None,
    filename: str = "b631_cv.pdf",
) -> Resume:
    resume = Resume(
        candidate_id=candidate_id,
        filename=filename,
        file_type="pdf",
        file_size=1024,
        storage_path=f"local://storage/resumes/{uuid.uuid4().hex}_{filename}",
        storage_provider="local",
        extraction_status="completed",
        raw_text="Experienced backend engineer building FastAPI distributed services.",
        parsed_data=json.dumps(
            {
                "name": "PII Candidate Name",
                "email": "pii.hidden@example.com",
                "skills": skills or ["Python", "FastAPI", "PostgreSQL"],
                "degree": "B.Tech Computer Science",
            }
        ),
    )
    db.add(resume)
    db.flush()
    return resume


def _make_pdf(content: str) -> bytes:
    return (
        f"%PDF-1.4\n1 0 obj\n<<>>\nendobj\n{content}\ntrailer\n<<>>\nstartxref\n0\n%%EOF\n"
    ).encode("utf-8")


def _make_mock_genai_client(embed_fn):
    client = MagicMock()
    aio_models = MagicMock()
    aio_models.embed_content = AsyncMock(side_effect=embed_fn)
    client.aio.models = aio_models
    return client


def _embed_response(vec: list[float]) -> types.EmbedContentResponse:
    return types.EmbedContentResponse(
        embeddings=[types.ContentEmbedding(values=vec)]
    )


def test_b6_3_1_worker_loop_cli_session_lifecycle_recovery_and_compose_isolation(monkeypatch):
    """Verifies H1 worker architecture:
    - Real CLI `--once` entrypoint connects Redis, creates/closes DB sessions, runs
      recovery, claims eligible pending jobs, generates embeddings, and exits cleanly.
    - Worker loop invokes recovery at startup and periodically without excessive scans,
      isolates cycle exceptions without crashing, and shuts down cleanly via stop_event.
    - Compose topology defines dedicated `embedding_worker` without exposing ports or
      running a polling worker inside FastAPI replicas.
    """
    with tempfile.TemporaryDirectory() as tmpdir:
        db_file = Path(tmpdir) / "b631_worker.db"
        engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
        Base.metadata.create_all(bind=engine)
        SessionMaker = sessionmaker(autocommit=False, autoflush=False, expire_on_commit=False, bind=engine)

        s_init = SessionMaker()
        cand, _ = _make_user(s_init, email="cli_cand@test.com", role="candidate")
        cand_stale, _ = _make_user(s_init, email="cli_stale@test.com", role="candidate")
        res = _make_resume(s_init, cand.id)
        res_stale = _make_resume(s_init, cand_stale.id, filename="stale.pdf")
        s_init.commit()
        ConsentService.grant_consent(s_init, cand, policy_version=CURRENT_AI_CONSENT_POLICY_VERSION)
        ConsentService.grant_consent(s_init, cand_stale, policy_version=CURRENT_AI_CONSENT_POLICY_VERSION)
        job_pending = enqueue_resume_embedding_job(s_init, res.id)
        stale_job = EmbeddingJob(
            target_type="resume",
            target_id=res_stale.id,
            job_status="processing",
            retry_count=0,
            max_retries=3,
            updated_at=datetime.now(timezone.utc) - timedelta(minutes=20),
        )
        s_init.add(stale_job)
        s_init.commit()
        res_id, stale_job_id = res.id, stale_job.id
        job_id = job_pending.id
        s_init.close()

        closed_sessions: list[bool] = []

        class _TrackedSession:
            def __init__(self, inner: Session):
                self._inner = inner

            def __getattr__(self, name: str):
                return getattr(self._inner, name)

            def close(self):
                closed_sessions.append(True)
                self._inner.close()

        def _tracked_factory():
            return _TrackedSession(SessionMaker())

        gemini_calls = 0

        async def _ok_embed(*, model, contents, config):
            nonlocal gemini_calls
            gemini_calls += 1
            return _embed_response([0.12] * _DIM)

        stub_svc = EmbeddingService(client=_make_mock_genai_client(_ok_embed))

        monkeypatch.setattr(cli_worker, "SessionLocal", _tracked_factory)
        mock_redis = MockRedisClient()
        monkeypatch.setattr(redis_manager, "connect", AsyncMock(return_value=mock_redis))
        monkeypatch.setattr(redis_manager, "close", AsyncMock(return_value=None))

        try:
            with patch.object(embedding_pipeline, "embedding_service", stub_svc):
                exit_code = cli_worker.main(["--once", "--batch-size", "5", "--interval", "1"])
            assert exit_code == 0
            assert gemini_calls == 2
            assert len(closed_sessions) == 1
            redis_manager.connect.assert_awaited_once()
            redis_manager.close.assert_awaited_once()

            s_chk = SessionMaker()
            job_after = s_chk.query(EmbeddingJob).filter(EmbeddingJob.id == job_id).first()
            stale_after = s_chk.query(EmbeddingJob).filter(EmbeddingJob.id == stale_job_id).first()
            assert job_after.job_status == "completed"
            assert stale_after.job_status == "failed" and stale_after.retry_count == 1
            assert s_chk.query(ResumeSectionEmbedding).filter(ResumeSectionEmbedding.resume_id == res_id).count() == 2
            s_chk.close()

            # Verify periodic recovery scheduling, exception isolation, and graceful shutdown
            recovery_flags: list[bool] = []
            cycle_count = 0

            async def _exercise_loop():
                stop_ev = asyncio.Event()

                async def _mock_cycle(session_factory=None, *, recover_stale=True, **kwargs):
                    nonlocal cycle_count
                    cycle_count += 1
                    recovery_flags.append(bool(recover_stale))
                    if cycle_count >= 2:
                        stop_ev.set()
                    return {"claimed": 0, "succeeded": 0, "cancelled": 0, "failed": 0, "recovered": 0}

                with patch.object(embedding_worker, "run_embedding_worker_cycle", side_effect=_mock_cycle):
                    summaries = await run_embedding_worker_loop(
                        interval_seconds=0.05,
                        recovery_interval_seconds=60.0,
                        stop_event=stop_ev,
                        manage_redis=False,
                    )
                return summaries

            summaries = asyncio.run(_exercise_loop())
            assert len(summaries) == 2
            assert recovery_flags == [True, False]

            # Exception inside session_factory still closes DB session & returns sanitized error cycle
            failing_close_called = []

            class _BoomSession:
                def query(self, *a, **kw):
                    raise OperationalError("SELECT 1", {}, Exception("db down"))

                def rollback(self):
                    pass

                def close(self):
                    failing_close_called.append(True)

            with patch.object(
                embedding_worker,
                "claim_and_process_embedding_jobs",
                AsyncMock(side_effect=RuntimeError("boom")),
            ):
                err_stats = asyncio.run(run_embedding_worker_cycle(session_factory=_BoomSession))
            assert err_stats["failed"] == 1
            assert failing_close_called == [True]
        finally:
            engine.dispose()

    # Structural verification: FastAPI main.py does not embed polling loop; compose defines worker cleanly
    repo_root = Path(__file__).resolve().parents[2]
    main_src = (repo_root / "backend" / "app" / "main.py").read_text(encoding="utf-8")
    assert "run_embedding_worker_loop" not in main_src
    assert "claim_and_process_embedding_jobs" not in main_src

    dev_compose = (repo_root / "docker-compose.yml").read_text(encoding="utf-8")
    prod_compose = (repo_root / "docker-compose.prod.yml").read_text(encoding="utf-8")
    for compose_text in (dev_compose, prod_compose):
        assert "embedding_worker:" in compose_text
        assert "scripts/run_embedding_worker.py" in compose_text


def test_b6_3_1_production_enqueue_integration_and_deduplication(client: TestClient, db: Session, monkeypatch):
    """Verifies Section 2.3:
    - Unconsented uploads work locally without creating EmbeddingJobs.
    - Consented upload & re-extraction atomically enqueue a durable pending EmbeddingJob.
    - Consent grant (`POST /api/candidate/consent`) enqueues existing unembedded resumes cleanly.
    - Duplicate enqueue requests reuse pending/processing jobs without creating duplicates or
      downgrading an active 'processing' job back to 'pending'.
    """
    cand_unconsented, tok_no = _make_user(db, email="enq_none@test.com", role="candidate")
    cand_later, tok_later = _make_user(db, email="enq_later@test.com", role="candidate")
    cand_ok, tok_ok = _make_user(db, email="enq_ok@test.com", role="candidate")
    db.flush()
    ConsentService.grant_consent(db, cand_ok, policy_version=CURRENT_AI_CONSENT_POLICY_VERSION)
    db.commit()

    with tempfile.TemporaryDirectory() as tmpdir:
        import app.services.storage.storage_service as storage_service

        monkeypatch.setattr(storage_service.settings, "storage_dir", tmpdir)
        pdf_bytes = _make_pdf("Skills: Python, FastAPI, Docker, PostgreSQL.\nExperience: 5 years backend.")

        # 1. Unconsented uploads succeed locally and create ZERO EmbeddingJobs
        r_no_1 = client.post(
            "/api/resumes/upload",
            headers={"Authorization": f"Bearer {tok_no}"},
            files={"file": ("no_consent.pdf", io.BytesIO(pdf_bytes), "application/pdf")},
        )
        assert r_no_1.status_code == 201, r_no_1.text
        r_no_id = uuid.UUID(r_no_1.json()["data"]["resume_id"])
        assert db.query(EmbeddingJob).filter(EmbeddingJob.target_id == r_no_id).count() == 0

        # 2. Upload first without consent -> later grant consent -> automatically queues job cleanly
        r_later_up = client.post(
            "/api/candidate/resume",
            headers={"Authorization": f"Bearer {tok_later}"},
            files={"file": ("later_consent.pdf", io.BytesIO(pdf_bytes), "application/pdf")},
        )
        assert r_later_up.status_code == 200, r_later_up.text
        r_later_id = uuid.UUID(r_later_up.json()["data"]["resume_id"])
        assert db.query(EmbeddingJob).filter(EmbeddingJob.target_id == r_later_id).count() == 0

        grant_resp = client.post(
            "/api/candidate/consent",
            headers={"Authorization": f"Bearer {tok_later}"},
            json={"consentType": "third_party_ai_processing", "agreed": True, "policyVersion": CURRENT_AI_CONSENT_POLICY_VERSION},
        )
        assert grant_resp.status_code == 200, grant_resp.text
        later_jobs = db.query(EmbeddingJob).filter(EmbeddingJob.target_id == r_later_id).all()
        assert len(later_jobs) == 1
        assert later_jobs[0].job_status == "pending"

        # Repeated enqueue & re-extract while pending must NOT create duplicate jobs
        enqueue_resume_embedding_job(db, r_later_id)
        re_resp = client.post(
            f"/api/candidate/resume/{r_later_id}/re-extract",
            headers={"Authorization": f"Bearer {tok_later}"},
        )
        assert re_resp.status_code == 200, re_resp.text
        assert db.query(EmbeddingJob).filter(EmbeddingJob.target_id == r_later_id).count() == 1

        # In-flight 'processing' job must NEVER be reset back to 'pending' on duplicate enqueue
        j_row = db.query(EmbeddingJob).filter(EmbeddingJob.target_id == r_later_id).first()
        j_row.job_status = "processing"
        db.commit()
        returned_active = enqueue_resume_embedding_job(db, r_later_id)
        assert returned_active.id == j_row.id
        assert returned_active.job_status == "processing"
        assert db.query(EmbeddingJob).filter(EmbeddingJob.target_id == r_later_id).count() == 1

        # 3. Consented upload atomically commits pending EmbeddingJob in same transaction
        r_ok_up = client.post(
            "/api/resumes/upload",
            headers={"Authorization": f"Bearer {tok_ok}"},
            files={"file": ("consented.pdf", io.BytesIO(pdf_bytes), "application/pdf")},
        )
        assert r_ok_up.status_code == 201, r_ok_up.text
        r_ok_id = uuid.UUID(r_ok_up.json()["data"]["resume_id"])
        ok_jobs = db.query(EmbeddingJob).filter(EmbeddingJob.target_id == r_ok_id).all()
        assert len(ok_jobs) == 1
        assert ok_jobs[0].job_status == "pending"


def test_b6_3_1_m1_m2_verification_outage_retryable_vs_genuine_denial_terminal(caplog):
    """Covers M1 & M2 strictly using real file-backed SQLite DBAPI sessions:
    - Claimed 'processing' job hitting pre-Gemini ConsentVerificationError does NOT stay
      stuck in 'processing'; transitions to retryable 'failed' with bounded backoff.
    - Generic exception + 'verification_failed' preserves retryability instead of falsely
      treating DB outage as consent denial.
    - Recovery receiving 'verification_failed' preserves retryability, while genuine denials
      (absent, withdrawn, v1.0, v2.0, inactive/deleted candidate) remain immediately terminal.
    - If DB cannot even persist retryable failure state, reports job_state_persisted=False
      without crashing worker or leaking PII.
    """
    with tempfile.TemporaryDirectory() as tmpdir:
        db_file = Path(tmpdir) / "b631_m1m2.db"
        engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
        Base.metadata.create_all(bind=engine)
        SessionMaker = sessionmaker(autocommit=False, autoflush=False, expire_on_commit=False, bind=engine)
        db = SessionMaker()
        try:
            cand_infra, _ = _make_user(db, email="infra_retry@test.com", role="candidate", full_name="Secret Infra User")
            cand_wd, _ = _make_user(db, email="denial_wd@test.com", role="candidate")
            cand_v1, _ = _make_user(db, email="denial_v1@test.com", role="candidate")
            cand_v2, _ = _make_user(db, email="denial_v2@test.com", role="candidate")
            cand_inact, _ = _make_user(db, email="denial_inact@test.com", role="candidate", is_active=False)
            cand_none, _ = _make_user(db, email="denial_none@test.com", role="candidate")

            ConsentService.grant_consent(db, cand_infra, policy_version=CURRENT_AI_CONSENT_POLICY_VERSION)
            ConsentService.grant_consent(db, cand_wd, policy_version=CURRENT_AI_CONSENT_POLICY_VERSION)
            ConsentService.withdraw_consent(db, cand_wd)
            db.add_all([
                Consent(user_id=cand_v1.id, consent_type="ai_screening", agreed=True, policy_version="1.0", provider_scope="gemini"),
                Consent(user_id=cand_v2.id, consent_type="third_party_ai_processing", agreed=True, policy_version="2.0", provider_scope="gemini"),
                Consent(user_id=cand_inact.id, consent_type="third_party_ai_processing", agreed=True, policy_version=CURRENT_AI_CONSENT_POLICY_VERSION, provider_scope="gemini"),
            ])

            res_infra = _make_resume(db, cand_infra.id, filename="infra.pdf")
            res_wd = _make_resume(db, cand_wd.id, filename="wd.pdf")
            res_v1 = _make_resume(db, cand_v1.id, filename="v1.pdf")
            res_v2 = _make_resume(db, cand_v2.id, filename="v2.pdf")
            res_inact = _make_resume(db, cand_inact.id, filename="inact.pdf")
            res_none = _make_resume(db, cand_none.id, filename="none.pdf")
            db.commit()

            gemini_calls = 0

            async def _embed(*, model, contents, config):
                nonlocal gemini_calls
                gemini_calls += 1
                return _embed_response([0.2] * _DIM)

            stub_svc = EmbeddingService(client=_make_mock_genai_client(_embed))

            # 1. Pre-Gemini ConsentVerificationError on claimed worker job transitions out of 'processing'
            #    with bounded backoff and zero Gemini calls (M1)
            job_infra = enqueue_resume_embedding_job(db, res_infra.id)

            with patch.object(embedding_pipeline, "embedding_service", stub_svc):
                with patch.object(
                    ConsentService,
                    "verify_consent_for_locked_persistence",
                    side_effect=ConsentVerificationError("Simulated consent DB blip"),
                ):
                    s_outage = asyncio.run(claim_and_process_embedding_jobs(db, batch_size=10))
            assert s_outage["failed"] == 1
            assert gemini_calls == 0

            db.refresh(job_infra)
            assert job_infra.job_status == "failed"
            assert job_infra.retry_count == 0
            assert job_infra.infra_retry_count == 1
            assert job_infra.next_retry_at is not None

            # Now DB recovers -> due retry succeeds cleanly without consuming Gemini provider retries
            job_infra.next_retry_at = datetime.now(timezone.utc) - timedelta(seconds=5)
            db.commit()
            with patch.object(embedding_pipeline, "embedding_service", stub_svc):
                s_recover = asyncio.run(claim_and_process_embedding_jobs(db, batch_size=10))
            assert s_recover["succeeded"] == 1
            assert gemini_calls == 2
            db.refresh(job_infra)
            assert job_infra.job_status == "completed"

            # 2. Generic failure + 'verification_failed' during exception classification
            #    routes to infra_retry_count instead of consuming Gemini provider retry_count (B6.3.2-A)
            job_infra.job_status = "pending"
            job_infra.retry_count = 0
            job_infra.infra_retry_count = 0
            job_infra.last_failure_kind = None
            job_infra.next_retry_at = datetime.now(timezone.utc) - timedelta(seconds=1)
            db.commit()

            with patch.object(
                embedding_pipeline.embedding_service,
                "generate_embeddings",
                AsyncMock(side_effect=EmbeddingServiceError("Simulated transient failure")),
            ):
                with patch.object(
                    ConsentService,
                    "check_consent_with_reason",
                    return_value=(False, "verification_failed"),
                ):
                    s_m2 = asyncio.run(claim_and_process_embedding_jobs(db, batch_size=10))
            assert s_m2["failed"] == 1
            db.refresh(job_infra)
            assert job_infra.job_status == "failed"
            assert job_infra.retry_count == 0
            assert job_infra.infra_retry_count == 1
            assert job_infra.next_retry_at is not None

            # 3. Recovery receiving 'verification_failed' schedules retry; genuine denials terminate
            stale_ts = datetime.now(timezone.utc) - timedelta(minutes=15)
            job_infra.job_status = "processing"
            job_infra.retry_count = 1
            job_infra.updated_at = stale_ts

            denial_jobs = []
            for bad_res in (res_wd, res_v1, res_v2, res_inact, res_none):
                j = EmbeddingJob(
                    target_type="resume",
                    target_id=bad_res.id,
                    job_status="pending",
                    updated_at=stale_ts,
                )
                db.add(j)
                denial_jobs.append(j)
            db.commit()

            # Genuine denials run through worker -> all terminal, 0 Gemini calls
            with patch.object(embedding_pipeline, "embedding_service", stub_svc):
                job_infra.next_retry_at = datetime.now(timezone.utc) + timedelta(minutes=10)
                db.commit()
                s_denials = asyncio.run(claim_and_process_embedding_jobs(db, batch_size=20))
            assert s_denials["cancelled"] == len(denial_jobs)
            assert gemini_calls == 2
            for dj in denial_jobs:
                db.refresh(dj)
                assert dj.job_status == "failed"
                assert dj.next_retry_at is None
                assert dj.retry_count >= dj.max_retries

            # Stale recovery under simulated consent DB outage must NOT permanently kill job_infra
            job_infra.job_status = "processing"
            job_infra.next_retry_at = None
            job_infra.updated_at = stale_ts
            db.commit()
            with patch.object(
                ConsentService,
                "check_consent_with_reason",
                return_value=(False, "verification_failed"),
            ):
                rec_count = recover_crashed_embedding_jobs(db, crash_timeout_seconds=300)
            assert rec_count == 1
            db.refresh(job_infra)
            assert job_infra.job_status == "failed"
            assert job_infra.retry_count == 1
            assert job_infra.infra_retry_count == 2
            assert job_infra.next_retry_at is not None

            # 4. DB failure even while updating job state fails gracefully and reports job_state_persisted=False
            with caplog.at_level(logging.ERROR, logger="hiringwala"):
                with patch.object(
                    ConsentService,
                    "verify_consent_for_locked_persistence",
                    side_effect=ConsentVerificationError("DB read down"),
                ):
                    with patch.object(
                        embedding_pipeline,
                        "_schedule_retry_for_existing_job",
                        return_value=False,
                    ):
                        res_db_down = asyncio.run(
                            process_resume_embeddings(
                                db,
                                res_infra.id,
                                job_id=job_infra.id,
                                raise_on_consent_error=False,
                            )
                        )
            assert res_db_down["status"] == "failed"
            assert res_db_down["error_code"] == "CONSENT_VERIFICATION_FAILED"
            assert res_db_down["job_state_persisted"] is False
            assert "Secret Infra User" not in caplog.text
        finally:
            db.close()
            engine.dispose()


def test_b6_3_1_m3_mandatory_scope_and_pre_lock_transition_and_concurrent_recovery():
    """Verifies:
    - M3: Unscoped/unknown EmbeddingService calls fail closed; explicit 'resume' scope
      requires valid candidate_id + db + consent; explicit 'job' scope works without candidate consent.
    - Section 6: Concurrent withdrawal winning the pre-HTTP candidate lock aborts before
      ever committing `job_status='processing'` and triggers 0 Gemini calls.
    - Section 7: Two independent sessions recovering the same stale processing job increment
      `retry_count` strictly once, while cancelled, fresh, and terminal jobs remain untouched.
    """
    with tempfile.TemporaryDirectory() as tmpdir:
        db_file = Path(tmpdir) / "b631_concurrency.db"
        engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
        Base.metadata.create_all(bind=engine)
        SessionMaker = sessionmaker(autocommit=False, autoflush=False, expire_on_commit=False, bind=engine)

        try:
            s_setup = SessionMaker()
            cand_ok, _ = _make_user(s_setup, email="m3_ok@test.com", role="candidate")
            cand_race, _ = _make_user(s_setup, email="m3_race@test.com", role="candidate")
            res_ok = _make_resume(s_setup, cand_ok.id, filename="ok_m3.pdf")
            res_race = _make_resume(s_setup, cand_race.id, filename="race_m3.pdf")
            s_setup.commit()
            ConsentService.grant_consent(s_setup, cand_ok, policy_version=CURRENT_AI_CONSENT_POLICY_VERSION)
            ConsentService.grant_consent(s_setup, cand_race, policy_version=CURRENT_AI_CONSENT_POLICY_VERSION)

            stale_ts = datetime.now(timezone.utc) - timedelta(minutes=25)
            recent_ts = datetime.now(timezone.utc) - timedelta(seconds=10)
            job_stale = EmbeddingJob(
                target_type="resume",
                target_id=res_ok.id,
                job_status="processing",
                retry_count=0,
                max_retries=3,
                updated_at=stale_ts,
            )
            job_cancelled = EmbeddingJob(
                target_type="resume",
                target_id=res_ok.id,
                job_status="cancelled",
                retry_count=0,
                max_retries=3,
                updated_at=stale_ts,
            )
            job_recent = EmbeddingJob(
                target_type="resume",
                target_id=res_ok.id,
                job_status="processing",
                retry_count=0,
                max_retries=3,
                updated_at=recent_ts,
            )
            job_terminal = EmbeddingJob(
                target_type="resume",
                target_id=res_ok.id,
                job_status="failed",
                retry_count=3,
                max_retries=3,
                next_retry_at=None,
                updated_at=stale_ts,
            )
            s_setup.add_all([job_stale, job_cancelled, job_recent, job_terminal])
            s_setup.commit()
            ids = (cand_ok.id, cand_race.id, res_ok.id, res_race.id, job_stale.id, job_cancelled.id, job_recent.id, job_terminal.id)
            cand_ok_id, cand_race_id, res_ok_id, res_race_id, j_stale_id, j_cancel_id, j_recent_id, j_term_id = ids
            s_setup.close()

            # 1. M3 scope boundaries on EmbeddingService
            calls = 0

            async def _embed(*, model, contents, config):
                nonlocal calls
                calls += 1
                return _embed_response([0.33] * _DIM)

            svc = EmbeddingService(client=_make_mock_genai_client(_embed))
            local_redis = MockRedisClient()
            prev_redis = redis_manager.get_client()
            redis_manager.set_client(local_redis)
            s_m3 = SessionMaker()
            try:
                with pytest.raises(ValueError, match="target_type is required"):
                    asyncio.run(svc.generate_embedding("Candidate skills: Python"))
                with pytest.raises(ValueError, match="target_type is required"):
                    asyncio.run(svc.generate_embeddings(["Candidate resume raw text"]))
                with pytest.raises(ValueError, match="Unsupported embedding target_type"):
                    asyncio.run(svc.generate_embeddings(["Text"], target_type="invalid"))
                with pytest.raises(ConsentRequiredError):
                    asyncio.run(svc.generate_embedding("Text", target_type="resume", candidate_id=None, db=s_m3))
                with pytest.raises(ConsentVerificationError):
                    asyncio.run(svc.generate_embedding("Text", target_type="resume", candidate_id=cand_ok_id, db=None))
                assert calls == 0
                assert local_redis._store == {}

                # Job target succeeds without candidate consent
                job_vec = asyncio.run(svc.generate_embedding("Job req: FastAPI", target_type="job"))
                assert len(job_vec) == _DIM
                # Resume target with explicit scope & valid consent succeeds
                res_vec = asyncio.run(svc.generate_embedding("Skill: Python", target_type="resume", candidate_id=cand_ok_id, db=s_m3))
                assert len(res_vec) == _DIM
                assert calls == 2
            finally:
                redis_manager.set_client(prev_redis)
                s_m3.close()

            # 2. Pre-lock job transition race: withdrawal wins before pipeline locks users.id
            s_pipe = SessionMaker()
            try:
                orig_verify = ConsentService.verify_consent_for_locked_persistence
                wd_committed = {"done": False}

                def _withdraw_right_before_lock(db_arg, uid, **kw):
                    if not wd_committed["done"] and uid == cand_race_id:
                        wd_committed["done"] = True
                        s_wd = SessionMaker()
                        try:
                            u = s_wd.query(User).filter(User.id == cand_race_id).first()
                            ConsentService.withdraw_consent(s_wd, u)
                        finally:
                            s_wd.close()
                    return orig_verify(db_arg, uid, **kw)

                with patch.object(ConsentService, "verify_consent_for_locked_persistence", side_effect=_withdraw_right_before_lock):
                    with patch.object(embedding_pipeline, "embedding_service", svc):
                        with pytest.raises(ConsentRequiredError):
                            asyncio.run(process_resume_embeddings(s_pipe, res_race_id, raise_on_consent_error=True))

                assert calls == 2
                # Must never have inserted a 'processing' row after withdrawal won the race
                assert s_pipe.query(EmbeddingJob).filter(EmbeddingJob.target_id == res_race_id).count() == 0
            finally:
                s_pipe.close()

            # 3. Two independent workers race to recover the SAME stale job -> retry_count increments once
            barrier = threading.Barrier(2)
            rec_counts: list[int] = []
            rec_errors: list[Exception] = []
            lock_rec = threading.Lock()

            def _recover_worker():
                s_w = SessionMaker()
                try:
                    barrier.wait(timeout=5)
                    cnt = recover_crashed_embedding_jobs(s_w, crash_timeout_seconds=300)
                    with lock_rec:
                        rec_counts.append(cnt)
                except Exception as exc:
                    with lock_rec:
                        rec_errors.append(exc)
                finally:
                    s_w.close()

            t1 = threading.Thread(target=_recover_worker)
            t2 = threading.Thread(target=_recover_worker)
            t1.start()
            t2.start()
            t1.join(timeout=10)
            t2.join(timeout=10)

            assert not rec_errors
            assert sum(rec_counts) == 1

            s_chk = SessionMaker()
            try:
                recovered_job = s_chk.query(EmbeddingJob).filter(EmbeddingJob.id == j_stale_id).first()
                assert recovered_job.job_status == "failed"
                assert recovered_job.retry_count == 1
                assert recovered_job.next_retry_at is not None

                assert s_chk.query(EmbeddingJob).filter(EmbeddingJob.id == j_cancel_id).first().job_status == "cancelled"
                assert s_chk.query(EmbeddingJob).filter(EmbeddingJob.id == j_recent_id).first().job_status == "processing"
                term_row = s_chk.query(EmbeddingJob).filter(EmbeddingJob.id == j_term_id).first()
                assert term_row.job_status == "failed" and term_row.retry_count == 3 and term_row.next_retry_at is None
            finally:
                s_chk.close()
        finally:
            engine.dispose()


def test_b6_3_1_cancelled_or_superseded_job_never_marked_completed_by_stale_worker():
    """Verifies job lifecycle invariants:
    - Pre-cancelled job stays cancelled with 0 Gemini calls.
    - Mid-HTTP cancelled or crash-recovered job never becomes 'completed' and writes 0 vectors.
    """
    with tempfile.TemporaryDirectory() as tmpdir:
        db_file = Path(tmpdir) / "b631_cancel.db"
        engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
        Base.metadata.create_all(bind=engine)
        SessionMaker = sessionmaker(autocommit=False, autoflush=False, expire_on_commit=False, bind=engine)
        db = SessionMaker()
        try:
            cand, _ = _make_user(db, email="cancel_inv@test.com", role="candidate")
            res = _make_resume(db, cand.id, filename="cancel_inv.pdf")
            ConsentService.grant_consent(db, cand, policy_version=CURRENT_AI_CONSENT_POLICY_VERSION)
            job = enqueue_resume_embedding_job(db, res.id)

            # 1. Pre-cancelled job stays cancelled and invokes 0 Gemini calls
            job.job_status = "cancelled"
            job.last_error = "Manually cancelled"
            db.commit()

            calls = 0

            async def _embed(*, model, contents, config):
                nonlocal calls
                calls += 1
                return _embed_response([0.4] * _DIM)

            with patch.object(embedding_pipeline, "embedding_service", EmbeddingService(client=_make_mock_genai_client(_embed))):
                out = asyncio.run(process_resume_embeddings(db, res.id, job_id=job.id, raise_on_consent_error=False))
            assert out["status"] == "cancelled"
            assert calls == 0
            db.refresh(job)
            assert job.job_status == "cancelled"
            assert db.query(ResumeSectionEmbedding).filter(ResumeSectionEmbedding.resume_id == res.id).count() == 0

            # 2. Job transitioned to 'failed' (e.g. crash recovery) DURING slow Gemini HTTP
            #    must NOT be marked 'completed' when slow worker returns
            job.job_status = "pending"
            job.last_error = None
            job.next_retry_at = datetime.now(timezone.utc) - timedelta(seconds=5)
            db.commit()

            async def _recover_while_http(*args, **kwargs):
                assert not db.in_transaction()
                s_other = SessionMaker()
                try:
                    j_other = s_other.query(EmbeddingJob).filter(EmbeddingJob.id == job.id).first()
                    j_other.job_status = "failed"
                    j_other.retry_count = 1
                    j_other.next_retry_at = datetime.now(timezone.utc) + timedelta(seconds=15)
                    s_other.commit()
                finally:
                    s_other.close()
                return [[0.45] * _DIM for _ in args[0]]

            with patch.object(
                embedding_pipeline.embedding_service,
                "generate_embeddings",
                AsyncMock(side_effect=_recover_while_http),
            ):
                stats = asyncio.run(claim_and_process_embedding_jobs(db, batch_size=5, recover_stale=False))
            assert stats["cancelled"] == 1
            assert stats["succeeded"] == 0
            db.expire_all()
            j_final = db.query(EmbeddingJob).filter(EmbeddingJob.id == job.id).first()
            assert j_final.job_status == "failed"
            assert db.query(ResumeSectionEmbedding).filter(ResumeSectionEmbedding.resume_id == res.id).count() == 0
        finally:
            db.close()
            engine.dispose()


def test_b6_3_1_postgres_live_skip_locked_recovery_and_state_races():
    """Live PostgreSQL integration tests covering:
    1. Concurrent worker claims with `FOR UPDATE SKIP LOCKED` claim each job at most once.
    2. Concurrent stale-job recovery with `FOR UPDATE SKIP LOCKED` increments retry_count once.
    3. Pre-lock state transition vs consent withdrawal & account deletion under real `FOR UPDATE`.
    """
    from tests_py.pg_test_utils import require_safe_test_postgres_url

    pg_url = require_safe_test_postgres_url(
        "Set HIRINGWALA_TEST_POSTGRES_URL to execute live PostgreSQL SKIP LOCKED / FOR UPDATE concurrency tests."
    )
    pg_engine = create_engine(pg_url)
    with pg_engine.begin() as conn:
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
    Base.metadata.create_all(bind=pg_engine)
    PgSession = sessionmaker(autocommit=False, autoflush=False, expire_on_commit=False, bind=pg_engine)

    s_setup = PgSession()
    cand_a, _ = _make_user(s_setup, email=f"pg631_a_{uuid.uuid4().hex[:6]}@test.com", role="candidate")
    cand_b, _ = _make_user(s_setup, email=f"pg631_b_{uuid.uuid4().hex[:6]}@test.com", role="candidate")
    cand_c, _ = _make_user(s_setup, email=f"pg631_c_{uuid.uuid4().hex[:6]}@test.com", role="candidate")
    res_a = _make_resume(s_setup, cand_a.id, filename="pg631_a.pdf")
    res_b = _make_resume(s_setup, cand_b.id, filename="pg631_b.pdf")
    res_c = _make_resume(s_setup, cand_c.id, filename="pg631_c.pdf")
    s_setup.commit()
    ConsentService.grant_consent(s_setup, cand_a, policy_version=CURRENT_AI_CONSENT_POLICY_VERSION)
    ConsentService.grant_consent(s_setup, cand_b, policy_version=CURRENT_AI_CONSENT_POLICY_VERSION)
    ConsentService.grant_consent(s_setup, cand_c, policy_version=CURRENT_AI_CONSENT_POLICY_VERSION)

    stale_ts = datetime.now(timezone.utc) - timedelta(minutes=30)
    stale_job = EmbeddingJob(
        target_type="resume",
        target_id=res_a.id,
        job_status="processing",
        retry_count=0,
        max_retries=3,
        updated_at=stale_ts,
    )
    pending_job = enqueue_resume_embedding_job(s_setup, res_b.id)
    s_setup.add(stale_job)
    s_setup.commit()
    cand_a_id, cand_b_id, cand_c_id = cand_a.id, cand_b.id, cand_c.id
    res_a_id, res_b_id, res_c_id = res_a.id, res_b.id, res_c.id
    stale_id, pending_id = stale_job.id, pending_job.id
    s_setup.close()

    try:
        # 1. Concurrent stale-job recovery via SKIP LOCKED -> total recovered == 1
        rec_barrier = threading.Barrier(2)
        rec_totals: list[int] = []
        rec_lock = threading.Lock()

        def _pg_rec_worker():
            s = PgSession()
            try:
                rec_barrier.wait(timeout=5)
                c = recover_crashed_embedding_jobs(s, crash_timeout_seconds=300)
                with rec_lock:
                    rec_totals.append(c)
            finally:
                s.close()

        t1 = threading.Thread(target=_pg_rec_worker)
        t2 = threading.Thread(target=_pg_rec_worker)
        t1.start()
        t2.start()
        t1.join(timeout=10)
        t2.join(timeout=10)
        assert sum(rec_totals) == 1

        s_ver = PgSession()
        s_ver.expire_all()
        rec_row = s_ver.query(EmbeddingJob).filter(EmbeddingJob.id == stale_id).first()
        assert rec_row.job_status == "failed" and rec_row.retry_count == 1
        s_ver.close()

        # 2. Concurrent worker SKIP LOCKED claim on due job_b
        s_hold = PgSession()
        s_skip = PgSession()
        try:
            locked = (
                s_hold.query(EmbeddingJob)
                .filter(EmbeddingJob.id == pending_id)
                .with_for_update(skip_locked=True)
                .first()
            )
            assert locked is not None
            skip_res = asyncio.run(claim_and_process_embedding_jobs(s_skip, batch_size=5, recover_stale=False))
            assert skip_res["claimed"] == 0
            s_hold.commit()
        finally:
            s_hold.close()
            s_skip.close()

        # 3. Worker pre-lock state transition vs consent withdrawal under real FOR UPDATE
        s_wd_hold = PgSession()
        s_pipe_wait = PgSession()
        try:
            u_b_locked = ConsentService.lock_candidate_row(s_wd_hold, cand_b_id)
            assert u_b_locked is not None
            pipe_done = threading.Event()
            pipe_exc: list[Exception] = []

            def _pg_pipe_runner():
                try:
                    asyncio.run(process_resume_embeddings(s_pipe_wait, res_b_id, job_id=pending_id, raise_on_consent_error=True))
                except Exception as exc:
                    pipe_exc.append(exc)
                finally:
                    pipe_done.set()

            tp = threading.Thread(target=_pg_pipe_runner)
            tp.start()
            time.sleep(0.25)
            assert not pipe_done.is_set()

            ConsentService.withdraw_consent(s_wd_hold, u_b_locked)
            assert pipe_done.wait(timeout=10)
            assert len(pipe_exc) == 1 and isinstance(pipe_exc[0], ConsentRequiredError)
            assert s_pipe_wait.query(ResumeSectionEmbedding).filter(ResumeSectionEmbedding.resume_id == res_b_id).count() == 0
        finally:
            s_wd_hold.close()
            s_pipe_wait.close()

        # 4. Worker vs candidate account deletion under real FOR UPDATE
        s_del_hold = PgSession()
        s_acct_wait = PgSession()
        try:
            u_c_locked = ConsentService.lock_candidate_row(s_del_hold, cand_c_id)
            assert u_c_locked is not None
            del_done = threading.Event()
            del_exc: list[Exception] = []

            def _pg_acct_waiter():
                try:
                    ConsentService.verify_consent_for_locked_persistence(s_acct_wait, cand_c_id, provider="gemini")
                except Exception as exc:
                    del_exc.append(exc)
                finally:
                    del_done.set()

            td = threading.Thread(target=_pg_acct_waiter)
            td.start()
            time.sleep(0.25)
            assert not del_done.is_set()

            s_del_hold.delete(u_c_locked)
            s_del_hold.commit()
            assert del_done.wait(timeout=10)
            assert len(del_exc) == 1 and isinstance(del_exc[0], ConsentRequiredError)
            assert s_acct_wait.query(ResumeSectionEmbedding).filter(ResumeSectionEmbedding.resume_id == res_c_id).count() == 0
        finally:
            s_del_hold.close()
            s_acct_wait.close()
    finally:
        s_clean = PgSession()
        s_clean.execute(text("DELETE FROM embedding_jobs WHERE target_id IN (:r1, :r2, :r3)"), {"r1": res_a_id, "r2": res_b_id, "r3": res_c_id})
        s_clean.execute(text("DELETE FROM users WHERE id IN (:u1, :u2, :u3)"), {"u1": cand_a_id, "u2": cand_b_id, "u3": cand_c_id})
        s_clean.commit()
        s_clean.close()
        pg_engine.dispose()

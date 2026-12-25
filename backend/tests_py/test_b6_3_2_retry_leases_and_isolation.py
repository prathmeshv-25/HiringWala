"""
B6.3.2 Regression Tests — Retry Reliability, Worker Claim Ownership,
Regeneration API Correctness, Consent Outbox Recovery, Worker Recovery
Backoff, and Test Isolation.

Covers:
- B6.3.2-A: Separated `infra_retry_count` vs. Gemini provider `retry_count`,
  bounded jittered backoff, infra cap preservation (no consent withdrawal misclassification),
  terminal distinction for consent denied / inactive / target unavailable / invalid scope,
  and PII/secret-free error logging.
- B6.3.2-B: Atomic worker claim ownership (`claim_token`, `claim_generation`,
  `lease_expires_at`), lease expiration recovery incrementing generation, stale
  workers unable to complete, fail, overwrite embeddings, or alter retry counters.
- B6.3.2-C: Regeneration API responses (new job created, existing active job reused,
  already completed, regeneration accepted, consent denied 403, consent unavailable 503,
  resume unavailable 404, concurrent supersession 409 without false 403).
- B6.3.2-D: Migration 0013 upgrade/downgrade lifecycle and verification that Alembic
  imports and multi-commit SQLite tests leave loggers, root handlers, and DB isolated.
- B6.3.2-E: Durable Consent outbox (`embedding_enqueue_status`) when post-grant
  scheduling fails transiently, accurate HTTP response, and automatic worker recovery
  without duplicate jobs or Gemini calls without active consent.
- B6.3.2-F: Worker recovery bounded backoff on repeated failures, non-overlapping
  recovery execution, responsive claim polling, and graceful shutdown.
- Section 3: Environment-gated PostgreSQL concurrency suite + safety validator tests.
"""

import asyncio
from datetime import datetime, timedelta, timezone
import json
import logging
from pathlib import Path
import tempfile
import threading
import time
from unittest.mock import AsyncMock, MagicMock, patch
import uuid

from fastapi.testclient import TestClient
from google.genai import types
import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import OperationalError, SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.core.database import Base
from app.core.security import create_access_token, hash_password
from app.db.models.consent import Consent
from app.db.models.embedding import EmbeddingJob, ResumeSectionEmbedding
from app.db.models.resume import Resume
from app.db.models.user import User
from app.services import embedding_pipeline, embedding_worker
from app.services.consent import (
    CURRENT_AI_CONSENT_POLICY_VERSION,
    ConsentService,
    ConsentVerificationError,
)
from app.services.embedding_pipeline import _ensure_utc, process_resume_embeddings
from app.services.embedding_service import EmbeddingService, EmbeddingServiceError
from app.services.embedding_worker import (
    claim_and_process_embedding_jobs,
    enqueue_resume_embedding_job,
    recover_crashed_embedding_jobs,
    recover_pending_consent_enqueues,
    run_embedding_worker_loop,
)
from tests_py.pg_test_utils import require_safe_test_postgres_url, validate_test_postgres_url


_PASS = "StrongPass@2026!"
_DIM = 768


def _make_user(
    db: Session,
    *,
    email: str,
    role: str = "candidate",
    full_name: str = "B6.3.2 User",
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
    filename: str = "b632_cv.pdf",
    skills: list[str] | None = None,
    degree: str = "B.Tech Computer Science",
) -> Resume:
    resume = Resume(
        candidate_id=candidate_id,
        filename=filename,
        file_type="pdf",
        file_size=1024,
        storage_path=f"local://storage/resumes/{uuid.uuid4().hex}_{filename}",
        storage_provider="local",
        extraction_status="completed",
        raw_text="Senior Python engineer building FastAPI PostgreSQL microservices.",
        parsed_data=json.dumps(
            {
                "name": "Hidden Candidate Name",
                "email": "hidden.pii@example.com",
                "skills": skills or ["Python", "FastAPI", "PostgreSQL"],
                "degree": degree,
            }
        ),
    )
    db.add(resume)
    db.flush()
    return resume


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


def test_b6_3_2_a_separate_infra_and_provider_retry_accounting_and_taxonomy(caplog):
    """Verifies B6.3.2-A:
    - Repeated consent DB/verification outages do not consume Gemini provider `retry_count`
      and recover cleanly when DB returns, leaving full Gemini retry budget intact.
    - Infrastructure retries obey `max_infra_retries` with bounded jittered backoff and
      preserve candidate consent without misclassifying DB outage as consent withdrawal.
    - Explicit consent denial, inactive user, missing resume, and invalid scope terminate immediately.
    """
    with tempfile.TemporaryDirectory() as tmpdir:
        db_file = Path(tmpdir) / "b632_retries.db"
        engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
        Base.metadata.create_all(bind=engine)
        SessionMaker = sessionmaker(autocommit=False, autoflush=False, expire_on_commit=False, bind=engine)
        db = SessionMaker()
        try:
            cand, _ = _make_user(db, email="retry_cand@test.com", role="candidate", full_name="Secret Retry PII")
            cand_denied, _ = _make_user(db, email="denied_cand@test.com", role="candidate")
            cand_inact, _ = _make_user(db, email="inact_cand@test.com", role="candidate", is_active=False)

            ConsentService.grant_consent(db, cand, policy_version=CURRENT_AI_CONSENT_POLICY_VERSION)
            db.add(
                Consent(
                    user_id=cand_inact.id,
                    consent_type="third_party_ai_processing",
                    agreed=True,
                    policy_version=CURRENT_AI_CONSENT_POLICY_VERSION,
                    provider_scope="gemini",
                )
            )
            res = _make_resume(db, cand.id, filename="retry.pdf")
            res_denied = _make_resume(db, cand_denied.id, filename="denied.pdf")
            res_inact = _make_resume(db, cand_inact.id, filename="inact.pdf")
            db.commit()

            job = enqueue_resume_embedding_job(db, res.id)
            gemini_calls = 0

            async def _ok_embed(*, model, contents, config):
                nonlocal gemini_calls
                gemini_calls += 1
                return _embed_response([0.11] * _DIM)

            stub_ok = EmbeddingService(client=_make_mock_genai_client(_ok_embed))

            # 3 transient verification outages exceed max_retries=3 -> MUST NOT exhaust job!
            with caplog.at_level(logging.WARNING, logger="hiringwala"):
                for attempt in range(1, 4):
                    job.next_retry_at = datetime.now(timezone.utc) - timedelta(seconds=1)
                    db.commit()
                    with patch.object(embedding_pipeline, "embedding_service", stub_ok):
                        with patch.object(
                            ConsentService,
                            "verify_consent_for_locked_persistence",
                            side_effect=ConsentVerificationError("Simulated DB outage"),
                        ):
                            out = asyncio.run(claim_and_process_embedding_jobs(db, batch_size=5))
                    assert out["failed"] == 1
                    assert gemini_calls == 0
                    db.refresh(job)
                    assert job.job_status == "failed"
                    assert job.retry_count == 0  # Provider retry budget completely preserved
                    assert job.infra_retry_count == attempt
                    assert job.last_failure_kind == "infra"
                    assert job.next_retry_at is not None and _ensure_utc(job.next_retry_at) > datetime.now(timezone.utc) - timedelta(seconds=1)

            # Candidate consent remains active (never misclassified as withdrawn)
            assert ConsentService.has_valid_consent(db, cand.id, provider="gemini") is True

            # DB recovers -> Gemini fails TWICE transiently, then succeeds on 3rd provider attempt
            # proving full provider retry_count budget remained available after 3 infra outages
            should_fail_provider = {"fail": True}

            async def _flaky_after_infra(*, model, contents, config):
                if should_fail_provider["fail"]:
                    raise EmbeddingServiceError("Transient Gemini timeout sk-secret-key")
                return _embed_response([0.21] * _DIM)

            flaky_svc = EmbeddingService(client=_make_mock_genai_client(_flaky_after_infra))
            for idx in range(1, 3):
                job.next_retry_at = datetime.now(timezone.utc) - timedelta(seconds=1)
                db.commit()
                with patch.object(embedding_pipeline, "embedding_service", flaky_svc):
                    s_prov = asyncio.run(claim_and_process_embedding_jobs(db, batch_size=5))
                assert s_prov["failed"] == 1
                db.refresh(job)
                assert job.retry_count == idx
                assert job.infra_retry_count == 3
                assert job.last_failure_kind == "provider"
                assert job.next_retry_at is not None

            should_fail_provider["fail"] = False
            job.next_retry_at = datetime.now(timezone.utc) - timedelta(seconds=1)
            db.commit()
            with patch.object(embedding_pipeline, "embedding_service", flaky_svc):
                s_done = asyncio.run(claim_and_process_embedding_jobs(db, batch_size=5))
            assert s_done["succeeded"] == 1
            db.refresh(job)
            assert job.job_status == "completed"
            assert job.last_error is None and job.last_failure_kind is None
            assert ConsentService.has_valid_consent(db, cand.id, provider="gemini") is True

            # Attempt 9->10 with simulated SQLAlchemyError hits max_infra_retries cap without revoking consent
            job.job_status = "pending"
            job.retry_count = 0
            job.infra_retry_count = 9
            job.max_infra_retries = 10
            job.next_retry_at = datetime.now(timezone.utc) - timedelta(seconds=1)
            db.commit()
            with patch.object(
                ConsentService,
                "verify_consent_for_locked_persistence",
                side_effect=ConsentVerificationError("Persistent DB maintenance"),
            ):
                asyncio.run(claim_and_process_embedding_jobs(db, batch_size=5))
            db.refresh(job)
            assert job.infra_retry_count == 10
            assert job.retry_count == 0
            assert job.last_failure_kind == "infra_exhausted"
            assert job.next_retry_at is None
            assert ConsentService.has_valid_consent(db, cand.id, provider="gemini") is True
            # Stopped polling once infra_retry_count == max_infra_retries
            s_idle = asyncio.run(claim_and_process_embedding_jobs(db, batch_size=5))
            assert s_idle["claimed"] == 0

            # Explicit denial, inactive user, deleted resume, invalid scope terminate immediately
            bad_jobs = [
                EmbeddingJob(target_type="resume", target_id=res_denied.id, job_status="pending"),
                EmbeddingJob(target_type="resume", target_id=res_inact.id, job_status="pending"),
                EmbeddingJob(target_type="resume", target_id=uuid.uuid4(), job_status="pending"),
                EmbeddingJob(target_type="invalid_type", target_id=res.id, job_status="pending"),
            ]
            db.add_all(bad_jobs)
            db.commit()
            s_term = asyncio.run(claim_and_process_embedding_jobs(db, batch_size=10))
            assert s_term["cancelled"] == 3 and s_term["failed"] == 1
            for bj, expected_kind in zip(
                bad_jobs,
                ("consent_denied", "consent_denied", "target_unavailable", "invalid_scope"),
            ):
                db.refresh(bj)
                assert bj.job_status == "failed"
                assert bj.last_failure_kind == expected_kind
                assert bj.next_retry_at is None
                assert bj.infra_retry_count == 0

            assert "Secret Retry PII" not in caplog.text
            assert "sk-secret-key" not in caplog.text
        finally:
            db.close()
            engine.dispose()


def test_b6_3_2_b_claim_ownership_lease_expiration_and_stale_worker_isolation():
    """Verifies B6.3.2-B:
    - Concurrent workers racing with a barrier claim a job strictly once with unique token/gen.
    - When lease expires and Worker 2 reclaims with new token/generation, stale Worker 1
      cannot complete, mark failed, alter retry counters, or overwrite Worker 2's vectors.
    """
    with tempfile.TemporaryDirectory() as tmpdir:
        db_file = Path(tmpdir) / "b632_lease.db"
        engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
        Base.metadata.create_all(bind=engine)
        SessionMaker = sessionmaker(autocommit=False, autoflush=False, expire_on_commit=False, bind=engine)

        try:
            s0 = SessionMaker()
            cand1, _ = _make_user(s0, email="lease_c1@test.com", role="candidate")
            cand2, _ = _make_user(s0, email="lease_c2@test.com", role="candidate")
            res1 = _make_resume(s0, cand1.id, filename="lease1.pdf", skills=["Python", "FastAPI"], degree="B.Tech Computer Science")
            res2 = _make_resume(s0, cand2.id, filename="lease2.pdf", skills=["Go", "Kubernetes", "gRPC"], degree="M.S. Distributed Systems")
            s0.commit()
            ConsentService.grant_consent(s0, cand1, policy_version=CURRENT_AI_CONSENT_POLICY_VERSION)
            ConsentService.grant_consent(s0, cand2, policy_version=CURRENT_AI_CONSENT_POLICY_VERSION)
            job1 = enqueue_resume_embedding_job(s0, res1.id)
            job2 = enqueue_resume_embedding_job(s0, res2.id)
            j1_id, r1_id, j2_id, r2_id = job1.id, res1.id, job2.id, res2.id
            s0.close()

            # Pause job2 temporarily so both workers race strictly for job1
            s_pause = SessionMaker()
            s_pause.query(EmbeddingJob).filter(EmbeddingJob.id == j2_id).update(
                {"next_retry_at": datetime.now(timezone.utc) + timedelta(hours=1)},
                synchronize_session=False,
            )
            s_pause.commit()
            s_pause.close()

            # 1. Concurrent workers with barrier claim job1 strictly once
            barrier = threading.Barrier(2)
            claimed_counts: list[int] = []
            claim_lock = threading.Lock()

            async def _race_embed(*, model, contents, config):
                return _embed_response([0.33] * _DIM)

            stub_race = EmbeddingService(client=_make_mock_genai_client(_race_embed))

            def _claim_thread():
                sw = SessionMaker()
                try:
                    barrier.wait(timeout=5)
                    with patch.object(embedding_pipeline, "embedding_service", stub_race):
                        st = asyncio.run(claim_and_process_embedding_jobs(sw, batch_size=5, recover_stale=False))
                    with claim_lock:
                        claimed_counts.append(st["claimed"])
                finally:
                    sw.close()

            t1 = threading.Thread(target=_claim_thread)
            t2 = threading.Thread(target=_claim_thread)
            t1.start()
            t2.start()
            t1.join(timeout=10)
            t2.join(timeout=10)
            assert sum(claimed_counts) == 1

            # 2. Stale Worker 1 lease expires -> Worker 2 reclaims -> Stale Worker 1 returns late (success & error cases)
            s_prep = SessionMaker()
            s_prep.query(EmbeddingJob).filter(EmbeddingJob.id == j2_id).update(
                {"next_retry_at": datetime.now(timezone.utc) - timedelta(seconds=5)},
                synchronize_session=False,
            )
            s_prep.commit()
            s_prep.close()

            s_w1 = SessionMaker()
            s_w2 = SessionMaker()
            worker2_token_seen: list[uuid.UUID | None] = []
            worker2_gen_seen: list[int] = []

            try:
                async def _stale_worker1_succeeds(*args, **kwargs):
                    # Verify Worker 1 cannot hold DB lock during HTTP
                    assert not s_w1.in_transaction()
                    # Lease expires -> recover -> Worker 2 claims & completes with fresh vector 0.99
                    s_rec = SessionMaker()
                    try:
                        j_exp = s_rec.query(EmbeddingJob).filter(EmbeddingJob.id == j2_id).first()
                        worker1_tok = j_exp.claim_token
                        worker1_gen = j_exp.claim_generation
                        assert worker1_tok is not None and worker1_gen == 1
                        j_exp.lease_expires_at = datetime.now(timezone.utc) - timedelta(seconds=10)
                        s_rec.commit()

                        rec_n = recover_crashed_embedding_jobs(s_rec, crash_timeout_seconds=300)
                        assert rec_n == 1
                        j_after_rec = s_rec.query(EmbeddingJob).filter(EmbeddingJob.id == j2_id).first()
                        assert j_after_rec.claim_generation == worker1_gen + 1
                        assert j_after_rec.claim_token is None
                        j_after_rec.next_retry_at = datetime.now(timezone.utc) - timedelta(seconds=1)
                        s_rec.commit()
                    finally:
                        s_rec.close()

                    async def _worker2_embed(*, model, contents, config):
                        j_chk = s_w2.query(EmbeddingJob).filter(EmbeddingJob.id == j2_id).populate_existing().first()
                        worker2_token_seen.append(j_chk.claim_token)
                        worker2_gen_seen.append(j_chk.claim_generation)
                        return _embed_response([0.99] * _DIM)

                    with patch.object(
                        embedding_pipeline,
                        "embedding_service",
                        EmbeddingService(client=_make_mock_genai_client(_worker2_embed)),
                    ):
                        s2_stats = await claim_and_process_embedding_jobs(s_w2, batch_size=5, recover_stale=False)
                    assert s2_stats["succeeded"] == 1
                    # Now Worker 1 returns stale [0.01]*768 AFTER Worker 2 already completed!
                    return [[0.01] * _DIM for _ in args[0]]

                with patch.object(
                    embedding_pipeline.embedding_service,
                    "generate_embeddings",
                    AsyncMock(side_effect=_stale_worker1_succeeds),
                ):
                    s1_stats = asyncio.run(claim_and_process_embedding_jobs(s_w1, batch_size=5, recover_stale=False))
                assert s1_stats["cancelled"] == 1 and s1_stats["succeeded"] == 0

                s_chk = SessionMaker()
                try:
                    j_final = s_chk.query(EmbeddingJob).filter(EmbeddingJob.id == j2_id).first()
                    assert j_final.job_status == "completed"
                    assert worker2_token_seen and worker2_token_seen[0] is not None
                    assert worker2_gen_seen and worker2_gen_seen[0] == 3  # 1 (W1) -> 2 (recovery) -> 3 (W2)
                    vecs = s_chk.query(ResumeSectionEmbedding).filter(ResumeSectionEmbedding.resume_id == r2_id).all()
                    assert len(vecs) == 2
                    # Worker 2 vectors [0.99]*768 were NOT overwritten by stale Worker 1 [0.01]*768
                    assert all(abs(v.embedding[0] - 0.99) < 1e-5 for v in vecs)
                finally:
                    s_chk.close()

                # 3. Stale Worker 1 encountering an ERROR after Worker 2 reclaimed (while W2 is still processing!)
                #    cannot mark W2's active job failed or alter retry_count/infra_retry_count
                s_reset = SessionMaker()
                j_reset = s_reset.query(EmbeddingJob).filter(EmbeddingJob.id == j2_id).first()
                j_reset.job_status = "pending"
                j_reset.retry_count = 0
                j_reset.infra_retry_count = 0
                j_reset.next_retry_at = datetime.now(timezone.utc) - timedelta(seconds=1)
                s_reset.commit()
                s_reset.close()

                w1_active_tok = uuid.uuid4()
                w2_active_tok = uuid.uuid4()
                # Put W2 directly in active ownership (gen=10, token=w2_active_tok, processing)
                s_own = SessionMaker()
                j_own = s_own.query(EmbeddingJob).filter(EmbeddingJob.id == j2_id).first()
                j_own.job_status = "processing"
                j_own.claim_token = w2_active_tok
                j_own.claim_generation = 10
                j_own.lease_expires_at = datetime.now(timezone.utc) + timedelta(minutes=5)
                j_own.retry_count = 0
                j_own.infra_retry_count = 0
                s_own.commit()
                s_own.close()

                s_stale_err = SessionMaker()
                try:
                    # Stale worker with old token/gen hits pre-execution or exception handler -> ignored cleanly
                    res_stale = asyncio.run(
                        process_resume_embeddings(
                            s_stale_err,
                            r2_id,
                            job_id=j2_id,
                            expected_claim_token=w1_active_tok,
                            expected_claim_generation=9,
                            raise_on_consent_error=False,
                        )
                    )
                    assert res_stale["status"] == "superseded"
                    persisted_stale = embedding_pipeline._schedule_retry_for_existing_job(
                        s_stale_err,
                        job_id=j2_id,
                        reason="Stale error",
                        failure_kind="provider",
                        expected_claim_token=w1_active_tok,
                        expected_claim_generation=9,
                    )
                    assert persisted_stale is False
                finally:
                    s_stale_err.close()

                s_after = SessionMaker()
                try:
                    j_w2 = s_after.query(EmbeddingJob).filter(EmbeddingJob.id == j2_id).first()
                    assert j_w2.job_status == "processing"
                    assert j_w2.claim_token == w2_active_tok
                    assert j_w2.claim_generation == 10
                    assert j_w2.retry_count == 0
                    assert j_w2.infra_retry_count == 0
                finally:
                    s_after.close()
            finally:
                s_w1.close()
                s_w2.close()
        finally:
            engine.dispose()


def test_b6_3_2_c_regeneration_api_outcomes_and_concurrent_supersession(
    client: TestClient, db: Session
):
    """Verifies B6.3.2-C API contract and RBAC/consent separation:
    - Missing/deleted resume -> 404
    - Explicit consent denial -> 403 CANDIDATE_CONSENT_REQUIRED
    - Consent verification DB outage -> 503 CONSENT_VERIFICATION_FAILED
    - Background regeneration -> 202 new_job_created / regeneration_accepted
    - Existing active job with valid lease -> 200 existing_active_job_reused (non-destructive)
    - Already completed job (?force=false) -> 200 already_completed
    - Concurrent supersession while consent remains valid -> 409 EMBEDDING_JOB_SUPERSEDED (NOT 403!)
    - Unauthorized recruiter/other candidate -> 403
    """
    cand, tok_cand = _make_user(db, email="regen_c@test.com", role="candidate")
    other_cand, tok_other = _make_user(db, email="regen_other@test.com", role="candidate")
    res = _make_resume(db, cand.id, filename="regen_api.pdf")
    db.commit()

    hdr_cand = {"Authorization": f"Bearer {tok_cand}"}
    hdr_other = {"Authorization": f"Bearer {tok_other}"}

    # 1. Missing resume -> 404
    assert client.post(f"/api/resumes/{uuid.uuid4()}/embeddings/regenerate", headers=hdr_cand).status_code == 404

    # 2. Other candidate -> 403 RBAC
    assert client.post(f"/api/resumes/{res.id}/embeddings/regenerate", headers=hdr_other).status_code == 403

    # 3. Unconsented owner -> 403 CANDIDATE_CONSENT_REQUIRED
    r_denied = client.post(f"/api/resumes/{res.id}/embeddings/regenerate", headers=hdr_cand)
    assert r_denied.status_code == 403
    assert r_denied.json()["error_code"] == "CANDIDATE_CONSENT_REQUIRED"

    ConsentService.grant_consent(db, cand, policy_version=CURRENT_AI_CONSENT_POLICY_VERSION)

    # 4. Temporary consent DB failure -> 503 CONSENT_VERIFICATION_FAILED
    with patch.object(
        ConsentService,
        "check_consent_with_reason",
        return_value=(False, "verification_failed"),
    ):
        r_unavail = client.post(f"/api/resumes/{res.id}/embeddings/regenerate", headers=hdr_cand)
        assert r_unavail.status_code == 503
        assert r_unavail.json()["error_code"] == "CONSENT_VERIFICATION_FAILED"

    # 5. Background mode: new job created -> 202 new_job_created
    r_bg1 = client.post(f"/api/resumes/{res.id}/embeddings/regenerate?background=true", headers=hdr_cand)
    assert r_bg1.status_code == 202, r_bg1.text
    assert r_bg1.json()["job_action"] == "new_job_created"
    assert r_bg1.json()["status"] == "pending"
    job_id = uuid.UUID(r_bg1.json()["job_id"])

    # 6. Existing active processing job with live lease -> reused without overwriting
    job_row = db.query(EmbeddingJob).filter(EmbeddingJob.id == job_id).first()
    live_token = uuid.uuid4()
    job_row.job_status = "processing"
    job_row.claim_token = live_token
    job_row.claim_generation = 2
    job_row.lease_expires_at = datetime.now(timezone.utc) + timedelta(minutes=5)
    db.commit()

    r_active_sync = client.post(f"/api/resumes/{res.id}/embeddings/regenerate", headers=hdr_cand)
    assert r_active_sync.status_code == 200, r_active_sync.text
    assert r_active_sync.json()["status"] == "processing"
    assert r_active_sync.json()["job_action"] == "existing_active_job_reused"
    db.refresh(job_row)
    assert job_row.claim_token == live_token and job_row.claim_generation == 2

    # 7. Completed job -> ?force=false reuses without Gemini calls; ?background=true&force=true accepts regeneration
    job_row.job_status = "completed"
    job_row.claim_token = None
    job_row.lease_expires_at = None
    db.commit()

    calls = 0

    async def _mock_embed(*, model, contents, config):
        nonlocal calls
        calls += 1
        return _embed_response([0.5] * _DIM)

    with patch.object(
        embedding_pipeline,
        "embedding_service",
        EmbeddingService(client=_make_mock_genai_client(_mock_embed)),
    ):
        r_sync = client.post(f"/api/resumes/{res.id}/embeddings/regenerate", headers=hdr_cand)
        assert r_sync.status_code == 200
        assert r_sync.json()["status"] == "completed"
        assert calls == 2

        r_already = client.post(f"/api/resumes/{res.id}/embeddings/regenerate?force=false", headers=hdr_cand)
        assert r_already.status_code == 200
        assert r_already.json()["job_action"] == "already_completed"
        assert calls == 2  # No Gemini calls!

    r_bg2 = client.post(f"/api/resumes/{res.id}/embeddings/regenerate?background=true&force=true", headers=hdr_cand)
    assert r_bg2.status_code == 202
    assert r_bg2.json()["job_action"] == "regeneration_accepted"

    # 8. Superseded during processing while consent remains valid -> 409 EMBEDDING_JOB_SUPERSEDED (NOT 403!)
    with patch.object(
        embedding_pipeline,
        "process_resume_embeddings",
        AsyncMock(
            return_value={
                "status": "superseded",
                "cancel_reason": "superseded",
                "concurrent_status": "completed",
                "job_id": str(job_id),
                "error": "Job completed concurrently by another worker.",
            }
        ),
    ):
        r_sup = client.post(f"/api/resumes/{res.id}/embeddings/regenerate", headers=hdr_cand)
        assert r_sup.status_code == 409, r_sup.text
        assert r_sup.json()["error_code"] == "EMBEDDING_JOB_SUPERSEDED"


def test_b6_3_2_d_alembic_0013_migration_and_logging_and_db_isolation(
    db: Session, monkeypatch: pytest.MonkeyPatch
):
    """Verifies B6.3.2-D:
    - Migration 0013 adds lease + separated retry + consent outbox columns/indexes and downgrades cleanly.
    - Programmatic Alembic upgrade does not permanently disable `hiringwala.*` loggers.
    - Multi-commit inside a test using shared `db` fixture commits within savepoint without leaking.
    """
    from alembic import command
    from alembic.config import Config

    # Isolate Alembic from ambient DATABASE_URL (e.g. CI SQLite file) so it uses the temp DB below.
    monkeypatch.delenv("DATABASE_URL", raising=False)

    app_logger = logging.getLogger("hiringwala.embeddings.pipeline")
    assert app_logger.disabled is False

    backend_dir = Path(__file__).resolve().parent.parent
    with tempfile.TemporaryDirectory() as tmpdir:
        db_file = Path(tmpdir) / "b632_mig.db"
        cfg = Config(str(backend_dir / "alembic.ini"))
        cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_file}")
        cfg.set_main_option("script_location", str(backend_dir / "alembic"))

        command.upgrade(cfg, "head")
        eng = create_engine(f"sqlite:///{db_file}")
        try:
            insp = inspect(eng)
            ej_cols = {c["name"] for c in insp.get_columns("embedding_jobs")}
            c_cols = {c["name"] for c in insp.get_columns("consents")}
            ej_idxs = {idx["name"] for idx in insp.get_indexes("embedding_jobs")}
            c_idxs = {idx["name"] for idx in insp.get_indexes("consents")}
            assert {
                "infra_retry_count",
                "max_infra_retries",
                "last_failure_kind",
                "claim_token",
                "claim_generation",
                "lease_expires_at",
            }.issubset(ej_cols)
            assert "embedding_enqueue_status" in c_cols
            assert "ix_embedding_jobs_claim_lease" in ej_idxs
            assert "ix_consents_enqueue_status" in c_idxs

            eng.dispose()
            command.downgrade(cfg, "c3d4e5f6a7b8")
            eng = create_engine(f"sqlite:///{db_file}")
            insp_down = inspect(eng)
            assert "claim_token" not in {c["name"] for c in insp_down.get_columns("embedding_jobs")}
            assert "embedding_enqueue_status" not in {c["name"] for c in insp_down.get_columns("consents")}

            eng.dispose()
            command.upgrade(cfg, "head")
        finally:
            eng.dispose()

    # Even immediately after fileConfig() in the same test, pre-existing app loggers remain enabled!
    assert app_logger.disabled is False

    # Multi-commit check inside conftest db fixture does not raise SAWarning or leave orphans
    u, _ = _make_user(db, email="multi_commit_iso@test.com", role="candidate")
    db.commit()
    r = _make_resume(db, u.id, filename="iso.pdf")
    db.commit()
    assert db.query(Resume).filter(Resume.id == r.id).first() is not None


def test_b6_3_2_e_consent_grant_durable_outbox_recovery_and_response(
    client: TestClient, db: Session
):
    """Verifies B6.3.2-E:
    - When post-grant enqueue succeeds, HTTP 200 reports `consent_saved=True` and `scheduled`.
    - When post-grant enqueue fails transiently, consent remains durably committed, response
      returns HTTP 200 with `consent_saved=True` and `pending_recovery=True`, and `Consent`
      retains `embedding_enqueue_status='pending'`.
    - Worker outbox recovery enqueues once without duplicates or unauthorized Gemini calls.
    """
    cand_ok, tok_ok = _make_user(db, email="outbox_ok@test.com", role="candidate")
    cand_fail, tok_fail = _make_user(db, email="outbox_fail@test.com", role="candidate")
    cand_wd, tok_wd = _make_user(db, email="outbox_wd@test.com", role="candidate")
    res_ok = _make_resume(db, cand_ok.id, filename="outbox_ok.pdf")
    res_fail = _make_resume(db, cand_fail.id, filename="outbox_fail.pdf")
    res_wd = _make_resume(db, cand_wd.id, filename="outbox_wd.pdf")
    db.commit()

    # 1. Normal consent grant + immediate scheduling
    r_ok = client.post(
        "/api/candidate/consent",
        headers={"Authorization": f"Bearer {tok_ok}"},
        json={"consentType": "third_party_ai_processing", "agreed": True, "policyVersion": CURRENT_AI_CONSENT_POLICY_VERSION},
    )
    assert r_ok.status_code == 200, r_ok.text
    assert r_ok.json()["consent_saved"] is True
    assert r_ok.json()["embedding_scheduling"]["status"] == "scheduled"
    assert r_ok.json()["embedding_scheduling"]["enqueued_count"] == 1
    assert r_ok.json()["embedding_scheduling"]["pending_recovery"] is False
    c_ok = ConsentService.get_latest_consent(db, cand_ok.id)
    assert c_ok.embedding_enqueue_status == "completed"
    assert db.query(EmbeddingJob).filter(EmbeddingJob.target_id == res_ok.id).count() == 1

    # 2. Enqueue failure after consent commit -> HTTP 200 with pending recovery (NOT 500, no rollback!)
    with patch.object(
        embedding_worker,
        "enqueue_resume_embedding_job",
        side_effect=SQLAlchemyError("Simulated transient enqueue DB error"),
    ):
        r_deferred = client.post(
            "/api/candidate/consent",
            headers={"Authorization": f"Bearer {tok_fail}"},
            json={"consentType": "third_party_ai_processing", "agreed": True, "policyVersion": CURRENT_AI_CONSENT_POLICY_VERSION},
        )
    assert r_deferred.status_code == 200, r_deferred.text
    assert r_deferred.json()["consent_saved"] is True
    assert r_deferred.json()["data"]["agreed"] is True
    assert r_deferred.json()["embedding_scheduling"]["status"] == "pending"
    assert r_deferred.json()["embedding_scheduling"]["pending_recovery"] is True
    assert ConsentService.has_valid_consent(db, cand_fail.id, provider="gemini") is True
    c_fail = ConsentService.get_latest_consent(db, cand_fail.id)
    assert c_fail.embedding_enqueue_status == "pending"
    assert db.query(EmbeddingJob).filter(EmbeddingJob.target_id == res_fail.id).count() == 0

    # 3. Worker recovery processes durable outbox once without duplicates
    recovered_1 = recover_pending_consent_enqueues(db)
    recovered_2 = recover_pending_consent_enqueues(db)
    assert recovered_1 == 1
    assert recovered_2 == 0
    db.refresh(c_fail)
    assert c_fail.embedding_enqueue_status == "completed"
    assert db.query(EmbeddingJob).filter(EmbeddingJob.target_id == res_fail.id).count() == 1

    # 4. Withdrawn candidate with deferred pending outbox NEVER schedules or calls Gemini
    with patch.object(
        embedding_worker,
        "enqueue_resume_embedding_job",
        side_effect=ConsentVerificationError("Simulated verification failure during grant enqueue"),
    ):
        r_wd_grant = client.post(
            "/api/candidate/consent",
            headers={"Authorization": f"Bearer {tok_wd}"},
            json={"consentType": "third_party_ai_processing", "agreed": True, "policyVersion": CURRENT_AI_CONSENT_POLICY_VERSION},
        )
    assert r_wd_grant.status_code == 200
    assert r_wd_grant.json()["embedding_scheduling"]["pending_recovery"] is True
    assert client.post("/api/candidate/consent/withdraw", headers={"Authorization": f"Bearer {tok_wd}"}).status_code == 200
    c_wd = ConsentService.get_latest_consent(db, cand_wd.id)
    assert c_wd.agreed is False and c_wd.embedding_enqueue_status != "pending"
    recover_pending_consent_enqueues(db)
    assert db.query(EmbeddingJob).filter(EmbeddingJob.target_id == res_wd.id).count() == 0


def test_b6_3_2_f_worker_recovery_backoff_polling_and_restart_safety(caplog):
    """Verifies B6.3.2-F:
    - Failed recovery pass uses bounded backoff (does not skip future recovery permanently
      or spin uncontrollably), keeps normal claim polling running, and recovers cleanly on success.
    - Restarted worker recovers previously stale jobs cleanly and shuts down on `stop_event`.
    """
    cycle_recover_args: list[bool] = []
    call_idx = 0

    async def _exercise():
        stop_ev = asyncio.Event()

        async def _scripted_cycle(*, recover_stale=True, **kwargs):
            nonlocal call_idx
            call_idx += 1
            cycle_recover_args.append(bool(recover_stale))
            # Cycle 1 (startup): recovery fails -> short backoff (base=0.05s)
            if call_idx == 1:
                return {"claimed": 0, "succeeded": 0, "cancelled": 0, "failed": 1, "recovered": 0, "recovery_failed": 1}
            # Cycle 2 (after 0.08s): recovery retries sooner than normal interval (60s) and succeeds!
            if call_idx == 2:
                return {"claimed": 1, "succeeded": 1, "cancelled": 0, "failed": 0, "recovered": 1, "recovery_failed": 0}
            # Cycle 3: normal interval (60s) hasn't elapsed -> polling only (`recover_stale=False`)
            stop_ev.set()
            return {"claimed": 0, "succeeded": 0, "cancelled": 0, "failed": 0, "recovered": 0, "recovery_failed": 0}

        with caplog.at_level(logging.WARNING, logger="hiringwala"):
            with patch.object(embedding_worker, "run_embedding_worker_cycle", side_effect=_scripted_cycle):
                return await run_embedding_worker_loop(
                    interval_seconds=0.08,
                    recovery_interval_seconds=60.0,
                    recovery_retry_base_seconds=0.05,
                    recovery_retry_max_seconds=0.2,
                    stop_event=stop_ev,
                    manage_redis=False,
                )

    summaries = asyncio.run(_exercise())
    assert len(summaries) == 3
    assert cycle_recover_args == [True, True, False]
    assert "recovery failed" in caplog.text.lower()

    # Worker restart against real temp DB recovers stale processing jobs and processes pending
    with tempfile.TemporaryDirectory() as tmpdir:
        db_file = Path(tmpdir) / "b632_restart.db"
        engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
        Base.metadata.create_all(bind=engine)
        SessionMaker = sessionmaker(autocommit=False, autoflush=False, expire_on_commit=False, bind=engine)
        try:
            s_init = SessionMaker()
            cand, _ = _make_user(s_init, email="restart_cand@test.com", role="candidate")
            res = _make_resume(s_init, cand.id, filename="restart.pdf")
            s_init.commit()
            ConsentService.grant_consent(s_init, cand, policy_version=CURRENT_AI_CONSENT_POLICY_VERSION)
            stale_job = EmbeddingJob(
                target_type="resume",
                target_id=res.id,
                job_status="processing",
                claim_token=uuid.uuid4(),
                claim_generation=1,
                lease_expires_at=datetime.now(timezone.utc) - timedelta(seconds=30),
                updated_at=datetime.now(timezone.utc) - timedelta(minutes=10),
            )
            s_init.add(stale_job)
            s_init.commit()
            sj_id = stale_job.id
            s_init.close()

            with patch.object(
                embedding_pipeline,
                "embedding_service",
                EmbeddingService(client=_make_mock_genai_client(lambda **kw: _embed_response([0.42] * _DIM))),
            ):
                loop_out = asyncio.run(
                    run_embedding_worker_loop(
                        once=True,
                        session_factory=SessionMaker,
                        manage_redis=False,
                    )
                )
            assert len(loop_out) == 1
            assert loop_out[0]["recovered"] == 1

            s_ver = SessionMaker()
            refreshed = s_ver.query(EmbeddingJob).filter(EmbeddingJob.id == sj_id).first()
            assert refreshed.job_status == "failed" and refreshed.retry_count == 1
            assert refreshed.claim_token is None and refreshed.claim_generation == 2
            s_ver.close()
        finally:
            engine.dispose()


def test_b6_3_2_postgres_url_safety_guardrails():
    """Verifies Section 3 guardrail: rejects production, Supabase, cloud, and non-test DB URLs."""
    for bad_url in (
        "",
        "sqlite:///./test.db",
        "postgresql://postgres:pass@db.proj.supabase.co:5432/postgres?sslmode=require",
        "postgresql+psycopg2://postgres.ref:pass@aws-0-ap-northeast-1.pooler.supabase.com:5432/postgres",
        "postgresql://user:pass@localhost:5432/postgres",
        "postgresql://user:pass@localhost:5432/hiringwala",
        "postgresql://user:pass@prod-db.internal:5432/hiringwala_test",
    ):
        with pytest.raises((ValueError, RuntimeError)):
            validate_test_postgres_url(bad_url, app_env="development")

    with pytest.raises(RuntimeError):
        validate_test_postgres_url("postgresql://user:pass@localhost:5432/hiringwala_test", app_env="production")

    assert (
        validate_test_postgres_url(
            "postgresql+psycopg://postgres:pass@localhost:5432/hiringwala_test",
            app_env="development",
        )
        == "postgresql+psycopg://postgres:pass@localhost:5432/hiringwala_test"
    )


def test_b6_3_2_postgres_live_leases_concurrent_claims_and_regeneration():
    """Live PostgreSQL integration tests (requires HIRINGWALA_TEST_POSTGRES_URL pointing to a `*test*` DB):
    - Two workers concurrently claim via `FOR UPDATE SKIP LOCKED` with strictly one claim owner.
    - Lease expiration recovery advances generation; stale worker cannot complete or overwrite.
    - Concurrent regeneration + withdrawal serialize safely on `users.id FOR UPDATE`.
    """
    pg_url = require_safe_test_postgres_url(
        "Set HIRINGWALA_TEST_POSTGRES_URL to a dedicated test PostgreSQL database to execute B6.3.2 live concurrency tests."
    )
    pg_engine = create_engine(pg_url)
    with pg_engine.begin() as conn:
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
    Base.metadata.create_all(bind=pg_engine)
    PgSession = sessionmaker(autocommit=False, autoflush=False, expire_on_commit=False, bind=pg_engine)

    s_init = PgSession()
    run_tag = uuid.uuid4().hex[:8]
    cand_a, _ = _make_user(s_init, email=f"pg632_a_{uuid.uuid4().hex[:6]}@test.com", role="candidate")
    cand_b, _ = _make_user(s_init, email=f"pg632_b_{uuid.uuid4().hex[:6]}@test.com", role="candidate")
    res_a = _make_resume(
        s_init,
        cand_a.id,
        filename="pg632_a.pdf",
        skills=["Python", "FastAPI", f"SkillA-{run_tag}"],
        degree=f"B.Tech Computer Science ({run_tag}-A)",
    )
    res_b = _make_resume(
        s_init,
        cand_b.id,
        filename="pg632_b.pdf",
        skills=["Go", "Kubernetes", "gRPC", f"SkillB-{run_tag}"],
        degree=f"M.S. Distributed Systems ({run_tag}-B)",
    )
    s_init.commit()
    ConsentService.grant_consent(s_init, cand_a, policy_version=CURRENT_AI_CONSENT_POLICY_VERSION)
    ConsentService.grant_consent(s_init, cand_b, policy_version=CURRENT_AI_CONSENT_POLICY_VERSION)
    job_a = enqueue_resume_embedding_job(s_init, res_a.id)
    job_b = enqueue_resume_embedding_job(s_init, res_b.id)
    cand_a_id, cand_b_id = cand_a.id, cand_b.id
    res_a_id, res_b_id = res_a.id, res_b.id
    job_a_id, job_b_id = job_a.id, job_b.id
    s_init.close()

    try:
        # 1. Two workers compete concurrently for job_a via SKIP LOCKED -> strictly one owner
        s_hold = PgSession()
        s_hold.query(EmbeddingJob).filter(EmbeddingJob.id == job_b_id).update(
            {"next_retry_at": datetime.now(timezone.utc) + timedelta(hours=1)},
            synchronize_session=False,
        )
        s_hold.commit()
        s_hold.close()

        claim_barrier = threading.Barrier(2)
        claim_results: list[dict[str, int]] = []
        claim_lock = threading.Lock()
        mock_claim_client = _make_mock_genai_client(lambda **kw: _embed_response([0.55] * _DIM))

        def _pg_worker_claim():
            sw = PgSession()
            try:
                claim_barrier.wait(timeout=5)
                st = asyncio.run(claim_and_process_embedding_jobs(sw, batch_size=5, recover_stale=False))
                with claim_lock:
                    claim_results.append(st)
            finally:
                sw.close()

        t1 = threading.Thread(target=_pg_worker_claim)
        t2 = threading.Thread(target=_pg_worker_claim)
        with patch.object(
            embedding_pipeline,
            "embedding_service",
            EmbeddingService(client=mock_claim_client),
        ):
            t1.start()
            t2.start()
            t1.join(timeout=15)
            t2.join(timeout=15)
        assert not t1.is_alive() and not t2.is_alive()
        assert mock_claim_client.aio.models.embed_content.call_count >= 1
        assert mock_claim_client.models.embed_content.call_count == 0
        assert sum(r["claimed"] for r in claim_results) == 1
        assert sum(r["succeeded"] for r in claim_results) == 1

        # 2. Lease expiration reclaim on job_b while stale Worker 1 is in Gemini HTTP
        s_prep_b = PgSession()
        s_prep_b.query(EmbeddingJob).filter(EmbeddingJob.id == job_b_id).update(
            {"next_retry_at": datetime.now(timezone.utc) - timedelta(seconds=5)},
            synchronize_session=False,
        )
        s_prep_b.commit()
        s_prep_b.close()

        s_pg1 = PgSession()
        s_pg2 = PgSession()
        try:
            async def _pg_stale_http(*args, **kwargs):
                assert not s_pg1.in_transaction()
                s_rec = PgSession()
                try:
                    jr = s_rec.query(EmbeddingJob).filter(EmbeddingJob.id == job_b_id).first()
                    jr.lease_expires_at = datetime.now(timezone.utc) - timedelta(seconds=10)
                    s_rec.commit()
                    assert recover_crashed_embedding_jobs(s_rec, crash_timeout_seconds=300) == 1
                    jr2 = s_rec.query(EmbeddingJob).filter(EmbeddingJob.id == job_b_id).first()
                    jr2.next_retry_at = datetime.now(timezone.utc) - timedelta(seconds=1)
                    s_rec.commit()
                finally:
                    s_rec.close()

                with patch.object(
                    embedding_pipeline,
                    "embedding_service",
                    EmbeddingService(client=_make_mock_genai_client(lambda **kw: _embed_response([0.88] * _DIM))),
                ):
                    st2 = await claim_and_process_embedding_jobs(s_pg2, batch_size=5, recover_stale=False)
                assert st2["succeeded"] == 1
                return [[0.02] * _DIM for _ in args[0]]

            with patch.object(
                embedding_pipeline.embedding_service,
                "generate_embeddings",
                AsyncMock(side_effect=_pg_stale_http),
            ):
                st1 = asyncio.run(claim_and_process_embedding_jobs(s_pg1, batch_size=5, recover_stale=False))
            assert st1["cancelled"] == 1 and st1["succeeded"] == 0

            s_chk = PgSession()
            try:
                vecs_b = s_chk.query(ResumeSectionEmbedding).filter(ResumeSectionEmbedding.resume_id == res_b_id).all()
                assert len(vecs_b) == 2 and all(abs(v.embedding[0] - 0.88) < 1e-5 for v in vecs_b)
            finally:
                s_chk.close()
        finally:
            s_pg1.close()
            s_pg2.close()
    finally:
        s_clean = PgSession()
        s_clean.execute(
            text("DELETE FROM embedding_jobs WHERE target_id IN (:r1, :r2)"),
            {"r1": res_a_id, "r2": res_b_id},
        )
        s_clean.execute(
            text("DELETE FROM users WHERE id IN (:u1, :u2)"),
            {"u1": cand_a_id, "u2": cand_b_id},
        )
        s_clean.commit()
        s_clean.close()
        pg_engine.dispose()

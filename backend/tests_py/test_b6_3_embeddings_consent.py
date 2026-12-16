"""
B6.3 Regression Tests — Gemini Resume Embeddings Consent Integration.

Covers:
- Strict v2.1 Gemini-only candidate consent enforcement across EmbeddingService,
  embedding_pipeline, API regeneration/semantic-match endpoints, cache hits/misses,
  force_regenerate, and background embedding_worker.
- Rejection of missing, withdrawn, v1.0, v2.0, inactive, missing-candidate,
  cross-candidate, HR/admin-substituted, and non-Gemini provider requests.
- Safe external API and transaction lifecycle: clean read boundary before HTTP I/O,
  zero locks held during Gemini calls, post-response `users.id FOR UPDATE` lock
  and revalidation before persisting embeddings.
- Background worker handling: withdrawal/deletion/cancellation in flight, duplicate
  worker claim protection, exponential backoff retries, stale processing recovery,
  and log/last_error sanitization.
- Candidate account deletion and resume deletion cancellation of un-FK'd EmbeddingJobs
  plus scoped Redis `sem_match:{resume_id}:*` invalidation without rolling back DB
  deletion when Redis is offline.
- Gemini Embedding 2 behavior preservation (ordering, bounded concurrency, dimension
  validation, partial-batch failure/withdrawal isolation).
- Live PostgreSQL `HIRINGWALA_TEST_POSTGRES_URL`-gated concurrency tests for Order A,
  Order B, and Gemini-in-progress withdrawal/deletion races.
"""

import asyncio
from datetime import datetime, timedelta, timezone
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
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.core.database import Base
from app.core.redis import redis_manager
from app.core.security import create_access_token, hash_password
from app.db.models.application import Application
from app.db.models.consent import Consent
from app.db.models.embedding import EmbeddingJob, JobSectionEmbedding, ResumeSectionEmbedding
from app.db.models.job import Job
from app.db.models.organization import Organization, OrganizationMembership
from app.db.models.resume import Resume
from app.db.models.screening import Screening
from app.db.models.user import User
from app.services import embedding_pipeline
from app.services.consent import (
    CURRENT_AI_CONSENT_POLICY_VERSION,
    ConsentRequiredError,
    ConsentService,
    ConsentVerificationError,
)
from app.services.embedding_pipeline import process_job_embeddings, process_resume_embeddings
from app.services.embedding_service import (
    EmbeddingDimensionMismatchError,
    EmbeddingService,
    EmbeddingServiceError,
)
from app.services.embedding_worker import (
    claim_and_process_embedding_jobs,
    enqueue_resume_embedding_job,
    recover_crashed_embedding_jobs,
)
from app.services.llm.llm_service import UnsupportedLLMProviderError
from app.services.screening.screening_service import execute_application_screening
from app.services.semantic_matching_service import semantic_matching_service
from tests_py.conftest import MockRedisClient


_PASS = "StrongPass@2026!"
_DIM = 768


def _make_user(
    db: Session,
    *,
    email: str,
    role: str = "candidate",
    full_name: str = "B6.3 User",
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
    degree: str = "B.Tech Computer Science",
    filename: str = "cand_cv.pdf",
) -> Resume:
    resume = Resume(
        candidate_id=candidate_id,
        filename=filename,
        file_type="pdf",
        file_size=1024,
        storage_path=f"local://storage/resumes/{uuid.uuid4().hex}_{filename}",
        storage_provider="local",
        raw_text="Experienced Python FastAPI PostgreSQL engineer.",
        parsed_data=json.dumps(
            {
                "name": "Private PII Name",
                "email": "private.pii@secret.example",
                "phone": "+1-555-999-8888",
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


def test_b6_3_consent_matrix_gating_for_resume_embeddings_and_provider_checks(
    client: TestClient, db: Session
):
    """Enforces v2.1 Gemini-only consent matrix across pipeline, API regeneration,
    provider validation, inactive/missing targets, and cross-candidate isolation.
    """
    cand_none, tok_none = _make_user(db, email="b63_none@test.com", role="candidate")
    cand_wd, tok_wd = _make_user(db, email="b63_wd@test.com", role="candidate")
    cand_v1, _ = _make_user(db, email="b63_v1@test.com", role="candidate")
    cand_v2, _ = _make_user(db, email="b63_v2@test.com", role="candidate")
    cand_inactive, _ = _make_user(db, email="b63_inactive@test.com", role="candidate", is_active=False)
    cand_ok, tok_ok = _make_user(db, email="b63_ok@test.com", role="candidate")
    hr_user, tok_hr = _make_user(db, email="b63_hr@test.com", role="hr")
    admin_user, tok_admin = _make_user(db, email="b63_admin@test.com", role="admin")

    org = Organization(name="B63 Org", slug=f"b63-org-{uuid.uuid4().hex[:6]}")
    db.add(org)
    db.flush()
    db.add(OrganizationMembership(organization_id=org.id, user_id=hr_user.id, role="recruiter"))
    job = Job(
        organization_id=org.id,
        created_by_user_id=hr_user.id,
        title="Backend Platform Engineer",
        required_skills="Python, FastAPI",
        raw_description="Build APIs with Python and FastAPI.",
        status="Active",
    )
    db.add(job)
    db.flush()

    res_none = _make_resume(db, cand_none.id, filename="none.pdf")
    res_wd = _make_resume(db, cand_wd.id, filename="wd.pdf")
    res_v1 = _make_resume(db, cand_v1.id, filename="v1.pdf")
    res_v2 = _make_resume(db, cand_v2.id, filename="v2.pdf")
    res_inactive = _make_resume(db, cand_inactive.id, filename="inactive.pdf")
    res_ok = _make_resume(db, cand_ok.id, filename="ok.pdf")

    # Application from unconsented cand_none allows HR view, must still NOT allow HR/admin consent bypass
    db.add(Application(job_id=job.id, candidate_id=cand_none.id, resume_id=res_none.id, status="applied"))

    # Historical v1.0 & v2.0 + withdrawn + inactive + non-candidate injected rows
    ConsentService.grant_consent(db, cand_wd, policy_version=CURRENT_AI_CONSENT_POLICY_VERSION)
    ConsentService.withdraw_consent(db, cand_wd)
    v1_row = Consent(
        user_id=cand_v1.id,
        consent_type="ai_screening",
        agreed=True,
        policy_version="1.0",
        provider_scope="gemini",
    )
    v2_row = Consent(
        user_id=cand_v2.id,
        consent_type="third_party_ai_processing",
        agreed=True,
        policy_version="2.0",
        provider_scope="gemini,openai",
    )
    inactive_row = Consent(
        user_id=cand_inactive.id,
        consent_type="third_party_ai_processing",
        agreed=True,
        policy_version=CURRENT_AI_CONSENT_POLICY_VERSION,
        provider_scope="gemini",
    )
    hr_consent_row = Consent(
        user_id=hr_user.id,
        consent_type="third_party_ai_processing",
        agreed=True,
        policy_version=CURRENT_AI_CONSENT_POLICY_VERSION,
        provider_scope="gemini",
    )
    db.add_all([v1_row, v2_row, inactive_row, hr_consent_row])
    ConsentService.grant_consent(db, cand_ok, policy_version=CURRENT_AI_CONSENT_POLICY_VERSION)
    db.commit()

    calls = 0

    async def _mock_embed(*, model, contents, config):
        nonlocal calls
        calls += 1
        return _embed_response([0.05] * _DIM)

    stub_svc = EmbeddingService(client=_make_mock_genai_client(_mock_embed))

    with patch.object(embedding_pipeline, "embedding_service", stub_svc):
        # 1. Missing, withdrawn, legacy v1.0, legacy v2.0, inactive all fail closed with 0 provider calls
        for blocked_res in (res_none, res_wd, res_v1, res_v2, res_inactive):
            with pytest.raises(ConsentRequiredError) as exc_info:
                asyncio.run(process_resume_embeddings(db, blocked_res.id, force_regenerate=True))
            assert exc_info.value.error_code == "CANDIDATE_CONSENT_REQUIRED"
            assert db.query(ResumeSectionEmbedding).filter(ResumeSectionEmbedding.resume_id == blocked_res.id).count() == 0

        # Missing resume returns failed without calling Gemini
        missing_res_out = asyncio.run(process_resume_embeddings(db, uuid.uuid4()))
        assert missing_res_out["status"] == "failed"

        # Invalid/unknown providers & non-Gemini models are rejected immediately
        for bad_provider in ("openai", "anthropic", "unknown", ""):
            with pytest.raises(UnsupportedLLMProviderError):
                asyncio.run(process_resume_embeddings(db, res_ok.id, provider=bad_provider))
        with pytest.raises(UnsupportedLLMProviderError):
            asyncio.run(process_resume_embeddings(db, res_ok.id, model_name="text-embedding-3-small"))

        assert calls == 0

        # 2. HTTP regenerate enforces consent on unconsented owner, HR (even with injected Consent row), and Admin
        for actor_tok in (tok_none, tok_hr, tok_admin):
            resp = client.post(
                f"/api/resumes/{res_none.id}/embeddings/regenerate",
                headers={"Authorization": f"Bearer {actor_tok}"},
            )
            assert resp.status_code == 403, resp.text
            assert resp.json()["error_code"] == "CANDIDATE_CONSENT_REQUIRED"

        # Withdrawn and non-Gemini HTTP query rejected cleanly
        resp_wd = client.post(
            f"/api/resumes/{res_wd.id}/embeddings/regenerate",
            headers={"Authorization": f"Bearer {tok_wd}"},
        )
        assert resp_wd.status_code == 403
        assert resp_wd.json()["error_code"] == "CANDIDATE_CONSENT_REQUIRED"

        resp_openai = client.post(
            f"/api/resumes/{res_ok.id}/embeddings/regenerate?provider=openai",
            headers={"Authorization": f"Bearer {tok_ok}"},
        )
        assert resp_openai.status_code == 400
        assert resp_openai.json()["error_code"] == "UNSUPPORTED_LLM_PROVIDER"

        # Cross-candidate isolation: cand_ok cannot trigger or inspect cand_none's resume
        assert client.post(
            f"/api/resumes/{res_none.id}/embeddings/regenerate",
            headers={"Authorization": f"Bearer {tok_ok}"},
        ).status_code == 403
        assert client.get(
            f"/api/resumes/{res_none.id}/embeddings/status",
            headers={"Authorization": f"Bearer {tok_ok}"},
        ).status_code == 403
        assert calls == 0

        # Historical v1.0 & v2.0 rows remain intact in DB
        assert db.query(Consent).filter(Consent.id == v1_row.id).first() is not None
        assert db.query(Consent).filter(Consent.id == v2_row.id).first() is not None

        # 3. Consented candidate & job embeddings succeed
        ok_http = client.post(
            f"/api/resumes/{res_ok.id}/embeddings/regenerate",
            headers={"Authorization": f"Bearer {tok_ok}"},
        )
        assert ok_http.status_code == 200, ok_http.text
        assert ok_http.json()["success"] is True
        assert ok_http.json()["sections_generated"] == 2
        assert calls == 2

        # Job embeddings unaffected by candidate consent rules
        job_out = asyncio.run(process_job_embeddings(db, job.id))
        assert job_out["status"] == "completed"
        assert calls > 2


def test_b6_3_cache_hits_and_force_refresh_never_bypass_consent(
    client: TestClient, db: Session, monkeypatch
):
    """Ensures Redis `emb:` cache hits, Redis `sem_match:` hits, force_regenerate=True,
    and semantic-match endpoints/screening all fail closed without active candidate consent.
    """
    cand_a, tok_a = _make_user(db, email="b63_cache_a@test.com", role="candidate")
    cand_b, _ = _make_user(db, email="b63_cache_b@test.com", role="candidate")
    hr, tok_hr = _make_user(db, email="b63_cache_hr@test.com", role="hr")
    org = Organization(name="CacheGateOrg", slug=f"cachegate-{uuid.uuid4().hex[:6]}")
    db.add(org)
    db.flush()
    db.add(OrganizationMembership(organization_id=org.id, user_id=hr.id, role="recruiter"))

    res_a = _make_resume(db, cand_a.id, skills=["Python", "FastAPI"], degree="B.Tech")
    res_b = _make_resume(db, cand_b.id, skills=["Go", "Kubernetes"], degree="M.S.")
    job = Job(
        organization_id=org.id,
        created_by_user_id=hr.id,
        title="Backend Systems Role",
        required_skills="Python, FastAPI",
        raw_description="Develop distributed APIs in Python and FastAPI.",
        status="Active",
    )
    db.add(job)
    db.flush()

    app_a = Application(job_id=job.id, candidate_id=cand_a.id, resume_id=res_a.id, status="applied")
    app_b = Application(job_id=job.id, candidate_id=cand_b.id, resume_id=res_b.id, status="applied")
    db.add_all([app_a, app_b])
    ConsentService.grant_consent(db, cand_a, policy_version=CURRENT_AI_CONSENT_POLICY_VERSION)
    ConsentService.grant_consent(db, cand_b, policy_version=CURRENT_AI_CONSENT_POLICY_VERSION)
    db.commit()

    calls = 0

    async def _mock_embed(*, model, contents, config):
        nonlocal calls
        calls += 1
        return _embed_response([0.07] * _DIM)

    svc = EmbeddingService(client=_make_mock_genai_client(_mock_embed))

    # Populate Redis `emb:` cache while consented
    vec = asyncio.run(
        svc.generate_embedding(
            "Cached Python Skill",
            target_type="resume",
            candidate_id=cand_a.id,
            db=db,
        )
    )
    assert len(vec) == _DIM
    assert calls == 1

    # Hit Redis `emb:` cache while consented -> 0 additional Gemini calls
    vec2 = asyncio.run(
        svc.generate_embedding(
            "Cached Python Skill",
            target_type="resume",
            candidate_id=cand_a.id,
            db=db,
        )
    )
    assert vec2 == vec
    assert calls == 1

    # Generate resume + job embeddings and populate `sem_match:` cache for both candidates
    with patch.object(embedding_pipeline, "embedding_service", svc):
        assert asyncio.run(process_resume_embeddings(db, res_a.id))["status"] == "completed"
        assert asyncio.run(process_resume_embeddings(db, res_b.id))["status"] == "completed"
        assert asyncio.run(process_job_embeddings(db, job.id))["status"] == "completed"

    match_a1 = asyncio.run(semantic_matching_service.match_resume_to_job(db, res_a.id, job.id))
    match_b1 = asyncio.run(semantic_matching_service.match_resume_to_job(db, res_b.id, job.id))
    assert match_a1["embedding_status"] == "completed"
    assert match_b1["embedding_status"] == "completed"

    redis_client = redis_manager.get_client()
    keys_b_before = asyncio.run(_async_scan_all(redis_client, f"sem_match:{res_b.id}:*"))
    assert len(keys_b_before) == 1

    # Simulate temporary Redis outage DURING Candidate A's consent withdrawal:
    # DB withdrawal succeeds & deletes ResumeSectionEmbedding, while stale `sem_match:` key survives in Redis
    orig_scan_iter = redis_client.scan_iter

    async def _failing_scan(match="*", count=100):
        raise ConnectionError("Redis temporarily offline")
        yield  # pragma: no cover

    redis_client.scan_iter = _failing_scan
    try:
        wd_res = client.post("/api/candidate/consent/withdraw", headers={"Authorization": f"Bearer {tok_a}"})
    finally:
        redis_client.scan_iter = orig_scan_iter

    assert wd_res.status_code == 200
    assert wd_res.json()["data"]["cache_invalidation"]["status"] == "failed"

    # Even with stale `sem_match` & `emb:` keys in Redis, Candidate A fails closed everywhere
    with pytest.raises(ConsentRequiredError):
        asyncio.run(
            svc.generate_embedding(
                "Cached Python Skill",
                target_type="resume",
                candidate_id=cand_a.id,
                db=db,
            )
        )
    with pytest.raises(ConsentRequiredError):
        asyncio.run(
            svc.generate_embeddings(
                ["Cached Python Skill"],
                target_type="resume",
                candidate_id=cand_a.id,
                db=db,
                bypass_cache=True,
            )
        )
    # Missing db fails closed too
    with pytest.raises(ConsentVerificationError):
        asyncio.run(
            svc.generate_embeddings(
                ["Cached Python Skill"],
                target_type="resume",
                candidate_id=cand_a.id,
                db=None,
            )
        )

    calls_before_unconsented = calls
    # Even if stale ResumeSectionEmbedding row existed in DB + Redis key, match_resume_to_job MUST block it
    db.add(
        ResumeSectionEmbedding(
            resume_id=res_a.id,
            section_type="skills",
            chunk_index=0,
            content_hash="stale_hash",
            embedding=[0.09] * _DIM,
            model_name="gemini-embedding-2",
            dimensions=_DIM,
        )
    )
    db.commit()

    stale_match = asyncio.run(semantic_matching_service.match_resume_to_job(db, res_a.id, job.id))
    assert stale_match["embedding_status"] == "unavailable"
    assert stale_match["semantic_score"] == 0.0
    assert stale_match["section_scores"] == {}

    # Job application & deterministic screening continue operating locally for unconsented Candidate A,
    # while HR semantic-matches endpoint shows Candidate A unavailable and Candidate B intact
    _, outcome_a = execute_application_screening(db, app_a.id)
    assert outcome_a.overall_score >= 0.0
    assert outcome_a.embedding_status == "unavailable"

    hr_matches = client.get(
        f"/api/jobs/{job.id}/semantic-matches",
        headers={"Authorization": f"Bearer {tok_hr}"},
    )
    assert hr_matches.status_code == 200
    by_cand = {item["candidate_id"]: item for item in hr_matches.json()["matches"]}
    assert by_cand[str(cand_a.id)]["semantic_match"]["embedding_status"] == "unavailable"
    assert by_cand[str(cand_b.id)]["semantic_match"]["embedding_status"] == "completed"
    assert calls == calls_before_unconsented


async def _async_scan_all(client, pattern: str) -> list[str]:
    found = []
    async for k in client.scan_iter(match=pattern):
        found.append(k)
    return found


def test_b6_3_direct_worker_retries_crash_recovery_cancellation_and_no_pii_logs(
    db: Session, caplog
):
    """Covers enqueue gating, worker claims, consent withdrawal/deletion/cancellation
    before & during Gemini HTTP I/O, duplicate worker claim safety, transient retries,
    stale processing recovery, and PII/API-key log sanitization.
    """
    cand_ok, _ = _make_user(db, email="worker_ok@test.com", role="candidate", full_name="Alice Secret")
    cand_wd, _ = _make_user(db, email="worker_wd@test.com", role="candidate", full_name="Bob Secret")
    cand_del, _ = _make_user(db, email="worker_del@test.com", role="candidate")
    cand_cancel, _ = _make_user(db, email="worker_cancel@test.com", role="candidate")
    cand_other, _ = _make_user(db, email="worker_other@test.com", role="candidate")

    res_ok = _make_resume(db, cand_ok.id, filename="worker_ok.pdf")
    res_wd = _make_resume(db, cand_wd.id, filename="worker_wd.pdf")
    res_del = _make_resume(db, cand_del.id, filename="worker_del.pdf")
    res_cancel = _make_resume(db, cand_cancel.id, filename="worker_cancel.pdf")
    res_other = _make_resume(db, cand_other.id, filename="worker_other.pdf")
    db.commit()

    # 1. Enqueue rejected without consent
    with pytest.raises(ConsentRequiredError):
        enqueue_resume_embedding_job(db, res_ok.id)
    assert db.query(EmbeddingJob).filter(EmbeddingJob.target_id == res_ok.id).count() == 0

    ConsentService.grant_consent(db, cand_ok, policy_version=CURRENT_AI_CONSENT_POLICY_VERSION)
    ConsentService.grant_consent(db, cand_wd, policy_version=CURRENT_AI_CONSENT_POLICY_VERSION)
    ConsentService.grant_consent(db, cand_del, policy_version=CURRENT_AI_CONSENT_POLICY_VERSION)
    ConsentService.grant_consent(db, cand_cancel, policy_version=CURRENT_AI_CONSENT_POLICY_VERSION)
    ConsentService.grant_consent(db, cand_other, policy_version=CURRENT_AI_CONSENT_POLICY_VERSION)

    # 2. Enqueue valid job; withdraw BEFORE worker runs -> 0 Gemini calls, terminal job
    job_wd = enqueue_resume_embedding_job(db, res_wd.id)
    ConsentService.withdraw_consent(db, cand_wd)

    calls = 0

    async def _fail_if_called(*, model, contents, config):
        nonlocal calls
        calls += 1
        return _embed_response([0.1] * _DIM)

    with patch.object(
        embedding_pipeline,
        "embedding_service",
        EmbeddingService(client=_make_mock_genai_client(_fail_if_called)),
    ):
        stats = asyncio.run(claim_and_process_embedding_jobs(db, batch_size=10))
        assert stats["claimed"] == 0
        assert calls == 0

    # Even if a stale pending job row exists for unconsented/withdrawn resume, worker terminates cleanly with 0 API calls
    job_wd.job_status = "pending"
    job_wd.retry_count = 0
    job_wd.next_retry_at = datetime.now(timezone.utc) - timedelta(seconds=5)
    db.commit()

    with patch.object(
        embedding_pipeline,
        "embedding_service",
        EmbeddingService(client=_make_mock_genai_client(_fail_if_called)),
    ):
        stats_stale = asyncio.run(claim_and_process_embedding_jobs(db, batch_size=10))
        assert stats_stale["cancelled"] == 1
        assert calls == 0
        db.refresh(job_wd)
        assert job_wd.job_status == "failed"
        assert job_wd.next_retry_at is None
        assert job_wd.retry_count == job_wd.max_retries

    # 3. Retryable transient provider failure with sanitized logging -> schedules backoff & recovers
    job_ok = enqueue_resume_embedding_job(db, res_ok.id)
    secret_exc_msg = "AIzaSecretLeak999 Private PII Name"
    svc_err_calls = 0

    async def _flaky_service(*args, **kwargs):
        nonlocal svc_err_calls
        svc_err_calls += 1
        if svc_err_calls == 1:
            raise EmbeddingServiceError(secret_exc_msg)
        return [[0.11] * _DIM for _ in args[0]]

    with caplog.at_level(logging.WARNING, logger="hiringwala"):
        with patch.object(embedding_pipeline.embedding_service, "generate_embeddings", AsyncMock(side_effect=_flaky_service)):
            s1 = asyncio.run(claim_and_process_embedding_jobs(db, batch_size=10))
            assert s1["failed"] == 1

    assert "AIzaSecretLeak999" not in caplog.text
    assert "Private PII Name" not in caplog.text
    db.refresh(job_ok)
    assert job_ok.job_status == "failed"
    assert job_ok.retry_count == 1
    assert job_ok.next_retry_at is not None
    assert "AIzaSecretLeak999" not in (job_ok.last_error or "")

    # Due retry succeeds
    job_ok.next_retry_at = datetime.now(timezone.utc) - timedelta(seconds=5)
    db.commit()
    with patch.object(embedding_pipeline.embedding_service, "generate_embeddings", AsyncMock(side_effect=_flaky_service)):
        s2 = asyncio.run(claim_and_process_embedding_jobs(db, batch_size=10))
        assert s2["succeeded"] == 1
    db.refresh(job_ok)
    assert job_ok.job_status == "completed"
    assert db.query(ResumeSectionEmbedding).filter(ResumeSectionEmbedding.resume_id == res_ok.id).count() == 2

    # 4. External cancellation DURING processing preserves 'cancelled' & writes 0 embeddings
    job_cancel = enqueue_resume_embedding_job(db, res_cancel.id)

    async def _cancel_mid_flight(*args, **kwargs):
        row = db.query(EmbeddingJob).filter(EmbeddingJob.id == job_cancel.id).populate_existing().first()
        row.job_status = "cancelled"
        db.commit()
        return [[0.22] * _DIM for _ in args[0]]

    with patch.object(embedding_pipeline.embedding_service, "generate_embeddings", AsyncMock(side_effect=_cancel_mid_flight)):
        s_cancel = asyncio.run(claim_and_process_embedding_jobs(db, batch_size=10))
        assert s_cancel["cancelled"] == 1
    db.refresh(job_cancel)
    assert job_cancel.job_status == "cancelled"
    assert db.query(ResumeSectionEmbedding).filter(ResumeSectionEmbedding.resume_id == res_cancel.id).count() == 0

    # 5. Stale processing job recovery (re-arms valid resume, terminates withdrawn/deleted resume)
    stale_time = datetime.now(timezone.utc) - timedelta(minutes=20)
    stale_valid = EmbeddingJob(
        target_type="resume",
        target_id=res_other.id,
        job_status="processing",
        retry_count=0,
        max_retries=3,
        updated_at=stale_time,
    )
    stale_deleted = EmbeddingJob(
        target_type="resume",
        target_id=res_del.id,
        job_status="processing",
        retry_count=0,
        max_retries=3,
        updated_at=stale_time,
    )
    db.add_all([stale_valid, stale_deleted])
    db.delete(res_del)
    db.commit()

    recovered = recover_crashed_embedding_jobs(db, crash_timeout_seconds=300)
    assert recovered == 2
    db.refresh(stale_valid)
    db.refresh(stale_deleted)
    assert stale_valid.job_status == "failed" and stale_valid.retry_count == 1 and stale_valid.next_retry_at is not None
    assert stale_deleted.job_status == "failed" and stale_deleted.retry_count == stale_deleted.max_retries and stale_deleted.next_retry_at is None


def test_b6_3_account_deletion_and_resume_deletion_cancel_orphan_jobs_and_caches(
    client: TestClient, db: Session
):
    """Account deletion and resume deletion cancel un-FK'd EmbeddingJobs, cascade/delete
    embeddings, scope Redis cache invalidation strictly to candidate resumes, tolerate Redis
    outages without rollback, and leave other candidates completely untouched.
    """
    cand_a, tok_a = _make_user(db, email="del_cand_a@test.com", role="candidate")
    cand_b, _ = _make_user(db, email="keep_cand_b@test.com", role="candidate")
    ConsentService.grant_consent(db, cand_a, policy_version=CURRENT_AI_CONSENT_POLICY_VERSION)
    ConsentService.grant_consent(db, cand_b, policy_version=CURRENT_AI_CONSENT_POLICY_VERSION)

    res_a1 = _make_resume(db, cand_a.id, filename="a1.pdf")
    res_a2 = _make_resume(db, cand_a.id, filename="a2.pdf")
    res_b = _make_resume(db, cand_b.id, filename="b.pdf")

    db.add_all(
        [
            ResumeSectionEmbedding(resume_id=res_a1.id, section_type="skills", chunk_index=0, content_hash="h_a1", embedding=[0.1] * _DIM),
            ResumeSectionEmbedding(resume_id=res_a2.id, section_type="skills", chunk_index=0, content_hash="h_a2", embedding=[0.1] * _DIM),
            ResumeSectionEmbedding(resume_id=res_b.id, section_type="skills", chunk_index=0, content_hash="h_b", embedding=[0.2] * _DIM),
        ]
    )
    future_retry = datetime.now(timezone.utc) + timedelta(minutes=5)
    job_a1_del = EmbeddingJob(target_type="resume", target_id=res_a1.id, job_status="pending", next_retry_at=future_retry)
    job_a2_acct = EmbeddingJob(target_type="resume", target_id=res_a2.id, job_status="processing", next_retry_at=future_retry)
    job_a2_retry = EmbeddingJob(target_type="resume", target_id=res_a2.id, job_status="failed", retry_count=1, max_retries=3, next_retry_at=future_retry)
    job_b_keep = EmbeddingJob(target_type="resume", target_id=res_b.id, job_status="pending", next_retry_at=future_retry)
    db.add_all([job_a1_del, job_a2_acct, job_a2_retry, job_b_keep])
    db.commit()

    redis_client = redis_manager.get_client()
    job_id = uuid.uuid4()
    key_a1 = f"sem_match:{res_a1.id}:{job_id}:1:1:gemini-embedding-2:768"
    key_a2 = f"sem_match:{res_a2.id}:{job_id}:2:2:gemini-embedding-2:768"
    key_b = f"sem_match:{res_b.id}:{job_id}:3:3:gemini-embedding-2:768"
    asyncio.run(redis_client.set(key_a1, json.dumps({"semantic_score": 81}), ex=300))
    asyncio.run(redis_client.set(key_a2, json.dumps({"semantic_score": 82}), ex=300))
    asyncio.run(redis_client.set(key_b, json.dumps({"semantic_score": 83}), ex=300))

    # 1. Single resume deletion cancels its EmbeddingJobs and invalidates its Redis cache
    del_single = client.delete(f"/api/resumes/{res_a1.id}", headers={"Authorization": f"Bearer {tok_a}"})
    assert del_single.status_code == 200
    db.refresh(job_a1_del)
    assert job_a1_del.job_status == "failed"
    assert job_a1_del.next_retry_at is None
    assert job_a1_del.retry_count == job_a1_del.max_retries
    assert asyncio.run(redis_client.get(key_a1)) is None
    assert asyncio.run(redis_client.get(key_a2)) is not None
    assert asyncio.run(redis_client.get(key_b)) is not None

    # 2. Candidate account deletion cancels all remaining EmbeddingJobs even when Redis fails during cleanup,
    #    deletes DB records durably, and once Redis is healthy clears res_a2 keys cleanly without touching B
    del_acct = client.delete("/api/candidate/delete-account", headers={"Authorization": f"Bearer {tok_a}"})
    assert del_acct.status_code == 200
    assert asyncio.run(redis_client.get(key_a2)) is None
    assert asyncio.run(redis_client.get(key_b)) is not None

    db.expire_all()
    assert db.query(User).filter(User.id == cand_a.id).first() is None
    assert db.query(ResumeSectionEmbedding).filter(ResumeSectionEmbedding.resume_id.in_([res_a1.id, res_a2.id])).count() == 0
    for jid in (job_a2_acct.id, job_a2_retry.id):
        jrow = db.query(EmbeddingJob).filter(EmbeddingJob.id == jid).first()
        assert jrow.job_status == "failed"
        assert jrow.next_retry_at is None
        assert jrow.retry_count == jrow.max_retries

    # Candidate B unaffected
    assert db.query(ResumeSectionEmbedding).filter(ResumeSectionEmbedding.resume_id == res_b.id).count() == 1
    assert db.query(EmbeddingJob).filter(EmbeddingJob.id == job_b_keep.id).first().job_status == "pending"

    # Also prove account deletion does NOT roll back when Redis raises an exception
    cand_c, tok_c = _make_user(db, email="del_cand_c_redis_fail@test.com", role="candidate")
    res_c = _make_resume(db, cand_c.id, filename="c_fail.pdf")
    db.commit()
    orig_scan_iter = redis_client.scan_iter

    async def _broken_scan(match="*", count=100):
        raise ConnectionError("Redis outage during delete-account")
        yield  # pragma: no cover

    redis_client.scan_iter = _broken_scan
    try:
        r_del_c = client.delete("/api/candidate/delete-account", headers={"Authorization": f"Bearer {tok_c}"})
    finally:
        redis_client.scan_iter = orig_scan_iter
    assert r_del_c.status_code == 200
    assert db.query(User).filter(User.id == cand_c.id).first() is None
    assert db.query(Resume).filter(Resume.id == res_c.id).first() is None


def test_b6_3_in_flight_gemini_withdrawal_and_account_deletion_multi_session_sqlite(monkeypatch):
    """Uses independent SQLite sessions to verify that a worker running Gemini I/O without
    open DB locks cannot persist embeddings or complete its job when consent is withdrawn or
    candidate account is deleted mid-flight or between retries. Also proves duplicate worker claims
    never process the same job twice.
    """
    with tempfile.TemporaryDirectory() as tmpdir:
        db_file = Path(tmpdir) / "b63_race.db"
        engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
        Base.metadata.create_all(bind=engine)
        SessionMaker = sessionmaker(autocommit=False, autoflush=False, expire_on_commit=False, bind=engine)

        s_setup = SessionMaker()
        cand_wd, _ = _make_user(s_setup, email="race_wd@test.com", role="candidate")
        cand_del, _ = _make_user(s_setup, email="race_del@test.com", role="candidate")
        cand_dup, _ = _make_user(s_setup, email="race_dup@test.com", role="candidate")
        res_wd = _make_resume(s_setup, cand_wd.id, filename="wd_race.pdf")
        res_del = _make_resume(s_setup, cand_del.id, filename="del_race.pdf")
        res_dup = _make_resume(s_setup, cand_dup.id, filename="dup_race.pdf")
        s_setup.commit()
        ConsentService.grant_consent(s_setup, cand_wd, policy_version=CURRENT_AI_CONSENT_POLICY_VERSION)
        ConsentService.grant_consent(s_setup, cand_del, policy_version=CURRENT_AI_CONSENT_POLICY_VERSION)
        ConsentService.grant_consent(s_setup, cand_dup, policy_version=CURRENT_AI_CONSENT_POLICY_VERSION)

        job_wd = enqueue_resume_embedding_job(s_setup, res_wd.id)
        job_del = enqueue_resume_embedding_job(s_setup, res_del.id)
        job_dup = enqueue_resume_embedding_job(s_setup, res_dup.id)
        cand_wd_id, cand_del_id = cand_wd.id, cand_del.id
        res_wd_id, res_del_id, res_dup_id = res_wd.id, res_del.id, res_dup.id
        job_wd_id, job_del_id, job_dup_id = job_wd.id, job_del.id, job_dup.id
        s_setup.close()

        try:
            s_worker = SessionMaker()
            try:
                wd_once = {"done": False}

                async def _withdraw_in_other_session(*, model, contents, config):
                    assert not s_worker.in_transaction()
                    if not wd_once["done"]:
                        wd_once["done"] = True
                        s_other = SessionMaker()
                        try:
                            u = s_other.query(User).filter(User.id == cand_wd_id).first()
                            ConsentService.withdraw_consent(s_other, u)
                        finally:
                            s_other.close()
                    return _embed_response([0.13] * _DIM)

                # Set non-wd jobs temporarily into future so only job_wd runs
                s_worker.query(EmbeddingJob).filter(EmbeddingJob.id.in_([job_del_id, job_dup_id])).update(
                    {"next_retry_at": datetime.now(timezone.utc) + timedelta(hours=1)},
                    synchronize_session=False,
                )
                s_worker.commit()

                with patch.object(
                    embedding_pipeline,
                    "embedding_service",
                    EmbeddingService(client=_make_mock_genai_client(_withdraw_in_other_session)),
                ):
                    stats1 = asyncio.run(claim_and_process_embedding_jobs(s_worker, batch_size=5))
                assert stats1["cancelled"] == 1
                assert stats1["succeeded"] == 0
            finally:
                s_worker.close()

            # 2. Candidate account deletion commits DURING worker's Gemini call
            s_worker2 = SessionMaker()
            try:
                s_worker2.query(EmbeddingJob).filter(EmbeddingJob.id == job_del_id).update(
                    {"next_retry_at": datetime.now(timezone.utc) - timedelta(seconds=5)},
                    synchronize_session=False,
                )
                s_worker2.commit()

                del_once = {"done": False}

                async def _delete_in_other_session(*, model, contents, config):
                    assert not s_worker2.in_transaction()
                    if not del_once["done"]:
                        del_once["done"] = True
                        s_other = SessionMaker()
                        try:
                            import app.api.candidate as candidate_api
                            from starlette.requests import Request as StarletteRequest

                            u = s_other.query(User).filter(User.id == cand_del_id).first()
                            candidate_api.delete_candidate_account(
                                current_user=u,
                                request=StarletteRequest({"type": "http", "headers": [], "client": ("127.0.0.1", 1234)}),
                                db=s_other,
                            )
                        finally:
                            s_other.close()
                    return _embed_response([0.14] * _DIM)

                with patch.object(
                    embedding_pipeline,
                    "embedding_service",
                    EmbeddingService(client=_make_mock_genai_client(_delete_in_other_session)),
                ):
                    stats2 = asyncio.run(claim_and_process_embedding_jobs(s_worker2, batch_size=5))
                assert stats2["cancelled"] == 1
                assert stats2["succeeded"] == 0
            finally:
                s_worker2.close()

            # 3. Duplicate worker execution claim guard across two workers
            s_claim1 = SessionMaker()
            s_claim2 = SessionMaker()
            try:
                s_claim1.query(EmbeddingJob).filter(EmbeddingJob.id == job_dup_id).update(
                    {"next_retry_at": datetime.now(timezone.utc) - timedelta(seconds=5)},
                    synchronize_session=False,
                )
                s_claim1.commit()

                dup_calls = 0

                async def _dup_embed(*, model, contents, config):
                    nonlocal dup_calls
                    dup_calls += 1
                    return _embed_response([0.15] * _DIM)

                with patch.object(
                    embedding_pipeline,
                    "embedding_service",
                    EmbeddingService(client=_make_mock_genai_client(_dup_embed)),
                ):
                    res_c1 = asyncio.run(claim_and_process_embedding_jobs(s_claim1, batch_size=5))
                    res_c2 = asyncio.run(claim_and_process_embedding_jobs(s_claim2, batch_size=5))

                assert res_c1["succeeded"] == 1
                assert res_c2["claimed"] == 0
            finally:
                s_claim1.close()
                s_claim2.close()

            s_verify = SessionMaker()
            try:
                assert s_verify.query(ResumeSectionEmbedding).filter(ResumeSectionEmbedding.resume_id == res_wd_id).count() == 0
                assert s_verify.query(ResumeSectionEmbedding).filter(ResumeSectionEmbedding.resume_id == res_del_id).count() == 0
                assert s_verify.query(User).filter(User.id == cand_del_id).first() is None
                assert s_verify.query(ResumeSectionEmbedding).filter(ResumeSectionEmbedding.resume_id == res_dup_id).count() == 2
            finally:
                s_verify.close()
        finally:
            engine.dispose()


def test_b6_3_gemini_embedding_2_ordering_concurrency_partial_failure_and_retry_withdrawal(
    db: Session
):
    """Verifies Gemini Embedding 2 ordering, bounded concurrency, dimension validation,
    and stopping between retries or aborting partial batches when consent is withdrawn mid-batch.
    """
    cand, _ = _make_user(db, email="g2_batch@test.com", role="candidate")
    ConsentService.grant_consent(db, cand, policy_version=CURRENT_AI_CONSENT_POLICY_VERSION)
    db.commit()

    texts = [f"Candidate skill module {i}" for i in range(8)]
    in_flight = 0
    peak = 0

    async def _out_of_order(*, model, contents, config):
        nonlocal in_flight, peak
        in_flight += 1
        peak = max(peak, in_flight)
        try:
            idx = int(contents.rsplit(" ", 1)[-1])
            await asyncio.sleep(0.02 if idx % 2 == 0 else 0.002)
            return _embed_response([round(0.01 * (idx + 1), 4)] * _DIM)
        finally:
            in_flight -= 1

    svc = EmbeddingService(client=_make_mock_genai_client(_out_of_order))
    vecs = asyncio.run(
        svc.generate_embeddings(
            texts,
            dimensions=_DIM,
            target_type="resume",
            candidate_id=cand.id,
            db=db,
        )
    )
    assert len(vecs) == 8
    assert 2 <= peak <= 5
    for idx, v in enumerate(vecs):
        assert v == [round(0.01 * (idx + 1), 4)] * _DIM

    # Partial failure -> dimension mismatch raises without polluting cache
    async def _bad_second(*, model, contents, config):
        if contents == "Chunk Two Bad":
            return _embed_response([0.1] * 128)
        return _embed_response([0.2] * _DIM)

    svc_bad = EmbeddingService(client=_make_mock_genai_client(_bad_second))
    with pytest.raises(EmbeddingDimensionMismatchError):
        asyncio.run(
            svc_bad.generate_embeddings(
                ["Chunk One Good", "Chunk Two Bad"],
                dimensions=_DIM,
                target_type="resume",
                candidate_id=cand.id,
                db=db,
            )
        )
    assert asyncio.run(svc_bad._get_cached_embedding(svc_bad.compute_content_hash("Chunk One Good"), "gemini-embedding-2", _DIM)) is None

    # Withdrawal between retries aborts attempt 2 immediately AND warms no `emb:` cache
    retry_calls = 0

    async def _retry_then_withdraw(*, model, contents, config):
        nonlocal retry_calls
        retry_calls += 1
        if contents == "Retryable Secret Chunk" and retry_calls == 1:
            ConsentService.withdraw_consent(db, cand)
            raise ConnectionError("Transient reset before attempt 2")
        return _embed_response([0.3] * _DIM)

    svc_retry = EmbeddingService(client=_make_mock_genai_client(_retry_then_withdraw))
    with pytest.raises(ConsentRequiredError):
        asyncio.run(
            svc_retry.generate_embeddings(
                ["Retryable Secret Chunk"],
                dimensions=_DIM,
                target_type="resume",
                candidate_id=cand.id,
                db=db,
            )
        )
    assert retry_calls == 1


def test_b6_3_postgres_live_for_update_worker_vs_withdrawal_and_deletion():
    """Live PostgreSQL integration test proving:
    - Order A: Worker persistence locks candidate row first; withdrawal/deletion waits; after
      worker commits, withdrawal/deletion removes persisted embeddings and cancels active jobs.
    - Order B: Withdrawal/deletion acquires lock and commits first; worker waits on lock and
      fails closed without persisting embeddings or completing job.
    - Gemini-in-progress: provider call occurs with no open DB lock while withdrawal commits;
      post-response locked persistence rejects persistence and leaves 0 unauthorized vectors.
    """
    from tests_py.pg_test_utils import require_safe_test_postgres_url

    pg_url = require_safe_test_postgres_url(
        "Set HIRINGWALA_TEST_POSTGRES_URL to execute live PostgreSQL FOR UPDATE concurrency verification."
    )
    pg_engine = create_engine(pg_url)
    with pg_engine.begin() as conn:
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
    Base.metadata.create_all(bind=pg_engine)
    PgSession = sessionmaker(autocommit=False, autoflush=False, expire_on_commit=False, bind=pg_engine)

    # Order A: Worker holds candidate FOR UPDATE lock first -> withdrawal blocks -> removes data
    s_setup = PgSession()
    cand_a, _ = _make_user(s_setup, email=f"pg_b63_a_{uuid.uuid4().hex[:6]}@test.com", role="candidate")
    res_a = _make_resume(s_setup, cand_a.id, filename="pg_a.pdf")
    s_setup.commit()
    ConsentService.grant_consent(s_setup, cand_a, policy_version=CURRENT_AI_CONSENT_POLICY_VERSION)
    job_a = enqueue_resume_embedding_job(s_setup, res_a.id)
    cand_a_id, res_a_id, job_a_id = cand_a.id, res_a.id, job_a.id
    s_setup.close()

    # Candidate B setup for Order B & Gemini-in-progress race
    s_setup_b = PgSession()
    cand_b, _ = _make_user(s_setup_b, email=f"pg_b63_b_{uuid.uuid4().hex[:6]}@test.com", role="candidate")
    res_b = _make_resume(s_setup_b, cand_b.id, filename="pg_b.pdf")
    s_setup_b.commit()
    ConsentService.grant_consent(s_setup_b, cand_b, policy_version=CURRENT_AI_CONSENT_POLICY_VERSION)
    job_b = enqueue_resume_embedding_job(s_setup_b, res_b.id)
    cand_b_id, res_b_id, job_b_id = cand_b.id, res_b.id, job_b.id
    s_setup_b.close()

    try:
        # Order A
        s_worker_a = PgSession()
        s_wd_a = PgSession()
        ConsentService.verify_consent_for_locked_persistence(s_worker_a, cand_a_id, provider="gemini")
        wd_done = threading.Event()
        wd_errors: list[Exception] = []

        def _wd_waiter():
            try:
                u = s_wd_a.query(User).filter(User.id == cand_a_id).first()
                ConsentService.withdraw_consent(s_wd_a, u)
            except Exception as exc:
                wd_errors.append(exc)
            finally:
                wd_done.set()

        t_a = threading.Thread(target=_wd_waiter)
        t_a.start()
        time.sleep(0.25)
        assert not wd_done.is_set()

        s_worker_a.add(
            ResumeSectionEmbedding(
                resume_id=res_a_id,
                section_type="skills",
                chunk_index=0,
                content_hash="pg_a_hash",
                embedding=[0.05] * _DIM,
            )
        )
        j_row_a = s_worker_a.query(EmbeddingJob).filter(EmbeddingJob.id == job_a_id).first()
        j_row_a.job_status = "completed"
        s_worker_a.commit()
        s_worker_a.close()

        assert wd_done.wait(timeout=10)
        assert not wd_errors
        s_wd_a.close()

        s_chk_a = PgSession()
        assert s_chk_a.query(ResumeSectionEmbedding).filter(ResumeSectionEmbedding.resume_id == res_a_id).count() == 0
        j_after_a = s_chk_a.query(EmbeddingJob).filter(EmbeddingJob.id == job_a_id).first()
        assert j_after_a.job_status in ("completed", "failed")
        s_chk_a.close()

        # Order B + Gemini-in-progress race via process_resume_embeddings
        s_worker_b = PgSession()

        async def _pg_withdraw_during_gemini(*args, **kwargs):
            assert not s_worker_b.in_transaction()
            s_wd_b = PgSession()
            try:
                u_b = s_wd_b.query(User).filter(User.id == cand_b_id).first()
                ConsentService.withdraw_consent(s_wd_b, u_b)
            finally:
                s_wd_b.close()
            return [[0.09] * _DIM for _ in args[0]]

        with patch.object(
            embedding_pipeline.embedding_service,
            "generate_embeddings",
            AsyncMock(side_effect=_pg_withdraw_during_gemini),
        ):
            out_b = asyncio.run(
                process_resume_embeddings(
                    s_worker_b,
                    res_b_id,
                    job_id=job_b_id,
                    raise_on_consent_error=False,
                )
            )
        assert out_b["status"] == "cancelled"
        assert s_worker_b.query(ResumeSectionEmbedding).filter(ResumeSectionEmbedding.resume_id == res_b_id).count() == 0
        j_after_b = s_worker_b.query(EmbeddingJob).filter(EmbeddingJob.id == job_b_id).populate_existing().first()
        assert j_after_b.job_status == "failed" and j_after_b.next_retry_at is None
        s_worker_b.close()

        # Explicit Order B lock contention: deletion/withdrawal holds lock first -> worker persistence waits & fails closed
        s_setup_c = PgSession()
        cand_c, _ = _make_user(s_setup_c, email=f"pg_b63_c_{uuid.uuid4().hex[:6]}@test.com", role="candidate")
        res_c = _make_resume(s_setup_c, cand_c.id, filename="pg_c.pdf")
        s_setup_c.commit()
        ConsentService.grant_consent(s_setup_c, cand_c, policy_version=CURRENT_AI_CONSENT_POLICY_VERSION)
        cand_c_id, res_c_id = cand_c.id, res_c.id
        s_setup_c.close()

        s_del_c = PgSession()
        s_wrk_c = PgSession()
        try:
            locked_c = ConsentService.lock_candidate_row(s_del_c, cand_c_id)
            worker_done = threading.Event()
            worker_exc: list[Exception] = []

            def _worker_persist_waiter():
                try:
                    ConsentService.verify_consent_for_locked_persistence(s_wrk_c, cand_c_id, provider="gemini")
                except Exception as exc:
                    worker_exc.append(exc)
                finally:
                    worker_done.set()

            t_c = threading.Thread(target=_worker_persist_waiter)
            t_c.start()
            time.sleep(0.25)
            assert not worker_done.is_set()

            s_del_c.delete(locked_c)
            s_del_c.commit()
            assert worker_done.wait(timeout=10)
            assert len(worker_exc) == 1 and isinstance(worker_exc[0], ConsentRequiredError)
            assert s_wrk_c.query(ResumeSectionEmbedding).filter(ResumeSectionEmbedding.resume_id == res_c_id).count() == 0
        finally:
            s_del_c.close()
            s_wrk_c.close()
            s_clean_c = PgSession()
            s_clean_c.execute(text("DELETE FROM users WHERE id = :uc"), {"uc": cand_c_id})
            s_clean_c.commit()
            s_clean_c.close()
    finally:
        s_clean = PgSession()
        s_clean.execute(text("DELETE FROM embedding_jobs WHERE target_id IN (:r1, :r2)"), {"r1": res_a_id, "r2": res_b_id})
        s_clean.execute(text("DELETE FROM users WHERE id IN (:u1, :u2)"), {"u1": cand_a_id, "u2": cand_b_id})
        s_clean.commit()
        s_clean.close()
        pg_engine.dispose()

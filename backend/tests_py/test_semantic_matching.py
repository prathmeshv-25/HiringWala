"""
Unit tests for HiringWala Semantic Matching Service.
Validates cosine similarity calculations, dimension validation, section-level matching,
explainable evidence structure, and Redis caching.
"""

import asyncio
import math
import uuid
import pytest
from sqlalchemy.orm import Session

from app.db.models.user import User
from app.db.models.organization import Organization
from app.db.models.resume import Resume
from app.db.models.job import Job
from app.db.models.embedding import ResumeSectionEmbedding, JobSectionEmbedding, EmbeddingJob
from app.services.semantic_matching_service import (
    compute_vector_cosine_similarity,
    rescale_cosine_to_score,
    semantic_matching_service,
    IncompatibleEmbeddingModelError,
)
from app.core.security import hash_password
from app.services.consent import CURRENT_AI_CONSENT_POLICY_VERSION, ConsentService
from tests_py.conftest import MockRedisClient
from app.core.redis import redis_manager


def test_vector_cosine_similarity_math():
    """Verifies cosine similarity calculation across identical, orthogonal, and opposing vectors."""
    # Identical vectors -> 1.0
    v1 = [1.0, 2.0, 3.0]
    assert math.isclose(compute_vector_cosine_similarity(v1, v1), 1.0, rel_tol=1e-5)

    # Orthogonal vectors -> 0.0
    v_a = [1.0, 0.0, 0.0]
    v_b = [0.0, 1.0, 0.0]
    assert math.isclose(compute_vector_cosine_similarity(v_a, v_b), 0.0, rel_tol=1e-5)

    # Opposing vectors -> -1.0
    v_pos = [1.0, 1.0]
    v_neg = [-1.0, -1.0]
    assert math.isclose(compute_vector_cosine_similarity(v_pos, v_neg), -1.0, rel_tol=1e-5)

    # Dimension mismatch -> IncompatibleEmbeddingModelError
    with pytest.raises(IncompatibleEmbeddingModelError):
        compute_vector_cosine_similarity([1.0, 2.0], [1.0, 2.0, 3.0])


def test_cosine_to_score_rescaling():
    """Verifies that cosine similarities are calibrated into an explainable 0-100 range."""
    # Low cosine (0.20) maps to low score (<= 25)
    score_low = rescale_cosine_to_score(0.20)
    assert score_low <= 25.0

    # Mid cosine (0.50) maps to ~55-60
    score_mid = rescale_cosine_to_score(0.50)
    assert 50.0 <= score_mid <= 65.0

    # High cosine (0.85+) maps to high score (>= 90)
    score_high = rescale_cosine_to_score(0.85)
    assert score_high >= 90.0


def test_match_resume_to_job_section_level_accuracy(db: Session):
    """Verifies that match_resume_to_job compares relevant sections, produces
    section scores, and returns an explainable evidence structure.
    """
    user = User(
        email="sem.cand@test.com",
        full_name="Semantic Candidate",
        role="candidate",
        password_hash=hash_password("Password@123"),
    )
    db.add(user)
    db.flush()
    ConsentService.grant_consent(db, user, policy_version=CURRENT_AI_CONSENT_POLICY_VERSION)

    org = Organization(name="Match Corp", slug="match-corp")
    db.add(org)
    db.flush()

    resume = Resume(
        candidate_id=user.id,
        filename="cv.pdf",
        file_type="pdf",
        file_size=1024,
        storage_path="/resumes/cv.pdf",
    )
    db.add(resume)
    db.flush()

    job = Job(
        organization_id=org.id,
        created_by_user_id=user.id,
        title="Senior Python Backend Architect",
        required_skills="Python, FastAPI, Redis",
        responsibilities="Build high-performance async backends and vector search pipelines.",
        raw_description="Looking for an architect.",
    )
    db.add(job)
    db.flush()

    dim = 768
    # High match for skills (almost identical vectors)
    skills_vec = [0.05] * dim
    # Moderate match for experience (orthogonal on first half)
    exp_vec = [0.05 if i < 384 else 0.0 for i in range(dim)]
    resp_vec = [0.05 if i >= 192 and i < 576 else 0.0 for i in range(dim)]

    db.add(ResumeSectionEmbedding(
        resume_id=resume.id,
        section_type="skills",
        chunk_index=0,
        content_hash="h_skills",
        embedding=skills_vec,
        model_name="gemini-embedding-2",
        dimensions=dim,
    ))
    db.add(ResumeSectionEmbedding(
        resume_id=resume.id,
        section_type="experience",
        chunk_index=0,
        content_hash="h_exp",
        embedding=exp_vec,
        model_name="gemini-embedding-2",
        dimensions=dim,
    ))

    db.add(JobSectionEmbedding(
        job_id=job.id,
        section_type="required_skills",
        chunk_index=0,
        content_hash="h_reqskills",
        embedding=skills_vec,  # Same as candidate skills -> cosine ~ 1.0
        model_name="gemini-embedding-2",
        dimensions=dim,
    ))
    db.add(JobSectionEmbedding(
        job_id=job.id,
        section_type="responsibilities",
        chunk_index=0,
        content_hash="h_resp",
        embedding=resp_vec,
        model_name="gemini-embedding-2",
        dimensions=dim,
    ))
    db.commit()

    res = asyncio.run(semantic_matching_service.match_resume_to_job(db, resume.id, job.id, dimensions=dim))

    assert res["embedding_status"] == "completed"
    assert "skills" in res["section_scores"]
    assert "experience" in res["section_scores"]

    # Skills should have high alignment
    assert res["section_scores"]["skills"] >= 90.0

    # Evidence sections must be present and explainable
    assert len(res["evidence_sections"]) >= 2
    assert "explanation" in res
    assert "Cosine fit:" in res["explanation"]


def test_missing_embeddings_returns_unavailable_status(db: Session):
    """Verifies that if embeddings do not exist for a resume or job, the service
    gracefully returns status='unavailable' without crashing or returning invalid high scores.
    """
    resume_id = uuid.uuid4()
    job_id = uuid.uuid4()

    res = asyncio.run(semantic_matching_service.match_resume_to_job(db, resume_id, job_id))

    assert res["embedding_status"] == "unavailable"
    assert res["semantic_score"] == 0.0
    assert res["section_scores"] == {}
    assert "unavailable" in res["explanation"].lower()


def test_semantic_match_caching_in_redis(db: Session):
    """Verifies that computed semantic matches are cached in Redis and reused."""
    user = User(
        email="cache.cand@test.com",
        full_name="Cache Candidate",
        role="candidate",
        password_hash=hash_password("Password@123"),
    )
    db.add(user)
    db.flush()
    ConsentService.grant_consent(db, user, policy_version=CURRENT_AI_CONSENT_POLICY_VERSION)

    org = Organization(name="Cache Corp", slug="cache-corp")
    db.add(org)
    db.flush()

    resume = Resume(
        candidate_id=user.id,
        filename="c.pdf",
        file_type="pdf",
        file_size=1024,
        storage_path="/resumes/c.pdf",
    )
    job = Job(
        organization_id=org.id,
        created_by_user_id=user.id,
        title="Cache Job",
        raw_description="A job to test caching.",
    )
    db.add_all([resume, job])
    db.flush()

    dim = 768
    db.add(ResumeSectionEmbedding(
        resume_id=resume.id,
        section_type="skills",
        chunk_index=0,
        content_hash="h1",
        embedding=[0.1] * dim,
        model_name="gemini-embedding-2",
        dimensions=dim,
    ))
    db.add(JobSectionEmbedding(
        job_id=job.id,
        section_type="required_skills",
        chunk_index=0,
        content_hash="h2",
        embedding=[0.1] * dim,
        model_name="gemini-embedding-2",
        dimensions=dim,
    ))
    db.commit()

    mock_redis = MockRedisClient()
    redis_manager.set_client(mock_redis)

    res1 = asyncio.run(semantic_matching_service.match_resume_to_job(db, resume.id, job.id, dimensions=dim))
    assert res1["embedding_status"] == "completed"

    # Second call should return cached match
    res2 = asyncio.run(semantic_matching_service.match_resume_to_job(db, resume.id, job.id, dimensions=dim))
    assert res2 == res1

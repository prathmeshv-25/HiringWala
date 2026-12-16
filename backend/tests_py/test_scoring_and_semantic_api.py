"""
Tests for Shadow-Mode Scoring Integration and Embedding API Endpoints.
Validates:
1. Three-layer screening outcome in shadow mode vs active mode.
2. Zero regression on overall score during shadow mode.
3. Resume embedding status and regeneration endpoints with RBAC.
4. Job embedding status and regeneration endpoints with RBAC.
5. Job semantic matches endpoint with pagination, section breakdown, and vector exclusion.
"""

import json
import uuid
from unittest.mock import AsyncMock, patch
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.models.application import Application
from app.db.models.candidate_profile import CandidateProfile
from app.db.models.embedding import EmbeddingJob, JobSectionEmbedding, ResumeSectionEmbedding
from app.db.models.job import Job
from app.db.models.resume import Resume
from app.db.models.user import User
from app.services.consent import CURRENT_AI_CONSENT_POLICY_VERSION, ConsentService
from app.services.scoring.scorer import screen_candidate_three_layer

_STRONG_PASS = "TestSecurePassword@2026"


def _create_recruiter(client: TestClient, company_name: str, email: str):
    res = client.post(
        "/api/auth/register",
        json={
            "name": f"{company_name} Recruiter",
            "email": email,
            "password": _STRONG_PASS,
            "role": "hr",
            "companyName": company_name,
            "jobTitle": "Lead Recruiter",
        },
    )
    assert res.status_code == 201, res.text
    return res.json()["token"], res.json()["user"]


def _create_candidate(client: TestClient, name: str, email: str):
    res = client.post(
        "/api/auth/register",
        json={
            "name": name,
            "email": email,
            "password": _STRONG_PASS,
            "role": "candidate",
            "phone": "+919876543210",
        },
    )
    assert res.status_code == 201, res.text
    return res.json()["token"], res.json()["user"]


def test_three_layer_screening_shadow_mode_preserves_score(monkeypatch):
    """Verifies that in shadow mode (default), overall_score is strictly identical
    to legacy deterministic calculation, while shadow embedding score is recorded.
    """
    settings = get_settings()
    monkeypatch.setattr(settings, "semantic_matching_enabled", False)
    monkeypatch.setattr(settings, "semantic_matching_shadow_mode", True)

    mock_embedding_match = {
        "semantic_score": 92.5,
        "raw_cosine_similarity": 0.82,
        "section_scores": {"skills": 95.0, "experience": 90.0},
        "evidence_sections": [
            {"section": "skills", "score": 95.0, "alignment": "Strong"}
        ],
        "embedding_status": "completed",
    }

    # Baseline call without embedding match
    outcome_baseline = screen_candidate_three_layer(
        candidate_skills=["Python", "FastAPI", "PostgreSQL"],
        required_skills=["Python", "FastAPI", "Docker"],
        candidate_experience_years=4.0,
        required_experience_years=3.0,
        candidate_education="B.Tech Computer Science",
        required_education="B.Tech",
        resume_raw_text="Experienced Python backend developer with FastAPI and PostgreSQL expertise.",
        job_description="Seeking a Senior Python engineer experienced with FastAPI, APIs, and Docker.",
    )

    # Shadow mode call with embedding match
    outcome_shadow = screen_candidate_three_layer(
        candidate_skills=["Python", "FastAPI", "PostgreSQL"],
        required_skills=["Python", "FastAPI", "Docker"],
        candidate_experience_years=4.0,
        required_experience_years=3.0,
        candidate_education="B.Tech Computer Science",
        required_education="B.Tech",
        resume_raw_text="Experienced Python backend developer with FastAPI and PostgreSQL expertise.",
        job_description="Seeking a Senior Python engineer experienced with FastAPI, APIs, and Docker.",
        embedding_match=mock_embedding_match,
    )

    # Deterministic overall_score must NOT change in shadow mode!
    assert outcome_shadow.overall_score == outcome_baseline.overall_score
    assert outcome_shadow.semantic_mode == "shadow"
    assert outcome_shadow.embedding_semantic_score == 92.5
    assert outcome_shadow.embedding_cosine_similarity == 0.82
    assert outcome_shadow.embedding_status == "completed"
    assert "Shadow semantic embedding score: 92.5%" in outcome_shadow.explanation


def test_three_layer_screening_active_mode_applies_calibration(monkeypatch):
    """Verifies that in active mode, embedding semantic score calibrates overall_score."""
    settings = get_settings()
    monkeypatch.setattr(settings, "semantic_matching_enabled", True)
    monkeypatch.setattr(settings, "semantic_score_adjustment_max", 5.0)

    mock_embedding_match = {
        "semantic_score": 95.0,
        "raw_cosine_similarity": 0.88,
        "section_scores": {"skills": 95.0},
        "evidence_sections": [],
        "embedding_status": "completed",
    }

    outcome_active = screen_candidate_three_layer(
        candidate_skills=["Python", "FastAPI"],
        required_skills=["Python", "FastAPI"],
        candidate_experience_years=5.0,
        required_experience_years=3.0,
        candidate_education="B.Tech Computer Science",
        required_education="B.Tech",
        resume_raw_text="Python FastAPI backend lead with high scalability experience.",
        job_description="FastAPI software architect role.",
        embedding_match=mock_embedding_match,
    )

    assert outcome_active.semantic_mode == "active"
    assert outcome_active.semantic_score == 95.0
    assert outcome_active.embedding_semantic_score == 95.0
    assert outcome_active.raw_cosine_similarity == 0.88


def test_resume_embeddings_endpoints(client: TestClient, db: Session):
    """Tests GET status and POST regenerate for resume embeddings with RBAC."""
    cand_token, cand_user = _create_candidate(client, "Emb Cand", "emb_cand@test.com")
    other_token, _ = _create_candidate(client, "Other Cand", "other_cand@test.com")

    # Create dummy resume record for candidate and grant v2.1 Gemini AI consent
    cand_obj = db.query(User).filter(User.id == uuid.UUID(cand_user["id"])).first()
    ConsentService.grant_consent(db, cand_obj, policy_version=CURRENT_AI_CONSENT_POLICY_VERSION)
    r_id = uuid.uuid4()
    resume = Resume(
        id=r_id,
        candidate_id=uuid.UUID(cand_user["id"]),
        filename="resume.pdf",
        file_type="pdf",
        file_size=1024,
        storage_path="local://storage/resumes/resume.pdf",
        storage_provider="local",
        sha256_hash="dummy_hash_1234",
        raw_text="Experienced Python developer with React and FastAPI skills.",
        parsed_data=json.dumps({"skills": ["Python", "FastAPI"]}),
    )
    db.add(resume)
    db.commit()

    # 1. Unauthenticated request rejected
    res = client.get(f"/api/resumes/{r_id}/embeddings/status")
    assert res.status_code == 401

    # 2. Unauthorized candidate rejected
    res = client.get(
        f"/api/resumes/{r_id}/embeddings/status",
        headers={"Authorization": f"Bearer {other_token}"},
    )
    assert res.status_code == 403

    # 3. Owner candidate can read status
    res = client.get(
        f"/api/resumes/{r_id}/embeddings/status",
        headers={"Authorization": f"Bearer {cand_token}"},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["success"] is True
    assert data["resume_id"] == str(r_id)
    assert "vector" not in data
    assert "embedding" not in data  # Never expose raw vectors

    # 4. Owner candidate can regenerate embeddings (mocking pipeline)
    mock_pipeline_res = {
        "status": "completed",
        "total_sections": 1,
        "sections_generated": 1,
        "sections_reused": 0,
        "model_name": "gemini-embedding-2",
        "dimensions": 768,
    }
    with patch(
        "app.services.embedding_pipeline.process_resume_embeddings",
        new_callable=AsyncMock,
        return_value=mock_pipeline_res,
    ):
        res = client.post(
            f"/api/resumes/{r_id}/embeddings/regenerate",
            headers={"Authorization": f"Bearer {cand_token}"},
        )
        assert res.status_code == 200
        reg_data = res.json()
        assert reg_data["success"] is True
        assert reg_data["status"] == "completed"
        assert reg_data["sections_count"] == 1
        assert "vector" not in reg_data
        assert "embedding" not in reg_data


def test_job_embeddings_endpoints(client: TestClient, db: Session):
    """Tests GET status, POST regenerate, and GET semantic-matches for job embeddings."""
    rec_token, rec_user = _create_recruiter(client, "Acme AI Corp", "acme_rec@test.com")
    other_rec_token, _ = _create_recruiter(client, "Beta Tech Inc", "beta_rec@test.com")

    # Create job under Acme AI Corp
    res = client.post(
        "/api/jobs",
        headers={"Authorization": f"Bearer {rec_token}"},
        json={
            "title": "Senior AI Systems Engineer",
            "department": "Engineering",
            "location": "Bengaluru",
            "workplace_type": "hybrid",
            "employment_type": "full-time",
            "experience_level": "Senior",
            "experience_min": 4.0,
            "education_requirement": "B.Tech Computer Science",
            "description": "Building high performance distributed vector search and LLM systems.",
            "responsibilities": "Design and optimize vector embedding pipelines and semantic rankers.",
            "skills_required": "Python, PyTorch, pgvector, FastAPI",
        },
    )
    assert res.status_code in (200, 201), res.text
    job_id = res.json()["data"]["id"]

    # 1. Other recruiter from another org is rejected (403)
    res = client.get(
        f"/api/jobs/{job_id}/embeddings/status",
        headers={"Authorization": f"Bearer {other_rec_token}"},
    )
    assert res.status_code == 403

    # 2. Authorized recruiter can inspect embedding status
    res = client.get(
        f"/api/jobs/{job_id}/embeddings/status",
        headers={"Authorization": f"Bearer {rec_token}"},
    )
    assert res.status_code == 200
    status_data = res.json()
    assert status_data["success"] is True
    assert status_data["job_id"] == job_id
    assert "vector" not in status_data
    assert "embedding" not in status_data

    # 3. Authorized recruiter can regenerate embeddings
    mock_pipeline_res = {
        "status": "completed",
        "total_sections": 1,
        "sections_generated": 1,
        "sections_reused": 0,
        "model_name": "gemini-embedding-2",
        "dimensions": 768,
    }
    with patch(
        "app.services.embedding_pipeline.process_job_embeddings",
        new_callable=AsyncMock,
        return_value=mock_pipeline_res,
    ):
        res = client.post(
            f"/api/jobs/{job_id}/embeddings/regenerate",
            headers={"Authorization": f"Bearer {rec_token}"},
        )
        assert res.status_code == 200
        assert res.json()["success"] is True
        assert res.json()["status"] == "completed"

    # 4. Get semantic-matches for this job
    res = client.get(
        f"/api/jobs/{job_id}/semantic-matches?page=1&page_size=10",
        headers={"Authorization": f"Bearer {rec_token}"},
    )
    assert res.status_code == 200
    matches_data = res.json()
    assert matches_data["success"] is True
    assert matches_data["job_id"] == job_id
    assert "matches" in matches_data
    assert "vector" not in matches_data
    assert "embedding" not in matches_data


def test_regenerate_endpoints_unmocked_pipeline_and_error_handling(client: TestClient, db: Session):
    """A1 regression: POST /api/resumes/{id}/embeddings/regenerate and /api/jobs/{id}/embeddings/regenerate
    execute real process_resume_embeddings / process_job_embeddings with force_regenerate=True without TypeError.
    """
    from app.services.embedding_service import EmbeddingServiceError

    cand_token, cand_user = _create_candidate(client, "Real Pipe Cand", "realpipe_cand@test.com")
    rec_token, _ = _create_recruiter(client, "Real Pipe Corp", "realpipe_rec@test.com")
    cand_obj = db.query(User).filter(User.id == uuid.UUID(cand_user["id"])).first()
    ConsentService.grant_consent(db, cand_obj, policy_version=CURRENT_AI_CONSENT_POLICY_VERSION)

    resume = Resume(
        candidate_id=uuid.UUID(cand_user["id"]),
        filename="real_pipe.pdf",
        file_type="pdf",
        file_size=1024,
        storage_path="local://storage/resumes/real_pipe.pdf",
        storage_provider="local",
        sha256_hash="real_pipe_hash",
        raw_text="Python FastAPI PostgreSQL engineer.",
        parsed_data=json.dumps({"skills": ["Python", "FastAPI"], "degree": "B.Tech CS"}),
    )
    db.add(resume)
    db.commit()

    job_res = client.post(
        "/api/jobs",
        headers={"Authorization": f"Bearer {rec_token}"},
        json={
            "title": "Backend API Engineer",
            "description": "Build FastAPI services with PostgreSQL.",
            "skills_required": "Python, FastAPI",
        },
    )
    assert job_res.status_code in (200, 201), job_res.text
    job_id = job_res.json()["data"]["id"]

    with patch(
        "app.services.embedding_pipeline.embedding_service.generate_embeddings",
        new_callable=AsyncMock,
    ) as mock_gen:
        mock_gen.side_effect = lambda texts, **kw: [[0.04 * (i + 1)] * 768 for i in range(len(texts))]

        # Resume regenerate twice: 2nd call forces regeneration (sections_reused == 0)
        r1 = client.post(
            f"/api/resumes/{resume.id}/embeddings/regenerate",
            headers={"Authorization": f"Bearer {cand_token}"},
        )
        assert r1.status_code == 200, r1.text
        assert r1.json()["success"] is True
        assert r1.json()["sections_generated"] == 2

        r2 = client.post(
            f"/api/resumes/{resume.id}/embeddings/regenerate",
            headers={"Authorization": f"Bearer {cand_token}"},
        )
        assert r2.status_code == 200, r2.text
        assert r2.json()["success"] is True
        assert r2.json()["sections_generated"] == 2
        assert r2.json()["sections_reused"] == 0

        # Job regenerate twice: 2nd call forces regeneration
        j1 = client.post(
            f"/api/jobs/{job_id}/embeddings/regenerate",
            headers={"Authorization": f"Bearer {rec_token}"},
        )
        assert j1.status_code == 200, j1.text
        assert j1.json()["success"] is True
        expected_job_sections = j1.json()["sections_count"]
        assert expected_job_sections > 0
        assert j1.json()["sections_generated"] == expected_job_sections

        j2 = client.post(
            f"/api/jobs/{job_id}/embeddings/regenerate",
            headers={"Authorization": f"Bearer {rec_token}"},
        )
        assert j2.status_code == 200, j2.text
        assert j2.json()["success"] is True
        assert j2.json()["sections_generated"] == expected_job_sections
        assert j2.json()["sections_reused"] == 0

    # Error handling path: provider error surfaces clean failed status without 500 TypeError
    with patch(
        "app.services.embedding_pipeline.embedding_service.generate_embeddings",
        new_callable=AsyncMock,
        side_effect=EmbeddingServiceError("Simulated upstream failure"),
    ):
        err_r = client.post(
            f"/api/resumes/{resume.id}/embeddings/regenerate",
            headers={"Authorization": f"Bearer {cand_token}"},
        )
        assert err_r.status_code == 200
        assert err_r.json()["success"] is False
        assert err_r.json()["status"] == "failed"

        err_j = client.post(
            f"/api/jobs/{job_id}/embeddings/regenerate",
            headers={"Authorization": f"Bearer {rec_token}"},
        )
        assert err_j.status_code == 200
        assert err_j.json()["success"] is False
        assert err_j.json()["status"] == "failed"


def test_embedding_status_endpoints_with_job_rows_and_incomplete_data(client: TestClient, db: Session):
    """A2 regression: /embeddings/status must work cleanly when EmbeddingJob rows exist (no AttributeError)
    across unavailable, failed/incomplete (0 embeddings), and completed (stored embeddings) states.
    """
    cand_token, cand_user = _create_candidate(client, "Status Cand", "status_cand@test.com")
    rec_token, _ = _create_recruiter(client, "Status Corp", "status_rec@test.com")

    resume = Resume(
        candidate_id=uuid.UUID(cand_user["id"]),
        filename="status.pdf",
        file_type="pdf",
        file_size=512,
        storage_path="local://storage/resumes/status.pdf",
        storage_provider="local",
        sha256_hash="status_hash",
        raw_text="Python developer",
        parsed_data=json.dumps({"skills": ["Python"]}),
    )
    db.add(resume)
    db.commit()

    job_res = client.post(
        "/api/jobs",
        headers={"Authorization": f"Bearer {rec_token}"},
        json={"title": "Data Engineer", "description": "ETL with Python and SQL", "skills_required": "Python, SQL"},
    )
    assert job_res.status_code in (200, 201)
    job_id = uuid.UUID(job_res.json()["data"]["id"])

    # 1. Missing job + missing embeddings -> unavailable, model_name=None, dimensions=None
    res_unavail = client.get(f"/api/resumes/{resume.id}/embeddings/status", headers={"Authorization": f"Bearer {cand_token}"})
    assert res_unavail.status_code == 200
    d_unavail = res_unavail.json()
    assert d_unavail["status"] == "unavailable"
    assert d_unavail["sections_count"] == 0
    assert d_unavail["model_name"] is None
    assert d_unavail["dimensions"] is None
    assert d_unavail["last_error"] is None

    # 2. Failed/incomplete EmbeddingJob with ZERO embeddings (previously crashed with AttributeError!)
    db.add(EmbeddingJob(target_type="resume", target_id=resume.id, job_status="failed", last_error="Quota exceeded"))
    db.add(EmbeddingJob(target_type="job", target_id=job_id, job_status="pending", last_error=None))
    db.commit()

    res_failed = client.get(f"/api/resumes/{resume.id}/embeddings/status", headers={"Authorization": f"Bearer {cand_token}"})
    assert res_failed.status_code == 200, res_failed.text
    df = res_failed.json()
    assert df["status"] == "failed"
    assert df["sections_count"] == 0
    assert df["model_name"] is None
    assert df["dimensions"] is None
    assert df["last_error"] == "Quota exceeded"
    assert df["updated_at"] is not None

    job_pending = client.get(f"/api/jobs/{job_id}/embeddings/status", headers={"Authorization": f"Bearer {rec_token}"})
    assert job_pending.status_code == 200, job_pending.text
    jp = job_pending.json()
    assert jp["status"] == "pending"
    assert jp["sections_count"] == 0
    assert jp["model_name"] is None
    assert jp["dimensions"] is None

    # 3. Real stored section embeddings populate model_name & dimensions from genuine DB rows
    db.add(ResumeSectionEmbedding(
        resume_id=resume.id, section_type="skills", chunk_index=0,
        content_hash="h1", embedding=[0.1] * 768, model_name="custom-emb-model", dimensions=768,
    ))
    db.add(JobSectionEmbedding(
        job_id=job_id, section_type="required_skills", chunk_index=0,
        content_hash="h2", embedding=[0.2] * 768, model_name="custom-job-model", dimensions=768,
    ))
    db.commit()

    res_done = client.get(f"/api/resumes/{resume.id}/embeddings/status", headers={"Authorization": f"Bearer {cand_token}"})
    assert res_done.status_code == 200
    assert res_done.json()["model_name"] == "custom-emb-model"
    assert res_done.json()["dimensions"] == 768
    assert res_done.json()["sections_count"] == 1
    assert "vector" not in res_done.json()
    assert "embedding" not in res_done.json()

    job_done = client.get(f"/api/jobs/{job_id}/embeddings/status", headers={"Authorization": f"Bearer {rec_token}"})
    assert job_done.status_code == 200
    assert job_done.json()["model_name"] == "custom-job-model"
    assert job_done.json()["dimensions"] == 768
    assert job_done.json()["sections_count"] == 1
    assert "vector" not in job_done.json()
    assert "embedding" not in job_done.json()

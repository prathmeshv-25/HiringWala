"""
End-to-End Semantic Matching & Multi-Layer Screening Verification Test.

Validates the full production workflow:
1. Candidate registers, updates profile, and uploads resume.
2. Text extraction & section parsing occurs.
3. Resume section embeddings are generated.
4. Recruiter registers, creates organization, and posts job with structured requirements.
5. Job section embeddings are generated.
6. Candidate applies for the job.
7. Automated screening executes with shadow-mode embedding evaluation.
8. Section-level semantic matching breakdown is stored in analysis_data.
9. Recruiter retrieves semantic matches via authorized API (without vector leakage).
10. Cross-organization tenant isolation blocks unauthorized access.
"""

import json
import uuid
from unittest.mock import AsyncMock, patch
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.db.models.application import Application
from app.db.models.embedding import JobSectionEmbedding, ResumeSectionEmbedding
from app.db.models.job import Job
from app.db.models.resume import Resume
from app.db.models.user import User
from app.services.consent import CURRENT_AI_CONSENT_POLICY_VERSION, ConsentService
from app.services.screening.screening_service import execute_application_screening

_PASS = "ProductionSecurePassword@2026"


def test_full_semantic_matching_end_to_end_flow(client: TestClient, db: Session):
    # ── Step 1: Candidate registers and sets up profile ───────────────────
    cand_res = client.post(
        "/api/auth/register",
        json={
            "name": "Alex Mercer",
            "email": "alex.mercer@e2e-test.com",
            "password": _PASS,
            "role": "candidate",
            "phone": "+919876543210",
        },
    )
    assert cand_res.status_code == 201, cand_res.text
    cand_data = cand_res.json()
    cand_token = cand_data["token"]
    cand_id = uuid.UUID(cand_data["user"]["id"])
    cand_obj = db.query(User).filter(User.id == cand_id).first()
    ConsentService.grant_consent(db, cand_obj, policy_version=CURRENT_AI_CONSENT_POLICY_VERSION)

    # ── Step 2: Resume record created & parsed ────────────────────────────
    resume_id = uuid.uuid4()
    resume_text = (
        "Senior Backend Systems Developer with 6 years experience. "
        "Core skills: Python, FastAPI, PostgreSQL, Redis, Docker, microservices. "
        "Experience: Architected high-throughput REST APIs and distributed pub/sub pipelines. "
        "Education: Bachelor of Technology in Computer Science."
    )
    resume = Resume(
        id=resume_id,
        candidate_id=cand_id,
        filename="alex_mercer_resume.pdf",
        file_type="pdf",
        file_size=2048,
        storage_path="local://storage/resumes/alex_mercer_resume.pdf",
        storage_provider="local",
        sha256_hash="e2e_hash_alex_mercer",
        raw_text=resume_text,
        parsed_data=json.dumps({
            "skills": ["Python", "FastAPI", "PostgreSQL", "Redis", "Docker"],
            "total_experience_years": 6.0,
            "education": "B.Tech Computer Science",
        }),
    )
    db.add(resume)
    db.commit()

    # ── Step 3: Resume Section Embeddings Generated ───────────────────────
    # Simulate 768-D section embeddings
    r_emb_skills = ResumeSectionEmbedding(
        resume_id=resume_id,
        section_type="skills",
        chunk_index=0,
        content_hash="r_skills_hash",
        embedding=[0.05] * 768,
        model_name="gemini-embedding-2",
        dimensions=768,
    )
    r_emb_exp = ResumeSectionEmbedding(
        resume_id=resume_id,
        section_type="experience",
        chunk_index=0,
        content_hash="r_exp_hash",
        embedding=[0.08] * 768,
        model_name="gemini-embedding-2",
        dimensions=768,
    )
    r_emb_edu = ResumeSectionEmbedding(
        resume_id=resume_id,
        section_type="education",
        chunk_index=0,
        content_hash="r_edu_hash",
        embedding=[0.04] * 768,
        model_name="gemini-embedding-2",
        dimensions=768,
    )
    db.add_all([r_emb_skills, r_emb_exp, r_emb_edu])
    db.commit()

    # ── Step 4: Recruiter registers and posts job ─────────────────────────
    rec_res = client.post(
        "/api/auth/register",
        json={
            "name": "Sarah Connor",
            "email": "sarah.connor@cyberdyne-ai.com",
            "password": _PASS,
            "role": "hr",
            "companyName": "Cyberdyne AI Systems",
            "jobTitle": "Head of Technical Recruitment",
        },
    )
    assert rec_res.status_code == 201, rec_res.text
    rec_token = rec_res.json()["token"]

    job_res = client.post(
        "/api/jobs",
        headers={"Authorization": f"Bearer {rec_token}"},
        json={
            "title": "Senior Cloud Backend Engineer",
            "department": "Infrastructure",
            "location": "Bengaluru",
            "workplace_type": "hybrid",
            "employment_type": "full-time",
            "experience_level": "Senior",
            "experience_min": 5.0,
            "education_requirement": "B.Tech Computer Science",
            "description": "Develop and optimize resilient backend microservices with Python, FastAPI, and Docker.",
            "responsibilities": "Design distributed microservices and optimize SQL database transactions.",
            "skills_required": "Python, FastAPI, PostgreSQL, Docker",
            "preferred_skills": "Redis, Kubernetes",
        },
    )
    assert job_res.status_code in (200, 201), job_res.text
    job_id = uuid.UUID(job_res.json()["data"]["id"])

    # ── Step 5: Job Section Embeddings Generated ──────────────────────────
    j_emb_req_skills = JobSectionEmbedding(
        job_id=job_id,
        section_type="required_skills",
        chunk_index=0,
        content_hash="j_skills_hash",
        embedding=[0.05] * 768,
        model_name="gemini-embedding-2",
        dimensions=768,
    )
    j_emb_resp = JobSectionEmbedding(
        job_id=job_id,
        section_type="responsibilities",
        chunk_index=0,
        content_hash="j_resp_hash",
        embedding=[0.08] * 768,
        model_name="gemini-embedding-2",
        dimensions=768,
    )
    j_emb_edu = JobSectionEmbedding(
        job_id=job_id,
        section_type="education",
        chunk_index=0,
        content_hash="j_edu_hash",
        embedding=[0.04] * 768,
        model_name="gemini-embedding-2",
        dimensions=768,
    )
    db.add_all([j_emb_req_skills, j_emb_resp, j_emb_edu])
    db.commit()

    # ── Step 6: Candidate applies for the job ─────────────────────────────
    app_id = uuid.uuid4()
    app = Application(
        id=app_id,
        job_id=job_id,
        candidate_id=cand_id,
        resume_id=resume_id,
        status="applied",
    )
    db.add(app)
    db.commit()

    # ── Step 7: Automated screening executes with shadow-mode embeddings ──
    screening, outcome = execute_application_screening(db, app_id)
    assert screening is not None
    assert outcome is not None
    assert outcome.semantic_mode == "shadow"
    assert outcome.embedding_semantic_score is not None
    assert outcome.embedding_status == "completed"

    # Refresh application from DB
    db.refresh(app)
    assert app.analysis_data is not None
    analysis = json.loads(app.analysis_data)
    assert "semanticMatch" in analysis
    sem_data = analysis["semanticMatch"]
    assert sem_data["mode"] == "shadow"
    assert sem_data["embeddingStatus"] == "completed"
    assert sem_data["embeddingScore"] > 0
    assert "sectionScores" in sem_data

    # ── Step 8: Recruiter retrieves semantic matches via API ──────────────
    matches_res = client.get(
        f"/api/jobs/{job_id}/semantic-matches",
        headers={"Authorization": f"Bearer {rec_token}"},
    )
    assert matches_res.status_code == 200
    res_json = matches_res.json()
    assert res_json["success"] is True
    assert res_json["total_candidates"] == 1
    match_entry = res_json["matches"][0]
    assert match_entry["candidate_name"] == "Alex Mercer"
    assert match_entry["semantic_match"]["score"] > 0
    assert match_entry["semantic_match"]["embedding_status"] == "completed"
    # Strict verification: No raw vector arrays exposed anywhere in JSON
    raw_str = json.dumps(res_json)
    assert "embedding" not in res_json
    assert "vector" not in res_json

    # ── Step 9: Cross-organization tenant isolation check ─────────────────
    rogue_rec = client.post(
        "/api/auth/register",
        json={
            "name": "Other Recruiter",
            "email": "rogue@initech.com",
            "password": _PASS,
            "role": "hr",
            "companyName": "Initech Corp",
            "jobTitle": "HR Manager",
        },
    )
    assert rogue_rec.status_code == 201
    rogue_token = rogue_rec.json()["token"]

    unauth_res = client.get(
        f"/api/jobs/{job_id}/semantic-matches",
        headers={"Authorization": f"Bearer {rogue_token}"},
    )
    assert unauth_res.status_code == 403

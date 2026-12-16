"""
Unit & integration tests for HiringWala Embedding Pipeline.
Tests resume and job section preparation, PII exclusion, deterministic chunking,
content hash checking, idempotent reuse, and selective regeneration.
"""

import asyncio
import json
import uuid
from unittest.mock import AsyncMock, patch
import pytest
from sqlalchemy.orm import Session

from app.db.models.user import User
from app.db.models.organization import Organization
from app.db.models.resume import Resume
from app.db.models.job import Job
from app.db.models.embedding import ResumeSectionEmbedding, JobSectionEmbedding, EmbeddingJob
from app.services.consent import CURRENT_AI_CONSENT_POLICY_VERSION, ConsentService
from app.services.embedding_pipeline import (
    prepare_resume_sections,
    prepare_job_sections,
    process_resume_embeddings,
    process_job_embeddings,
)
from app.core.security import hash_password


def test_resume_section_preparation_and_pii_exclusion():
    """Verifies that resume sections are extracted cleanly and personal identifiers
    (name, email, phone, location) are strictly excluded.
    """
    sample_candidate = {
        "name": "Jane Doe",
        "email": "jane.doe@example.com",
        "phone": "+1-555-0199",
        "location": "San Francisco, CA",
        "skills": ["Python", "FastAPI", "PostgreSQL", "Docker"],
        "experience_entries": [
            {
                "title": "Senior Backend Developer",
                "company": "CloudTech",
                "duration": "2021 - Present",
                "responsibilities": "Architected distributed microservices and vector search.",
            }
        ],
        "project_entries": [
            {
                "name": "Semantic Job Matcher",
                "tech_stack": "Python, Gemini, pgvector",
                "description": "Implemented cosine similarity ranking for recruitment.",
            }
        ],
        "degree": "B.Tech Computer Science",
        "college": "Stanford University",
        "graduation_year": 2020,
        "certifications": ["AWS Certified Solutions Architect"],
    }

    resume = Resume(
        candidate_id=uuid.uuid4(),
        filename="test.pdf",
        file_type="pdf",
        file_size=2048,
        storage_path="/path/test.pdf",
        parsed_data=json.dumps(sample_candidate),
    )

    sections = prepare_resume_sections(resume)
    assert len(sections) == 5

    sec_types = [s["section_type"] for s in sections]
    assert "skills" in sec_types
    assert "experience" in sec_types
    assert "projects" in sec_types
    assert "education" in sec_types
    assert "certifications" in sec_types

    # Ensure no PII in any section text
    all_text = " ".join([s["text"] for s in sections])
    assert "Jane Doe" not in all_text
    assert "jane.doe@example.com" not in all_text
    assert "+1-555-0199" not in all_text
    assert "San Francisco" not in all_text

    # Ensure key technical details are preserved
    assert "FastAPI" in all_text
    assert "vector search" in all_text
    assert "AWS Certified Solutions Architect" in all_text
    assert "Stanford University" in all_text


def test_job_section_preparation():
    """Verifies that job sections are correctly categorized into required skills,
    preferred skills, responsibilities, qualifications, and education.
    """
    job = Job(
        organization_id=uuid.uuid4(),
        title="Staff ML Platform Engineer",
        department="AI & Search",
        experience_level="Senior",
        minimum_experience_years=5.0,
        education_requirement="Bachelor's degree in Computer Science or related field",
        required_skills="Python, PyTorch, pgvector, Kubernetes",
        preferred_skills="Go, Triton Inference Server",
        responsibilities="Design scalable vector retrieval architectures and real-time inference.",
        qualifications="Proven track record in high-throughput embedding systems.",
        raw_description="We are seeking an experienced ML engineer to scale our vector search platform.",
    )

    sections = prepare_job_sections(job)
    sec_types = [s["section_type"] for s in sections]

    assert "required_skills" in sec_types
    assert "preferred_skills" in sec_types
    assert "responsibilities" in sec_types
    assert "qualifications" in sec_types
    assert "education" in sec_types


def test_process_resume_embeddings_idempotency_and_selective_regeneration(db: Session):
    """Verifies that the resume embedding pipeline is idempotent:
    - First run generates all section embeddings.
    - Second run with identical content reuses existing embeddings without API calls.
    - Updating a single section regenerates only that section.
    """
    user = User(
        email="pipeline.cand@test.com",
        full_name="Pipeline Candidate",
        role="candidate",
        password_hash=hash_password("Password@123"),
    )
    db.add(user)
    db.flush()

    resume_data = {
        "skills": ["Python", "SQL"],
        "degree": "B.S. Software Engineering",
    }
    resume = Resume(
        candidate_id=user.id,
        filename="cv.pdf",
        file_type="pdf",
        file_size=1024,
        storage_path="/resumes/cv.pdf",
        parsed_data=json.dumps(resume_data),
    )
    db.add(resume)
    db.commit()
    ConsentService.grant_consent(db, user, policy_version=CURRENT_AI_CONSENT_POLICY_VERSION)

    dim = 768
    fake_vectors = [[0.05] * dim, [0.08] * dim]

    with patch("app.services.embedding_pipeline.embedding_service.generate_embeddings", new_callable=AsyncMock) as mock_embed:
        mock_embed.return_value = fake_vectors

        # Run 1: Initial generation (2 sections: skills and education)
        res1 = asyncio.run(process_resume_embeddings(db, resume.id, dimensions=dim))
        assert res1["status"] == "completed"
        assert res1["sections_generated"] == 2
        assert res1["sections_reused"] == 0
        assert mock_embed.await_count == 1

        # Run 2: Exact same content -> Reused 100%, 0 API calls!
        res2 = asyncio.run(process_resume_embeddings(db, resume.id, dimensions=dim))
        assert res2["status"] == "completed"
        assert res2["sections_generated"] == 0
        assert res2["sections_reused"] == 2
        assert mock_embed.await_count == 1  # Unchanged!

        # Run 3: Candidate updates only skills (adds FastAPI and Docker)
        resume_data["skills"] = ["Python", "SQL", "FastAPI", "Docker"]
        resume.parsed_data = json.dumps(resume_data)
        db.commit()

        mock_embed.return_value = [[0.12] * dim]  # Only 1 section needs embedding

        res3 = asyncio.run(process_resume_embeddings(db, resume.id, dimensions=dim))
        assert res3["status"] == "completed"
        assert res3["sections_generated"] == 1  # Only skills regenerated!
        assert res3["sections_reused"] == 1     # Education was reused!
        assert mock_embed.await_count == 2


def test_process_job_embeddings_lifecycle(db: Session):
    """Verifies that job embeddings are generated, stored, and marked completed in EmbeddingJob."""
    user = User(
        email="hr.pipeline@test.com",
        full_name="HR Pipeline",
        role="hr",
        password_hash=hash_password("Password@123"),
    )
    db.add(user)
    db.flush()

    org = Organization(name="Pipeline Corp", slug="pipeline-corp")
    db.add(org)
    db.flush()

    job = Job(
        organization_id=org.id,
        created_by_user_id=user.id,
        title="Backend Engineer",
        required_skills="Python, Django, PostgreSQL",
        responsibilities="Build APIs and maintain database schemas.",
        raw_description="Looking for a backend engineer.",
    )
    db.add(job)
    db.commit()

    dim = 768
    with patch("app.services.embedding_pipeline.embedding_service.generate_embeddings", new_callable=AsyncMock) as mock_embed:
        mock_embed.side_effect = lambda texts, **kw: [[0.02 * (i + 1)] * dim for i in range(len(texts))]

        res = asyncio.run(process_job_embeddings(db, job.id, dimensions=dim))
        assert res["status"] == "completed"
        assert res["sections_generated"] == 3

        # Verify database records
        stored_embs = db.query(JobSectionEmbedding).filter(JobSectionEmbedding.job_id == job.id).all()
        assert len(stored_embs) == 3

        # Verify durable job record
        job_task = db.query(EmbeddingJob).filter(EmbeddingJob.target_id == job.id).first()
        assert job_task is not None
        assert job_task.job_status == "completed"


def test_force_regenerate_bypasses_hash_reuse_for_resume_and_job(db: Session):
    """A1 regression: force_regenerate=True must regenerate unchanged sections and forward bypass_cache=True."""
    cand_user = User(
        email="force.regen.cand@test.com",
        full_name="Force Regen Candidate",
        role="candidate",
        password_hash=hash_password("Password@123"),
    )
    user = User(
        email="force.regen@test.com",
        full_name="Force Regen User",
        role="hr",
        password_hash=hash_password("Password@123"),
    )
    db.add_all([cand_user, user])
    db.flush()
    ConsentService.grant_consent(db, cand_user, policy_version=CURRENT_AI_CONSENT_POLICY_VERSION)

    org = Organization(name="Force Regen Corp", slug=f"force-regen-{uuid.uuid4().hex[:6]}")
    db.add(org)
    db.flush()

    resume = Resume(
        candidate_id=cand_user.id,
        filename="cv.pdf",
        file_type="pdf",
        file_size=512,
        storage_path="/resumes/force_cv.pdf",
        parsed_data=json.dumps({"skills": ["Python", "FastAPI"]}),
    )
    job = Job(
        organization_id=org.id,
        created_by_user_id=user.id,
        title="Backend Engineer",
        required_skills="Python, FastAPI",
        raw_description="Build resilient FastAPI services.",
    )
    db.add_all([resume, job])
    db.commit()

    expected_job_sections = len(prepare_job_sections(job))
    dim = 768
    with patch("app.services.embedding_pipeline.embedding_service.generate_embeddings", new_callable=AsyncMock) as mock_embed:
        mock_embed.side_effect = lambda texts, **kw: [[0.03 * (i + 1)] * dim for i in range(len(texts))]

        # Initial generation
        res_init = asyncio.run(process_resume_embeddings(db, resume.id, dimensions=dim))
        job_init = asyncio.run(process_job_embeddings(db, job.id, dimensions=dim))
        assert res_init["sections_generated"] == 1
        assert job_init["sections_generated"] == expected_job_sections

        # Without force_regenerate -> reused
        res_reuse = asyncio.run(process_resume_embeddings(db, resume.id, dimensions=dim))
        job_reuse = asyncio.run(process_job_embeddings(db, job.id, dimensions=dim))
        assert res_reuse["sections_generated"] == 0 and res_reuse["sections_reused"] == 1
        assert job_reuse["sections_generated"] == 0 and job_reuse["sections_reused"] == expected_job_sections

        # With force_regenerate=True -> bypasses DB hash reuse AND forwards bypass_cache=True
        res_forced = asyncio.run(process_resume_embeddings(db, resume.id, dimensions=dim, force_regenerate=True))
        assert res_forced["status"] == "completed"
        assert res_forced["sections_generated"] == 1
        assert res_forced["sections_reused"] == 0
        assert mock_embed.call_args.kwargs.get("bypass_cache") is True

        job_forced = asyncio.run(process_job_embeddings(db, job.id, dimensions=dim, force_regenerate=True))
        assert job_forced["status"] == "completed"
        assert job_forced["sections_generated"] == expected_job_sections
        assert job_forced["sections_reused"] == 0
        assert mock_embed.call_args.kwargs.get("bypass_cache") is True

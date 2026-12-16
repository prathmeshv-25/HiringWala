"""
Unit tests for HiringWala Embedding Models & Vector Storage.
Tests ResumeSectionEmbedding, JobSectionEmbedding, EmbeddingJob,
foreign keys, unique constraints, and cascade deletions.
"""

import uuid
import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models.user import User
from app.db.models.organization import Organization
from app.db.models.resume import Resume
from app.db.models.job import Job
from app.db.models.embedding import ResumeSectionEmbedding, JobSectionEmbedding, EmbeddingJob
from app.core.security import hash_password


def test_resume_section_embedding_persistence_and_relationships(db: Session):
    """Verifies that ResumeSectionEmbedding correctly persists vectors and links to Resume."""
    user = User(
        email="emb.candidate@test.com",
        full_name="Vector Candidate",
        role="candidate",
        password_hash=hash_password("Password@123"),
    )
    db.add(user)
    db.flush()

    resume = Resume(
        candidate_id=user.id,
        filename="vector_resume.pdf",
        file_type="pdf",
        file_size=1024,
        storage_path="/resumes/vector_resume.pdf",
    )
    db.add(resume)
    db.flush()

    dim = 768
    vector_data = [0.01 * (i % 20) for i in range(dim)]

    emb = ResumeSectionEmbedding(
        resume_id=resume.id,
        section_type="skills",
        chunk_index=0,
        content_hash="abc123hash",
        embedding=vector_data,
        model_name="gemini-embedding-2",
        dimensions=dim,
    )
    db.add(emb)
    db.commit()

    # Query back
    stored = db.query(ResumeSectionEmbedding).filter(ResumeSectionEmbedding.resume_id == resume.id).first()
    assert stored is not None
    assert stored.section_type == "skills"
    assert len(stored.embedding) == 768
    assert stored.resume.id == resume.id
    assert len(resume.section_embeddings) == 1


def test_resume_section_embedding_unique_constraint(db: Session):
    """Verifies that duplicate embeddings for the same resume_id, section_type, chunk_index,
    and model_name are prevented by database constraints.
    """
    user = User(
        email="emb.dup@test.com",
        full_name="Dup Candidate",
        role="candidate",
        password_hash=hash_password("Password@123"),
    )
    db.add(user)
    db.flush()

    resume = Resume(
        candidate_id=user.id,
        filename="dup_resume.pdf",
        file_type="pdf",
        file_size=1024,
        storage_path="/resumes/dup_resume.pdf",
    )
    db.add(resume)
    db.flush()

    emb1 = ResumeSectionEmbedding(
        resume_id=resume.id,
        section_type="skills",
        chunk_index=0,
        content_hash="hash1",
        embedding=[0.1] * 768,
        model_name="gemini-embedding-2",
        dimensions=768,
    )
    db.add(emb1)
    db.commit()

    # Attempt duplicate insert with same (resume_id, section_type, chunk_index, model_name)
    emb2 = ResumeSectionEmbedding(
        resume_id=resume.id,
        section_type="skills",
        chunk_index=0,
        content_hash="hash2",
        embedding=[0.2] * 768,
        model_name="gemini-embedding-2",
        dimensions=768,
    )
    db.add(emb2)
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_job_section_embedding_and_cascade_deletion(db: Session):
    """Verifies that JobSectionEmbedding links to Job, and deleting the Job
    automatically cascades and deletes all associated embeddings.
    """
    user = User(
        email="hr.jobemb@test.com",
        full_name="HR Poster",
        role="hr",
        password_hash=hash_password("Password@123"),
    )
    db.add(user)
    db.flush()

    org = Organization(name="Vector Tech Corp", slug="vector-tech")
    db.add(org)
    db.flush()

    job = Job(
        organization_id=org.id,
        created_by_user_id=user.id,
        title="Vector Search Engineer",
        raw_description="Looking for an engineer skilled in pgvector and Gemini.",
    )
    db.add(job)
    db.flush()

    emb = JobSectionEmbedding(
        job_id=job.id,
        section_type="required_skills",
        chunk_index=0,
        content_hash="jobhash1",
        embedding=[0.3] * 768,
        model_name="gemini-embedding-2",
        dimensions=768,
    )
    db.add(emb)
    db.commit()

    assert len(job.section_embeddings) == 1

    # Delete Job -> section embedding must cascade delete
    db.delete(job)
    db.commit()

    count = db.query(JobSectionEmbedding).filter(JobSectionEmbedding.job_id == job.id).count()
    assert count == 0


def test_embedding_job_queue_persistence(db: Session):
    """Verifies that durable EmbeddingJob items can be tracked, queried, and updated."""
    target_id = uuid.uuid4()
    job = EmbeddingJob(
        target_type="resume",
        target_id=target_id,
        job_status="pending",
        retry_count=0,
        max_retries=3,
    )
    db.add(job)
    db.commit()

    fetched = db.query(EmbeddingJob).filter(EmbeddingJob.target_id == target_id).first()
    assert fetched is not None
    assert fetched.job_status == "pending"

    # Mark completed
    fetched.job_status = "completed"
    db.commit()

    updated = db.query(EmbeddingJob).filter(EmbeddingJob.target_id == target_id).first()
    assert updated.job_status == "completed"

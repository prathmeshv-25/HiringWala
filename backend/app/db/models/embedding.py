"""
SQLAlchemy models for HiringWala Embedding Foundation and Vector Storage.
Supports pgvector vector(768) in PostgreSQL and JSON in SQLite test environments.
Provides section-level embeddings for resumes, jobs, and durable embedding job tracking.
"""

import uuid
from datetime import datetime
from typing import Optional
from sqlalchemy import Column, DateTime, ForeignKey, Index, Integer, JSON, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship
from pgvector.sqlalchemy import Vector

from app.core.database import Base
from app.db.models.base import GUID, TimestampMixin, new_uuid


class ResumeSectionEmbedding(Base, TimestampMixin):
    """Stores dense vector embeddings for individual sections of a candidate's resume."""
    __tablename__ = "resume_section_embeddings"
    __table_args__ = (
        UniqueConstraint("resume_id", "section_type", "chunk_index", "model_name", name="uq_resume_section_chunk_model"),
        Index("ix_resume_embeddings_resume_section", "resume_id", "section_type"),
        Index("ix_resume_embeddings_model_dims", "model_name", "dimensions"),
    )

    id: Mapped[uuid.UUID] = mapped_column(GUID(), primary_key=True, default=new_uuid)
    resume_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("resumes.id", ondelete="CASCADE"), nullable=False, index=True
    )
    section_type: Mapped[str] = mapped_column(String(50), nullable=False, index=True)  # skills, experience, projects, education, certifications, summary
    chunk_index: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    embedding = mapped_column(Vector(768).with_variant(JSON, "sqlite"), nullable=False)
    model_name: Mapped[str] = mapped_column(String(100), default="gemini-embedding-2", nullable=False)
    dimensions: Mapped[int] = mapped_column(Integer, default=768, nullable=False)

    resume: Mapped["Resume"] = relationship("Resume", back_populates="section_embeddings")


class JobSectionEmbedding(Base, TimestampMixin):
    """Stores dense vector embeddings for individual sections of a job requirement."""
    __tablename__ = "job_section_embeddings"
    __table_args__ = (
        UniqueConstraint("job_id", "section_type", "chunk_index", "model_name", name="uq_job_section_chunk_model"),
        Index("ix_job_embeddings_job_section", "job_id", "section_type"),
        Index("ix_job_embeddings_model_dims", "model_name", "dimensions"),
    )

    id: Mapped[uuid.UUID] = mapped_column(GUID(), primary_key=True, default=new_uuid)
    job_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    section_type: Mapped[str] = mapped_column(String(50), nullable=False, index=True)  # required_skills, preferred_skills, responsibilities, qualifications, education
    chunk_index: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    embedding = mapped_column(Vector(768).with_variant(JSON, "sqlite"), nullable=False)
    model_name: Mapped[str] = mapped_column(String(100), default="gemini-embedding-2", nullable=False)
    dimensions: Mapped[int] = mapped_column(Integer, default=768, nullable=False)

    job: Mapped["Job"] = relationship("Job", back_populates="section_embeddings")


class EmbeddingJob(Base, TimestampMixin):
    """Durable job queue for background embedding generation and retries."""
    __tablename__ = "embedding_jobs"
    __table_args__ = (
        Index("ix_embedding_jobs_status_next_retry", "job_status", "next_retry_at"),
        Index("ix_embedding_jobs_target", "target_type", "target_id"),
        Index("ix_embedding_jobs_claim_lease", "job_status", "lease_expires_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(GUID(), primary_key=True, default=new_uuid)
    target_type: Mapped[str] = mapped_column(String(20), nullable=False)  # 'resume' or 'job'
    target_id: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False, index=True)
    job_status: Mapped[str] = mapped_column(String(30), default="pending", nullable=False, index=True)  # pending, processing, completed, failed, cancelled
    retry_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    max_retries: Mapped[int] = mapped_column(Integer, default=3, nullable=False)
    infra_retry_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    max_infra_retries: Mapped[int] = mapped_column(Integer, default=10, server_default="10", nullable=False)
    last_failure_kind: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    claim_token: Mapped[Optional[uuid.UUID]] = mapped_column(GUID(), nullable=True)
    claim_generation: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    lease_expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    next_retry_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

import uuid
from datetime import datetime
from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.db.models.base import GUID, TimestampMixin, new_uuid


class Screening(Base, TimestampMixin):
    __tablename__ = "screenings"
    __table_args__ = (
        Index("ix_screenings_job_score", "job_id", "overall_score"),
        Index("ix_screenings_job_eligibility", "job_id", "eligibility_passed"),
        Index("ix_screenings_candidate_job", "candidate_id", "job_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(GUID(), primary_key=True, default=new_uuid)
    application_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("applications.id", ondelete="CASCADE"), unique=True, nullable=False, index=True
    )
    job_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    candidate_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )

    # Three-Layer Scores
    overall_score: Mapped[float] = mapped_column(Float, nullable=False, index=True)
    skills_score: Mapped[float] = mapped_column(Float, nullable=False)
    experience_score: Mapped[float] = mapped_column(Float, nullable=False)
    education_score: Mapped[float] = mapped_column(Float, nullable=False)
    semantic_score: Mapped[float] = mapped_column(Float, default=70.0, nullable=False)

    # Layer 1: Eligibility check
    eligibility_passed: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False, index=True)
    eligibility_reasons: Mapped[str | None] = mapped_column(Text, nullable=True)  # JSON list

    # Extraction confidence & review flags
    extraction_confidence: Mapped[float] = mapped_column(Float, default=1.0, nullable=False)
    needs_human_review: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    human_review_reasons: Mapped[str | None] = mapped_column(Text, nullable=True)  # JSON list

    # Structured explanations
    strengths: Mapped[str | None] = mapped_column(Text, nullable=True)  # JSON list
    gaps: Mapped[str | None] = mapped_column(Text, nullable=True)  # JSON list
    explanation: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Recruiter override (human decision is always sovereign)
    recruiter_override: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    recruiter_override_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    recruiter_override_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    reviewed_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    application: Mapped["Application"] = relationship(back_populates="screening")
    skill_results: Mapped[list["ScreeningSkillResult"]] = relationship(
        back_populates="screening", cascade="all, delete-orphan"
    )


class ScreeningSkillResult(Base, TimestampMixin):
    __tablename__ = "screening_skill_results"

    id: Mapped[uuid.UUID] = mapped_column(GUID(), primary_key=True, default=new_uuid)
    screening_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("screenings.id", ondelete="CASCADE"), nullable=False, index=True
    )
    skill_name: Mapped[str] = mapped_column(String(255), nullable=False)
    match_type: Mapped[str] = mapped_column(String(50), nullable=False)  # matched, partial, missing
    match_score: Mapped[float] = mapped_column(Float, nullable=False)  # 0 to 100
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    evidence: Mapped[str | None] = mapped_column(Text, nullable=True)

    screening: Mapped["Screening"] = relationship(back_populates="skill_results")

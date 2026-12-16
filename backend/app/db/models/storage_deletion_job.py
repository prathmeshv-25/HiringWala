import uuid
from datetime import datetime, timezone
from sqlalchemy import DateTime, Index, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.db.models.base import GUID, new_uuid


class StorageDeletionJob(Base):
    """Durable tracking table for storage deletion jobs across Supabase and local disks.
    Ensures that file deletions survive database transactions and are retryable upon failure.
    Survives deletion of associated resume or candidate account records.
    """
    __tablename__ = "storage_deletion_jobs"

    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=new_uuid)
    storage_provider: Mapped[str] = mapped_column(String(50), nullable=False, default="local")
    storage_path: Mapped[str] = mapped_column(String(1024), nullable=False)
    storage_bucket: Mapped[str | None] = mapped_column(String(255), nullable=True, default="resumes")
    resource_type: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    job_status: Mapped[str] = mapped_column(String(50), nullable=False, default="pending", index=True)
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_retries: Mapped[int] = mapped_column(Integer, nullable=False, default=5)
    next_retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        server_default=func.now(),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        server_default=func.now(),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    __table_args__ = (
        Index("ix_storage_deletion_jobs_status_next_retry", "job_status", "next_retry_at"),
    )

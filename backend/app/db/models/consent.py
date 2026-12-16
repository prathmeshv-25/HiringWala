import uuid
from datetime import datetime
from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.db.models.base import GUID, TimestampMixin, new_uuid


class Consent(Base, TimestampMixin):
    __tablename__ = "consents"
    __table_args__ = (
        Index("ix_consents_user_type_created", "user_id", "consent_type", "created_at"),
        Index("ix_consents_enqueue_status", "embedding_enqueue_status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(GUID(), primary_key=True, default=new_uuid)
    user_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    consent_type: Mapped[str] = mapped_column(String(100), nullable=False)  # third_party_ai_processing, data_processing
    agreed: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    policy_version: Mapped[str] = mapped_column(String(50), default="1.0", nullable=False)
    provider_scope: Mapped[str] = mapped_column(
        String(100), default="gemini", server_default="gemini", nullable=False
    )
    embedding_enqueue_status: Mapped[str] = mapped_column(
        String(30), default="not_applicable", server_default="not_applicable", nullable=False
    )
    ip_address: Mapped[str | None] = mapped_column(String(100), nullable=True)
    granted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    user: Mapped["User"] = relationship(back_populates="consents")


class RetentionPolicy(Base, TimestampMixin):
    __tablename__ = "retention_policies"

    id: Mapped[uuid.UUID] = mapped_column(GUID(), primary_key=True, default=new_uuid)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("organizations.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    retention_days: Mapped[int] = mapped_column(Integer, default=365, nullable=False)
    auto_delete_resumes: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    anonymize_on_delete: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

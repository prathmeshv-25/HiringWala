import uuid
from sqlalchemy import Float, ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.db.models.base import GUID, TimestampMixin, new_uuid


class Offer(Base, TimestampMixin):
    __tablename__ = "offers"
    __table_args__ = (
        Index("ix_offers_app_status", "application_id", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(GUID(), primary_key=True, default=new_uuid)
    application_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("applications.id", ondelete="CASCADE"), nullable=False, index=True
    )
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    designation: Mapped[str] = mapped_column(String(255), nullable=False)
    offered_salary: Mapped[str] = mapped_column(String(100), nullable=False)
    salary_numerical: Mapped[float | None] = mapped_column(Float, nullable=True)
    currency: Mapped[str] = mapped_column(String(10), default="USD", nullable=False)
    joining_date: Mapped[str] = mapped_column(String(100), nullable=False)
    expiry_date: Mapped[str | None] = mapped_column(String(100), nullable=True)
    offer_letter_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    offer_letter_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    status: Mapped[str] = mapped_column(String(50), default="draft", nullable=False, index=True)  # draft, sent, accepted, rejected, expired
    candidate_notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    application: Mapped["Application"] = relationship(back_populates="offers")

from datetime import date, datetime, timezone
import re
from pydantic import BaseModel, Field, field_validator, model_validator


def _parse_iso_date(raw: str, field_name: str) -> date:
    cleaned = raw.strip()
    try:
        return date.fromisoformat(cleaned[:10])
    except ValueError as exc:
        raise ValueError(f"{field_name} must be a valid YYYY-MM-DD date.") from exc


class OfferDraftRequest(BaseModel):
    applicationId: str
    offeredSalary: str = Field(..., min_length=1)
    joiningDate: str = Field(..., min_length=8)
    designation: str | None = None
    offerText: str | None = None
    expiryDate: str | None = None

    @field_validator("offeredSalary")
    @classmethod
    def validate_offered_salary(cls, v: str) -> str:
        trimmed = v.strip()
        if not trimmed:
            raise ValueError("Offered compensation cannot be empty.")
        if re.search(r"-\s*\d", trimmed):
            raise ValueError("Offered compensation must be positive.")
        nums = [float(m.replace(",", "")) for m in re.findall(r"\d[\d,]*(?:\.\d+)?", trimmed)]
        if not nums or max(nums) <= 0:
            raise ValueError("Offered compensation must include a positive numeric amount.")
        return trimmed

    @field_validator("joiningDate")
    @classmethod
    def validate_joining_date(cls, v: str) -> str:
        parsed = _parse_iso_date(v, "joiningDate")
        today = datetime.now(timezone.utc).date()
        if parsed < today:
            raise ValueError("Joining date cannot be in the past.")
        return parsed.isoformat()

    @field_validator("expiryDate")
    @classmethod
    def validate_expiry_date(cls, v: str | None) -> str | None:
        if v is None or not v.strip():
            return None
        parsed = _parse_iso_date(v, "expiryDate")
        today = datetime.now(timezone.utc).date()
        if parsed < today:
            raise ValueError("Offer acceptance deadline cannot be in the past.")
        return parsed.isoformat()

    @model_validator(mode="after")
    def validate_date_order(self):
        if self.expiryDate:
            join_dt = date.fromisoformat(self.joiningDate)
            exp_dt = date.fromisoformat(self.expiryDate)
            if exp_dt > join_dt:
                raise ValueError("Offer acceptance deadline must be on or before the joining date.")
        return self


class OfferStatusUpdateRequest(BaseModel):
    status: str  # sent, accepted, rejected, expired
    candidateNotes: str | None = None


class OfferResponse(BaseModel):
    id: str
    application_id: str
    candidate_name: str | None = None
    candidate_email: str | None = None
    job_title: str | None = None
    company_name: str | None = None
    designation: str
    offered_salary: str
    joining_date: str
    expiry_date: str | None = None
    offer_letter_text: str | None = None
    status: str
    candidate_notes: str | None = None
    created_at: datetime

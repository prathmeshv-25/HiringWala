from datetime import datetime
from pydantic import BaseModel, Field


class OfferDraftRequest(BaseModel):
    applicationId: str
    offeredSalary: str = Field(..., min_length=2)
    joiningDate: str = Field(..., min_length=4)
    designation: str | None = None
    offerText: str | None = None
    expiryDate: str | None = None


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

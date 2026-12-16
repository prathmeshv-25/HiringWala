from pydantic import BaseModel, Field


class AdHocScoreRequest(BaseModel):
    resumeText: str = Field(..., min_length=20)
    jobId: str | None = None
    jobTitle: str | None = None
    jobDescription: str | None = None
    requiredSkills: str | None = None


class RecruiterOverrideRequest(BaseModel):
    overrideScore: float = Field(..., ge=0.0, le=100.0)
    overrideNotes: str = Field(..., min_length=5, description="Mandatory audit trail justification for overriding AI score")
    stageTransition: str | None = None  # optionally move to 'shortlisted', 'interview_scheduled', etc.


class ScreeningResponse(BaseModel):
    id: str
    application_id: str
    overall_score: float
    skills_score: float
    experience_score: float
    education_score: float
    semantic_score: float
    eligibility_passed: bool
    eligibility_reasons: list[str]
    extraction_confidence: float
    needs_human_review: bool
    human_review_reasons: list[str]
    strengths: list[str]
    gaps: list[str]
    explanation: str
    recruiter_override: bool = False
    recruiter_override_score: float | None = None
    recruiter_override_notes: str | None = None

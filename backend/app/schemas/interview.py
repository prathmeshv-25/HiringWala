from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse
from pydantic import BaseModel, Field, field_validator, model_validator


class InterviewCreateRequest(BaseModel):
    applicationId: str
    roundName: str = Field(..., min_length=2)
    roundType: str = "technical"
    scheduledAt: datetime
    durationMinutes: int = Field(default=45, ge=15, le=240)
    meetingLink: str | None = None
    interviewerName: str | None = None
    notes: str | None = None

    @field_validator("roundName")
    @classmethod
    def validate_round_name(cls, v: str) -> str:
        trimmed = v.strip()
        if len(trimmed) < 2:
            raise ValueError("Round name must be at least 2 characters.")
        return trimmed

    @field_validator("scheduledAt")
    @classmethod
    def validate_scheduled_at_future(cls, v: datetime) -> datetime:
        dt = v if v.tzinfo is not None else v.replace(tzinfo=timezone.utc)
        now = datetime.now(timezone.utc)
        if dt < now - timedelta(minutes=5):
            raise ValueError("Interview date and time must be scheduled in the future.")
        return dt

    @field_validator("meetingLink")
    @classmethod
    def validate_meeting_link(cls, v: str | None) -> str | None:
        if v is None:
            return None
        trimmed = v.strip()
        if not trimmed:
            return None
        parsed = urlparse(trimmed)
        if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
            raise ValueError("Meeting link must be a valid URL starting with https:// or http://.")
        return trimmed

    @model_validator(mode="before")
    @classmethod
    def normalize_create(cls, data):
        if isinstance(data, dict):
            if "application_id" in data and not data.get("applicationId"):
                data["applicationId"] = data["application_id"]
            if "round_name" in data and not data.get("roundName"):
                data["roundName"] = data["round_name"]
            if "round_type" in data and not data.get("roundType"):
                data["roundType"] = data["round_type"]
            if "scheduled_at" in data and not data.get("scheduledAt"):
                data["scheduledAt"] = data["scheduled_at"]
            if "duration_minutes" in data and data.get("durationMinutes") is None:
                data["durationMinutes"] = data["duration_minutes"]
            if "meeting_link" in data and not data.get("meetingLink"):
                data["meetingLink"] = data["meeting_link"]
        return data


class InterviewEvaluationRequest(BaseModel):
    technicalScore: float = Field(default=85.0, ge=0, le=100)
    communicationScore: float = Field(default=80.0, ge=0, le=100)
    problemSolvingScore: float = Field(default=85.0, ge=0, le=100)
    overallScore: float = Field(default=83.3, ge=0, le=100)
    recommendation: str = "hire"  # strong_hire, hire, hold, reject
    strengths: str | None = None
    weaknesses: str | None = None
    feedback: str | None = None

    @model_validator(mode="before")
    @classmethod
    def normalize_evaluation(cls, data):
        if isinstance(data, dict):
            if "technicalRating" in data and not data.get("technicalScore"):
                data["technicalScore"] = float(data["technicalRating"])
            if "communicationRating" in data and not data.get("communicationScore"):
                data["communicationScore"] = float(data["communicationRating"])
            if "problemSolvingRating" in data and not data.get("problemSolvingScore"):
                data["problemSolvingScore"] = float(data["problemSolvingRating"])
            if "notes" in data and not data.get("feedback"):
                data["feedback"] = data["notes"]
            if not data.get("overallScore") and data.get("technicalScore") and data.get("communicationScore") and data.get("problemSolvingScore"):
                data["overallScore"] = round((float(data["technicalScore"]) + float(data["communicationScore"]) + float(data["problemSolvingScore"])) / 3.0, 1)
        return data


class InterviewResponse(BaseModel):
    id: str
    application_id: str
    candidate_name: str | None = None
    candidate_email: str | None = None
    job_title: str | None = None
    company_name: str | None = None
    round_name: str
    round_type: str
    scheduled_at: datetime
    duration_minutes: int
    meeting_link: str | None = None
    interviewer_name: str | None = None
    status: str
    notes: str | None = None
    created_at: datetime

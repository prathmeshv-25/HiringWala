import uuid
from datetime import datetime
from pydantic import BaseModel, model_validator


class ApplicationCreateRequest(BaseModel):
    jobId: str | None = None
    job_id: str | None = None
    coverLetter: str | None = None
    cover_letter: str | None = None
    expectedCtc: str | None = None
    expected_ctc: str | None = None
    noticePeriod: str | None = None
    notice_period: str | None = None
    resumeUrl: str | None = None
    resume_url: str | None = None
    resumeFilename: str | None = None
    resume_filename: str | None = None
    resumeText: str | None = None
    resume_text: str | None = None

    @model_validator(mode="before")
    @classmethod
    def normalize_fields(cls, data):
        if isinstance(data, dict):
            if "job_id" in data and not data.get("jobId"):
                data["jobId"] = data["job_id"]
            if "jobId" in data and not data.get("job_id"):
                data["job_id"] = data["jobId"]
            if "cover_letter" in data and not data.get("coverLetter"):
                data["coverLetter"] = data["cover_letter"]
            if "expected_ctc" in data and not data.get("expectedCtc"):
                data["expectedCtc"] = data["expected_ctc"]
            if "expectedCtc" in data and not data.get("expected_ctc"):
                data["expected_ctc"] = data["expectedCtc"]
            if "notice_period" in data and not data.get("noticePeriod"):
                data["noticePeriod"] = data["notice_period"]
            if "noticePeriod" in data and not data.get("notice_period"):
                data["notice_period"] = data["noticePeriod"]
            if "resume_url" in data and not data.get("resumeUrl"):
                data["resumeUrl"] = data["resume_url"]
            if "resume_filename" in data and not data.get("resumeFilename"):
                data["resumeFilename"] = data["resume_filename"]
            if "resume_text" in data and not data.get("resumeText"):
                data["resumeText"] = data["resume_text"]
        return data


class ApplicationStatusUpdateRequest(BaseModel):
    status: str  # under_review, shortlisted, interview_scheduled, interview_done, offered, hired, rejected
    notes: str | None = None


class ApplicationResponse(BaseModel):
    id: str
    job_id: str
    candidate_id: str
    job_title: str | None = None
    company_name: str | None = None
    candidate_name: str | None = None
    candidate_email: str | None = None
    candidate_phone: str | None = None
    status: str
    cover_letter: str | None = None
    expected_ctc: str | None = None
    notice_period: str | None = None
    resume_url: str | None = None
    resume_filename: str | None = None
    ai_score: float | None = None
    skill_match_score: float | None = None
    resume_score: float | None = None
    interview_score: float | None = None
    final_score: float | None = None
    ranking_position: int | None = None
    ai_notes: str | None = None
    analysis_data: str | None = None
    created_at: datetime

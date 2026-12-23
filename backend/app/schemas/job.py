import re
import uuid
from datetime import datetime
from typing import Any
from pydantic import BaseModel, Field, model_validator


def parse_salary_range_py(val: str | None) -> tuple[float | None, float | None]:
    if not val or not isinstance(val, str):
        return None, None
    s = val.strip()
    if not s or s.lower() in ("competitive", "negotiable", "—", "-"):
        return None, None

    up_to = re.search(r"(?:up\s*to|max(?:imum)?)\s*₹?\s*([\d.]+)\s*(?:lpa|l|lac|lakh)?", s, re.IGNORECASE)
    if up_to:
        try:
            num = float(up_to.group(1))
            max_val = num * 100000.0 if num < 1000 else num
            return None, max_val
        except ValueError:
            pass

    clean = re.sub(r"[₹$,]|rs\.?", "", s, flags=re.IGNORECASE)
    nums = [float(m) for m in re.findall(r"\d+(?:\.\d+)?", clean)]
    if not nums:
        return None, None
    if len(nums) == 1:
        n = nums[0] * 100000.0 if nums[0] < 1000 else nums[0]
        return n, n
    low, high = nums[0], nums[1]
    if low > high:
        low, high = high, low
    min_val = low * 100000.0 if low < 1000 else low
    max_val = high * 100000.0 if high < 1000 else high
    return min_val, max_val


_ALLOWED_JOB_STATUSES = {
    "draft": "Draft",
    "active": "Active",
    "closed": "Closed",
    "paused": "Paused",
}


def normalize_job_status(val: str | None, default: str = "Active") -> str:
    if val is None or not str(val).strip():
        return default
    cleaned = str(val).strip().lower()
    if cleaned not in _ALLOWED_JOB_STATUSES:
        raise ValueError(f"Invalid job status '{val}'. Allowed values: Draft, Active, Paused, Closed.")
    return _ALLOWED_JOB_STATUSES[cleaned]


class JobCreateRequest(BaseModel):
    title: str = Field(..., min_length=2, max_length=255)
    department: str | None = None
    location: str | None = None
    workplaceType: str | None = "Remote"
    employmentType: str | None = "Full-time"
    experienceLevel: str | None = "Mid"
    experienceMin: float | None = 2.0
    educationRequirement: str | None = "Bachelor's Degree"
    requiredWorkAuthorization: str | None = None
    description: str = ""
    responsibilities: str | None = None
    qualifications: str | None = None
    skillsRequired: str | None = None  # Comma separated
    preferredSkills: str | None = None
    salaryMin: float | None = None
    salaryMax: float | None = None
    salary_min: float | None = None
    salary_max: float | None = None
    salaryRange: str | None = None
    salary_range: str | None = None
    salaryCurrency: str | None = "INR"
    status: str | None = "Active"

    @model_validator(mode="before")
    @classmethod
    def resolve_salaries(cls, data: Any):
        if not isinstance(data, dict):
            return data
        if data.get("salaryMin") is None and data.get("salary_min") is not None:
            data["salaryMin"] = data["salary_min"]
        if data.get("salaryMax") is None and data.get("salary_max") is not None:
            data["salaryMax"] = data["salary_max"]

        salary_str = data.get("salaryRange") or data.get("salary_range")
        if (data.get("salaryMin") is None and data.get("salaryMax") is None) and salary_str:
            p_min, p_max = parse_salary_range_py(str(salary_str))
            if p_min is not None:
                data["salaryMin"] = p_min
            if p_max is not None:
                data["salaryMax"] = p_max

        if not data.get("salaryCurrency"):
            data["salaryCurrency"] = "INR"

        if data.get("description") is None:
            data["description"] = ""

        return data

    @model_validator(mode="after")
    def validate_status_and_requirements(self):
        self.title = (self.title or "").strip()
        self.status = normalize_job_status(self.status, default="Active")
        desc = (self.description or "").strip()
        if self.status != "Draft":
            if len(desc) < 10:
                raise ValueError("Job description must be at least 10 characters when publishing a job.")
            if not (self.location or "").strip():
                self.location = "Remote"
        self.description = desc
        return self


class JobUpdateRequest(BaseModel):
    title: str | None = None
    department: str | None = None
    location: str | None = None
    workplaceType: str | None = None
    employmentType: str | None = None
    experienceLevel: str | None = None
    experienceMin: float | None = None
    educationRequirement: str | None = None
    requiredWorkAuthorization: str | None = None
    description: str | None = None
    responsibilities: str | None = None
    qualifications: str | None = None
    skillsRequired: str | None = None
    preferredSkills: str | None = None
    salaryMin: float | None = None
    salaryMax: float | None = None
    salary_min: float | None = None
    salary_max: float | None = None
    salaryRange: str | None = None
    salary_range: str | None = None
    salaryCurrency: str | None = None
    status: str | None = None

    @model_validator(mode="before")
    @classmethod
    def resolve_salaries(cls, data: Any):
        if not isinstance(data, dict):
            return data
        if data.get("salaryMin") is None and data.get("salary_min") is not None:
            data["salaryMin"] = data["salary_min"]
        if data.get("salaryMax") is None and data.get("salary_max") is not None:
            data["salaryMax"] = data["salary_max"]

        salary_str = data.get("salaryRange") or data.get("salary_range")
        if (data.get("salaryMin") is None and data.get("salaryMax") is None) and salary_str:
            p_min, p_max = parse_salary_range_py(str(salary_str))
            if p_min is not None:
                data["salaryMin"] = p_min
            if p_max is not None:
                data["salaryMax"] = p_max

        return data

    @model_validator(mode="after")
    def validate_optional_status(self):
        if self.status is not None:
            self.status = normalize_job_status(self.status)
        return self


class JobResponse(BaseModel):
    id: str
    organization_id: str
    company_name: str | None = None
    title: str
    department: str | None = None
    location: str | None = None
    workplace_type: str = "Remote"
    employment_type: str = "Full-time"
    experience_level: str = "Mid"
    experience_min: float | None = None
    education_requirement: str | None = None
    description: str
    responsibilities: str | None = None
    qualifications: str | None = None
    skills_required: str | None = None
    preferred_skills: str | None = None
    salary_min: float | None = None
    salary_max: float | None = None
    salary_currency: str = "USD"
    status: str = "Active"
    applicants_count: int = 0
    created_at: datetime
    updated_at: datetime | None = None

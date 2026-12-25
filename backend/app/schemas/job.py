import re
import uuid
from datetime import datetime
from typing import Any
from pydantic import BaseModel, Field, model_validator


_ALLOWED_EMPTY_SALARY_STRINGS = frozenset({"competitive", "negotiable", "tbd", "not disclosed", "—", "-"})
_NEGATIVE_SALARY_RE = re.compile(
    r"(?:^\s*(?:up\s*to|max(?:imum)?|₹|\$|rs\.?)?\s*-\s*\d)"
    r"|(?:(?:to|-|,)\s*(?:₹|\$|rs\.?)?\s*-\s*\d)",
    re.IGNORECASE,
)


def _normalize_salary_currency(raw_currency: Any, default: str | None = None) -> str | None:
    if raw_currency is None:
        return default
    cleaned = str(raw_currency).strip().upper()
    if not cleaned:
        return default
    if not re.fullmatch(r"[A-Z]{3,10}", cleaned):
        raise ValueError("Invalid salary currency code.")
    return cleaned


def parse_salary_range_py(val: str | None, currency: str | None = None) -> tuple[float | None, float | None]:
    if not val or not isinstance(val, str):
        return None, None
    s = val.strip()
    if not s or s.lower() in _ALLOWED_EMPTY_SALARY_STRINGS:
        return None, None

    if _NEGATIVE_SALARY_RE.search(s):
        raise ValueError("Salary values cannot be negative.")

    has_usd_marker = bool(re.search(r"\$|\busd\b", s, re.IGNORECASE))
    has_inr_marker = bool(re.search(r"₹|\brs\.?\b|\blpa\b|\blac\b|\blakh\b", s, re.IGNORECASE))
    if has_usd_marker and not has_inr_marker:
        effective_currency = "USD"
    elif has_inr_marker and not has_usd_marker:
        effective_currency = "INR"
    else:
        effective_currency = (currency or "INR").strip().upper() or "INR"

    if effective_currency == "USD":
        def _to_usd(num_str: str, has_k: bool) -> float:
            num = float(num_str)
            if has_k:
                return round(num * 1000.0, 2)
            return round(num * 1000.0, 2) if num < 1000 else round(num, 2)

        up_to_usd = re.search(
            r"^(?:up\s*to|max(?:imum)?)\s*\$?\s*([\d,]+(?:\.\d+)?)\s*(k)?(?:\s*usd)?$",
            s,
            re.IGNORECASE,
        )
        if up_to_usd:
            return None, _to_usd(up_to_usd.group(1).replace(",", ""), bool(up_to_usd.group(2)))

        clean_usd = re.sub(r"\$|usd|,", "", s, flags=re.IGNORECASE)
        usd_matches = re.findall(r"(\d+(?:\.\d+)?)\s*(k)?", clean_usd, flags=re.IGNORECASE)
        if not usd_matches:
            raise ValueError("Invalid USD salary range format.")
        # Reject trailing non-numeric garbage when text has unexpected words beyond separators
        stripped_leftover = re.sub(r"\d+(?:\.\d+)?\s*k?|\b(?:to|up|max|maximum|per|year|yr|pa)\b|[\s\-–—/]+", "", clean_usd, flags=re.IGNORECASE)
        if stripped_leftover:
            raise ValueError("Invalid USD salary range format.")

        vals = [_to_usd(n, bool(k)) for n, k in usd_matches]
        if len(vals) == 1:
            return vals[0], vals[0]
        low, high = vals[0], vals[1]
        if low > high:
            low, high = high, low
        return low, high

    up_to = re.search(
        r"^(?:up\s*to|max(?:imum)?)\s*₹?\s*([\d,]+(?:\.\d+)?)\s*(?:lpa|l|lac|lakh)?$",
        s,
        re.IGNORECASE,
    )
    if up_to:
        num = float(up_to.group(1).replace(",", ""))
        max_val = round(num * 100000.0, 2) if num < 1000 else round(num, 2)
        return None, max_val

    clean = re.sub(r"₹|rs\.?|\$|,|inr", "", s, flags=re.IGNORECASE)
    nums = [float(m) for m in re.findall(r"\d+(?:\.\d+)?", clean)]
    if not nums:
        raise ValueError("Invalid salary range format.")
    stripped_leftover = re.sub(
        r"\d+(?:\.\d+)?|\b(?:lpa|lac|lakh|lakhs|l|pa|to|up|max|maximum|per|annum)\b|[\s\-–—/]+",
        "",
        clean,
        flags=re.IGNORECASE,
    )
    if stripped_leftover:
        raise ValueError("Invalid salary range format.")

    if len(nums) == 1:
        n = round(nums[0] * 100000.0, 2) if nums[0] < 1000 else round(nums[0], 2)
        return n, n
    low, high = nums[0], nums[1]
    if low > high:
        low, high = high, low
    min_val = round(low * 100000.0, 2) if low < 1000 else round(low, 2)
    max_val = round(high * 100000.0, 2) if high < 1000 else round(high, 2)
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

        normalized_currency = _normalize_salary_currency(
            data.get("salaryCurrency") if data.get("salaryCurrency") is not None else data.get("salary_currency"),
            default="INR",
        )
        data["salaryCurrency"] = normalized_currency

        salary_str = data.get("salaryRange") or data.get("salary_range")
        if (data.get("salaryMin") is None and data.get("salaryMax") is None) and salary_str:
            p_min, p_max = parse_salary_range_py(str(salary_str), currency=normalized_currency)
            if p_min is not None:
                data["salaryMin"] = p_min
            if p_max is not None:
                data["salaryMax"] = p_max

        if data.get("description") is None:
            data["description"] = ""

        return data

    @model_validator(mode="after")
    def validate_status_and_requirements(self):
        self.title = (self.title or "").strip()
        self.status = normalize_job_status(self.status, default="Active")
        if self.salaryMin is not None and self.salaryMin < 0:
            raise ValueError("Minimum salary cannot be negative.")
        if self.salaryMax is not None and self.salaryMax < 0:
            raise ValueError("Maximum salary cannot be negative.")
        if self.salaryMin is not None and self.salaryMax is not None and self.salaryMin > self.salaryMax:
            raise ValueError("Minimum salary cannot exceed maximum salary.")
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

        raw_currency = data.get("salaryCurrency") if data.get("salaryCurrency") is not None else data.get("salary_currency")
        normalized_currency = _normalize_salary_currency(raw_currency, default=None)
        if raw_currency is not None:
            data["salaryCurrency"] = normalized_currency

        salary_str = data.get("salaryRange") or data.get("salary_range")
        if (data.get("salaryMin") is None and data.get("salaryMax") is None) and salary_str:
            p_min, p_max = parse_salary_range_py(str(salary_str), currency=normalized_currency)
            if p_min is not None:
                data["salaryMin"] = p_min
            if p_max is not None:
                data["salaryMax"] = p_max

        return data

    @model_validator(mode="after")
    def validate_optional_status(self):
        if self.status is not None:
            self.status = normalize_job_status(self.status)
        if self.salaryMin is not None and self.salaryMin < 0:
            raise ValueError("Minimum salary cannot be negative.")
        if self.salaryMax is not None and self.salaryMax < 0:
            raise ValueError("Maximum salary cannot be negative.")
        if self.salaryMin is not None and self.salaryMax is not None and self.salaryMin > self.salaryMax:
            raise ValueError("Minimum salary cannot exceed maximum salary.")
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

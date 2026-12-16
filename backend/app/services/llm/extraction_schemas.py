from pydantic import BaseModel, Field


class ParsedCandidate(BaseModel):
    name: str = "Candidate"
    email: str | None = None
    phone: str | None = None
    total_experience_years: float | None = None
    education_summary: str | None = None
    skills: list[str] = Field(default_factory=list)
    summary: str | None = None
    location: str | None = None
    work_authorization: str | None = None
    college: str | None = None
    degree: str | None = None
    graduation_year: int | None = None
    experience_entries: list[dict] = Field(default_factory=list)
    project_entries: list[dict] = Field(default_factory=list)
    certifications: list[str] = Field(default_factory=list)
    linkedin_url: str | None = None
    github_url: str | None = None
    portfolio_url: str | None = None


class ParsedJob(BaseModel):
    title: str = "Software Engineer"
    required_skills: list[str] = Field(default_factory=list)
    preferred_skills: list[str] = Field(default_factory=list)
    minimum_experience_years: float | None = None
    education_requirement: str | None = None
    responsibilities: str | None = None
    qualifications: str | None = None

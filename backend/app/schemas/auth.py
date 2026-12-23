import uuid
from pydantic import BaseModel, EmailStr, field_validator


class RegisterCandidateRequest(BaseModel):
    name: str
    email: str
    password: str | None = None
    phone: str | None = None
    college: str | None = None
    role: str = "candidate"


class RegisterHRRequest(BaseModel):
    name: str
    email: str
    password: str | None = None
    companyName: str
    companyEmail: str | None = None
    jobTitle: str | None = None
    role: str = "hr"


class LoginRequest(BaseModel):
    email: str
    password: str
    intendedRole: str | None = None

    @field_validator("email")
    @classmethod
    def normalize_email(cls, v: str) -> str:
        return v.strip().lower()


class OrganizationSummary(BaseModel):
    id: str
    name: str
    slug: str
    role: str
    job_title: str | None = None
    is_active: bool = True


class UserProfileResponse(BaseModel):
    id: str
    email: str
    full_name: str
    role: str
    phone: str | None = None
    avatar_url: str | None = None
    company_name: str | None = None
    company_email: str | None = None
    job_title: str | None = None
    college: str | None = None
    organization_id: str | None = None
    org_role: str | None = None
    last_login_at: str | None = None
    password_updated_at: str | None = None
    organizations: list[OrganizationSummary] = []


class RefreshTokenRequest(BaseModel):
    refresh_token: str | None = None


class AuthResponse(BaseModel):
    success: bool = True
    token: str
    access_token: str | None = None
    refresh_token: str | None = None
    token_type: str = "bearer"
    expires_in: int | None = None
    user: UserProfileResponse


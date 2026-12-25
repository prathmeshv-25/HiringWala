from enum import Enum
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class ConsentType(str, Enum):
    """Supported consent purposes in HiringWala."""

    THIRD_PARTY_AI_PROCESSING = "third_party_ai_processing"
    DATA_PROCESSING = "data_processing"


class ConsentGrantRequest(BaseModel):
    """Explicit opt-in payload for candidate consent."""

    model_config = ConfigDict(extra="forbid")

    consent_type: ConsentType = ConsentType.THIRD_PARTY_AI_PROCESSING
    agreed: bool
    policy_version: str = Field(..., min_length=1, max_length=50)
    provider_scope: str | None = Field(default=None, max_length=100)

    @model_validator(mode="before")
    @classmethod
    def normalize_camel_case(cls, data):
        if isinstance(data, dict):
            normalized = dict(data)
            if "consentType" in normalized and "consent_type" not in normalized:
                normalized["consent_type"] = normalized.pop("consentType")
            if "policyVersion" in normalized and "policy_version" not in normalized:
                normalized["policy_version"] = normalized.pop("policyVersion")
            if "providerScope" in normalized and "provider_scope" not in normalized:
                normalized["provider_scope"] = normalized.pop("providerScope")
            return normalized
        return data

    @field_validator("agreed")
    @classmethod
    def require_explicit_opt_in(cls, v: bool) -> bool:
        if v is not True:
            raise ValueError(
                "Explicit opt-in requires agreed=true. Use POST /api/candidate/consent/withdraw to revoke consent."
            )
        return v

    @field_validator("policy_version")
    @classmethod
    def strip_policy_version(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("policy_version cannot be empty.")
        return cleaned


class ConsentWithdrawRequest(BaseModel):
    """Explicit consent withdrawal payload."""

    model_config = ConfigDict(extra="forbid")

    consent_type: ConsentType = ConsentType.THIRD_PARTY_AI_PROCESSING
    reason: str | None = Field(default=None, max_length=500)

    @model_validator(mode="before")
    @classmethod
    def normalize_camel_case(cls, data):
        if isinstance(data, dict):
            normalized = dict(data)
            if "consentType" in normalized and "consent_type" not in normalized:
                normalized["consent_type"] = normalized.pop("consentType")
            return normalized
        return data


class ConsentDisclosure(BaseModel):
    policy_version: str
    title: str
    summary: str
    providers: list[str]
    data_processed: list[str] = []
    purposes: list[str]
    withdrawal_note: str | None = None
    non_ai_fallback_note: str


class ConsentStatusResponse(BaseModel):
    consent_type: str
    status: str  # "granted" | "withdrawn" | "outdated" | "not_granted"
    agreed: bool
    is_active: bool
    outdated: bool
    policy_version: str | None = None
    current_policy_version: str
    provider_scope: str | None = None
    granted_at: str | None = None
    revoked_at: str | None = None
    updated_at: str | None = None
    disclosure: ConsentDisclosure

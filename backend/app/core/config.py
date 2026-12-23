import os
from functools import lru_cache
from pathlib import Path
from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_INSECURE_DEFAULTS = {
    "hiringwala_enterprise_production_grade_secret_key_2026_super_secure",
    "INSECURE_DEV_PLACEHOLDER_REPLACE_WITH_ENV_SECRET_KEY",
    "change_me",
    "secret",
    "changeme",
}


_BACKEND_DIR = Path(__file__).resolve().parent.parent.parent
_ENV_FILE = _BACKEND_DIR / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(str(_ENV_FILE), ".env"),
        env_file_encoding="utf-8",
        extra="ignore"
    )

    app_name: str = "HiringWala AI Recruitment Platform"
    app_env: str = "development"
    api_prefix: str = "/api"
    port: int = 5000
    host: str = "0.0.0.0"

    # Database: Supports PostgreSQL (recommended for production) or SQLite (local development)
    database_url: str = "sqlite:///./hiringwala.db"
    db_pool_size: int = 10
    db_max_overflow: int = 20
    db_pool_timeout: int = 30
    db_pool_recycle: int = 1800
    db_pool_pre_ping: bool = True
    db_echo: bool = False

    # Security & JWT — SECRET_KEY must come from environment; no insecure default allowed in production
    secret_key: str = "INSECURE_DEV_PLACEHOLDER_REPLACE_WITH_ENV_SECRET_KEY"
    algorithm: str = "HS256"
    access_token_expire_minutes: int = 60  # 60 minutes (1 hour)
    refresh_token_expire_days: int = 7     # 7 days
    auth_strict_revocation: bool = True
    auth_revocation_prefix: str = "auth:revoked:"
    # CORS Allowlist
    cors_origins: str = "http://localhost:5173,http://localhost:3000,http://127.0.0.1:5173,http://localhost:5000"
    frontend_url: str = "http://localhost:5173"

    # Transactional Email / SMTP Configuration (optional; required for email delivery)
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_username: str | None = None
    smtp_password: str | None = None
    smtp_from_email: str | None = None
    smtp_from_name: str = "HiringWala"
    smtp_use_tls: bool = True
    smtp_use_ssl: bool = False
    password_reset_token_expire_minutes: int = 30

    @property
    def email_delivery_configured(self) -> bool:
        return bool((self.smtp_host or "").strip())

    # Storage paths & Supabase Private Storage Configuration
    storage_dir: str = str(Path(__file__).resolve().parent.parent.parent / "storage")
    max_upload_size_mb: int = 15
    supabase_url: str | None = None
    supabase_service_role_key: str | None = None
    supabase_anon_key: str | None = None
    supabase_key: str | None = None
    supabase_resumes_bucket: str = "resumes"
    supabase_avatars_bucket: str = "avatars"
    supabase_org_logos_bucket: str = "organization-logos"

    @field_validator(
        "supabase_resumes_bucket",
        "supabase_avatars_bucket",
        "supabase_org_logos_bucket",
        mode="before",
    )
    @classmethod
    def normalize_supabase_bucket_name(cls, v: object, info) -> str:
        """Preserve valid default bucket names when env values are unset or blank."""
        defaults = {
            "supabase_resumes_bucket": "resumes",
            "supabase_avatars_bucket": "avatars",
            "supabase_org_logos_bucket": "organization-logos",
        }
        cleaned = str(v).strip() if v is not None else ""
        return cleaned or defaults[info.field_name]

    # Redis Caching Configuration
    redis_url: str | None = "redis://localhost:6379/0"
    redis_password: str | None = None
    redis_enabled: bool = True
    redis_socket_timeout: float = 2.0
    redis_connect_timeout: float = 2.0
    redis_cache_ttl_dashboard: int = 60
    redis_cache_ttl_jobs: int = 120
    redis_cache_ttl_organization: int = 300

    # Trusted Reverse Proxies (for secure client IP extraction & forwarded header verification).
    # In development (default): loopback only ("127.0.0.1,::1") — covers direct uvicorn + pytest TestClient use.
    # In production (docker-compose.prod.yml): set TRUSTED_PROXIES to the exact static Nginx IP (172.28.0.10)
    # or the dedicated narrow proxy subnet (e.g. 172.28.0.0/28).
    # In APP_ENV=production, any CIDR broader than /24 and the sentinel "testclient" are strictly rejected.
    trusted_proxies: str = "127.0.0.1,::1"

    @field_validator("trusted_proxies")
    @classmethod
    def validate_trusted_proxies(cls, v: str, info) -> str:
        """Reject dangerously broad proxy CIDRs and test-only tokens in production.

        Production policy:
        - 'testclient' is strictly rejected in production.
        - CIDRs broader than /24 (prefixlen < 24) are strictly rejected because they permit
          unnecessarily broad IP ranges (e.g. /12 covers 1M+ IPs, /16 covers 65K+ IPs).
        - Subnets /24 or narrower (/24, /28, /32, or single host IPs) are permitted.
        - Recommended production value: exact static Nginx proxy IP (e.g. 172.28.0.10).
        """
        import ipaddress as _ip
        env = os.environ.get("APP_ENV", "development").lower()
        if env != "production":
            return v
        entries = [e.strip() for e in v.split(",") if e.strip()]
        for entry in entries:
            # testclient is a Starlette test-only sentinel — never valid in production
            if entry.lower() == "testclient":
                raise ValueError(
                    "TRUSTED_PROXIES must not contain 'testclient' in APP_ENV=production. "
                    "Remove it and set only the actual proxy IP or narrow subnet."
                )
            try:
                net = _ip.ip_network(entry, strict=False)
                # Production policy: reject any CIDR broader than /24 (prefixlen < 24)
                if net.prefixlen < 24:
                    raise ValueError(
                        f"TRUSTED_PROXIES entry '{entry}' is too broad (/{net.prefixlen} covers "
                        f"{net.num_addresses:,} addresses). In production, trusted proxy networks "
                        "must not be broader than /24 (maximum 256 addresses). Use the exact static proxy IP "
                        "(e.g. 172.28.0.10) or a narrow proxy subnet (e.g. 172.28.0.0/28)."
                    )
            except ValueError as exc:
                # Re-raise only the ones we raised; ip_network parse errors for plain IPs are fine
                if "TRUSTED_PROXIES" in str(exc):
                    raise
        return v

    # Sentry & Error Tracking Configuration
    sentry_dsn: str | None = None
    sentry_environment: str | None = None
    sentry_traces_sample_rate: float = 0.1
    sentry_profiles_sample_rate: float = 0.0
    sentry_send_default_pii: bool = False

    # Structured Logging Configuration
    log_level: str = "INFO"
    log_format: str = "text"  # "text" for human-readable console | "json" for structured logs

    # AI & Scoring Configuration
    skills_weight: float = 0.40
    experience_weight: float = 0.30
    education_weight: float = 0.20
    other_weight: float = 0.10

    # Gemini Embedding & Semantic Matching Configuration
    embedding_model: str = "gemini-embedding-2"
    embedding_dimensions: int = 768
    embedding_enabled: bool = True
    embedding_batch_size: int = 20
    embedding_timeout_seconds: int = 30

    semantic_matching_enabled: bool = False
    semantic_matching_shadow_mode: bool = True
    semantic_score_adjustment_max: float = 5.0

    # LLM Settings (Gemini-only external provider + local deterministic/heuristic fallback)
    llm_provider: str = "heuristic"  # "heuristic", "mock", "gemini"
    llm_model: str = "gemini-2.5-flash"
    gemini_api_key: str | None = None

    @field_validator("llm_provider")
    @classmethod
    def validate_llm_provider(cls, v: str) -> str:
        normalized = (v or "").strip().lower()
        if normalized not in {"heuristic", "mock", "gemini"}:
            raise ValueError(
                f"Unsupported LLM_PROVIDER '{v}'. Only 'gemini', 'heuristic', or 'mock' are permitted."
            )
        return normalized

    # Thresholds
    shortlist_score_threshold: float = 75.0
    interview_score_threshold: float = 70.0

    @field_validator("database_url")
    @classmethod
    def normalize_database_url(cls, v: str) -> str:
        if not v:
            return v
        val = v.strip()
        # Defensive cleanup: strip accidental repeated 'DATABASE_URL=' or 'database_url='
        while val.lower().startswith("database_url="):
            val = val[len("database_url="):].strip()
        # Strip surrounding quotes if present
        if (val.startswith('"') and val.endswith('"')) or (val.startswith("'") and val.endswith("'")):
            val = val[1:-1].strip()
        if val.startswith("postgres://"):
            val = "postgresql+psycopg://" + val[len("postgres://"):]
        elif val.startswith("postgresql://"):
            val = "postgresql+psycopg://" + val[len("postgresql://"):]
        return val

    @field_validator("secret_key")
    @classmethod
    def secret_key_must_be_strong(cls, v: str, info) -> str:
        """Reject insecure defaults and weak keys in production deployments."""
        env = os.environ.get("APP_ENV", "development").lower()
        if env == "production":
            clean = v.strip() if v else ""
            if not clean or clean.lower() in _INSECURE_DEFAULTS or len(clean) < 32:
                raise ValueError(
                    "SECRET_KEY must be set to a strong, unique value (at least 32 characters) in the APP_ENV=production environment. "
                    "Generate one with: python -c \"import secrets; print(secrets.token_hex(32))\""
                )
        return v

    @model_validator(mode="after")
    def production_must_not_use_sqlite(self) -> "Settings":
        """Reject SQLite or missing database configuration in production for all entrypoints."""
        if self.app_env.strip().lower() == "production":
            db_url = (self.database_url or "").strip().lower()
            if not db_url or db_url.startswith("sqlite"):
                raise ValueError(
                    "DATABASE_URL must point to PostgreSQL in APP_ENV=production. SQLite fallback is prohibited in production."
                )
        return self

    @property
    def cors_origin_list(self) -> list[str]:
        if self.cors_origins.strip() == "*":
            return ["*"]
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()

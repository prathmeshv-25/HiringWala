import logging
import re
from typing import Any

from starlette.exceptions import HTTPException as StarletteHTTPException
from fastapi.exceptions import RequestValidationError

from app.core.config import Settings, get_settings

logger = logging.getLogger("hiringwala.sentry")

# Sensitive keys to redact from event data, breadcrumbs, and request payloads
_SENSITIVE_KEYS = {
    "password",
    "secret",
    "secret_key",
    "token",
    "access_token",
    "refresh_token",
    "jwt",
    "authorization",
    "api_key",
    "supabase_key",
    "service_role",
    "service_role_key",
    "resume",
    "resume_text",
    "resume_bytes",
    "raw_text",
    "extracted_text",
    "file",
    "uploaded_file",
    "ssn",
    "credit_card",
}

_SENSITIVE_SUFFIXES = ("_password", "_token", "_secret", "_key", "_jwt", "_auth")

# Regex to scrub credentials from connection strings (e.g. postgresql://user:pass@host/db)
_DB_URL_REGEX = re.compile(r"://([^:]+):([^@]+)@")


def _is_sensitive_key(key: str) -> bool:
    """Returns True if a key name matches known sensitive or credential field names."""
    lower_key = str(key).lower()
    if lower_key in _SENSITIVE_KEYS:
        return True
    return any(lower_key.endswith(suffix) for suffix in _SENSITIVE_SUFFIXES)


def _scrub_sensitive_dict(data: Any) -> Any:
    """Recursively scrub sensitive keys and credentials from dictionaries and lists."""
    if isinstance(data, dict):
        scrubbed = {}
        for key, val in data.items():
            if _is_sensitive_key(str(key)):
                scrubbed[key] = "[REDACTED]"
            else:
                scrubbed[key] = _scrub_sensitive_dict(val)
        return scrubbed
    elif isinstance(data, list):
        return [_scrub_sensitive_dict(item) for item in data]
    elif isinstance(data, str):
        # Scrub database credentials if embedded in string
        if "://" in data and "@" in data:
            return _DB_URL_REGEX.sub(r"://\1:[REDACTED]@", data)
        return data
    return data


def filter_and_scrub_sentry_event(event: dict[str, Any], hint: dict[str, Any]) -> dict[str, Any] | None:
    """
    Sentry before_send hook:
    1. Filters out expected HTTP client errors (400, 401, 403, 404, 422).
    2. Scrubs credentials, authorization tokens, cookies, and resume contents.
    3. Prevents leakage of internal database URLs or authentication secrets.
    """
    # ── 1. Filter out expected HTTP client & validation errors ─────────────
    if "exc_info" in hint:
        exc_type, exc_val, _ = hint["exc_info"]
        if isinstance(exc_val, StarletteHTTPException) and exc_val.status_code < 500:
            return None
        if isinstance(exc_val, RequestValidationError):
            return None

    # ── 2. Scrub Request Headers ───────────────────────────────────────────
    request_data = event.get("request")
    if isinstance(request_data, dict):
        headers = request_data.get("headers")
        if isinstance(headers, dict):
            for sensitive_header in ["authorization", "cookie", "set-cookie", "x-api-key", "token"]:
                for h_key in list(headers.keys()):
                    if h_key.lower() == sensitive_header:
                        headers[h_key] = "[REDACTED]"

        # Scrub request payload if present
        if "data" in request_data:
            request_data["data"] = _scrub_sensitive_dict(request_data["data"])

    # ── 3. Scrub Breadcrumbs and Extras ────────────────────────────────────
    breadcrumbs = event.get("breadcrumbs")
    if isinstance(breadcrumbs, dict) and "values" in breadcrumbs:
        for b in breadcrumbs.get("values", []):
            if "data" in b:
                b["data"] = _scrub_sensitive_dict(b["data"])

    if "extra" in event:
        event["extra"] = _scrub_sensitive_dict(event["extra"])

    return event


def init_sentry(settings: Settings | None = None) -> bool:
    """
    Initializes Sentry error tracking if SENTRY_DSN is configured.
    If SENTRY_DSN is missing or empty, safely skips initialization without error.
    """
    if settings is None:
        settings = get_settings()

    dsn = settings.sentry_dsn
    if not dsn or not dsn.strip():
        logger.info("[Sentry] SENTRY_DSN not configured. Sentry error tracking is disabled.")
        return False

    try:
        import sentry_sdk
        from sentry_sdk.integrations.fastapi import FastApiIntegration
        from sentry_sdk.integrations.starlette import StarletteIntegration
        from sentry_sdk.integrations.sqlalchemy import SqlalchemyIntegration

        environment = settings.sentry_environment or settings.app_env
        sample_rate = (
            settings.sentry_traces_sample_rate
            if settings.app_env == "production"
            else 1.0
        )

        sentry_sdk.init(
            dsn=dsn.strip(),
            environment=environment,
            traces_sample_rate=sample_rate,
            profiles_sample_rate=settings.sentry_profiles_sample_rate,
            send_default_pii=settings.sentry_send_default_pii,
            before_send=filter_and_scrub_sentry_event,
            integrations=[
                StarletteIntegration(transaction_style="endpoint"),
                FastApiIntegration(transaction_style="endpoint"),
                SqlalchemyIntegration(),
            ],
        )
        logger.info("[Sentry] Sentry initialized successfully (environment=%s, sample_rate=%.2f)", environment, sample_rate)
        return True
    except Exception as e:
        logger.warning("[Sentry] Failed to initialize Sentry SDK: %s", e)
        return False

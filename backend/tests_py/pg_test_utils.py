"""Shared safety guard for environment-gated live PostgreSQL integration tests."""

import os
from urllib.parse import urlsplit
import pytest

_FORBIDDEN_HOST_MARKERS = (
    "supabase.co",
    "supabase.com",
    "pooler.supabase",
    "neon.tech",
    "amazonaws.com",
    "rds.",
    "azure.com",
)
_FORBIDDEN_DB_NAMES = frozenset(
    {
        "",
        "postgres",
        "hiringwala",
        "hiringwala_dev",
        "dev",
        "development",
        "staging",
        "prod",
        "production",
        "main",
        "defaultdb",
    }
)


def validate_test_postgres_url(raw_url: str | None, *, app_env: str | None = None) -> str:
    """Validates that a PostgreSQL URL is explicitly designated for isolated testing.

    Raises RuntimeError if the URL targets Supabase, cloud production/shared databases,
    or lacks an explicit 'test' marker in its database name.
    """
    env_mode = (app_env if app_env is not None else os.environ.get("APP_ENV", "")).strip().lower()
    if env_mode == "production":
        raise RuntimeError("Refusing PostgreSQL integration test setup while APP_ENV=production.")

    if not raw_url or not str(raw_url).strip():
        raise ValueError("HIRINGWALA_TEST_POSTGRES_URL is not configured.")

    cleaned = str(raw_url).strip()
    parsed = urlsplit(cleaned)
    scheme = (parsed.scheme or "").lower()
    if not scheme.startswith("postgresql"):
        raise RuntimeError(
            f"Unsupported HIRINGWALA_TEST_POSTGRES_URL scheme '{scheme}'; PostgreSQL URL required."
        )

    host = (parsed.hostname or "").lower()
    if any(marker in host for marker in _FORBIDDEN_HOST_MARKERS) or "prod" in host:
        raise RuntimeError(
            "Refusing PostgreSQL integration test setup: target host appears to be Supabase, cloud, or production."
        )

    db_name = (parsed.path or "").lstrip("/").split("/")[0].lower()
    if db_name in _FORBIDDEN_DB_NAMES or "test" not in db_name:
        raise RuntimeError(
            f"Refusing PostgreSQL integration test setup: database name '{db_name}' must explicitly contain 'test' and must not be a shared default."
        )

    return cleaned


def require_safe_test_postgres_url(skip_reason: str) -> str:
    """Skips cleanly when HIRINGWALA_TEST_POSTGRES_URL is unset, or aborts if unsafe."""
    raw = os.environ.get("HIRINGWALA_TEST_POSTGRES_URL")
    if not raw or not raw.strip():
        pytest.skip(skip_reason)
    return validate_test_postgres_url(raw)

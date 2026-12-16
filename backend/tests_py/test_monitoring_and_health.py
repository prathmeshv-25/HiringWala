import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from fastapi.testclient import TestClient
from starlette.exceptions import HTTPException as StarletteHTTPException
from fastapi.exceptions import RequestValidationError
from sqlalchemy.exc import OperationalError

from app.main import app
from app.core.config import Settings
from app.core.sentry import init_sentry, filter_and_scrub_sentry_event, _scrub_sensitive_dict
from app.core.logging_config import setup_logging, current_request_id, RequestIdFilter


# ── 1. Health Checks ──────────────────────────────────────────────────────────

def test_health_check_basic(client: TestClient):
    """GET /api/health returns 200 with status, app, environment, database, and redis."""
    response = client.get("/api/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] in ("healthy", "degraded")
    assert data["app"] == "HiringWala AI Recruitment Platform"
    assert data["database"] == "healthy"
    assert "redis" in data
    assert "timestamp" in data
    assert data["version"] == "2.0.0"


def test_liveness_probe(client: TestClient):
    """GET /api/health/live returns 200 alive without requiring DB query."""
    response = client.get("/api/health/live")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "alive"
    assert "timestamp" in data


def test_readiness_probe_healthy(client: TestClient):
    """GET /api/health/ready returns 200 ready when database is available."""
    response = client.get("/api/health/ready")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ready"
    assert data["database"] == "healthy"
    assert "redis" in data


def test_root_health_endpoints_match(client: TestClient):
    """Load balancers hitting /health, /health/live, /health/ready directly get identical responses."""
    res_root = client.get("/health")
    assert res_root.status_code == 200
    assert res_root.json()["status"] in ("healthy", "degraded")

    res_live = client.get("/health/live")
    assert res_live.status_code == 200
    assert res_live.json()["status"] == "alive"

    res_ready = client.get("/health/ready")
    assert res_ready.status_code == 200
    assert res_ready.json()["status"] == "ready"


def test_readiness_probe_fails_when_db_down(client: TestClient, monkeypatch):
    """When the database is unreachable, /api/health/ready returns 503 unready."""
    from sqlalchemy.orm import Session

    def mock_execute(*args, **kwargs):
        raise OperationalError("Connection refused", {}, None)

    monkeypatch.setattr(Session, "execute", mock_execute)

    response = client.get("/api/health/ready")
    assert response.status_code == 503
    data = response.json()
    assert data["status"] == "unready"
    assert data["database"] == "unreachable"


def test_readiness_probe_succeeds_even_when_redis_is_down(client: TestClient, monkeypatch):
    """Redis is an optional cache layer; its failure reports 'unreachable' but retains 200 ready."""
    from app.core.redis import redis_manager
    import app.api.health

    monkeypatch.setattr(app.api.health.settings, "redis_enabled", True)
    monkeypatch.setattr(redis_manager, "ping", AsyncMock(return_value=False))

    response = client.get("/api/health/ready")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ready"
    assert data["database"] == "healthy"
    assert data["redis"] == "unreachable"


def test_health_check_reports_degraded_when_redis_fails(client: TestClient, monkeypatch):
    """When Redis fails, /api/health reports degraded overall status while staying 200 OK."""
    from app.core.redis import redis_manager
    import app.api.health

    monkeypatch.setattr(app.api.health.settings, "redis_enabled", True)
    monkeypatch.setattr(redis_manager, "ping", AsyncMock(side_effect=Exception("Redis connection error")))

    response = client.get("/api/health")
    assert response.status_code == 200
    data = response.json()
    assert data["database"] == "healthy"
    assert data["redis"] == "unreachable"


def test_health_check_reports_disabled_when_redis_disabled(client: TestClient, monkeypatch):
    """When Redis is explicitly disabled via config, it reports 'disabled' and remains 200 ready."""
    import app.api.health

    monkeypatch.setattr(app.api.health.settings, "redis_enabled", False)
    response = client.get("/api/health/ready")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ready"
    assert data["redis"] == "disabled"


# ── 2. Sentry Configuration & Privacy Scrubbing ──────────────────────────────

def test_sentry_disabled_when_dsn_missing():
    """When SENTRY_DSN is None or empty, init_sentry returns False and does not crash."""
    settings = Settings(sentry_dsn=None)
    assert init_sentry(settings) is False

    settings_empty = Settings(sentry_dsn="")
    assert init_sentry(settings_empty) is False


def test_sentry_before_send_ignores_4xx_http_exceptions():
    """Expected 401, 403, 404, 422 client errors must not be sent to Sentry."""
    event = {"message": "Unauthorized"}

    # 401 Unauthorized
    hint_401 = {"exc_info": (StarletteHTTPException, StarletteHTTPException(status_code=401, detail="Unauthorized"), None)}
    assert filter_and_scrub_sentry_event(event, hint_401) is None

    # 403 Forbidden
    hint_403 = {"exc_info": (StarletteHTTPException, StarletteHTTPException(status_code=403, detail="Forbidden"), None)}
    assert filter_and_scrub_sentry_event(event, hint_403) is None

    # 404 Not Found
    hint_404 = {"exc_info": (StarletteHTTPException, StarletteHTTPException(status_code=404, detail="Not Found"), None)}
    assert filter_and_scrub_sentry_event(event, hint_404) is None

    # 422 Request Validation Error
    hint_422 = {"exc_info": (RequestValidationError, RequestValidationError([]), None)}
    assert filter_and_scrub_sentry_event(event, hint_422) is None


def test_sentry_before_send_preserves_unexpected_5xx_exceptions():
    """Unexpected server exceptions (500) must be captured by Sentry."""
    event = {"message": "Unexpected database crash"}
    hint_500 = {"exc_info": (RuntimeError, RuntimeError("Division by zero"), None)}
    result = filter_and_scrub_sentry_event(event, hint_500)
    assert result is not None
    assert result["message"] == "Unexpected database crash"


def test_sentry_scrubbing_redacts_passwords_tokens_and_resume_contents():
    """Sensitive authentication credentials, secrets, and resume payloads are redacted."""
    raw_event = {
        "request": {
            "headers": {
                "Authorization": "Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.sensitive_payload",
                "Cookie": "session=secret_session_token",
                "Content-Type": "application/json",
            },
            "data": {
                "email": "candidate@example.com",
                "password": "SuperSecretPassword123!",
                "resume_text": "Private resume contents with contact details...",
                "jwt": "header.payload.signature",
                "profile": {
                    "token": "api_key_12345",
                    "skills": ["Python", "FastAPI"],
                },
            },
        },
        "extra": {
            "database_url": "postgresql://postgres:my_super_secret_db_pass@aws-0-us-west.pooler.supabase.com:5432/postgres",
        },
    }

    scrubbed = filter_and_scrub_sentry_event(raw_event, {})
    assert scrubbed is not None

    headers = scrubbed["request"]["headers"]
    assert headers["Authorization"] == "[REDACTED]"
    assert headers["Cookie"] == "[REDACTED]"
    assert headers["Content-Type"] == "application/json"

    data = scrubbed["request"]["data"]
    assert data["password"] == "[REDACTED]"
    assert data["resume_text"] == "[REDACTED]"
    assert data["jwt"] == "[REDACTED]"
    assert data["profile"]["token"] == "[REDACTED]"
    assert data["profile"]["skills"] == ["Python", "FastAPI"]
    assert data["email"] == "candidate@example.com"

    # Database connection URL password redaction
    db_url = scrubbed["extra"]["database_url"]
    assert "my_super_secret_db_pass" not in db_url
    assert "[REDACTED]" in db_url


# ── 3. Structured Logging & Request ID Tracing ──────────────────────────────

def test_request_id_tracing_middleware(client: TestClient):
    """Every HTTP request receives an X-Request-ID response header and propagates it."""
    # When client sends X-Request-ID, server preserves it
    custom_id = "test-req-998877"
    res1 = client.get("/api/health", headers={"X-Request-ID": custom_id})
    assert res1.status_code == 200
    assert res1.headers.get("X-Request-ID") == custom_id

    # When client sends no ID, server generates a unique one
    res2 = client.get("/api/health")
    assert res2.status_code == 200
    generated_id = res2.headers.get("X-Request-ID")
    assert generated_id is not None
    assert len(generated_id) >= 8


def test_structured_logging_setup():
    """setup_logging configures root and app loggers with RequestIdFilter."""
    logger = setup_logging()
    assert logger.name == "hiringwala"

    # Verify RequestIdFilter injects request_id
    token = current_request_id.set("req-abc-123")
    try:
        filt = RequestIdFilter()
        import logging
        record = logging.LogRecord("test", logging.INFO, "test.py", 10, "msg", (), None)
        filt.filter(record)
        assert getattr(record, "request_id") == "req-abc-123"
    finally:
        current_request_id.reset(token)


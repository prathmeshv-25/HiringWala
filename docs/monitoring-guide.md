# HiringWala — Monitoring, Logging, and Error Tracking Guide

This guide details the monitoring, error tracking, structured logging, and health-check architecture implemented in HiringWala.

---

## 1. Architecture Overview

```text
                                      ┌────────────────────────────────────┐
                                      │        Client (React 19)           │
                                      │  - Sentry SDK with Data Scrubbing  │
                                      │  - Global React Error Boundary     │
                                      └─────────────────┬──────────────────┘
                                                        │
                                                        │ HTTP Requests (with X-Request-ID)
                                                        ▼
┌────────────────────────────────────────────────────────────────────────────────────────┐
│                              FastAPI Backend Service                                   │
│                                                                                        │
│  ┌────────────────────────┐   ┌──────────────────────────┐   ┌───────────────────────┐ │
│  │ Request Tracing &      │   │ Structured Logging       │   │ Sentry Error Tracking │ │
│  │ Duration Middleware    ├──►│ (text / JSON format,     ├──►│ (Captured unhandled   │ │
│  │ (X-Request-ID Header)  │   │  Request-ID propagation) │   │  5xxs, PII-scrubbed)  │ │
│  └────────────────────────┘   └──────────────────────────┘   └───────────────────────┘ │
│                                                                                        │
│  ┌───────────────────────────────────────────────────────────────────────────────────┐ │
│  │ Health & Diagnostics Subsystem                                                    │ │
│  │  - GET /api/health       (Overall status, app version, database & redis status)   │ │
│  │  - GET /api/health/live  (Liveness probe: returns 200 alive if process runs)      │ │
│  │  - GET /api/health/ready (Readiness probe: verifies DB SELECT 1 -> 200 / 503)     │ │
│  │  - GET /api/ws/status    (Active WS connections, instance_id, pubsub_connected)   │ │
│  └────────────────────────┬──────────────────────────────────┬───────────────────────┘ │
└───────────────────────────┼──────────────────────────────────┼─────────────────────────┘
                            ▼                                  ▼
                 ┌──────────────────────┐           ┌──────────────────────┐
                 │ PostgreSQL / SQLite  │           │       Redis 7        │
                 │ Permanent Source of  │           │ Cache, Pub/Sub, Rate │
                 │ Truth (Mandatory for │           │ Limits, Tickets &    │
                 │ Readiness)           │           │ Token Revocation     │
                 └──────────────────────┘           └──────────────────────┘
```

---

## 2. Health Check & Diagnostics Subsystem

Health-check routes are mounted under both `/api/health*` and root `/health*`:

| Endpoint | Purpose | Criteria for `200 OK` | Failure Behavior |
|---|---|---|---|
| `GET /api/health` | Overall system health overview | Database reachable (`"status": "healthy"`) | Returns `200 OK` with `"status": "degraded"` if database is unreachable; also reports `redis` (`healthy` / `unreachable` / `disabled`) |
| `GET /api/health/live` | Container/process liveness probe | FastAPI process is running and responsive | Fails only if ASGI worker process is unresponsive |
| `GET /api/health/ready` | Traffic readiness probe | Database executes `SELECT 1` (`"status": "ready"`) | Returns `503 Service Unavailable` with `{"status": "unready", "database": "unreachable"}` |
| `GET /api/ws/status` | Real-time subsystem status | Authenticated health check | Reports `instance_id`, active connections/users/orgs, and `pubsub_connected` boolean |

> Additionally, the Nginx container (`nginx.conf`) exposes a lightweight static `GET /healthz` (`200 "healthy\n"`) for Docker liveness checks without TLS or redirect dependencies (`SEC-F05`).

### Redis Resilience Notes
- **Health Readiness**: `GET /api/health/ready` checks only database connectivity so cache degradation does not take down read traffic.
- **Security Controls in Strict Production**: While cache-aside reads/writes degrade gracefully to PostgreSQL when Redis is offline, production ticket issuance (`TicketService`) and strict distributed token revocation (`AUTH_STRICT_REVOCATION=true`) intentionally fail closed (`503 Service Unavailable`) if Redis is unavailable.
- Health-check payloads never expose credentials, secrets, or connection strings.

---

## 3. Sentry Error Tracking

Both the FastAPI backend (`backend/app/core/sentry.py`) and React frontend (`src/config/sentry.js`) are instrumented with Sentry.

### Graceful Fallback (No-Op)
If `SENTRY_DSN` (backend) or `VITE_SENTRY_DSN` (frontend) is absent or empty, Sentry initialization is skipped cleanly with zero runtime impact.

### Data Privacy & Security Scrubbing
A centralized `before_send` hook (`filter_and_scrub_sentry_event`) processes events before transmission:

1. **Client Error Exclusion**:
   - Expected HTTP client errors (`StarletteHTTPException` with status `< 500`, e.g., `400`, `401`, `403`, `404`, `422`) and `RequestValidationError` are **dropped**.
   - Only unhandled 5xx exceptions and unexpected frontend crashes are transmitted.
2. **Credential Redaction**:
   - Sensitive request headers (`Authorization`, `Cookie`, `Set-Cookie`, `X-API-Key`, `Token`) are replaced with `"[REDACTED]"`.
   - Keys matching `_SENSITIVE_KEYS` (`password`, `secret`, `secret_key`, `token`, `access_token`, `refresh_token`, `jwt`, `authorization`, `api_key`, `supabase_key`, `service_role`, `service_role_key`, `ssn`, `credit_card`, etc.) or sensitive suffixes (`_password`, `_token`, `_secret`, `_key`, `_jwt`, `_auth`) are recursively redacted.
3. **Resume & Candidate Privacy**:
   - Resume keys (`resume`, `resume_text`, `resume_bytes`, `raw_text`, `extracted_text`, `file`, `uploaded_file`) are scrubbed before upload.
4. **Database URL Scrubbing**:
   - URLs matching `://user:password@host` are sanitized to `://user:[REDACTED]@host`.

---

## 4. Structured Logging & Request Tracing

### Request ID Propagation
- Every incoming HTTP request receives or preserves an `X-Request-ID` header (`backend/app/core/logging_config.py`).
- An async `ContextVar` (`current_request_id`) propagates the request ID across request handlers and logging records via `RequestIdFilter`.

### Request Log Format
- **Development (`LOG_FORMAT=text`)**: Human-readable timestamps, logger name, `[req_id=...]`, method, path, status, and duration.
- **Production (`LOG_FORMAT=json`)**: Structured JSON log lines emitted to stdout for container log collectors (`docker compose logs`).

---

## 5. React Error Boundary

The frontend root (`src/components/common/ErrorBoundary.jsx`) wraps the application:
- Captures unhandled render/lifecycle errors and reports them to `Sentry.captureException` (when `VITE_SENTRY_DSN` is set).
- Renders a recovery UI with "Try Again", "Reload Page", and "Go to Home" controls plus development-only debug details.

---

## 6. Environment Variables

### Backend (`backend/.env`)
```env
# Sentry Error Tracking (Optional)
SENTRY_DSN=
SENTRY_ENVIRONMENT=development
SENTRY_TRACES_SAMPLE_RATE=0.1

# Structured Logging
LOG_LEVEL=INFO
LOG_FORMAT=text     # text | json
```

### Frontend (`.env`)
```env
# Sentry Error Tracking (Optional)
VITE_SENTRY_DSN=
VITE_APP_ENV=development
```

---

## 7. Verification Commands

1. **Run Backend Health and Monitoring Tests**:
   ```bash
   cd backend
   python -m pytest tests_py/test_monitoring_and_health.py -v
   ```
2. **Run Complete Backend Suite (`429` Collected Tests)**:
   ```bash
   cd backend
   python -m pytest tests_py tests/test_dense_ranking.py -q --tb=short
   ```
3. **Run Frontend Linter, Tests & Build**:
   ```bash
   npm run lint
   npm test
   npm run build
   ```
4. **Test Live Health Endpoints via Curl**:
   ```bash
   curl -s http://localhost:5000/api/health
   curl -s http://localhost:5000/api/health/live
   curl -s http://localhost:5000/api/health/ready
   ```
5. **Worker Operational Logging (`deletion_worker` / `embedding_worker`)**:
   Both background workers respect `LOG_FORMAT` (`text`/`json`) and emit batch summaries to stdout (`docker compose logs -f deletion_worker embedding_worker`), recording retries and failure reasons directly on `storage_deletion_jobs.last_error` and `embedding_jobs.last_error` (`last_failure_kind`).

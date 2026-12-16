# HiringWala Backend (FastAPI + PostgreSQL + Redis)

High-performance Python ASGI backend powering the HiringWala AI-assisted recruitment platform.

## Architecture & Technology Stack

- **Framework**: FastAPI (`0.115+`, Uvicorn ASGI)
- **Database & Migrations**: PostgreSQL (`pgvector` ready) / SQLite local dev with SQLAlchemy 2.0 ORM (`25` tables across `16` modules) & Alembic (`16` migrations, `0001`–`0016`)
- **Authentication & Security**: PyJWT HS256 access/refresh tokens with refresh token rotation, `Argon2id` password hashing (`argon2-cffi`, backward-compatible PBKDF2/SHA-256 verification), Redis-backed distributed revocation (`AUTH_STRICT_REVOCATION`), sliding-window `RateLimiter`, and trusted-proxy client IP extraction (`TRUSTED_PROXIES`)
- **Redis (`redis.asyncio`)**: Cache-aside acceleration, distributed token revocation, single-use tickets (`wst_*` WebSocket / `rdt_*` resume download), rate limits, and WebSocket Pub/Sub (`hw:ws:*`)
- **File Storage & Workers**: Supabase Private Storage (`resumes`, `avatars`, `organization-logos`) with production fail-closed guarantees / dev local private storage, Pillow image sanitization, and durable `deletion_worker` (`scripts/run_deletion_worker.py`) + `embedding_worker` (`scripts/run_embedding_worker.py`)
- **AI, NLP & Embeddings**: `pdfplumber`, `python-docx`, `pytesseract` OCR, Gemini / heuristic resume extraction, 3-layer explainable scoring, and Gemini dense section embeddings (`gemini-embedding-2`, `pgvector`)

---

## Redis Architecture (Caching, Revocation, Tickets & Pub/Sub)

Redis supports both optional performance caching and distributed real-time/security primitives:
- **Cache-Aside Endpoints**: Dashboard stats (`60s`), job listings/details (`120s`), organization details/settings (`300s`), plus semantic matching caches.
- **Real-Time WebSocket Pub/Sub**: Single-connection pattern listener (`psubscribe("hw:ws:*")`) managed via `ConnectionManager` lifecycle hooks (`start_pubsub`, `shutdown`) with `origin_instance_id` echo suppression.
- **Single-Use Security Tickets**: Atomic Lua `GET`+`DEL` consumption via `TicketService` (`POST /api/ws/ticket`, `POST /api/resumes/{id}/ticket`). In `production`, Redis is mandatory for ticket operations (returns HTTP 503 if unreachable).
- **Distributed Token Revocation**: Revoked `jti`/signature hashes persisted in `auth:revoked:{id}` (fail-closed in strict/production mode).

For complete caching keys, invalidation triggers, and Pub/Sub behavior, see [`docs/redis-caching-guide.md`](../docs/redis-caching-guide.md).

---

## Transaction & Audit Conventions

- **Atomic Route Transactions**: Helpers (`record_audit_log`, `create_notification`) flush via `db.add()` / `db.flush()` and never call `db.commit()`. Route handlers own `try ... db.commit() / db.rollback()` and dispatch WebSocket broadcasts + Redis cache invalidations strictly after `db.commit()`.
- **Short-Lived WebSocket Sessions**: `websocket_endpoint` uses `_open_ws_db_session(websocket)` per handshake/message action so connections never hold idle DB sessions open.
- **Secret Scrubbing & Safe Auditing**: `record_audit_log` recursively redacts sensitive keys (`password`, `token`, `refresh_token`, `secret`, `authorization`, `api_key`, `ticket`, etc.) to `"[REDACTED]"`, resolves client IP via `get_client_ip(request)`, and runs post-validation (so 404 download attempts never log false audit records).

---

## Local Setup

### 1. Configure Environment

Copy `.env.example` to `.env` inside `backend/`:

```bash
cd backend
cp .env.example .env
```

Set a strong `SECRET_KEY` (minimum 32 chars in production) and configure `DATABASE_URL` / `REDIS_URL` as needed:

```env
APP_ENV=development
SECRET_KEY=<generate with: python -c "import secrets; print(secrets.token_hex(32))">
DATABASE_URL=sqlite:///./hiringwala.db
REDIS_URL=redis://localhost:6379/0
REDIS_ENABLED=true
```

### 2. Start Infrastructure (Optional Docker Compose)

From the repository root (requires `SECRET_KEY` and `REDIS_PASSWORD` in root `.env`):

```bash
docker compose up -d redis
```

> Do not use the legacy `backend/docker-compose.yml` file; always use the root `docker-compose.yml` or `docker-compose.prod.yml` stack so Redis authentication and worker services (`deletion_worker`, `embedding_worker`) stay active.

### 3. Migrate & Run Backend

```bash
cd backend
python -m venv .venv
# Windows: .venv\Scripts\Activate.ps1 | Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt

alembic upgrade head
python run.py
```

- FastAPI server: `http://localhost:5000`
- Interactive Swagger docs: `http://localhost:5000/docs` (disabled when `APP_ENV=production`)

### Utility & Worker Scripts (`backend/scripts/`)

- `migrate.py` — Programmatic Alembic migration runner
- `run_deletion_worker.py` — Processes queued `storage_deletion_jobs` and staged-file cleanup (`--once`, `--interval`, `--cleanup-staged`, `--max-age`)
- `run_embedding_worker.py` — Processes queued `embedding_jobs` with lease recovery (`--once`, `--interval`, `--batch-size`, `--crash-timeout`)
- `create_admin.py` — Admin account provisioning helper
- `evaluate_semantic_benchmark.py` — Offline benchmark for semantic matching quality
- `inspect_resumes.py` — Resume inspection and storage diagnostics helper
- `setup_pg.py`, `verify_pg.py`, `verify_postgres_connection.py`, `test_pg_direct.py` — PostgreSQL & `pgvector` setup and connection checks
- `test_migration_lifecycle.py` — Migration upgrade/downgrade verification helper
- `verify_production_readiness.py` — Pre-flight production environment & config checks

---

## Testing

Run the complete backend pytest suite (`429` collected tests across `tests_py/` and `tests/test_dense_ranking.py`; live PostgreSQL concurrency tests run when `HIRINGWALA_TEST_POSTGRES_URL` is configured against a disposable test database):

```bash
cd backend
python -m pytest tests_py tests/test_dense_ranking.py -q --tb=short
```

Targeted Phase & Subsystem suites:

```bash
# Transaction integrity, WebSocket sessions & Redis Pub/Sub reliability
python -m pytest tests_py/test_phase2_reliability.py -v

# Argon2id, refresh rotation & strict revocation
python -m pytest tests_py/test_refresh_token_and_argon2.py tests_py/test_phase1_security_hardening.py -v

# Redis cache-aside & monitoring/health checks
python -m pytest tests_py/test_phase1_redis_caching.py tests_py/test_monitoring_and_health.py -v
```

---

## Monitoring, Structured Logging & Health Checks

- **Health Checks**:
  - `GET /api/health` — Overall health overview (`database` & `redis` status)
  - `GET /api/health/live` — Container/process liveness probe
  - `GET /api/health/ready` — Traffic readiness probe (verifies `SELECT 1` on DB -> `200`/`503`)
  - `GET /api/ws/status` — Authenticated/runtime WebSocket & Pub/Sub diagnostics
- **Sentry Error Tracking**:
  - Backend (`sentry-sdk[fastapi]`) and Frontend (`@sentry/react`) error tracking with recursive `before_send` scrubbing of credentials, tokens, resume text, and DB passwords; 4xx HTTP and validation errors excluded.
- **Structured Logging**:
  - Request ID middleware injects `X-Request-ID` across async contexts (`RequestIdFilter`), outputting human-readable `text` logs in dev and structured `json` logs in production.

For full operational details, see [`docs/monitoring-guide.md`](../docs/monitoring-guide.md).

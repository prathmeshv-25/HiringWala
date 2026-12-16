# HiringWala — System Architecture

## 1. Architecture Overview

HiringWala follows a multi-container **SPA + ASGI API + Redis + PostgreSQL + Background Worker architecture**:

```text
┌──────────────────────────────────────────────────────────────────────┐
│                     CLIENT (Browser SPA)                             │
│  React 19 + Vite 8 + React Router 7 + Tailwind CSS 4                 │
│  ├─ `apiFetch` (`src/config/api.js`): Bearer JWT + 401 refresh +     │
│  │  `hw:auth-expired` state sync                                     │
│  └─ `WebSocketClient`: single-use ticket (`POST /api/ws/ticket`),    │
│     bounded backoff retries, deduplicated notifications              │
└───────────────────────────────┬──────────────────────────────────────┘
                                │ HTTP REST + WebSocket (WSS in prod)
                                ▼
┌──────────────────────────────────────────────────────────────────────┐
│                     NGINX REVERSE PROXY (`nginx.conf`)               │
│  Static SPA + `/api/`, `/api/ws`, `/ws/`, `/health`, `/healthz`, TLS │
└───────────────────────────────┬──────────────────────────────────────┘
                                │ proxy_pass + X-Real-IP / X-Forwarded-Proto
                                ▼
┌──────────────────────────────────────────────────────────────────────┐
│                  FASTAPI BACKEND (`backend/app/main.py`)             │
│  Middleware: CORS -> SecurityHeaders -> UploadSize -> RequestID      │
│  ├─ 15 Unique API Routers under `/api/*` (`health*` & `ws*` also root) │
│  ├─ Atomic route-owned `db.commit()` / `db.rollback()` transactions  │
│  ├─ Short-lived `_open_ws_db_session()` for WS handshake & queries   │
│  └─ Post-commit cache invalidation & Redis Pub/Sub WS fan-out        │
└─────────┬───────────────────────────────────┬────────────────────────┘
          │                                   │
          ▼                                   ▼
┌─────────────────────────────────┐  ┌────────────────────────────────┐
│ PostgreSQL (+pgvector) / SQLite │  │ Redis 7 (`redis.asyncio`)      │
│ 25 Tables, Alembic 0001..0016   │  │ ├─ Cache-aside (`cache_service`)│
│ (Permanent Source of Truth)     │  │ ├─ JWT Revocation (`auth:revoked:`)│
└─────────────────┬───────────────┘  │ ├─ Rate Limits (`RateLimiter`) │
                  │                  │ ├─ Single-use Tickets (`wst_`, `rdt_`)│
                  │                  │ └─ WS Pub/Sub (`hw:ws:*`)      │
                  ▼                  └────────────────────────────────┘
┌──────────────────────────────────────────────────────────────────────┐
│           EXTERNAL SERVICES & BACKGROUND WORKERS                     │
│  ├─ Google Gemini API (`gemini-2.5-flash` & `gemini-embedding-2`)    │
│  ├─ Supabase Private Storage (3 buckets) / Dev Local Disk Storage    │
│  └─ `deletion_worker` & `embedding_worker` (`backend/scripts/`)      │
└──────────────────────────────────────────────────────────────────────┘
```

---

## 2. Repository Structure

```text
HiringWala/
├── .github/workflows/ci.yml                 # CI: backend pytest, frontend lint/test/build, compose config
├── docker-compose.yml                       # Dev Compose: backend, deletion_worker, embedding_worker, frontend, redis
├── docker-compose.prod.yml                  # Prod Compose: proxy_net, internal_net, worker_net, Nginx TLS hooks
├── nginx.conf / nginx.ssl.conf.template     # Edge reverse proxy, CSP/HSTS, WS upgrade, ACME webroot
├── backend/
│   ├── app/
│   │   ├── main.py                          # ASGI lifespan (Redis, Pub/Sub start/shutdown), middleware, routers
│   │   ├── core/
│   │   │   ├── config.py                    # Pydantic Settings + TRUSTED_PROXIES / SECRET_KEY prod guards
│   │   │   ├── database.py                  # SQLAlchemy 2.0 engine pooling + SessionLocal + get_db + transaction_scope
│   │   │   ├── security.py                  # PyJWT (access + refresh rotation), Argon2id, Redis revocation, RBAC
│   │   │   ├── tickets.py                   # Single-use WS (`wst_`) & download (`rdt_`) tickets
│   │   │   ├── rate_limit.py                # Sliding-window Redis/memory RateLimiter + get_client_ip()
│   │   │   ├── redis.py                     # Async RedisManager + pool health checks
│   │   │   ├── sentry.py                    # PII/credential-scrubbing before_send filter
│   │   │   └── logging_config.py            # X-Request-ID correlation & text/JSON logging
│   │   ├── api/                             # FastAPI routers: auth, jobs, candidate, recruiter, applications,
│   │   │                                    # analysis, rankings, interviews, offers, notifications, resumes,
│   │   │                                    # invitations, organizations, ws, health
│   │   ├── db/models/                       # 16 domain SQLAlchemy modules (+ __init__.py) defining 25 tables
│   │   ├── schemas/                         # Pydantic v2 validation schemas
│   │   └── services/
│   │       ├── audit/                       # audit_service.py (non-committing, secret-scrubbing, proxy-aware IP)
│   │       ├── notifications/               # notification_service.py (non-committing + post-commit broadcast helpers)
│   │       ├── realtime/                    # connection_manager.py (Redis Pub/Sub `hw:ws:*` fan-out)
│   │       ├── cache_service.py             # Multi-tenant Redis cache-aside & post-commit invalidation
│   │       ├── parsing/                     # pdf_parser, docx_parser, ocr_service, resume_extractor
│   │       ├── llm/                         # llm_service, heuristics, extraction_schemas
│   │       ├── profile/                     # 85% completeness engine & non-destructive prefill
│   │       ├── scoring/                     # 3-layer eligibility, skill/exp/edu matchers, TF-IDF semantic scorer
│   │       ├── screening/                   # execute_application_screening orchestrator
│   │       ├── consent/                     # consent_service.py (v2.1 Gemini consent & row-locking helpers)
│   │       ├── embedding_service.py         # Gemini dense embeddings (`gemini-embedding-2`, cached in Redis)
│   │       ├── embedding_pipeline.py        # PII-sanitized section chunking & idempotent embedding generation
│   │       ├── embedding_worker.py          # Async EmbeddingJob worker with lease claims & crash recovery
│   │       ├── semantic_matching_service.py # Cross-section cosine similarity & evidence extraction
│   │       └── storage/                     # storage_service, avatar_image_service & deletion_worker.py
│   ├── alembic/                             # 16 schema migrations (`0001`..`0016`)
│   ├── scripts/                             # 12 operational & verification CLI utilities
│   ├── tests_py/ & tests/                   # 429 collected backend tests
│   └── requirements.txt
├── src/                                     # React 19 SPA
│   ├── App.jsx                              # Route definitions + consolidated HR redirects
│   ├── config/api.js                        # `apiFetch` + Bearer header + refresh rotation + `hw:auth-expired`
│   ├── context/                             # AuthContext, DataContext, WebSocketContext
│   ├── components/                          # Layouts, auth guards, notification popover, Avatar/CompanyLogo/modals, ranking cards
│   ├── pages/                               # Public/auth, candidate (`8`), and HR (`10`) pages
│   └── utils/                               # websocketClient, websocketUrl, ranking, profileCompleteness, candidateDetails, avatarCrop, avatarSync, companyBranding, companyLogoCache, logoCrop
└── tests/                                   # 11 Node test suites (135 tests)
```

---

## 3. End-to-End Request, Transaction & Real-Time Flow

### 3a. Candidate Application & Multi-Instance Broadcast Flow

1. **Authentication**: Candidate registers or logs in via `POST /api/auth/register` or `POST /api/auth/login` (`Argon2id` verification, returning short-lived access JWT + rotating refresh JWT).
2. **Resume Upload & Extraction**: `POST /api/resumes/upload` validates magic bytes (`%PDF-`, `PK\x03\x04`), stores privately in Supabase/local storage, extracts text (`pdfplumber`/`docx`/`pytesseract`), runs Gemini/heuristic structured extraction, non-destructively prefills `CandidateProfile`, and schedules section embedding generation.
3. **85% Eligibility Gate & Atomic Application Submit**: `POST /api/applications` verifies job is `Active`, checks uniqueness (`uq_job_candidate_application`), enforces `validate_or_reject_application` ($\ge 85\%$ and all 7 mandatory fields), inserts `Application`, runs `execute_application_screening(..., auto_commit=False)` inside a `with db.begin_nested():` savepoint, stages audit log + candidate/recruiter notifications (`broadcast=False`), and performs one atomic `db.commit()` (rolling back all changes if an exception occurs).
4. **Post-Commit Real-Time Delivery & Cache Invalidation**: Only after `db.commit()` succeeds does the handler invalidate dashboard/job caches and invoke `broadcast_notification()` / `broadcast_new_application()`, which delivers locally and publishes to Redis (`hw:ws:user:<id>`, `hw:ws:org:<id>`) for peer workers.

### 3b. WebSocket Connection & Ticket Auth Flow

1. Client calls `POST /api/ws/ticket` with Bearer JWT.
2. Backend checks auth + revocation, resolves user org scopes in Redis/DB, issues single-use `wst_*` ticket (`60s` TTL) via `TicketService`.
3. Client opens `ws(s)://.../api/ws?ticket=wst_...`.
4. `websocket_endpoint()` opens `_open_ws_db_session(websocket)` strictly for ticket/JWT consumption + initial unread count, closes the DB session immediately, and joins `ConnectionManager` (never holding idle DB sessions open).
5. Subsequent WS actions (`get_unread_notifications`, `mark_read`, `refresh_missed_events`) open and immediately close individual short-lived DB sessions, while dynamic subscription attempts (`subscribe`, `join_org`, or target override keys) are rejected with `FORBIDDEN_SUBSCRIPTION`.

---

## 4. Security Architecture Summary

| Layer | Mechanism |
|---|---|
| **Token Cryptography** | `PyJWT` HS256 with unique `jti`, access tokens (`60m`), and rotating refresh tokens (`7d`) |
| **Password Hashing** | `Argon2id` (`time_cost=3, memory_cost=65536, parallelism=4`) + legacy PBKDF2/SHA-256 verification compatibility |
| **Revocation & Tickets** | Redis distributed blacklist (`auth:revoked:{id}`, `AUTH_STRICT_REVOCATION=true`) + Lua atomic `GET`+`DEL` tickets (`wst_*`, `rdt_*`) |
| **Rate Limiting & Proxies** | Sliding-window `RateLimiter` (`Redis` + memory fallback) & `TRUSTED_PROXIES` verified IP extraction (`/24` or narrower in prod) |
| **RBAC & Multi-Tenancy** | `require_role()`, `get_current_recruiter_membership()`, `require_org_role()`, and org-membership verification on WS broadcasts |
| **File & Header Security** | Magic-byte validation, filename sanitization, ASGI upload size guard, HSTS/CSP/X-Frame headers (`nginx.conf` & `main.py`) |
| **Audit Reliability** | Non-committing flushed audit entries, recursive redaction of credentials/tokens (`_SENSITIVE_DETAIL_KEYS`), no false audits on failed 404 downloads |

---

## 5. Deployment Model

- **Development (`docker-compose.yml` or native)**: Vite (`:5173`) + Uvicorn (`:5000`) + `deletion_worker` + `embedding_worker` + Redis 7 (`:6379`) + SQLite (`./hiringwala.db`) or PostgreSQL via `DATABASE_URL`.
- **Production (`docker-compose.prod.yml`)**: Segmented bridge networks (`proxy_net`, `internal_net`, `worker_net`), Nginx (`hiringwala_web`) public ingress + TLS termination (`/etc/letsencrypt:ro`, `/var/www/certbot:ro`), internal-only Redis with masked temp password config (`tmp/redis.*.conf`), isolated `deletion_worker` & `embedding_worker` (`cap_drop: [ALL]`, `no-new-privileges:true`), and managed Supabase PostgreSQL (`psycopg3` Session Pooler) + Supabase Private Storage.

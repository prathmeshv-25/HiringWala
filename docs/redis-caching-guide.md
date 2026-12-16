# HiringWala — Redis Caching, Tickets, Revocation & Pub/Sub Guide

## 1. Why Redis Is Used in HiringWala

Redis 7 (`redis.asyncio`, configured in `backend/app/core/redis.py` with connection pooling and `health_check_interval=30`) serves five distinct responsibilities across the platform:

1. **Cache-Aside Performance Acceleration (`app/services/cache_service.py`)**: Accelerates read-heavy organization dashboards, job listings/details, company settings, and semantic match results.
2. **Multi-Instance WebSocket Pub/Sub (`app/services/realtime/connection_manager.py`)**: Synchronizes live notifications and recruitment workflow events across multiple Uvicorn/FastAPI worker instances over `hw:ws:*`.
3. **Single-Use Security Tickets (`app/core/tickets.py`)**: Stores short-lived (`60s`) WebSocket (`wst_*`) and resume download (`rdt_*`) tickets consumed atomically via Lua `GET`+`DEL`.
4. **Distributed Token Revocation (`app/core/security.py`)**: Tracks logged-out / rotated JWT identifiers (`jti` or signature SHA-256 hash) under `auth:revoked:*` across all backend workers.
5. **Distributed Sliding-Window Rate Limiting (`app/core/rate_limit.py`)**: Enforces request rate limits on authentication, resume upload/extraction, invitation acceptance, and ranking/evaluation routes.

---

## 2. High-Level Architecture

```text
                            FastAPI Worker Instance(s)
                                       │
       ┌───────────────────────────────┼───────────────────────────────┐
       │                               │                               │
       ▼                               ▼                               ▼
 Cache-Aside (`cache_service`)  Security & Rate Limit          Real-Time Pub/Sub
  ├─ `dashboard:stats:org:*`     ├─ `auth:revoked:{id}`         ├─ Publish `hw:ws:user:<id>`
  ├─ `jobs:detail:*` / `list:*`  ├─ `ticket:wst:*` / `rdt:*`    ├─ Publish `hw:ws:org:<id>`
  ├─ `organization:*`            └─ Rate limit windows          └─ Single `psubscribe("hw:ws:*")`
  └─ Semantic match cache                                           with `origin_instance_id` dedup
```

---

## 3. Caching Scope & Explicit Exclusions

### Data Categories Cached (`app/services/cache_service.py`)

| Data Category | Endpoints Cached | Default TTL | Cache Key Pattern |
|---|---|---|---|
| **Dashboard Statistics** | `GET /api/recruiter/dashboard` | `60s` (`REDIS_CACHE_TTL_DASHBOARD`) | `dashboard:stats:org:{org_id}` |
| **Job Descriptions & Details** | `GET /api/jobs/{job_id}` (caches & serves `Active` jobs only; non-`Active` bypasses cache) | `120s` (`REDIS_CACHE_TTL_JOBS`) | `jobs:detail:{job_id}` |
| **Public Job Listings** | `GET /api/jobs` | `120s` | `jobs:list:public:{search}:{loc}:{dept}:{status}` |
| **Recruiter Org Jobs** | `GET /api/jobs/my`, `/organization/mine` | `120s` | `jobs:list:org:{org_id}` |
| **Organization Details** | `GET /api/recruiter/company` | `300s` (`REDIS_CACHE_TTL_ORGANIZATION`) | `organization:details:{org_id}` |
| **Organization Settings** | `GET /api/recruiter/settings` | `300s` | `organization:settings:{org_id}` |
| **Semantic Match Summaries** | Job/Resume semantic match lookups | Configured TTL | Scoped by resume/job ID + model hash |

### Data Categories Never Cached as Application Data
- **Candidate Leaderboard Rankings (`/api/rankings/*`)**: Depends dynamically on interview scorecards and auditable manual overrides.
- **Raw Interview Evaluations & Application Pipeline State**: Always read authoritatively from PostgreSQL.
- **Raw Resumes & Private Documents**: Stored in Supabase Private Storage / local disk and streamed only via authorized requests or single-use `rdt_*` tickets.
- **Plaintext Passwords / Raw JWT Strings**: Only irreversible identifiers (`jti` or `sha256(signature)`) are persisted in revocation keys (`auth:revoked:*`), never raw credentials.

---

## 4. Cache Key Design & Multi-Tenant Security

1. **Authentication Prior to Lookup**: FastAPI dependencies (`get_current_recruiter_membership`) validate the JWT, verify Redis revocation status, and assert `OrganizationMembership` before checking Redis cache keys.
2. **Strict Organization Scoping**: Tenant keys always include `{org_id}` (`dashboard:stats:org:{org_id}`, `jobs:list:org:{org_id}`, `organization:*`).
3. **Pattern Invalidation**: Prefix cleanups use non-blocking Redis `SCAN` (`scan_iter`) rather than blocking `KEYS`.

---

## 5. Post-Commit Cache Invalidation Matrix

All invalidations run **after `db.commit()` succeeds** so rolled-back transactions never evict valid state or publish stale cache writes:

| Event | Endpoint(s) | Invalidated Cache Keys |
|---|---|---|
| **Job Created / Updated / Status / Deleted** | `POST /api/jobs`, `PUT /api/jobs/{id}`, `PATCH /api/jobs/{id}/status`, `DELETE /api/jobs/{id}` | `jobs:detail:{id}`, `jobs:list:org:{org_id}`, `jobs:list:public:*`, `dashboard:stats:org:{org_id}` (+ job semantic cache) |
| **Application Submitted / Status / Withdrawn** | `POST /api/applications`, `PATCH /api/applications/{id}/status`, `DELETE /api/applications/{id}` | `dashboard:stats:org:{org_id}`, `jobs:detail:{job_id}`, `jobs:list:org:{org_id}`, `jobs:list:public:*` |
| **Interview Scheduled / Evaluated** | `POST /api/interviews`, `POST /api/interviews/{id}/evaluate` | `dashboard:stats:org:{org_id}` |
| **Offer Created / Released / Responded** | `POST /api/offers`, `POST /api/offers/{id}/release`, `POST /api/offers/{id}/respond` | `dashboard:stats:org:{org_id}` |
| **Company / Settings / Team / Logo Updated** | `PATCH/PUT /api/recruiter/profile`, `/settings`, `POST/PATCH/DELETE /api/recruiter/company/members`, `POST/DELETE /api/recruiter/company/logo` | `organization:details:{org_id}`, `organization:settings:{org_id}` (and `jobs:list:org:{org_id}` / `jobs:list:public:*` on logo updates) |

---

## 6. Real-Time WebSocket Pub/Sub (`ConnectionManager`)

`backend/app/services/realtime/connection_manager.py` coordinates WebSocket delivery across horizontally scaled workers:

- **Lifecycle**: `await manager.start_pubsub()` launches `_pubsub_listener_loop()` during FastAPI startup (`app/main.py` lifespan); `await manager.shutdown()` cancels the listener cleanly and closes active sockets (`1001 Going Away`).
- **Single-Connection Pattern**: Each worker maintains one Redis Pub/Sub connection subscribed to `hw:ws:*` and reads via `pubsub.get_message(timeout=0.5)`.
- **Channel Routing**:
  - User-targeted events (`new_notification`): `hw:ws:user:<user_id>`
  - Organization-targeted events (`new_application`, `application_update`, `interview_event`): `hw:ws:org:<org_id>`
- **Self-Echo Suppression**: Every published envelope carries `origin_instance_id`; receiving instances skip frames originating from themselves because local sockets are notified directly.
- **Defense-in-Depth & Resilience**: Organization broadcasts verify each socket's authenticated `org_ids` set at delivery time, and `_pubsub_listener_loop()` recovers from Redis disconnects with bounded backoff (`1.0s` to `10.0s`).

---

## 7. Failure & Graceful Degradation Policies

- **Cache-Aside & Rate Limiting**: `RedisManager` enforces a `10s` reconnect cooldown and catches `ConnectionError`, `TimeoutError`, and `RedisError`, seamlessly falling back to PostgreSQL (caching) or thread-safe in-memory windows (dev/fallback rate limits).
- **Single-Use Tickets (`TicketService`)**: In `development`/`test`, falls back to in-memory storage; in `production`, refuses ticket issuance/consumption with `HTTP 503` if Redis is down to prevent unshared state across workers.
- **Token Revocation (`AUTH_STRICT_REVOCATION=true`)**: In `production` / strict mode, fails closed (`HTTP 503`) rather than accepting potentially revoked tokens during a Redis partition.

---

## 8. Local Development & Testing

```env
# backend/.env
REDIS_URL=redis://localhost:6379/0
REDIS_ENABLED=true
REDIS_CACHE_TTL_DASHBOARD=60
REDIS_CACHE_TTL_JOBS=120
REDIS_CACHE_TTL_ORGANIZATION=300
AUTH_STRICT_REVOCATION=true
```

Start Redis via Docker Compose (requires `REDIS_PASSWORD` and `SECRET_KEY` in root `.env`):

```bash
docker compose up -d redis
```

Run Redis caching and Phase 2 Pub/Sub reliability tests:

```bash
cd backend
python -m pytest tests_py/test_phase1_redis_caching.py tests_py/test_phase2_reliability.py -v
```

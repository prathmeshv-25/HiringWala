# HiringWala — Background Workers & Redis Coordination Architecture

**Last Verified:** 2026-12-15  
**Primary Source Files:** [deletion_worker.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/services/storage/deletion_worker.py), [run_deletion_worker.py](file:///d:/Projects/cccccccc/HiringWala/backend/scripts/run_deletion_worker.py), [embedding_worker.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/services/embedding_worker.py), [run_embedding_worker.py](file:///d:/Projects/cccccccc/HiringWala/backend/scripts/run_embedding_worker.py), [docker-compose.yml](file:///d:/Projects/cccccccc/HiringWala/docker-compose.yml), [docker-compose.prod.yml](file:///d:/Projects/cccccccc/HiringWala/docker-compose.prod.yml).

---

## 1. Architecture Overview & Redis Responsibilities

HiringWala separates HTTP request transactions from slow external storage I/O and Gemini embedding API calls using two PostgreSQL-backed durable queues (`storage_deletion_jobs` and `embedding_jobs`) executed by dedicated worker containers.

### Role of Redis vs. PostgreSQL in Background Processing
- **PostgreSQL is the durable job queue**: Both workers poll PostgreSQL tables (`storage_deletion_jobs` and `embedding_jobs`) — there are **no Redis/Celery broker queues** for deletion or embedding jobs.
- **What Redis handles across API and worker processes** ([redis.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/core/redis.py)):
  - **API & WebSocket Infrastructure**: Cache-aside (`dashboard:stats:*`, `jobs:*`, `organization:*`), JWT revocation (`auth:revoked:*`), sliding-window rate limiting, single-use tickets (`wst_*`, `rdt_*`), and WebSocket Pub/Sub (`hw:ws:*`).
  - **Embedding Service Vector Cache (`embedding_worker` + API)**: `embedding_worker.py` initializes `redis_manager.connect(force=True)` when `manage_redis=True` so [embedding_service.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/services/embedding_service.py) can cache section embeddings by content SHA-256 hash.
  - **`deletion_worker` Isolation**: `deletion_worker` does **not** connect to Redis (`docker-compose.prod.yml` isolates it exclusively on `worker_net`, detached from Redis on `internal_net` and Nginx on `proxy_net`).

---

## 2. Storage Deletion Worker (`deletion_worker`)

### Purpose
Guarantees durable, retryable deletion of private files from Supabase Storage or local private disks (`backend/storage/`) after resume deletion, candidate/organization logo replacement, or candidate account erasure, without holding DB transactions open or failing requests when storage is temporarily unreachable.

### Database Model (`StorageDeletionJob`)
Defined in [storage_deletion_job.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/db/models/storage_deletion_job.py) (Migrations `0009` & `0015`):
- `storage_provider`: `"local"` or `"supabase"`
- `storage_path`, `storage_bucket` (nullable), `resource_type` (`"resume"`, `"avatar"`, `"organization_logo"`, or nullable legacy rows)
- `job_status`: `"pending"`, `"processing"`, `"completed"`, `"failed"`, `"exhausted"`
- `retry_count` (default `0`), `max_retries` (default `5`), `next_retry_at`, `last_error`, `created_at`, `updated_at`

### Lifecycle & Execution (`claim_and_process_jobs`, `run_worker_loop`)
1. **Stuck Job Crash Recovery (`recover_crashed_jobs`)**: Runs before each batch claim; finds `processing` jobs with `updated_at` older than `crash_timeout_seconds`, increments `retry_count`, and marks them `"failed"` (with backoff) or `"exhausted"` if `retry_count >= max_retries`.
2. **Atomic Batch Claim**: Queries `"pending"` or eligible `"failed"` jobs where `retry_count < max_retries` and `next_retry_at <= now` (or `NULL`), using `SELECT ... FOR UPDATE SKIP LOCKED` on PostgreSQL so parallel workers cannot claim the same job. Claimed rows transition to `"processing"`.
3. **Resource-Type & Ownership Lock Guards**:
   - **Avatars (`resource_type="avatar"`) & Organization Logos (`"organization_logo"`)**: Extracts and validates canonical owner UUID (`user_id` or `organization_id`) from the scoped path, acquires a pessimistic DB row lock (`ConsentService.lock_candidate_row` / `lock_organization_row`), verifies the path is no longer referenced on `User.avatar_storage_path` or `Organization.logo_storage_path`, and deletes local/Supabase objects before releasing the lock. Unresolvable owners or active references fail closed (`exhausted` for security/unresolvable owner errors; safe cancellation/protection on active references).
   - **Supabase Worker Timeout**: Remote Supabase deletion enforces `_WORKER_SUPABASE_DELETE_TIMEOUT_SECONDS = 3.0` while coordinating under row locks.
   - **Staged Local File Cleanup (`cleanup_abandoned_staged_files`)**: Cleans abandoned staging files older than `max_age` (`1800s` default) **only** when a valid `db` session is supplied (`db=None` fails closed) and verifies no active `Resume`, `User`, or `Organization` row references the file; can also recover `.deleting_*` staged avatar/logo files if an uncommitted crash occurred.

### Retry & Backoff Policy
- Transient failures increment `retry_count`.
- Exponential backoff formula ([deletion_worker.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/services/storage/deletion_worker.py#L436)):  
  `min(3600, 15 * (2 ** (retry_count - 1)))` seconds (`15s -> 30s -> 60s -> ...` capped at `3600s`).
- Once `retry_count >= max_retries` (`5`), `job_status` becomes `"exhausted"`.
- Security / path-traversal / bucket-isolation violations fail closed immediately as `"exhausted"` without retrying.

### CLI & Invocation ([run_deletion_worker.py](file:///d:/Projects/cccccccc/HiringWala/backend/scripts/run_deletion_worker.py))
- `--once` — Run one recovery + claim/process pass (`batch_size=20`) + staged-file cleanup (`db` session passed cleanly) and exit.
- `--interval SECONDS` — Polling loop interval (CLI default `10.0s`; `docker-compose.yml` & `docker-compose.prod.yml` pass `15`).
- `--cleanup-staged` & `--max-age SECONDS` — Run abandoned staging cleanup (`max_age=1800` default) with DB reference checks.

---

## 3. Gemini Embedding Worker (`embedding_worker`)

### Purpose
Asynchronously generates `768`-dimensional Gemini section embeddings (`gemini-embedding-2`) for resumes and jobs while isolating API calls from HTTP latency, respecting candidate AI consent, and preventing duplicate execution via claim leases.

### Database Model (`EmbeddingJob`)
Defined in [embedding.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/db/models/embedding.py) (Migrations `0010` & `0013`):
- `target_type` (`"resume"` or `"job"`), `target_id`
- `job_status`: `"pending"`, `"processing"`, `"completed"`, `"failed"`, `"cancelled"`
- **Leases & Fencing (Migration `0013`)**: `claim_token`, `claim_generation`, `lease_expires_at`
- **Dual Retry Accounting**:
  - `retry_count` / `max_retries` (default `3`) — Gemini/provider failures
  - `infra_retry_count` / `max_infra_retries` (default `10`) — Verification/DB infrastructure failures
  - `last_failure_kind` (`"consent_denied"`, `"target_unavailable"`, `"invalid_scope"`, `"provider_exhausted"`, `"infra_exhausted"`, etc.)

### Lifecycle, Fail-Closed Consent & Lease Fencing
1. **Periodic Stale Lease Recovery**: Protected by `_RECOVERY_LOCK` (`recovery_interval=60.0s`, `crash_timeout=300s`). Reclaims expired `"processing"` jobs where `lease_expires_at <= now`, increments `claim_generation`, clears `claim_token`/`lease_expires_at`, and separates infra retries from provider retries. Recovery errors back off exponentially (up to 20% jitter).
2. **Claim & Optimistic Generation Fencing**: Eligible `"pending"` or retryable `"failed"` jobs (excluding terminal `last_failure_kind` values like `"consent_denied"`) are queried with `FOR UPDATE SKIP LOCKED` on PostgreSQL and claimed conditionally on `claim_generation` with a new UUID `claim_token` and `lease_expires_at`.
3. **Transaction & Consent Hygiene**: Calls `ConsentService.end_clean_read_transaction()` before DB/network boundaries. For resume targets, validates active `v2.1` consent (`provider_scope='gemini'`) before calling Gemini; if consent was denied or withdrawn before persistence, the job cancels/purges embeddings rather than storing unauthorized vectors.
4. **Idempotent Up-to-Date Skip (`_resume_embeddings_up_to_date`)**: Compares PII-stripped section SHA-256 `content_hash` values against existing `ResumeSectionEmbedding` rows before invoking Gemini.

### CLI & Invocation ([run_embedding_worker.py](file:///d:/Projects/cccccccc/HiringWala/backend/scripts/run_embedding_worker.py))
- `--once` — Run one stale-recovery + batch pass and exit.
- `--interval SECONDS` (default `15.0`), `--batch-size N` (default `10`), `--crash-timeout SECONDS` (default `300`), `--recovery-interval SECONDS` (default `60.0`).
- Handles `SIGINT`/`SIGTERM` cleanly to finish the active cycle and close Redis (`manage_redis=True`).

---

## 4. Docker Service Configuration & Security Hardening

| Setting | `deletion_worker` | `embedding_worker` |
|---|---|---|
| **Dev Command (`docker-compose.yml`)** | `python scripts/run_deletion_worker.py --interval 15` | `python scripts/run_embedding_worker.py --interval 15 --batch-size 10` |
| **Prod Command (`docker-compose.prod.yml`)** | `python scripts/run_deletion_worker.py --interval 15` | `python scripts/run_embedding_worker.py --interval 15 --batch-size 10` |
| **Prod Networks** | `worker_net` **only** (never `proxy_net` or `internal_net`) | `worker_net` + `internal_net` (Redis cache only; **no** `proxy_net`, zero exposed ports) |
| **Container Hardening (Prod)** | `cap_drop: [ALL]`, `security_opt: no-new-privileges:true` | `cap_drop: [ALL]`, `security_opt: no-new-privileges:true` |
| **Storage Volume** | `backend_storage:/app/storage` (shared with `backend` for local fallback cleanup) | `backend_storage:/app/storage` |
| **Docker Healthchecks** | **Not configured** on worker containers in `docker-compose*.yml` | **Not configured** on worker containers in `docker-compose*.yml` |

*(Bucket parity note: Both `docker-compose.yml` and `docker-compose.prod.yml` forward `SUPABASE_RESUMES_BUCKET`, `SUPABASE_AVATARS_BUCKET`, and `SUPABASE_ORG_LOGOS_BUCKET` to `backend` and `deletion_worker`.)*

---

## 5. Monitoring & Manual Recovery Procedures

1. **Inspect Worker Logs:**
   ```bash
   docker compose logs -f deletion_worker embedding_worker
   ```
   Both workers respect `LOG_FORMAT` (`text` in dev, `json` in prod).
2. **Run Safe Single-Cycle Diagnostics:**
   ```bash
   cd backend
   python scripts/run_deletion_worker.py --once
   python scripts/run_embedding_worker.py --once
   ```
3. **Recover Stuck or Exhausted Jobs:**
   - Stale `"processing"` jobs recover automatically once `updated_at < now - crash_timeout` (`deletion_worker`) or `lease_expires_at <= now` (`embedding_worker`).
   - Do **not** blindly reset `"exhausted"` deletion jobs caused by `UnresolvableAvatarOwnerError` or path-validation failures without inspecting `storage_deletion_jobs.last_error`, because fail-closed security rejections indicate malformed paths or bucket mismatches.
   - To trigger manual staged local cleanup only: `python scripts/run_deletion_worker.py --cleanup-staged --max-age 1800`.

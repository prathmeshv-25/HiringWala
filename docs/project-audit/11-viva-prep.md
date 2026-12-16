# HiringWala — Technical Defense & Architecture Q&A

## 1. Concise System Pitch

> *"HiringWala is a multi-tenant AI-assisted recruitment platform uniting a React 19 + Vite 8 SPA with an asynchronous FastAPI backend, a normalized 25-table PostgreSQL/SQLAlchemy 2.0 schema (with `pgvector` embeddings across 16 Alembic migrations), Redis 7 caching/revocation/Pub/Sub, private multi-bucket storage (`resumes`, `avatars`, `organization-logos`), and isolated `deletion_worker` and `embedding_worker` services. Authentication uses `PyJWT` HS256 access/refresh token rotation with `Argon2id` password hashing and single-use WebSocket/download tickets, while candidate evaluation pairs an 85% dual-condition eligibility gate, fail-closed `v2.1` Gemini consent, three-layer explainable scoring, dense ranking (`1, 1, 2, 3, 3, 4`), and auditable human overrides."*

---

## 2. Key Architecture & Engineering Q&A

### Q1: How are authentication, token revocation, and WebSockets secured?
- **Password Hashing**: `Argon2id` (`argon2-cffi`, OWASP parameters `time_cost=3, memory_cost=65536, parallelism=4`) replaces legacy PBKDF2 hashes cleanly on login while retaining backward-compatible verification.
- **Tokens**: Short-lived access JWTs (`60m`) paired with rotating refresh JWTs (`7d`) carrying unique `jti` identifiers (`PyJWT`). On refresh (`POST /api/auth/refresh`) or logout, tokens are revoked in Redis (`auth:revoked:{id}`) without storing raw JWT secrets.
- **Strict Revocation**: In `production` (`AUTH_STRICT_REVOCATION=true`), failure to verify revocation status against Redis fails closed with `HTTP 503` rather than allowing potentially logged-out tokens.
- **No Query-String JWTs**: Both WebSockets (`POST /api/ws/ticket` -> `/api/ws?ticket=wst_...`) and private resume downloads (`POST /api/resumes/{id}/ticket` -> `?ticket=rdt_...`) exchange Bearer auth for 60-second single-use tickets consumed atomically in Redis via Lua `GET`+`DEL`.

### Q2: How do you guarantee database transaction integrity and prevent WebSocket pool exhaustion?
- **Transaction Boundaries**: Reusable helpers (`record_audit_log`, `create_notification`) only call `db.add()` / `db.flush()` and never `db.commit()` internally. Route handlers execute writes, audit entries, and notifications inside one `try: ... db.commit() except Exception: db.rollback(); raise` block.
- **Post-Commit Side Effects**: Redis cache invalidation and WebSocket broadcasts run strictly after `db.commit()`, using pre-serialized payloads so rolled-back requests never emit phantom real-time notifications.
- **Short-Lived WS Sessions**: `websocket_endpoint` never keeps a `Depends(get_db)` session open across the WebSocket lifetime. It opens a short-lived `_open_ws_db_session(websocket)` for handshake auth + unread count, closes it immediately before waiting on frames, and opens fresh scoped sessions only for `get_unread_notifications`, `mark_read`, and `refresh_missed_events`.

### Q3: How does real-time delivery scale across multiple backend workers?
- `ConnectionManager` maintains a single background Redis pattern listener (`psubscribe("hw:ws:*")`) managed via FastAPI `lifespan` (`start_pubsub` / `shutdown`).
- Events publish to `hw:ws:user:<user_id>` or `hw:ws:org:<org_id>` stamped with `origin_instance_id`. Originating workers deliver locally and suppress their own echoed Pub/Sub messages, while peer workers deliver to connected sockets and verify organization membership as defense-in-depth.

### Q4: How is proxy IP spoofing prevented?
- `get_client_ip(request)` inspects `X-Real-IP` / `X-Forwarded-For` **only** when the direct peer TCP address matches `TRUSTED_PROXIES` (configured to the Nginx container IP in `docker-compose.prod.yml`).
- Production configuration validation strictly forbids `'testclient'` and any subnet broader than `/24`.

### Q5: How does the 3-layer + semantic scoring model avoid AI black-box bias?
- **Layer 1 (Deterministic Eligibility)**: Hard checks (work auth, location, minimum experience, mandatory skills) cap scores (`<= 35.0`) and flag human review if violated.
- **Layer 2 (Weighted Match)**: Explicit breakdown across skills (`40%`), experience (`30%`), education (`20%`), and other evidence (`10%`).
- **Layer 3 (Semantic Signal)**: Combines TF-IDF cosine similarity with optional `gemini-embedding-2` / `pgvector` section similarity (`shadow` mode by default). Semantic similarity never rejects candidates unilaterally.
- **Dense Ranking & Override**: Ties within $\epsilon = 10^{-9}$ share identical rank badges (`1, 1, 2, 3`), while recruiters can override scores with mandatory justification recorded in `audit_logs`.

### Q6: How do resume deletion and GDPR account erasure handle external storage outages?
- Database deletions atomically insert `StorageDeletionJob` records inside the same transaction (`storage_deletion_jobs` table), ensuring storage paths to remove are never lost on crash or Supabase outage.
- A dedicated isolated `deletion_worker` container (`scripts/run_deletion_worker.py`) running on `worker_net` with `cap_drop: [ALL]` and `no-new-privileges:true` retries deletions with exponential backoff and path-traversal/symlink checks (`validate_safe_storage_path`).

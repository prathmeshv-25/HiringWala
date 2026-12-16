# HiringWala — Database Architecture & Operations Guide

**Last Verified:** 2026-12-15  
**Primary Source Files:** [database.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/core/database.py), [config.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/core/config.py), [alembic/env.py](file:///d:/Projects/cccccccc/HiringWala/backend/alembic/env.py), [migrate.py](file:///d:/Projects/cccccccc/HiringWala/backend/scripts/migrate.py), [setup_pg.py](file:///d:/Projects/cccccccc/HiringWala/backend/scripts/setup_pg.py), [pg_test_utils.py](file:///d:/Projects/cccccccc/HiringWala/backend/tests_py/pg_test_utils.py).

---

## 1. PostgreSQL & Runtime Engine Architecture

- **Production / Staging:** PostgreSQL (`15+` / `16+` with `pgvector`) accessed via Supabase Session Pooler or direct PostgreSQL URL (`DATABASE_URL`). `Settings` in [config.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/core/config.py) hard-rejects SQLite when `APP_ENV=production`.
- **Local Development & CI Fallback:** SQLite (`sqlite:///./hiringwala.db` or `./ci_test.db`) using `check_same_thread=False`.
- **Driver Resolution (`resolve_db_url` in `database.py`):** Automatically normalizes `postgresql://`, `postgres://`, `postgresql+psycopg://`, or `postgresql+psycopg2://` based on installed drivers (`psycopg` v3 and `psycopg2-binary` are both in `requirements.txt`).
- **TLS Enforcement:** If `"sslmode"` is omitted from a cloud PostgreSQL URL (`supabase.co`, `supabase.com`, `pooler.supabase`, `neon.tech`), both `database.py` and `alembic/env.py` automatically inject `sslmode="require"`.

---

## 2. Connection Pooling (`database.py`)

For PostgreSQL engines (SQLite omits QueuePool options; Alembic runs `NullPool`), SQLAlchemy configures `QueuePool` from `backend/.env` / `config.py`:

| Setting | Default | Description |
|---|---:|---|
| `DB_POOL_SIZE` | `10` | Persistent worker pool connections |
| `DB_MAX_OVERFLOW` | `20` | Burst connections permitted above `DB_POOL_SIZE` |
| `DB_POOL_TIMEOUT` | `30` | Seconds to wait for a checked-out connection |
| `DB_POOL_RECYCLE` | `1800` | Seconds before recycling idle pool connections |
| `DB_POOL_PRE_PING` | `true` | Issues liveness pre-ping before dispatching queries |

---

## 3. SQLAlchemy ORM, Cross-DB Types & Relationships

All **25 tables** are defined across **16 domain modules** in [backend/app/db/models/](file:///d:/Projects/cccccccc/HiringWala/backend/app/db/models/__init__.py) using SQLAlchemy 2.0 `Mapped` / `mapped_column` declarations:
- **`GUID()` TypeDecorator (`base.py`):** Native UUID on PostgreSQL, portable string representation on SQLite.
- **`TimestampMixin` (`base.py`):** Timezone-aware `created_at` and `updated_at` columns.
- **`JSON().with_variant(postgresql.JSONB(), "postgresql")`:** Structured settings columns on `users`, `organizations`, and `organization_memberships`.
- **Key Relationship Structure:** `organizations` scopes `organization_memberships`, `organization_invitations`, `jobs`, and `audit_logs`. `users` owns `candidate_profiles`, `resumes`, `applications`, `notifications`, and `consents`. Independent durable queues (`storage_deletion_jobs`, `embedding_jobs`) survive deleted users, resumes, or logos. See [03-database-models.md](./project-audit/03-database-models.md) for the complete table map.

---

## 4. `pgvector` Integration (`embedding.py`, Migration `0010`)

- **Model Variant:** `ResumeSectionEmbedding.embedding` and `JobSectionEmbedding.embedding` declare `Vector(768).with_variant(JSON, "sqlite")` so schema definitions run across both production PostgreSQL/`pgvector` and local SQLite tests.
- **Extension Requirement:** PostgreSQL databases must have the `vector` extension enabled (`CREATE EXTENSION IF NOT EXISTS vector`, applied by Migration `0010` on PostgreSQL dialects).
- **Dimensions & Model:** Default `EMBEDDING_MODEL=gemini-embedding-2`, `EMBEDDING_DIMENSIONS=768`.

---

## 5. Transaction Management & Row Locking

- **Request Lifecycle (`get_db()`):** Yields a `SessionLocal()` session, rolls back automatically on unhandled exceptions, and always closes on exit. WebSockets do **not** keep `get_db()` sessions open; `ws.py` opens short-lived `_open_ws_db_session()` contexts per operation.
- **Route-Owned Atomic Commits:** Shared helpers (`record_audit_log`, `create_notification`, `ConsentService`) flush via `db.add()` / `db.flush()` and leave `db.commit()` / `db.rollback()` strictly to route/worker handlers. Side effects (WebSocket broadcasts, Redis cache invalidations) run strictly post-commit.
- **Safe Transaction Hygiene (`ConsentService.end_clean_read_transaction`):** Ends clean read transactions before external HTTP/Gemini/Supabase calls so locks are never held across network latency.
- **Pessimistic Row Locks & Queue Claiming:**
  - Candidate avatar/consent/account deletion endpoints and `deletion_worker` lock `users.id` (`ConsentService.lock_candidate_row`) and `organizations.id` (`ConsentService.lock_organization_row`) using `FOR UPDATE` + `.populate_existing()` on PostgreSQL.
  - Both `deletion_worker` and `embedding_worker` claim batches on PostgreSQL using `WITH FOR UPDATE SKIP LOCKED`.

---

## 6. Alembic Migration Workflow & History (`0001`–`0016`)

### Migration Commands
Run from `backend/` (ensure `.env` or `DATABASE_URL` points to the target database):

```bash
cd backend
# Direct Alembic CLI
alembic current
alembic heads
alembic upgrade head

# Repository wrapper CLI (scripts/migrate.py)
python scripts/migrate.py status
python scripts/migrate.py up
python scripts/migrate.py verify
```

> **Production Schema Rule:** Schema updates must run **exclusively** via Alembic (`alembic upgrade head`) **before** starting/restarting application or worker containers. `Base.metadata.create_all()` is never appropriate for production schema management. SQLite local dev migrations automatically use `render_as_batch=True` inside `alembic/env.py`.

### Complete Migration Chain (`backend/alembic/versions/`)

| # | Revision | Parent | Summary |
|---|---|---|---|
| `0001` | `d16c98dd92ad` | `None` | Initial normalized relational schema |
| `0002` | `1c4d592f39ad` | `0001` | `organization_invitations` table |
| `0003` | `3e7c8b9d01ef` | `0002` | Resume storage provider/bucket columns |
| `0004` | `4f8a1c2d3e4b` | `0003` | Candidate profile structured sections & `manually_edited_fields` |
| `0005` | `5a9b2c3d4e5f` | `0004` | Candidate personal info (`date_of_birth`, `gender`, `languages`) |
| `0006` | `6b1c2d3e4f5a` | `0005` | Application details (`expected_ctc`, `notice_period`) |
| `0007` | `7c2d3e4f5a6b` | `0006` | Recruiter/org/user `settings` JSON/JSONB columns |
| `0008` | `8d3e4f5a6b7c` | `0007` | `users.is_verified` column |
| `0009` | `9e4f5a6b7c8d` | `0008` | `storage_deletion_jobs` table & retry indexes |
| `0010` | `a1b2c3d4e5f6` | `0009` | `pgvector` extension + `resume_section_embeddings`, `job_section_embeddings`, `embedding_jobs` |
| `0011` | `b2c3d4e5f6a7` | `0010` | `consents.provider_scope`, `consents.granted_at`, `ix_consents_user_type_created` |
| `0012` | `c3d4e5f6a7b8` | `0011` | Gemini-only `consents.provider_scope` server default |
| `0013` | `d4e5f6a7b8c9` | `0012` | `embedding_jobs` lease/infra-retry columns & `consents.embedding_enqueue_status` |
| `0014` | `e5f6a7b8c9d0` | `0013` | `users` nullable avatar storage metadata columns |
| `0015` | `f6a7b8c9d0e1` | `0014` | `storage_deletion_jobs.resource_type` column & index |
| `0016` | `a7b8c9d0e1f2` | `0015` | `organizations` nullable company logo storage metadata columns *(HEAD)* |

---

## 7. Database Initialization & Test Database Configuration

### Local Development Initialization
- **Local PostgreSQL helper (`backend/scripts/setup_pg.py`):** Attempts local connection on `127.0.0.1:5433` to provision `hiringwala_user` and `hiringwala_db` when running local PostgreSQL instead of Supabase/SQLite.
- **Admin & Sample Seeding:** `python backend/scripts/create_admin.py` provisions an admin user; `python backend/seed_data.py` populates local dev sample data and explicitly refuses `APP_ENV=production`.

### Live PostgreSQL Concurrency Test Database (`HIRINGWALA_TEST_POSTGRES_URL`)
Four PostgreSQL-only concurrency test suites skip on SQLite unless `HIRINGWALA_TEST_POSTGRES_URL` is exported in the shell:
- `tests_py/test_b6_2_3_account_deletion_upload_race.py`
- `tests_py/test_b6_3_1_worker_and_job_lifecycle.py`
- `tests_py/test_b6_3_2_retry_leases_and_isolation.py`
- `tests_py/test_phase3_step2_2_postgres_avatar_concurrency.py`
- *(Plus live-PG tests inside `tests_py/test_organization_logo_foundation.py`)*

**Safety Guard (`pg_test_utils.validate_test_postgres_url`):**
- Refuses execution if `APP_ENV=production`.
- Blocks host markers (`supabase.co`, `supabase.com`, `pooler.supabase`, `neon.tech`, `amazonaws.com`, `rds.`, `azure.com`, or `"prod"`).
- Requires a `postgresql*` URL whose database name explicitly contains `"test"` and is not in reserved names (`postgres`, `hiringwala`, `dev`, `staging`, `production`, `main`, `defaultdb`).
- Run concurrency tests against a disposable local `pgvector`-enabled PostgreSQL container (e.g., `pgvector/pgvector:pg16` mapped to `127.0.0.1:5433`, database `hiringwala_test`).

---

## 8. Backup, Restore & Maintenance (`RECOMMENDED / NOT YET CONFIGURED`)

> **Verification Statement:** Aside from legacy local SQLite files (`hiringwala.db.pre_cleanup_backup`, `backend/hiringwala.db.pre_cleanup_backup`), **no automated backup script, cron schedule, `pg_dump` wrapper, or automated restore test currently exists in this repository.** Managed Supabase projects may provide platform-level snapshots independently in the Supabase console, but repository-level backup/restore automation is **NOT YET CONFIGURED**.

### Recommended Operational Procedures (Not Yet Automated in Repo)
1. **Before Production Migrations (`RECOMMENDED / NOT YET CONFIGURED`):**
   - Take an on-demand logical backup (`pg_dump --format=custom --no-owner --no-privileges "$DATABASE_URL" -f pre_migrate.dump`) or verify a fresh Supabase PITR/snapshot exists prior to running `alembic upgrade head`.
2. **Restore Verification (`RECOMMENDED / NOT YET CONFIGURED`):**
   - Test `pg_restore` into an isolated staging database (`createdb` + `CREATE EXTENSION IF NOT EXISTS vector`), run `python scripts/migrate.py verify`, and confirm `alembic current` matches expected head `a7b8c9d0e1f2`.
3. **Ongoing Maintenance:**
   - Monitor completed/exhausted rows in `storage_deletion_jobs` and `embedding_jobs` before pruning old terminal job records.
   - Verify `alembic heads` reports a single head (`a7b8c9d0e1f2`) before every release.

---

## 9. Migration Troubleshooting

| Issue | Likely Cause | Action |
|---|---|---|
| `column users.avatar_storage_path does not exist` (`SQLSTATE 42703`) | Application code deployed ahead of Alembic `0014`–`0016` on target PostgreSQL DB | Run `alembic upgrade head` against target DB before starting API/workers |
| `type "vector" does not exist` during schema create/migration | Target PostgreSQL database lacks `pgvector` extension or `CREATE EXTENSION` privileges | Ensure PostgreSQL image includes `pgvector` and run `CREATE EXTENSION IF NOT EXISTS vector;` |
| `alembic` DNS failure on Supabase pooler | Running migration command from an offline or sandboxed host | Execute `alembic current` / `upgrade head` from a networked host or CI/CD runner |
| `scripts/migrate.py down` risk | Downgrading `0016` -> `0014` drops avatar/logo storage metadata columns | Back up DB first and inspect `storage_deletion_jobs` before downgrading |

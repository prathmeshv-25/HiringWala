# HiringWala — Enterprise AI Recruitment Platform

HiringWala is a multi-tenant AI-assisted recruitment and talent acquisition platform unifying a **React 19 candidate and recruiter SPA** with an **asynchronous FastAPI backend, multi-format resume parsing pipeline, explainable three-layer + semantic scoring, Redis caching/Pub/Sub real-time infrastructure, and PostgreSQL/SQLAlchemy 2.0 persistence**.

---

## Highlights & Key Features

- **Candidate Portal**: Profile builder with 85% completion gating (mandatory vs. optional tiers), multi-format resume upload (PDF/DOCX), real-time job browsing, application tracking, interview schedule view, offer response flow, GDPR data export/deletion, and transparency reports.
- **HR & Recruiter Portal**: Organization-scoped job management, candidate pipeline management, explainable AI screening & dense rankings (`1, 1, 2, 3, 3, 4`), interview scheduling & scorecard evaluations, offer drafting/release, invitation-based team onboarding, and real-time in-app notifications.
- **Three-Layer Explainable AI + Semantic Scoring**:
  1. **Layer 1**: Deterministic eligibility checks (work authorization, location policy, experience minimums, mandatory skills).
  2. **Layer 2**: Explainable weighted match (skills 40%, experience 30%, education 20%, other evidence 10%).
  3. **Layer 3**: Semantic similarity supporting signal combining TF-IDF N-gram cosine similarity and optional Gemini dense section embeddings (`pgvector`, `gemini-embedding-2`, 768 dimensions) in `shadow`, `active`, or `legacy` mode.
  4. **Human Sovereignty**: AI advises only; recruiters make hiring decisions and can record auditable score overrides with mandatory written justification.
- **Enterprise Security, Reliability & Real-Time Architecture**:
  - **Authentication**: PyJWT HS256 short-lived access tokens + rotating refresh tokens (`POST /api/auth/refresh`), `Argon2id` password hashing (`argon2-cffi`, with transparent legacy PBKDF2/SHA-256 verification), and Redis-backed distributed token revocation (`AUTH_STRICT_REVOCATION`).
  - **WebSocket Real-Time Updates**: Short-lived, single-use WebSocket ticket exchange (`POST /api/ws/ticket` -> `/api/ws?ticket=...`), short-lived DB sessions per operation, and multi-instance fan-out over Redis Pub/Sub (`hw:ws:*`).
  - **Atomic Transactions & Audit Logging**: Single transaction boundaries owned by routes/workflows, sensitive-key scrubbing (`[REDACTED]`), and trusted-proxy IP resolution (`TRUSTED_PROXIES`).
  - **Private Resume Storage**: Authorized streaming downloads via Bearer auth or single-use download tickets (`POST /api/resumes/{id}/ticket`), magic-byte signature validation (`%PDF-`, `PK\x03\x04`), and a durable `deletion_worker` for resilient storage cleanup (`storage_deletion_jobs`).

---

## Tech Stack

- **Frontend**: React 19, Vite 8, React Router 7, Tailwind CSS 4, Lucide Icons, Recharts, Three.js, `@sentry/react`.
- **Backend**: Python 3.11+, FastAPI, Pydantic v2, SQLAlchemy 2.0, Alembic (16 migrations, 25 tables), Uvicorn.
- **Auth & Security**: `PyJWT`, `argon2-cffi` (Argon2id), Redis sliding-window rate limiting & single-use ticket service.
- **Resume Parsing & AI**: `pdfplumber`, `python-docx`, `pytesseract` + `pdf2image` OCR fallback, Gemini LLM / deterministic heuristic extractor, Google GenAI embeddings (`gemini-embedding-2`) + `pgvector`.
- **Cache & Real-Time**: Redis 7 (`redis.asyncio` cache-aside, token revocation store, single-use tickets, and WebSocket Pub/Sub).
- **Private Media & Storage**: Private resume storage (PDF/DOCX with magic-byte checks and single-use `rdt_*` download tickets), private candidate avatars (`512x512` sanitized WebP with crop/zoom), public `ETag`-cached organization logos (`1024x512` max), Supabase Private Storage / local disk storage + durable background deletion & embedding workers.
- **Database**: PostgreSQL (with `pgvector` support, e.g., Supabase) / SQLite (local development and CI).

---

## Running with Docker Compose

HiringWala includes two root Compose definitions:
- `docker-compose.yml` (local development: `backend`, `deletion_worker`, `embedding_worker`, `frontend`, `redis`)
- `docker-compose.prod.yml` (hardened production topology with `proxy_net`, `internal_net`, `worker_net`, Nginx reverse proxy + TLS hooks, and isolated Redis authentication)

### Prerequisites
- Docker Engine (v20.10+) / Docker Desktop
- Docker Compose (v2.0+)
- Required environment variables in `.env` at the repository root (minimum for `docker-compose.yml`: `SECRET_KEY` and `REDIS_PASSWORD`; `docker-compose.prod.yml` also requires `DATABASE_URL`).

### Start Local Stack
From the project root:

```bash
# Start backend, deletion_worker, frontend, and redis
docker compose up --build -d
```

### Access the Application
- **Candidate & Recruiter Frontend**: [http://localhost:5173](http://localhost:5173) (Nginx also listens on port `80`)
- **FastAPI Backend Swagger Docs**: [http://localhost:5000/docs](http://localhost:5000/docs) (disabled when `APP_ENV=production`)
- **Health Checks**:
  - [http://localhost:5000/api/health](http://localhost:5000/api/health)
  - [http://localhost:5000/api/health/live](http://localhost:5000/api/health/live)
  - [http://localhost:5000/api/health/ready](http://localhost:5000/api/health/ready)

### Inspect Logs & Stop Services
```bash
docker compose logs -f backend deletion_worker embedding_worker frontend redis

# Stop containers without removing volumes
docker compose down

# Stop containers and remove volumes
docker compose down -v
```

For production HTTPS/Certbot renewal setup on `hiringwala_web`, see [docs/tls-renewal.md](docs/tls-renewal.md).

---

## Running Without Docker (Manual Development)

### 1. Backend Setup (FastAPI)
```bash
cd backend

# Create and activate virtual environment
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# Linux / macOS:
source .venv/bin/activate

# Install Python dependencies
pip install -r requirements.txt

# Apply Alembic migrations
alembic upgrade head

# Optional (non-production only): seed local sample data
python seed_data.py

# Start FastAPI server (port 5000)
python run.py
```

Backend API and Swagger docs will be available at `http://localhost:5000` (`http://localhost:5000/docs`).

To run the storage deletion worker locally:
```bash
cd backend
python scripts/run_deletion_worker.py --interval 15
```

### 2. Frontend Setup (React + Vite)
```bash
# In the project root:
npm install

# Start Vite dev server (port 5173)
npm run dev
```

Frontend will be available at `http://localhost:5173`.

---

## Environment Variables

Copy the provided example templates before starting:
- Frontend: `cp .env.example .env`
- Backend: `cp backend/.env.example backend/.env`

| Variable | Scope | Description | Default / Example |
|---|---|---|---|
| `DATABASE_URL` | Backend | PostgreSQL connection URL (Supabase session/direct pooler recommended in prod) | `sqlite:///./hiringwala.db` |
| `SECRET_KEY` | Backend | HS256 JWT signing key (`secrets.token_hex(32)` — production rejects weak defaults) | Required (`>= 32` chars) |
| `APP_ENV` | Backend | Environment mode (`development`, `test`, `production`) | `development` |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | Backend | Short-lived access token lifetime (minutes) | `60` |
| `REFRESH_TOKEN_EXPIRE_DAYS` | Backend | Rotating refresh token lifetime (days) | `7` |
| `AUTH_STRICT_REVOCATION` | Backend | Fail-closed (`503`) if Redis revocation lookup fails in strict/prod mode | `true` |
| `TRUSTED_PROXIES` | Backend | Trusted reverse proxy IPs/CIDRs (production rejects `testclient` and CIDRs broader than `/24`) | `127.0.0.1,::1` |
| `REDIS_URL` | Backend | Redis connection URL (cache, revocation, rate limits, tickets, WS Pub/Sub) | `redis://localhost:6379/0` |
| `REDIS_PASSWORD` | Backend / Compose | Redis authentication password (`REDIS_PASSWORD` required by Compose) | Required in Compose |
| `REDIS_ENABLED` | Backend | Enable/disable Redis integration | `true` |
| `SUPABASE_URL` | Backend | Supabase project URL for private storage | Optional |
| `SUPABASE_SERVICE_ROLE_KEY` | Backend | Supabase service role key for server-side private storage operations | Optional |
| `SUPABASE_RESUMES_BUCKET` | Backend | Private storage bucket name for resumes | `resumes` |
| `SUPABASE_AVATARS_BUCKET` | Backend | Private storage bucket name for candidate avatars | `avatars` |
| `SUPABASE_ORG_LOGOS_BUCKET` | Backend | Private storage bucket name for organization logos | `organization-logos` |
| `LLM_PROVIDER` | Backend | Extraction provider (`heuristic`, `mock`, `gemini`) | `heuristic` |
| `LLM_MODEL` | Backend | Model name for LLM resume/job extraction | `gemini-2.5-flash` |
| `GEMINI_API_KEY` | Backend | Google Gemini API key for LLM parsing and embeddings | Optional |
| `EMBEDDING_MODEL` / `EMBEDDING_DIMENSIONS` | Backend | Dense vector embedding model and dimension (`pgvector`) | `gemini-embedding-2` / `768` |
| `SEMANTIC_MATCHING_ENABLED` / `SEMANTIC_MATCHING_SHADOW_MODE` | Backend | Controls active vs. shadow embedding evaluation in scoring | `false` / `true` |
| `SENTRY_DSN` / `LOG_FORMAT` | Backend | Optional Sentry DSN (scrubbed `before_send`) and `text` / `json` logs | Empty / `text` |
| `VITE_API_URL` | Frontend | Target backend base origin (`normalizeApiBase` appends `/api/...` cleanly) | `http://localhost:5000` |
| `VITE_SENTRY_DSN` / `VITE_APP_ENV` | Frontend | Optional frontend Sentry DSN and runtime environment label | Empty / `development` |

---

## Automated Tests & CI

GitHub Actions (`.github/workflows/ci.yml`) runs three jobs on pushes and pull requests to `main`:

1. **Backend**: Python 3.11 setup + `tesseract-ocr` / `poppler-utils` / `libpq-dev`, syntax & app import check, and `pytest tests_py tests/test_dense_ranking.py -v --tb=short` (currently `429` collected tests).
2. **Frontend**: Node.js 20 setup, `npm ci`, `npm run lint` (`oxlint src`), `npm test` (`node --test tests/**/*.test.js`, `135` tests across `11` suites), and `npm run build` (`vite build`).
3. **Docker Compose Validation**: `docker compose config --quiet`.

### Local Verification Commands
```bash
# Backend pytest suite (from backend/)
cd backend
python -m pytest tests_py tests/test_dense_ranking.py -q --tb=short

# Frontend tests, linter, and build (from repo root)
npm test
npm run lint
npm run build
```

---

## Documentation Index

- [ARCHITECTURE.md](ARCHITECTURE.md) — System architecture overview, real-time & transaction model, scoring, and security baseline.
- [docs/STATUS.md](docs/STATUS.md) — Live verified implementation, testing, CI/lint, and known-issues status.
- [docs/FEATURES.md](docs/FEATURES.md) — Implemented product features across Candidate and HR portals.
- [docs/ROLE_PERMISSIONS.md](docs/ROLE_PERMISSIONS.md) — Evidence-based RBAC and multi-tenant permissions matrix.
- [docs/AI_CONSENT_AND_DATA_PRIVACY.md](docs/AI_CONSENT_AND_DATA_PRIVACY.md) — Third-party AI (`v2.1` Gemini) consent, data export, erasure, and storage privacy controls.
- [docs/BACKGROUND_WORKERS.md](docs/BACKGROUND_WORKERS.md) — `deletion_worker` and `embedding_worker` leases, retries, and container isolation.
- [docs/DATABASE_OPERATIONS.md](docs/DATABASE_OPERATIONS.md) — PostgreSQL/SQLite engines, pooling, `pgvector`, Alembic workflow, and test DB setup.
- [backend/README.md](backend/README.md) — Backend architecture, local setup, Redis integration, scripts, and monitoring links.
- [docs/redis-caching-guide.md](docs/redis-caching-guide.md) — Redis cache-aside keys, invalidation matrix, Pub/Sub fan-out, tickets, and fallback behavior.
- [docs/monitoring-guide.md](docs/monitoring-guide.md) — Health probes (`/health`, `/health/live`, `/health/ready`), Sentry PII scrubbing, and request ID logging.
- [docs/tls-renewal.md](docs/tls-renewal.md) — Production TLS termination on `hiringwala_web` and Certbot renewal lifecycle (`SEC-F04`).
- [docs/project-audit/README.md](docs/project-audit/README.md) — Detailed subsystem reference and technical documentation (`01`–`12`).

---

## Project Structure

```text
HiringWala/
├── .github/workflows/ci.yml        # GitHub Actions CI pipeline
├── ARCHITECTURE.md                 # Architecture specification
├── docker-compose.yml              # Local multi-service Compose stack
├── docker-compose.prod.yml         # Hardened production Compose stack
├── nginx.conf / nginx.ssl.conf.template
├── docs/                           # Operational guides & project audit reference
├── backend/
│   ├── app/
│   │   ├── api/                    # 15 FastAPI routers (auth, jobs, candidate, recruiter, applications, analysis, rankings, interviews, offers, notifications, resumes, invitations, organizations, ws, health)
│   │   ├── core/                   # config, database, redis, security (PyJWT + Argon2id), tickets, rate_limit, logging_config, sentry
│   │   ├── db/models/              # SQLAlchemy 2.0 ORM models (25 tables across 16 modules)
│   │   ├── schemas/                # Pydantic v2 schemas
│   │   └── services/               # audit, notifications, realtime (Redis Pub/Sub), parsing, llm, profile, scoring, screening, embedding*, semantic_matching, consent, storage (+ deletion_worker)
│   ├── alembic/                    # 16 Alembic revisions (0001..0016)
│   ├── scripts/                    # 12 CLI helpers (migrate, setup_pg, create_admin, run_deletion_worker, run_embedding_worker, verify_production_readiness, ...)
│   ├── tests_py/ & tests/          # Backend pytest suite (429 collected tests)
│   ├── Dockerfile & requirements.txt
│   └── run.py & seed_data.py
├── src/                            # React 19 SPA Frontend
│   ├── components/                 # UI primitives (Avatar, CompanyLogo), layouts, auth guards, branding/avatar crop modals, notification popover, transparency/ranking components
│   ├── config/                     # apiFetch + token refresh (`hw:auth-expired`), Firebase/Sentry helpers
│   ├── context/                    # AuthContext, DataContext, WebSocketContext
│   ├── pages/                      # Public/auth, candidate portal, and HR portal pages
│   └── utils/                      # websocketClient, websocketUrl, ranking, profileCompleteness, candidateDetails, avatar/logo crop & cache helpers
├── tests/                          # 11 Node test suites (135 test cases)
├── package.json
└── vite.config.js
```

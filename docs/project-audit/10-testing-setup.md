# HiringWala — Setup, Deployment & Testing Guide

## 1. Local Development Prerequisites

- **Python**: `3.11+`
- **Node.js**: `20.x LTS` with `npm`
- **Database**: SQLite (default zero-config local dev) or PostgreSQL 15+ / Supabase PostgreSQL with `pgvector`
- **Redis**: Redis 7+ (recommended for full caching, revocation, tickets, and WebSocket Pub/Sub parity)
- **Optional OCR Tools**: `tesseract-ocr` and `poppler-utils` (for scanned image PDFs)

---

## 2. Environment Configuration

Copy the tracked templates:
```bash
cp .env.example .env
cp backend/.env.example backend/.env
```

### Key Backend Variables (`backend/.env`)
```ini
APP_ENV=development                  # development | test | production
PORT=5000
SECRET_KEY=<32+ hex chars>           # python -c "import secrets; print(secrets.token_hex(32))"
ACCESS_TOKEN_EXPIRE_MINUTES=60
REFRESH_TOKEN_EXPIRE_DAYS=7
AUTH_STRICT_REVOCATION=true

DATABASE_URL=sqlite:///./hiringwala.db
CORS_ORIGINS=http://localhost:5173,http://localhost:3000,http://127.0.0.1:5173,http://localhost:5000
TRUSTED_PROXIES=127.0.0.1,::1        # In prod, pin to Nginx IP (e.g. <NGINX_PROXY_IP>)

REDIS_URL=redis://localhost:6379/0
REDIS_ENABLED=true

LLM_PROVIDER=heuristic               # heuristic | mock | gemini (other external providers rejected)
LLM_MODEL=gemini-2.5-flash
EMBEDDING_MODEL=gemini-embedding-2
EMBEDDING_DIMENSIONS=768
SEMANTIC_MATCHING_ENABLED=false
# Optional Supabase Private Storage buckets (defaults below):
SUPABASE_RESUMES_BUCKET=resumes
SUPABASE_AVATARS_BUCKET=avatars
SUPABASE_ORG_LOGOS_BUCKET=organization-logos
```

### Root `.env` (Frontend & Docker Compose)
```ini
VITE_API_URL=http://localhost:5000
VITE_APP_ENV=development
VITE_SENTRY_DSN=

# Required when starting root docker-compose.yml:
SECRET_KEY=<32+ hex chars>
REDIS_PASSWORD=<strong-redis-password>
```

---

## 3. Running Locally

### Option A: Docker Compose (`docker-compose.yml`)
Orchestrates `backend`, `deletion_worker`, `embedding_worker`, `frontend` (Nginx on ports `5173:80` and `80:80`), and `redis` (configured via masked temp config file rather than CLI password flags):
```bash
docker compose up --build -d
docker compose ps
```

Production deployments use `docker-compose.prod.yml` (`proxy_net`, `internal_net`, `worker_net`, read-only `/etc/letsencrypt` & `/var/www/certbot`, hardened Redis secret file creation, `deletion_worker` with `cap_drop: [ALL]`).

### Option B: Manual Backend + Frontend Processes
```bash
# Terminal 1 — Backend
cd backend
python -m venv .venv
# Windows: .venv\Scripts\Activate.ps1 | Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
alembic upgrade head
python run.py

# Terminal 2 — Storage Deletion Worker (optional locally)
cd backend
python scripts/run_deletion_worker.py --interval 15

# Terminal 3 — Embedding Worker (optional locally)
cd backend
python scripts/run_embedding_worker.py --interval 15

# Terminal 4 — Frontend
npm install
npm run dev
```

*(Note: `python seed_data.py` populates local dev sample data and explicitly raises `RuntimeError` if executed under `APP_ENV=production`.)*

---

## 4. Automated Test Suites & Quality Checks

```text
Automated Verification Footprint
├── Backend (`backend/tests_py/` + `backend/tests/test_dense_ranking.py`) -> 429 collected tests (`pytest`)
│   ├── Auth, Consent & Security: test_auth_and_security.py, test_auth_remediation.py,
│   │   test_refresh_token_and_argon2.py, test_phase1_security_hardening.py,
│   │   test_phase3_auth_and_rbac.py, test_demo_login_and_access_controls.py, test_audit_security_fixes.py,
│   │   test_b6_consent_hardening.py, test_b6_2_gemini_only_scope.py, test_b6_3_embedding_worker_reliability.py
│   ├── Live PostgreSQL Concurrency (`HIRINGWALA_TEST_POSTGRES_URL`, skips on SQLite if unset):
│   │   test_b6_2_3_account_deletion_upload_race.py, test_b6_3_1_worker_and_job_lifecycle.py,
│   │   test_b6_3_2_retry_leases_and_isolation.py, test_phase3_step2_2_postgres_avatar_concurrency.py
│   ├── Avatars, Logos & Private Storage Hardening: test_avatar_foundation.py,
│   │   test_phase2_avatar_storage.py, test_phase2_2_1_avatar_deletion_path_security.py,
│   │   test_organization_logo_foundation.py, test_phase3_step2_avatar_apis.py,
│   │   test_phase3_step4_4_org_logo_apis.py, test_production_resume_fail_closed.py,
│   │   test_deletion_worker_security.py
│   ├── Phase 2 Reliability, Caching & Realtime: test_phase2_reliability.py,
│   │   test_phase7_realtime_and_notifications.py, test_phase2_concurrency_and_multitenancy.py,
│   │   test_phase1_redis_caching.py, test_monitoring_and_health.py,
│   │   test_phase3_infrastructure.py, test_pre_deployment_fixes.py
│   └── Domain, Scoring & Embeddings: test_dense_ranking.py, test_profile_85_eligibility.py,
│       test_mandatory_resume_and_profile_completion.py, test_scoring_and_eligibility.py,
│       test_rankings_workflow.py, test_phase4_organizations_and_onboarding.py,
│       test_phase5_recruitment_workflows.py, test_phase6_storage_and_ai_screening.py,
│       test_recruiter_candidate_details.py, test_embedding_models.py, test_embedding_service.py,
│       test_embedding_pipeline.py, test_semantic_matching.py, test_semantic_matching_e2e.py,
│       test_scoring_and_semantic_api.py, test_api_endpoints.py, test_phase8_security_and_production_readiness.py
└── Frontend & Compose Tests (`tests/`) -> 135 tests across 11 files (`node --test`)
    ├── ranking.test.js, profile_completeness.test.js, salary_formatting.test.js
    ├── candidate_more_section.test.js, recruiter_routes_consolidation.test.js
    ├── candidate_avatar_ui.test.js, hr_company_branding_ui.test.js, candidate_org_logo_ui.test.js
    ├── no_demo_login.test.js, websocket_ticket_auth.test.js
    └── phase3_infrastructure_hardening.test.js
```

### Verification Commands
```bash
# Backend full suite (429 collected tests)
cd backend
python -m pytest tests_py tests/test_dense_ranking.py -q --tb=short

# Focused Phase 2 transaction, WS session & Redis Pub/Sub tests
python -m pytest tests_py/test_phase2_reliability.py -v

# Frontend lint, Node test suite, and Vite production build
npm run lint
npm test
npm run build
```

---

## 5. Common Troubleshooting

| Symptom | Root Cause | Resolution |
|---|---|---|
| Startup error: weak `SECRET_KEY` or invalid `TRUSTED_PROXIES` | Running `APP_ENV=production` with dev defaults or CIDR broader than `/24` / `'testclient'` | Set a strong random `SECRET_KEY` and pin `TRUSTED_PROXIES=<NGINX_PROXY_IP>` (or narrow `/24`–`/32` proxy subnet matching `docker-compose.prod.yml`) |
| HTTP `503` on protected endpoints or `/api/ws/ticket` | `AUTH_STRICT_REVOCATION=true` or production `TicketService` cannot reach Redis | Verify `redis` container health and matching `REDIS_PASSWORD` / `REDIS_URL` |
| `HTTP 422: PROFILE_INCOMPLETE` on apply | Candidate profile missing one of 7 mandatory items or `< 85%` | Complete mandatory fields via `/candidate/profile` before applying |
| `postgresql+psycopg` SSL failure | Managed PostgreSQL pooler requires SSL | Ensure `?sslmode=require` is present in `DATABASE_URL` |

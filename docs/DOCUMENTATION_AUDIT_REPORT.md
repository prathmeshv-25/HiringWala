# HiringWala — Complete Documentation Audit & Improvement Plan

**Audit Date:** 2026-12-15  
**Audited Branch / HEAD:** `feat/phase3-avatars-logos-storage-hardening` (`d5dcef8`, read-only audit; zero existing project files modified)  
**Scope:** All **23** repository Markdown files (`README.md`, root reports, `backend/`, `docs/`, and `docs/project-audit/`), excluding third-party dependencies in `backend/.venv/`, `node_modules/`, and generated cache files.

---

## 1. Executive Summary

- **Files Reviewed:** `23` Markdown files across root (`5`), `backend/` (`2`), `docs/` (`3`), and `docs/project-audit/` (`13`).
- **Overall Documentation Quality Rating:** **Fair — Needs Synchronization (`6.5 / 10`)**.  
  The core `docs/` operational guides and `docs/project-audit/` subsystem reference written through Phase 2 (Migration `0010`) are well organized, mutually linked (`0` broken relative Markdown links across all `23` files), and accurately capture core auth, scoring, caching, and WebSocket patterns. However, rapid delivery across **Track B6** (AI consent hardening, Gemini-only LLM policy, embedding worker leases) and **Phase 3** (Candidate Avatars, Organization Logos + Crop/Zoom, Storage Fail-Closed & Compose Hardening) left major counts, schemas, API tables, and frontend inventories behind the actual codebase, while obsolete/unrelated root reports remain tracked in Git.
- **Key Findings Summary:**
  - **14 verified technical discrepancy groups** between documentation and actual code/config (migration counts `16` vs `10`/`13`, FastAPI router count `15` vs `14`, test counts `429` backend / `135` Node vs `245`/`325` / `80`, banned AI providers still documented, incorrect multi-org tenant fallback description, and omitted Avatar/Logo/Consent APIs & migrations).
  - **5 security & sensitive-disclosure findings** (`0` Critical/High live credentials exposed in `.md` files; `2` Medium misleading/insecure config docs; `2` Low infrastructure host/IP disclosures; `1` Informational workstation path exposure).
  - **3 obsolete or misplaced root documents**: `project_summary_report.md` belongs to an unrelated `EventHub` project; `new_project_report.md` describes pre-Phase-0 defects long since resolved; `HIRINGWALA_PROJECT_STATUS.md` is an untracked point-in-time snapshot whose blocker list is already stale.
- **Top 5 Priority Recommendations:**
  1. **Remove misplaced/obsolete root reports** (`project_summary_report.md` immediately; `new_project_report.md` from active root docs) and strip internal hostnames/static container IPs from `HIRINGWALA_PROJECT_STATUS.md` and `docs/project-audit/`.
  2. **Correct high-impact technical & security inaccuracies** first: update multi-org fail-closed resolution (`docs/project-audit/05-auth-security.md`), Gemini-only LLM policy (`06-resume-pipeline.md`, `10-testing-setup.md`), and deprecate/remove references to `backend/docker-compose.yml` (`backend/README.md`).
  3. **Synchronize codebase inventories to verified reality**: `16` Alembic migrations (`0001`–`0016`), `15` unique FastAPI routers (`17` `include_router` mounts), `429` backend tests (`pytest`), and `135` Node tests across `11` suites (`node --test`).
  4. **Document undocumented Track B6 & Phase 3 subsystems**: Candidate Avatar APIs/UI, Organization Logo & Crop/Zoom branding APIs/UI, GDPR Consent `v2.1` / Export / Erasure lifecycle (including known missing frontend consent UI), and background workers (`deletion_worker`, `embedding_worker`).
  5. **Consolidate status & audit docs into an evergreen tree** so point-in-time status snapshots live in `docs/STATUS.md` (or `docs/archive/`) rather than duplicating `docs/project-audit/12-implementation-status.md`.

---

## 2. File-by-File Audit

| # | File | Current Purpose | Accuracy | Issues Found | Recommended Action |
|---|---|---|---|---|---|
| 1 | [README.md](../README.md) | Repository landing page, quickstart, env table, CI overview, project tree | Partial | Lists `10` migrations, `14` routers, `245` backend tests, `80` Node tests across `8` files; omits `organizations` router, `embedding_worker`, Avatar/Logo buckets & docs | **UPDATE** |
| 2 | [ARCHITECTURE.md](../ARCHITECTURE.md) | High-level system architecture, data flows, scoring, storage & security baseline | Partial | Lists `10` Alembic revisions (`0001`–`0010`) and omits Avatar/Logo/Consent & `embedding_worker` additions | **UPDATE** |
| 3 | `HIRINGWALA_PROJECT_STATUS.md` *(moved to [STATUS.md](./STATUS.md))* | Point-in-time untracked status report (`2026-12-12`) covering Track B6 & blockers | Stale | Claims `13` migrations, `14` routers, `325`/`80` tests, `177` lint warnings, uncommitted B6 changes, failing Redis CLI & `phase3_infrastructure_hardening.test.js` Tests 5 & 7 (all resolved); discloses Supabase pooler host & `172.28.0.10` | **MOVE** (to `docs/STATUS.md` after sync + sanitize) or **MERGE** into #23 |
| 4 | `new_project_report.md` *(removed)* | Raw copied AI prompt + pre-Phase-0 diagnosis claiming hybrid broken architecture | Obsolete | Claims no Python interpreter, dual Node+FastAPI backends, Firebase auth conflict, `localStorage` mocks, missing `psycopg` in `requirements.txt`; leaks local path `D:\Projects\...` | **REMOVE** |
| 5 | `project_summary_report.md` *(removed)* | Full project summary for **EventHub** (`d:\event-hub`) | Invalid / Wrong Repo | Completely unrelated project (EventHub college event system, Vite 5, Supabase Auth); leaks `d:\event-hub` path | **REMOVE** |
| 6 | [backend/README.md](../backend/README.md) | Backend architecture, local setup, `backend/scripts/`, pytest suites & monitoring | Partial | Still references `backend/docker-compose.yml` (`L65`), `245` backend tests (`L95`), `10` migrations (`L8`), and omits `4` of `12` scripts in `backend/scripts/` (`run_embedding_worker.py`, `inspect_resumes.py`, `test_migration_lifecycle.py`, `test_pg_direct.py`) | **UPDATE** |
| 7 | [backend/archive/legacy_express_backend/DEPRECATED.md](../backend/archive/legacy_express_backend/DEPRECATED.md) | Deprecation notice for archived Node/Express/MySQL backend | Accurate | Concise, accurate, prevents accidental usage of legacy `backend/src/` code | **KEEP** |
| 8 | [docs/monitoring-guide.md](../docs/monitoring-guide.md) | Health probes, Sentry PII scrubbing, structured `X-Request-ID` logging & alerts | Mostly Accurate | Still references `245` tests (`L139`) and omits monitoring notes for `deletion_worker` & `embedding_worker` heartbeats/logs | **UPDATE** |
| 9 | [docs/redis-caching-guide.md](../docs/redis-caching-guide.md) | Redis cache keys, invalidation matrix, Pub/Sub fan-out, tickets & fail-closed policies | Partial | Omits `Active`-only cache guard on `GET /api/jobs/{job_id}` (`L39`) and misses org/job cache invalidation from company logo upload/delete (`L66-73`); omits worker Redis behavior | **UPDATE** |
| 10 | [docs/tls-renewal.md](../docs/tls-renewal.md) | Nginx TLS termination (`hiringwala_web`) and Certbot renewal lifecycle (`SEC-F04`) | Accurate | Aligns cleanly with `docker-compose.prod.yml`, `nginx.ssl.conf.template`, and `scripts/certbot-reload-hook.sh` | **KEEP** |
| 11 | [docs/project-audit/README.md](../docs/project-audit/README.md) | Index for subsystem reference documents `01`–`12` | Partial | Lists `10` migrations, `14` routers, `245` backend tests, `80` Node tests; dated `2026-12-04` | **UPDATE** (or **MOVE** under `docs/`) |
| 12 | [docs/project-audit/01-executive-summary.md](../docs/project-audit/01-executive-summary.md) | Project overview, feature summary & tech stack matrix | Partial | Same stale counts (`10` revisions, `245`/`80` tests) and omits Avatar, Org Logo, Consent `v2.1` features | **UPDATE** |
| 13 | [docs/project-audit/02-architecture.md](../docs/project-audit/02-architecture.md) | 3-tier system flow, repo tree, Redis/WS topology & transaction discipline | Partial | Repo tree & diagrams list `14` routers, `10` migrations, `245`/`80` tests, missing `organizations.py`, `embedding_worker`, avatar/logo modals & utils | **UPDATE** |
| 14 | [docs/project-audit/03-database-models.md](../docs/project-audit/03-database-models.md) | All SQLAlchemy tables, columns, indexes & Alembic migration history | Outdated | Covers only `0001`–`0010`; omits migrations `0011`–`0016` (consent hardening/provider scope, worker leases, user avatar metadata, `storage_deletion_jobs.resource_type`, organization logo metadata) | **UPDATE** |
| 15 | [docs/project-audit/04-api-reference.md](../docs/project-audit/04-api-reference.md) | REST endpoint reference and WebSocket frame protocol | Outdated | Omits `organizations` router (`/api/organizations/{org_id}/logo`), candidate `/avatar*`, consent withdrawal/delete routes, HR `/candidates/{id}/avatar*`, and `/company/logo` | **UPDATE** |
| 16 | [docs/project-audit/05-auth-security.md](../docs/project-audit/05-auth-security.md) | Auth tokens, Argon2id, revocation, tickets, RBAC & tenant isolation | Has Critical Inaccuracy | `L52` incorrectly states `get_current_recruiter_membership` supports `"default membership fallback"` (code fails closed `400` on multi-org); `L60` embeds literal `172.28.0.10` | **UPDATE** |
| 17 | [docs/project-audit/06-resume-pipeline.md](../docs/project-audit/06-resume-pipeline.md) | Resume parsing, OCR, LLM extraction, embeddings & durable deletion | Outdated | `L60` lists `openai`, `anthropic`, `groq` (now rejected by `config.py`); misses B6 consent `v2.1` fail-closed gate & `APP_ENV=production` resume fail-closed storage | **UPDATE** |
| 18 | [docs/project-audit/07-scoring-ranking.md](../docs/project-audit/07-scoring-ranking.md) | 3-layer scoring, `pgvector` semantic matching & dense ranking math | Accurate (Minor Drift) | Core scoring/ranking formulas match `test_dense_ranking.py`; add note on B6.2 consent/Gemini-only scope for semantic embeddings | **UPDATE** |
| 19 | [docs/project-audit/08-profile-eligibility.md](../docs/project-audit/08-profile-eligibility.md) | Dual-condition `85%` + `15%` completion engine & prefill rules | Accurate | Matches frontend `profileCompleteness.js` & tests; note that optional profile photo (Phase 3) intentionally does not alter `85%` completeness weights | **KEEP** (optional note) |
| 20 | [docs/project-audit/09-frontend-pages.md](../docs/project-audit/09-frontend-pages.md) | React SPA tree, auth/WS lifecycle & Candidate/HR page inventory | Partial | Lists `80` tests across `8` files; misses `10` Avatar/Logo/Crop/Branding components & utils; omits known `CandidateApplications.jsx` unauthenticated `View PDF` bug | **UPDATE** |
| 21 | [docs/project-audit/10-testing-setup.md](../docs/project-audit/10-testing-setup.md) | Local/Docker setup, `.env` guide, test commands & troubleshooting | Outdated | `L37` lists `openai | anthropic | groq`; `L96,111` list `245`/`80` tests; `L32,139` embed `172.28.0.10`; omits `SUPABASE_AVATARS_BUCKET`, `SUPABASE_ORG_LOGOS_BUCKET`, and `HIRINGWALA_TEST_POSTGRES_URL` | **UPDATE** |
| 22 | [docs/project-audit/11-viva-prep.md](../docs/project-audit/11-viva-prep.md) | Technical Q&A defense summary | Partial | `L27` exposes internal `172.28.0.10` IP; Q&A omits Phase 3 Avatar/Org Logo & Track B6 consent architecture | **UPDATE** (or **MERGE** into architectural FAQ) |
| 23 | [docs/project-audit/12-implementation-status.md](../docs/project-audit/12-implementation-status.md) | Verified feature matrix & open operational notes | Stale | `L31` lists `245`/`8` suites; `L37` lists already-fixed `docker-compose.yml` `--requirepass` / `tests/phase3_infrastructure_hardening.test.js:122` issue as open; omits B6 & Phase 3 features | **UPDATE** |

---

## 3. Technical Verification (Verified Discrepancies)

All codebase checks below were executed directly during this audit:
- `node --test tests/*.test.js` -> **135 passed, 0 failed, 0 skipped** across **11** test files (`exit 0`).
- `cd backend && .\.venv\Scripts\python.exe -m pytest tests_py tests/test_dense_ranking.py --collect-only -q` -> **429 tests collected** (`exit 0`).
- `npm run lint` (`oxlint src`) -> **Failed (`exit 1`: 1 error, 172 warnings)** across `94` files; blocking `react-hooks/rules-of-hooks` error at `src/components/layout/Header.jsx:19`.
- `docker compose config` / `docker compose config -q` inside this sandbox -> `docker: unknown command: docker compose` (`exit 1`) / `unknown shorthand flag: 'q'` (`COMPOSE_Q_EXIT=125`) because the Compose CLI plugin is unavailable inside the sandboxed Windows environment. (**CI behavior outside sandbox remains `UNVERIFIED` locally**, though `.github/workflows/ci.yml:96` executes `docker compose config --quiet` on Ubuntu.)

### Concrete Discrepancies

1. **Alembic Migration Count & Revision History Incomplete (`16` vs `10` / `13`)**
   - **Documents:** `README.md:27,207`, `ARCHITECTURE.md:17,40`, `backend/README.md:8`, `docs/project-audit/README.md:11`, `01-executive-summary.md:65`, `02-architecture.md:36,91`, `03-database-models.md:5,103-114` (`10` migrations, `0001`–`0010`); `HIRINGWALA_PROJECT_STATUS.md:19,98-103` (`13` revisions, `0001`–`0013`).
   - **Verified Reality:** `backend/alembic/versions/` contains **16** migrations through head `a7b8c9d0e1f2_0016_organization_logo_storage_metadata.py`, including:
     - `0011` (`b2c3d4e5f6a7`): consent hardening
     - `0012` (`c3d4e5f6a7b8`): Gemini-only provider scope
     - `0013` (`d4e5f6a7b8c9`): worker leases and retry accounting
     - `0014` (`e5f6a7b8c9d0`): user avatar storage metadata (`User`)
     - `0015` (`f6a7b8c9d0e1`): `storage_deletion_jobs.resource_type`
     - `0016` (`a7b8c9d0e1f2`): organization logo storage metadata (`Organization`)
   - **Correction:** Update all architecture, database, and onboarding docs to state **16 Alembic migrations (`0001`–`0016`)** and document all columns added in `0011`–`0016` inside `03-database-models.md`.

2. **FastAPI Router Count (`15` unique routers vs `14`) & Undocumented Endpoints**
   - **Documents:** `README.md:202`, `HIRINGWALA_PROJECT_STATUS.md:18`, `docs/project-audit/README.md:12`, `02-architecture.md:27,72-74`, `04-api-reference.md`.
   - **Verified Reality:** `backend/app/main.py:295-311` makes `17` `app.include_router(...)` calls mounting **15 unique routers** (`organizations` added at `L309`; `health` and `ws` mounted at both `/api` and root). `04-api-reference.md` omits:
     - `POST/PUT/DELETE /api/candidate/avatar`, `GET /api/candidate/avatar-url`, `GET /api/candidate/avatar` (`candidate.py:1870-2114`)
     - `GET/POST /api/candidate/consent` (only `POST` listed), `POST /api/candidate/consent/withdraw`, `DELETE /api/candidate/consent/{consent_type}` (`candidate.py:2182-2260`)
     - `GET /api/recruiter/candidates/{candidate_id}/avatar-url`, `GET /api/recruiter/candidates/{candidate_id}/avatar` (`recruiter.py:1181-1221`)
     - `POST/DELETE /api/recruiter/company/logo` (`recruiter.py:1338-1462`)
     - `GET /api/organizations/{org_id}/logo` (`organizations.py:36`)
   - **Correction:** Update router counts to `15` unique routers (`organizations` included) and add all Avatar, Logo, and Consent endpoints (with rate limits and cache headers) to `04-api-reference.md`.

3. **Multi-Organization HR Tenancy Precedence Incorrectly Documented (`05-auth-security.md:52`)**
   - **Document:** `docs/project-audit/05-auth-security.md:52` states `get_current_recruiter_membership` resolves org context via *"X-Organization-Id, JWT org_id, or default membership fallback"*.
   - **Verified Reality:** `backend/app/core/security.py:700-735` explicitly documents and enforces **fail-closed (`HTTP 400`)** behavior when a multi-organization user omits both `X-Organization-Id`/`organization_id` and JWT `org_id`. Auto-resolution (`len(memberships) == 1`) applies *only* when the user belongs to a single organization—there is **no arbitrary default membership fallback**.
   - **Correction:** Rewrite `05-auth-security.md:52` to document the 3-step deterministic resolution and strict `400` fail-closed rule for multi-org users.

4. **Banned External AI Providers Still Listed (`openai`, `anthropic`, `groq`)**
   - **Documents:** `docs/project-audit/06-resume-pipeline.md:60` (`gemini`, `openai`, `anthropic`, `groq`, or `heuristic`) and `10-testing-setup.md:37` (`LLM_PROVIDER=heuristic # heuristic | mock | gemini | openai | anthropic | groq`).
   - **Verified Reality:** `backend/app/core/config.py:166-178` enforces `validate_llm_provider`, raising `ValueError("Unsupported LLM_PROVIDER ...")` for anything outside `{"heuristic", "mock", "gemini"}`.
   - **Correction:** Remove `openai`, `anthropic`, and `groq` from both docs and note the intentional Gemini-only external provider policy (consistent with `backend/.env.example:46`).

5. **Outdated Backend & Frontend/Infra Test Counts (`429` & `135` vs `245`/`325` & `80`)**
   - **Documents:** `README.md:161-162,209,218`, `backend/README.md:95`, `docs/monitoring-guide.md:139`, `docs/project-audit/README.md:18`, `01-executive-summary.md:70`, `02-architecture.md:93,102`, `10-testing-setup.md:96,111`, `12-implementation-status.md:31` (`245` pytest, `80` Node tests across `8` files); `HIRINGWALA_PROJECT_STATUS.md:114-115` (`325` pytest, `77/80` Node).
   - **Verified Reality:** Current workspace has **`429` backend tests collected** and **`135` Node tests passing across `11` test files** (`exit 0`).
   - **Correction:** Update all test references or avoid hardcoding fast-changing counts outside a single status document; note PostgreSQL live concurrency tests require `HIRINGWALA_TEST_POSTGRES_URL`.

6. **Deprecated / Already-Fixed Compose & Redis Issues Reported as Open Bugs**
   - **Documents:** `HIRINGWALA_PROJECT_STATUS.md:75-77,115,125-126` and `docs/project-audit/12-implementation-status.md:37` report that root `docker-compose.yml` passes `--requirepass "$REDIS_PASSWORD"` on CLI and that `tests/phase3_infrastructure_hardening.test.js` Tests 5 & 7 fail.
   - **Verified Reality:** `docker-compose.yml:159-175` uses `umask 077` + `mktemp /tmp/redis.XXXXXX.conf` + `exec redis-server "$conf"`, and `node --test tests/*.test.js` passes **135 / 135** (`phase3_infrastructure_hardening.test.js` passes cleanly). Also `HIRINGWALA_PROJECT_STATUS.md:67,74,99-103` claims Track B6 is uncommitted on `main`, whereas HEAD is now `feat/phase3-avatars-logos-storage-hardening` (`d5dcef8`).
   - **Correction:** Remove this resolved item from `12-implementation-status.md` Open Notes and either update/archive or delete `HIRINGWALA_PROJECT_STATUS.md`.

7. **Pre-Phase-0 Architectural Claims in `new_project_report.md`**
   - **Document:** `new_project_report.md:1-85` states there is *"no Python interpreter"*, Firebase Auth conflicts with JWT (`L22`), `DataContext` uses `localStorage` mocks (`L25,36`), Express/MySQL competes (`L26`), and `requirements.txt` lacks `psycopg` (`L78`).
   - **Verified Reality:** `backend/.venv` works cleanly (`429` tests collected); `backend/requirements.txt` includes `psycopg[binary]`, `psycopg2-binary`, `pgvector`, `Pillow`, and `google-genai`; Express backend is archived with `DEPRECATED.md`.
   - **Correction:** Remove `new_project_report.md` from repository root.

8. **Completely Unrelated Repository Report (`project_summary_report.md`)**
   - **Document:** `project_summary_report.md:1-320` documents **EventHub** (`d:\event-hub`, Vanilla JS, Vite 5, Supabase Auth) — a different application.
   - **Correction:** Remove `project_summary_report.md` from HiringWala.

9. **Legacy `backend/docker-compose.yml` Still Referenced (`backend/README.md:65`)**
   - **Document:** `backend/README.md:65` instructs developers they can run services with `backend/docker-compose.yml`.
   - **Verified Reality:** `backend/docker-compose.yml:1-58` defines only `backend` + unauthenticated `redis` (`redis-server --appendonly yes`), lacks `deletion_worker`, `embedding_worker`, `SUPABASE_AVATARS_BUCKET`, `SUPABASE_ORG_LOGOS_BUCKET`, and `REDIS_PASSWORD`, contradicting root `docker-compose.yml`.
   - **Correction:** Remove the `backend/docker-compose.yml` recommendation from `backend/README.md` (and deprecate/remove the file in a future code cleanup).

10. **`backend/scripts/` Inventory Incomplete (`backend/README.md:82-90`)**
    - **Document:** Lists 8 scripts under `backend/scripts/`.
    - **Verified Reality:** Directory contains **12** `.py` scripts (`run_embedding_worker.py`, `inspect_resumes.py`, `test_migration_lifecycle.py`, and `test_pg_direct.py` are undocumented).
    - **Correction:** Document `run_embedding_worker.py` (especially CLI flags `--interval`, `--batch-size`) and remaining utility scripts in `backend/README.md`.

11. **Redis Cache Guard & Company Logo Cache Invalidation Omitted (`docs/redis-caching-guide.md`)**
    - **Document:** `docs/redis-caching-guide.md:39` lists `GET /api/jobs/{job_id}` caching (`jobs:detail:{job_id}`), and the invalidation table (`L66-73`) ends at team/settings updates.
    - **Verified Reality:**
      - `backend/app/api/jobs.py:153-157` intentionally caches/serves **only `Active` jobs** in `jobs:detail:{job_id}`; non-`Active` jobs bypass cache and require `_can_view_non_active_job`.
      - `backend/app/api/recruiter.py:1440-1441` calls `cache_service.invalidate_organization_caches(locked_org.id)` and `cache_service.invalidate_job_caches(org_id=locked_org.id)` post-commit on company logo upload/replace/delete.
    - **Correction:** Update `docs/redis-caching-guide.md` (`L39` and `L66-73`) with the `Active`-only job detail cache rule and logo mutation invalidation paths.

12. **Phase 3 Frontend Components & Utilities Undocumented (`README.md`, `02-architecture.md`, `09-frontend-pages.md`)**
    - **Documents:** `README.md:212-218`, `02-architecture.md:95-102`, `09-frontend-pages.md:16-49`.
    - **Verified Reality:** `src/` now includes `Avatar.jsx`, `CompanyLogo.jsx`, `CandidateAvatarModal.jsx`, `CompanyBrandingCard.jsx`, `CompanyLogoModal.jsx`, plus `avatarCrop.js`, `avatarSync.js`, `companyBranding.js`, `companyLogoCache.js`, and `logoCrop.js`.
    - **Correction:** Add these modules and their behavioral contracts (in-memory auth sync without storing signed URLs, bounded `404` logo cache, transparent crop/zoom export) to `09-frontend-pages.md` and `02-architecture.md`.

13. **Undocumented Pre-Existing UI Security/Lint Gaps That Conflict With CI / General Claims**
    - **Documents:** `docs/project-audit/09-frontend-pages.md:70`, `12-implementation-status.md:31,38` (`CI` docs imply green `npm run lint` and ticketed resume views).
    - **Verified Reality (confirmed live):**
      - `npm run lint` (`oxlint src`) currently **fails (`exit 1`: `1` error, `172` warnings)** due to `useLocation()` inside `try/catch` at `src/components/layout/Header.jsx:19`.
      - `src/pages/candidate/CandidateApplications.jsx:814-822` still renders a bare `<a href={getApiUrl(selectedApp.resume_url)} target="_blank">` for `"View PDF"` instead of authenticated `fetch()` or a `rdt_*` download ticket.
      - `src/` has **0** frontend calls referencing `/consent`, `/data-export`, or `/delete-account` (`CandidateProfile.jsx` claim in `09-frontend-pages.md:73` regarding GDPR export/erasure UI cannot be corroborated in `src/` — backend routes exist in `candidate.py:1421,1471,2182-2260`, while frontend UI appears missing).
    - **Correction:** Clearly separate **implemented backend capability** from **frontend UI coverage** in `09-frontend-pages.md` and `12-implementation-status.md` (`CandidateApplications.jsx` & `Header.jsx` documented as known open issues).

14. **`PlaceholderPage` Dead Code & Role Guard Scope (`src/App.jsx:42-52`, `ProtectedRoute.jsx`)**
    - **Observation:** `PlaceholderPage` in `src/App.jsx:42-52` is unused; `PublicOnlyRoute` in `src/App.jsx:62` treats only `role === 'hr' || role === 'recruiter'` as HR redirect targets (`hiring_manager` / `admin` omitted). Mentioned cleanly for `09-frontend-pages.md` accuracy.

---

## 4. Security Findings

> **Verification Statement:** All `23` Markdown files were scanned for JWTs, Supabase service-role/anon keys, Gemini API keys, `postgresql://` credentials, Redis passwords, and local paths. **Zero live secrets or production credentials exist in any of the 23 current `.md` files** (all `SECRET_KEY=` and `REDIS_PASSWORD=` snippets in `backend/README.md` and `10-testing-setup.md` use placeholders or `secrets.token_hex(32)` generation examples). Historical Git commits were outside the write-scope of these 23 files and remain covered by separate secret-audit remediation tracks.

| Finding ID | Severity | Affected File & Line | Type of Exposure / Issue | Remediation |
|---|---|---|---|---|
| `DOC-SEC-01` | **Low** | `HIRINGWALA_PROJECT_STATUS.md:105` | Discloses the regional Supabase PostgreSQL pooler hostname used by `backend/.env` (`aws-0-<region>.pooler.supabase.com`). | Remove the host string; reference the sanitized template format in `backend/.env.example` instead. |
| `DOC-SEC-02` | **Low** | `HIRINGWALA_PROJECT_STATUS.md:38`, `docs/project-audit/05-auth-security.md:60`, `docs/project-audit/10-testing-setup.md:32,139`, `docs/project-audit/11-viva-prep.md:27` | Hardcodes the internal production Docker static proxy IP (`172.28.0.10`) across high-level/developer docs and viva Q&A. | Keep exact subnet/IP wiring strictly inside `docker-compose.prod.yml` comments; use `<NGINX_PROXY_IP>` in Markdown documentation. |
| `DOC-SEC-03` | **Informational** | `new_project_report.md:60,64,78`, `project_summary_report.md:12` | Discloses local Windows workstation directory layout (`D:\Projects\cccccccc\HiringWala\...` and `d:\event-hub`). | Remove both obsolete/unrelated reports from the repository. |
| `DOC-SEC-04` | **Medium** | `docs/project-audit/05-auth-security.md:52` | Misstates tenant authorization as having a `"default membership fallback"`, masking the strict fail-closed `400` requirement implemented in `security.py:700-735`. | Update `05-auth-security.md:52` so developers never assume fallback to `.first()` membership. |
| `DOC-SEC-05` | **Medium** | `backend/README.md:65` | Directs developers to legacy `backend/docker-compose.yml`, which starts Redis without authentication (`--appendonly yes`), omits `SUPABASE_AVATARS_BUCKET`/`SUPABASE_ORG_LOGOS_BUCKET`, and omits both workers. | Remove `backend/docker-compose.yml` from `backend/README.md` setup instructions and point solely to root `docker-compose.yml`. |

*(Operational code note verified during doc check: `docs/project-audit/09-frontend-pages.md:70,73` implies full authenticated/GDPR UI parity, whereas `CandidateApplications.jsx:814-822` still links `/api/resumes/{id}/download` directly via `<a href>` without Bearer/ticket auth and `src/` currently lacks GDPR/Consent UI calls.)*

---

## 5. Missing Documentation (High-Value Gaps)

Only essential, currently unrepresented subsystems should be added:

1. **Candidate Avatar & Organization Branding Architecture (`docs/project-audit/` or `docs/media-storage-guide.md`)**
   - Document Migrations `0014` & `0016`, server-side image sanitization (`Pillow`), JPEG/PNG/WebP rules, `5 MB` limit, transparent logo crop/zoom UX (`logoCrop.js`, `CompanyLogoModal.jsx`, `avatarCrop.js`, `CandidateAvatarModal.jsx`), private candidate avatar signed-URL batching / authenticated proxy endpoints vs public `ETag`-backed `/api/organizations/{org_id}/logo` endpoint, and frontend `404` negative caching (`companyLogoCache.js`).
2. **AI Consent (`v2.1`) & GDPR Compliance Spec**
   - Document `Consents`, `RetentionPolicy`, `provider_scope='gemini'`, fail-closed DB-lock re-verification around external Gemini API calls (`0011`–`0013`), `POST /api/candidate/consent/withdraw` cascading embedding purge, `GET /api/candidate/data-export`, `DELETE /api/candidate/delete-account`, and current backend-ready vs missing-frontend UI status.
3. **Background Workers & Multi-Bucket Storage Runbook (`docs/workers-and-storage.md`)**
   - Document `run_deletion_worker.py` (`resource_type`: `resume` / `avatar` / `organization_logo`, owner-UUID row locks, container `worker_net` isolation) and `run_embedding_worker.py` (`claim_token` leases, retry accounting), the 3 private Supabase buckets (`SUPABASE_RESUMES_BUCKET`, `SUPABASE_AVATARS_BUCKET`, `SUPABASE_ORG_LOGOS_BUCKET`), `APP_ENV=production` fail-closed `503` storage guarantees, and staged-file cleanup.
4. **Database Migrations, PostgreSQL Concurrency Testing & Backup/Restore Runbook**
   - Document `0001`–`0016` chain, Alembic-only production rule, how to provision a disposable PG 16 + `pgvector` test DB (`HIRINGWALA_TEST_POSTGRES_URL`) so the PostgreSQL row-locking / `SKIP LOCKED` tests do not skip, and pre-deploy DB backup + `alembic upgrade head` sequencing.
5. **Role Permissions Matrix & Environment Setup Alignment**
   - Document exact RBAC boundaries across `CANDIDATE`, `RECRUITER`, `HIRING_MANAGER`, `ADMIN`, `OWNER` (e.g., `manage_organization_branding`, `view_candidates`, Platform Admin explicit `X-Organization-Id` rule) and align `backend/.env.example` / `.env.example` guidance with `docker-compose.yml`.

---

## 6. Proposed Documentation Structure

```text
HiringWala/
├── README.md                              # Concise overview, quickstart, verified CI & docs index
├── ARCHITECTURE.md                        # Evergreen system topology, security & scoring contracts
├── backend/
│   ├── README.md                          # Backend setup, worker scripts, test commands (no legacy Compose ref)
│   └── archive/legacy_express_backend/
│       └── DEPRECATED.md                  # Historical archive guard (KEEP)
└── docs/
    ├── STATUS.md                          # Single living implementation/CI/bug status (replaces root status note)
    ├── monitoring-guide.md                # Health probes, Sentry scrubbing, logs & worker health
    ├── redis-caching-guide.md             # Keys, Active-job guard, logo invalidation, Pub/Sub & revocation
    ├── tls-renewal.md                     # Production TLS & Certbot lifecycle (KEEP)
    ├── workers-and-storage.md             # NEW: deletion/embedding workers, 3 buckets & fail-closed storage
    ├── project-audit/                     # Refreshed reference specs (synced to Migration 0016 & 15 routers)
    │   ├── README.md
    │   ├── 01-executive-summary.md
    │   ├── 02-architecture.md
    │   ├── 03-database-models.md          # Updated through 0016
    │   ├── 04-api-reference.md            # Updated with Avatar, Logo, Organizations & Consent endpoints
    │   ├── 05-auth-security.md            # Fixed multi-org fail-closed wording, scrubbed literal proxy IP
    │   ├── 06-resume-pipeline.md          # Gemini-only provider, B6 consent gate & prod fail-closed upload
    │   ├── 07-scoring-ranking.md
    │   ├── 08-profile-eligibility.md
    │   ├── 09-frontend-pages.md           # Avatar/Logo UI + explicit known-gap notes
    │   ├── 10-testing-setup.md            # Gemini-only, 3 buckets, PG test container setup
    │   ├── 11-viva-prep.md                # Sanitized & updated through Phase 3
    │   └── 12-implementation-status.md    # Synced (merge open-items tracking cleanly with docs/STATUS.md)
    └── archive/                           # Optional home ONLY if historical logs must be retained
```

### Specific Structural Decisions Requested

1. **`new_project_report.md` -> REMOVE (Do not keep at root):** Contains raw prompt text, pre-Phase-0 claims now flatly false, and local workstation paths (`D:\Projects\...`). Git history preserves it if ever needed.
2. **`project_summary_report.md` -> REMOVE immediately:** Belongs to a completely unrelated `EventHub` (`d:\event-hub`) application and should not exist in HiringWala.
3. **`README.md` & `ARCHITECTURE.md` -> KEEP at root and UPDATE:** Keep `README.md` focused on onboarding/entrypoints (without fragile manual test totals) and keep `ARCHITECTURE.md` at root as the top-level architectural source of truth synced through `0016` and `15` routers.
4. **`HIRINGWALA_PROJECT_STATUS.md` -> MOVE/MERGE into `docs/STATUS.md` (and sync with `12-implementation-status.md`):** Maintaining two competing status trackers (root untracked vs `docs/project-audit/12-implementation-status.md`) caused immediate drift. Sanitize the Supabase pooler hostname (`DOC-SEC-01`) and `172.28.0.10` (`DOC-SEC-02`) before committing.
5. **`docs/project-audit/` -> KEEP & REFRESH as structured subsystem docs (not just static Phase 2 snapshots):** Re-baseline all 13 files to `0016` / `15` routers / Phase 3 + Track B6, or replace hardcoded counts with scope descriptions (`tests_py/` + `tests/test_dense_ranking.py`, `tests/*.test.js`) so future commits do not immediately stale every file header.

---

## 7. Prioritized Action Plan

1. **Priority 1 — Security & Dangerous Misconfigurations (Immediate)**
   - Delete `project_summary_report.md` and `new_project_report.md`.
   - Scrub `aws-0-<region>.pooler.supabase.com` from `HIRINGWALA_PROJECT_STATUS.md` and replace `172.28.0.10` across `HIRINGWALA_PROJECT_STATUS.md`, `05-auth-security.md`, `10-testing-setup.md`, and `11-viva-prep.md` with `<NGINX_PROXY_IP>`.
   - Fix `docs/project-audit/05-auth-security.md:52` so multi-org resolution accurately states fail-closed (`HTTP 400`) behavior instead of `"default membership fallback"`.
   - Remove the `backend/docker-compose.yml` recommendation from `backend/README.md:65`.
2. **Priority 2 — Incorrect / Misleading Technical Docs**
   - Remove `openai`, `anthropic`, and `groq` from `06-resume-pipeline.md:60` and `10-testing-setup.md:37`.
   - Mark the `docker-compose.yml` Redis CLI / `phase3_infrastructure_hardening.test.js` blocker in `12-implementation-status.md` and `HIRINGWALA_PROJECT_STATUS.md` as **resolved**, and update test counts (`429` backend / `135` Node across `11` suites) or switch to count-agnostic wording.
   - Update `docs/redis-caching-guide.md` (`Active`-only `jobs:detail` cache rule and logo upload/delete invalidation).
   - Explicitly annotate known unfixed UI items (`Header.jsx:19` `oxlint` error, `CandidateApplications.jsx:814-822` bare PDF link, missing Consent/GDPR frontend UI) in `09-frontend-pages.md` and `12-implementation-status.md`.
3. **Priority 3 — Outdated Schema, Router & Script Inventories**
   - Update `README.md`, `ARCHITECTURE.md`, `backend/README.md`, `docs/project-audit/README.md`, `01`–`04` to `16` Alembic migrations (`0001`–`0016`), `15` FastAPI routers (`organizations` added), and all `12` scripts in `backend/scripts/`.
   - Document Avatar, Organization Logo, and Consent endpoints in `04-api-reference.md`, plus Avatar/Logo UI components in `09-frontend-pages.md`.
4. **Priority 4 — Missing High-Value Operational Docs**
   - Add `docs/workers-and-storage.md` (covering `deletion_worker`, `embedding_worker`, 3 private buckets, and production fail-closed storage).
   - Add Consent `v2.1` / GDPR documentation and PostgreSQL concurrency setup (`HIRINGWALA_TEST_POSTGRES_URL`) + backup/migration sequencing.
5. **Priority 5 — Maintainability Improvements**
   - Stop repeating mutable raw test counts across `6+` Markdown files—keep live verified test metrics in `docs/STATUS.md` only and reference suites by command (`pytest tests_py tests/test_dense_ranking.py`, `npm test`, `npm run lint`).
   - Add a `Last Verified Commit` header to `docs/STATUS.md` and `docs/project-audit/README.md`.

---

## 8. Final Recommendations (Complete 23-File Action Matrix)

| Action | Count | Files |
|---|---|---|
| **KEEP** | **3** | `backend/archive/legacy_express_backend/DEPRECATED.md`, `docs/tls-renewal.md`, `docs/project-audit/08-profile-eligibility.md` |
| **UPDATE** | **17** | `README.md`, `ARCHITECTURE.md`, `backend/README.md`, `docs/monitoring-guide.md`, `docs/redis-caching-guide.md`, `docs/project-audit/README.md`, `01-executive-summary.md`, `02-architecture.md`, `03-database-models.md`, `04-api-reference.md`, `05-auth-security.md`, `06-resume-pipeline.md`, `07-scoring-ranking.md`, `09-frontend-pages.md`, `10-testing-setup.md`, `11-viva-prep.md`, `12-implementation-status.md` |
| **MERGE / MOVE** | **1** | `HIRINGWALA_PROJECT_STATUS.md` *(move & sanitize into `docs/STATUS.md`, or merge open items into `docs/project-audit/12-implementation-status.md`)* |
| **REMOVE** | **2** | `new_project_report.md`, `project_summary_report.md` |
| **Total** | **23** | **All 23 existing Markdown files accounted for; 1 new audit report added (`docs/DOCUMENTATION_AUDIT_REPORT.md`)** |

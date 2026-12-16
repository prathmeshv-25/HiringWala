# HiringWala — Central Project Status

**Audit Date:** 2026-12-15  
**Audited Branch / HEAD:** `feat/phase3-avatars-logos-storage-hardening` (`d5dcef8`)  
**Scope:** Revalidated directly against repository source code, Alembic migrations, Docker Compose configurations, CI workflows, and test/lint runs. Supersedes the prior root point-in-time `HIRINGWALA_PROJECT_STATUS.md` snapshot (`2026-12-12`).

---

## Status Legend

- `COMPLETED` — Implemented and verified in repository code/tests.
- `IN PROGRESS` — Active feature branch or ongoing hardening work.
- `PARTIALLY IMPLEMENTED` — Backend/frontend exists in part with verified gaps documented below.
- `PLANNED` — Documented roadmap or configuration enhancement not yet implemented.
- `BLOCKED` — Halted on missing dependency, environment, or failing prerequisite.
- `NEEDS VERIFICATION` — Implemented in repository config/docs, pending live remote environment verification.

---

## 1. Current Technology Stack

| Layer | Technology | Status | Notes |
|---|---|---|---|
| **Frontend Portal** | React `19.2.8`, Vite `8.2.2`, React Router `7.18.3`, Tailwind CSS `4.3.3`, Lucide, Recharts, Three.js, `@sentry/react` (`oxlint`, `node --test`) | `COMPLETED` | Single SPA serving public, candidate, and HR portals (`src/App.jsx`) |
| **Backend API** | Python (`3.11+`), FastAPI, Pydantic v2, SQLAlchemy 2.0 ORM, Uvicorn ASGI (`proxy_headers=False`) | `COMPLETED` | `15` unique routers mounted via `17` `include_router` calls (`backend/app/main.py`) |
| **Database & Vectors** | PostgreSQL (`psycopg` / `psycopg2-binary`) + `pgvector` (`Vector(768)` on PG, `JSON` variant on SQLite); SQLite fallback for local dev/CI | `COMPLETED` | `25` relational tables across `16` model modules; `16` Alembic revisions (`0001`–`0016`) |
| **Auth & Security** | PyJWT HS256 (short-lived access + rotating refresh tokens), `Argon2id` (`argon2-cffi`), Redis token revocation (`AUTH_STRICT_REVOCATION`), sliding-window `RateLimiter`, single-use `wst_*`/`rdt_*` tickets | `COMPLETED` | Fail-closed multi-org context (`HTTP 400` if ambiguous) and strict `TRUSTED_PROXIES` validation in production |
| **Caching & Real-Time** | Redis 7 (`redis.asyncio`) — cache-aside (`dashboard`, `jobs`, `organization`), `hw:ws:*` Pub/Sub, single-use tickets, rate limits | `COMPLETED` | Both `docker-compose.yml` and `docker-compose.prod.yml` use `umask 077` temporary Redis config files |
| **AI / NLP & Parsing** | `pdfplumber`, `python-docx`, `pytesseract` OCR, Gemini (`gemini-2.5-flash`) / heuristic fallback extractor, Gemini embeddings (`gemini-embedding-2`) + TF-IDF | `COMPLETED` | External AI strictly limited to `gemini` (paired with local `heuristic` and `mock` modes) |
| **Media & Private Storage** | `Pillow>=11.0.0` image sanitization + 3 private buckets (`resumes`, `avatars`, `organization-logos`) + local private fallback in dev/test | `COMPLETED` | Fails closed (`HTTP 503`) in `APP_ENV=production` if Supabase storage is unconfigured/unreachable |
| **Background Workers** | `deletion_worker` (`StorageDeletionJob`) & `embedding_worker` (`EmbeddingJob` with `claim_token` leases & `infra_retry_count`) | `COMPLETED` | Containerized with `cap_drop: [ALL]` and `no-new-privileges:true` |

---

## 2. Implemented Modules (`COMPLETED`)

| Module | Summary | Key References |
|---|---|---|
| **Authentication, Refresh Rotation & Invitations** | Email/password login (`Argon2id` + legacy rehash), rotating refresh tokens, Redis revocation, single-use org invitations (`/invite/:token`), zero demo logins | [auth.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/api/auth.py), [invitations.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/api/invitations.py), [security.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/core/security.py) |
| **Multi-Tenant Organizations & Branding** | Multi-org workspace switching, OWNER/ADMIN/RECRUITER/HIRING_MANAGER roles, company logo upload/delete (`POST/DELETE /api/recruiter/company/logo`), public `ETag`-backed `/api/organizations/{org_id}/logo`, logo crop/zoom UI | [recruiter.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/api/recruiter.py), [organizations.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/api/organizations.py), [CompanyBrandingCard.jsx](file:///d:/Projects/cccccccc/HiringWala/src/components/hr/CompanyBrandingCard.jsx), [CompanyLogoModal.jsx](file:///d:/Projects/cccccccc/HiringWala/src/components/hr/CompanyLogoModal.jsx) |
| **Candidate Profile, Resumes & Avatars** | 85% dual-condition completion gate, PDF/DOCX/OCR extraction, magic-byte checks, private `rdt_*` download tickets, candidate avatar upload/delete/crop/zoom & HR candidate avatar delivery | [candidate.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/api/candidate.py), [resumes.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/api/resumes.py), [CandidateAvatarModal.jsx](file:///d:/Projects/cccccccc/HiringWala/src/components/candidate/CandidateAvatarModal.jsx), [Avatar.jsx](file:///d:/Projects/cccccccc/HiringWala/src/components/ui/Avatar.jsx) |
| **Three-Layer Scoring, Semantic Vectors & Rankings** | Layer 1 eligibility cap (`<= 35.0`), Layer 2 `40/30/20/10` weights, Layer 3 TF-IDF + `pgvector` semantic matching (`shadow` mode default), epsilon `1e-9` dense ranking (`1, 1, 2, 3, 3, 4`), auditable overrides | [analysis.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/api/analysis.py), [rankings.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/api/rankings.py), [semantic_matching_service.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/services/semantic_matching_service.py), [ranking.js](file:///d:/Projects/cccccccc/HiringWala/src/utils/ranking.js) |
| **Interviews, Offers & Notifications** | Interview scheduling & rubrics, digital offer draft/release/respond lifecycle, persisted notifications, WebSocket `wst_*` ticket auth & Redis Pub/Sub | [interviews.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/api/interviews.py), [offers.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/api/offers.py), [notifications.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/api/notifications.py), [ws.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/api/ws.py) |
| **Track B6 AI Consent Backend** | Fail-closed `v2.1` consent (`provider_scope='gemini'`), clean read transactions before external I/O, row-lock re-verification, instant embedding purge on withdrawal | [consent_service.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/services/consent/consent_service.py), [candidate.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/api/candidate.py#L2182-L2274) |

---

## 3. Partially Implemented Modules (`PARTIALLY IMPLEMENTED`)

1. **Candidate AI Consent (`v2.1`) & Self-Service Privacy UI — `PARTIALLY IMPLEMENTED`**
   - **Verified Backend (`COMPLETED`):** `GET /api/candidate/consent`, `POST /api/candidate/consent`, `POST /api/candidate/consent/withdraw`, `DELETE /api/candidate/consent/{consent_type}`, `GET /api/candidate/data-export`, and `DELETE /api/candidate/delete-account` are all implemented in [candidate.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/api/candidate.py).
   - **Verified Gap:** Zero references exist in `src/` to `/consent`, `/data-export`, or `/delete-account`. Candidates currently lack UI controls to grant/withdraw third-party Gemini consent or trigger data export/account erasure from the Candidate Portal.
2. **Role-Specific Portal Views for `admin` & `hiring_manager` — `PARTIALLY IMPLEMENTED`**
   - **Verified Backend (`COMPLETED`):** `PlatformRole.ADMIN` (`admin`) and `OrgRole.HIRING_MANAGER` (`hiring_manager`) are enforced across FastAPI dependencies in [security.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/core/security.py).
   - **Verified Gap:** Frontend [ProtectedRoute.jsx](file:///d:/Projects/cccccccc/HiringWala/src/components/auth/ProtectedRoute.jsx#L47-L54) and `PublicOnlyRoute` in [App.jsx](file:///d:/Projects/cccccccc/HiringWala/src/App.jsx#L58-L66) only map `hr` / `recruiter` as HR portal roles, and there are no dedicated `/admin/*` UI routes.
3. **Host-Level TLS Issuance & Certbot Renewal (`SEC-F04`) — `NEEDS VERIFICATION`**
   - `nginx.ssl.conf.template`, `docker-compose.prod.yml`, `scripts/certbot-reload-hook.sh`, and [tls-renewal.md](file:///d:/Projects/cccccccc/HiringWala/docs/tls-renewal.md) are in place; live certificate issuance and `certbot renew --dry-run` must be verified on the deployment host.

---

## 4. Known Bugs, Limitations & Technical Issues

| Severity | Status | Issue & Verified Evidence | Resolution Path |
|---|---|---|---|
| **Blocking CI Error** | `BLOCKED` | `npm run lint` (`oxlint src`) fails (`exit 1`: `1` error, `172` warnings across `94` files) because [Header.jsx](file:///d:/Projects/cccccccc/HiringWala/src/components/layout/Header.jsx#L19) calls `useLocation()` inside `try/catch` (`react-hooks/rules-of-hooks`). | Refactor `Header.jsx` to use `useInRouterContext()` or a wrapper component. |
| **Auth Bug (UI)** | `IN PROGRESS` / Open Bug | [CandidateApplications.jsx](file:///d:/Projects/cccccccc/HiringWala/src/pages/candidate/CandidateApplications.jsx#L814-L822) renders `"View PDF"` as a bare `<a href={getApiUrl(selectedApp.resume_url)} target="_blank">` without `Authorization: Bearer` or a `rdt_*` download ticket (`401` on private `/api/resumes/{id}/download`). | Switch to authenticated `fetch()` or `POST /api/resumes/{id}/ticket` + `rdt_*` ticket URL. |
| **Obsolete Config** | Open Cleanup | [backend/docker-compose.yml](file:///d:/Projects/cccccccc/HiringWala/backend/docker-compose.yml) remains tracked with unauthenticated Redis and missing workers/avatar/logo bucket env vars. | Remove legacy `backend/docker-compose.yml` and rely strictly on root Compose files. |
| **Bundle Warning** | Known Limitation | Vite production JS bundle exceeds 500 kB due to eager route imports (`src/App.jsx` also retains an unused `PlaceholderPage` component at `L42-L52`). | Add route-level `React.lazy()` splitting and remove dead `PlaceholderPage`. |
| **DB Backup Automation** | `PLANNED` | No automated PostgreSQL `pg_dump` / Supabase backup verification script or cron runbook is configured in this repository; see [DATABASE_OPERATIONS.md](file:///d:/Projects/cccccccc/HiringWala/docs/DATABASE_OPERATIONS.md). | Configure scheduled off-box backups and test restore procedure before production launch. |

---

## 5. Historical Note on Previously Tracked Blockers (`COMPLETED`)

The following blockers from the earlier `2026-12-12` status snapshot are now **verified resolved**:
- **Root `docker-compose.yml` Redis CLI Password Exposure (`SEC` fix):** Replaced `--requirepass` CLI flag with `umask 077` temporary configuration file (`mktemp /tmp/redis.XXXXXX.conf`) in [docker-compose.yml](file:///d:/Projects/cccccccc/HiringWala/docker-compose.yml#L159-L175).
- **Compose Hardening Tests 5 & 7 (`tests/phase3_infrastructure_hardening.test.js`):** Updated and now passing cleanly within `npm test` (`135 / 135`).
- **Alembic `0011`–`0016` & Phase 3 Avatar / Organization Logo Implementation:** Committed on `feat/phase3-avatars-logos-storage-hardening` (`d5dcef8`).

---

## 6. Testing Status (Verified on `2026-12-15`)

| Check / Suite | Command | Result | Scope & Conditions |
|---|---|---|---|
| **Frontend & Infra Tests** | `npm test` (`node --test tests/*.test.js`) | `COMPLETED` — **135 passed, 0 failed, 0 skipped** (`11` test files) | Direct live execution on `2026-12-15`. |
| **Backend Pytest Discovery** | `cd backend && .\.venv\Scripts\python.exe -m pytest tests_py tests/test_dense_ranking.py --collect-only -q` | `COMPLETED` — **429 tests collected** (`exit 0`) | Live full suite execution with PostgreSQL (`HIRINGWALA_TEST_POSTGRES_URL`) `NEEDS VERIFICATION` after doc-only audit changes (`4` PG-only concurrency tests skip unless `HIRINGWALA_TEST_POSTGRES_URL` targets a disposable test PG instance). |
| **Frontend Linter** | `npm run lint` (`oxlint src`) | `BLOCKED` — **FAILED (`exit 1`: 1 error, 172 warnings)** | Fails on pre-existing [Header.jsx](file:///d:/Projects/cccccccc/HiringWala/src/components/layout/Header.jsx#L19) hook-in-try/catch error. |
| **Docker Compose Config** | `docker compose config` | `NEEDS VERIFICATION` | Sandbox Docker CLI lacked the `compose` subcommand (`docker: unknown command: docker compose`); validated in CI ([ci.yml](file:///d:/Projects/cccccccc/HiringWala/.github/workflows/ci.yml#L96)) on Ubuntu runners. |

---

## 7. Deployment Status (`NEEDS VERIFICATION`)

- **Local Development Stack ([docker-compose.yml](file:///d:/Projects/cccccccc/HiringWala/docker-compose.yml)):** `COMPLETED` — Includes `backend`, `deletion_worker`, `embedding_worker`, `frontend`, and hardened `redis`.
- **Production Topology ([docker-compose.prod.yml](file:///d:/Projects/cccccccc/HiringWala/docker-compose.prod.yml)):** `NEEDS VERIFICATION` — Defines `proxy_net`, `internal_net`, and `worker_net` isolation, `cap_drop: [ALL]` workers, and `TRUSTED_PROXIES` defaulting to the internal `<NGINX_PROXY_IP>` container address; requires remote target DB migration (`alembic upgrade head` through `0016`), Supabase private bucket provisioning (`resumes`, `avatars`, `organization-logos`), and TLS host setup.
- **Git Branch State:** `IN PROGRESS` — Feature branch `feat/phase3-avatars-logos-storage-hardening` awaiting PR merge and staging smoke verification.

---

## 8. Next Development Priorities

1. **`BLOCKED` CI Unblock:** Fix `Header.jsx:19` `useLocation()` hook error so `npm run lint` passes.
2. **UI Auth Fix:** Update `CandidateApplications.jsx:814-822` ("View PDF") to use `apiFetch` or single-use `rdt_*` tickets.
3. **Track B6 UI Completion:** Build Candidate Portal consent opt-in/withdrawal (`v2.1` Gemini disclosure) and GDPR export/account-deletion UI backed by existing `/api/candidate/consent*`, `/data-export`, and `/delete-account` endpoints.
4. **Live Staging Pre-Flight:** Run `alembic upgrade head` (`0001`–`0016`) on staging PostgreSQL, verify real Supabase Storage integration across all 3 private buckets, and complete [tls-renewal.md](file:///d:/Projects/cccccccc/HiringWala/docs/tls-renewal.md) host checks.
5. **Cleanup:** Remove legacy [backend/docker-compose.yml](file:///d:/Projects/cccccccc/HiringWala/backend/docker-compose.yml) and align `ProtectedRoute.jsx` roles (`admin`, `hiring_manager`) when multi-role UI is expanded.

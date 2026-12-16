# HiringWala — Implementation Status & Technical Inventory

## 1. Summary

This inventory reflects verified modules across the current repository (`backend/`, `src/`, `tests/`, `.github/workflows/ci.yml`, and Docker/Nginx configs).

---

## 2. Verified Feature Matrix

| Subsystem | Feature | Status | Primary Implementation File(s) | Notes |
|---|---|---|---|---|
| **Auth & Cryptography** | Access + rotating refresh JWT (`PyJWT`) | ✅ Implemented | `backend/app/core/security.py`, `backend/app/api/auth.py` | HS256 with `jti` claims, `POST /api/auth/refresh` rotation, no demo-login |
| | `Argon2id` password hashing | ✅ Implemented | `backend/app/core/security.py`, `backend/app/api/auth.py` | `argon2-cffi` + transparent legacy PBKDF2/SHA-256 verification & rehash |
| | Distributed Redis JWT revocation | ✅ Implemented | `backend/app/core/security.py`, `backend/app/core/redis.py` | `auth:revoked:*` keys + fail-closed `AUTH_STRICT_REVOCATION` |
| | Invitation-based HR onboarding | ✅ Implemented | `backend/app/api/invitations.py`, `src/pages/auth/AcceptInvitation.jsx` | Single-use expiring tokens; no shared default password |
| **Transactions & Audit** | Route-owned atomic DB commits | ✅ Implemented | `backend/app/api/*.py`, `audit_service.py`, `notification_service.py` | Reusable helpers flush without committing; side effects fire post-commit |
| | Secret-scrubbing & proxy-aware audit logs | ✅ Implemented | `backend/app/services/audit/audit_service.py`, `rate_limit.py` | Recursive redaction (`_SENSITIVE_DETAIL_KEYS`), `TRUSTED_PROXIES` IP lookup |
| **Multi-Tenancy & Jobs** | Org scoping, RBAC & workspace switching | ✅ Implemented | `backend/app/api/recruiter.py`, `jobs.py`, `security.py` | Persisted org/user JSONB settings (Migration `0007`) |
| | Job CRUD & safe close/delete UX | ✅ Implemented | `backend/app/api/jobs.py`, `src/pages/hr/HRJobs.jsx`, `HRCreateJob.jsx` | Typed confirmation prompts for close/delete |
| **Candidate Profile, Photos & Privacy** | 85% dual-condition eligibility engine | ✅ Implemented | `backend/app/services/profile/profile_completeness_service.py`, `src/utils/profileCompleteness.js` | Mandatory `85%` + optional `15%`; server raises `HTTP 422` (`PROFILE_INCOMPLETE`) |
| | Candidate avatars & crop/zoom UI | ✅ Implemented | `backend/app/api/candidate.py`, `avatar_image_service.py`, `src/components/candidate/CandidateAvatarModal.jsx`, `Avatar.jsx` | Private WebP (`512x512` max), Migrations `0014`–`0015`, signed URLs / proxy streaming |
| | AI consent (`v2.1`) & GDPR export/erasure APIs | ⚠️ Backend Ready (UI Pending) | `consent_service.py`, `candidate.py`, Migrations `0011`–`0013` | Fail-closed Gemini gate (`provider_scope='gemini'`); candidate frontend UI not yet built |
| **Branding & Resumes** | Company logos & crop/zoom UI | ✅ Implemented | `backend/app/api/recruiter.py`, `organizations.py`, `src/components/hr/CompanyBrandingCard.jsx`, `CompanyLogoModal.jsx`, `CompanyLogo.jsx` | Public `ETag` streaming, `OWNER`/`ADMIN` `manage_organization_branding`, Migration `0016` |
| | Magic-byte validation + PDF/DOCX/OCR extraction | ✅ Implemented | `backend/app/services/parsing/`, `backend/app/services/storage/storage_service.py` | `pdfplumber`, `python-docx`, `pytesseract` OCR, Gemini/heuristic parsing; production fails closed (`503`) |
| | Ticket-authenticated downloads & `deletion_worker` | ✅ Implemented | `backend/app/api/resumes.py`, `tickets.py`, `deletion_worker.py` | Single-use `rdt_*` tickets + `storage_deletion_jobs` (`resume` / `avatar` / `organization_logo`) |
| **Scoring, Vectors & Ranking** | 3-layer explainable scoring + dense ranking | ✅ Implemented | `backend/app/services/scoring/scorer.py`, `rankings.py`, `src/utils/ranking.js` | Epsilon $10^{-9}$, pre/post formulas, auditable overrides |
| | Section embeddings (`pgvector` + Gemini) & `embedding_worker` | ✅ Implemented | `embedding.py`, `embedding_service.py`, `embedding_pipeline.py`, `embedding_worker.py` | `Vector(768)`, content-hash Redis cache, lease-based async worker, `shadow` mode default |
| **Real-Time & Caching** | Redis cache-aside & invalidation | ✅ Implemented | `backend/app/services/cache_service.py`, `docs/redis-caching-guide.md` | Dashboard, Active-only jobs, organization details/settings, logo invalidation |
| | WebSockets + Redis Pub/Sub (`hw:ws:*`) | ✅ Implemented | `backend/app/api/ws.py`, `connection_manager.py`, `src/utils/websocketClient.js`, `src/context/WebSocketContext.jsx` | `wst_*` single-use tickets, short-lived DB sessions, bounded retries, deduplication |
| **Interviews & Offers** | Scheduling, rubrics & digital offer flow | ✅ Implemented | `backend/app/api/interviews.py`, `offers.py`, `src/pages/hr/*`, `src/pages/candidate/*` | Atomic workflows + real-time updates |
| **Frontend Consolidated Routes** | HR Candidate detail & consolidated navigation | ✅ Implemented | `src/App.jsx`, `src/pages/hr/HRCandidateDetail.jsx`, `Sidebar.jsx` | `/hr/candidates/:id` implemented; legacy paths redirect cleanly |
| **Observability & Infra** | Health probes, Sentry scrubbing, TLS & Compose | ✅ Implemented | `health.py`, `sentry.py`, `nginx.conf`, `docker-compose*.yml`, `docs/tls-renewal.md` | Isolated Docker networks, HSTS/CSP, Certbot deploy hook, masked Redis temp config |
| **Verification** | Backend Pytest & Frontend Node/Oxlint suites | ✅ / ⚠️ Implemented | `backend/tests_py/`, `backend/tests/`, `tests/` | `429` collected pytest tests + `135` passing Node tests (`11` suites) + Vite build; `oxlint` fails on `Header.jsx:19` |

---

## 3. Known Operational & Repo Notes

For live bug tracking, testing status, and priorities, see [`docs/STATUS.md`](../STATUS.md). Key active items:
1. **Frontend Lint Blocking Error**: `src/components/layout/Header.jsx:19:22` triggers an `oxlint` `react-hooks/rules-of-hooks` error in `npm run lint`.
2. **Candidate Applications PDF Link**: `src/pages/candidate/CandidateApplications.jsx:814-822` uses a bare `<a href>` without Bearer or `rdt_*` ticket authentication.
3. **Production TLS Host Steps**: Host-level Certbot issuance and `scripts/certbot-reload-hook.sh` verification are documented in [`docs/tls-renewal.md`](../tls-renewal.md) for deployment hosts.

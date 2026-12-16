# HiringWala — Executive Summary

## 1. What Is HiringWala?

**HiringWala** is a multi-tenant, AI-assisted recruitment platform that automates and governs the end-to-end hiring lifecycle — from organization-scoped job creation and resume parsing to explainable candidate scoring, dense ranking, structured interview scorecards, digital offer management, and real-time multi-instance notifications.

The platform serves three roles across isolated tenant boundaries:
- **Candidates** — Job seekers who upload resumes, reach the mandatory 85% profile completion threshold, manage optional profile photos, browse/apply to jobs, track per-application pipeline status, manage interviews, accept/reject offers, and interact with backend consent/export/erasure APIs (frontend consent/export UI is not yet built; see [`docs/STATUS.md`](../STATUS.md)).
- **HR / Recruiters (`owner`, `admin`, `recruiter`, `hiring_manager`)** — Organization members who publish jobs, review applicants, inspect explainable AI & semantic matching evidence, schedule/evaluate interviews, record auditable score overrides, invite team members, and issue offers.
- **Platform Admins (`admin`)** — System-level oversight role.

---

## 2. Core Problem & Engineering Approach

| Recruitment Challenge | HiringWala Solution |
|---|---|
| Manual resume triage bottleneck | Multi-tier extraction (`pdfplumber`, `python-docx`, `pytesseract` OCR) + Gemini LLM / heuristic structured parsing |
| Opaque or biased shortlisting | Three-layer explainable scoring (Eligibility -> Weighted Match -> Semantic Signal) + **human-sovereign** auditable overrides |
| Artificial rank gaps & flickering tables | Mathematical **Dense Ranking** (`1, 1, 2, 3, 3, 4`) with epsilon $\epsilon = 10^{-9}$ comparison & deterministic secondary ordering |
| Incomplete applicant profiles | **85% Dual-Condition Eligibility Gate** (mandatory 85% cannot be bypassed by 15% optional fields) |
| Real-time multi-user inconsistency | Atomic DB transactions (`try/commit/rollback`), Redis Pub/Sub (`hw:ws:*`) WebSocket fan-out, and short-lived single-use WS tickets |
| Security & compliance gaps | `PyJWT` access/refresh rotation, `Argon2id` passwords, Redis token revocation, scrubbed `AuditLog`, private storage + durable `deletion_worker` |

---

## 3. Key Feature Inventory

### Candidate Features
| Feature | Status | Key File(s) |
|---|---|---|
| Registration, Login & Refresh Rotation | ✅ Implemented | `backend/app/api/auth.py`, `backend/app/core/security.py` |
| Private Resume Upload (PDF/DOCX) | ✅ Implemented | `backend/app/api/resumes.py`, `backend/app/services/storage/storage_service.py` |
| Multi-Format Parsing & Prefill | ✅ Implemented | `backend/app/services/parsing/`, `backend/app/services/llm/` |
| Profile Builder + Personal Info & Photo | ✅ Implemented | `src/pages/candidate/CandidateProfile.jsx`, `CandidateAvatarModal.jsx`, `backend/app/api/candidate.py` |
| 85% Dual-Condition Eligibility Gate | ✅ Implemented | `backend/app/services/profile/profile_completeness_service.py` |
| Job Discovery & Application Details | ✅ Implemented | `src/pages/candidate/CandidateJobs.jsx`, `CandidateApplyJob.jsx` |
| Per-Job Application Tracker | ✅ Implemented | `src/pages/candidate/CandidateApplications.jsx`, `backend/app/api/applications.py` |
| Interviews & Offers Workflow | ✅ Implemented | `src/pages/candidate/CandidateInterviews.jsx`, `CandidateOffers.jsx` |
| AI Consent (`v2.1`), Export & Erasure | ⚠️ Partial (Backend Ready) | `backend/app/api/candidate.py`, `consent_service.py`, `deletion_worker.py` (frontend UI pending) |
| Real-time Notifications (WebSocket) | ✅ Implemented | `backend/app/api/ws.py`, `src/context/WebSocketContext.jsx` |

### HR / Recruiter Features
| Feature | Status | Key File(s) |
|---|---|---|
| Organization Creation & Switching | ✅ Implemented | `backend/app/api/auth.py`, `backend/app/api/recruiter.py` |
| Expiring Single-Use Team Invitations | ✅ Implemented | `backend/app/api/invitations.py`, `src/pages/auth/AcceptInvitation.jsx` |
| Job CRUD, Status & Closing Safety | ✅ Implemented | `backend/app/api/jobs.py`, `src/pages/hr/HRJobs.jsx`, `HRCreateJob.jsx` |
| Candidate Directory & Detail View | ✅ Implemented | `src/pages/hr/HRCandidates.jsx`, `src/pages/hr/HRCandidateDetail.jsx` |
| Auto Screening & 3-Layer + Semantic Fit | ✅ Implemented | `backend/app/services/screening/`, `backend/app/services/semantic_matching_service.py` |
| Dense Ranking Leaderboard & Overrides | ✅ Implemented | `backend/app/api/rankings.py`, `src/pages/hr/HRRankings.jsx`, `src/utils/ranking.js` |
| Interview Scheduling & Rubrics | ✅ Implemented | `backend/app/api/interviews.py`, `src/pages/hr/HRInterviews.jsx` |
| Offer Draft, Release & Tracking | ✅ Implemented | `backend/app/api/offers.py`, `src/pages/hr/HROffers.jsx` |
| Org Settings, Profile & Company Branding | ✅ Implemented | `src/pages/hr/HRSettings.jsx`, `HRProfile.jsx`, `CompanyBrandingCard.jsx`, `CompanyLogoModal.jsx`, `backend/app/api/organizations.py` |
| Redacted Audit Trail | ✅ Implemented | `backend/app/services/audit/audit_service.py` |

---

## 4. Technology Stack Summary

| Layer | Technology |
|---|---|
| **Frontend** | React 19, Vite 8, React Router 7, Tailwind CSS 4, Lucide Icons, Recharts, Three.js, `@sentry/react` |
| **Backend** | FastAPI `0.115+`, Python 3.11+, Pydantic v2, SQLAlchemy 2.0 ORM, Uvicorn |
| **Database & Migrations** | PostgreSQL (`pgvector` `Vector(768)` support) / SQLite (dev & CI); Alembic `16` revisions (`0001`–`0016`), `25` tables |
| **Auth & Security** | `PyJWT` HS256 (access + rotating refresh tokens), `Argon2id` (`argon2-cffi`), Redis token revocation (`AUTH_STRICT_REVOCATION`), sliding-window `RateLimiter` |
| **Cache, Tickets & Real-Time** | Redis 7 (`redis.asyncio`): cache-aside, single-use `wst_*` / `rdt_*` tickets, WebSocket Pub/Sub (`hw:ws:*`) across workers |
| **AI / NLP & Vector Search** | `pdfplumber`, `python-docx`, `pytesseract` OCR, Gemini / heuristic extraction (Gemini-only external LLM policy), `gemini-embedding-2` + TF-IDF cosine similarity |
| **Storage, Media & Workers** | Supabase Private Storage (`resumes`, `avatars`, `organization-logos`) / dev local disk, `Pillow` image sanitization, `deletion_worker` + `embedding_worker` |
| **Testing & Lint** | `pytest` (`429` collected backend tests), Node `node --test` (`135` tests across `11` suites), `oxlint` (`1` blocking error in `Header.jsx:19`) |

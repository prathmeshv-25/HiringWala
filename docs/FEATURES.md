# HiringWala — Implemented Features Specification

**Last Verified:** 2026-12-15  
**Source of Truth:** FastAPI routers (`backend/app/api/*.py`), SQLAlchemy ORM (`backend/app/db/models/*.py`), and React SPA (`src/`). Only features backed by inspected repository code are listed below.

---

## 1. Candidate Registration & Authentication
- **Description:** Email/password candidate signup & login using `Argon2id` password hashing (`argon2-cffi` + transparent legacy PBKDF2/SHA-256 rehash), PyJWT HS256 access/refresh tokens (`60m` / `7d`), refresh token rotation, and Redis-backed revocation (`AUTH_STRICT_REVOCATION`). No demo-login endpoints exist.
- **User Role:** Candidate (public auth routes; authenticated `/auth/me`, `/auth/logout`).
- **Frontend Implementation:** [CandidateLogin.jsx](file:///d:/Projects/cccccccc/HiringWala/src/pages/CandidateLogin.jsx), [CandidateSignup.jsx](file:///d:/Projects/cccccccc/HiringWala/src/pages/CandidateSignup.jsx), [AuthContext.jsx](file:///d:/Projects/cccccccc/HiringWala/src/context/AuthContext.jsx), [api.js](file:///d:/Projects/cccccccc/HiringWala/src/config/api.js).
- **Backend API Implementation:** `POST /api/auth/register`, `POST /api/auth/login`, `POST /api/auth/refresh`, `GET /api/auth/me` (`/api/users/me`), `POST /api/auth/logout` ([auth.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/api/auth.py)).
- **Database Dependencies:** `users`.
- **Implementation Status:** `IMPLEMENTED`

---

## 2. Candidate Profile Management & 85% Eligibility Engine
- **Description:** Structured candidate profile managing personal info, summary, academic details, normalized skills, experience, projects, certifications, and links (`LinkedIn`/`GitHub`/`Portfolio`), paired with a strict dual-condition completion engine (`85%` mandatory across `7` items + `15%` optional boosters). Optional profile photos do not alter eligibility weights.
- **User Role:** Candidate (or Platform Admin via backend dependencies).
- **Frontend Implementation:** [CandidateProfile.jsx](file:///d:/Projects/cccccccc/HiringWala/src/pages/candidate/CandidateProfile.jsx), [profileCompleteness.js](file:///d:/Projects/cccccccc/HiringWala/src/utils/profileCompleteness.js).
- **Backend API Implementation:** `GET/PUT/PATCH /api/candidate/profile`, `POST/DELETE /api/candidate/skills*`, CRUD for `/api/candidate/experience*`, `/projects*`, `/certifications*`, `GET /api/candidate/eligibility` ([candidate.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/api/candidate.py)).
- **Database Dependencies:** `users`, `candidate_profiles`, `skills`, `candidate_skills`, `resumes`.
- **Implementation Status:** `IMPLEMENTED`

---

## 3. Resume Upload, Parsing & Private Storage Management
- **Description:** Accepts PDF/DOCX uploads validated by magic bytes (`%PDF-`, `PK\x03\x04`) and ASGI upload-size limits (`15 MB` default), extracts text (`pdfplumber`, `python-docx`, `pytesseract` OCR fallback), runs Gemini (`gemini-2.5-flash`, only with active `v2.1` consent) or deterministic heuristic extraction, non-destructively prefills empty profile fields, stores files privately (production fails closed `HTTP 503` if Supabase Storage is unavailable), and serves downloads via Bearer JWT or 60s single-use `rdt_*` tickets.
- **User Role:** Candidate (upload, own download/delete/retry), Organization Recruiter/HR (authorized applicant download), Platform Admin.
- **Frontend Implementation:** [CandidateProfile.jsx](file:///d:/Projects/cccccccc/HiringWala/src/pages/candidate/CandidateProfile.jsx), [HRCandidates.jsx](file:///d:/Projects/cccccccc/HiringWala/src/pages/hr/HRCandidates.jsx), [HRCandidateDetail.jsx](file:///d:/Projects/cccccccc/HiringWala/src/pages/hr/HRCandidateDetail.jsx). *(Known bug: `"View PDF"` in [CandidateApplications.jsx](file:///d:/Projects/cccccccc/HiringWala/src/pages/candidate/CandidateApplications.jsx#L814-L822) renders a bare `<a href>` lacking Bearer/ticket auth.)*
- **Backend API Implementation:** `POST /api/resumes/upload` (and aliases `POST /api/candidate/resume`, `/upload-resume`, `/extract-text`), `POST /api/candidate/resume/retry-extraction`, `POST /api/resumes/{id}/ticket`, `GET /api/resumes/{id}/download`, `GET /api/resumes/{id}/signed-url`, `DELETE /api/resumes/{id}`, `POST/GET /api/resumes/{id}/embeddings/*` ([resumes.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/api/resumes.py), [candidate.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/api/candidate.py)).
- **Database Dependencies:** `resumes`, `resume_versions`, `storage_deletion_jobs`, `resume_section_embeddings`, `embedding_jobs`.
- **Implementation Status:** `IMPLEMENTED` *(with documented UI PDF link bug in `CandidateApplications.jsx`)*

---

## 4. Candidate Profile Image / Avatar Upload & Crop/Zoom
- **Description:** Optional LinkedIn-style candidate profile photo supporting client-side pan/zoom cropping (`1x–3x`, `512x512` cover crop export) and strict server-side binary validation (`JPEG`, `PNG`, `WEBP` `<= 5 MB`, EXIF stripping, SVG/GIF rejection, WebP re-encoding). Photos are stored privately (`avatars` bucket or local dir) and never persist temporary signed URLs in DB or `localStorage`. HR users can view avatars only for candidates who applied to a job in their active organization (`view_candidates`).
- **User Role:** Candidate (upload/replace/remove/view own), Authorized HR/Recruiter (`view_candidates` + org application), Platform Admin.
- **Frontend Implementation:** [CandidateAvatarModal.jsx](file:///d:/Projects/cccccccc/HiringWala/src/components/candidate/CandidateAvatarModal.jsx), [Avatar.jsx](file:///d:/Projects/cccccccc/HiringWala/src/components/ui/Avatar.jsx) (handles signed URL renewal & abort cleanup), [avatarCrop.js](file:///d:/Projects/cccccccc/HiringWala/src/utils/avatarCrop.js), [avatarSync.js](file:///d:/Projects/cccccccc/HiringWala/src/utils/avatarSync.js), [CandidateNav.jsx](file:///d:/Projects/cccccccc/HiringWala/src/components/layout/CandidateNav.jsx), [HRCandidates.jsx](file:///d:/Projects/cccccccc/HiringWala/src/pages/hr/HRCandidates.jsx), [HRCandidateDetail.jsx](file:///d:/Projects/cccccccc/HiringWala/src/pages/hr/HRCandidateDetail.jsx).
- **Backend API Implementation:** `POST/PUT/DELETE /api/candidate/avatar`, `GET /api/candidate/avatar-url`, `GET /api/candidate/avatar`, `GET /api/recruiter/candidates/{candidate_id}/avatar-url`, `GET /api/recruiter/candidates/{candidate_id}/avatar` ([candidate.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/api/candidate.py#L1870-L2125), [recruiter.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/api/recruiter.py#L1181-L1225)).
- **Database Dependencies:** `users` (`avatar_url`, `avatar_storage_*` fields from Migration `0014`), `storage_deletion_jobs` (`resource_type='avatar'` from Migration `0015`).
- **Implementation Status:** `IMPLEMENTED`

---

## 5. Job Discovery & Application Submission Workflows
- **Description:** Public browsing/filtering of `Active` jobs with LPA salary formatting, detail inspection, and atomic job application submission enforcing the `>= 85%` dual-condition eligibility gate (`HTTP 422 PROFILE_INCOMPLETE`), duplicate prevention, savepoint-isolated AI screening, and post-commit cache invalidation + WebSocket alerts.
- **User Role:** Public / Unauthenticated (job discovery), Candidate (apply).
- **Frontend Implementation:** [FeaturedJobs.jsx](file:///d:/Projects/cccccccc/HiringWala/src/components/landing/FeaturedJobs.jsx), [CandidateJobs.jsx](file:///d:/Projects/cccccccc/HiringWala/src/pages/candidate/CandidateJobs.jsx), [CandidateJobDetail.jsx](file:///d:/Projects/cccccccc/HiringWala/src/pages/candidate/CandidateJobDetail.jsx), [CandidateApplyJob.jsx](file:///d:/Projects/cccccccc/HiringWala/src/pages/candidate/CandidateApplyJob.jsx), [JobCard.jsx](file:///d:/Projects/cccccccc/HiringWala/src/components/jobs/JobCard.jsx).
- **Backend API Implementation:** `GET /api/jobs`, `GET /api/jobs/{job_id}` (non-`Active` restricted to owning org/admin), `POST /api/applications` ([jobs.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/api/jobs.py), [applications.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/api/applications.py)).
- **Database Dependencies:** `jobs`, `job_skills`, `skills`, `organizations`, `applications`, `screenings`, `screening_skill_results`.
- **Implementation Status:** `IMPLEMENTED`

---

## 6. Application Tracking & Transparency Reporting
- **Description:** Candidate portal view displaying per-application pipeline status progression (`applied` -> `hired`/`rejected`/`withdrawn`), structured screening transparency reports (strengths, gaps, match score breakdown without exposing private HR override internals improperly), and application withdrawal. HR views organization application pools and advances pipeline stages.
- **User Role:** Candidate (own applications + withdraw), Organization HR/Recruiter (list by org/job, stage transitions).
- **Frontend Implementation:** [CandidateApplications.jsx](file:///d:/Projects/cccccccc/HiringWala/src/pages/candidate/CandidateApplications.jsx), [TransparencyReportModal.jsx](file:///d:/Projects/cccccccc/HiringWala/src/components/candidate/TransparencyReportModal.jsx), [HRCandidates.jsx](file:///d:/Projects/cccccccc/HiringWala/src/pages/hr/HRCandidates.jsx).
- **Backend API Implementation:** `GET /api/applications/mine` (`/my`, `/candidate`), `GET /api/applications`, `GET /api/applications/job/{job_id}`, `GET /api/applications/{app_id}`, `PATCH /api/applications/{app_id}/status`, `DELETE /api/applications/{app_id}` ([applications.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/api/applications.py)).
- **Database Dependencies:** `applications`, `screenings`, `audit_logs`, `notifications`.
- **Implementation Status:** `IMPLEMENTED`

---

## 7. Candidate Screening, Semantic Matching & Dense Ranking
- **Description:** Three-layer explainable scoring engine (`Layer 1` eligibility cap `<= 35.0`, `Layer 2` `40/30/20/10` weighted match, `Layer 3` TF-IDF cosine similarity + optional `pgvector` Gemini section similarity defaulting to `shadow` mode), paired with full-precision epsilon (`1e-9`) dense ranking (`1, 1, 2, 3, 3, 4`) and auditable human score overrides/hiring decisions.
- **User Role:** Organization HR (`owner`, `admin`, `recruiter`, `hiring_manager` for read/evaluate; score analysis/overrides gated by membership).
- **Frontend Implementation:** [HRRankings.jsx](file:///d:/Projects/cccccccc/HiringWala/src/pages/hr/HRRankings.jsx), [ranking.js](file:///d:/Projects/cccccccc/HiringWala/src/utils/ranking.js).
- **Backend API Implementation:** `POST /api/analysis/score`, `POST/GET /api/analysis/application/{app_id}`, `POST /api/analysis/batch`, `GET /api/rankings/job/{job_id}/leaderboard`, `POST /api/rankings/evaluate`, `POST /api/rankings/override`, `PATCH /api/rankings/decision/{application_id}`, `GET/POST /api/jobs/{job_id}/semantic-matches`, `/embeddings/*` ([analysis.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/api/analysis.py), [rankings.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/api/rankings.py), [jobs.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/api/jobs.py)).
- **Database Dependencies:** `screenings`, `screening_skill_results`, `applications`, `resume_section_embeddings`, `job_section_embeddings`, `embedding_jobs`, `audit_logs`.
- **Implementation Status:** `IMPLEMENTED`

---

## 8. Recruiter, Job & Multi-Tenant Organization Management
- **Description:** Organization-scoped recruitment operations: HR signup creating an organization `owner`, job CRUD with safe close/delete confirmations, applicant pool directory, persisted recruiter profile & org settings (`JSONB`), multi-organization switcher (`X-Organization-Id` / JWT `org_id`), expiring single-use team invitations (`/invite/:token`), and member role management.
- **User Role:** `owner`, `admin`, `recruiter`, `hiring_manager` (scoped per `ORG_ROLE_PERMISSIONS`), Platform Admin.
- **Frontend Implementation:** [HRJobs.jsx](file:///d:/Projects/cccccccc/HiringWala/src/pages/hr/HRJobs.jsx), [HRCreateJob.jsx](file:///d:/Projects/cccccccc/HiringWala/src/pages/hr/HRCreateJob.jsx), [HRCandidates.jsx](file:///d:/Projects/cccccccc/HiringWala/src/pages/hr/HRCandidates.jsx), [HRCandidateDetail.jsx](file:///d:/Projects/cccccccc/HiringWala/src/pages/hr/HRCandidateDetail.jsx), [HRProfile.jsx](file:///d:/Projects/cccccccc/HiringWala/src/pages/hr/HRProfile.jsx), [HRSettings.jsx](file:///d:/Projects/cccccccc/HiringWala/src/pages/hr/HRSettings.jsx), [AcceptInvitation.jsx](file:///d:/Projects/cccccccc/HiringWala/src/pages/auth/AcceptInvitation.jsx), [Sidebar.jsx](file:///d:/Projects/cccccccc/HiringWala/src/components/layout/Sidebar.jsx).
- **Backend API Implementation:** `/api/jobs*` ([jobs.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/api/jobs.py)), `/api/recruiter/*` ([recruiter.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/api/recruiter.py)), `/api/invitations/*` ([invitations.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/api/invitations.py)).
- **Database Dependencies:** `organizations`, `organization_memberships`, `organization_invitations`, `jobs`, `job_skills`, `audit_logs`.
- **Implementation Status:** `IMPLEMENTED` *(note: frontend `ProtectedRoute.jsx` does not map `admin` or `hiring_manager` roles explicitly)*

---

## 9. Company Branding & Logo Crop/Zoom Management
- **Description:** Organization `OWNER`/`ADMIN` (or explicitly scoped Platform Admin) branding management supporting Square (`512x512`), Wide (`1024x512`), and Original aspect-ratio modes, `1x–4x` crop/zoom with keyboard/pointer pan and alpha preservation, `Pillow` sanitization (`<= 5 MB`, `<= 1024x512` WebP), public unauthenticated `ETag`/`304`-supported logo delivery across job cards/details/landing page, and bounded client-side `404` caching (`companyLogoCache.js`).
- **User Role:** `owner`, `admin`, scoped Platform Admin (upload/delete); Public/Candidate/all HR (read public logo).
- **Frontend Implementation:** [CompanyBrandingCard.jsx](file:///d:/Projects/cccccccc/HiringWala/src/components/hr/CompanyBrandingCard.jsx), [CompanyLogoModal.jsx](file:///d:/Projects/cccccccc/HiringWala/src/components/hr/CompanyLogoModal.jsx), [CompanyLogo.jsx](file:///d:/Projects/cccccccc/HiringWala/src/components/ui/CompanyLogo.jsx), [logoCrop.js](file:///d:/Projects/cccccccc/HiringWala/src/utils/logoCrop.js), [companyBranding.js](file:///d:/Projects/cccccccc/HiringWala/src/utils/companyBranding.js), [companyLogoCache.js](file:///d:/Projects/cccccccc/HiringWala/src/utils/companyLogoCache.js).
- **Backend API Implementation:** `POST/DELETE /api/recruiter/company/logo` ([recruiter.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/api/recruiter.py#L1338-L1476)), `GET /api/organizations/{org_id}/logo` ([organizations.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/api/organizations.py#L36-L86)).
- **Database Dependencies:** `organizations` (`logo_storage_*` metadata from Migration `0016`), `storage_deletion_jobs` (`resource_type='organization_logo'`), `audit_logs`.
- **Implementation Status:** `IMPLEMENTED`

---

## 10. Interview Scheduling & Scorecard Evaluations
- **Description:** Multi-round interview scheduling (`POST /api/interviews`), schedule/status updates, and rubric evaluations (`technical_score`, `communication_score`, `problem_solving_score`, `overall_score`, `recommendation`) that recompute post-interview composite application scores atomically and emit post-commit `interview_event` notifications.
- **User Role:** Organization HR (schedule/update/evaluate), Candidate (view own interviews).
- **Frontend Implementation:** [HRInterviews.jsx](file:///d:/Projects/cccccccc/HiringWala/src/pages/hr/HRInterviews.jsx), [CandidateInterviews.jsx](file:///d:/Projects/cccccccc/HiringWala/src/pages/candidate/CandidateInterviews.jsx).
- **Backend API Implementation:** `GET/POST /api/interviews*`, `PATCH /api/interviews/{id}`, `POST /api/interviews/{id}/evaluate` ([interviews.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/api/interviews.py)).
- **Database Dependencies:** `interviews`, `interview_evaluations`, `applications`, `notifications`, `audit_logs`.
- **Implementation Status:** `IMPLEMENTED`

---

## 11. Offer Drafting, Release & Candidate Response
- **Description:** Structured compensation offer lifecycle (`draft` -> `sent` -> `accepted` / `rejected` / `expired`) allowing recruiters to draft and formally release offer letters and candidates to accept or decline with atomic status updates across `Offer` and `Application`.
- **User Role:** Organization HR (draft/status/release), Candidate (view/respond).
- **Frontend Implementation:** [HROffers.jsx](file:///d:/Projects/cccccccc/HiringWala/src/pages/hr/HROffers.jsx), [CandidateOffers.jsx](file:///d:/Projects/cccccccc/HiringWala/src/pages/candidate/CandidateOffers.jsx).
- **Backend API Implementation:** `GET/POST /api/offers*`, `PATCH /api/offers/{id}/status`, `POST /api/offers/{id}/release`, `POST /api/offers/{id}/respond` ([offers.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/api/offers.py)).
- **Database Dependencies:** `offers`, `applications`, `notifications`, `audit_logs`.
- **Implementation Status:** `IMPLEMENTED`

---

## 12. Real-Time Notifications & WebSocket Delivery
- **Description:** Persistent in-app notifications backed by REST polling/read-state endpoints and live WebSocket transport authenticated via single-use 60s `wst_*` tickets (`POST /api/ws/ticket` -> `/api/ws?ticket=...`), with Redis Pub/Sub (`hw:ws:user:<id>`, `hw:ws:org:<id>`) across worker instances, bounded exponential reconnect backoff, and strict frame/channel authorization.
- **User Role:** Authenticated Candidate & HR users.
- **Frontend Implementation:** [WebSocketContext.jsx](file:///d:/Projects/cccccccc/HiringWala/src/context/WebSocketContext.jsx), [websocketClient.js](file:///d:/Projects/cccccccc/HiringWala/src/utils/websocketClient.js), [websocketUrl.js](file:///d:/Projects/cccccccc/HiringWala/src/utils/websocketUrl.js), [NotificationPopover.jsx](file:///d:/Projects/cccccccc/HiringWala/src/components/notifications/NotificationPopover.jsx).
- **Backend API Implementation:** `/api/notifications*` ([notifications.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/api/notifications.py)), `POST /api/ws/ticket`, `/api/ws`, `GET /api/ws/status` ([ws.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/api/ws.py)), [connection_manager.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/services/realtime/connection_manager.py).
- **Database Dependencies:** `notifications`, `organization_memberships`.
- **Implementation Status:** `IMPLEMENTED`

---

## 13. Analytics & Portal Dashboards
- **Description:** Role-specific overview dashboards summarizing candidate profile/application metrics (`GET /api/candidate/dashboard`) and organization hiring pipeline KPIs with Redis `60s` caching (`GET /api/recruiter/dashboard`). Legacy standalone `/hr/analytics` cleanly redirects to `/hr/dashboard`.
- **User Role:** Candidate, Organization HR.
- **Frontend Implementation:** [CandidateDashboard.jsx](file:///d:/Projects/cccccccc/HiringWala/src/pages/candidate/CandidateDashboard.jsx), [HRDashboard.jsx](file:///d:/Projects/cccccccc/HiringWala/src/pages/hr/HRDashboard.jsx), [App.jsx](file:///d:/Projects/cccccccc/HiringWala/src/App.jsx#L123).
- **Backend API Implementation:** `GET /api/candidate/dashboard` ([candidate.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/api/candidate.py#L1289)), `GET /api/recruiter/dashboard` ([recruiter.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/api/recruiter.py#L819)).
- **Database Dependencies:** `applications`, `jobs`, `interviews`, `offers`, `candidate_profiles`, `screenings`.
- **Implementation Status:** `IMPLEMENTED`

---

## 14. AI Consent (`v2.1`) & Self-Service Data Export / Account Erasure
- **Description:** Backend APIs and service layer enforcing explicit opt-in `v2.1` consent (`provider_scope='gemini'`), instant embedding removal on withdrawal, JSON portability export, and row-locked atomic account deletion queueing durable storage cleanup jobs.
- **User Role:** Candidate.
- **Frontend Implementation:** **None yet (`0` UI calls to `/consent`, `/data-export`, or `/delete-account` in `src/`)**.
- **Backend API Implementation:** `GET/POST /api/candidate/consent`, `POST /api/candidate/consent/withdraw`, `DELETE /api/candidate/consent/{consent_type}`, `GET /api/candidate/data-export`, `DELETE /api/candidate/delete-account` ([candidate.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/api/candidate.py#L1421-L1540)).
- **Database Dependencies:** `consents`, `users`, `resumes`, `resume_section_embeddings`, `embedding_jobs`, `storage_deletion_jobs`, `audit_logs`.
- **Implementation Status:** `PARTIALLY IMPLEMENTED` *(backend complete; frontend UI missing)*

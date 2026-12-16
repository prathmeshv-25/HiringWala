# HiringWala — REST API & WebSocket Reference

## 1. API Configuration

- **Base URL**: `http://localhost:5000/api`
- **Authentication**: `Authorization: Bearer <access_jwt>`
- **Multi-Tenant Header**: `X-Organization-Id: <org-uuid>` on recruiter requests when switching/scoping organizations
- **Interactive Docs**: `http://localhost:5000/docs` and `/redoc` (disabled when `APP_ENV=production`)
- **Demo Authentication**: Permanently removed (no `/api/auth/demo-login` endpoint exists; requests return `404`)

---

## 2. Authentication Routes (`/api/auth` & `/api/users`)

| Method | Endpoint | Auth | Rate Limit / Notes | Description |
|---|---|---|---|---|
| `POST` | `/auth/register` | None | `10 / 60s` | Register Candidate (`role="candidate"`) or HR Owner (`role="hr"` + creates Organization) |
| `POST` | `/auth/login` | None | `10 / 60s` | Authenticate email/password (`Argon2id` + legacy upgrade), returns `token`, `access_token`, `refresh_token`, `user` |
| `POST` | `/auth/refresh` | Refresh JWT | `20 / 60s` | Refresh Token Rotation: revokes consumed refresh token and returns new access + refresh pair |
| `GET` | `/auth/me`, `/users/me` | Bearer | — | Get authenticated user profile + active organization memberships |
| `GET` | `/auth/organizations` | Bearer | — | List all organization memberships for current user |
| `POST` | `/auth/logout` | Bearer | — | Revoke current access token (and optional refresh token) in Redis + local cache |

---

## 3. Jobs & Semantic Embeddings Routes (`/api/jobs`)

| Method | Endpoint | Auth / Role | Description |
|---|---|---|---|
| `GET` | `/jobs` | Public | List `Active` jobs with optional search/filter query params (Redis-cached) |
| `GET` | `/jobs/my`, `/jobs/organization/mine` | Bearer (Recruiter org) | List organization-owned jobs across statuses |
| `GET` | `/jobs/{job_id}` | Public | Get job specification by UUID (Redis-cached) |
| `POST` | `/jobs` | Owner/Admin/Recruiter | Create job posting + invalidate caches + atomic audit log |
| `PUT` | `/jobs/{job_id}` | Owner/Admin/Recruiter | Update job details + invalidate caches |
| `PATCH` | `/jobs/{job_id}/status` | Owner/Admin/Recruiter | Update job status (`Draft`, `Active`, `Paused`, `Closed`) |
| `DELETE` | `/jobs/{job_id}` | Owner/Admin | Permanently delete job and dependent records |
| `POST` | `/jobs/{job_id}/embeddings/regenerate` | Org Member / Admin | Regenerate `JobSectionEmbedding` vectors (`gemini-embedding-2`) |
| `GET` | `/jobs/{job_id}/embeddings/status` | Org Member / Admin | Get embedding status & section metadata (raw vectors omitted) |
| `GET` | `/jobs/{job_id}/semantic-matches` | Org Member / Admin | Paginated candidate semantic section matches (`page`, `page_size`, `min_score`) |

---

## 4. Candidate Profile, Experience & Privacy Routes (`/api/candidate`)

| Method | Endpoint | Auth | Description |
|---|---|---|---|
| `GET` | `/candidate/profile` | Bearer | Get full candidate profile |
| `PUT`, `PATCH` | `/candidate/profile` | Bearer | Update profile fields atomically + recalculate completion |
| `GET` | `/candidate/eligibility` | Bearer | Detailed 85% completion breakdown & missing mandatory items |
| `GET` | `/candidate/dashboard` | Bearer | Candidate dashboard metrics and recent applications |
| `POST` / `DELETE` | `/candidate/skills`, `/candidate/skills/{skill_id_or_name}` | Bearer | Add or remove normalized candidate skills |
| `GET` / `POST` / `PATCH` / `DELETE` | `/candidate/experience`, `/candidate/experience/{exp_id}` | Bearer | Manage structured work experience entries |
| `GET` / `POST` / `PATCH` / `DELETE` | `/candidate/projects`, `/candidate/projects/{proj_id}` | Bearer | Manage candidate projects |
| `GET` / `POST` / `PATCH` / `DELETE` | `/candidate/certifications`, `/candidate/certifications/{cert_id}` | Bearer | Manage candidate certifications |
| `POST` | `/candidate/resume`, `/upload-resume`, `/extract-text` | Bearer (`20 / 60s`) | Upload/parse resume & prefill profile |
| `POST` | `/candidate/resume/retry-extraction`, `/resume/{resume_id}/re-extract` | Bearer (`15 / 60s`) | Re-run text extraction/parsing |
| `GET` | `/candidate/data-export` | Bearer | Export candidate profile, applications & resume metadata (GDPR portability) |
| `DELETE` | `/candidate/delete-account` | Bearer | Permanently erase candidate data + queue durable file deletions |
| `POST`, `PUT` | `/candidate/avatar` | Bearer (`10 / 60s`) | Upload/replace own profile photo (JPEG/PNG/WebP `<= 5 MB`, sanitized WebP) |
| `DELETE` | `/candidate/avatar` | Bearer | Remove own profile photo idempotently & enqueue `deletion_worker` cleanup |
| `GET` | `/candidate/avatar-url` | Bearer | Return short-lived Supabase signed URL (or `/api/candidate/avatar` in local mode) |
| `GET` | `/candidate/avatar` | Bearer | Authenticated streaming download of own avatar in local storage mode |
| `GET` / `POST` | `/candidate/consent` | Bearer (strict candidate) | Fetch `v2.1` Gemini consent status or record explicit opt-in & enqueue embeddings |
| `POST` / `DELETE` | `/candidate/consent/withdraw`, `/consent/{consent_type}` | Bearer (strict candidate) | Withdraw consent, delete `ResumeSectionEmbedding` rows, cancel pending jobs & scrub cache |

---

## 5. Resumes & Private Storage Routes (`/api/resumes`)

| Method | Endpoint | Auth | Description |
|---|---|---|---|
| `POST` | `/resumes/upload` | Bearer (`20 / 60s`) | Upload magic-byte-verified PDF/DOCX, extract, prefill, store privately |
| `GET` | `/resumes/{resume_id}` | Owner / Org Recruiter / Admin | Fetch resume metadata & extraction confidence |
| `GET` | `/resumes/{resume_id}/signed-url` | Owner / Org Recruiter / Admin | Generate time-limited Supabase signed URL (or download path fallback) |
| `POST` | `/resumes/{resume_id}/ticket` | Owner / Org Recruiter / Admin | Issue single-use 60s `rdt_*` download ticket (no JWT in URLs) |
| `GET` | `/resumes/{resume_id}/download` | Bearer or `?ticket=rdt_*` | Stream authorized private resume file; audit-logged only after successful file check |
| `DELETE` | `/resumes/{resume_id}` | Owner / Admin | Delete resume record atomically & queue durable storage cleanup job |
| `POST` / `GET` | `/resumes/{resume_id}/embeddings/regenerate`, `/embeddings/status` | Owner / Org Recruiter / Admin | Regenerate or inspect resume vector section embeddings |

---

## 6. Applications Routes (`/api/applications`)

| Method | Endpoint | Auth / Role | Description |
|---|---|---|---|
| `POST` | `/applications` | Bearer (Candidate) | Submit application (enforces Active job, uniqueness, & $\ge 85\%$ eligibility), runs savepoint screening, commits atomically, broadcasts post-commit |
| `GET` | `/applications`, `/applications/organization` | Bearer | List applications scoped by role/organization |
| `GET` | `/applications/mine`, `/my`, `/candidate` | Bearer (Candidate) | List authenticated candidate's applications |
| `GET` | `/applications/job/{job_id}` | Bearer (HR) | List all applications for a specific organization job |
| `GET` | `/applications/{app_id}` | Candidate Owner / Org HR | Retrieve single application detail |
| `PATCH` | `/applications/{app_id}/status` | Bearer (HR) | Update application pipeline stage + atomic audit/notification + post-commit WS broadcast |
| `DELETE` | `/applications/{app_id}` | Bearer (Candidate) | Withdraw application + audit/notification + cache invalidation |

---

## 7. Analysis, Rankings, Interviews & Offers

### Analysis (`/api/analysis`)
- `POST /analysis/score` — Ad-hoc 3-layer match breakdown from resume text + job specification.
- `POST /analysis/application/{app_id}` — Run or refresh screening for a single application.
- `GET /analysis/application/{app_id}` — Retrieve persisted screening & skill breakdown.
- `POST /analysis/batch` — Batch screen applications using per-application nested savepoints and atomic final commit.

### Rankings (`/api/rankings`)
- `GET /rankings/job/{job_id}`, `/rankings/job/{job_id}/leaderboard` — Pre/post-interview composite scores & dense ranks (`1, 1, 2, 3, 3, 4`).
- `POST /rankings/evaluate` (`30 / 60s`) — Record evaluation scores tied to an application.
- `POST /rankings/override` (`30 / 60s`) — Apply human score override with mandatory justification audit log.
- `PATCH /rankings/decision/{application_id}` — Record HR hiring decision (`shortlisted`, `hired`, `rejected`, etc.) + post-commit notification.

### Interviews (`/api/interviews`)
- `GET /interviews`, `/interviews/job/{job_id}`, `/interviews/my`, `/interviews/candidate` — Role-scoped interview schedules.
- `POST /interviews`, `/interviews/schedule` — Schedule round atomically + emit post-commit `interview_event`.
- `PATCH /interviews/{interview_id}` — Update schedule/status/notes + `"interview_updated"` audit record.
- `POST /interviews/{interview_id}/evaluate` — Submit `InterviewEvaluation` scorecard + update composite scores atomically.

### Offers (`/api/offers`)
- `GET /offers`, `/offers/job/{job_id}`, `/offers/my`, `/offers/candidate` — List role-scoped offers.
- `POST /offers`, `/offers/draft` — Draft offer letter atomically.
- `PATCH /offers/{offer_id}/status` — Update offer status.
- `POST /offers/{offer_id}/release` — Release formal offer to candidate + notify post-commit.
- `POST /offers/{offer_id}/respond` — Candidate accepts/declines offer (updates offer, application status, notifications, audit log atomically).

---

## 8. Recruiter, Invitations & Notifications

### Recruiter Workspace & Company Branding (`/api/recruiter`)
- `GET` / `PATCH` / `PUT` `/recruiter/profile` — Recruiter personal profile (`settings` persisted in DB).
- `GET` / `PATCH` / `PUT` `/recruiter/settings` — Organization settings (`settings` persisted in JSON/JSONB).
- `GET` / `/recruiter/company`, `/recruiter/organizations`, `POST /recruiter/switch-organization` — Multi-org navigation and tenant switching.
- `POST` / `GET` / `DELETE` `/recruiter/invitations`, `/recruiter/invitations/{invitation_id}` — Manage organization invitations (`owner`/`admin`).
- `POST` / `PATCH` / `DELETE` `/recruiter/company/members` and `/recruiter/team/members` (`{member_user_id}`) — Manage organization team members and roles.
- `GET /recruiter/dashboard` (Redis-cached `60s`) & `GET /recruiter/candidates` (requires `view_candidates`) — Pipeline dashboard & talent directory (includes short-lived signed/proxy `avatarUrl`).
- `GET /recruiter/candidates/{candidate_id}/avatar-url` & `GET /recruiter/candidates/{candidate_id}/avatar` — Tenant-verified HR access to candidate avatars (`view_candidates` + application to org job).
- `POST` (`10 / 60s`) & `DELETE` `/recruiter/company/logo` — Upload/replace or idempotently remove company logo (`manage_organization_branding`: `owner`, `admin`, or scoped platform admin).

### Public Organization Logos (`/api/organizations`)
- `GET /organizations/{org_id}/logo` (Public, rate-limited `120 / 60s`) — Streams sanitized organization logo bytes with `ETag` / `If-None-Match` (`304 Not Modified`) and hardened asset headers (`X-Content-Type-Options: nosniff`, `Content-Security-Policy: default-src 'none'`).

### Invitations (`/api/invitations`)
- `GET /invitations/{token}` — Public token lookup/validation for invitation acceptance screen.
- `POST /invitations/{token}/accept` (`10 / 60s`) — Accept expiring single-use invitation and set password (`Argon2id`) / join organization.

### Notifications (`/api/notifications`)
- `GET /notifications` — List user notifications.
- `GET /notifications/unread-count` — Unread counter.
- `GET /notifications/sync` — Poll missed notifications since timestamp.
- `PATCH /notifications/{notif_id}/read`, `PATCH /notifications/read-all` — Mark read state.
- `DELETE /notifications/clear-read`, `DELETE /notifications/{notif_id}` — Clean up read/single notifications.

---

## 9. WebSocket (`/api/ws` & `/ws`) & Health Routes

### Ticket & Connection Flow
1. `POST /api/ws/ticket` (Bearer JWT) -> Returns `{"ticket": "wst_...", "expires_in": 60}`.
2. Connect via `ws(s)://<host>/api/ws?ticket=wst_...` (Nginx also proxies `/ws/`).

### Supported Client -> Server Frames
- `{"type": "ping"}` or `{"type": "heartbeat"}` -> responds with `{"type": "pong", "timestamp": "..."}`.
- `{"type": "get_unread_notifications"}` -> opens short-lived DB session, returns `{"type": "unread_notifications", "data": [...], "count": N}`.
- `{"type": "mark_read", "notification_id": "<uuid>"}` -> updates own notification in short-lived session -> returns `notification_marked_read`.
- `{"type": "refresh_missed_events", "since": "<iso-8601>"}` -> queries notifications since timestamp -> returns `missed_events_refresh`.
- **Rejected Frames**: Malformed JSON (`INVALID_JSON`), non-object envelopes (`INVALID_PAYLOAD`), non-string `type` (`INVALID_MESSAGE_TYPE`), dynamic channel/org subscriptions (`subscribe`, `join_org`, or keys `channel`/`room`/`org_id`/`user_id` -> `FORBIDDEN_SUBSCRIPTION`), or unknown action types (`UNSUPPORTED_MESSAGE_TYPE`).

### Server -> Client Real-Time Events (via Redis Pub/Sub `hw:ws:*`)
- `connection_established` (initial handshake payload with `unread_count`)
- `new_notification` (user-scoped `hw:ws:user:<user_id>`)
- `new_application`, `application_update`, `interview_event` (organization-scoped `hw:ws:org:<org_id>`)

### Health & Diagnostics
- `GET /api/health` / `GET /health` — Overall health + DB/Redis status.
- `GET /api/health/live` / `GET /health/live` — Process liveness (`200 alive`).
- `GET /api/health/ready` / `GET /health/ready` — DB readiness (`200 ready` / `503 unready`).
- `GET /api/ws/status` / `GET /ws/status` — `instance_id`, socket counts, and `pubsub_connected`.

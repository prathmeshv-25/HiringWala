# HiringWala — Role & Permissions Matrix (Evidence-Based)

**Last Verified:** 2026-12-15  
**Primary Source Files:** [security.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/core/security.py), [candidate.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/api/candidate.py), [recruiter.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/api/recruiter.py), [jobs.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/api/jobs.py), [resumes.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/api/resumes.py), [applications.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/api/applications.py), [analysis.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/api/analysis.py), [rankings.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/api/rankings.py), [interviews.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/api/interviews.py), [offers.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/api/offers.py), [organizations.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/api/organizations.py), [ProtectedRoute.jsx](file:///d:/Projects/cccccccc/HiringWala/src/components/auth/ProtectedRoute.jsx).

---

## 1. Exact Role Architecture in Source Code

HiringWala evaluates **two complementary role dimensions**:

1. **Platform Role (`User.role` in `users`)**:
   - `PlatformRole.CANDIDATE = "candidate"`
   - `PlatformRole.RECRUITER = "recruiter"` *(legacy/compatible `"hr"` and `"hiring_manager"` values are also accepted by `get_current_recruiter_membership`, `resolve_active_recruiter_membership`, and `is_authorized_org_user` in [security.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/core/security.py#L702-L855))*
   - `PlatformRole.ADMIN = "admin"` (**Platform Admin**)
2. **Organization Role (`OrganizationMembership.role` in `organization_memberships`)**:
   - `OrgRole.OWNER = "owner"` (HR organization creator/owner)
   - `OrgRole.ADMIN = "admin"` (**Organization Admin / HR Admin** — note: the codebase uses `OrgRole.ADMIN` for organization-level HR administration rather than a separate `"hr_admin"` identifier)
   - `OrgRole.RECRUITER = "recruiter"`
   - `OrgRole.HIRING_MANAGER = "hiring_manager"`

### `ORG_ROLE_PERMISSIONS` ([security.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/core/security.py#L59-L96))
- **`owner`:** `manage_organization`, `manage_organization_branding`, `manage_members`, `manage_settings`, `manage_jobs`, `manage_offers`, `evaluate_interviews`, `view_candidates`, `view_rankings`, `delete_jobs`
- **`admin` (Org / HR Admin):** Same set as `owner` **except** `manage_organization`
- **`recruiter`:** `manage_jobs`, `manage_offers`, `evaluate_interviews`, `view_candidates`, `view_rankings` *(does **not** grant branding, members, settings, or job deletion)*
- **`hiring_manager`:** `view_jobs`, `view_candidates`, `evaluate_interviews`, `view_rankings` *(read + interview evaluation only)*

---

## 2. Multi-Tenant Resolution & Authorization Dependencies

- **Platform Role Guard (`require_role(*roles)`)**: Verifies JWT signature, Redis revocation status, and `User.role` match.
- **Deterministic Organization Context (`get_current_recruiter_membership`)** ([security.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/core/security.py#L700-L747)):
  1. Validates explicit `X-Organization-Id` header or `organization_id` query param (`HTTP 400` if malformed UUID).
  2. Falls back to validated JWT `org_id` claim (`HTTP 403` if invalid).
  3. Auto-resolves **only** if the user holds a single membership; **fails closed (`HTTP 400`)** if a multi-org user omits org context. Platform `admin` without explicit org returns `(admin_user, None)` (`403` for non-admin without membership).
- **Org Role / Permission Guards (`require_org_role`, `require_org_permission`)**: Always pass for `User.role == "admin"` **except** endpoints like `POST/DELETE /api/recruiter/company/logo` and `GET /api/recruiter/candidates` that additionally require a resolved active `membership.organization_id` (`HTTP 400` if omitted by a Platform Admin).
- **Resource Ownership Checks:**
  - Candidates may read/modify only their own profiles, skills, resumes, avatars, consents, and applications (`candidate_id == current_user.id`).
  - HR candidate avatar endpoints (`GET /api/recruiter/candidates/{id}/avatar*`) require `view_candidates` permission **and** verify the candidate has at least one `Application` for a `Job` inside the caller's active `organization_id`.

---

## 3. Permissions Matrix

Legend: **Allowed** | **Denied** | **Conditional** *(requires active org membership/context or record ownership — see notes)* | **Not applicable**

| Feature / Resource | Candidate (`user.role=candidate`) | Recruiter (`org=recruiter`) | HR Admin / Owner (`org=admin`/`owner`) | Hiring Manager (`org=hiring_manager`) | Platform Admin (`user.role=admin`) |
|---|---|---|---|---|---|
| **Browse Active Public Jobs (`GET /api/jobs`)** | Allowed | Allowed | Allowed | Allowed | Allowed |
| **View Draft/Paused/Closed Org Jobs (`GET /api/jobs/{id}`, `/my`)** | Denied | Conditional *(own org job)* | Conditional *(own org job)* | Conditional *(own org job)* | Conditional *(explicit `X-Org-Id` / org auth)* |
| **Candidate Profile, Skills, Experience & Eligibility (`/api/candidate/profile*`, `/eligibility`)** | Conditional *(own profile)* | Denied | Denied | Denied | Allowed *(backend `require_role("candidate", "admin")`)* |
| **Upload / Manage Own Candidate Avatar (`/api/candidate/avatar*`)** | Conditional *(own avatar)* | Denied | Denied | Denied | Allowed *(backend `require_role("candidate", "admin")`)* |
| **Grant / Withdraw AI Consent (`v2.1`) (`/api/candidate/consent*`)** | Conditional *(own account; `_require_strict_candidate`)* | Denied | Denied | Denied | Denied |
| **GDPR Export (`GET /api/candidate/data-export`)** | Conditional *(own data)* | Denied | Denied | Denied | Allowed *(backend `require_role("candidate", "admin")`)* |
| **Delete Candidate Account (`DELETE /api/candidate/delete-account`)** | Conditional *(own candidate account)* | Denied | Denied | Denied | Denied *(requires `candidate` role)* |
| **Upload Resumes (`POST /api/resumes/upload`, `/candidate/resume`)** | Conditional *(own account)* | Denied | Denied | Denied | Allowed |
| **Download Private Resume (`GET /api/resumes/{id}/download`, `/ticket`, `/signed-url`)** | Conditional *(resume owner)* | Conditional *(applicant to own org job)* | Conditional *(applicant to own org job)* | Conditional *(applicant to own org job)* | Allowed |
| **Apply to Active Job (`POST /api/applications`)** | Conditional *(>=85% eligibility + Active job)* | Denied | Denied | Denied | Conditional *(if applying as user; candidate flow)* |
| **View / List Organization Applications (`/api/applications/job/{id}`, `/applications`)** | Conditional *(own applications only)* | Conditional *(own org jobs)* | Conditional *(own org jobs)* | Conditional *(own org jobs)* | Conditional *(scoped or global)* |
| **Advance Application Pipeline Status (`PATCH /api/applications/{id}/status`)** | Denied | Conditional *(own org application)* | Conditional *(own org application)* | Conditional *(any `get_current_recruiter_membership` caller)* | Conditional |
| **Create / Edit / Change Status of Jobs (`POST/PUT /api/jobs`, `PATCH /status`)** | Denied | Conditional *(own org)* | Conditional *(own org)* | Denied (`require_org_role("owner","admin","recruiter")`) | Conditional |
| **Permanently Delete Jobs (`DELETE /api/jobs/{id}`)** | Denied | Denied | Conditional *(own org `owner`/`admin`)* | Denied | Conditional |
| **View Applicant Pool & Candidate Avatars (`/api/recruiter/candidates*`)** | Denied | Conditional *(own org + candidate applied to org job)* | Conditional *(own org + applied candidate)* | Conditional *(own org + applied candidate)* | Conditional *(requires explicit `X-Organization-Id`)* |
| **View Leaderboard, AI Screenings & Overrides (`/api/rankings/*`, `/api/analysis/*`)** | Denied *(own score/transparency summary only)* | Conditional *(own org)* | Conditional *(own org)* | Conditional *(uses `get_current_recruiter_membership`)* | Conditional |
| **Schedule & Evaluate Interviews (`/api/interviews/*`)** | Conditional *(view own schedules)* | Conditional *(own org)* | Conditional *(own org)* | Conditional *(own org)* | Conditional |
| **Draft, Release Offers (`POST /api/offers*`) / Respond (`/offers/{id}/respond`)** | Conditional *(view & respond to own offers)* | Conditional *(own org HR actions)* | Conditional *(own org HR actions)* | Conditional *(uses `get_current_recruiter_membership`)* | Conditional |
| **Update Org Settings (`PATCH/PUT /api/recruiter/settings`)** | Denied | Denied | Conditional *(own org `owner`/`admin`)* | Denied | Conditional |
| **Manage Org Team & Invitations (`/api/recruiter/invitations*`, `/members*`)** | Denied | Denied | Conditional *(own org `owner`/`admin`)* | Denied | Conditional |
| **Upload / Delete Company Logo (`POST/DELETE /api/recruiter/company/logo`)** | Denied | Denied | Conditional *(own org `owner`/`admin`)* | Denied | Conditional *(requires explicit `X-Organization-Id`)* |
| **View Public Company Logo (`GET /api/organizations/{org_id}/logo`)** | Allowed | Allowed | Allowed | Allowed | Allowed |

---

## 4. Known Authorization Limitations & Gaps

1. **Broad `get_current_recruiter_membership` Endpoints:** Several HR routes in [applications.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/api/applications.py), [analysis.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/api/analysis.py), [rankings.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/api/rankings.py), [interviews.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/api/interviews.py), and [offers.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/api/offers.py) depend directly on `get_current_recruiter_membership` rather than fine-grained `require_org_permission(...)` (e.g., `manage_offers`, `evaluate_interviews`, `view_rankings`). Consequently, `hiring_manager` and `recruiter` pass the same dependency on those routes even though `ORG_ROLE_PERMISSIONS` distinguishes permissions like `manage_offers`.
2. **Frontend Route Guard Gap (`ProtectedRoute.jsx` & `App.jsx`):** [ProtectedRoute.jsx](file:///d:/Projects/cccccccc/HiringWala/src/components/auth/ProtectedRoute.jsx#L47-L54) and `PublicOnlyRoute` in [App.jsx](file:///d:/Projects/cccccccc/HiringWala/src/App.jsx#L58-L66) treat only `role === 'hr' || role === 'recruiter'` as HR portal roles; there are no dedicated `/admin/*` UI views or explicit frontend `hiring_manager` routing rules.
3. **Auth Identity Fallback (`User.role == "recruiter"` vs `org_role`):** On the UI, branding upload controls in `CompanyBrandingCard.jsx` check membership org role (`owner`/`admin` or platform `admin`), while server-side enforcement in `recruiter.py` remains authoritative.

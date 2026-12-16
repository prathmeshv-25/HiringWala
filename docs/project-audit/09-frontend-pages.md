# HiringWala — Frontend Architecture & Pages Inventory

## 1. Technical Architecture Overview

The HiringWala frontend (`src/`) is a **React 19 Single Page Application (SPA)** built with **Vite 8**:

- **Core Stack**: `react@^19.2.8`, `react-router-dom@^7.18.3`, Tailwind CSS v4 (`@tailwindcss/vite`), `lucide-react`, `recharts`, `three`, `@sentry/react`.
- **Linting & Tests**: `oxlint` (`npm run lint`, currently failing on `src/components/layout/Header.jsx:19` hook-in-try/catch error) and Node built-in `node --test` (`npm test`, `135` passing tests across `11` test files).
- **HTTP Client (`src/config/api.js`)**: Native `fetch()` wrapper (`apiFetch`) with URL normalization (`normalizeApiBase`, `getApiUrl`), automatic `Authorization: Bearer <token>` and `X-Organization-Id` injection, transparent `401` refresh-token rotation retry, and `'hw:auth-expired'` CustomEvent dispatch if refresh fails.
- **State & Real-Time Contexts**:
  - `AuthContext.jsx`: Session restoration via `/api/users/me`, login/signup/logout flows, organization switching, and `'hw:auth-expired'` listener that immediately clears stale React profile state on token expiry.
  - `DataContext.jsx`: Shared workspace state and API synchronization.
  - `WebSocketContext.jsx` + `src/utils/websocketClient.js` + `src/utils/websocketUrl.js`: Protocol-safe WebSocket URL derivation (`wss:` on HTTPS to prevent Mixed Content), single-use ticket negotiation (`POST /api/ws/ticket`), bounded exponential reconnect backoff (`1s` -> `10s`, max `10` attempts, `onReconnectExhausted`), manual `reconnect()`, stale socket handler teardown on `disconnect()`, notification deduplication (`seenNotificationIdsRef`), and cleanup on logout/unmount.

```text
src/
├── App.jsx                                  # Routes, PublicOnlyRoute, ProtectedRoute & consolidated HR redirects
├── main.jsx                                 # App mount, ErrorBoundary & context providers
├── config/
│   ├── api.js                               # normalizeApiBase, getApiUrl, apiFetch (401 refresh + hw:auth-expired)
│   ├── sentry.js                            # @sentry/react setup with scrubbing
│   └── firebase.js
├── context/
│   ├── AuthContext.jsx                      # Auth session, org switcher & auth-expired sync
│   ├── DataContext.jsx                      # Cached recruitment domain helpers
│   └── WebSocketContext.jsx                 # Real-time event bus & notification state
├── components/
│   ├── auth/ProtectedRoute.jsx              # Role-based route guard (`candidate` vs `hr`)
│   ├── common/ErrorBoundary.jsx             # Global crash fallback UI
│   ├── notifications/NotificationPopover.jsx
│   ├── layout/                              # CandidateLayout, CandidateNav, HRLayout, Sidebar, Header
│   ├── jobs/                                # JobCard, JobFilters, JobForm, JobTable
│   ├── candidate/                           # ResumeScoreCard, TransparencyReportModal, CandidateAvatarModal
│   ├── hr/                                  # CompanyBrandingCard, CompanyLogoModal
│   ├── rankings/                            # CandidateDetailsSection
│   ├── landing/                             # LandingNavbar, Hero, HeroTalentVisual, TalentGlobe, HowItWorks, FeaturedJobs, Stats, Testimonials, Footer
│   └── ui/                                  # Avatar, CompanyLogo, Badge, Button, Card, EmptyState, Input, LoadingState, Modal, ProgressBar, ProgressRing, Select, Table, Tabs, Textarea, Toast, Tooltip
├── utils/
│   ├── websocketClient.js                   # Ticket-based WS client with bounded backoff
│   ├── websocketUrl.js                      # Dynamic ws:// vs wss:// builder (never puts tokens in URL)
│   ├── ranking.js                           # Dense ranking engine + score & salary formatting helpers
│   ├── profileCompleteness.js               # Frontend 85% completeness calculator matching backend weights
│   ├── candidateDetails.js                  # Structured candidate detail extraction helpers
│   ├── avatarCrop.js, avatarSync.js         # Client crop/zoom geometry & in-memory AuthContext avatar sync
│   ├── companyBranding.js, companyLogoCache.js, logoCrop.js # Branding permissions, bounded 404 cache & logo crop/zoom
│   └── aiScoring.js, helpers.js, storage.js
└── pages/
    ├── LandingPage.jsx, CandidateLogin.jsx, CandidateSignup.jsx, HRLogin.jsx, HRSignup.jsx
    ├── auth/AcceptInvitation.jsx            # Token-based org invitation onboarding (`/invite/:token`)
    ├── candidate/                           # 8 Candidate pages
    └── hr/                                  # 10 HR pages
```

---

## 2. Public & Auth Routes (`src/App.jsx`)

- `/` -> `LandingPage.jsx`
- `/candidate/login`, `/candidate/signup` -> Wrapped in `PublicOnlyRoute` (no demo-login buttons or bypasses)
- `/hr/login`, `/hr/signup` -> Wrapped in `PublicOnlyRoute` (HR signup captures company details and creates organization owner)
- `/invite/:token` -> `AcceptInvitation.jsx` (validates invitation token via `GET /api/invitations/{token}` and accepts via `POST /api/invitations/{token}/accept`)

---

## 3. Candidate Portal (`/candidate/*`, `ProtectedRoute requiredRole="candidate"`)

| Route | Component | Capabilities |
|---|---|---|
| `/candidate/dashboard` | `CandidateDashboard.jsx` | Application summary stats, interview schedule highlights, 85% profile alert |
| `/candidate/jobs` | `CandidateJobs.jsx` | Filterable job board with eligibility indicators |
| `/candidate/jobs/:id` | `CandidateJobDetail.jsx` | Detailed job description, required/preferred skills, salary (LPA formatting), apply entry |
| `/candidate/apply/:jobId` | `CandidateApplyJob.jsx` | Application form (cover letter, expected CTC, notice period) + 85% completion gate |
| `/candidate/applications` | `CandidateApplications.jsx` | Per-job status progression timeline, screening transparency report, withdraw action *(known bug: `"View PDF"` link at `L814-822` uses bare `<a href>` without Bearer/ticket auth)* |
| `/candidate/interviews` | `CandidateInterviews.jsx` | Scheduled interview rounds, formats, and meeting links |
| `/candidate/offers` | `CandidateOffers.jsx` | Offer review and accept/decline submission (`POST /api/offers/{id}/respond`) |
| `/candidate/profile` | `CandidateProfile.jsx` | 85% ring gauge, optional profile photo upload/crop/zoom (`CandidateAvatarModal`), resume upload/re-extract, personal info, skills, experience, projects, certifications *(GDPR export/consent/erasure APIs are backend-only; UI controls are not yet wired in `src/`)* |

---

## 4. Recruiter / HR Portal (`/hr/*`, `ProtectedRoute requiredRole="hr"`)

| Route | Component | Capabilities |
|---|---|---|
| `/hr/dashboard` | `HRDashboard.jsx` | Organization pipeline KPIs and activity feed |
| `/hr/jobs` | `HRJobs.jsx` | Job inventory with status controls and typed `"close"` / `"delete"` confirmations |
| `/hr/jobs/create`, `/hr/jobs/edit/:id` | `HRCreateJob.jsx` | Structured job builder with skills, salary range, experience, and authorization settings |
| `/hr/candidates` | `HRCandidates.jsx` | Organization applicant pool, extraction insights, status filters |
| `/hr/candidates/:id` | `HRCandidateDetail.jsx` | Dedicated candidate detail view using ticket-based authenticated resume downloads (no JWT query params) |
| `/hr/rankings` | `HRRankings.jsx` | Dense ranking leaderboard (`#1, #1, #2`), AI + experience sorting, semantic match breakdown, auditable override modal, shortlist/reject decisions |
| `/hr/interviews` | `HRInterviews.jsx` | Interview scheduling and live scoring rubric evaluation |
| `/hr/offers` | `HROffers.jsx` | Formal offer drafting, release, and tracking |
| `/hr/profile` | `HRProfile.jsx` | Recruiter & company profile management, multi-org context switching, Company Branding logo upload/crop/zoom/remove (`owner`/`admin`) |
| `/hr/settings` | `HRSettings.jsx` | Persisted workspace settings (`PATCH /api/recruiter/settings`) and team invitation/member controls |

Legacy routes `/hr/resume-processing`, `/hr/ai-matching`, and `/hr/analytics` cleanly redirect (`<Navigate replace />`) to `/hr/candidates`, `/hr/rankings`, and `/hr/dashboard`.

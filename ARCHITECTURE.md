# HiringWala Unified Architecture & Engineering Specification

## 1. Executive Summary

HiringWala unifies a **React 19 candidate and HR SPA** with an **asynchronous FastAPI backend, multi-format resume parsing pipeline, explainable three-layer + semantic scoring engine, Redis real-time & caching layer, and normalized PostgreSQL/SQLAlchemy 2.0 database**.

### Key Architectural Characteristics

| Dimension | Implementation |
|---|---|
| **Frontend Portal** | React 19 + Vite 8 + React Router 7 + Tailwind CSS 4 SPA (`src/`) with role-based route guards and real-time WebSocket updates |
| **Backend Framework** | FastAPI (`0.115+`) + Pydantic v2 + SQLAlchemy 2.0 + Uvicorn ASGI |
| **Authentication & Sessions** | PyJWT HS256 access/refresh tokens with refresh rotation, `Argon2id` password hashing (`argon2-cffi`), Redis token revocation (`AUTH_STRICT_REVOCATION`), and no demo-login endpoints |
| **Tenancy Boundary** | Strict organization membership & RBAC scoping (`Organization`, `OrganizationMembership`, `OrganizationInvitation`) verified per request and over WebSockets |
| **Resume Parsing** | Multi-format pipeline (`pdfplumber` -> `python-docx` -> `pytesseract` + `pdf2image` OCR fallback -> Gemini LLM / heuristic extractor) |
| **AI & Semantic Scoring** | 3-layer explainable scoring (Eligibility -> 40/30/20/10 weighted fit -> TF-IDF + optional Gemini `pgvector` section embeddings) with mandatory human-in-the-loop governance |
| **Database & Transactions** | 25 SQLAlchemy 2.0 tables managed via 16 Alembic revisions (`0001`–`0016`); routes own atomic `commit`/`rollback` boundaries while helpers flush without independent commits |
| **Real-Time Transport** | Short-lived single-use WS ticket exchange (`POST /api/ws/ticket`), short-lived DB sessions per WS operation, Redis Pub/Sub (`hw:ws:*`) multi-instance broadcast, bounded frontend reconnect |
| **File Storage & Erasure** | Supabase Private Storage (`resumes`, `avatars`, `organization-logos`) with `APP_ENV=production` fail-closed `503` guard; local private storage in dev/test; Pillow image sanitization, magic-byte checks, single-use download tickets, and durable `deletion_worker` + `embedding_worker` |
| **Data Governance & Monitoring** | Sensitive-key-scrubbed audit logging with trusted-proxy client IP extraction, versioned `v2.1` Gemini AI consent (`Consents`), data export/erasure APIs, Sentry scrubbing, and structured request-ID logging |

---

## 2. System Flow

```text
React Candidate / HR SPA (Vite + React 19 + Tailwind CSS 4)
  ├─ HTTP Bearer JWT + auto refresh / `hw:auth-expired` sync (`src/config/api.js`)
  └─ WebSocket via single-use ticket (`POST /api/ws/ticket` -> `/api/ws?ticket=...`)
            │
            ▼
Nginx Reverse Proxy (`nginx.conf` / `nginx.ssl.conf.template`, edge TLS & CSP/HSTS)
            │
            ▼
FastAPI Server (`backend/app/main.py`: RBAC, Tenant Isolation, Rate Limiting, Security Headers)
            │
            ├──────────────────────────────┬─────────────────────────────┐
            ▼                              ▼                             ▼
PostgreSQL (+pgvector) / SQLite    Redis 7 (`redis.asyncio`)     Private Storage & Workers
(25 Tables, Alembic 0001..0016)    ├─ Cache-aside (dashboard,    (Supabase Buckets: resumes,
                                   │  jobs, orgs, semantic)       avatars, organization-logos)
                                   ├─ Revocation (`auth:revoked:`) + `deletion_worker`
                                   ├─ Rate limits & single-use     + `embedding_worker`
                                   │  WS/download tickets (`rdt_`, `wst_`)
                                   └─ Pub/Sub (`hw:ws:user:*`, `hw:ws:org:*`)
            │
            ▼
Resume Parsing & Embedding Pipeline
  ├─ PDF (`pdfplumber`) -> DOCX (`python-docx`) -> OCR (`pytesseract`)
  ├─ Gemini LLM (`gemini-2.5-flash`) or regex heuristic extractor
  └─ Non-destructive profile prefill + section embeddings (`gemini-embedding-2`, 768 dims)
            │
            ▼
Three-Layer Explainable Scoring + Dense Ranking
  ├─ Layer 1: Deterministic eligibility checks (Auth, Location, Min Exp, Mandatory Skills)
  ├─ Layer 2: Explainable match score (Skills 40%, Exp 30%, Edu 20%, Other 10%)
  ├─ Layer 3: Semantic similarity (TF-IDF N-gram cosine + optional section embedding signal)
  └─ Dense Ranking (`1, 1, 2, 3, 3, 4`) + Auditable Recruiter Override -> Interviews -> Offers
```

---

## 3. Core Data Model (25 Relational Tables across 16 Model Modules)

1. **`organizations`**: Multi-tenant workspaces (`id`, `name`, `slug`, `website`, `industry`, `plan`, `logo_url`, `logo_storage_*` metadata from Migration `0016`, JSON/JSONB `settings`).
2. **`organization_memberships`**: User-to-organization RBAC links (`organization_id`, `user_id`, `role: owner | admin | recruiter | hiring_manager`, `job_title`, `settings`).
3. **`organization_invitations`**: Single-use expiring team member invitations (`organization_id`, `email`, `role`, `token`, `expires_at`, `accepted_at`, `status`).
4. **`users`**: Platform accounts (`id`, `email`, `password_hash` Argon2id, `firebase_uid`, `full_name`, `role: candidate | recruiter | hiring_manager | admin`, `phone`, `avatar_url`, `avatar_storage_*` metadata from Migration `0014`, `is_active`, `is_verified`, `settings`).
5. **`candidate_profiles`**: Candidate profile details (`summary`, `total_experience_years`, `college`, `degree`, `graduation_year`, `education_summary`, `location`, `work_authorization`, `experience_data`, `projects_data`, `certifications_data`, `manually_edited_fields`, `date_of_birth`, `gender`, `languages`).
6. **`skills`**: Canonical normalized skill taxonomy (`name`, `normalized_name`, `category`).
7. **`candidate_skills`**: Candidate skill associations (`candidate_profile_id`/`candidate_id`, `skill_id`, `proficiency_level`, `years_experience`, `source`).
8. **`job_skills`**: Normalized job skill requirements (`job_id`, `skill_id`, `is_required`, `weight`).
9. **`resumes`**: Resume metadata, private storage pointers, hashes, extraction status/confidence, `raw_text`, `parsed_data`, `is_primary`.
10. **`resume_versions`**: Versioned history of candidate resume uploads.
11. **`jobs`**: Organization-scoped job postings (`organization_id`, requirements, compensation, `status: Draft | Active | Paused | Closed`).
12. **`applications`**: Per-job candidate applications (`job_id`, `candidate_id`, `resume_id`, `status`, `cover_letter`, `expected_ctc`, `notice_period`, `ai_score`, `skill_match_score`, `resume_score`, `interview_score`, `final_score`, `ranking_position`, `analysis_data`).
13. **`screenings`**: Detailed 3-layer screening results, eligibility gates, strengths/gaps, review flags, and auditable `recruiter_override` fields.
14. **`screening_skill_results`**: Per-skill match breakdown (`matched | partial | missing`, evidence, score).
15. **`interviews`**: Scheduled interview rounds (`round_name`, `round_type`, `scheduled_at`, `duration_minutes`, `meeting_link`, `status`).
16. **`interview_evaluations`**: Structured panel rubrics (`technical_score`, `communication_score`, `problem_solving_score`, `overall_score`, `recommendation`).
17. **`offers`**: Compensation offers (`designation`, `offered_salary`, `currency`, `joining_date`, `expiry_date`, `status: draft | sent | accepted | rejected | expired`, `candidate_notes`).
18. **`notifications`**: Persistent in-app notifications (`user_id`, `title`, `message`, `type`, `link`, `is_read`).
19. **`audit_logs`**: Immutable audit trail with scrubbed `details` JSON and trusted-proxy `ip_address` (`action`, `entity_type`, `entity_id`, `organization_id`, `user_id`).
20. **`consents`**: Candidate data processing and AI screening consent records (`consent_type`, `policy_version`, `provider_scope='gemini'`, `embedding_enqueue_status`, `granted_at`, `revoked_at`).
21. **`retention_policies`**: Organization retention and erasure policy configuration.
22. **`storage_deletion_jobs`**: Durable retry queue (`resource_type`: `resume` | `avatar` | `organization_logo`) for asynchronous deletion of orphaned/erased files across Supabase Storage and local disks (processed by `deletion_worker`).
23. **`resume_section_embeddings`**: Section-level `Vector(768)` (`pgvector`, JSON variant on SQLite) embeddings per resume section and model.
24. **`job_section_embeddings`**: Section-level `Vector(768)` embeddings per job specification section.
25. **`embedding_jobs`**: Durable lease- and retry-tracked queue (`claim_token`, `claim_generation`, `lease_expires_at`, `infra_retry_count`) for asynchronous resume and job embedding generation (processed by `embedding_worker`).

---

## 4. Three-Layer Explainable AI & Semantic Scoring

### Layer 1: Deterministic Eligibility Checks
- **Work Authorization Check**: Validates declared candidate authorization against job legal requirements.
- **Location & Remote Policy**: Compares candidate location against job site/remote requirements.
- **Experience Minimum Threshold**: Flags or blocks when candidate experience falls below mandatory requirements.
- **Mandatory Skills**: Verifies explicitly required skills.
- When `eligibility.passed` is `False`, `overall_score` is capped (`<= 35.0`) and `needs_human_review` is set so unrelated points never bypass mandatory gates.

### Layer 2: Explainable Weighted Match (0–100)
- **Skills Match (`settings.skills_weight`, 40%)**: Exact normalized match, synonym matching, and partial overlap.
- **Experience Score (`settings.experience_weight`, 30%)**: Ratio of candidate experience to role minimum.
- **Education Score (`settings.education_weight`, 20%)**: Degree hierarchy comparison.
- **Other Evidence (`settings.other_weight`, 10%)**: Additional profile evidence baseline.

### Layer 3: Semantic Similarity Supporting Signal
- Computes TF-IDF unigram/bigram cosine similarity (`semantic_matcher.py`) plus optional `pgvector` / Gemini dense section similarity (`semantic_matching_service.py`).
- Operates in `shadow` mode by default (`SEMANTIC_MATCHING_SHADOW_MODE=true`, `SEMANTIC_MATCHING_ENABLED=false`) so vector embeddings are computed and surfaced as inspectable evidence without altering baseline scores until explicitly enabled.

### Human Decision Sovereignty & Dense Ranking
- **Composite Leaderboard Score**:
  - Pre-interview: `(0.40 * skill + 0.30 * resume) / 0.70`
  - Post-interview: `(0.40 * skill) + (0.30 * resume) + (0.30 * interview)`
- **Dense Ranking**: Epsilon-aware (`1e-9`) ranking `1, 1, 2, 3, 3, 4` with deterministic secondary sorting by candidate name and ID.
- **Auditable Override**: Recruiters can set custom scores with mandatory justification notes logged to `audit_logs`.

---

## 5. Security, Transaction Integrity & Multi-Instance Reliability

- **Cryptographic Authentication**: PyJWT HS256 access/refresh tokens (`jti` claim, strict `SECRET_KEY` validation in production) + `Argon2id` password hashes + Redis token revocation (`AUTH_STRICT_REVOCATION=true`).
- **Transaction Boundaries**: Reusable helpers (`record_audit_log`, `create_notification`) never call `db.commit()` independently; endpoint handlers commit or roll back atomically and fire WebSocket broadcasts and Redis cache invalidations strictly post-commit.
- **WebSocket Lifecycle**: Connections authenticate via single-use `wst_*` tickets (`POST /api/ws/ticket`), open short-lived DB sessions only during handshake and individual DB actions (`mark_read`, `get_unread_notifications`, `refresh_missed_events`), reject malformed frames and unauthorized subscription attempts (`FORBIDDEN_SUBSCRIPTION`), and scale across workers via Redis Pub/Sub (`hw:ws:*`).
- **Private Storage & Durable Deletion**: Resumes stored outside the web root with `%PDF-` / `PK\x03\x04` magic-byte checks, authorized downloads (Bearer or single-use `rdt_*` ticket), and isolated `deletion_worker` cleanup (`cap_drop: [ALL]`, `no-new-privileges:true`, dedicated `worker_net` in production Compose).
- **GDPR & Privacy Controls**: Consent tracking (`POST /api/candidate/consent`), full data export (`GET /api/candidate/data-export`), right to erasure (`DELETE /api/candidate/delete-account`), and recursive secret scrubbing in audit logs and Sentry events.

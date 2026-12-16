# HiringWala — Database Models Reference

## 1. Overview

All ORM models reside in `backend/app/db/models/` and use **SQLAlchemy 2.0** typed declarative mappings (`Mapped` / `mapped_column`) across **25 tables** defined in 16 domain model modules (`__init__.py` exports all models). Production schema evolution is managed exclusively through **Alembic migrations** (`0001`–`0016`).

Common conventions across tables:
- **UUID v4 primary keys**: `GUID()` type decorator (`app/db/models/base.py`) providing native PostgreSQL UUID storage and portable SQLite compatibility.
- **Timestamps**: `TimestampMixin` adds timezone-aware `created_at` and `updated_at` columns.
- **Cross-DB JSON / Vectors**: Settings columns use `JSON().with_variant(postgresql.JSONB(), "postgresql")`; embedding columns use `pgvector` `Vector(768).with_variant(JSON, "sqlite")`.

---

## 2. Complete Table Inventory (25 Tables)

| Domain | Tables | Source Module(s) |
|---|---|---|
| **Tenancy & Access** | `organizations`, `organization_memberships`, `organization_invitations` | `organization.py` |
| **Users & Candidate Profile** | `users`, `candidate_profiles` | `user.py`, `candidate_profile.py` |
| **Skills Taxonomy** | `skills`, `candidate_skills`, `job_skills` | `skill.py` |
| **Resumes & Versioning** | `resumes`, `resume_versions` | `resume.py` |
| **Jobs & Applications** | `jobs`, `applications` | `job.py`, `application.py` |
| **AI Screening** | `screenings`, `screening_skill_results` | `screening.py` |
| **Interviews & Offers** | `interviews`, `interview_evaluations`, `offers` | `interview.py`, `offer.py` |
| **Messaging & Governance** | `notifications`, `audit_logs`, `consents`, `retention_policies` | `notification.py`, `audit_log.py`, `consent.py` |
| **Durable Storage & Vectors** | `storage_deletion_jobs`, `resume_section_embeddings`, `job_section_embeddings`, `embedding_jobs` | `storage_deletion_job.py`, `embedding.py` |

---

## 3. Core Entity Relationships

```text
organizations ──┬──< organization_memberships >── users
                ├──< organization_invitations ─── (inviter -> users)
                ├──< audit_logs
                └──< jobs ──┬──< job_skills >── skills
                            ├──< job_section_embeddings
                            └──< applications >── users
                                   ├── resumes ──┬──< resume_versions
                                   │             └──< resume_section_embeddings
                                   ├── screenings ──< screening_skill_results
                                   ├──< interviews ──< interview_evaluations
                                   └──< offers

users ──┬── candidate_profiles ──< candidate_skills >── skills
        ├──< notifications
        └──< consents

Independent durable queues:
- `retention_policies` (1:1 per organization)
- `storage_deletion_jobs` (pending/retry cleanup surviving deleted resumes/users)
- `embedding_jobs` (pending/retry queue targeting resume or job UUIDs)
```

---

## 4. Key Table Columns & Recent Additions

### 4.1 `users` (`user.py`)
| Column | Type | Description |
|---|---|---|
| `id` | `GUID` PK | Primary identifier |
| `email` | `String(255)` UNIQUE | Normalized login email |
| `password_hash` | `String(255)` nullable | `Argon2id` hash (backward-compatible verification for PBKDF2/SHA-256) |
| `firebase_uid` | `String(128)` nullable | Legacy Firebase identifier |
| `full_name` | `String(255)` | Display name |
| `role` | `String(50)` | `candidate`, `recruiter`, `hiring_manager`, `admin` |
| `phone` / `avatar_url` | `String(50)` / `String(500)` | Contact metadata (do not store temporary signed URLs in `avatar_url`) |
| `avatar_storage_*`, `avatar_mime_type`, `avatar_file_size`, `avatar_updated_at` | `String` / `Integer` / `DateTime` | Nullable private avatar storage metadata (`avatar_storage_path`, `avatar_storage_provider`, `avatar_storage_bucket`, Migration `0014`) |
| `is_active` / `is_verified` | `Boolean` | Active state and email verification flag (Migration `0008`, alias `email_verified`) |
| `settings` | `JSON / JSONB` | User-level recruiter preferences (Migration `0007`) |

### 4.2 `organizations`, `organization_memberships`, `organization_invitations` (`organization.py`)
- `organizations`: Tenant metadata (`name`, `slug`, `website`, `industry`, `plan`, `logo_url`, JSON/JSONB `settings` added in Migration `0007`, plus nullable `logo_storage_path`, `logo_storage_provider`, `logo_storage_bucket`, `logo_mime_type`, `logo_file_size`, `logo_updated_at` added in Migration `0016`).
- `organization_memberships`: Unique `(organization_id, user_id)` with `role` (`owner | admin | recruiter | hiring_manager`), `job_title`, and JSON/JSONB `settings`.
- `organization_invitations`: Single-use expiring invitations (`email`, `role`, `token` UNIQUE, `expires_at`, `accepted_at`, `revoked_at`, `status: pending | accepted | expired | revoked`).

### 4.3 `candidate_profiles` (`candidate_profile.py`)
- Core fields: `user_id` UNIQUE FK, `headline`, `summary`, `total_experience_years`, `education_summary`, `location`, `work_authorization`, `college`, `degree`, `graduation_year`, `linkedin_url`, `github_url`, `portfolio_url`.
- Structured JSON text sections: `experience_data`, `projects_data`, `certifications_data`, `manually_edited_fields` (Migration `0004`).
- Personal info (Migration `0005`): `date_of_birth`, `gender`, `languages`.

### 4.4 `jobs` & `applications` (`job.py`, `application.py`)
- `jobs`: Tenant-scoped (`organization_id`), indexed by `(organization_id, status)` and `(status, created_at)`, storing requirements, skills, salary band, and status (`Draft | Active | Paused | Closed`).
- `applications`: Unique `(job_id, candidate_id)` so candidate pipeline status (`applied` -> `under_review` -> `screening` -> `shortlisted` -> `interview_scheduled` -> `interview_done` -> `offered` -> `hired | rejected | withdrawn`) is strictly per-application. Includes `cover_letter`, `expected_ctc`, `notice_period` (Migration `0006`), cached score columns (`ai_score`, `skill_match_score`, `resume_score`, `interview_score`, `final_score`, `ranking_position`), and JSON `analysis_data`.

### 4.5 `resumes`, `screenings`, `interviews`, `offers`
- `resumes` (`resume.py`): Private storage metadata (`storage_path`, `storage_provider`, `storage_bucket`), `sha256_hash`, extraction telemetry (`extraction_status`, `extraction_method`, `extraction_confidence`, `raw_text`, `parsed_data`), and `is_primary`.
- `screenings` & `screening_skill_results` (`screening.py`): 3-layer scores (`overall_score`, `skills_score`, `experience_score`, `education_score`, `semantic_score`), eligibility gates (`eligibility_passed`, `eligibility_reasons`), confidence review flags, explainable `strengths` / `gaps`, and auditable `recruiter_override` fields.
- `interviews` & `interview_evaluations` (`interview.py`): Scheduled rounds plus rubric scores (`technical_score`, `communication_score`, `problem_solving_score`, `overall_score`, `recommendation`).
- `offers` (`offer.py`): Compensation terms (`designation`, `offered_salary`, `salary_numerical`, `currency`, `joining_date`, `expiry_date`, `offer_letter_text`, `status: draft | sent | accepted | rejected | expired`, `candidate_notes`).

### 4.6 Governance, Durable Cleanup & Vector Embeddings
- `audit_logs` (`audit_log.py`): Immutable operational trail (`action`, `entity_type`, `entity_id`, `organization_id`, `user_id`, `ip_address[:100]`, `user_agent[:500]`, secret-scrubbed `details` JSON).
- `notifications` (`notification.py`): User notifications indexed on `(user_id, is_read)`.
- `consents` & `retention_policies` (`consent.py`): Versioned processing consents (`consent_type`, `agreed`, `policy_version`, `provider_scope='gemini'`, `embedding_enqueue_status`, `ip_address`, `granted_at`, `revoked_at`; Migrations `0011`–`0013`) and org retention configuration.
- `storage_deletion_jobs` (`storage_deletion_job.py`, Migrations `0009` & `0015`): Durable storage cleanup queue (`storage_provider`, `storage_path`, `storage_bucket`, `resource_type`, `job_status`, `retry_count`, `max_retries`, `next_retry_at`, `last_error`) that persists independently after candidate/resume/logo deletion.
- `resume_section_embeddings`, `job_section_embeddings`, `embedding_jobs` (`embedding.py`, Migrations `0010` & `0013`): `pgvector` `Vector(768)` embeddings keyed by `(entity_id, section_type, chunk_index, model_name)` and `content_hash`, paired with a retryable `EmbeddingJob` queue supporting `claim_token` / `claim_generation` / `lease_expires_at` leases and `infra_retry_count` / `last_failure_kind`.

---

## 5. Alembic Migration History (`backend/alembic/versions/`)

| Version | Revision ID | Description |
|---|---|---|
| `0001` | `d16c98dd92ad` | Initial normalized relational schema |
| `0002` | `1c4d592f39ad` | `organization_invitations` table |
| `0003` | `3e7c8b9d01ef` | Resume storage provider and bucket columns |
| `0004` | `4f8a1c2d3e4b` | Structured candidate profile sections (`experience_data`, `projects_data`, `certifications_data`, etc.) |
| `0005` | `5a9b2c3d4e5f` | Candidate personal info (`date_of_birth`, `gender`, `languages`) |
| `0006` | `6b1c2d3e4f5a` | Application details (`expected_ctc`, `notice_period`) |
| `0007` | `7c2d3e4f5a6b` | Recruiter settings persistence (`settings` JSON/JSONB on `organizations`, `organization_memberships`, `users`) |
| `0008` | `8d3e4f5a6b7c` | `users.is_verified` column |
| `0009` | `9e4f5a6b7c8d` | `storage_deletion_jobs` table and retry indexes |
| `0010` | `a1b2c3d4e5f6` | `pgvector` extension (`postgresql`) + `resume_section_embeddings`, `job_section_embeddings`, `embedding_jobs` |
| `0011` | `b2c3d4e5f6a7` | `consents.provider_scope`, `consents.granted_at`, `ix_consents_user_type_created` |
| `0012` | `c3d4e5f6a7b8` | Gemini-only `consents.provider_scope` server default |
| `0013` | `d4e5f6a7b8c9` | `embedding_jobs` lease/infra-retry columns & `consents.embedding_enqueue_status` |
| `0014` | `e5f6a7b8c9d0` | `users` nullable avatar storage metadata columns |
| `0015` | `f6a7b8c9d0e1` | `storage_deletion_jobs.resource_type` column & index |
| `0016` | `a7b8c9d0e1f2` | `organizations` nullable company logo storage metadata columns |

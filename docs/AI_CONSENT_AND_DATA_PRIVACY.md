# HiringWala — AI Consent & Data Privacy Architecture

**Last Verified:** 2026-12-15  
**Primary Source Files:** [consent_service.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/services/consent/consent_service.py), [consent.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/db/models/consent.py), [candidate.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/api/candidate.py), [resumes.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/api/resumes.py), [storage_service.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/services/storage/storage_service.py), [deletion_worker.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/services/storage/deletion_worker.py), [audit_service.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/services/audit/audit_service.py), [sentry.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/core/sentry.py).

> **Important Honest Scope Note:** This document describes technical controls actually implemented in HiringWala code. It does **not** certify legal or regulatory compliance (such as GDPR or local data-protection audits), which requires organizational policies and legal review beyond code controls.

---

## 1. Third-Party AI Processing Consent (`v2.1`)

### Policy & Provider Scope
- **Policy Constant:** `CURRENT_AI_CONSENT_POLICY_VERSION = "2.1"` ([consent_service.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/services/consent/consent_service.py#L30)).
- **Consent Types:** `third_party_ai_processing` and `data_processing` (`Consent.consent_type`; legacy types `ai_screening` and `third_party_llm` are mapped/handled in `LEGACY_AI_CONSENT_TYPES`).
- **Gemini-Only External Provider Scope:** `DEFAULT_AI_PROVIDER_SCOPE = "gemini"`, `ALLOWED_PROVIDER_SCOPES = frozenset({"gemini"})`. `_normalize_provider_scope()` and `config.Settings.validate_llm_provider()` reject `openai`, `anthropic`, `groq`, and any unapproved provider (Migrations `0011`–`0012`).

### Fail-Closed Enforcement & Non-AI Fallback
- External Gemini resume extraction (`gemini-2.5-flash`) and dense section embeddings (`gemini-embedding-2`) are strictly **opt-in** and never run without an active `v2.1` consent (`agreed=True`, `revoked_at IS NULL`, `provider_scope='gemini'`).
- Database verification failures raise `ConsentVerificationError` and block external AI processing (fail closed).
- **Transaction & Lock Ordering:** Before external Gemini I/O, handlers/workers call `ConsentService.end_clean_read_transaction()` so no DB transaction stays open across network calls. Before persisting results, handlers acquire a candidate `users.id` row lock (`SELECT ... FOR UPDATE` on PostgreSQL) and re-verify active consent.
- **Zero Lockout on Refusal/Withdrawal:** When AI consent is absent or withdrawn, candidates can still upload resumes, complete profiles (`85%` eligibility), apply for jobs, and receive local deterministic regex/heuristic extraction (`heuristics.py`) + TF-IDF scoring without sending data to Google Gemini.

### Consent Record Schema & Timestamps (`consents`)
Defined in [consent.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/db/models/consent.py#L10-L35):
- `user_id` (FK `users.id`, `ON DELETE CASCADE`)
- `consent_type`, `agreed`, `policy_version` (column default `"1.0"`; active AI grant enforces `"2.1"`), `provider_scope` (`"gemini"`)
- `embedding_enqueue_status` (`"not_applicable"` / durable outbox tracking from Migration `0013`)
- `ip_address` (resolved via trusted proxy `get_client_ip(request)`), `granted_at`, `revoked_at`, `created_at`, `updated_at`

### Consent APIs vs. Frontend Gap

| Capability | Backend Implementation (`candidate.py`) | Frontend (`src/`) Status |
|---|---|---|
| **View Consent Status & Disclosure** | `GET /api/candidate/consent` (**IMPLEMENTED**, strict candidate auth) | **MISSING** (`0` references in `src/`) |
| **Grant Consent & Schedule Embeddings** | `POST /api/candidate/consent` (**IMPLEMENTED**; durable outbox commits consent first even if scheduling defers) | **MISSING** (`0` references in `src/`) |
| **Withdraw Consent & Purge Embeddings** | `POST /api/candidate/consent/withdraw` and `DELETE /api/candidate/consent/{consent_type}` (**IMPLEMENTED**; clears `ResumeSectionEmbedding`, cancels pending `EmbeddingJob`s, invalidates Redis `sem_match:*` caches, records audit log) | **MISSING** (`0` references in `src/`) |

---

## 2. Personal Information & Resume Processing

- **Private Profile PII Protection:** Candidate `date_of_birth` and `gender` (Migration `0005`) are excluded from AI screening, ranking formulas, and recruiter candidate scoring.
- **De-Identification Before Section Embeddings:** `prepare_resume_sections()` (`embedding_pipeline.py`) strips PII before chunking resume sections (`summary`, `skills`, `experience`, `projects`, `education`, `certifications`) for `gemini-embedding-2`.
- **Avatar Image Sanitization:** Uploaded candidate photos and organization logos undergo strict binary inspection (`JPEG`, `PNG`, `WEBP` `<= 5 MB`, SVG/GIF rejection, decompression-bomb pixel/dimension limits) and EXIF/GPS/XMP metadata removal via `Pillow` before WebP re-encoding ([avatar_image_service.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/services/storage/avatar_image_service.py)).

---

## 3. Data Retention (`RetentionPolicy`)

- **Database Schema (`IMPLEMENTED`):** [consent.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/db/models/consent.py#L37-L46) defines `retention_policies` (`organization_id`, `retention_days=365`, `auto_delete_resumes=False`, `anonymize_on_delete=True`).
- **Runtime Enforcement (`NOT IMPLEMENTED / PLANNED`):** Repository search confirms **no** FastAPI endpoint, scheduled job, or worker currently reads `retention_policies` or automatically purges expired resumes after `retention_days`.

---

## 4. Personal Data Export (`GET /api/candidate/data-export`)

- **Backend Status:** `IMPLEMENTED` ([candidate.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/api/candidate.py#L1421-L1469), `require_role("candidate", "admin")`).
- **Behavior:** Exports JSON portability bundle (`profile`, `skills`, `experience_years`, `education`, and `applications` metadata) and records a `"candidate_data_exported"` audit log entry.
- **Frontend Status:** **MISSING** — no UI button or route call exists in `src/`.

---

## 5. Account Erasure & Resume / Media Deletion

### Account Deletion (`DELETE /api/candidate/delete-account`)
- **Backend Status:** `IMPLEMENTED` ([candidate.py](file:///d:/Projects/cccccccc/HiringWala/backend/app/api/candidate.py#L1471-L1540+)). Enforces strict candidate-only access (`require_role("candidate")` plus role verification).
- **Atomic Lifecycle:**
  1. Ends any clean read transaction and acquires candidate row lock (`ConsentService.lock_candidate_row(db, user_id)`), serializing against concurrent resume/avatar uploads.
  2. Enumerates all candidate resumes and any active `avatar_storage_path`, stages local deletions if applicable, cancels pending embedding jobs, and atomically creates durable `StorageDeletionJob` records (`resource_type` `"resume"` / `"avatar"`).
  3. Cascades relational user/profile/resume/application/consent deletion inside the same DB transaction and commits before background worker unlinking completes.
- **Frontend Status:** **MISSING** — no account-deletion trigger exists in `src/`.

### Individual Resume & Avatar Deletion
- `DELETE /api/resumes/{id}` and `DELETE /api/candidate/avatar` remove DB references atomically and enqueue `StorageDeletionJob` records (plus post-commit cleanup attempts in avatar/resume flows) so `deletion_worker` guarantees eventual removal even across transient outages.

### Background Deletion Processing (`deletion_worker`)
- Processes `storage_deletion_jobs` via `FOR UPDATE SKIP LOCKED` on PostgreSQL with exponential backoff (`max_retries=5`), path-traversal/symlink guards, `resource_type` bucket isolation, and owner-UUID row locking for avatars/organization logos so concurrent replacements never delete active files. See [BACKGROUND_WORKERS.md](file:///d:/Projects/cccccccc/HiringWala/docs/BACKGROUND_WORKERS.md).

---

## 6. Storage Privacy, Access Control & Audit Redaction

### Storage Access Boundaries
- **Private Buckets (`resumes`, `avatars`):** Direct public bucket URLs are never exposed or stored in PostgreSQL/Redis (`users.avatar_url` does not store signed URLs).
  - Resumes stream via authenticated `GET /api/resumes/{id}/download` (Bearer header or atomic single-use 60s `rdt_*` ticket scoped to `organization_id`).
  - Candidate avatars issue short-lived signed URLs (`GET /api/candidate/avatar-url`, `/api/recruiter/candidates/{id}/avatar-url`) or stream through authenticated backend endpoints only after confirming the HR user holds `view_candidates` permission and the candidate applied to a job in that HR user's active organization.
  - **Production Fail-Closed Rule:** Under `APP_ENV=production`, resume, avatar, and organization logo uploads fail closed with `HTTP 503` if Supabase Storage (with service-role key) is unconfigured or fails — never falling back silently to ephemeral container local disk.
- **Public Bucket / Streaming Exception (`organization-logos`):** Company logos uploaded by organization `OWNER`/`ADMIN` are served publicly without candidate authentication via `GET /api/organizations/{org_id}/logo` with `ETag` caching and restrictive security headers (`X-Content-Type-Options: nosniff`, `Content-Security-Policy: default-src 'none'`).

### Sensitive Data Scrubbing & Audit Logging
- **Audit Logs (`audit_service.py`):** Helpers flush inside caller transactions (`never` committing independently) and recursively redact sensitive keys (`password`, `token`, `refresh_token`, `invite_token`, `secret`, `authorization`, `api_key`, `ticket`, etc.) to `"[REDACTED]"`. Client IPs use trusted-proxy verification (`TRUSTED_PROXIES`).
- **Sentry (`sentry.py`):** `filter_and_scrub_sentry_event` strips credential headers/keys, resume raw text/bytes, and embedded DB URL passwords before telemetry transmission.

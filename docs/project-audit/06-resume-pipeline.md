# HiringWala — Resume Processing, Storage & Embedding Pipeline

## 1. Overview

When a candidate uploads a resume (`POST /api/resumes/upload` or candidate aliases `/api/candidate/resume`, `/api/candidate/upload-resume`, `/api/candidate/extract-text`), HiringWala executes a structured pipeline across extraction, parsing, non-destructive profile prefill, private storage, and section embedding generation:

```text
Upload & Magic-Byte Validation (PDF / DOCX)
    │
    ▼
Text Extraction (`pdfplumber` -> `python-docx` -> `pytesseract` OCR fallback)
    │
    ▼
NLP Entity Parsing (Gemini `gemini-2.5-flash` / Multi-Provider LLM / Heuristic Fallback)
    │
    ▼
Non-Destructive Profile Prefill + Normalized Skill Linking (`skills` / `candidate_skills`)
    │
    ▼
Profile Completeness Recalculation (85% Eligibility Engine)
    │
    ▼
Private Storage (Supabase Private Bucket or local disk) + Atomic `db.commit()`
    │
    ▼
Post-Commit Section Chunking & Vector Embeddings (`gemini-embedding-2`, 768 dims)
```

---

## 2. Stage 1: Upload & Magic-Byte Validation

- **Router**: `backend/app/api/resumes.py` -> `upload_resume()` (rate-limited at `20/min`)
- **Size Protection**: ASGI `LimitUploadSizeMiddleware` rejects payloads exceeding `MAX_UPLOAD_SIZE_MB` (default `15 MB`).
- **Signature Verification** (`backend/app/services/storage/storage_service.py` -> `validate_file_signature()`):
  - `.pdf` files must start with magic bytes `%PDF-`.
  - `.docx` / `.doc` files must start with ZIP container header `PK\x03\x04`.
  - Spoofed extensions or unsupported types are rejected with `HTTP 400`.
- **Sanitization & Hashing**: Filenames are sanitized via regex (`[^\w\.-] -> _`, capped at 200 chars); SHA-256 hash is computed for integrity/deduplication tracking.

---

## 3. Stage 2: Text Extraction (`backend/app/services/parsing/resume_extractor.py`)

Extraction runs across modular parsers in priority order:

| Priority | Parser Module | Library | Use Case |
|---|---|---|---|
| 1 | `pdf_parser.py` | `pdfplumber` | Standard text-based PDFs |
| 2 | `docx_parser.py` | `python-docx` | Microsoft Word `.docx` documents (paragraphs + tables) |
| 3 | `ocr_service.py` | `pytesseract` + `pdf2image` | Scanned / image-only PDFs when text yield is minimal |

`calculate_extraction_confidence()` evaluates text length, email/phone regex markers, and common section headings to produce a `0.0–1.0` confidence score (values `< 0.65` trigger `needs_human_review` downstream during screening).

---

## 4. Stage 3: NLP Parsing (`backend/app/services/llm/`)

`llm_service.py` parses normalized text into the `ParsedCandidate` Pydantic schema (`extraction_schemas.py`):
- Uses configured `LLM_PROVIDER` (`gemini`, `heuristic`, or `mock`) — with `gemini-2.5-flash` (`LLM_MODEL`) as the configured Gemini model; `config.py` rejects legacy external providers (`openai`, `anthropic`, `groq`).
- **Fail-Closed Consent Gate**: External Gemini extraction and embedding generation execute **only** when the candidate has an active `v2.1` consent (`third_party_ai_processing`, `provider_scope='gemini'`). Without consent, `heuristics.py` (`extract_candidate_heuristics()`) still extracts fields locally using regex patterns and skill taxonomy matching without blocking uploads.

---

## 5. Stage 4 & 5: Non-Destructive Prefill & Skill Normalization

- **Prefill** (`backend/app/services/profile/profile_completeness_service.py` -> `prefill_profile_from_parsed_candidate()`):
  - Protects user-edited fields tracked in `candidate_profiles.manually_edited_fields`.
  - Only fills empty fields (except non-destructive appends for structured items where configured) and returns `prefilled_fields` so the UI highlights auto-populated fields.
- **Skill Normalization** (`backend/app/services/scoring/skill_matcher.py`):
  - Normalizes aliases (e.g., `React.js` -> unified canonical key) and deduplicates `Skill` and `CandidateSkill` records before committing.

---

## 6. Stage 6: Private Storage, Authorized Downloads & Durable Deletion

- **Storage Providers** (`storage_service.py`):
  - **Production**: Supabase Private Storage bucket (`SUPABASE_RESUMES_BUCKET`, default `resumes`) requiring a valid service-role key; fails closed with `HTTP 503` without local disk fallback or automatic bucket creation. Direct public URLs are never exposed.
  - **Development / Offline**: Local private directory outside web root (`backend/storage/resumes/`) when Supabase is omitted or unavailable.
- **Authorized Retrieval** (`backend/app/api/resumes.py`):
  - `GET /api/resumes/{id}/download`: Authorizes the candidate owner, organization recruiters with an application from that candidate, or platform admins via Bearer header OR a single-use `rdt_*` ticket issued by `POST /api/resumes/{id}/ticket` (`TicketService`, 60s TTL). Raw JWT query parameters are rejected.
  - `"resume_downloaded"` audit logging runs only after storage retrieval / file existence is confirmed (`404` missing files produce zero false audit entries).
- **Durable Storage Cleanup** (`backend/app/services/storage/deletion_worker.py` & `StorageDeletionJob`):
  - Resume deletion (`DELETE /api/resumes/{id}`) and GDPR account erasure (`DELETE /api/candidate/delete-account`) enqueue `storage_deletion_jobs` records inside the DB transaction so file deletion survives transient storage errors.
  - `scripts/run_deletion_worker.py` claims jobs atomically with exponential backoff retries (`max_retries=5`), `resource_type` isolation (`resume`, `avatar`, `organization_logo`), path-traversal/symlink checks, and isolated container privileges (`worker_net`, `cap_drop: [ALL]`).

---

## 7. Stage 7: Vector Section Embeddings (`embedding_pipeline.py` & `embedding_worker.py`)

When `EMBEDDING_ENABLED=true`, `GEMINI_API_KEY` is configured, **and verified active candidate `v2.1` Gemini consent exists** (for resumes):
- `prepare_resume_sections()` strips PII, splits sections (`summary`, `skills`, `experience`, `projects`, `education`, `certifications`) into deterministic chunks (`MAX_CHUNK_CHARS = 1500`), and hashes content (`SHA-256`) for idempotent reuse.
- `EmbeddingService` (`embedding_service.py`) calls Google GenAI `gemini-embedding-2` (default `768` dimensions), caches vectors in Redis by content hash, and persists `ResumeSectionEmbedding` rows (`pgvector` `Vector(768)` in PostgreSQL, `JSON` variant in SQLite) alongside durable `EmbeddingJob` lease-tracked rows processed by `scripts/run_embedding_worker.py`.
- Can be inspected or retriggered via `GET /api/resumes/{id}/embeddings/status` and `POST /api/resumes/{id}/embeddings/regenerate`.

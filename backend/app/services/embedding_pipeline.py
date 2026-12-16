"""
HiringWala Embedding Pipeline.
Handles preparation, PII sanitization, deterministic chunking, content hashing,
and idempotent generation of section embeddings for Resumes and Jobs.
"""

from datetime import datetime, timedelta, timezone
import hashlib
import json
import logging
import random
from typing import Any, Optional
import uuid
from sqlalchemy.exc import OperationalError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.models.resume import Resume
from app.db.models.job import Job
from app.db.models.embedding import ResumeSectionEmbedding, JobSectionEmbedding, EmbeddingJob
from app.services.consent import (
    ConsentRequiredError,
    ConsentService,
    ConsentVerificationError,
)
from app.services.embedding_service import (
    embedding_service,
    EmbeddingConfigurationError,
    EmbeddingDimensionMismatchError,
    EmbeddingService,
    EmbeddingServiceError,
    resolve_embedding_provider,
)
from app.services.llm.llm_service import UnsupportedLLMProviderError

logger = logging.getLogger("hiringwala.embeddings.pipeline")
settings = get_settings()

# Maximum character length per section chunk before deterministic splitting
MAX_CHUNK_CHARS = 1500


def _split_into_chunks(text: str, max_chars: int = MAX_CHUNK_CHARS) -> list[str]:
    """Splits long text into meaningful, deterministic chunks along sentence/newline boundaries."""
    normalized = EmbeddingService.normalize_text(text)
    if not normalized:
        return []
    if len(normalized) <= max_chars:
        return [normalized]

    chunks = []
    # Split on paragraph or sentence boundaries
    sentences = normalized.replace(". ", ".\n").split("\n")
    current_chunk = []
    current_len = 0

    for s in sentences:
        s_clean = s.strip()
        if not s_clean:
            continue
        if current_len + len(s_clean) + 1 > max_chars and current_chunk:
            chunks.append(" ".join(current_chunk))
            current_chunk = [s_clean]
            current_len = len(s_clean)
        else:
            current_chunk.append(s_clean)
            current_len += len(s_clean) + 1

    if current_chunk:
        chunks.append(" ".join(current_chunk))

    return chunks or [normalized]


def prepare_resume_sections(resume: Resume) -> list[dict[str, Any]]:
    """Extracts, sanitizes (removes PII), and chunks resume content into structured sections.
    Strictly excludes: name, email, phone, location, photo, links.
    Sections produced:
    - skills
    - experience
    - projects
    - education
    - certifications
    """
    sections = []
    parsed_dict: dict[str, Any] = {}

    if resume.parsed_data:
        try:
            parsed_dict = json.loads(resume.parsed_data)
        except Exception:
            parsed_dict = {}

    # 1. Skills Section
    skills = parsed_dict.get("skills") or []
    if isinstance(skills, list) and skills:
        clean_skills = [str(s).strip() for s in skills if str(s).strip()]
        if clean_skills:
            skills_text = f"Candidate core skills and technical competencies: {', '.join(clean_skills)}."
            sections.append({"section_type": "skills", "text": skills_text})

    # 2. Experience Section
    exp_entries = parsed_dict.get("experience_entries") or []
    if isinstance(exp_entries, list) and exp_entries:
        exp_lines = []
        for entry in exp_entries:
            if isinstance(entry, dict):
                title = entry.get("title") or entry.get("role") or ""
                company = entry.get("company") or ""
                desc = entry.get("description") or entry.get("responsibilities") or ""
                duration = entry.get("duration") or entry.get("dates") or ""
                line = f"Role: {title} at {company} ({duration}). {desc}".strip()
                if line:
                    exp_lines.append(line)
        if exp_lines:
            exp_text = "Work experience: " + " ".join(exp_lines)
            sections.append({"section_type": "experience", "text": exp_text})

    # 3. Projects Section
    proj_entries = parsed_dict.get("project_entries") or []
    if isinstance(proj_entries, list) and proj_entries:
        proj_lines = []
        for entry in proj_entries:
            if isinstance(entry, dict):
                p_name = entry.get("name") or entry.get("title") or ""
                p_desc = entry.get("description") or ""
                p_tech = entry.get("tech_stack") or entry.get("technologies") or ""
                line = f"Project: {p_name}. Technologies: {p_tech}. Details: {p_desc}".strip()
                if line:
                    proj_lines.append(line)
        if proj_lines:
            proj_text = "Technical projects: " + " ".join(proj_lines)
            sections.append({"section_type": "projects", "text": proj_text})

    # 4. Education Section
    edu_parts = []
    if parsed_dict.get("degree"):
        edu_parts.append(f"Degree: {parsed_dict['degree']}")
    if parsed_dict.get("college"):
        edu_parts.append(f"Institution: {parsed_dict['college']}")
    if parsed_dict.get("graduation_year"):
        edu_parts.append(f"Year: {parsed_dict['graduation_year']}")
    if parsed_dict.get("education_summary"):
        edu_parts.append(str(parsed_dict["education_summary"]))
    if edu_parts:
        edu_text = "Educational background: " + "; ".join(edu_parts)
        sections.append({"section_type": "education", "text": edu_text})

    # 5. Certifications Section
    certs = parsed_dict.get("certifications") or []
    if isinstance(certs, list) and certs:
        clean_certs = [str(c).strip() for c in certs if str(c).strip()]
        if clean_certs:
            cert_text = f"Professional certifications and credentials: {', '.join(clean_certs)}."
            sections.append({"section_type": "certifications", "text": cert_text})

    # Fallback to sanitized raw text if no structured sections were extracted
    if not sections and resume.raw_text:
        clean_raw = EmbeddingService.normalize_text(resume.raw_text)
        if clean_raw:
            sections.append({"section_type": "summary", "text": clean_raw[:2000]})

    # Deterministically chunk sections
    prepared_chunks = []
    for sec in sections:
        sec_type = sec["section_type"]
        chunks = _split_into_chunks(sec["text"])
        for idx, chunk_text in enumerate(chunks):
            prepared_chunks.append({
                "section_type": sec_type,
                "chunk_index": idx,
                "text": chunk_text,
                "content_hash": EmbeddingService.compute_content_hash(chunk_text),
            })

    return prepared_chunks


def prepare_job_sections(job: Job) -> list[dict[str, Any]]:
    """Extracts and chunks job requirements into structured sections.
    Preserves distinction between mandatory required skills, preferred skills,
    responsibilities, qualifications, and education.
    """
    sections = []

    # 1. Required Skills
    req_parts = []
    if job.required_skills:
        req_parts.append(f"Required skills: {job.required_skills}.")
    if job.minimum_experience_years is not None:
        req_parts.append(f"Minimum required experience: {job.minimum_experience_years} years.")
    if req_parts:
        sections.append({"section_type": "required_skills", "text": " ".join(req_parts)})

    # 2. Preferred Skills
    if job.preferred_skills:
        sections.append({
            "section_type": "preferred_skills",
            "text": f"Preferred competencies and bonus skills: {job.preferred_skills}.",
        })

    # 3. Responsibilities
    resp_parts = []
    if job.title:
        resp_parts.append(f"Role: {job.title}.")
    if job.department:
        resp_parts.append(f"Department: {job.department}.")
    if job.responsibilities:
        resp_parts.append(f"Core responsibilities: {job.responsibilities}.")
    elif job.raw_description:
        resp_parts.append(f"Description and scope: {job.raw_description}.")
    if resp_parts:
        sections.append({"section_type": "responsibilities", "text": " ".join(resp_parts)})

    # 4. Qualifications
    qual_parts = []
    if job.experience_level:
        qual_parts.append(f"Target seniority level: {job.experience_level}.")
    if job.qualifications:
        qual_parts.append(f"Qualifications: {job.qualifications}.")
    if qual_parts:
        sections.append({"section_type": "qualifications", "text": " ".join(qual_parts)})

    # 5. Education Requirements
    if job.education_requirement:
        sections.append({
            "section_type": "education",
            "text": f"Education requirements: {job.education_requirement}.",
        })

    # Deterministically chunk sections
    prepared_chunks = []
    for sec in sections:
        sec_type = sec["section_type"]
        chunks = _split_into_chunks(sec["text"])
        for idx, chunk_text in enumerate(chunks):
            prepared_chunks.append({
                "section_type": sec_type,
                "chunk_index": idx,
                "text": chunk_text,
                "content_hash": EmbeddingService.compute_content_hash(chunk_text),
            })

    return prepared_chunks


def _coerce_uuid(value: uuid.UUID | str | None) -> Optional[uuid.UUID]:
    if value is None:
        return None
    if isinstance(value, uuid.UUID):
        return value
    try:
        return uuid.UUID(str(value).strip())
    except (ValueError, TypeError):
        return None


def _ensure_utc(dt: datetime | None) -> Optional[datetime]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _compute_backoff_seconds(
    attempt_index: int,
    *,
    base_seconds: float,
    max_seconds: float,
    jitter_ratio: float = 0.25,
) -> float:
    base = min(max_seconds, base_seconds * (2 ** max(0, int(attempt_index) - 1)))
    jitter_cap = min(30.0, base * max(0.0, jitter_ratio))
    return base + (random.uniform(0.0, jitter_cap) if jitter_cap > 0.0 else 0.0)


_TERMINAL_FAILURE_KINDS = frozenset(
    {
        "consent_denied",
        "target_unavailable",
        "invalid_scope",
        "provider_exhausted",
        "infra_exhausted",
    }
)


def _is_terminal_cancelled_job(job_rec: Optional[EmbeddingJob]) -> bool:
    if job_rec is None:
        return False
    if job_rec.job_status == "cancelled":
        return True
    failure_kind = getattr(job_rec, "last_failure_kind", None)
    if job_rec.job_status == "failed" and failure_kind in (
        "consent_denied",
        "target_unavailable",
        "invalid_scope",
        "provider_exhausted",
    ):
        return True
    if (
        job_rec.job_status == "failed"
        and job_rec.next_retry_at is None
        and int(job_rec.retry_count or 0) >= int(job_rec.max_retries or 3)
    ):
        return True
    return False


def _job_claim_owned(
    job_rec: Optional[EmbeddingJob],
    *,
    expected_claim_token: Optional[uuid.UUID] = None,
    expected_claim_generation: Optional[int] = None,
    require_processing: bool = True,
) -> bool:
    if job_rec is None:
        return False
    if require_processing and job_rec.job_status != "processing":
        return False
    if expected_claim_token is not None and getattr(job_rec, "claim_token", None) != expected_claim_token:
        return False
    if (
        expected_claim_generation is not None
        and int(getattr(job_rec, "claim_generation", 0) or 0) != int(expected_claim_generation)
    ):
        return False
    return True


def _apply_infra_retry(
    job_rec: EmbeddingJob,
    *,
    reason: str,
    now: datetime,
) -> None:
    """Records a transient DB/verification/worker infra retry without consuming Gemini provider retries."""
    next_infra = int(getattr(job_rec, "infra_retry_count", 0) or 0) + 1
    max_infra = max(1, int(getattr(job_rec, "max_infra_retries", 10) or 10))
    job_rec.claim_token = None
    job_rec.lease_expires_at = None
    job_rec.claim_generation = int(getattr(job_rec, "claim_generation", 0) or 0) + 1
    job_rec.job_status = "failed"
    job_rec.updated_at = now
    safe_reason = (reason or "Infrastructure verification unavailable.")[:460]
    if next_infra >= max_infra:
        job_rec.infra_retry_count = max_infra
        job_rec.last_failure_kind = "infra_exhausted"
        job_rec.next_retry_at = None
        job_rec.last_error = f"[infra_exhausted] {safe_reason} Consent state unchanged."[:500]
    else:
        job_rec.infra_retry_count = next_infra
        job_rec.last_failure_kind = "infra"
        delay = _compute_backoff_seconds(next_infra, base_seconds=10.0, max_seconds=300.0)
        job_rec.next_retry_at = now + timedelta(seconds=delay)
        job_rec.last_error = f"[infra] {safe_reason}"[:500]


def _apply_provider_retry(
    job_rec: EmbeddingJob,
    *,
    reason: str,
    now: datetime,
) -> None:
    """Records a transient Gemini provider retry without altering infrastructure retry count."""
    next_retry = int(job_rec.retry_count or 0) + 1
    max_prov = max(1, int(job_rec.max_retries or 3))
    if next_retry >= max_prov:
        ConsentService.mark_embedding_job_terminal(
            job_rec,
            reason=reason or "Embedding provider retries exhausted.",
            now=now,
            failure_kind="provider_exhausted",
        )
        return
    job_rec.retry_count = next_retry
    job_rec.claim_token = None
    job_rec.lease_expires_at = None
    job_rec.claim_generation = int(getattr(job_rec, "claim_generation", 0) or 0) + 1
    job_rec.job_status = "failed"
    job_rec.last_failure_kind = "provider"
    delay = _compute_backoff_seconds(next_retry, base_seconds=15.0, max_seconds=3600.0)
    job_rec.next_retry_at = now + timedelta(seconds=delay)
    job_rec.last_error = (reason or "Embedding provider failure.")[:500]
    job_rec.updated_at = now


def _sanitize_pipeline_error(exc: Exception) -> str:
    """Returns a safe, non-PII, non-secret summary for logging and EmbeddingJob.last_error."""
    if isinstance(exc, ConsentRequiredError):
        return exc.message
    return f"Embedding pipeline error: {type(exc).__name__}"


def _release_tx_safely(db: Session) -> None:
    """Releases any active transaction/lock without rolling back clean savepoint fixtures."""
    try:
        if getattr(db, "new", ()) or getattr(db, "dirty", ()) or getattr(db, "deleted", ()):
            db.rollback()
            return
        in_tx = getattr(db, "in_transaction", None)
        if callable(in_tx) and in_tx():
            if not ConsentService.end_clean_read_transaction(db, fail_on_error=False, fail_on_dirty=False):
                db.rollback()
    except Exception:
        db.rollback()


def _schedule_retry_for_existing_job(
    db: Session,
    *,
    job_id: Optional[uuid.UUID],
    reason: str,
    failure_kind: str = "infra",
    expected_claim_token: Optional[uuid.UUID] = None,
    expected_claim_generation: Optional[int] = None,
) -> bool:
    """Transitions an owned processing EmbeddingJob into retryable 'failed' backoff
    (or exhausted if retries hit cap) without modifying superseded, completed, or cancelled jobs.
    Returns True if state was verified/updated durably, or False if stale/DB unavailable.
    """
    if job_id is None:
        return False
    try:
        db.rollback()
    except Exception:
        pass

    try:
        job_rec = (
            db.query(EmbeddingJob)
            .filter(EmbeddingJob.id == job_id)
            .populate_existing()
            .first()
        )
        if job_rec is None:
            ConsentService.end_clean_read_transaction(db)
            return False
        if job_rec.job_status == "completed" or _is_terminal_cancelled_job(job_rec):
            ConsentService.end_clean_read_transaction(db)
            return True
        if expected_claim_token is not None or expected_claim_generation is not None:
            if not _job_claim_owned(
                job_rec,
                expected_claim_token=expected_claim_token,
                expected_claim_generation=expected_claim_generation,
                require_processing=True,
            ):
                logger.warning("Ignored stale retry transition for superseded embedding job %s.", job_id)
                ConsentService.end_clean_read_transaction(db)
                return False

        now_err = datetime.now(timezone.utc)
        if failure_kind == "provider":
            _apply_provider_retry(job_rec, reason=reason, now=now_err)
        else:
            _apply_infra_retry(job_rec, reason=reason, now=now_err)
        db.commit()
        return True
    except Exception as exc:
        logger.error(
            "Unable to persist retryable failure state for embedding job %s: %s",
            job_id,
            type(exc).__name__,
        )
        try:
            db.rollback()
        except Exception:
            pass
        return False


def _terminate_existing_resume_job(
    db: Session,
    *,
    job_id: Optional[uuid.UUID],
    resume_id: Optional[uuid.UUID],
    reason: str,
    failure_kind: str = "consent_denied",
    expected_claim_token: Optional[uuid.UUID] = None,
    expected_claim_generation: Optional[int] = None,
) -> bool:
    """Safely terminates an existing non-completed, non-superseded resume EmbeddingJob."""
    try:
        if not ConsentService.end_clean_read_transaction(db, fail_on_error=True, fail_on_dirty=True):
            db.rollback()
    except Exception:
        try:
            db.rollback()
        except Exception:
            pass

    try:
        job_rec: Optional[EmbeddingJob] = None
        if job_id is not None:
            job_rec = db.query(EmbeddingJob).filter(EmbeddingJob.id == job_id).populate_existing().first()
        elif resume_id is not None:
            job_rec = (
                db.query(EmbeddingJob)
                .filter(EmbeddingJob.target_type == "resume", EmbeddingJob.target_id == resume_id)
                .order_by(EmbeddingJob.updated_at.desc(), EmbeddingJob.created_at.desc())
                .populate_existing()
                .first()
            )
        if job_rec is None or job_rec.job_status == "completed" or _is_terminal_cancelled_job(job_rec):
            ConsentService.end_clean_read_transaction(db)
            return True
        if expected_claim_token is not None or expected_claim_generation is not None:
            if not _job_claim_owned(
                job_rec,
                expected_claim_token=expected_claim_token,
                expected_claim_generation=expected_claim_generation,
                require_processing=False,
            ):
                logger.warning("Ignored stale terminal transition for superseded embedding job %s.", job_rec.id)
                ConsentService.end_clean_read_transaction(db)
                return False
        ConsentService.mark_embedding_job_terminal(job_rec, reason=reason, failure_kind=failure_kind)
        db.commit()
        return True
    except Exception as exc:
        logger.error(
            "Unable to terminate resume embedding job %s: %s",
            job_id or resume_id,
            type(exc).__name__,
        )
        try:
            db.rollback()
        except Exception:
            pass
        return False


async def _fetch_vectors_for_chunks(
    needed_generation: list[dict[str, Any]],
    model: str,
    dim: int,
    force_regenerate: bool,
    *,
    target_type: Optional[str] = None,
    candidate_id: Optional[uuid.UUID | str] = None,
    db: Optional[Session] = None,
    provider: Optional[str] = None,
) -> list[list[float]]:
    texts_to_embed = [c["text"] for c in needed_generation]
    kwargs: dict[str, Any] = {
        "model_name": model,
        "dimensions": dim,
        "target_type": target_type,
        "candidate_id": candidate_id,
        "db": db,
        "provider": provider,
    }
    if force_regenerate:
        kwargs["bypass_cache"] = True
    return await embedding_service.generate_embeddings(texts_to_embed, **kwargs)


async def process_resume_embeddings(
    db: Session,
    resume_id: uuid.UUID,
    model_name: Optional[str] = None,
    dimensions: Optional[int] = None,
    force_regenerate: bool = False,
    *,
    provider: Optional[str] = None,
    job_id: Optional[uuid.UUID] = None,
    raise_on_consent_error: bool = True,
    expected_claim_token: Optional[uuid.UUID] = None,
    expected_claim_generation: Optional[int] = None,
    lease_seconds: int = 300,
) -> dict[str, Any]:
    """Generates or updates section embeddings for a resume with fail-closed consent enforcement
    and claim-ownership / lease verification.

    Uniform lock order across all candidate-scoped DB write paths (consent withdrawal,
    candidate account deletion, resume deletion, upload, enqueue, and embedding persistence):
      1. users.id (`FOR UPDATE` on PostgreSQL via ConsentService.verify_consent_for_locked_persistence)
      2. resumes / consents
      3. embedding_jobs / resume_section_embeddings

    No database lock or write transaction is ever held while waiting on Gemini HTTP I/O.
    """
    if db is None:
        raise ConsentVerificationError(
            "Database session is required to verify candidate consent before resume embedding generation."
        )

    model = model_name or settings.embedding_model
    dim = dimensions or settings.embedding_dimensions
    resolved_provider = resolve_embedding_provider(provider, model_name=model)
    r_uuid = _coerce_uuid(resume_id)
    j_uuid = _coerce_uuid(job_id)
    lease_ttl = max(1, int(lease_seconds or 300))

    active_job_id: Optional[uuid.UUID] = j_uuid
    active_claim_token: Optional[uuid.UUID] = expected_claim_token
    active_claim_generation: Optional[int] = expected_claim_generation

    if not getattr(settings, "embedding_enabled", True):
        if j_uuid is not None:
            _schedule_retry_for_existing_job(
                db,
                job_id=j_uuid,
                reason="Embedding generation is disabled by configuration.",
                failure_kind="infra",
                expected_claim_token=active_claim_token,
                expected_claim_generation=active_claim_generation,
            )
        return {"status": "failed", "failure_kind": "infra", "error": "Embedding generation is disabled."}

    owner_id: Optional[uuid.UUID] = None

    try:
        if not ConsentService.end_clean_read_transaction(db, fail_on_error=True, fail_on_dirty=True):
            raise ConsentVerificationError()

        if r_uuid is None:
            _terminate_existing_resume_job(
                db,
                job_id=j_uuid,
                resume_id=None,
                reason="Malformed or missing resume identifier.",
                failure_kind="invalid_scope",
                expected_claim_token=active_claim_token,
                expected_claim_generation=active_claim_generation,
            )
            return {"status": "failed", "failure_kind": "invalid_scope", "error": "Invalid resume identifier"}

        # Initial unlocked lookup solely to discover candidate owner_id before acquiring root lock
        resume = (
            db.query(Resume)
            .filter(Resume.id == r_uuid)
            .populate_existing()
            .first()
        )
        if not resume:
            _terminate_existing_resume_job(
                db,
                job_id=j_uuid,
                resume_id=r_uuid,
                reason="Resume not found.",
                failure_kind="target_unavailable",
                expected_claim_token=active_claim_token,
                expected_claim_generation=active_claim_generation,
            )
            return {"status": "failed", "failure_kind": "target_unavailable", "error": "Resume not found"}

        owner_id = resume.candidate_id
        if not ConsentService.end_clean_read_transaction(db, fail_on_error=True, fail_on_dirty=True):
            raise ConsentVerificationError()

        # Short pre-HTTP locked transaction: acquire candidate root lock FIRST, verify active v2.1
        # Gemini consent, re-fetch resume + job, verify/establish claim ownership, commit to release
        # candidate lock BEFORE external Gemini HTTP I/O.
        ConsentService.verify_consent_for_locked_persistence(
            db,
            owner_id,
            provider=resolved_provider,
        )

        locked_resume = (
            db.query(Resume)
            .filter(Resume.id == r_uuid, Resume.candidate_id == owner_id)
            .populate_existing()
            .first()
        )
        if not locked_resume:
            _release_tx_safely(db)
            _terminate_existing_resume_job(
                db,
                job_id=j_uuid,
                resume_id=r_uuid,
                reason="Resume not found.",
                failure_kind="target_unavailable",
                expected_claim_token=active_claim_token,
                expected_claim_generation=active_claim_generation,
            )
            return {"status": "failed", "failure_kind": "target_unavailable", "error": "Resume not found"}

        prepared_chunks = prepare_resume_sections(locked_resume)

        needed_generation: list[dict[str, Any]] = []
        reused_count = 0
        generated_by_key: dict[tuple[str, int, str], list[float]] = {}

        if prepared_chunks:
            existing = (
                db.query(ResumeSectionEmbedding)
                .filter(
                    ResumeSectionEmbedding.resume_id == r_uuid,
                    ResumeSectionEmbedding.model_name == model,
                    ResumeSectionEmbedding.dimensions == dim,
                )
                .populate_existing()
                .all()
            )
            existing_map = {(e.section_type, e.chunk_index): e for e in existing}

            for chunk in prepared_chunks:
                key = (chunk["section_type"], chunk["chunk_index"])
                existing_emb = existing_map.get(key)
                if not force_regenerate and existing_emb and existing_emb.content_hash == chunk["content_hash"]:
                    reused_count += 1
                else:
                    needed_generation.append(chunk)

        now = datetime.now(timezone.utc)
        lease_until = now + timedelta(seconds=lease_ttl)
        job_action = "regeneration_completed"

        if j_uuid is not None:
            job_record = (
                db.query(EmbeddingJob)
                .filter(EmbeddingJob.id == j_uuid)
                .populate_existing()
                .first()
            )
            if not job_record or job_record.target_type != "resume" or job_record.target_id != r_uuid:
                if (
                    job_record
                    and job_record.job_status != "completed"
                    and _job_claim_owned(
                        job_record,
                        expected_claim_token=active_claim_token,
                        expected_claim_generation=active_claim_generation,
                        require_processing=False,
                    )
                ):
                    ConsentService.mark_embedding_job_terminal(
                        job_record,
                        reason="Embedding job target mismatch or invalid target.",
                        failure_kind="invalid_scope",
                    )
                    db.commit()
                else:
                    _release_tx_safely(db)
                return {"status": "failed", "failure_kind": "invalid_scope", "error": "Embedding job not found or target mismatch"}
            if _is_terminal_cancelled_job(job_record):
                _release_tx_safely(db)
                return {
                    "status": "cancelled",
                    "cancel_reason": getattr(job_record, "last_failure_kind", None) or "job_cancelled",
                    "error": job_record.last_error or "Embedding job cancelled.",
                }
            if job_record.job_status == "completed":
                _release_tx_safely(db)
                return {
                    "status": "completed",
                    "job_action": "already_completed",
                    "job_id": str(job_record.id),
                    "sections_generated": 0,
                    "sections_reused": reused_count,
                    "total_sections": len(prepared_chunks),
                    "model_name": model,
                    "dimensions": dim,
                }
            if active_claim_token is not None:
                lease_exp = _ensure_utc(getattr(job_record, "lease_expires_at", None))
                if not _job_claim_owned(
                    job_record,
                    expected_claim_token=active_claim_token,
                    expected_claim_generation=active_claim_generation,
                    require_processing=True,
                ) or (lease_exp is not None and lease_exp <= now):
                    _release_tx_safely(db)
                    return {
                        "status": "superseded",
                        "cancel_reason": "superseded",
                        "concurrent_status": job_record.job_status,
                        "error": "Embedding job claim expired or superseded before execution.",
                        "job_id": str(job_record.id),
                    }
            else:
                existing_exp = _ensure_utc(getattr(job_record, "lease_expires_at", None))
                if (
                    job_record.job_status == "processing"
                    and getattr(job_record, "claim_token", None) is not None
                    and (existing_exp is None or existing_exp > now)
                ):
                    _release_tx_safely(db)
                    return {
                        "status": "processing",
                        "job_action": "existing_active_job_reused",
                        "job_id": str(job_record.id),
                        "claim_generation": int(getattr(job_record, "claim_generation", 0) or 0),
                        "model_name": model,
                        "dimensions": dim,
                    }
                if job_record.job_status not in ("pending", "failed", "processing"):
                    _release_tx_safely(db)
                    return {"status": "failed", "error": f"Unexpected embedding job state: {job_record.job_status}"}
                active_claim_token = uuid.uuid4()
                active_claim_generation = int(getattr(job_record, "claim_generation", 0) or 0) + 1
                job_record.job_status = "processing"
                job_record.claim_token = active_claim_token
                job_record.claim_generation = active_claim_generation
                job_record.lease_expires_at = lease_until
                job_record.updated_at = now
        else:
            job_record = (
                db.query(EmbeddingJob)
                .filter(EmbeddingJob.target_type == "resume", EmbeddingJob.target_id == r_uuid)
                .order_by(EmbeddingJob.updated_at.desc(), EmbeddingJob.created_at.desc())
                .populate_existing()
                .first()
            )
            if not job_record:
                job_action = "new_job_created"
                active_claim_token = uuid.uuid4()
                active_claim_generation = 1
                job_record = EmbeddingJob(
                    target_type="resume",
                    target_id=r_uuid,
                    job_status="processing",
                    retry_count=0,
                    infra_retry_count=0,
                    last_failure_kind=None,
                    claim_token=active_claim_token,
                    claim_generation=active_claim_generation,
                    lease_expires_at=lease_until,
                    next_retry_at=None,
                    last_error=None,
                    updated_at=now,
                )
                db.add(job_record)
            else:
                existing_exp = _ensure_utc(getattr(job_record, "lease_expires_at", None))
                if (
                    job_record.job_status == "processing"
                    and getattr(job_record, "claim_token", None) is not None
                    and (existing_exp is None or existing_exp > now)
                ):
                    _release_tx_safely(db)
                    return {
                        "status": "processing",
                        "job_action": "existing_active_job_reused",
                        "job_id": str(job_record.id),
                        "claim_generation": int(getattr(job_record, "claim_generation", 0) or 0),
                        "model_name": model,
                        "dimensions": dim,
                    }
                if job_record.job_status == "completed" and not force_regenerate and not needed_generation:
                    _release_tx_safely(db)
                    return {
                        "status": "completed",
                        "job_action": "already_completed",
                        "job_id": str(job_record.id),
                        "sections_generated": 0,
                        "sections_reused": reused_count,
                        "total_sections": len(prepared_chunks),
                        "model_name": model,
                        "dimensions": dim,
                    }
                job_action = (
                    "regeneration_completed"
                    if job_record.job_status in ("completed", "cancelled", "failed")
                    else "existing_job_claimed"
                )
                active_claim_token = uuid.uuid4()
                active_claim_generation = int(getattr(job_record, "claim_generation", 0) or 0) + 1
                job_record.retry_count = 0
                job_record.infra_retry_count = 0
                job_record.last_failure_kind = None
                job_record.next_retry_at = None
                job_record.last_error = None
                job_record.job_status = "processing"
                job_record.claim_token = active_claim_token
                job_record.claim_generation = active_claim_generation
                job_record.lease_expires_at = lease_until
                job_record.updated_at = now

        db.commit()
        active_job_id = job_record.id

        # End clean read transaction strictly before external Gemini HTTP calls
        if not ConsentService.end_clean_read_transaction(db, fail_on_error=True, fail_on_dirty=True):
            raise ConsentVerificationError()

        vectors: list[list[float]] = []
        if needed_generation:
            vectors = await _fetch_vectors_for_chunks(
                needed_generation,
                model=model,
                dim=dim,
                force_regenerate=force_regenerate,
                target_type="resume",
                candidate_id=owner_id,
                db=db,
                provider=resolved_provider,
            )
            generated_by_key = {
                (chunk["section_type"], chunk["chunk_index"], chunk["content_hash"]): vectors[i]
                for i, chunk in enumerate(needed_generation)
            }

        # Open fresh locked persistence transaction: acquire candidate root lock FIRST and re-verify
        ConsentService.verify_consent_for_locked_persistence(
            db,
            owner_id,
            provider=resolved_provider,
        )

        fresh_resume = (
            db.query(Resume)
            .filter(Resume.id == r_uuid, Resume.candidate_id == owner_id)
            .populate_existing()
            .first()
        )
        if not fresh_resume:
            _release_tx_safely(db)
            _terminate_existing_resume_job(
                db,
                job_id=active_job_id,
                resume_id=r_uuid,
                reason="Resume deleted during embedding processing.",
                failure_kind="target_unavailable",
                expected_claim_token=active_claim_token,
                expected_claim_generation=active_claim_generation,
            )
            return {"status": "failed", "failure_kind": "target_unavailable", "error": "Resume not found"}

        fresh_job = (
            db.query(EmbeddingJob)
            .filter(EmbeddingJob.id == active_job_id)
            .populate_existing()
            .first()
        )
        now_post = datetime.now(timezone.utc)
        if fresh_job is None or _is_terminal_cancelled_job(fresh_job):
            _release_tx_safely(db)
            return {
                "status": "cancelled",
                "cancel_reason": (getattr(fresh_job, "last_failure_kind", None) if fresh_job else None) or "job_cancelled",
                "error": (fresh_job.last_error if fresh_job else None) or "Embedding job was cancelled during processing.",
            }
        fresh_lease_exp = _ensure_utc(getattr(fresh_job, "lease_expires_at", None))
        if (
            not _job_claim_owned(
                fresh_job,
                expected_claim_token=active_claim_token,
                expected_claim_generation=active_claim_generation,
                require_processing=True,
            )
            or (fresh_lease_exp is not None and fresh_lease_exp <= now_post)
        ):
            _release_tx_safely(db)
            return {
                "status": "superseded",
                "cancel_reason": "superseded",
                "concurrent_status": fresh_job.job_status,
                "error": "Embedding job claim expired or superseded during processing.",
                "job_id": str(fresh_job.id),
            }

        if not prepared_chunks:
            # Remove any stale embeddings while still holding candidate lock
            fresh_existing = (
                db.query(ResumeSectionEmbedding)
                .filter(
                    ResumeSectionEmbedding.resume_id == r_uuid,
                    ResumeSectionEmbedding.model_name == model,
                    ResumeSectionEmbedding.dimensions == dim,
                )
                .populate_existing()
                .all()
            )
            for existing_emb in fresh_existing:
                db.delete(existing_emb)
            fresh_job.job_status = "completed"
            fresh_job.last_error = None
            fresh_job.last_failure_kind = None
            fresh_job.next_retry_at = None
            fresh_job.claim_token = None
            fresh_job.lease_expires_at = None
            fresh_job.claim_generation = int(active_claim_generation or 0) + 1
            fresh_job.updated_at = now_post
            db.commit()
            return {
                "status": "completed",
                "job_action": job_action,
                "job_id": str(fresh_job.id),
                "claim_generation": fresh_job.claim_generation,
                "sections_generated": 0,
                "sections_reused": 0,
            }

        # Recompute sections from locked fresh resume to detect concurrent content modifications
        fresh_chunks = prepare_resume_sections(fresh_resume)
        fresh_active_keys = {(c["section_type"], c["chunk_index"]) for c in fresh_chunks}
        for chunk in needed_generation:
            expected_key = (chunk["section_type"], chunk["chunk_index"], chunk["content_hash"])
            if not any(
                (fc["section_type"], fc["chunk_index"], fc["content_hash"]) == expected_key
                for fc in fresh_chunks
            ):
                raise RuntimeError("Resume content modified concurrently before persistence.")

        fresh_existing = (
            db.query(ResumeSectionEmbedding)
            .filter(
                ResumeSectionEmbedding.resume_id == r_uuid,
                ResumeSectionEmbedding.model_name == model,
                ResumeSectionEmbedding.dimensions == dim,
            )
            .populate_existing()
            .all()
        )
        fresh_existing_map = {(e.section_type, e.chunk_index): e for e in fresh_existing}

        generated_count = 0
        kept_count = 0
        # Remove stale embeddings no longer part of the resume
        for key, existing_emb in fresh_existing_map.items():
            if key not in fresh_active_keys:
                db.delete(existing_emb)
            else:
                kept_count += 1

        for chunk in needed_generation:
            key = (chunk["section_type"], chunk["chunk_index"])
            vec = generated_by_key[(chunk["section_type"], chunk["chunk_index"], chunk["content_hash"])]
            existing_emb = fresh_existing_map.get(key)

            if existing_emb:
                existing_emb.content_hash = chunk["content_hash"]
                existing_emb.embedding = vec
            else:
                new_emb = ResumeSectionEmbedding(
                    resume_id=r_uuid,
                    section_type=chunk["section_type"],
                    chunk_index=chunk["chunk_index"],
                    content_hash=chunk["content_hash"],
                    embedding=vec,
                    model_name=model,
                    dimensions=dim,
                )
                db.add(new_emb)
                kept_count += 1
            generated_count += 1

        if fresh_chunks and (generated_count == 0 and kept_count == 0):
            raise RuntimeError("No valid embeddings available to complete job.")

        # Ownership-guarded state transition inside candidate root lock before committing vectors
        cas_rows = (
            db.query(EmbeddingJob)
            .filter(
                EmbeddingJob.id == fresh_job.id,
                EmbeddingJob.job_status == "processing",
                EmbeddingJob.claim_token == active_claim_token,
                EmbeddingJob.claim_generation == active_claim_generation,
            )
            .update(
                {
                    "job_status": "completed",
                    "last_error": None,
                    "last_failure_kind": None,
                    "next_retry_at": None,
                    "claim_token": None,
                    "lease_expires_at": None,
                    "claim_generation": int(active_claim_generation or 0) + 1,
                    "updated_at": now_post,
                },
                synchronize_session="fetch",
            )
        )
        if cas_rows != 1:
            db.rollback()
            return {
                "status": "superseded",
                "cancel_reason": "superseded",
                "error": "Embedding job ownership lost during persistence commit.",
                "job_id": str(fresh_job.id),
            }
        db.commit()

        return {
            "status": "completed",
            "job_action": job_action,
            "job_id": str(fresh_job.id),
            "claim_generation": int(active_claim_generation or 0) + 1,
            "sections_generated": generated_count,
            "sections_reused": reused_count,
            "total_sections": len(fresh_chunks),
            "model_name": model,
            "dimensions": dim,
        }

    except UnsupportedLLMProviderError:
        try:
            db.rollback()
        except Exception:
            pass
        if active_job_id is not None:
            _terminate_existing_resume_job(
                db,
                job_id=active_job_id,
                resume_id=r_uuid,
                reason="Unsupported embedding provider.",
                failure_kind="invalid_scope",
                expected_claim_token=active_claim_token,
                expected_claim_generation=active_claim_generation,
            )
        raise
    except ConsentVerificationError:
        try:
            db.rollback()
        except Exception:
            pass
        persisted = False
        if active_job_id is not None:
            persisted = _schedule_retry_for_existing_job(
                db,
                job_id=active_job_id,
                reason="Consent verification unavailable.",
                failure_kind="infra",
                expected_claim_token=active_claim_token,
                expected_claim_generation=active_claim_generation,
            )
        if raise_on_consent_error:
            raise
        return {
            "status": "failed",
            "failure_kind": "infra",
            "error": "Consent verification failed",
            "error_code": "CONSENT_VERIFICATION_FAILED",
            "job_state_persisted": persisted,
        }
    except ConsentRequiredError as consent_exc:
        _release_tx_safely(db)
        if active_job_id is not None or r_uuid is not None:
            _terminate_existing_resume_job(
                db,
                job_id=active_job_id,
                resume_id=r_uuid,
                reason=consent_exc.message,
                failure_kind="consent_denied",
                expected_claim_token=active_claim_token,
                expected_claim_generation=active_claim_generation,
            )
        if raise_on_consent_error:
            raise
        return {
            "status": "cancelled",
            "cancel_reason": "consent_denied",
            "error": consent_exc.message,
            "error_code": consent_exc.error_code,
        }
    except ValueError as val_exc:
        try:
            db.rollback()
        except Exception:
            pass
        safe_val_err = f"Invalid embedding input/scope: {type(val_exc).__name__}"
        if active_job_id is not None:
            _terminate_existing_resume_job(
                db,
                job_id=active_job_id,
                resume_id=r_uuid,
                reason=safe_val_err,
                failure_kind="invalid_scope",
                expected_claim_token=active_claim_token,
                expected_claim_generation=active_claim_generation,
            )
        return {"status": "failed", "failure_kind": "invalid_scope", "error": safe_val_err}
    except Exception as exc:
        logger.error("Resume embedding pipeline failure for %s: %s", r_uuid, type(exc).__name__)
        try:
            db.rollback()
        except Exception:
            pass
        safe_err = _sanitize_pipeline_error(exc)
        job_state_persisted = False
        failure_kind = "infra"
        if active_job_id is not None:
            try:
                job_rec = (
                    db.query(EmbeddingJob)
                    .filter(EmbeddingJob.id == active_job_id)
                    .populate_existing()
                    .first()
                )
                if job_rec is None:
                    ConsentService.end_clean_read_transaction(db)
                elif job_rec.job_status == "completed" or _is_terminal_cancelled_job(job_rec):
                    ConsentService.end_clean_read_transaction(db)
                    job_state_persisted = True
                    return {
                        "status": "superseded" if job_rec.job_status == "completed" else "cancelled",
                        "cancel_reason": "superseded" if job_rec.job_status == "completed" else "job_cancelled",
                        "error": safe_err,
                        "job_state_persisted": True,
                    }
                elif not _job_claim_owned(
                    job_rec,
                    expected_claim_token=active_claim_token,
                    expected_claim_generation=active_claim_generation,
                    require_processing=True,
                ):
                    ConsentService.end_clean_read_transaction(db)
                    return {
                        "status": "superseded",
                        "cancel_reason": "superseded",
                        "error": safe_err,
                        "job_state_persisted": False,
                    }
                else:
                    now_err = datetime.now(timezone.utc)
                    resume_row = (
                        db.query(Resume)
                        .filter(Resume.id == r_uuid)
                        .populate_existing()
                        .first()
                        if r_uuid is not None
                        else None
                    )
                    if resume_row is None:
                        failure_kind = "target_unavailable"
                        ConsentService.mark_embedding_job_terminal(
                            job_rec,
                            reason="Resume unavailable.",
                            now=now_err,
                            failure_kind="target_unavailable",
                        )
                    else:
                        consent_ok, consent_reason = ConsentService.check_consent_with_reason(
                            db, resume_row.candidate_id, provider=resolved_provider
                        )
                        if not consent_ok and consent_reason != "verification_failed":
                            failure_kind = "consent_denied"
                            ConsentService.mark_embedding_job_terminal(
                                job_rec,
                                reason=f"Candidate consent unavailable ({consent_reason}).",
                                now=now_err,
                                failure_kind="consent_denied",
                            )
                        elif not consent_ok and consent_reason == "verification_failed":
                            failure_kind = "infra"
                            _apply_infra_retry(
                                job_rec,
                                reason="Consent verification unavailable.",
                                now=now_err,
                            )
                        elif isinstance(exc, (SQLAlchemyError, OperationalError)):
                            failure_kind = "infra"
                            _apply_infra_retry(job_rec, reason=safe_err, now=now_err)
                        elif isinstance(
                            exc,
                            (
                                EmbeddingServiceError,
                                EmbeddingConfigurationError,
                                EmbeddingDimensionMismatchError,
                                TimeoutError,
                                ConnectionError,
                            ),
                        ):
                            failure_kind = "provider"
                            _apply_provider_retry(job_rec, reason=safe_err, now=now_err)
                        else:
                            failure_kind = "infra"
                            _apply_infra_retry(job_rec, reason=safe_err, now=now_err)
                    db.commit()
                    job_state_persisted = True
            except Exception as state_exc:
                logger.error(
                    "Unable to update embedding job %s after failure: %s",
                    active_job_id,
                    type(state_exc).__name__,
                )
                try:
                    db.rollback()
                except Exception:
                    pass
        return {
            "status": "failed",
            "failure_kind": failure_kind,
            "error": safe_err,
            "job_state_persisted": job_state_persisted,
        }


async def process_job_embeddings(
    db: Session,
    job_id: uuid.UUID,
    model_name: Optional[str] = None,
    dimensions: Optional[int] = None,
    force_regenerate: bool = False,
    *,
    provider: Optional[str] = None,
    embedding_job_id: Optional[uuid.UUID] = None,
    expected_claim_token: Optional[uuid.UUID] = None,
    expected_claim_generation: Optional[int] = None,
    lease_seconds: int = 300,
) -> dict[str, Any]:
    """Generates or updates section embeddings for a job posting.
    - Enforces Gemini-only provider policy and claim ownership.
    - Releases DB transactions before external Gemini HTTP calls.
    - Idempotent: checks content hashes and reuses existing embeddings if unchanged.
    - Tracks durable job state in embedding_jobs table with separated retry accounting.
    """
    model = model_name or settings.embedding_model
    dim = dimensions or settings.embedding_dimensions
    resolved_provider = resolve_embedding_provider(provider, model_name=model)
    j_uuid = _coerce_uuid(job_id)
    ej_uuid = _coerce_uuid(embedding_job_id)
    lease_ttl = max(1, int(lease_seconds or 300))
    active_claim_token: Optional[uuid.UUID] = expected_claim_token
    active_claim_generation: Optional[int] = expected_claim_generation

    if not getattr(settings, "embedding_enabled", True):
        if ej_uuid is not None:
            _schedule_retry_for_existing_job(
                db,
                job_id=ej_uuid,
                reason="Embedding generation is disabled by configuration.",
                failure_kind="infra",
                expected_claim_token=active_claim_token,
                expected_claim_generation=active_claim_generation,
            )
        return {"status": "failed", "failure_kind": "infra", "error": "Embedding generation is disabled."}

    if not ConsentService.end_clean_read_transaction(db, fail_on_error=True, fail_on_dirty=True):
        if ej_uuid is not None:
            _schedule_retry_for_existing_job(
                db,
                job_id=ej_uuid,
                reason="Session state error.",
                failure_kind="infra",
                expected_claim_token=active_claim_token,
                expected_claim_generation=active_claim_generation,
            )
        raise ConsentVerificationError()

    if j_uuid is None:
        return {"status": "failed", "failure_kind": "invalid_scope", "error": "Invalid job identifier"}

    if ej_uuid is not None:
        job_record = (
            db.query(EmbeddingJob)
            .filter(EmbeddingJob.id == ej_uuid)
            .populate_existing()
            .first()
        )
    else:
        job_record = (
            db.query(EmbeddingJob)
            .filter(EmbeddingJob.target_type == "job", EmbeddingJob.target_id == j_uuid)
            .order_by(EmbeddingJob.updated_at.desc(), EmbeddingJob.created_at.desc())
            .populate_existing()
            .first()
        )

    now = datetime.now(timezone.utc)
    lease_until = now + timedelta(seconds=lease_ttl)
    if not job_record:
        active_claim_token = uuid.uuid4()
        active_claim_generation = 1
        job_record = EmbeddingJob(
            target_type="job",
            target_id=j_uuid,
            job_status="processing",
            retry_count=0,
            infra_retry_count=0,
            claim_token=active_claim_token,
            claim_generation=active_claim_generation,
            lease_expires_at=lease_until,
            updated_at=now,
        )
        db.add(job_record)
    else:
        if _is_terminal_cancelled_job(job_record) and ej_uuid is not None:
            return {"status": "cancelled", "error": job_record.last_error or "Embedding job cancelled."}
        if active_claim_token is not None:
            lease_exp = _ensure_utc(getattr(job_record, "lease_expires_at", None))
            if not _job_claim_owned(
                job_record,
                expected_claim_token=active_claim_token,
                expected_claim_generation=active_claim_generation,
                require_processing=True,
            ) or (lease_exp is not None and lease_exp <= now):
                _release_tx_safely(db)
                return {
                    "status": "superseded",
                    "cancel_reason": "superseded",
                    "error": "Job embedding claim expired or superseded before execution.",
                    "job_id": str(job_record.id),
                }
        else:
            existing_exp = _ensure_utc(getattr(job_record, "lease_expires_at", None))
            if (
                job_record.job_status == "processing"
                and getattr(job_record, "claim_token", None) is not None
                and (existing_exp is None or existing_exp > now)
            ):
                _release_tx_safely(db)
                return {
                    "status": "processing",
                    "job_action": "existing_active_job_reused",
                    "job_id": str(job_record.id),
                }
            if ej_uuid is None:
                job_record.retry_count = 0
                job_record.infra_retry_count = 0
                job_record.last_failure_kind = None
                job_record.next_retry_at = None
                job_record.last_error = None
            active_claim_token = uuid.uuid4()
            active_claim_generation = int(getattr(job_record, "claim_generation", 0) or 0) + 1
            job_record.job_status = "processing"
            job_record.claim_token = active_claim_token
            job_record.claim_generation = active_claim_generation
            job_record.lease_expires_at = lease_until
            job_record.updated_at = now
    db.commit()
    active_ej_id = job_record.id

    job = db.query(Job).filter(Job.id == j_uuid).populate_existing().first()
    if not job:
        ConsentService.mark_embedding_job_terminal(
            job_record, reason="Job not found.", failure_kind="target_unavailable"
        )
        db.commit()
        return {"status": "failed", "failure_kind": "target_unavailable", "error": "Job not found"}

    try:
        prepared_chunks = prepare_job_sections(job)
        if not prepared_chunks:
            if not _job_claim_owned(
                job_record,
                expected_claim_token=active_claim_token,
                expected_claim_generation=active_claim_generation,
                require_processing=True,
            ):
                _release_tx_safely(db)
                return {"status": "superseded", "cancel_reason": "superseded", "error": "Job superseded."}
            job_record.job_status = "completed"
            job_record.next_retry_at = None
            job_record.last_error = None
            job_record.last_failure_kind = None
            job_record.claim_token = None
            job_record.lease_expires_at = None
            job_record.claim_generation = int(active_claim_generation or 0) + 1
            job_record.updated_at = datetime.now(timezone.utc)
            db.commit()
            return {"status": "completed", "sections_generated": 0, "sections_reused": 0}

        existing = (
            db.query(JobSectionEmbedding)
            .filter(
                JobSectionEmbedding.job_id == j_uuid,
                JobSectionEmbedding.model_name == model,
                JobSectionEmbedding.dimensions == dim,
            )
            .populate_existing()
            .all()
        )
        existing_map = {(e.section_type, e.chunk_index): e for e in existing}

        needed_generation = []
        reused_count = 0
        active_keys = set()

        for chunk in prepared_chunks:
            key = (chunk["section_type"], chunk["chunk_index"])
            active_keys.add(key)
            existing_emb = existing_map.get(key)

            if not force_regenerate and existing_emb and existing_emb.content_hash == chunk["content_hash"]:
                reused_count += 1
            else:
                needed_generation.append(chunk)

        if not ConsentService.end_clean_read_transaction(db, fail_on_error=True, fail_on_dirty=True):
            raise ConsentVerificationError()

        # Generate embeddings before mutating DB rows so provider errors never leave partial deletes
        vectors: list[list[float]] = []
        if needed_generation:
            vectors = await _fetch_vectors_for_chunks(
                needed_generation,
                model=model,
                dim=dim,
                force_regenerate=force_regenerate,
                target_type="job",
                db=db,
                provider=resolved_provider,
            )

        fresh_job_entity = db.query(Job).filter(Job.id == j_uuid).populate_existing().first()
        fresh_job_query = db.query(EmbeddingJob).filter(EmbeddingJob.id == active_ej_id).populate_existing()
        try:
            bind = db.get_bind() if hasattr(db, "get_bind") else db.bind
            if bind and bind.dialect.name == "postgresql":
                fresh_job_query = fresh_job_query.with_for_update()
        except Exception:
            pass
        fresh_job_record = fresh_job_query.first()
        now_post = datetime.now(timezone.utc)
        fresh_lease_exp = _ensure_utc(getattr(fresh_job_record, "lease_expires_at", None)) if fresh_job_record else None
        if (
            not fresh_job_entity
            or fresh_job_record is None
            or _is_terminal_cancelled_job(fresh_job_record)
        ):
            _release_tx_safely(db)
            if (
                fresh_job_record
                and not fresh_job_entity
                and fresh_job_record.job_status != "completed"
                and _job_claim_owned(
                    fresh_job_record,
                    expected_claim_token=active_claim_token,
                    expected_claim_generation=active_claim_generation,
                    require_processing=True,
                )
            ):
                ConsentService.mark_embedding_job_terminal(
                    fresh_job_record,
                    reason="Job no longer exists.",
                    failure_kind="target_unavailable",
                )
                db.commit()
            return {"status": "cancelled" if fresh_job_entity else "failed", "error": "Job no longer available"}

        if (
            not _job_claim_owned(
                fresh_job_record,
                expected_claim_token=active_claim_token,
                expected_claim_generation=active_claim_generation,
                require_processing=True,
            )
            or (fresh_lease_exp is not None and fresh_lease_exp <= now_post)
        ):
            _release_tx_safely(db)
            return {
                "status": "superseded",
                "cancel_reason": "superseded",
                "error": "Job embedding claim expired or superseded during processing.",
                "job_id": str(fresh_job_record.id),
            }

        fresh_existing = (
            db.query(JobSectionEmbedding)
            .filter(
                JobSectionEmbedding.job_id == j_uuid,
                JobSectionEmbedding.model_name == model,
                JobSectionEmbedding.dimensions == dim,
            )
            .populate_existing()
            .all()
        )
        fresh_existing_map = {(e.section_type, e.chunk_index): e for e in fresh_existing}

        generated_count = 0
        with db.begin_nested():
            for key, existing_emb in fresh_existing_map.items():
                if key not in active_keys:
                    db.delete(existing_emb)

            for i, chunk in enumerate(needed_generation):
                key = (chunk["section_type"], chunk["chunk_index"])
                vec = vectors[i]
                existing_emb = fresh_existing_map.get(key)

                if existing_emb:
                    existing_emb.content_hash = chunk["content_hash"]
                    existing_emb.embedding = vec
                else:
                    new_emb = JobSectionEmbedding(
                        job_id=j_uuid,
                        section_type=chunk["section_type"],
                        chunk_index=chunk["chunk_index"],
                        content_hash=chunk["content_hash"],
                        embedding=vec,
                        model_name=model,
                        dimensions=dim,
                    )
                    db.add(new_emb)
                generated_count += 1

            cas_rows = (
                db.query(EmbeddingJob)
                .filter(
                    EmbeddingJob.id == fresh_job_record.id,
                    EmbeddingJob.job_status == "processing",
                    EmbeddingJob.claim_token == active_claim_token,
                    EmbeddingJob.claim_generation == active_claim_generation,
                )
                .update(
                    {
                        "job_status": "completed",
                        "last_error": None,
                        "last_failure_kind": None,
                        "next_retry_at": None,
                        "claim_token": None,
                        "lease_expires_at": None,
                        "claim_generation": int(active_claim_generation or 0) + 1,
                        "updated_at": now_post,
                    },
                    synchronize_session="fetch",
                )
            )
            if cas_rows != 1:
                raise RuntimeError("Job embedding ownership lost during persistence commit.")
        db.commit()

        return {
            "status": "completed",
            "sections_generated": generated_count,
            "sections_reused": reused_count,
            "total_sections": len(prepared_chunks),
            "model_name": model,
            "dimensions": dim,
        }

    except UnsupportedLLMProviderError:
        db.rollback()
        raise
    except Exception as exc:
        logger.error("Job embedding pipeline failure for %s: %s", j_uuid, type(exc).__name__)
        db.rollback()
        safe_err = _sanitize_pipeline_error(exc)
        try:
            job_rec = (
                db.query(EmbeddingJob)
                .filter(EmbeddingJob.id == active_ej_id)
                .populate_existing()
                .first()
            )
            if (
                job_rec
                and job_rec.job_status != "completed"
                and not _is_terminal_cancelled_job(job_rec)
                and _job_claim_owned(
                    job_rec,
                    expected_claim_token=active_claim_token,
                    expected_claim_generation=active_claim_generation,
                    require_processing=True,
                )
            ):
                now_err = datetime.now(timezone.utc)
                if isinstance(
                    exc,
                    (
                        EmbeddingServiceError,
                        EmbeddingConfigurationError,
                        EmbeddingDimensionMismatchError,
                        TimeoutError,
                        ConnectionError,
                    ),
                ):
                    _apply_provider_retry(job_rec, reason=safe_err, now=now_err)
                else:
                    _apply_infra_retry(job_rec, reason=safe_err, now=now_err)
                db.commit()
        except Exception:
            db.rollback()
        return {"status": "failed", "error": safe_err}


def get_target_embedding_status(
    db: Session,
    target_type: str,
    target_id: uuid.UUID,
) -> dict[str, Any]:
    """Reads embedding status and real stored model metadata without exposing raw vectors."""
    job_record = (
        db.query(EmbeddingJob)
        .filter(EmbeddingJob.target_type == target_type, EmbeddingJob.target_id == target_id)
        .order_by(EmbeddingJob.updated_at.desc(), EmbeddingJob.created_at.desc())
        .first()
    )

    if target_type == "resume":
        embs = (
            db.query(ResumeSectionEmbedding)
            .filter(ResumeSectionEmbedding.resume_id == target_id)
            .order_by(ResumeSectionEmbedding.section_type.asc(), ResumeSectionEmbedding.chunk_index.asc())
            .all()
        )
    elif target_type == "job":
        embs = (
            db.query(JobSectionEmbedding)
            .filter(JobSectionEmbedding.job_id == target_id)
            .order_by(JobSectionEmbedding.section_type.asc(), JobSectionEmbedding.chunk_index.asc())
            .all()
        )
    else:
        raise ValueError(f"Unsupported embedding target_type: {target_type}")

    status_str = job_record.job_status if job_record else ("completed" if embs else "unavailable")

    latest_emb_updated = max(
        (e.updated_at for e in embs if getattr(e, "updated_at", None) is not None),
        default=None,
    )
    updated_at_dt = job_record.updated_at if (job_record and job_record.updated_at) else latest_emb_updated

    return {
        "status": status_str,
        "sections_count": len(embs),
        "section_types": [e.section_type for e in embs],
        "model_name": embs[0].model_name if embs else None,
        "dimensions": embs[0].dimensions if embs else None,
        "updated_at": updated_at_dt.isoformat() if updated_at_dt else None,
        "last_error": job_record.last_error if job_record else None,
    }

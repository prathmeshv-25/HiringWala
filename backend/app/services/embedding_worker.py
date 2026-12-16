"""
HiringWala Embedding Background Worker.

Processes durable EmbeddingJob records with strict fail-closed consent enforcement,
PostgreSQL SKIP LOCKED + conditional claim protection against duplicate execution,
atomic stale-processing recovery, exponential-backoff retries that distinguish consent
denial from verification infrastructure outages, and graceful worker loop lifecycle.
"""

import asyncio
from datetime import datetime, timedelta, timezone
import logging
import time
from typing import Any, Callable, Optional
import uuid
from sqlalchemy import and_, or_
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.core.redis import redis_manager
from app.db.models.consent import Consent
from app.db.models.embedding import EmbeddingJob, ResumeSectionEmbedding
from app.db.models.job import Job
from app.db.models.resume import Resume
from app.services.consent import (
    ConsentRequiredError,
    ConsentService,
    ConsentVerificationError,
)
from app.services.embedding_pipeline import (
    _coerce_uuid,
    _compute_backoff_seconds,
    _ensure_utc,
    _job_claim_owned,
    _schedule_retry_for_existing_job,
    prepare_resume_sections,
    process_job_embeddings,
    process_resume_embeddings,
)
from app.services.embedding_service import resolve_embedding_provider
from app.services.llm.llm_service import UnsupportedLLMProviderError

logger = logging.getLogger("hiringwala.embeddings.worker")
_RECOVERY_LOCK = asyncio.Lock()


def _resume_embeddings_up_to_date(
    db: Session,
    resume: Resume,
    *,
    model_name: str,
    dimensions: int,
) -> bool:
    """Returns True if stored ResumeSectionEmbedding rows match current section hashes."""
    sections = prepare_resume_sections(resume)
    if not sections:
        return True
    expected = {
        (sec["section_type"], int(sec["chunk_index"]), sec["content_hash"])
        for sec in sections
    }
    stored_rows = (
        db.query(ResumeSectionEmbedding)
        .filter(
            ResumeSectionEmbedding.resume_id == resume.id,
            ResumeSectionEmbedding.model_name == model_name,
            ResumeSectionEmbedding.dimensions == dimensions,
        )
        .populate_existing()
        .all()
    )
    stored = {
        (row.section_type, int(row.chunk_index), row.content_hash)
        for row in stored_rows
    }
    return expected == stored


def enqueue_resume_embedding_job(
    db: Session,
    resume_id: uuid.UUID | str,
    *,
    provider: Optional[str] = None,
    model_name: Optional[str] = None,
    dimensions: Optional[int] = None,
    commit: bool = True,
    assume_locked: bool = False,
    skip_if_up_to_date: bool = False,
    consent_already_verified: bool = False,
) -> Optional[EmbeddingJob]:
    """Enqueues (or resets) a pending resume EmbeddingJob only after verifying active consent.

    Deduplicates active ('pending' / 'processing') jobs for the same resume without overwriting
    in-flight 'processing' state back to 'pending'. Supports sharing an active locked persistence
    transaction (`assume_locked=True, commit=False`) so Resume + EmbeddingJob commit atomically.
    """
    if db is None:
        raise ConsentVerificationError()

    settings = get_settings()
    model = model_name or settings.embedding_model
    dim = dimensions or settings.embedding_dimensions
    resolved_provider = resolve_embedding_provider(provider, model_name=model)
    r_uuid = _coerce_uuid(resume_id)
    if r_uuid is None:
        raise ValueError("Invalid resume identifier.")

    if not assume_locked:
        if not ConsentService.end_clean_read_transaction(db, fail_on_error=True, fail_on_dirty=True):
            raise ConsentVerificationError()

        resume = db.query(Resume).filter(Resume.id == r_uuid).populate_existing().first()
        if not resume:
            raise ValueError("Resume not found.")

        ConsentService.verify_consent_for_locked_persistence(
            db,
            resume.candidate_id,
            provider=resolved_provider,
        )
        fresh_resume = db.query(Resume).filter(Resume.id == r_uuid).populate_existing().first()
        if not fresh_resume:
            raise ValueError("Resume not found.")
    else:
        fresh_resume = db.query(Resume).filter(Resume.id == r_uuid).first()
        if not fresh_resume:
            raise ValueError("Resume not found.")
        if not consent_already_verified:
            ConsentService.require_valid_consent(
                db,
                fresh_resume.candidate_id,
                provider=resolved_provider,
            )

    existing_jobs = (
        db.query(EmbeddingJob)
        .filter(EmbeddingJob.target_type == "resume", EmbeddingJob.target_id == r_uuid)
        .order_by(EmbeddingJob.updated_at.desc(), EmbeddingJob.created_at.desc())
        .populate_existing()
        .all()
    )

    for active_job in existing_jobs:
        if active_job.job_status in ("pending", "processing"):
            if commit:
                db.commit()
                db.refresh(active_job)
            return active_job

    if skip_if_up_to_date and _resume_embeddings_up_to_date(
        db,
        fresh_resume,
        model_name=model,
        dimensions=dim,
    ):
        if commit:
            ConsentService.end_clean_read_transaction(db)
        return None

    now = datetime.now(timezone.utc)
    if not existing_jobs:
        job_rec = EmbeddingJob(
            target_type="resume",
            target_id=r_uuid,
            job_status="pending",
            retry_count=0,
            max_retries=3,
            infra_retry_count=0,
            max_infra_retries=10,
            last_failure_kind=None,
            claim_token=None,
            claim_generation=0,
            lease_expires_at=None,
            next_retry_at=now,
            last_error=None,
            updated_at=now,
        )
        db.add(job_rec)
    else:
        job_rec = existing_jobs[0]
        job_rec.job_status = "pending"
        job_rec.retry_count = 0
        job_rec.infra_retry_count = 0
        job_rec.last_failure_kind = None
        job_rec.claim_token = None
        job_rec.lease_expires_at = None
        job_rec.claim_generation = int(getattr(job_rec, "claim_generation", 0) or 0) + 1
        job_rec.next_retry_at = now
        job_rec.last_error = None
        job_rec.updated_at = now

    if commit:
        db.commit()
        db.refresh(job_rec)
    else:
        db.flush()
    return job_rec


def enqueue_resume_embedding_job_if_consented(
    db: Session,
    resume: Resume,
    *,
    commit: bool = False,
    assume_locked: bool = True,
    skip_if_up_to_date: bool = False,
    consent_already_verified: bool = False,
) -> Optional[EmbeddingJob]:
    """Enqueues an EmbeddingJob for a parsed resume only when embeddings are enabled,
    extractable sections exist, and the candidate holds active v2.1 Gemini consent.
    Never grants consent and never exposes consent errors for non-Gemini uploads.
    """
    settings = get_settings()
    if not getattr(settings, "embedding_enabled", True):
        return None
    if resume is None or getattr(resume, "extraction_status", None) == "failed":
        return None
    if not prepare_resume_sections(resume):
        return None

    if not consent_already_verified:
        consent_ok, _ = ConsentService.check_consent_with_reason(
            db,
            resume.candidate_id,
            provider="gemini",
        )
        if not consent_ok:
            return None

    return enqueue_resume_embedding_job(
        db,
        resume.id,
        provider="gemini",
        commit=commit,
        assume_locked=assume_locked,
        skip_if_up_to_date=skip_if_up_to_date,
        consent_already_verified=True,
    )


def _set_candidate_consent_enqueue_status(
    db: Session,
    candidate_id: uuid.UUID,
    *,
    new_status: str,
) -> None:
    ConsentService.end_clean_read_transaction(db, fail_on_error=True, fail_on_dirty=True)
    ConsentService.lock_candidate_row(db, candidate_id)
    pending_rows = (
        db.query(Consent)
        .filter(
            Consent.user_id == candidate_id,
            Consent.consent_type == "third_party_ai_processing",
            Consent.embedding_enqueue_status == "pending",
        )
        .populate_existing()
        .all()
    )
    for row in pending_rows:
        row.embedding_enqueue_status = new_status
    db.commit()


def schedule_candidate_resumes_after_consent_grant(
    db: Session,
    candidate_id: uuid.UUID,
) -> dict[str, Any]:
    """Safely schedules existing resumes after an already-committed consent grant.

    Never rolls back a committed consent grant on enqueue failure; leaves durable
    `Consent.embedding_enqueue_status='pending'` for background worker recovery.
    """
    settings = get_settings()
    if not getattr(settings, "embedding_enabled", True):
        try:
            _set_candidate_consent_enqueue_status(db, candidate_id, new_status="completed")
        except Exception:
            try:
                db.rollback()
            except Exception:
                pass
        return {
            "status": "disabled",
            "enqueued_count": 0,
            "pending_recovery": False,
        }

    try:
        consent_ok, consent_reason = ConsentService.check_consent_with_reason(
            db,
            candidate_id,
            provider="gemini",
        )
        if not consent_ok:
            if consent_reason == "verification_failed":
                return {
                    "status": "pending",
                    "enqueued_count": 0,
                    "pending_recovery": True,
                }
            try:
                _set_candidate_consent_enqueue_status(db, candidate_id, new_status="cancelled")
            except Exception:
                try:
                    db.rollback()
                except Exception:
                    pass
            return {
                "status": "not_scheduled",
                "enqueued_count": 0,
                "pending_recovery": False,
            }

        resumes = (
            db.query(Resume)
            .filter(Resume.candidate_id == candidate_id)
            .order_by(Resume.is_primary.desc(), Resume.created_at.desc())
            .populate_existing()
            .all()
        )
        enqueued = 0
        had_failure = False
        for res_row in resumes:
            if getattr(res_row, "extraction_status", None) == "failed":
                continue
            if not prepare_resume_sections(res_row):
                continue
            try:
                job = enqueue_resume_embedding_job(
                    db,
                    res_row.id,
                    provider="gemini",
                    commit=True,
                    assume_locked=False,
                    skip_if_up_to_date=True,
                )
                if job is not None:
                    enqueued += 1
            except ConsentVerificationError as exc:
                had_failure = True
                logger.warning(
                    "Deferred post-consent embedding enqueue for resume %s: %s",
                    res_row.id,
                    type(exc).__name__,
                )
                try:
                    db.rollback()
                except Exception:
                    pass
            except (ConsentRequiredError, ValueError) as exc:
                logger.debug(
                    "Skipped post-consent embedding enqueue for resume %s: %s",
                    res_row.id,
                    type(exc).__name__,
                )
                try:
                    db.rollback()
                except Exception:
                    pass
            except Exception as exc:
                had_failure = True
                logger.warning(
                    "Deferred post-consent embedding enqueue for resume %s: %s",
                    res_row.id,
                    type(exc).__name__,
                )
                try:
                    db.rollback()
                except Exception:
                    pass

        if had_failure:
            return {
                "status": "pending",
                "enqueued_count": enqueued,
                "pending_recovery": True,
            }

        _set_candidate_consent_enqueue_status(db, candidate_id, new_status="completed")
        return {
            "status": "scheduled",
            "enqueued_count": enqueued,
            "pending_recovery": False,
        }
    except Exception as exc:
        logger.warning(
            "Consent granted cleanly, but post-grant embedding scheduling failed (%s); queued for recovery.",
            type(exc).__name__,
        )
        try:
            db.rollback()
        except Exception:
            pass
        return {
            "status": "pending",
            "enqueued_count": 0,
            "pending_recovery": True,
        }


def enqueue_candidate_resumes_after_consent_grant(
    db: Session,
    candidate_id: uuid.UUID,
) -> int:
    """Queues background embedding jobs for a newly-consented candidate's existing
    resumes that do not yet have up-to-date section embeddings or an active job.
    """
    summary = schedule_candidate_resumes_after_consent_grant(db, candidate_id)
    return int(summary.get("enqueued_count", 0))


def recover_pending_consent_enqueues(db: Session, limit: int = 50) -> int:
    """Processes durable Consent outbox rows (`embedding_enqueue_status == 'pending'`)."""
    settings = get_settings()
    if db is None or not getattr(settings, "embedding_enabled", True):
        return 0
    if not ConsentService.end_clean_read_transaction(db, fail_on_error=True, fail_on_dirty=True):
        raise ConsentVerificationError()

    pending_rows = (
        db.query(Consent)
        .filter(
            Consent.consent_type == "third_party_ai_processing",
            Consent.embedding_enqueue_status == "pending",
        )
        .order_by(Consent.created_at.asc())
        .limit(limit)
        .populate_existing()
        .all()
    )
    if not pending_rows:
        ConsentService.end_clean_read_transaction(db)
        return 0

    processed = 0
    seen_users: set[uuid.UUID] = set()
    for row in pending_rows:
        uid = row.user_id
        if uid in seen_users:
            continue
        seen_users.add(uid)
        ok_active, reason = ConsentService.check_consent_with_reason(db, uid, provider="gemini")
        if ok_active:
            res = schedule_candidate_resumes_after_consent_grant(db, uid)
            if not res.get("pending_recovery"):
                processed += 1
        elif reason != "verification_failed":
            try:
                _set_candidate_consent_enqueue_status(db, uid, new_status="cancelled")
            except Exception:
                try:
                    db.rollback()
                except Exception:
                    pass
    return processed


def recover_crashed_embedding_jobs(
    db: Session,
    crash_timeout_seconds: int = 300,
    *,
    provider: Optional[str] = None,
) -> int:
    """Recovers expired or stale 'processing' embedding jobs atomically.

    - Uses PostgreSQL `FOR UPDATE SKIP LOCKED` + compare-and-set on `claim_generation`
      so concurrent workers cannot double-increment retry counts or reclaim an active lease.
    - Advances `claim_generation` and clears `claim_token`/`lease_expires_at` so stale
      workers cannot overwrite the job after recovery.
    - Separates `infra_retry_count` (`verification_failed` / DB outages) from Gemini
      provider `retry_count`.
    """
    if db is None:
        raise ConsentVerificationError()

    resolved_provider = resolve_embedding_provider(provider)
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(seconds=crash_timeout_seconds)

    if not ConsentService.end_clean_read_transaction(db, fail_on_error=True, fail_on_dirty=True):
        raise ConsentVerificationError()

    stale_filter = and_(
        EmbeddingJob.job_status == "processing",
        or_(
            and_(
                EmbeddingJob.lease_expires_at.is_not(None),
                EmbeddingJob.lease_expires_at <= now,
            ),
            EmbeddingJob.updated_at < cutoff,
        ),
    )
    query = (
        db.query(EmbeddingJob)
        .filter(stale_filter)
        .order_by(EmbeddingJob.updated_at.asc(), EmbeddingJob.created_at.asc())
    )
    try:
        bind = db.get_bind() if hasattr(db, "get_bind") else db.bind
        if bind and bind.dialect.name == "postgresql":
            query = query.with_for_update(skip_locked=True)
    except Exception:
        pass

    stuck_jobs = query.populate_existing().all()
    if not stuck_jobs:
        ConsentService.end_clean_read_transaction(db)
        return 0

    recovered = 0
    for job in stuck_jobs:
        expected_retry = int(job.retry_count or 0)
        max_retries = max(1, int(job.max_retries or 3))
        expected_infra = int(getattr(job, "infra_retry_count", 0) or 0)
        max_infra = max(1, int(getattr(job, "max_infra_retries", 10) or 10))
        expected_gen = int(getattr(job, "claim_generation", 0) or 0)
        next_gen = expected_gen + 1
        update_values: dict[str, Any]

        if job.target_type == "resume":
            t_uuid = _coerce_uuid(job.target_id)
            resume = (
                db.query(Resume).filter(Resume.id == t_uuid).populate_existing().first()
                if t_uuid is not None
                else None
            )
            if not resume:
                update_values = {
                    "job_status": "failed",
                    "last_failure_kind": "target_unavailable",
                    "last_error": "Cancelled during stale-job recovery: resume unavailable.",
                    "next_retry_at": None,
                    "retry_count": max(expected_retry, max_retries),
                    "claim_token": None,
                    "lease_expires_at": None,
                    "claim_generation": next_gen,
                    "updated_at": now,
                }
            else:
                consent_ok, consent_reason = ConsentService.check_consent_with_reason(
                    db, resume.candidate_id, provider=resolved_provider
                )
                if not consent_ok and consent_reason != "verification_failed":
                    update_values = {
                        "job_status": "failed",
                        "last_failure_kind": "consent_denied",
                        "last_error": f"Cancelled during stale-job recovery: consent unavailable ({consent_reason}).",
                        "next_retry_at": None,
                        "retry_count": max(expected_retry, max_retries),
                        "claim_token": None,
                        "lease_expires_at": None,
                        "claim_generation": next_gen,
                        "updated_at": now,
                    }
                elif not consent_ok and consent_reason == "verification_failed":
                    next_infra = expected_infra + 1
                    if next_infra >= max_infra:
                        update_values = {
                            "job_status": "failed",
                            "last_failure_kind": "infra_exhausted",
                            "last_error": "[infra_exhausted] Consent verification unavailable during recovery; consent state preserved.",
                            "next_retry_at": None,
                            "infra_retry_count": max_infra,
                            "claim_token": None,
                            "lease_expires_at": None,
                            "claim_generation": next_gen,
                            "updated_at": now,
                        }
                    else:
                        backoff = _compute_backoff_seconds(next_infra, base_seconds=10.0, max_seconds=300.0)
                        update_values = {
                            "job_status": "failed",
                            "last_failure_kind": "infra",
                            "last_error": "[infra] Consent verification unavailable during recovery.",
                            "next_retry_at": now + timedelta(seconds=backoff),
                            "infra_retry_count": next_infra,
                            "claim_token": None,
                            "lease_expires_at": None,
                            "claim_generation": next_gen,
                            "updated_at": now,
                        }
                else:
                    next_retry = expected_retry + 1
                    if next_retry >= max_retries:
                        update_values = {
                            "job_status": "failed",
                            "last_failure_kind": "provider_exhausted",
                            "last_error": "Worker crash recovery retries exhausted.",
                            "next_retry_at": None,
                            "retry_count": max(next_retry, max_retries),
                            "claim_token": None,
                            "lease_expires_at": None,
                            "claim_generation": next_gen,
                            "updated_at": now,
                        }
                    else:
                        backoff = _compute_backoff_seconds(next_retry, base_seconds=15.0, max_seconds=3600.0)
                        update_values = {
                            "job_status": "failed",
                            "last_failure_kind": "provider",
                            "last_error": "Worker crash or stale processing timeout detected.",
                            "next_retry_at": now + timedelta(seconds=backoff),
                            "retry_count": next_retry,
                            "claim_token": None,
                            "lease_expires_at": None,
                            "claim_generation": next_gen,
                            "updated_at": now,
                        }
        elif job.target_type == "job":
            t_uuid = _coerce_uuid(job.target_id)
            job_exists = (
                db.query(Job.id).filter(Job.id == t_uuid).first() is not None
                if t_uuid is not None
                else False
            )
            if not job_exists:
                update_values = {
                    "job_status": "failed",
                    "last_failure_kind": "target_unavailable",
                    "last_error": "Cancelled during stale-job recovery: job target unavailable.",
                    "next_retry_at": None,
                    "retry_count": max(expected_retry, max_retries),
                    "claim_token": None,
                    "lease_expires_at": None,
                    "claim_generation": next_gen,
                    "updated_at": now,
                }
            else:
                next_retry = expected_retry + 1
                if next_retry >= max_retries:
                    update_values = {
                        "job_status": "failed",
                        "last_failure_kind": "provider_exhausted",
                        "last_error": "Worker crash recovery retries exhausted.",
                        "next_retry_at": None,
                        "retry_count": max(next_retry, max_retries),
                        "claim_token": None,
                        "lease_expires_at": None,
                        "claim_generation": next_gen,
                        "updated_at": now,
                    }
                else:
                    backoff = _compute_backoff_seconds(next_retry, base_seconds=15.0, max_seconds=3600.0)
                    update_values = {
                        "job_status": "failed",
                        "last_failure_kind": "provider",
                        "last_error": "Worker crash or stale processing timeout detected.",
                        "next_retry_at": now + timedelta(seconds=backoff),
                        "retry_count": next_retry,
                        "claim_token": None,
                        "lease_expires_at": None,
                        "claim_generation": next_gen,
                        "updated_at": now,
                    }
        else:
            update_values = {
                "job_status": "failed",
                "last_failure_kind": "invalid_scope",
                "last_error": "Cancelled during stale-job recovery: unsupported target_type.",
                "next_retry_at": None,
                "retry_count": max(expected_retry, max_retries),
                "claim_token": None,
                "lease_expires_at": None,
                "claim_generation": next_gen,
                "updated_at": now,
            }

        updated_rows = (
            db.query(EmbeddingJob)
            .filter(
                EmbeddingJob.id == job.id,
                EmbeddingJob.job_status == "processing",
                EmbeddingJob.claim_generation == expected_gen,
                EmbeddingJob.retry_count == expected_retry,
                EmbeddingJob.infra_retry_count == expected_infra,
                or_(
                    and_(
                        EmbeddingJob.lease_expires_at.is_not(None),
                        EmbeddingJob.lease_expires_at <= now,
                    ),
                    EmbeddingJob.updated_at < cutoff,
                ),
            )
            .update(update_values, synchronize_session="fetch")
        )
        recovered += int(updated_rows or 0)

    db.commit()
    if recovered > 0:
        logger.warning("Recovered %d crashed/stale embedding jobs.", recovered)
    return recovered


async def claim_and_process_embedding_jobs(
    db: Session,
    batch_size: int = 10,
    *,
    provider: Optional[str] = None,
    crash_timeout_seconds: int = 300,
    model_name: Optional[str] = None,
    dimensions: Optional[int] = None,
    force_regenerate: bool = False,
    recover_stale: bool = True,
    lease_seconds: Optional[int] = None,
) -> dict[str, int]:
    """Atomically claims eligible pending/retryable embedding jobs with unique lease ownership
    and processes each one with candidate-consent verification before Gemini HTTP execution
    and under candidate row locking before DB persistence.
    """
    settings = get_settings()
    if not getattr(settings, "embedding_enabled", True):
        return {"claimed": 0, "succeeded": 0, "cancelled": 0, "failed": 0, "recovered": 0, "recovery_failed": 0}

    resolved_provider = resolve_embedding_provider(provider, model_name=model_name)
    lease_ttl = max(1, int(lease_seconds if lease_seconds is not None else crash_timeout_seconds))
    recovered = 0
    recovery_failed = 0
    if recover_stale:
        try:
            recover_pending_consent_enqueues(db)
            recovered = recover_crashed_embedding_jobs(
                db,
                crash_timeout_seconds=crash_timeout_seconds,
                provider=resolved_provider,
            )
        except Exception as rec_err:
            recovery_failed = 1
            logger.warning("Embedding recovery pass failed: %s", type(rec_err).__name__)
            try:
                db.rollback()
            except Exception:
                pass

    if not ConsentService.end_clean_read_transaction(db, fail_on_error=True, fail_on_dirty=True):
        raise ConsentVerificationError()

    now = datetime.now(timezone.utc)
    eligible_filter = and_(
        or_(
            EmbeddingJob.next_retry_at.is_(None),
            EmbeddingJob.next_retry_at <= now,
        ),
        or_(
            EmbeddingJob.job_status == "pending",
            and_(
                EmbeddingJob.job_status == "failed",
                EmbeddingJob.retry_count < EmbeddingJob.max_retries,
                EmbeddingJob.infra_retry_count < EmbeddingJob.max_infra_retries,
                or_(
                    EmbeddingJob.last_failure_kind.is_(None),
                    ~EmbeddingJob.last_failure_kind.in_(
                        (
                            "consent_denied",
                            "target_unavailable",
                            "invalid_scope",
                            "provider_exhausted",
                            "infra_exhausted",
                        )
                    ),
                ),
            ),
        ),
    )

    query = (
        db.query(EmbeddingJob)
        .filter(eligible_filter)
        .order_by(EmbeddingJob.created_at.asc())
        .limit(batch_size)
    )
    try:
        bind = db.get_bind() if hasattr(db, "get_bind") else db.bind
        if bind and bind.dialect.name == "postgresql":
            query = query.with_for_update(skip_locked=True)
    except Exception:
        pass

    candidate_jobs = query.populate_existing().all()
    if not candidate_jobs:
        ConsentService.end_clean_read_transaction(db)
        return {
            "claimed": 0,
            "succeeded": 0,
            "cancelled": 0,
            "failed": 0,
            "recovered": recovered,
            "recovery_failed": recovery_failed,
        }

    lease_until = now + timedelta(seconds=lease_ttl)
    claimed_items: list[tuple[uuid.UUID, str, uuid.UUID, uuid.UUID, int]] = []
    for cand_job in candidate_jobs:
        c_token = uuid.uuid4()
        expected_gen = int(getattr(cand_job, "claim_generation", 0) or 0)
        next_gen = expected_gen + 1
        updated_rows = (
            db.query(EmbeddingJob)
            .filter(
                EmbeddingJob.id == cand_job.id,
                eligible_filter,
                EmbeddingJob.claim_generation == expected_gen,
            )
            .update(
                {
                    "job_status": "processing",
                    "claim_token": c_token,
                    "claim_generation": next_gen,
                    "lease_expires_at": lease_until,
                    "updated_at": now,
                },
                synchronize_session="fetch",
            )
        )
        if updated_rows == 1:
            claimed_items.append((cand_job.id, cand_job.target_type, cand_job.target_id, c_token, next_gen))

    db.commit()

    succeeded = 0
    cancelled = 0
    failed = 0

    for j_id, t_type, t_id, c_token, c_gen in claimed_items:
        t_uuid = _coerce_uuid(t_id)
        if t_uuid is None or t_type not in {"resume", "job"}:
            job_rec = (
                db.query(EmbeddingJob)
                .filter(EmbeddingJob.id == j_id)
                .populate_existing()
                .first()
            )
            if _job_claim_owned(
                job_rec,
                expected_claim_token=c_token,
                expected_claim_generation=c_gen,
                require_processing=True,
            ):
                ConsentService.mark_embedding_job_terminal(
                    job_rec,
                    reason="Malformed or unsupported embedding job target.",
                    failure_kind="invalid_scope",
                )
                db.commit()
            else:
                ConsentService.end_clean_read_transaction(db)
            cancelled += 1
            continue

        try:
            if t_type == "resume":
                res = await process_resume_embeddings(
                    db,
                    t_uuid,
                    model_name=model_name,
                    dimensions=dimensions,
                    force_regenerate=force_regenerate,
                    provider=resolved_provider,
                    job_id=j_id,
                    raise_on_consent_error=False,
                    expected_claim_token=c_token,
                    expected_claim_generation=c_gen,
                    lease_seconds=lease_ttl,
                )
            else:
                res = await process_job_embeddings(
                    db,
                    t_uuid,
                    model_name=model_name,
                    dimensions=dimensions,
                    force_regenerate=force_regenerate,
                    provider=resolved_provider,
                    embedding_job_id=j_id,
                    expected_claim_token=c_token,
                    expected_claim_generation=c_gen,
                    lease_seconds=lease_ttl,
                )

            status_val = res.get("status")
            if status_val == "completed":
                succeeded += 1
            elif status_val in ("cancelled", "superseded"):
                cancelled += 1
            else:
                failed += 1
        except (ConsentRequiredError, UnsupportedLLMProviderError) as exc:
            try:
                db.rollback()
            except Exception:
                pass
            try:
                job_rec = db.query(EmbeddingJob).filter(EmbeddingJob.id == j_id).populate_existing().first()
                if (
                    job_rec
                    and job_rec.job_status != "completed"
                    and _job_claim_owned(
                        job_rec,
                        expected_claim_token=c_token,
                        expected_claim_generation=c_gen,
                        require_processing=False,
                    )
                ):
                    safe_reason = exc.message if isinstance(exc, ConsentRequiredError) else f"Unsupported provider ({type(exc).__name__})."
                    f_kind = "consent_denied" if isinstance(exc, ConsentRequiredError) else "invalid_scope"
                    ConsentService.mark_embedding_job_terminal(job_rec, reason=safe_reason, failure_kind=f_kind)
                    db.commit()
            except Exception as state_exc:
                logger.error("Failed to mark embedding job %s terminal: %s", j_id, type(state_exc).__name__)
                try:
                    db.rollback()
                except Exception:
                    pass
            cancelled += 1
        except ConsentVerificationError:
            _schedule_retry_for_existing_job(
                db,
                job_id=j_id,
                reason="Consent verification unavailable.",
                failure_kind="infra",
                expected_claim_token=c_token,
                expected_claim_generation=c_gen,
            )
            failed += 1
        except Exception as exc:
            logger.error("Unexpected worker error for embedding job %s: %s", j_id, type(exc).__name__)
            _schedule_retry_for_existing_job(
                db,
                job_id=j_id,
                reason=f"Unexpected worker failure: {type(exc).__name__}",
                failure_kind="infra",
                expected_claim_token=c_token,
                expected_claim_generation=c_gen,
            )
            failed += 1

    return {
        "claimed": len(claimed_items),
        "succeeded": succeeded,
        "cancelled": cancelled,
        "failed": failed,
        "recovered": recovered,
        "recovery_failed": recovery_failed,
    }


async def run_embedding_worker_cycle(
    session_factory: Callable[[], Session] = SessionLocal,
    *,
    batch_size: int = 10,
    crash_timeout_seconds: int = 300,
    recover_stale: bool = True,
    provider: Optional[str] = None,
    model_name: Optional[str] = None,
    dimensions: Optional[int] = None,
    lease_seconds: Optional[int] = None,
) -> dict[str, int]:
    """Executes one isolated embedding worker pass with dedicated DB session management."""
    db: Optional[Session] = None
    try:
        db = session_factory()
        stats = await claim_and_process_embedding_jobs(
            db,
            batch_size=batch_size,
            provider=provider,
            crash_timeout_seconds=crash_timeout_seconds,
            model_name=model_name,
            dimensions=dimensions,
            recover_stale=recover_stale,
            lease_seconds=lease_seconds,
        )
        return stats
    except Exception as loop_err:
        logger.error("Embedding worker cycle error: %s", type(loop_err).__name__)
        if db is not None:
            try:
                db.rollback()
            except Exception:
                pass
        return {
            "claimed": 0,
            "succeeded": 0,
            "cancelled": 0,
            "failed": 1,
            "recovered": 0,
            "recovery_failed": 1 if recover_stale else 0,
        }
    finally:
        if db is not None:
            try:
                db.close()
            except Exception:
                pass


async def run_embedding_worker_loop(
    *,
    interval_seconds: float = 15.0,
    batch_size: int = 10,
    crash_timeout_seconds: int = 300,
    recovery_interval_seconds: float = 60.0,
    recovery_retry_base_seconds: float = 2.0,
    recovery_retry_max_seconds: float = 300.0,
    once: bool = False,
    max_cycles: Optional[int] = None,
    session_factory: Callable[[], Session] = SessionLocal,
    stop_event: Optional[asyncio.Event] = None,
    manage_redis: bool = True,
    provider: Optional[str] = None,
    model_name: Optional[str] = None,
    dimensions: Optional[int] = None,
    lease_seconds: Optional[int] = None,
) -> list[dict[str, int]]:
    """Dedicated background worker polling loop.

    Runs non-overlapping stale crash recovery at startup and periodically with bounded
    jittered backoff on recovery failures while keeping job claim polling responsive.
    """
    poll_interval = max(0.05, float(interval_seconds))
    recovery_interval = max(0.05, float(recovery_interval_seconds))
    rec_base = max(0.05, float(recovery_retry_base_seconds))
    rec_max = max(rec_base, float(recovery_retry_max_seconds))
    shutdown_event = stop_event if stop_event is not None else asyncio.Event()
    summaries: list[dict[str, int]] = []
    next_recovery_mono: float = time.monotonic()
    consecutive_recovery_failures = 0
    cycles = 0

    logger.info(
        "Starting HiringWala Embedding Worker (interval=%.1fs, batch_size=%d, once=%s)",
        poll_interval,
        batch_size,
        once,
    )

    if manage_redis:
        await redis_manager.connect(force=True)

    try:
        while not shutdown_event.is_set():
            now_mono = time.monotonic()
            should_recover = (now_mono >= next_recovery_mono) and (not _RECOVERY_LOCK.locked())
            if should_recover:
                async with _RECOVERY_LOCK:
                    stats = await run_embedding_worker_cycle(
                        session_factory=session_factory,
                        batch_size=batch_size,
                        crash_timeout_seconds=crash_timeout_seconds,
                        recover_stale=True,
                        provider=provider,
                        model_name=model_name,
                        dimensions=dimensions,
                        lease_seconds=lease_seconds,
                    )
            else:
                stats = await run_embedding_worker_cycle(
                    session_factory=session_factory,
                    batch_size=batch_size,
                    crash_timeout_seconds=crash_timeout_seconds,
                    recover_stale=False,
                    provider=provider,
                    model_name=model_name,
                    dimensions=dimensions,
                    lease_seconds=lease_seconds,
                )

            if should_recover:
                if stats.get("recovery_failed", 0) > 0:
                    consecutive_recovery_failures += 1
                    delay = _compute_backoff_seconds(
                        consecutive_recovery_failures,
                        base_seconds=rec_base,
                        max_seconds=rec_max,
                        jitter_ratio=0.20,
                    )
                    next_recovery_mono = time.monotonic() + delay
                    logger.warning(
                        "Embedding worker recovery failed (attempt=%d); next retry in %.2fs.",
                        consecutive_recovery_failures,
                        delay,
                    )
                else:
                    consecutive_recovery_failures = 0
                    next_recovery_mono = time.monotonic() + recovery_interval

            summaries.append(stats)
            cycles += 1

            if stats.get("claimed", 0) > 0 or stats.get("recovered", 0) > 0:
                logger.info(
                    "Embedding worker batch: recovered=%d claimed=%d succeeded=%d cancelled=%d failed=%d",
                    stats["recovered"],
                    stats["claimed"],
                    stats["succeeded"],
                    stats["cancelled"],
                    stats["failed"],
                )

            if once or (max_cycles is not None and cycles >= max_cycles):
                break

            try:
                await asyncio.wait_for(shutdown_event.wait(), timeout=poll_interval)
                break
            except asyncio.TimeoutError:
                continue
    finally:
        if manage_redis:
            await redis_manager.close()
        logger.info("HiringWala Embedding Worker stopped after %d cycle(s).", cycles)

    return summaries


def run_worker_loop(
    interval_seconds: float = 15.0,
    batch_size: int = 10,
    crash_timeout_seconds: int = 300,
    recovery_interval_seconds: float = 60.0,
    once: bool = False,
    session_factory: Callable[[], Session] = SessionLocal,
) -> list[dict[str, int]]:
    """Synchronous CLI entrypoint wrapper running the embedding worker loop."""
    return asyncio.run(
        run_embedding_worker_loop(
            interval_seconds=interval_seconds,
            batch_size=batch_size,
            crash_timeout_seconds=crash_timeout_seconds,
            recovery_interval_seconds=recovery_interval_seconds,
            once=once,
            session_factory=session_factory,
            manage_redis=True,
        )
    )

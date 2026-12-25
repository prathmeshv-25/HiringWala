"""
Centralized Candidate Third-Party AI Consent Service.

Implements strict fail-closed consent verification, explicit versioned opt-in,
immediate withdrawal with stored resume embedding cleanup, and audit logging.
"""

from datetime import datetime, timedelta, timezone
import asyncio
import concurrent.futures
import logging
import uuid
from typing import Any
from fastapi import HTTPException, Request, status
from sqlalchemy import and_, func, or_
from sqlalchemy.orm import Session

from app.core.rate_limit import get_client_ip
from app.db.models.consent import Consent
from app.db.models.embedding import EmbeddingJob, ResumeSectionEmbedding
from app.db.models.organization import Organization
from app.db.models.resume import Resume
from app.db.models.user import User
from app.schemas.consent import ConsentType
from app.services.audit.audit_service import record_audit_log
from app.services.cache_service import cache_service

logger = logging.getLogger("hiringwala.consent")

CURRENT_AI_CONSENT_POLICY_VERSION = "2.1"
DEFAULT_AI_PROVIDER_SCOPE = "gemini"
ALLOWED_PROVIDER_SCOPES = frozenset({"gemini"})
SUPPORTED_AI_PROVIDERS = frozenset({"gemini"})
LEGACY_AI_CONSENT_TYPES = frozenset({"ai_screening", "third_party_llm"})

AI_CONSENT_DISCLOSURE: dict[str, Any] = {
    "policy_version": CURRENT_AI_CONSENT_POLICY_VERSION,
    "title": "Third-Party AI Processing & Resume Intelligence Consent",
    "summary": (
        "With your explicit opt-in consent, HiringWala may send resume text and de-identified "
        "resume sections to Google Gemini to extract structured career details and compute "
        "semantic embeddings."
    ),
    "providers": ["Google Gemini"],
    "data_processed": [
        "Uploaded resume text (PDF/DOCX)",
        "De-identified professional summary, technical skills, work history, education, and project sections",
        "Private personal fields (Date of Birth and Gender) are NEVER shared with external AI providers",
    ],
    "purposes": [
        "Structured resume parsing and profile prefill assistance",
        "Dense vector embedding generation (gemini-embedding-2) for semantic job matching",
    ],
    "withdrawal_note": (
        "Withdrawing consent immediately stops future Gemini resume parsing and embedding generation "
        "and deletes stored resume vector embeddings. Existing submitted job applications and "
        "historical screening records remain intact per retention rules."
    ),
    "non_ai_fallback_note": (
        "Third-party AI consent is strictly optional. If you do not grant consent or later withdraw it, "
        "resume uploads, profile completion, job applications, and local deterministic/TF-IDF screening "
        "continue to operate without sending data to external AI providers."
    ),
}


class ConsentRequiredError(Exception):
    """Raised when candidate consent for third-party AI processing is missing, withdrawn, or outdated."""

    def __init__(
        self,
        message: str = "Explicit candidate third-party AI consent is required.",
        *,
        error_code: str = "CANDIDATE_CONSENT_REQUIRED",
        user_id: uuid.UUID | None = None,
        consent_type: str = ConsentType.THIRD_PARTY_AI_PROCESSING.value,
        provider: str | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.error_code = error_code
        self.user_id = user_id
        self.consent_type = consent_type
        self.provider = provider


class ConsentVerificationError(ConsentRequiredError):
    """Raised when consent verification fails due to a database or lookup error (fails closed)."""

    def __init__(self, message: str = "Unable to verify candidate consent; external AI processing blocked.") -> None:
        super().__init__(message, error_code="CONSENT_VERIFICATION_FAILED")


def _coerce_uuid(value: uuid.UUID | str | None) -> uuid.UUID | None:
    if value is None:
        return None
    if isinstance(value, uuid.UUID):
        return value
    try:
        return uuid.UUID(str(value).strip())
    except (ValueError, TypeError):
        return None


def _normalize_provider_scope(provider_scope: str | None) -> str:
    if not provider_scope or not provider_scope.strip():
        return DEFAULT_AI_PROVIDER_SCOPE
    tokens = sorted({tok.strip().lower() for tok in provider_scope.split(",") if tok.strip()})
    if not tokens:
        raise ValueError("provider_scope cannot be empty.")
    if tokens != ["gemini"]:
        raise ValueError(
            f"Unsupported AI provider(s) in provider_scope: {', '.join(tokens)}. Only 'gemini' is supported."
        )
    return "gemini"


def _provider_in_scope(provider_scope: str | None, provider: str | None) -> bool:
    target_provider = (provider if provider is not None else "gemini").strip().lower()
    if target_provider not in SUPPORTED_AI_PROVIDERS:
        return False
    if not provider_scope or not provider_scope.strip():
        return False
    tokens = {tok.strip().lower() for tok in provider_scope.split(",") if tok.strip()}
    return target_provider in tokens


def _lock_row_by_id(db: Session, model: Any, row_id: uuid.UUID) -> Any:
    query = db.query(model).filter(model.id == row_id).populate_existing()
    bind = db.get_bind()
    if bind is not None and bind.dialect.name == "postgresql":
        query = query.with_for_update()
    return query.first()


def _lock_candidate_row(db: Session, user_id: uuid.UUID) -> User | None:
    return _lock_row_by_id(db, User, user_id)


def _ensure_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _next_event_timestamp(
    db: Session,
    user_id: uuid.UUID,
    consent_types: set[str],
    now: datetime,
) -> datetime:
    """Returns a strictly monotonic UTC timestamp exceeding all existing consent timestamps
    for `(user_id, consent_types)` so consecutive operations never tie even within 1 tick.
    """
    existing = (
        db.query(Consent)
        .filter(
            Consent.user_id == user_id,
            Consent.consent_type.in_(sorted(consent_types)),
        )
        .populate_existing()
        .all()
    )
    max_ts: datetime | None = None
    for row in existing:
        for candidate_dt in (row.created_at, row.updated_at, row.granted_at, row.revoked_at):
            norm_dt = _ensure_utc(candidate_dt)
            if norm_dt is not None and (max_ts is None or norm_dt > max_ts):
                max_ts = norm_dt

    base_now = _ensure_utc(now) or datetime.now(timezone.utc)
    if max_ts is not None and base_now <= max_ts:
        return max_ts + timedelta(microseconds=1)
    return base_now


def _format_iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    return dt.isoformat()


class ConsentService:
    """Authoritative consent evaluation, grant, and withdrawal manager."""

    @staticmethod
    def get_latest_consent(
        db: Session,
        user_id: uuid.UUID,
        consent_type: str = ConsentType.THIRD_PARTY_AI_PROCESSING.value,
    ) -> Consent | None:
        return (
            db.query(Consent)
            .filter(
                Consent.user_id == user_id,
                Consent.consent_type == consent_type,
            )
            .order_by(
                Consent.created_at.desc(),
                Consent.updated_at.desc(),
                func.coalesce(Consent.revoked_at, Consent.granted_at, Consent.created_at).desc(),
                Consent.agreed.asc(),
                Consent.id.desc(),
            )
            .populate_existing()
            .first()
        )

    @staticmethod
    def evaluate_consent_record(
        record: Consent | None,
        *,
        provider: str | None = None,
        required_version: str = CURRENT_AI_CONSENT_POLICY_VERSION,
    ) -> tuple[bool, str]:
        if provider is not None and provider.strip().lower() not in SUPPORTED_AI_PROVIDERS:
            return False, "unsupported_provider"
        if record is None:
            return False, "not_granted"
        if record.revoked_at is not None or not bool(record.agreed):
            return False, "withdrawn"
        if (record.policy_version or "") != required_version:
            return False, "outdated"
        if not _provider_in_scope(getattr(record, "provider_scope", None), provider):
            return False, "provider_out_of_scope"
        return True, "granted"

    @classmethod
    def check_consent_with_reason(
        cls,
        db: Session | None,
        user_id: uuid.UUID | str | None,
        consent_type: str = ConsentType.THIRD_PARTY_AI_PROCESSING.value,
        *,
        provider: str | None = None,
        required_version: str = CURRENT_AI_CONSENT_POLICY_VERSION,
    ) -> tuple[bool, str]:
        if db is None:
            return False, "verification_failed"

        if provider is not None and provider.strip().lower() not in SUPPORTED_AI_PROVIDERS:
            return False, "unsupported_provider"

        uid = _coerce_uuid(user_id)
        if uid is None:
            return False, "not_granted"

        try:
            user = db.query(User).filter(User.id == uid).populate_existing().first()
            if not user or not user.is_active or (user.role or "").lower() != "candidate":
                return False, "not_granted"

            # Fail closed if any prior record was not revoked vs active; check latest + active invariant
            latest = cls.get_latest_consent(db, uid, consent_type=consent_type)
            allowed, reason = cls.evaluate_consent_record(
                latest,
                provider=provider,
                required_version=required_version,
            )
            if not allowed:
                return False, reason

            # Defense against equal-timestamp ties in append-only tables: if ANY unrevoked active
            # record disagrees with withdrawal or there is no matching current active row, deny.
            active_rows = (
                db.query(Consent)
                .filter(
                    Consent.user_id == uid,
                    Consent.consent_type == consent_type,
                    Consent.agreed.is_(True),
                    Consent.revoked_at.is_(None),
                    Consent.policy_version == required_version,
                )
                .populate_existing()
                .all()
            )
            if not active_rows:
                return False, "not_granted"
            if any(_provider_in_scope(r.provider_scope, provider) for r in active_rows):
                return True, "granted"
            return False, "provider_out_of_scope"
        except Exception as exc:
            logger.error("Consent verification failed for user %s: %s", user_id, exc)
            return False, "verification_failed"

    @classmethod
    def has_valid_consent(
        cls,
        db: Session | None,
        user_id: uuid.UUID | str | None,
        consent_type: str = ConsentType.THIRD_PARTY_AI_PROCESSING.value,
        *,
        provider: str | None = None,
        required_version: str = CURRENT_AI_CONSENT_POLICY_VERSION,
    ) -> bool:
        allowed, _ = cls.check_consent_with_reason(
            db,
            user_id,
            consent_type=consent_type,
            provider=provider,
            required_version=required_version,
        )
        return allowed

    @classmethod
    def require_valid_consent(
        cls,
        db: Session | None,
        user_id: uuid.UUID | str | None,
        consent_type: str = ConsentType.THIRD_PARTY_AI_PROCESSING.value,
        *,
        provider: str | None = None,
        required_version: str = CURRENT_AI_CONSENT_POLICY_VERSION,
    ) -> None:
        allowed, reason = cls.check_consent_with_reason(
            db,
            user_id,
            consent_type=consent_type,
            provider=provider,
            required_version=required_version,
        )
        if allowed:
            return
        if reason == "verification_failed":
            raise ConsentVerificationError()
        uid = _coerce_uuid(user_id)
        raise ConsentRequiredError(
            f"Candidate consent '{consent_type}' is not active ({reason}).",
            user_id=uid,
            consent_type=consent_type,
            provider=provider,
        )

    @staticmethod
    def end_clean_read_transaction(
        db: Session | None,
        *,
        fail_on_error: bool = False,
        fail_on_dirty: bool = False,
    ) -> bool:
        """Ends a clean, read-only SQLAlchemy transaction so the next read starts a fresh DB snapshot.

        Never commits or discards pending ORM changes (`new`, `dirty`, `deleted`) and preserves
        nested savepoint transactions. Returns True if no unsafe open transaction remains, or False
        when pending ORM changes/errors prevent safely ending the transaction (raising
        `ConsentVerificationError` when `fail_on_dirty` or `fail_on_error` is True).
        """
        if db is None:
            return True
        try:
            has_pending_orm = bool(
                getattr(db, "new", ())
                or getattr(db, "dirty", ())
                or getattr(db, "deleted", ())
            )
            if has_pending_orm:
                logger.warning("Cannot end read transaction while session has uncommitted ORM changes.")
                if fail_on_dirty:
                    raise ConsentVerificationError()
                return False

            in_tx = getattr(db, "in_transaction", None)
            in_nested = getattr(db, "in_nested_transaction", None)
            if callable(in_tx) and in_tx():
                if callable(in_nested) and in_nested():
                    return True
                db.commit()
            return True
        except ConsentVerificationError:
            raise
        except Exception as exc:
            logger.warning("Clean read transaction boundary reset failed: %s", type(exc).__name__)
            if fail_on_error:
                raise ConsentVerificationError() from exc
            return False

    @classmethod
    def lock_candidate_row(
        cls,
        db: Session | None,
        user_id: uuid.UUID | str | None,
    ) -> User | None:
        """Acquires the shared candidate/user row lock (`FOR UPDATE` on PostgreSQL)."""
        if db is None:
            raise ConsentVerificationError()
        uid = _coerce_uuid(user_id)
        if uid is None:
            return None
        return _lock_candidate_row(db, uid)

    @classmethod
    def lock_organization_row(
        cls,
        db: Session | None,
        organization_id: uuid.UUID | str | None,
    ) -> Organization | None:
        """Acquires the Organization row lock (`FOR UPDATE` on PostgreSQL)."""
        if db is None:
            raise ConsentVerificationError()
        oid = _coerce_uuid(organization_id)
        if oid is None:
            return None
        return _lock_row_by_id(db, Organization, oid)

    @classmethod
    def lock_organization_for_persistence(
        cls,
        db: Session | None,
        organization_id: uuid.UUID | str | None,
    ) -> Organization:
        """Closes clean read state, acquires the Organization row lock (`FOR UPDATE` on
        PostgreSQL), and fails closed if the organization does not exist.
        """
        if db is None:
            raise ConsentVerificationError()
        if not cls.end_clean_read_transaction(db, fail_on_error=True, fail_on_dirty=True):
            raise ConsentVerificationError()
        try:
            locked_org = cls.lock_organization_row(db, organization_id)
        except ConsentVerificationError:
            raise
        except Exception as exc:
            logger.error("Organization persistence lock acquisition failed: %s", type(exc).__name__)
            raise ConsentVerificationError() from exc

        if not locked_org:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Organization not found.",
            )
        return locked_org

    @classmethod
    def lock_active_user_for_persistence(
        cls,
        db: Session | None,
        user_id: uuid.UUID | str | None,
    ) -> User:
        """Closes clean read state, acquires the shared candidate/user row lock (`FOR UPDATE` on
        PostgreSQL), and fails closed if the account no longer exists or is inactive.
        """
        if db is None:
            raise ConsentVerificationError()
        if not cls.end_clean_read_transaction(db, fail_on_error=True, fail_on_dirty=True):
            raise ConsentVerificationError()
        try:
            locked_user = cls.lock_candidate_row(db, user_id)
        except ConsentVerificationError:
            raise
        except Exception as exc:
            logger.error("User persistence lock acquisition failed: %s", type(exc).__name__)
            raise ConsentVerificationError() from exc

        if not locked_user:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Candidate account no longer exists.",
            )
        if not locked_user.is_active:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Candidate account has been deactivated.",
            )
        return locked_user

    @classmethod
    def verify_consent_for_locked_persistence(
        cls,
        db: Session | None,
        user_id: uuid.UUID | str | None,
        consent_type: str = ConsentType.THIRD_PARTY_AI_PROCESSING.value,
        *,
        provider: str = "gemini",
        required_version: str = CURRENT_AI_CONSENT_POLICY_VERSION,
    ) -> User:
        """Opens a fresh persistence transaction, locks the candidate row identically to
        `withdraw_consent()`, and re-verifies active consent right before persisting AI output.
        """
        if db is None:
            raise ConsentVerificationError()

        normalized_provider = (provider or "").strip().lower()
        if normalized_provider not in SUPPORTED_AI_PROVIDERS:
            raise ConsentRequiredError(
                f"Candidate consent '{consent_type}' is not active (unsupported_provider).",
                user_id=_coerce_uuid(user_id),
                consent_type=consent_type,
                provider=provider,
            )

        uid = _coerce_uuid(user_id)
        if uid is None:
            raise ConsentRequiredError(
                f"Candidate consent '{consent_type}' is not active (not_granted).",
                user_id=None,
                consent_type=consent_type,
                provider=provider,
            )

        if not cls.end_clean_read_transaction(db, fail_on_error=True, fail_on_dirty=True):
            raise ConsentVerificationError()
        try:
            locked_user = _lock_candidate_row(db, uid)
        except Exception as exc:
            logger.error("Consent persistence lock acquisition failed: %s", type(exc).__name__)
            raise ConsentVerificationError() from exc

        if not locked_user or not locked_user.is_active or (locked_user.role or "").lower() != "candidate":
            raise ConsentRequiredError(
                f"Candidate consent '{consent_type}' is not active (not_granted).",
                user_id=uid,
                consent_type=consent_type,
                provider=provider,
            )

        cls.require_valid_consent(
            db,
            uid,
            consent_type=consent_type,
            provider=normalized_provider,
            required_version=required_version,
        )
        return locked_user

    @classmethod
    def get_consent_status(
        cls,
        db: Session,
        user: User,
        consent_type: str = ConsentType.THIRD_PARTY_AI_PROCESSING.value,
    ) -> dict[str, Any]:
        latest = cls.get_latest_consent(db, user.id, consent_type=consent_type)
        is_active, state = cls.check_consent_with_reason(
            db, user.id, consent_type=consent_type
        )

        # If no direct v2 record exists yet, surface legacy v1 consent only as outdated (never active)
        legacy_outdated = False
        if latest is None and consent_type == ConsentType.THIRD_PARTY_AI_PROCESSING.value:
            legacy_row = (
                db.query(Consent)
                .filter(
                    Consent.user_id == user.id,
                    Consent.consent_type.in_(sorted(LEGACY_AI_CONSENT_TYPES)),
                )
                .order_by(Consent.created_at.desc(), Consent.updated_at.desc(), Consent.id.desc())
                .populate_existing()
                .first()
            )
            if legacy_row is not None and legacy_row.agreed and legacy_row.revoked_at is None:
                legacy_outdated = True
                state = "outdated"
                latest = legacy_row

        return {
            "consent_type": consent_type,
            "status": state if not legacy_outdated else "outdated",
            "agreed": bool(is_active),
            "is_active": bool(is_active),
            "outdated": state == "outdated" or legacy_outdated,
            "policy_version": latest.policy_version if latest else None,
            "current_policy_version": CURRENT_AI_CONSENT_POLICY_VERSION,
            "provider_scope": latest.provider_scope if latest else None,
            "granted_at": _format_iso(latest.granted_at or latest.created_at) if (latest and latest.agreed) else None,
            "revoked_at": _format_iso(latest.revoked_at) if latest else None,
            "updated_at": _format_iso(latest.updated_at or latest.revoked_at or latest.granted_at or latest.created_at) if latest else None,
            "disclosure": AI_CONSENT_DISCLOSURE,
        }

    @classmethod
    def grant_consent(
        cls,
        db: Session,
        user: User,
        *,
        consent_type: str = ConsentType.THIRD_PARTY_AI_PROCESSING.value,
        policy_version: str,
        provider_scope: str | None = None,
        request: Request | None = None,
        mark_enqueue_pending: bool = False,
    ) -> dict[str, Any]:
        if (user.role or "").lower() != "candidate":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Forbidden: Only candidates may grant their own AI consent.",
            )

        if policy_version.strip() != CURRENT_AI_CONSENT_POLICY_VERSION:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"Unsupported or outdated policy_version '{policy_version}'. "
                    f"Current policy version is '{CURRENT_AI_CONSENT_POLICY_VERSION}'."
                ),
            )

        try:
            normalized_scope = _normalize_provider_scope(provider_scope)
        except ValueError as err:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(err)) from err

        now = datetime.now(timezone.utc)
        ip_addr = get_client_ip(request) if request else None

        try:
            locked_user = _lock_candidate_row(db, user.id)
            if not locked_user or not locked_user.is_active:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Candidate account is inactive or not found.",
                )

            # Supersede any prior active/unrevoked current-version rows while retaining
            # historical v1.0/v2.0 consent records intact for auditability.
            supersede_ts = _next_event_timestamp(db, user.id, {consent_type}, now)
            prior_active = (
                db.query(Consent)
                .filter(
                    Consent.user_id == user.id,
                    Consent.consent_type == consent_type,
                    Consent.policy_version == CURRENT_AI_CONSENT_POLICY_VERSION,
                    or_(Consent.revoked_at.is_(None), Consent.agreed.is_(True)),
                )
                .populate_existing()
                .all()
            )
            for old in prior_active:
                old.agreed = False
                old.revoked_at = supersede_ts
                old.updated_at = supersede_ts
                if getattr(old, "embedding_enqueue_status", None) == "pending":
                    old.embedding_enqueue_status = "cancelled"

            grant_ts = supersede_ts + timedelta(microseconds=1) if prior_active else supersede_ts

            enqueue_status = (
                "pending"
                if (mark_enqueue_pending and consent_type == ConsentType.THIRD_PARTY_AI_PROCESSING.value)
                else "not_applicable"
            )
            consent = Consent(
                user_id=user.id,
                consent_type=consent_type,
                agreed=True,
                policy_version=CURRENT_AI_CONSENT_POLICY_VERSION,
                provider_scope=normalized_scope,
                embedding_enqueue_status=enqueue_status,
                ip_address=ip_addr[:100] if ip_addr else None,
                granted_at=grant_ts,
                revoked_at=None,
                created_at=grant_ts,
                updated_at=grant_ts,
            )
            db.add(consent)
            db.flush()

            record_audit_log(
                db=db,
                action="consent_granted",
                entity_type="consent",
                entity_id=consent.id,
                user_id=user.id,
                details={
                    "consent_type": consent_type,
                    "policy_version": CURRENT_AI_CONSENT_POLICY_VERSION,
                    "provider_scope": normalized_scope,
                },
                request=request,
            )
            db.commit()
        except HTTPException:
            db.rollback()
            raise
        except Exception:
            db.rollback()
            raise

        return cls.get_consent_status(db, user, consent_type=consent_type)

    @staticmethod
    def mark_embedding_job_terminal(
        job_rec: EmbeddingJob,
        *,
        reason: str,
        now: datetime | None = None,
        failure_kind: str = "consent_denied",
    ) -> None:
        """Marks an embedding job safely terminal and invalidates active leases."""
        event_ts = _ensure_utc(now) or datetime.now(timezone.utc)
        if job_rec.job_status != "cancelled":
            job_rec.job_status = "failed"
        job_rec.last_error = (reason or "Embedding job terminated.")[:500]
        if hasattr(job_rec, "last_failure_kind"):
            job_rec.last_failure_kind = failure_kind
        job_rec.next_retry_at = None
        job_rec.retry_count = max(int(job_rec.retry_count or 0), int(job_rec.max_retries or 3))
        if hasattr(job_rec, "claim_token"):
            job_rec.claim_token = None
        if hasattr(job_rec, "lease_expires_at"):
            job_rec.lease_expires_at = None
        if hasattr(job_rec, "claim_generation"):
            job_rec.claim_generation = int(getattr(job_rec, "claim_generation", 0) or 0) + 1
        job_rec.updated_at = event_ts

    @classmethod
    def cancel_resume_embedding_jobs(
        cls,
        db: Session,
        resume_ids: list[uuid.UUID],
        *,
        reason: str = "Candidate third-party AI consent withdrawn.",
        now: datetime | None = None,
        failure_kind: str = "consent_denied",
    ) -> int:
        """Cancels pending, processing, and retryable failed resume embedding jobs atomically."""
        if not resume_ids:
            return 0
        event_ts = _ensure_utc(now) or datetime.now(timezone.utc)
        cancellable_jobs = (
            db.query(EmbeddingJob)
            .filter(
                EmbeddingJob.target_type == "resume",
                EmbeddingJob.target_id.in_(resume_ids),
                or_(
                    EmbeddingJob.job_status.in_(("pending", "processing")),
                    and_(
                        EmbeddingJob.job_status == "failed",
                        or_(
                            EmbeddingJob.next_retry_at.is_not(None),
                            and_(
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
                    ),
                ),
            )
            .populate_existing()
            .all()
        )
        cancelled_count = 0
        for job_rec in cancellable_jobs:
            cls.mark_embedding_job_terminal(
                job_rec,
                reason=reason,
                now=event_ts,
                failure_kind=failure_kind,
            )
            cancelled_count += 1
        return cancelled_count

    @classmethod
    def withdraw_consent(
        cls,
        db: Session,
        user: User,
        *,
        consent_type: str = ConsentType.THIRD_PARTY_AI_PROCESSING.value,
        reason: str | None = None,
        request: Request | None = None,
    ) -> tuple[dict[str, Any], list[uuid.UUID], int]:
        """Revokes candidate consent, deletes stored resume section embeddings,
        and stops pending resume embedding jobs without altering historical scores/logs.
        Returns (status_payload, affected_resume_ids, deleted_embeddings_count).
        """
        if (user.role or "").lower() != "candidate":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Forbidden: Only candidates may withdraw their own AI consent.",
            )

        now = datetime.now(timezone.utc)
        ip_addr = get_client_ip(request) if request else None
        types_to_revoke = {consent_type}
        if consent_type == ConsentType.THIRD_PARTY_AI_PROCESSING.value:
            types_to_revoke.update(LEGACY_AI_CONSENT_TYPES)

        deleted_embeddings_count = 0
        affected_resume_ids: list[uuid.UUID] = []

        try:
            locked_user = _lock_candidate_row(db, user.id)
            if not locked_user:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Candidate user not found.",
                )

            event_ts = _next_event_timestamp(db, user.id, types_to_revoke, now)

            existing_rows = (
                db.query(Consent)
                .filter(
                    Consent.user_id == user.id,
                    Consent.consent_type == consent_type,
                    Consent.policy_version == CURRENT_AI_CONSENT_POLICY_VERSION,
                )
                .populate_existing()
                .all()
            )
            for row in existing_rows:
                if row.agreed or row.revoked_at is None or getattr(row, "embedding_enqueue_status", None) == "pending":
                    row.agreed = False
                    if row.revoked_at is None:
                        row.revoked_at = event_ts
                    if getattr(row, "embedding_enqueue_status", None) == "pending":
                        row.embedding_enqueue_status = "cancelled"
                    row.updated_at = event_ts

            revocation_row = Consent(
                user_id=user.id,
                consent_type=consent_type,
                agreed=False,
                policy_version=CURRENT_AI_CONSENT_POLICY_VERSION,
                provider_scope=DEFAULT_AI_PROVIDER_SCOPE,
                ip_address=ip_addr[:100] if ip_addr else None,
                granted_at=None,
                revoked_at=event_ts,
                created_at=event_ts,
                updated_at=event_ts,
            )
            db.add(revocation_row)
            db.flush()

            cancelled_jobs_count = 0
            if consent_type == ConsentType.THIRD_PARTY_AI_PROCESSING.value:
                affected_resume_ids = [
                    r[0]
                    for r in db.query(Resume.id).filter(Resume.candidate_id == user.id).all()
                ]
                if affected_resume_ids:
                    deleted_embeddings_count = (
                        db.query(ResumeSectionEmbedding)
                        .filter(ResumeSectionEmbedding.resume_id.in_(affected_resume_ids))
                        .delete(synchronize_session="fetch")
                    )
                    cancelled_jobs_count = cls.cancel_resume_embedding_jobs(
                        db,
                        affected_resume_ids,
                        reason="Candidate third-party AI consent withdrawn.",
                        now=event_ts,
                    )

            record_audit_log(
                db=db,
                action="consent_withdrawn",
                entity_type="consent",
                entity_id=revocation_row.id,
                user_id=user.id,
                details={
                    "consent_type": consent_type,
                    "policy_version": CURRENT_AI_CONSENT_POLICY_VERSION,
                    "deleted_embeddings_count": deleted_embeddings_count,
                    "cancelled_jobs_count": cancelled_jobs_count,
                    "affected_resumes_count": len(affected_resume_ids),
                    "reason": reason,
                },
                request=request,
            )
            db.commit()
        except HTTPException:
            db.rollback()
            raise
        except Exception:
            db.rollback()
            raise

        status_payload = cls.get_consent_status(db, user, consent_type=consent_type)
        status_payload["deleted_embeddings_count"] = deleted_embeddings_count
        status_payload["cancelled_jobs_count"] = cancelled_jobs_count
        return status_payload, affected_resume_ids, deleted_embeddings_count

    @staticmethod
    async def invalidate_withdrawn_caches(resume_ids: list[uuid.UUID]) -> dict[str, Any]:
        """Invalidates Redis semantic match caches for affected candidate resumes and
        returns a structured, non-PII observability summary (never raises or rolls back DB).
        """
        if not resume_ids:
            return {
                "status": "not_applicable",
                "succeeded": True,
                "resumes_targeted": 0,
                "resumes_invalidated": 0,
                "resumes_failed": 0,
                "keys_deleted": 0,
            }

        resumes_invalidated = 0
        resumes_failed = 0
        keys_deleted = 0

        for resume_id in resume_ids:
            ok, deleted = await cache_service.delete_pattern_with_status(f"sem_match:{resume_id}:*")
            if ok:
                resumes_invalidated += 1
                keys_deleted += deleted
            else:
                resumes_failed += 1

        if resumes_failed == 0:
            inv_status = "succeeded"
            succeeded = True
        elif resumes_invalidated > 0:
            inv_status = "partial"
            succeeded = False
            logger.warning(
                "Partial Redis semantic cache invalidation after consent withdrawal: invalidated=%d failed=%d keys_deleted=%d",
                resumes_invalidated,
                resumes_failed,
                keys_deleted,
            )
        else:
            inv_status = "failed"
            succeeded = False
            logger.warning(
                "Redis semantic cache invalidation failed after consent withdrawal: targeted=%d failed=%d",
                len(resume_ids),
                resumes_failed,
            )

        return {
            "status": inv_status,
            "succeeded": succeeded,
            "resumes_targeted": len(resume_ids),
            "resumes_invalidated": resumes_invalidated,
            "resumes_failed": resumes_failed,
            "keys_deleted": keys_deleted,
        }

    @classmethod
    def invalidate_withdrawn_caches_sync(cls, resume_ids: list[uuid.UUID]) -> dict[str, Any]:
        """Synchronous bridge for post-commit Redis semantic cache invalidation without blocking DB."""
        if not resume_ids:
            return {
                "status": "not_applicable",
                "succeeded": True,
                "resumes_targeted": 0,
                "resumes_invalidated": 0,
                "resumes_failed": 0,
                "keys_deleted": 0,
            }
        try:
            try:
                import anyio

                return anyio.from_thread.run(cls.invalidate_withdrawn_caches, resume_ids)
            except RuntimeError:
                pass

            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:
                loop = None

            if loop and loop.is_running():
                with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
                    return executor.submit(asyncio.run, cls.invalidate_withdrawn_caches(resume_ids)).result()
            return asyncio.run(cls.invalidate_withdrawn_caches(resume_ids))
        except Exception as exc:
            logger.warning(
                "Synchronous semantic cache invalidation failed after commit: %s",
                type(exc).__name__,
            )
            return {
                "status": "failed",
                "succeeded": False,
                "resumes_targeted": len(resume_ids),
                "resumes_invalidated": 0,
                "resumes_failed": len(resume_ids),
                "keys_deleted": 0,
            }


consent_service = ConsentService()

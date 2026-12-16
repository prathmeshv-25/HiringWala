"""
HiringWala Durable Storage Deletion Worker.
Background worker that securely processes pending storage deletion jobs across
Supabase Storage and local disks with exponential backoff retries, atomic job claiming,
crash recovery, and abandoned staged-file cleanup.
"""

from itertools import chain
import logging
import os
import tempfile
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.db.models.organization import Organization
from app.db.models.resume import Resume
from app.db.models.storage_deletion_job import StorageDeletionJob
from app.db.models.user import User
from app.services.consent.consent_service import ConsentService
from app.services.storage.storage_service import (
    delete_from_storage,
    get_private_avatars_dir,
    get_private_org_logos_dir,
    get_private_storage_dir,
    StorageDeleteError,
    validate_safe_local_storage_path,
    validate_supabase_object_path,
)

logger = logging.getLogger("hiringwala.storage.worker")
settings = get_settings()

_WORKER_SUPABASE_DELETE_TIMEOUT_SECONDS = 3.0


class ActiveAvatarReferenceError(StorageDeleteError):
    """Raised when an avatar deletion job targets a path still referenced by a User row."""


class UnresolvableAvatarOwnerError(StorageDeleteError):
    """Raised when an avatar deletion job lacks a safely parseable candidate owner UUID."""


class ActiveOrganizationLogoReferenceError(StorageDeleteError):
    """Raised when an organization-logo deletion job targets a path still referenced by an Organization row."""


class UnresolvableOrganizationLogoOwnerError(StorageDeleteError):
    """Raised when an organization-logo deletion job lacks a valid owning Organization row."""


def _parse_canonical_uuid_segment(raw_segment: str | None) -> uuid.UUID | None:
    if not raw_segment:
        return None
    stripped = str(raw_segment).strip()
    try:
        parsed = uuid.UUID(stripped)
    except (ValueError, TypeError):
        return None
    if str(parsed) != stripped.lower():
        return None
    return parsed


def _extract_scoped_owner_uuid(
    *,
    storage_provider: str,
    local_dir_name: str,
    safe_local_path: Path | None = None,
    clean_supabase_key: str | None = None,
    exact_two_segments: bool = False,
) -> uuid.UUID | None:
    """Safely parses the owning entity UUID from a validated scoped storage path."""
    first_segment: str | None = None
    filename_segment: str | None = None
    if storage_provider == "local" and safe_local_path is not None:
        scoped_root = (Path(settings.storage_dir) / local_dir_name).resolve()
        try:
            rel = safe_local_path.resolve().relative_to(scoped_root)
            segment_ok = len(rel.parts) == 2 if exact_two_segments else len(rel.parts) >= 2
            if segment_ok:
                first_segment = rel.parts[0]
                filename_segment = rel.parts[-1]
        except Exception:
            first_segment = None
    elif storage_provider == "supabase" and clean_supabase_key:
        parts = clean_supabase_key.split("/")
        segment_ok = len(parts) == 2 if exact_two_segments else len(parts) >= 2
        if segment_ok:
            first_segment = parts[0]
            filename_segment = parts[-1]

    if not first_segment or not filename_segment or filename_segment in (".", "..") or not filename_segment.strip():
        return None
    if exact_two_segments:
        return _parse_canonical_uuid_segment(first_segment)
    try:
        return uuid.UUID(str(first_segment).strip())
    except (ValueError, TypeError):
        return None


def _extract_avatar_owner_uuid(
    *,
    storage_provider: str,
    safe_local_path: Path | None = None,
    clean_supabase_key: str | None = None,
) -> uuid.UUID | None:
    """Safely parses the owning candidate UUID from a validated avatar storage path."""
    return _extract_scoped_owner_uuid(
        storage_provider=storage_provider,
        local_dir_name="avatars",
        safe_local_path=safe_local_path,
        clean_supabase_key=clean_supabase_key,
        exact_two_segments=False,
    )


def _extract_org_logo_owner_uuid(
    *,
    storage_provider: str,
    safe_local_path: Path | None = None,
    clean_supabase_key: str | None = None,
) -> uuid.UUID | None:
    """Safely parses the owning Organization UUID from an exact ``{org_uuid}/{filename}`` path."""
    return _extract_scoped_owner_uuid(
        storage_provider=storage_provider,
        local_dir_name="organization-logos",
        safe_local_path=safe_local_path,
        clean_supabase_key=clean_supabase_key,
        exact_two_segments=True,
    )


def _collect_local_scoped_reference_paths(
    raw_job_path: str,
    safe_path: Path,
    *,
    require_avatars_dir: bool = False,
    require_org_logos_dir: bool = False,
) -> set[str]:
    """Collects validated local path variants, including any pre-staged original path."""
    paths: set[str] = {raw_job_path, str(safe_path)}
    if ".deleting_" in safe_path.name:
        original_name = safe_path.name.rsplit(".deleting_", 1)[0]
        if original_name and "/" not in original_name and "\\" not in original_name and original_name not in (".", ".."):
            original_candidate = safe_path.with_name(original_name)
            safe_orig = validate_safe_local_storage_path(
                str(original_candidate),
                require_avatars_dir=require_avatars_dir,
                require_org_logos_dir=require_org_logos_dir,
            )
            paths.add(str(original_candidate))
            paths.add(str(safe_orig))
    return paths


def _collect_local_avatar_reference_paths(raw_job_path: str, safe_path: Path) -> set[str]:
    return _collect_local_scoped_reference_paths(
        raw_job_path,
        safe_path,
        require_avatars_dir=True,
    )


def _collect_local_org_logo_reference_paths(raw_job_path: str, safe_path: Path) -> set[str]:
    return _collect_local_scoped_reference_paths(
        raw_job_path,
        safe_path,
        require_org_logos_dir=True,
    )


def _assert_avatar_not_referenced(
    db: Session,
    candidate_paths: set[str],
    locked_owner: User | None = None,
) -> None:
    """Refuses avatar deletion if any User row (checked under lock when available) still points to it."""
    clean_paths = {p.strip() for p in candidate_paths if p and p.strip()}
    if not clean_paths:
        return
    if locked_owner is not None:
        owner_path = (locked_owner.avatar_storage_path or "").strip()
        if owner_path in clean_paths:
            raise ActiveAvatarReferenceError(
                "Active reference conflict: avatar path is still referenced by a user."
            )
    if (
        db.query(User.id)
        .filter(User.avatar_storage_path.in_(sorted(clean_paths)))
        .populate_existing()
        .first()
        is not None
    ):
        raise ActiveAvatarReferenceError(
            "Active reference conflict: avatar path is still referenced by a user."
        )


def _assert_org_logo_not_referenced(
    db: Session,
    candidate_paths: set[str],
    locked_org: Organization,
    *,
    bucket: str | None = None,
) -> None:
    """Refuses organization-logo deletion if the locked Organization or any row still points to it."""
    clean_paths = {p.strip() for p in candidate_paths if p and p.strip()}
    if not clean_paths:
        return

    owner_path = (locked_org.logo_storage_path or "").strip()
    owner_variants = {owner_path} if owner_path else set()
    if owner_path and bucket:
        prefix = f"{bucket}/"
        if owner_path.startswith(prefix):
            owner_variants.add(owner_path[len(prefix) :])
        else:
            owner_variants.add(f"{bucket}/{owner_path}")

    if owner_variants & clean_paths:
        raise ActiveOrganizationLogoReferenceError(
            "Active reference conflict: organization logo path is still referenced by an organization."
        )

    if (
        db.query(Organization.id)
        .filter(Organization.logo_storage_path.in_(sorted(clean_paths)))
        .populate_existing()
        .first()
        is not None
    ):
        raise ActiveOrganizationLogoReferenceError(
            "Active reference conflict: organization logo path is still referenced by an organization."
        )


_RESERVED_SUPABASE_BUCKETS: dict[str, tuple[str, ...]] = {
    "avatar": ("resumes", "organization-logos"),
    "resume": ("avatars", "organization-logos"),
    "organization_logo": ("avatars", "resumes"),
}


def _validate_supabase_bucket_name(raw_bucket: str) -> None:
    if (
        not raw_bucket
        or raw_bucket in (".", "..")
        or any(ch in raw_bucket for ch in ("/", "\\", "?", "#", "\x00"))
        or any(ord(ch) < 32 or ch.isspace() for ch in raw_bucket)
    ):
        raise StorageDeleteError(
            f"Security violation: malformed Supabase storage bucket '{raw_bucket}'."
        )


def _reject_conflicting_supabase_prefixes(
    resource_type: str,
    raw_path: str,
    clean_key: str,
) -> None:
    for forbidden in _RESERVED_SUPABASE_BUCKETS[resource_type]:
        prefix = f"{forbidden}/"
        if raw_path.startswith(prefix) or clean_key.startswith(prefix):
            raise StorageDeleteError(
                f"Security violation: '{resource_type}' deletion job cannot target reserved '{prefix}' path."
            )


def _classify_supabase_job(job: StorageDeletionJob) -> tuple[str, str, str]:
    """Resolves ``(bucket, resource_kind, clean_key)`` for a Supabase deletion job.

    - Rejects unknown non-null ``resource_type`` values fail-closed.
    - Requires an explicit, non-empty, syntactically valid ``storage_bucket`` for all typed jobs.
    - Rejects cross-type reserved buckets and reserved path prefixes (avatars/resumes/organization-logos).
    - Preserves legacy ``resource_type IS NULL`` resolution only from explicit reserved buckets or
      already-valid unambiguous ``resumes/`` or ``avatars/`` keys; fails closed on everything else.
    """
    if job.resource_type not in (None, "avatar", "resume", "organization_logo"):
        raise StorageDeleteError(
            f"Security violation: unsupported storage resource type '{job.resource_type}'."
        )

    if job.storage_bucket is not None and job.storage_bucket != job.storage_bucket.strip():
        raise StorageDeleteError("Security violation: invalid whitespace in Supabase storage_bucket.")

    # Pre-validate raw storage_path before any prefix check so leading/trailing slashes,
    # whitespace, encoded traversal, or control chars fail closed immediately.
    validate_supabase_object_path(job.storage_path, bucket=None)
    raw_path = job.storage_path
    raw_bucket = (job.storage_bucket or "").strip()

    if job.resource_type in ("avatar", "resume", "organization_logo"):
        if not raw_bucket:
            raise StorageDeleteError(
                f"Security violation: typed Supabase deletion job '{job.resource_type}' missing storage_bucket."
            )
        _validate_supabase_bucket_name(raw_bucket)
        if raw_bucket in _RESERVED_SUPABASE_BUCKETS[job.resource_type]:
            raise StorageDeleteError(
                f"Security violation: '{job.resource_type}' deletion job cannot target reserved bucket '{raw_bucket}'."
            )
        clean_key = validate_supabase_object_path(raw_path, bucket=raw_bucket)
        _reject_conflicting_supabase_prefixes(job.resource_type, raw_path, clean_key)
        return raw_bucket, job.resource_type, clean_key

    # Legacy pre-0015 job (resource_type IS NULL)
    if raw_bucket == "resumes":
        clean_key = validate_supabase_object_path(raw_path, bucket="resumes")
        _reject_conflicting_supabase_prefixes("resume", raw_path, clean_key)
        return "resumes", "resume", clean_key
    if raw_bucket == "organization-logos":
        clean_key = validate_supabase_object_path(raw_path, bucket="organization-logos")
        _reject_conflicting_supabase_prefixes("organization_logo", raw_path, clean_key)
        return "organization-logos", "organization_logo", clean_key
    if raw_bucket == "avatars":
        clean_key = validate_supabase_object_path(raw_path, bucket="avatars")
        _reject_conflicting_supabase_prefixes("avatar", raw_path, clean_key)
        return "avatars", "avatar", clean_key
    if raw_bucket:
        raise StorageDeleteError(
            f"Security violation: ambiguous legacy Supabase bucket '{raw_bucket}' with null resource_type."
        )

    if raw_path.startswith("resumes/"):
        clean_key = validate_supabase_object_path(raw_path, bucket="resumes")
        _reject_conflicting_supabase_prefixes("resume", raw_path, clean_key)
        return "resumes", "resume", clean_key
    if raw_path.startswith("avatars/"):
        clean_key = validate_supabase_object_path(raw_path, bucket="avatars")
        _reject_conflicting_supabase_prefixes("avatar", raw_path, clean_key)
        return "avatars", "avatar", clean_key

    raise StorageDeleteError(
        "Security violation: ambiguous legacy Supabase deletion job missing resource_type and storage_bucket."
    )


def _lock_and_verify_avatar_not_referenced(
    db: Session,
    *,
    storage_provider: str,
    reference_paths: set[str],
    safe_local_path: Path | None = None,
    clean_supabase_key: str | None = None,
) -> None:
    """Requires a valid candidate UUID from the path, acquires row lock, and checks active references."""
    owner_uuid = _extract_avatar_owner_uuid(
        storage_provider=storage_provider,
        safe_local_path=safe_local_path,
        clean_supabase_key=clean_supabase_key,
    )
    if owner_uuid is None:
        raise UnresolvableAvatarOwnerError(
            "Blocked avatar deletion: unable to parse valid candidate owner UUID from storage path."
        )

    locked_owner = ConsentService.lock_candidate_row(db, owner_uuid)
    _assert_avatar_not_referenced(db, reference_paths, locked_owner=locked_owner)


def _lock_and_verify_org_logo_not_referenced(
    db: Session,
    *,
    storage_provider: str,
    reference_paths: set[str],
    safe_local_path: Path | None = None,
    clean_supabase_key: str | None = None,
    bucket: str | None = None,
) -> None:
    """Requires a valid organization UUID and existing Organization row lock before deletion."""
    org_uuid = _extract_org_logo_owner_uuid(
        storage_provider=storage_provider,
        safe_local_path=safe_local_path,
        clean_supabase_key=clean_supabase_key,
    )
    if org_uuid is None:
        raise UnresolvableOrganizationLogoOwnerError(
            "Blocked organization-logo deletion: unable to parse valid organization owner UUID from storage path."
        )

    locked_org = ConsentService.lock_organization_row(db, org_uuid)
    if locked_org is None:
        raise UnresolvableOrganizationLogoOwnerError(
            "Blocked organization-logo deletion: owning organization record not found."
        )

    _assert_org_logo_not_referenced(
        db,
        reference_paths,
        locked_org,
        bucket=bucket,
    )


def validate_safe_storage_path(path_str: str) -> Path:
    """Validates that a local storage path is strictly within the allowed storage root.
    Prevents path traversal (e.g. ../../etc/passwd) and symlink attacks.
    Raises StorageDeleteError if the path is invalid or attempts traversal.
    """
    return validate_safe_local_storage_path(path_str, require_avatars_dir=False)


def recover_crashed_jobs(db: Session, crash_timeout_seconds: int = 300) -> int:
    """Recovers jobs that were left in 'processing' status due to a worker crash or unexpected kill.
    Resets them to 'failed' with exponential backoff or 'exhausted' if max retries exceeded.
    """
    cutoff = datetime.now(timezone.utc) - timedelta(seconds=crash_timeout_seconds)
    stuck_jobs = (
        db.query(StorageDeletionJob)
        .filter(
            StorageDeletionJob.job_status == "processing",
            StorageDeletionJob.updated_at < cutoff,
        )
        .all()
    )

    recovered = 0
    now = datetime.now(timezone.utc)
    for job in stuck_jobs:
        job.retry_count += 1
        job.last_error = f"Worker crash or timeout detected (no heartbeat since {job.updated_at})."
        if job.retry_count >= job.max_retries:
            job.job_status = "exhausted"
        else:
            job.job_status = "failed"
            backoff = min(3600, 15 * (2 ** (job.retry_count - 1)))
            job.next_retry_at = now + timedelta(seconds=backoff)
        job.updated_at = now
        recovered += 1

    if recovered > 0:
        db.commit()
        logger.warning("Recovered %d crashed/stuck storage deletion jobs.", recovered)

    return recovered


def claim_and_process_jobs(db: Session, batch_size: int = 10) -> dict[str, int]:
    """Atomically claims and processes a batch of eligible deletion jobs.
    Uses pessimistic locking (FOR UPDATE SKIP LOCKED) on PostgreSQL to prevent
    concurrent double-processing across multiple worker instances.
    """
    recover_crashed_jobs(db)

    now = datetime.now(timezone.utc)
    query = (
        db.query(StorageDeletionJob)
        .filter(
            StorageDeletionJob.job_status.in_(["pending", "failed"]),
            StorageDeletionJob.retry_count < StorageDeletionJob.max_retries,
            or_(
                StorageDeletionJob.next_retry_at.is_(None),
                StorageDeletionJob.next_retry_at <= now,
            ),
        )
        .order_by(StorageDeletionJob.created_at.asc())
        .limit(batch_size)
    )

    # Attempt pessimistic row-level locking if supported by dialect (e.g. PostgreSQL)
    try:
        bind = db.get_bind() if hasattr(db, "get_bind") else db.bind
        if bind and bind.dialect.name == "postgresql":
            query = query.with_for_update(skip_locked=True)
    except Exception:
        pass

    jobs = query.all()
    if not jobs:
        return {"processed": 0, "succeeded": 0, "failed": 0}

    # Mark claimed jobs as 'processing'
    job_ids = [j.id for j in jobs]
    for job in jobs:
        job.job_status = "processing"
        job.updated_at = now
    db.commit()

    succeeded = 0
    failed = 0

    for job_id in job_ids:
        # Re-fetch each job in a fresh unit of work to isolate outcomes
        job = db.query(StorageDeletionJob).filter(StorageDeletionJob.id == job_id).first()
        if not job or job.job_status != "processing":
            continue

        try:
            if job.resource_type not in (None, "avatar", "resume", "organization_logo"):
                raise StorageDeleteError(
                    f"Security violation: unsupported storage resource type '{job.resource_type}'."
                )

            if job.storage_provider == "local":
                safe_path = validate_safe_storage_path(job.storage_path)
                avatars_root = (Path(settings.storage_dir) / "avatars").resolve()
                org_logos_root = (Path(settings.storage_dir) / "organization-logos").resolve()
                if job.resource_type == "avatar":
                    safe_path = validate_safe_local_storage_path(
                        str(safe_path),
                        require_avatars_dir=True,
                    )
                elif job.resource_type == "organization_logo":
                    safe_path = validate_safe_local_storage_path(
                        str(safe_path),
                        require_org_logos_dir=True,
                    )
                elif job.resource_type == "resume":
                    if safe_path.is_relative_to(avatars_root) or safe_path.is_relative_to(org_logos_root):
                        raise StorageDeleteError(
                            "Security violation: resume deletion job cannot target avatars or organization-logos directory."
                        )
                else:
                    # Historical pre-0015 local job (resource_type IS NULL):
                    # Fail closed when both resource_type and bucket are absent/blank; allow general
                    # resume path validation (excluding avatars/ and organization-logos/) only for
                    # explicit legacy "resumes" bucket jobs; enforce strict directory containment for
                    # "organization-logos", "avatars", and any custom/unknown bucket.
                    bucket_name = (job.storage_bucket or "").strip()
                    if not bucket_name:
                        raise StorageDeleteError(
                            "Security violation: ambiguous local deletion job missing resource_type and storage_bucket."
                        )
                    if bucket_name == "resumes":
                        if safe_path.is_relative_to(avatars_root) or safe_path.is_relative_to(org_logos_root):
                            raise StorageDeleteError(
                                "Security violation: legacy resume deletion job cannot target avatars or organization-logos directory."
                            )
                    elif bucket_name == "organization-logos":
                        safe_path = validate_safe_local_storage_path(
                            str(safe_path),
                            require_org_logos_dir=True,
                        )
                    else:
                        safe_path = validate_safe_local_storage_path(
                            str(safe_path),
                            require_avatars_dir=True,
                        )
                is_local_avatar_job = job.resource_type == "avatar" or (
                    job.resource_type is None
                    and (job.storage_bucket or "").strip() not in ("", "resumes", "organization-logos")
                )
                is_local_org_logo_job = job.resource_type == "organization_logo" or (
                    job.resource_type is None
                    and (job.storage_bucket or "").strip() == "organization-logos"
                )
                if is_local_avatar_job:
                    reference_paths = _collect_local_avatar_reference_paths(job.storage_path, safe_path)
                    _lock_and_verify_avatar_not_referenced(
                        db,
                        storage_provider="local",
                        reference_paths=reference_paths,
                        safe_local_path=safe_path,
                    )
                elif is_local_org_logo_job:
                    reference_paths = _collect_local_org_logo_reference_paths(job.storage_path, safe_path)
                    _lock_and_verify_org_logo_not_referenced(
                        db,
                        storage_provider="local",
                        reference_paths=reference_paths,
                        safe_local_path=safe_path,
                    )
                if safe_path.is_file():
                    safe_path.unlink()
            elif job.storage_provider == "supabase":
                bucket, resource_kind, clean_key = _classify_supabase_job(job)
                timeout_secs = 10.0
                if resource_kind == "avatar":
                    _lock_and_verify_avatar_not_referenced(
                        db,
                        storage_provider="supabase",
                        reference_paths={job.storage_path, clean_key, f"{bucket}/{clean_key}"},
                        clean_supabase_key=clean_key,
                    )
                    timeout_secs = _WORKER_SUPABASE_DELETE_TIMEOUT_SECONDS
                elif resource_kind == "organization_logo":
                    _lock_and_verify_org_logo_not_referenced(
                        db,
                        storage_provider="supabase",
                        reference_paths={job.storage_path, clean_key, f"{bucket}/{clean_key}"},
                        clean_supabase_key=clean_key,
                        bucket=bucket,
                    )
                    timeout_secs = _WORKER_SUPABASE_DELETE_TIMEOUT_SECONDS
                delete_from_storage(
                    storage_provider="supabase",
                    storage_path=job.storage_path,
                    bucket=bucket,
                    raise_on_error=True,
                    timeout_seconds=timeout_secs,
                )
            else:
                raise StorageDeleteError(f"Unsupported storage provider: '{job.storage_provider}'")

            job.job_status = "completed"
            job.last_error = None
            job.updated_at = datetime.now(timezone.utc)
            db.commit()
            succeeded += 1
            logger.info("Storage deletion job %s completed successfully (%s: %s).", job.id, job.storage_provider, job.storage_path)

        except Exception as exc:
            try:
                db.rollback()
            except Exception:
                pass

            job = db.query(StorageDeletionJob).filter(StorageDeletionJob.id == job_id).first()
            if job:
                job.retry_count += 1
                job.last_error = str(exc)
                cur_time = datetime.now(timezone.utc)
                if isinstance(exc, (UnresolvableAvatarOwnerError, UnresolvableOrganizationLogoOwnerError)):
                    job.job_status = "exhausted"
                    logger.error(
                        "Blocked %s deletion job %s (provider=%s, bucket=%s, resource_type=%s): %s",
                        "organization-logo" if isinstance(exc, UnresolvableOrganizationLogoOwnerError) else "avatar",
                        job.id,
                        job.storage_provider,
                        job.storage_bucket,
                        job.resource_type,
                        exc,
                    )
                elif isinstance(exc, (ActiveAvatarReferenceError, ActiveOrganizationLogoReferenceError)):
                    conflict_label = (
                        "organization-logo"
                        if isinstance(exc, ActiveOrganizationLogoReferenceError)
                        else "avatar"
                    )
                    if job.retry_count >= job.max_retries:
                        job.job_status = "exhausted"
                        logger.error(
                            "%s deletion job %s permanently blocked after %d attempts: %s",
                            conflict_label.capitalize(),
                            job.id,
                            job.max_retries,
                            exc,
                        )
                    else:
                        job.job_status = "failed"
                        backoff_secs = min(3600, 15 * (2 ** (job.retry_count - 1)))
                        job.next_retry_at = cur_time + timedelta(seconds=backoff_secs)
                        logger.warning(
                            "Active %s reference conflict on deletion job %s (retry %d/%d, next in %ds): %s",
                            conflict_label,
                            job.id,
                            job.retry_count,
                            job.max_retries,
                            backoff_secs,
                            exc,
                        )
                elif "Security violation" in str(exc):
                    job.job_status = "exhausted"
                    logger.critical(
                        "Security violation on storage deletion job %s: %s. Job permanently exhausted.",
                        job.id,
                        exc,
                    )
                elif job.retry_count >= job.max_retries:
                    job.job_status = "exhausted"
                    logger.error("Storage deletion job %s exhausted max retries (%d). Giving up.", job.id, job.max_retries)
                else:
                    job.job_status = "failed"
                    backoff_secs = min(3600, 15 * (2 ** (job.retry_count - 1)))
                    job.next_retry_at = cur_time + timedelta(seconds=backoff_secs)
                    logger.warning("Storage deletion job %s failed (retry %d/%d). Next retry in %ds: %s",
                                   job.id, job.retry_count, job.max_retries, backoff_secs, exc)
                job.updated_at = cur_time
                try:
                    db.commit()
                except Exception as commit_err:
                    logger.error("Failed to commit job failure state for %s: %s", job_id, commit_err)
            failed += 1

    return {"processed": len(jobs), "succeeded": succeeded, "failed": failed}


def cleanup_abandoned_staged_files(
    storage_dir: Optional[Path] = None,
    max_age_seconds: int = 3600,
    db: Optional[Session] = None,
) -> int:
    """Scans the local storage directories (resumes, avatars, and organization-logos) for
    temporary staging files (*.deleting_* and .tmp_*) abandoned due to crashes or network partitions.

    Requires an active SQLAlchemy ``db`` session so active Resume, User, Organization, and
    StorageDeletionJob references are always checked before deletion. When ``db is None``,
    fails closed and deletes nothing.

    For avatar and organization-logo staging files:
    - If an active deletion job (`pending`/`processing`/`failed`) references the staged file,
      leave it for the worker to delete.
    - If a `User` (`avatar_storage_path`) or `Organization` (`logo_storage_path`) still references
      the original pre-staged path and it is absent on disk, recover it via ``os.replace``.
    - Otherwise, unlink stale staged files older than ``max_age_seconds`` strictly inside storage.
    """
    if db is None:
        logger.warning(
            "Skipping abandoned staged file cleanup: database session is required to verify active references."
        )
        return 0
    try:
        avatars_dir_resolved = get_private_avatars_dir().resolve()
    except Exception:
        avatars_dir_resolved = (Path(settings.storage_dir) / "avatars").resolve()

    try:
        org_logos_dir_resolved = get_private_org_logos_dir().resolve()
    except Exception:
        org_logos_dir_resolved = (Path(settings.storage_dir) / "organization-logos").resolve()

    if storage_dir is not None:
        target_dirs = [storage_dir]
    else:
        target_dirs = []
        try:
            target_dirs.append(get_private_storage_dir())
        except Exception:
            target_dirs.append(Path(settings.storage_dir) / "resumes")
        target_dirs.append(avatars_dir_resolved)
        target_dirs.append(org_logos_dir_resolved)

    configured_root = Path(settings.storage_dir).resolve()
    removed = 0
    now = time.time()
    seen_dirs: set[Path] = set()

    for target_dir in target_dirs:
        if not target_dir.exists() or target_dir.is_symlink():
            continue

        resolved_storage_dir = target_dir.resolve()
        if resolved_storage_dir in seen_dirs:
            continue
        seen_dirs.add(resolved_storage_dir)

        if storage_dir is None and not resolved_storage_dir.is_relative_to(configured_root):
            logger.warning("Skipping cleanup outside configured storage directory: %s", resolved_storage_dir)
            continue

        is_avatars_dir = resolved_storage_dir == avatars_dir_resolved or resolved_storage_dir.is_relative_to(
            avatars_dir_resolved
        )
        is_org_logos_dir = (
            resolved_storage_dir == org_logos_dir_resolved
            or resolved_storage_dir.is_relative_to(org_logos_dir_resolved)
        )

        for staged_file in chain(target_dir.rglob("*.deleting_*"), target_dir.rglob(".tmp_*")):
            try:
                if staged_file.is_symlink():
                    logger.warning("Ignoring symlink in storage directory during cleanup: %s", staged_file.name)
                    continue

                # Ensure no intermediate parent directory under target_dir is a symlink.
                symlink_parent = False
                probe = staged_file.parent
                while probe and probe != probe.parent:
                    if probe.resolve() == resolved_storage_dir:
                        break
                    if probe.is_symlink():
                        symlink_parent = True
                        break
                    probe = probe.parent
                if symlink_parent:
                    logger.warning("Ignoring staged file under symlink directory during cleanup: %s", staged_file.name)
                    continue

                if not staged_file.is_file():
                    continue
                resolved_staged = staged_file.resolve()
                if not resolved_staged.is_relative_to(resolved_storage_dir):
                    logger.warning("Ignoring file resolving outside storage directory during cleanup: %s", staged_file.name)
                    continue
                if storage_dir is None and not resolved_staged.is_relative_to(configured_root):
                    logger.warning("Ignoring file resolving outside configured storage root during cleanup: %s", staged_file.name)
                    continue

                mtime = staged_file.stat().st_mtime
                if (now - mtime) <= max_age_seconds:
                    continue

                if db is not None:
                    staged_path_str = str(resolved_staged)
                    raw_staged_str = str(staged_file)
                    active_job = (
                        db.query(StorageDeletionJob)
                        .filter(
                            StorageDeletionJob.storage_path.in_([staged_path_str, raw_staged_str]),
                            StorageDeletionJob.job_status.in_(["pending", "processing", "failed"]),
                        )
                        .first()
                    )
                    if active_job is not None:
                        continue

                    if staged_file.name.startswith(".tmp_"):
                        active_resume = (
                            db.query(Resume.id)
                            .filter(Resume.storage_path.in_([staged_path_str, raw_staged_str]))
                            .first()
                        )
                        active_avatar = (
                            db.query(User.id)
                            .filter(User.avatar_storage_path.in_([staged_path_str, raw_staged_str]))
                            .first()
                        )
                        active_org = (
                            db.query(Organization.id)
                            .filter(Organization.logo_storage_path.in_([staged_path_str, raw_staged_str]))
                            .first()
                        )
                        if active_resume is not None or active_avatar is not None or active_org is not None:
                            continue

                if db is not None and (is_avatars_dir or is_org_logos_dir) and ".deleting_" in staged_file.name:
                    original_name = staged_file.name.rsplit(".deleting_", 1)[0]
                    if original_name:
                        original_candidate = staged_file.with_name(original_name)
                        try:
                            safe_orig = validate_safe_local_storage_path(
                                str(original_candidate),
                                require_avatars_dir=is_avatars_dir,
                                require_org_logos_dir=is_org_logos_dir and not is_avatars_dir,
                            )
                        except StorageDeleteError:
                            safe_orig = None

                        if safe_orig is not None:
                            if is_avatars_dir:
                                owning_user = (
                                    db.query(User)
                                    .filter(User.avatar_storage_path.in_([str(safe_orig), str(original_candidate)]))
                                    .first()
                                )
                                if owning_user is not None:
                                    if not safe_orig.exists():
                                        os.replace(resolved_staged, safe_orig)
                                        logger.warning(
                                            "Recovered avatar file staged before uncommitted crash for user %s.",
                                            owning_user.id,
                                        )
                                    continue
                            elif is_org_logos_dir:
                                owning_org = (
                                    db.query(Organization)
                                    .filter(
                                        Organization.logo_storage_path.in_(
                                            [str(safe_orig), str(original_candidate)]
                                        )
                                    )
                                    .first()
                                )
                                if owning_org is not None:
                                    if not safe_orig.exists():
                                        os.replace(resolved_staged, safe_orig)
                                        logger.warning(
                                            "Recovered organization logo staged before uncommitted crash for org %s.",
                                            owning_org.id,
                                        )
                                    continue

                staged_file.unlink()
                removed += 1
                logger.info("Removed abandoned staging file: %s", staged_file.name)
            except Exception as exc:
                logger.warning("Failed to clean up abandoned staging file %s: %s", staged_file.name, exc)

    return removed


def run_worker_loop(interval_seconds: float = 10.0, once: bool = False) -> None:
    """Main worker loop that periodically processes storage deletion jobs and cleans up abandoned files."""
    logger.info("Starting HiringWala Storage Deletion Worker (interval=%.1fs, once=%s)", interval_seconds, once)
    while True:
        db = None
        try:
            db = SessionLocal()
            stats = claim_and_process_jobs(db, batch_size=10)
            if stats["processed"] > 0:
                logger.info("Batch summary: processed=%d, succeeded=%d, failed=%d",
                            stats["processed"], stats["succeeded"], stats["failed"])
            cleanup_abandoned_staged_files(max_age_seconds=1800, db=db)
        except Exception as loop_err:
            logger.error("Error during storage deletion worker cycle: %s", loop_err, exc_info=True)
        finally:
            if db:
                db.close()

        if once:
            break
        time.sleep(interval_seconds)

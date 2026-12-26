"""Centralized application lifecycle state machine, row locking, withdrawal, and timeline service."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
import json
import uuid
from typing import Any

from fastapi import HTTPException, Request, status
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.core.security import ORG_ROLE_PERMISSIONS, OrgRole
from app.db.models.application import Application
from app.db.models.audit_log import AuditLog
from app.db.models.organization import OrganizationMembership
from app.db.models.user import User
from app.services.audit.audit_service import record_audit_log


class ApplicationStatus(str, Enum):
    APPLIED = "applied"
    UNDER_REVIEW = "under_review"
    SHORTLISTED = "shortlisted"
    INTERVIEW_SCHEDULED = "interview_scheduled"
    INTERVIEW_DONE = "interview_done"
    OFFERED = "offered"
    HIRED = "hired"
    REJECTED = "rejected"
    WITHDRAWN = "withdrawn"


CANONICAL_STATUSES: tuple[str, ...] = tuple(s.value for s in ApplicationStatus)
CANONICAL_STATUS_SET: frozenset[str] = frozenset(CANONICAL_STATUSES)

LEGACY_STATUS_ALIASES: dict[str, str] = {
    "screening": ApplicationStatus.UNDER_REVIEW.value,
    "interview_completed": ApplicationStatus.INTERVIEW_DONE.value,
}

# Recruiter-settable statuses (withdrawn is strictly candidate-initiated)
RECRUITER_MANAGED_STATUS_SET: frozenset[str] = frozenset(
    s.value for s in ApplicationStatus if s != ApplicationStatus.WITHDRAWN
)

# Directed forward progression allowed without reversal workflow
FORWARD_TRANSITIONS: dict[str, frozenset[str]] = {
    ApplicationStatus.APPLIED.value: frozenset(
        {
            ApplicationStatus.UNDER_REVIEW.value,
            ApplicationStatus.SHORTLISTED.value,
            ApplicationStatus.INTERVIEW_SCHEDULED.value,
            ApplicationStatus.OFFERED.value,
            ApplicationStatus.REJECTED.value,
        }
    ),
    ApplicationStatus.UNDER_REVIEW.value: frozenset(
        {
            ApplicationStatus.SHORTLISTED.value,
            ApplicationStatus.INTERVIEW_SCHEDULED.value,
            ApplicationStatus.OFFERED.value,
            ApplicationStatus.REJECTED.value,
        }
    ),
    ApplicationStatus.SHORTLISTED.value: frozenset(
        {
            ApplicationStatus.INTERVIEW_SCHEDULED.value,
            ApplicationStatus.INTERVIEW_DONE.value,
            ApplicationStatus.OFFERED.value,
            ApplicationStatus.REJECTED.value,
        }
    ),
    ApplicationStatus.INTERVIEW_SCHEDULED.value: frozenset(
        {
            ApplicationStatus.INTERVIEW_DONE.value,
            ApplicationStatus.SHORTLISTED.value,
            ApplicationStatus.OFFERED.value,
            ApplicationStatus.REJECTED.value,
        }
    ),
    ApplicationStatus.INTERVIEW_DONE.value: frozenset(
        {
            ApplicationStatus.INTERVIEW_SCHEDULED.value,
            ApplicationStatus.SHORTLISTED.value,
            ApplicationStatus.OFFERED.value,
            ApplicationStatus.HIRED.value,
            ApplicationStatus.REJECTED.value,
        }
    ),
    ApplicationStatus.OFFERED.value: frozenset(
        {
            ApplicationStatus.HIRED.value,
            ApplicationStatus.REJECTED.value,
        }
    ),
    ApplicationStatus.HIRED.value: frozenset(),
    ApplicationStatus.REJECTED.value: frozenset(),
    ApplicationStatus.WITHDRAWN.value: frozenset(),
}

# Explicit authorized decision reversals (terminal/decision stages back to reviewable active stages)
REVERSAL_TARGETS: dict[str, frozenset[str]] = {
    ApplicationStatus.HIRED.value: frozenset(
        {
            ApplicationStatus.OFFERED.value,
            ApplicationStatus.INTERVIEW_DONE.value,
            ApplicationStatus.INTERVIEW_SCHEDULED.value,
            ApplicationStatus.SHORTLISTED.value,
            ApplicationStatus.UNDER_REVIEW.value,
        }
    ),
    ApplicationStatus.REJECTED.value: frozenset(
        {
            ApplicationStatus.UNDER_REVIEW.value,
            ApplicationStatus.SHORTLISTED.value,
            ApplicationStatus.INTERVIEW_SCHEDULED.value,
            ApplicationStatus.INTERVIEW_DONE.value,
        }
    ),
    ApplicationStatus.OFFERED.value: frozenset(
        {
            ApplicationStatus.INTERVIEW_DONE.value,
            ApplicationStatus.INTERVIEW_SCHEDULED.value,
            ApplicationStatus.SHORTLISTED.value,
            ApplicationStatus.UNDER_REVIEW.value,
        }
    ),
    ApplicationStatus.INTERVIEW_DONE.value: frozenset(
        {
            ApplicationStatus.UNDER_REVIEW.value,
        }
    ),
    ApplicationStatus.INTERVIEW_SCHEDULED.value: frozenset(
        {
            ApplicationStatus.UNDER_REVIEW.value,
        }
    ),
    ApplicationStatus.SHORTLISTED.value: frozenset(
        {
            ApplicationStatus.UNDER_REVIEW.value,
        }
    ),
}

HIGH_IMPACT_DECISION_SOURCES: frozenset[str] = frozenset(
    {
        ApplicationStatus.HIRED.value,
        ApplicationStatus.REJECTED.value,
        ApplicationStatus.OFFERED.value,
    }
)

REVERSAL_MIN_REASON_LENGTH = 10

LIFECYCLE_AUDIT_ACTIONS: tuple[str, ...] = (
    "application_submitted",
    "application_viewed",
    "application_status_updated",
    "application_decision_reversed",
    "application_withdrawn",
)

TIMELINE_LABELS: dict[str, str] = {
    "application_submitted": "Application Submitted",
    "application_viewed": "Application Reviewed by Hiring Team",
    "application_status_updated": "Application Status Updated",
    "application_decision_reversed": "Hiring Decision Reversed",
    "application_withdrawn": "Application Withdrawn",
}


@dataclass(frozen=True)
class TransitionResult:
    old_status: str
    new_status: str
    changed: bool
    is_reversal: bool
    audit_action: str
    reason: str | None = None


def normalize_application_status(
    raw_status: str | None,
    *,
    allow_withdrawn: bool = False,
) -> str:
    """Normalizes known legacy aliases and rejects arbitrary or disallowed statuses with 400."""
    cleaned = str(raw_status or "").strip().lower().replace("-", "_").replace(" ", "_")
    if not cleaned:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Application status is required.",
        )

    canonical = LEGACY_STATUS_ALIASES.get(cleaned, cleaned)
    if canonical not in CANONICAL_STATUS_SET:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported application status '{raw_status}'.",
        )
    if canonical == ApplicationStatus.WITHDRAWN.value and not allow_withdrawn:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Status 'withdrawn' can only be set when a candidate withdraws their own application.",
        )
    return canonical


def lock_application_row(db: Session, application_id: uuid.UUID) -> Application | None:
    """Acquires an exclusive PostgreSQL FOR UPDATE row lock on an application row."""
    query = (
        db.query(Application)
        .options(joinedload(Application.job), joinedload(Application.candidate))
        .filter(Application.id == application_id)
    )
    bind = db.get_bind()
    if bind is not None and bind.dialect.name == "postgresql":
        query = query.with_for_update(of=Application)
    return query.populate_existing().first()


def _resolve_actor_role_label(actor_user: User | None, membership: OrganizationMembership | None) -> str:
    if membership is not None and membership.role:
        return str(membership.role).lower()
    if actor_user is not None and actor_user.role:
        return str(actor_user.role).lower()
    return "system"


def _can_reverse_decision(actor_user: User | None, membership: OrganizationMembership | None) -> bool:
    if actor_user is not None and (actor_user.role or "").lower() == "admin":
        return True
    if membership is None or not membership.role:
        return False
    role_key = str(membership.role).lower()
    perms = ORG_ROLE_PERMISSIONS.get(role_key, set())
    return "reverse_application_decisions" in perms or role_key in {OrgRole.OWNER.value, OrgRole.ADMIN.value}


def is_duplicate_application_integrity_error(exc: IntegrityError) -> bool:
    """Detects ONLY duplicate `(job_id, candidate_id)` / `uq_job_candidate_application` failures."""
    orig = getattr(exc, "orig", None)
    pgcode = getattr(orig, "pgcode", None) or getattr(orig, "sqlstate", None)
    diag = getattr(orig, "diag", None)
    constraint_name = getattr(diag, "constraint_name", None) if diag is not None else None

    if constraint_name == "uq_job_candidate_application":
        return True

    msg = f"{orig or ''} {exc}".lower()
    if "uq_job_candidate_application" in msg:
        return True
    if pgcode == "23505" and "job_id" in msg and "candidate_id" in msg:
        return True
    if "unique constraint failed: applications.job_id, applications.candidate_id" in msg:
        return True
    return False


def apply_application_transition(
    db: Session,
    app: Application,
    target_status: str,
    *,
    actor_user: User | None,
    membership: OrganizationMembership | None = None,
    source: str = "manual_status_update",
    reason: str | None = None,
    notes: str | None = None,
    confirm_reversal: bool = False,
    allow_same_status: bool = True,
    allow_system_stage_sync: bool = False,
    bypass_closed_job_check: bool = False,
    request: Request | None = None,
    extra_details: dict[str, Any] | None = None,
) -> TransitionResult:
    """Validates and executes an application state transition atomically inside the active transaction."""
    normalized_target = normalize_application_status(target_status, allow_withdrawn=False)
    raw_current = (app.status or ApplicationStatus.APPLIED.value).strip().lower()
    current_status = LEGACY_STATUS_ALIASES.get(raw_current, raw_current)
    if current_status not in CANONICAL_STATUS_SET:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Application is in unrecognized state '{app.status}'.",
        )

    if current_status == ApplicationStatus.WITHDRAWN.value:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Withdrawn applications cannot be modified or moved to another stage.",
        )

    if current_status == normalized_target:
        if not allow_same_status:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Application is already in '{normalized_target}' status.",
            )
        return TransitionResult(
            old_status=current_status,
            new_status=normalized_target,
            changed=False,
            is_reversal=False,
            audit_action="application_status_updated",
            reason=reason.strip() if reason else None,
        )

    # Closed job policy:
    # - Historical applications, timelines, withdrawals, and controlled rejection finalization remain allowed.
    # - Advancing, hiring, offering, or reopening decisions requires reopening the job first.
    job = app.job
    if (
        not bypass_closed_job_check
        and job is not None
        and (job.status or "").strip() == "Closed"
        and normalized_target != ApplicationStatus.REJECTED.value
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This job is currently Closed. Reopen the job requisition before advancing or modifying candidate stages.",
        )

    allowed_forward = FORWARD_TRANSITIONS.get(current_status, frozenset())
    allowed_reversals = REVERSAL_TARGETS.get(current_status, frozenset())

    is_reversal = False
    if normalized_target in allowed_forward:
        is_reversal = False
    elif (
        allow_system_stage_sync
        and normalized_target
        in {
            ApplicationStatus.INTERVIEW_DONE.value,
            ApplicationStatus.HIRED.value,
        }
        and current_status
        in {
            ApplicationStatus.APPLIED.value,
            ApplicationStatus.UNDER_REVIEW.value,
            ApplicationStatus.SHORTLISTED.value,
            ApplicationStatus.INTERVIEW_SCHEDULED.value,
            ApplicationStatus.INTERVIEW_DONE.value,
            ApplicationStatus.OFFERED.value,
        }
    ):
        # Completed interview evaluation / explicit Offer acceptance syncs active pipeline rows safely
        is_reversal = False
    elif normalized_target in allowed_reversals:
        is_reversal = True
    else:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Invalid application status transition from '{current_status}' to '{normalized_target}'.",
        )

    cleaned_reason = (reason or notes or "").strip()
    if is_reversal:
        if current_status in HIGH_IMPACT_DECISION_SOURCES and not _can_reverse_decision(actor_user, membership):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only organization owners, admins, or platform admins can reverse hiring decisions.",
            )
        if not confirm_reversal:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"Moving an application back from '{current_status}' to '{normalized_target}' "
                    "requires explicit confirmation (`confirmReversal=true`) and a written reason."
                ),
            )
        if len(cleaned_reason) < REVERSAL_MIN_REASON_LENGTH:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Reversing a stage from '{current_status}' requires a meaningful reason of at least {REVERSAL_MIN_REASON_LENGTH} characters.",
            )

    app.status = normalized_target
    app.updated_at = datetime.now(timezone.utc)

    actor_role = _resolve_actor_role_label(actor_user, membership)
    audit_action = "application_decision_reversed" if is_reversal else "application_status_updated"
    audit_details: dict[str, Any] = {
        "old_status": current_status,
        "previous_status": current_status,
        "new_status": normalized_target,
        "actor_role": actor_role,
        "source": source,
        "is_reversal": is_reversal,
        "job_id": str(app.job_id),
    }
    if job is not None and job.title:
        audit_details["job_title"] = job.title
    if cleaned_reason:
        audit_details["reason"] = cleaned_reason
    if notes and notes.strip():
        audit_details["notes"] = notes.strip()
    if extra_details:
        for k, v in extra_details.items():
            if v is not None:
                audit_details[k] = v

    record_audit_log(
        db=db,
        action=audit_action,
        entity_type="application",
        entity_id=app.id,
        user_id=actor_user.id if actor_user is not None else None,
        organization_id=job.organization_id if job is not None else (membership.organization_id if membership else None),
        details=audit_details,
        request=request,
    )

    return TransitionResult(
        old_status=current_status,
        new_status=normalized_target,
        changed=True,
        is_reversal=is_reversal,
        audit_action=audit_action,
        reason=cleaned_reason or None,
    )


def withdraw_application_record(
    db: Session,
    app: Application,
    candidate_user: User,
    *,
    reason: str | None = None,
    request: Request | None = None,
) -> TransitionResult:
    """Soft-withdraws a candidate application while preserving all child rows and audit history."""
    is_admin = (candidate_user.role or "").lower() == "admin"
    if app.candidate_id != candidate_user.id and not is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You can only withdraw your own applications.",
        )

    raw_current = (app.status or ApplicationStatus.APPLIED.value).strip().lower()
    current_status = LEGACY_STATUS_ALIASES.get(raw_current, raw_current)

    if current_status == ApplicationStatus.WITHDRAWN.value:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This application has already been withdrawn.",
        )
    if current_status == ApplicationStatus.HIRED.value:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot withdraw an application after being hired.",
        )
    if current_status == ApplicationStatus.REJECTED.value:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot withdraw an application that has already been closed.",
        )

    app.status = ApplicationStatus.WITHDRAWN.value
    app.updated_at = datetime.now(timezone.utc)

    job = app.job
    job_org_id = job.organization_id if job is not None else None
    cleaned_reason = (reason or "").strip()
    actor_role = "admin" if (is_admin and app.candidate_id != candidate_user.id) else "candidate"

    details: dict[str, Any] = {
        "old_status": current_status,
        "previous_status": current_status,
        "new_status": ApplicationStatus.WITHDRAWN.value,
        "actor_role": actor_role,
        "source": "candidate_withdrawal",
        "job_id": str(app.job_id),
    }
    if job is not None and job.title:
        details["job_title"] = job.title
    if cleaned_reason:
        details["reason"] = cleaned_reason

    record_audit_log(
        db=db,
        action="application_withdrawn",
        entity_type="application",
        entity_id=app.id,
        user_id=candidate_user.id,
        organization_id=job_org_id,
        details=details,
        request=request,
    )

    return TransitionResult(
        old_status=current_status,
        new_status=ApplicationStatus.WITHDRAWN.value,
        changed=True,
        is_reversal=False,
        audit_action="application_withdrawn",
        reason=cleaned_reason or None,
    )


def get_application_timeline(
    db: Session,
    app: Application,
    *,
    is_candidate_viewer: bool,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    """Loads paginated chronological audit history for an application with role-safe redaction."""
    base_query = db.query(AuditLog).filter(
        AuditLog.entity_type == "application",
        AuditLog.entity_id == str(app.id),
        AuditLog.action.in_(LIFECYCLE_AUDIT_ACTIONS),
    )

    total = base_query.with_entities(func.count(AuditLog.id)).scalar() or 0
    rows = (
        base_query.order_by(AuditLog.created_at.asc(), AuditLog.id.asc())
        .offset(offset)
        .limit(limit)
        .all()
    )

    actor_ids = sorted({row.user_id for row in rows if row.user_id is not None})
    org_id = app.job.organization_id if app.job is not None else None

    users_by_id: dict[uuid.UUID, User] = {}
    org_roles_by_user: dict[uuid.UUID, str] = {}
    if actor_ids and not is_candidate_viewer:
        for u in db.query(User).filter(User.id.in_(actor_ids)).all():
            users_by_id[u.id] = u
        if org_id is not None:
            for uid, mrole in (
                db.query(OrganizationMembership.user_id, OrganizationMembership.role)
                .filter(
                    OrganizationMembership.organization_id == org_id,
                    OrganizationMembership.user_id.in_(actor_ids),
                )
                .all()
            ):
                if uid and mrole:
                    org_roles_by_user[uid] = str(mrole).lower()

    events: list[dict[str, Any]] = []
    for row in rows:
        raw_details: dict[str, Any] = {}
        if isinstance(row.details, dict):
            raw_details = row.details
        elif isinstance(row.details, str) and row.details.strip():
            try:
                parsed_details = json.loads(row.details)
                if isinstance(parsed_details, dict):
                    raw_details = parsed_details
            except (TypeError, ValueError):
                raw_details = {}
        prev_status = raw_details.get("previous_status") or raw_details.get("old_status")
        new_status = raw_details.get("new_status") or raw_details.get("new_decision")
        event_timestamp = row.created_at.isoformat() if row.created_at else None

        if is_candidate_viewer:
            is_self_action = row.user_id == app.candidate_id
            actor_payload = {
                "role": "candidate" if is_self_action else "hiring_team",
                "display_name": "You" if is_self_action else "Hiring Team",
            }
            safe_metadata: dict[str, Any] = {}
            if prev_status is not None:
                safe_metadata["previous_status"] = prev_status
            if new_status is not None:
                safe_metadata["new_status"] = new_status
            if row.action == "application_decision_reversed":
                safe_metadata["is_reversal"] = True
            if raw_details.get("company_name"):
                safe_metadata["company_name"] = raw_details["company_name"]
            if raw_details.get("job_title"):
                safe_metadata["job_title"] = raw_details["job_title"]
        else:
            actor_user = users_by_id.get(row.user_id) if row.user_id else None
            actor_role = (
                org_roles_by_user.get(row.user_id)
                or raw_details.get("actor_role")
                or (actor_user.role.lower() if actor_user and actor_user.role else "system")
            )
            actor_payload = {
                "id": str(row.user_id) if row.user_id else None,
                "role": actor_role,
                "display_name": (
                    actor_user.full_name
                    if actor_user and actor_user.full_name
                    else raw_details.get("viewer_name") or actor_role.replace("_", " ").title()
                ),
            }
            safe_metadata = {
                k: v
                for k, v in {
                    "previous_status": prev_status,
                    "new_status": new_status,
                    "source": raw_details.get("source"),
                    "is_reversal": bool(raw_details.get("is_reversal")),
                    "reason": raw_details.get("reason"),
                    "notes": raw_details.get("notes"),
                    "company_name": raw_details.get("company_name"),
                    "job_title": raw_details.get("job_title"),
                }.items()
                if v is not None and v != False
            }
            if row.action == "application_decision_reversed":
                safe_metadata["is_reversal"] = True

        events.append(
            {
                "id": str(row.id),
                "action": row.action,
                "label": TIMELINE_LABELS.get(row.action, row.action.replace("_", " ").title()),
                "timestamp": event_timestamp,
                "previous_status": prev_status,
                "new_status": new_status,
                "actor": actor_payload,
                "metadata": safe_metadata,
            }
        )

    return {
        "application_id": str(app.id),
        "current_status": app.status,
        "events": events,
        "pagination": {
            "total": int(total),
            "limit": limit,
            "offset": offset,
            "has_more": (offset + len(events)) < int(total),
        },
    }

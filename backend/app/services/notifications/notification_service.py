from datetime import datetime, timedelta, timezone
import logging
import re
import uuid
from typing import Any

from sqlalchemy.orm import Session

from app.db.models.application import Application
from app.db.models.candidate_profile import CandidateProfile
from app.db.models.interview import Interview
from app.db.models.job import Job
from app.db.models.notification import Notification, NotificationPreference
from app.db.models.organization import OrganizationMembership
from app.db.models.skill import CandidateSkill, Skill
from app.db.models.user import User
from app.services.audit.audit_service import record_audit_log
from app.services.email.email_service import (
    is_email_delivery_configured,
    send_notification_email,
)
from app.services.realtime.connection_manager import manager
from app.services.scoring.skill_matcher import normalize_skill

logger = logging.getLogger("hiringwala.notifications")


HR_NOTIFICATION_CATEGORIES: list[dict[str, Any]] = [
    {
        "key": "new_applications",
        "group": "Hiring Pipeline",
        "label": "New Job Applications & Candidate Submissions",
        "description": "Receive alerts when candidates apply to open positions in your organization.",
        "default_in_app": True,
        "default_email": True,
    },
    {
        "key": "ai_screening_complete",
        "group": "AI Screening",
        "label": "AI Resume Screening Completions",
        "description": "Get notified when automated or manual 3-layer AI resume screening completes.",
        "default_in_app": True,
        "default_email": False,
    },
    {
        "key": "shortlist_updates",
        "group": "Hiring Pipeline",
        "label": "Candidate Shortlist & Stage Changes",
        "description": "Stay informed when teammates move candidates or candidates withdraw applications.",
        "default_in_app": True,
        "default_email": True,
    },
    {
        "key": "interview_activity",
        "group": "Interviews & Offers",
        "label": "Interview Scheduling & Evaluations",
        "description": "Alerts when interview rounds are scheduled or evaluation feedback is submitted.",
        "default_in_app": True,
        "default_email": True,
    },
    {
        "key": "offer_responses",
        "group": "Interviews & Offers",
        "label": "Offer Acceptances & Declines",
        "description": "Immediate updates when candidates accept or decline an employment offer.",
        "default_in_app": True,
        "default_email": True,
    },
    {
        "key": "team_invitations",
        "group": "Team & Account",
        "label": "Team Invitations & Workspace Activity",
        "description": "Notifications when team members accept workspace invitations or roles update.",
        "default_in_app": True,
        "default_email": True,
    },
    {
        "key": "account_security",
        "group": "Team & Account",
        "label": "Account & Password Security Alerts",
        "description": "Critical security notifications on password changes and password resets.",
        "default_in_app": True,
        "default_email": True,
    },
]

CANDIDATE_NOTIFICATION_CATEGORIES: list[dict[str, Any]] = [
    {
        "key": "application_status",
        "group": "Applications",
        "label": "Application Submissions & Review Status",
        "description": "Confirmations and stage updates when recruiters review your submitted applications.",
        "default_in_app": True,
        "default_email": True,
    },
    {
        "key": "shortlist_rejection",
        "group": "Applications",
        "label": "Shortlisting & Hiring Decisions",
        "description": "Notifications when you are shortlisted, hired, or declined for a position.",
        "default_in_app": True,
        "default_email": True,
    },
    {
        "key": "interview_invites",
        "group": "Interviews",
        "label": "Interview Invitations & Updates",
        "description": "Receive round details, interviewer names, and video meeting links.",
        "default_in_app": True,
        "default_email": True,
    },
    {
        "key": "interview_reminders",
        "group": "Interviews",
        "label": "Upcoming Interview Reminders",
        "description": "Timely reminders for scheduled interviews starting within the next 24 hours.",
        "default_in_app": True,
        "default_email": True,
    },
    {
        "key": "offer_updates",
        "group": "Offers & Opportunities",
        "label": "Official Job Offer Notifications",
        "description": "Immediate alerts when digital employment offers are issued or updated.",
        "default_in_app": True,
        "default_email": True,
    },
    {
        "key": "job_recommendations",
        "group": "Offers & Opportunities",
        "label": "Skill-Matched Job Recommendations",
        "description": "Alerts when new active positions match skills listed on your candidate profile.",
        "default_in_app": True,
        "default_email": False,
    },
    {
        "key": "account_security",
        "group": "Account & Privacy",
        "label": "Profile, Password & Account Updates",
        "description": "Notifications for password resets, password changes, and important account activity.",
        "default_in_app": True,
        "default_email": True,
    },
]

_NOTIF_TYPE_CATEGORY_MAP: dict[str, str] = {
    "new_application": "new_applications",
    "application_created": "new_applications",
    "screening_complete": "ai_screening_complete",
    "shortlist_update": "shortlist_updates",
    "shortlist": "shortlist_rejection",
    "shortlist_rejection": "shortlist_rejection",
    "application_status": "application_status",
    "application_viewed": "application_status",
    "interview_invite": "interview_invites",
    "interview_scheduled": "interview_invites",
    "interview_activity": "interview_activity",
    "interview_evaluated": "interview_activity",
    "reminder": "interview_reminders",
    "interview_reminders": "interview_reminders",
    "offer_issued": "offer_updates",
    "offer_updates": "offer_updates",
    "offer_status": "offer_updates",
    "offer_responses": "offer_responses",
    "team_activity": "team_invitations",
    "team_invitations": "team_invitations",
    "job_recommendation": "job_recommendations",
    "job_recommendations": "job_recommendations",
    "account_security": "account_security",
    "profile_account": "account_security",
}


def get_categories_for_role(role: str | None) -> list[dict[str, Any]]:
    norm = (role or "candidate").strip().lower()
    if norm in {"hr", "recruiter", "hiring_manager", "admin"}:
        return HR_NOTIFICATION_CATEGORIES
    return CANDIDATE_NOTIFICATION_CATEGORIES


def get_default_preferences_map(role: str | None) -> dict[str, dict[str, bool]]:
    return {
        cat["key"]: {
            "in_app": bool(cat["default_in_app"]),
            "email": bool(cat["default_email"]),
        }
        for cat in get_categories_for_role(role)
    }


def resolve_notification_category(
    notif_type: str,
    user_role: str | None = None,
    explicit_category: str | None = None,
) -> str | None:
    if explicit_category:
        return explicit_category
    role_norm = (user_role or "").strip().lower()
    if notif_type == "offer_status" and role_norm in {"hr", "recruiter", "hiring_manager", "admin"}:
        return "offer_responses"
    if notif_type == "application_status" and role_norm in {"hr", "recruiter", "hiring_manager", "admin"}:
        return "shortlist_updates"
    return _NOTIF_TYPE_CATEGORY_MAP.get(notif_type)


def resolve_user_preferences_dict(db: Session, user: User) -> dict[str, dict[str, bool]]:
    """Loads persisted user notification preferences merged cleanly with role defaults."""
    defaults = get_default_preferences_map(user.role)
    pref_row = (
        db.query(NotificationPreference)
        .filter(NotificationPreference.user_id == user.id)
        .populate_existing()
        .first()
    )
    stored = pref_row.preferences if (pref_row and isinstance(pref_row.preferences, dict)) else {}

    resolved: dict[str, dict[str, bool]] = {}
    for key, def_vals in defaults.items():
        entry = stored.get(key)
        if isinstance(entry, dict):
            resolved[key] = {
                "in_app": bool(entry["in_app"]) if "in_app" in entry else def_vals["in_app"],
                "email": bool(entry["email"]) if "email" in entry else def_vals["email"],
            }
        else:
            resolved[key] = dict(def_vals)
    return resolved


def get_user_notification_preferences_payload(db: Session, user: User) -> dict[str, Any]:
    categories = get_categories_for_role(user.role)
    prefs_map = resolve_user_preferences_dict(db, user)
    email_configured = is_email_delivery_configured()

    return {
        "portal": "hr" if (user.role or "").lower() in {"hr", "recruiter", "hiring_manager", "admin"} else "candidate",
        "categories": categories,
        "preferences": prefs_map,
        "channels_supported": {
            "in_app": True,
            "email": email_configured,
        },
        "email_delivery_note": (
            "Email alerts are active via configured SMTP transport."
            if email_configured
            else "In-app notifications are active. Email delivery is inactive because SMTP is not configured on the server."
        ),
    }


def update_user_notification_preferences(
    db: Session,
    user: User,
    incoming: dict[str, Any],
    *,
    request=None,
) -> dict[str, Any]:
    """Validates and persists role-scoped notification preferences."""
    allowed_keys = {c["key"] for c in get_categories_for_role(user.role)}
    if not isinstance(incoming, dict):
        raise ValueError("Preferences payload must be an object.")

    current = resolve_user_preferences_dict(db, user)
    for cat_key, val in incoming.items():
        if cat_key not in allowed_keys:
            raise ValueError(f"Unsupported notification preference category '{cat_key}'.")
        if not isinstance(val, dict):
            raise ValueError(f"Preference entry for '{cat_key}' must be an object.")
        if "in_app" in val:
            if not isinstance(val["in_app"], bool):
                raise ValueError(f"'{cat_key}.in_app' must be a boolean.")
            current[cat_key]["in_app"] = val["in_app"]
        if "email" in val:
            if not isinstance(val["email"], bool):
                raise ValueError(f"'{cat_key}.email' must be a boolean.")
            current[cat_key]["email"] = val["email"]

    pref_row = (
        db.query(NotificationPreference)
        .filter(NotificationPreference.user_id == user.id)
        .populate_existing()
        .first()
    )
    if pref_row is None:
        pref_row = NotificationPreference(user_id=user.id, preferences=current)
        db.add(pref_row)
    else:
        pref_row.preferences = dict(current)

    db.flush()
    record_audit_log(
        db=db,
        action="notification_preferences_updated",
        entity_type="notification_preference",
        entity_id=pref_row.id,
        user_id=user.id,
        details={"updated_keys": sorted(incoming.keys())},
        request=request,
    )
    db.commit()
    return get_user_notification_preferences_payload(db, user)


def reset_user_notification_preferences(
    db: Session,
    user: User,
    *,
    request=None,
) -> dict[str, Any]:
    defaults = get_default_preferences_map(user.role)
    pref_row = (
        db.query(NotificationPreference)
        .filter(NotificationPreference.user_id == user.id)
        .populate_existing()
        .first()
    )
    if pref_row is None:
        pref_row = NotificationPreference(user_id=user.id, preferences=defaults)
        db.add(pref_row)
    else:
        pref_row.preferences = dict(defaults)
    db.flush()
    record_audit_log(
        db=db,
        action="notification_preferences_reset",
        entity_type="notification_preference",
        entity_id=pref_row.id,
        user_id=user.id,
        request=request,
    )
    db.commit()
    return get_user_notification_preferences_payload(db, user)


def notif_to_dict(notif: Notification | None) -> dict[str, Any]:
    """Serializes a Notification model into a JSON-safe dictionary."""
    if notif is None:
        return {}
    return {
        "id": str(notif.id),
        "user_id": str(notif.user_id),
        "title": notif.title,
        "message": notif.message,
        "type": notif.type,
        "link": notif.link,
        "is_read": notif.is_read,
        "read": notif.is_read,
        "created_at": notif.created_at.isoformat() if notif.created_at else "",
    }


def broadcast_notification(
    notif_or_payload: Notification | dict[str, Any] | None,
    metadata: dict[str, Any] | None = None,
) -> None:
    """Delivers an already-persisted notification over real-time WebSockets.
    Should be invoked by routes AFTER db.commit() succeeds so clients never observe uncommitted rows.
    """
    if not notif_or_payload:
        return
    try:
        if isinstance(notif_or_payload, dict):
            payload = dict(notif_or_payload)
        else:
            payload = notif_to_dict(notif_or_payload)

        if metadata:
            payload["metadata"] = metadata

        target_user_id = payload.get("user_id")
        if not target_user_id:
            return

        manager.broadcast_event_sync(
            event_type="new_notification",
            data=payload,
            user_id=str(target_user_id),
        )
    except Exception as ex:
        logger.warning("Could not push real-time notification broadcast: %s", ex)


def flush_notification_outbox(outbox: list[dict[str, Any]] | None) -> None:
    """Dispatches all staged post-commit WebSocket notifications and SMTP emails."""
    if not outbox:
        return
    for item in outbox:
        ws_payload = item.get("ws_payload")
        if ws_payload:
            broadcast_notification(ws_payload, metadata=item.get("metadata"))
        email_payload = item.get("email_payload")
        if email_payload:
            try:
                send_notification_email(**email_payload)
            except Exception as exc:
                logger.warning("Failed sending notification email (%s).", type(exc).__name__)


def create_notification(
    db: Session,
    user_id: str | uuid.UUID,
    title: str,
    message: str,
    notif_type: str = "system",
    link: str | None = None,
    broadcast: bool = True,
    metadata: dict[str, Any] | None = None,
    category: str | None = None,
    outbox: list[dict[str, Any]] | None = None,
    broadcast_ws: bool = True,
) -> Notification | None:
    """Adds and flushes an in-app notification honoring user notification preferences.

    Returns the created Notification if in-app delivery is enabled, or None when suppressed by preference.
    If ``outbox`` is provided, both WebSocket broadcast and optional SMTP email dispatch are deferred
    to ``flush_notification_outbox(outbox)`` after ``db.commit()``.
    """
    target_uuid = uuid.UUID(str(user_id))
    user = db.query(User).filter(User.id == target_uuid).first()
    in_app_allowed = True
    email_allowed = False

    if user is not None:
        resolved_cat = resolve_notification_category(notif_type, user.role, explicit_category=category)
        if resolved_cat:
            prefs = resolve_user_preferences_dict(db, user)
            cat_pref = prefs.get(resolved_cat, {"in_app": True, "email": True})
            in_app_allowed = bool(cat_pref.get("in_app", True))
            email_allowed = bool(cat_pref.get("email", False)) and is_email_delivery_configured()

    if not in_app_allowed and not email_allowed:
        return None

    notif: Notification | None = None
    ws_payload: dict[str, Any] | None = None
    if in_app_allowed:
        notif = Notification(
            user_id=target_uuid,
            title=title,
            message=message,
            type=notif_type,
            link=link,
            is_read=False,
        )
        db.add(notif)
        db.flush()
        if broadcast_ws:
            ws_payload = notif_to_dict(notif)

    email_payload: dict[str, Any] | None = None
    if email_allowed and user and user.email:
        email_payload = {
            "to_email": user.email,
            "full_name": user.full_name,
            "title": title,
            "message": message,
            "link": link,
        }

    if outbox is not None:
        outbox.append(
            {
                "ws_payload": ws_payload,
                "email_payload": email_payload,
                "metadata": metadata,
            }
        )
    elif broadcast:
        if ws_payload:
            broadcast_notification(ws_payload, metadata=metadata)
        if email_payload:
            try:
                send_notification_email(**email_payload)
            except Exception as exc:
                logger.warning("Failed sending notification email (%s).", type(exc).__name__)

    return notif


def notify_org_recruiters(
    db: Session,
    *,
    org_id: uuid.UUID | str,
    title: str,
    message: str,
    notif_type: str,
    category: str,
    link: str | None = None,
    outbox: list[dict[str, Any]] | None = None,
    actor_user_id: uuid.UUID | None = None,
    roles: tuple[str, ...] = ("owner", "admin", "recruiter", "hiring_manager"),
    broadcast_ws: bool = True,
) -> None:
    """Stages notifications for active organization members matching ``roles``."""
    org_uuid = uuid.UUID(str(org_id))
    members = (
        db.query(OrganizationMembership)
        .filter(
            OrganizationMembership.organization_id == org_uuid,
            OrganizationMembership.role.in_(list(roles)),
        )
        .all()
    )
    seen_users: set[uuid.UUID] = set()
    for m in members:
        uid = m.user_id
        if not uid or uid in seen_users or (actor_user_id is not None and uid == actor_user_id):
            continue
        seen_users.add(uid)
        create_notification(
            db=db,
            user_id=uid,
            title=title,
            message=message,
            notif_type=notif_type,
            category=category,
            link=link,
            broadcast=(outbox is None and broadcast_ws),
            outbox=outbox,
            broadcast_ws=broadcast_ws,
        )


def notify_matching_candidates_for_published_job(
    db: Session,
    *,
    job: Job,
    outbox: list[dict[str, Any]] | None = None,
) -> None:
    """Notifies skill-matched active candidates opted into job_recommendations."""
    if not job or (job.status or "") != "Active":
        return
    raw_skills = (job.required_skills or "").strip()
    if not raw_skills:
        return
    target_norms = {
        normalize_skill(s)
        for s in re.split(r"[,;\n]+", raw_skills)
        if s.strip()
    }
    target_norms.discard("")
    if not target_norms:
        return

    matched_users = (
        db.query(User.id)
        .join(CandidateProfile, CandidateProfile.user_id == User.id)
        .join(CandidateSkill, CandidateSkill.candidate_id == CandidateProfile.id)
        .join(Skill, Skill.id == CandidateSkill.skill_id)
        .filter(
            User.role == "candidate",
            User.is_active.is_(True),
            Skill.normalized_name.in_(list(target_norms)),
        )
        .distinct()
        .limit(50)
        .all()
    )

    org_name = job.organization.name if job.organization else "HiringWala Partner"
    for (cand_uid,) in matched_users:
        create_notification(
            db=db,
            user_id=cand_uid,
            title=f"Recommended Job: {job.title}",
            message=f"{org_name} posted '{job.title}' ({job.location or 'Remote'}), matching your listed skills.",
            notif_type="job_recommendation",
            category="job_recommendations",
            link=f"/candidate/jobs/{job.id}",
            broadcast=(outbox is None),
            outbox=outbox,
        )


def emit_due_interview_reminders(db: Session, user: User) -> None:
    """Idempotently generates reminders for interviews scheduled within the next 24 hours."""
    if (user.role or "").lower() != "candidate":
        return

    now = datetime.now(timezone.utc)
    horizon = now + timedelta(hours=24)

    upcoming = (
        db.query(Interview)
        .join(Application, Application.id == Interview.application_id)
        .filter(
            Application.candidate_id == user.id,
            Interview.status == "scheduled",
            Interview.scheduled_at >= now,
            Interview.scheduled_at <= horizon,
        )
        .all()
    )
    if not upcoming:
        return

    created_outbox: list[dict[str, Any]] = []
    for iv in upcoming:
        reminder_link = f"/candidate/interviews?interview={iv.id}"
        exists = (
            db.query(Notification.id)
            .filter(
                Notification.user_id == user.id,
                Notification.type == "reminder",
                Notification.link == reminder_link,
            )
            .first()
        )
        if exists:
            continue
        job_title = iv.application.job.title if iv.application and iv.application.job else "Interview"
        create_notification(
            db=db,
            user_id=user.id,
            title=f"Interview Reminder: {iv.round_name}",
            message=f"Reminder: Your {iv.round_name} for {job_title} is scheduled at {iv.scheduled_at.strftime('%b %d, %I:%M %p')}.",
            notif_type="reminder",
            category="interview_reminders",
            link=reminder_link,
            broadcast=False,
            outbox=created_outbox,
        )

    if created_outbox:
        db.commit()
        flush_notification_outbox(created_outbox)


def broadcast_application_update(
    application_id: str,
    job_id: str,
    job_title: str,
    org_id: str,
    candidate_id: str,
    old_status: str,
    new_status: str,
    extra_data: dict[str, Any] | None = None,
) -> None:
    """Broadcasts real-time application status change to candidate and organization recruiters."""
    payload = {
        "application_id": str(application_id),
        "job_id": str(job_id),
        "job_title": job_title,
        "old_status": old_status,
        "new_status": new_status,
        **(extra_data or {}),
    }
    manager.broadcast_event_sync(
        event_type="application_status_updated",
        data=payload,
        user_id=str(candidate_id),
        org_id=str(org_id),
    )


def broadcast_new_application(
    application_id: str,
    job_id: str,
    job_title: str,
    org_id: str,
    candidate_id: str,
    candidate_name: str,
    status: str = "applied",
) -> None:
    """Broadcasts a new candidate application submission to organization recruiters."""
    payload = {
        "application_id": str(application_id),
        "job_id": str(job_id),
        "job_title": job_title,
        "candidate_id": str(candidate_id),
        "candidate_name": candidate_name,
        "status": status,
    }
    manager.broadcast_event_sync(
        event_type="application_created",
        data=payload,
        org_id=str(org_id),
    )


def broadcast_interview_event(
    event_type: str,
    interview_id: str,
    application_id: str,
    job_title: str,
    org_id: str,
    candidate_id: str,
    data: dict[str, Any] | None = None,
) -> None:
    """Broadcasts interview lifecycle events (scheduled, updated, evaluated) to permitted parties."""
    payload = {
        "interview_id": str(interview_id),
        "application_id": str(application_id),
        "job_title": job_title,
        **(data or {}),
    }
    manager.broadcast_event_sync(
        event_type=event_type,
        data=payload,
        user_id=str(candidate_id),
        org_id=str(org_id),
    )

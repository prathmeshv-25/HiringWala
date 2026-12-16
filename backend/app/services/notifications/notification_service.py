import logging
import uuid
from typing import Any
from sqlalchemy.orm import Session
from app.db.models.notification import Notification
from app.services.realtime.connection_manager import manager

logger = logging.getLogger("hiringwala.notifications")


def notif_to_dict(notif: Notification) -> dict[str, Any]:
    """Serializes a Notification model into a JSON-safe dictionary."""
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
    notif_or_payload: Notification | dict[str, Any],
    metadata: dict[str, Any] | None = None,
) -> None:
    """Delivers an already-persisted (or flushed) notification over real-time WebSockets.
    Should be invoked by routes AFTER db.commit() succeeds so clients never observe uncommitted rows.
    """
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


def create_notification(
    db: Session,
    user_id: str | uuid.UUID,
    title: str,
    message: str,
    notif_type: str = "system",
    link: str | None = None,
    broadcast: bool = True,
    metadata: dict[str, Any] | None = None,
) -> Notification:
    """Adds and flushes an in-app notification within the caller's transaction without committing.

    Callers owning a larger transaction should pass `broadcast=False`, call `db.commit()`,
    and then call `broadcast_notification(notif_payload)` so WebSocket clients are only notified
    after database changes commit atomically.
    """
    notif = Notification(
        user_id=uuid.UUID(str(user_id)),
        title=title,
        message=message,
        type=notif_type,
        link=link,
        is_read=False,
    )
    db.add(notif)
    db.flush()

    if broadcast:
        broadcast_notification(notif, metadata=metadata)

    return notif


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

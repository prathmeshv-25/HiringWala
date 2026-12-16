import uuid
from datetime import datetime, timezone
from typing import Annotated
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import get_current_user
from app.db.models.notification import Notification
from app.db.models.user import User

router = APIRouter(prefix="/notifications", tags=["Notifications"])


def notif_to_dict(n: Notification) -> dict:
    return {
        "id": str(n.id),
        "title": n.title,
        "message": n.message,
        "type": n.type,
        "link": n.link,
        "read": n.is_read,
        "is_read": n.is_read,
        "created_at": n.created_at.isoformat() if n.created_at else "",
    }


@router.get("", response_model=dict)
def get_user_notifications(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    unread_only: bool = Query(default=False),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
):
    """Retrieves paginated notifications for the authenticated user."""
    query = db.query(Notification).filter(Notification.user_id == current_user.id)
    if unread_only:
        query = query.filter(Notification.is_read == False)

    total_count = query.count()
    unread_count = (
        db.query(Notification)
        .filter(Notification.user_id == current_user.id, Notification.is_read == False)
        .count()
    )

    notifs = (
        query.order_by(Notification.created_at.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )

    return {
        "success": True,
        "data": [notif_to_dict(n) for n in notifs],
        "unread_count": unread_count,
        "total_count": total_count,
    }


@router.get("/unread-count", response_model=dict)
def get_unread_notification_count(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    """Returns the current count of unread notifications for quick badge rendering."""
    unread_count = (
        db.query(Notification)
        .filter(Notification.user_id == current_user.id, Notification.is_read == False)
        .count()
    )
    return {
        "success": True,
        "data": {
            "unread_count": unread_count,
        },
    }


@router.get("/sync", response_model=dict)
def sync_missed_notifications(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    since: str | None = Query(default=None, description="ISO timestamp of last received event"),
):
    """Refreshes missed notifications after WebSocket client reconnection."""
    query = db.query(Notification).filter(Notification.user_id == current_user.id)

    if since:
        try:
            since_cleaned = since.replace("Z", "+00:00")
            since_dt = datetime.fromisoformat(since_cleaned)
            query = query.filter(Notification.created_at >= since_dt)
        except (ValueError, TypeError):
            pass

    missed_notifs = query.order_by(Notification.created_at.desc()).limit(100).all()
    unread_count = (
        db.query(Notification)
        .filter(Notification.user_id == current_user.id, Notification.is_read == False)
        .count()
    )

    return {
        "success": True,
        "data": [notif_to_dict(n) for n in missed_notifs],
        "count": len(missed_notifs),
        "unread_count": unread_count,
        "synced_at": datetime.now(timezone.utc).isoformat(),
    }


@router.patch("/{notif_id}/read", response_model=dict)
def mark_notification_read(
    notif_id: str,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    """Marks a single notification as read."""
    try:
        n_uuid = uuid.UUID(notif_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid notification ID format.")

    notif = db.query(Notification).filter(Notification.id == n_uuid, Notification.user_id == current_user.id).first()
    if not notif:
        raise HTTPException(status_code=404, detail="Notification not found.")

    notif.is_read = True
    db.commit()

    return {"success": True, "message": "Notification marked as read."}


@router.patch("/read-all", response_model=dict)
def mark_all_notifications_read(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    """Marks all notifications for current user as read."""
    db.query(Notification).filter(
        Notification.user_id == current_user.id,
        Notification.is_read == False
    ).update({"is_read": True})
    db.commit()

    return {"success": True, "message": "All notifications marked as read."}


@router.delete("/clear-read", response_model=dict)
def clear_read_notifications(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    """Cleans up all read notifications for current user."""
    deleted_count = (
        db.query(Notification)
        .filter(Notification.user_id == current_user.id, Notification.is_read == True)
        .delete()
    )
    db.commit()

    return {
        "success": True,
        "message": f"Cleared {deleted_count} read notifications.",
        "deleted_count": deleted_count,
    }


@router.delete("/{notif_id}", response_model=dict)
def delete_single_notification(
    notif_id: str,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    """Deletes an in-app notification."""
    try:
        n_uuid = uuid.UUID(notif_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid notification ID format.")

    notif = db.query(Notification).filter(Notification.id == n_uuid, Notification.user_id == current_user.id).first()
    if not notif:
        raise HTTPException(status_code=404, detail="Notification not found.")

    db.delete(notif)
    db.commit()

    return {"success": True, "message": "Notification deleted successfully."}

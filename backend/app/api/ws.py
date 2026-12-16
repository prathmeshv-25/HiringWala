"""
HiringWala WebSocket Router.
Provides authenticated, multi-tenant scoped real-time communication for applications,
interviews, screenings, and instant in-app notifications without holding long-lived DB sessions.
"""

import asyncio
from collections.abc import Generator
import contextlib
import json
import logging
import uuid
from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, WebSocket, WebSocketDisconnect, status
from sqlalchemy.orm import Session

from app.core.database import SessionLocal, get_db
from app.core.security import authenticate_access_token, get_current_user
from app.core.tickets import TicketService
from app.db.models.notification import Notification
from app.db.models.organization import OrganizationMembership
from app.db.models.user import User
from app.services.realtime.connection_manager import manager

logger = logging.getLogger("hiringwala.realtime.ws")

router = APIRouter(tags=["Real-time WebSockets"])

_FORBIDDEN_SUBSCRIPTION_TYPES = frozenset({
    "subscribe",
    "unsubscribe",
    "join",
    "join_room",
    "join_org",
    "join_channel",
    "listen",
})


@contextlib.contextmanager
def _open_ws_db_session(websocket: WebSocket) -> Generator[Session, None, None]:
    """Opens a short-lived DB session for a single WebSocket operation and guarantees immediate closure.
    Honors FastAPI `get_db` dependency overrides when present (e.g. SQLite test fixture).
    """
    app_ref = getattr(websocket, "app", None)
    override = app_ref.dependency_overrides.get(get_db) if app_ref else None
    if override is not None:
        gen = override()
        db = next(gen)
        try:
            yield db
        finally:
            gen.close()
    else:
        db = SessionLocal()
        try:
            yield db
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()


def _resolve_user_org_scopes(user: User, db: Session) -> set[str]:
    """Resolves authorized organization IDs for recruiter/HR/admin WebSocket channels."""
    org_ids: set[str] = set()
    if user.role in ("recruiter", "hr", "hiring_manager", "admin"):
        memberships = (
            db.query(OrganizationMembership)
            .filter(OrganizationMembership.user_id == user.id)
            .all()
        )
        for m in memberships:
            org_ids.add(str(m.organization_id))
    return org_ids


async def _consume_ws_ticket(ticket: str, db: Session) -> tuple[User, set[str]]:
    """Validates and atomically consumes a single-use connection ticket, returning the user and authorized orgs."""
    payload = await TicketService.consume_ticket("wst", ticket)
    if not payload:
        raise ValueError("Invalid, expired, or already consumed connection ticket.")

    user_id_str = payload.get("user_id")
    if not user_id_str:
        raise ValueError("Malformed connection ticket payload.")

    try:
        user_uuid = uuid.UUID(user_id_str)
    except (ValueError, TypeError):
        raise ValueError("Invalid user UUID format in ticket.")

    user = db.query(User).filter(User.id == user_uuid).first()
    if not user or not user.is_active:
        raise ValueError("User account is inactive or does not exist.")

    return user, _resolve_user_org_scopes(user, db)


@router.post("/ws/ticket", response_model=dict)
async def create_websocket_ticket(
    current_user: Annotated[User, Depends(get_current_user)],
):
    """Issues a short-lived (30s), single-use connection ticket for secure WebSocket handshake
    backed by Redis (with memory fallback) without exposing JWT tokens in URL parameters or query strings.
    """
    ticket = await TicketService.create_ticket(
        prefix="wst",
        payload={"user_id": str(current_user.id)},
        ttl_seconds=30,
    )
    return {
        "success": True,
        "ticket": ticket,
        "expires_in": 30,
    }


async def _authenticate_ws_token(token: str, db: Session) -> tuple[User, set[str]]:
    """Asynchronously validates an access JWT token (signature, exp, type='access', Redis revocation)
    and resolves the user and their authorized organization scopes.
    """
    user = await authenticate_access_token(token, db)
    return user, _resolve_user_org_scopes(user, db)


def _serialize_ws_notification(n: Notification) -> dict:
    return {
        "id": str(n.id),
        "title": n.title,
        "message": n.message,
        "type": n.type,
        "link": n.link,
        "is_read": n.is_read,
        "created_at": n.created_at.isoformat() if n.created_at else "",
    }


@router.websocket("/ws")
async def websocket_endpoint(
    websocket: WebSocket,
    ticket: str | None = Query(default=None),
):
    """Authenticated real-time WebSocket connection.
    Secured via:
      1) Short-lived, single-use connection ticket (?ticket=...), OR
      2) In-band authentication handshake message upon connection open.
    Raw JWTs in URL query parameters are strictly forbidden and rejected.
    Uses short-lived DB sessions strictly scoped to authentication and individual DB actions.
    """
    user_id_uuid: uuid.UUID | None = None
    user_id_str: str | None = None
    user_full_name: str = ""
    user_role: str = ""
    authorized_org_ids: set[str] = set()
    initial_unread_count = 0

    # Reject raw JWT if supplied via query params
    if "token" in websocket.query_params:
        await websocket.close(
            code=status.WS_1008_POLICY_VIOLATION,
            reason="Authentication tokens in URL query parameters are prohibited for security.",
        )
        return

    registered = False
    try:
        # 1a. Ticket authentication before accepting connection
        if "ticket" in websocket.query_params:
            if not ticket or not ticket.strip():
                await websocket.close(code=status.WS_1008_POLICY_VIOLATION, reason="Invalid connection ticket")
                return
            try:
                with _open_ws_db_session(websocket) as db:
                    auth_user, authorized_org_ids = await _consume_ws_ticket(ticket, db)
                    user_id_uuid = auth_user.id
                    user_id_str = str(auth_user.id)
                    user_full_name = auth_user.full_name
                    user_role = auth_user.role
                    initial_unread_count = (
                        db.query(Notification)
                        .filter(Notification.user_id == user_id_uuid, Notification.is_read == False)
                        .count()
                    )
            except HTTPException as http_err:
                if http_err.status_code == status.HTTP_503_SERVICE_UNAVAILABLE:
                    await websocket.close(code=status.WS_1011_INTERNAL_ERROR, reason="Authentication service unavailable")
                else:
                    await websocket.close(code=status.WS_1008_POLICY_VIOLATION, reason="Invalid connection ticket")
                return
            except ValueError:
                await websocket.close(code=status.WS_1008_POLICY_VIOLATION, reason="Invalid connection ticket")
                return

        # 1b. In-band handshake if no ticket query parameter supplied (supports ticket or access token)
        if user_id_uuid is None:
            await websocket.accept()
            try:
                init_msg_raw = await asyncio.wait_for(websocket.receive_text(), timeout=5.0)
                init_data = json.loads(init_msg_raw)
                if not isinstance(init_data, dict):
                    await websocket.close(code=status.WS_1008_POLICY_VIOLATION, reason="Invalid auth frame")
                    return
                payload_obj = init_data.get("payload") if isinstance(init_data.get("payload"), dict) else {}
                handshake_ticket = init_data.get("ticket") or payload_obj.get("ticket")
                handshake_token = init_data.get("token") or payload_obj.get("token")

                if not handshake_ticket and not handshake_token:
                    await websocket.close(code=status.WS_1008_POLICY_VIOLATION, reason="Auth token or ticket required")
                    return

                with _open_ws_db_session(websocket) as db:
                    if handshake_ticket:
                        auth_user, authorized_org_ids = await _consume_ws_ticket(handshake_ticket, db)
                    else:
                        auth_user, authorized_org_ids = await _authenticate_ws_token(handshake_token, db)
                    user_id_uuid = auth_user.id
                    user_id_str = str(auth_user.id)
                    user_full_name = auth_user.full_name
                    user_role = auth_user.role
                    initial_unread_count = (
                        db.query(Notification)
                        .filter(Notification.user_id == user_id_uuid, Notification.is_read == False)
                        .count()
                    )
            except HTTPException as http_err:
                close_code = (
                    status.WS_1011_INTERNAL_ERROR
                    if http_err.status_code == status.HTTP_503_SERVICE_UNAVAILABLE
                    else status.WS_1008_POLICY_VIOLATION
                )
                close_reason = (
                    "Authentication service unavailable"
                    if close_code == status.WS_1011_INTERNAL_ERROR
                    else "Authentication failed"
                )
                try:
                    await websocket.close(code=close_code, reason=close_reason)
                except Exception:
                    pass
                return
            except (asyncio.TimeoutError, json.JSONDecodeError, ValueError):
                try:
                    await websocket.close(code=status.WS_1008_POLICY_VIOLATION, reason="Handshake timeout or invalid")
                except Exception:
                    pass
                return

        # 2. Register socket in ConnectionManager (DB session already closed!)
        await manager.connect(
            websocket=websocket,
            user_id=user_id_str,
            role=user_role,
            org_ids=authorized_org_ids,
        )
        registered = True

        # Send connection confirmation envelope
        await websocket.send_json({
            "type": "connection_established",
            "data": {
                "user_id": user_id_str,
                "name": user_full_name,
                "role": user_role,
                "organizations": list(authorized_org_ids),
                "unread_notifications_count": initial_unread_count,
            },
            "timestamp": datetime.now(timezone.utc).isoformat(),
        })

        # 3. Message loop (zero DB connection held between messages)
        while True:
            text = await websocket.receive_text()
            try:
                msg = json.loads(text)
            except json.JSONDecodeError:
                await websocket.send_json({"type": "error", "code": "INVALID_JSON", "message": "Invalid JSON envelope."})
                continue

            if not isinstance(msg, dict):
                await websocket.send_json({
                    "type": "error",
                    "code": "INVALID_PAYLOAD",
                    "message": "Message payload must be a JSON object.",
                })
                continue

            raw_type = msg.get("type")
            if not isinstance(raw_type, str) or not raw_type.strip():
                await websocket.send_json({
                    "type": "error",
                    "code": "INVALID_MESSAGE_TYPE",
                    "message": "Message must specify a non-empty string 'type'.",
                })
                continue

            msg_type = raw_type.strip().lower()

            # Block client-driven subscription/channel hijacking attempts
            if msg_type in _FORBIDDEN_SUBSCRIPTION_TYPES or any(
                k in msg for k in ("channel", "channels", "room", "org_id", "organization_id", "user_id")
            ):
                logger.warning("Rejected unauthorized WS subscription frame from user=%s (type=%s)", user_id_str, msg_type)
                await websocket.send_json({
                    "type": "error",
                    "code": "FORBIDDEN_SUBSCRIPTION",
                    "message": "Unauthorized channel subscription or target override rejected.",
                })
                continue

            # Heartbeat ping/pong
            if msg_type in ("ping", "heartbeat"):
                await websocket.send_json({
                    "type": "pong",
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                })

            # Fetch unread notifications
            elif msg_type == "get_unread_notifications":
                try:
                    with _open_ws_db_session(websocket) as db:
                        notifs = (
                            db.query(Notification)
                            .filter(Notification.user_id == user_id_uuid, Notification.is_read == False)
                            .order_by(Notification.created_at.desc())
                            .limit(20)
                            .all()
                        )
                        serialized = [_serialize_ws_notification(n) for n in notifs]
                    await websocket.send_json({
                        "type": "unread_notifications",
                        "data": serialized,
                        "count": len(serialized),
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                    })
                except Exception as db_err:
                    logger.warning("WS unread notification query failed for user=%s: %s", user_id_str, db_err)
                    await websocket.send_json({
                        "type": "error",
                        "code": "DATABASE_ERROR",
                        "message": "Could not load unread notifications.",
                    })

            # Mark notification as read
            elif msg_type == "mark_read":
                notif_id_str = msg.get("notification_id")
                if not isinstance(notif_id_str, str) or not notif_id_str.strip():
                    await websocket.send_json({
                        "type": "error",
                        "code": "INVALID_NOTIFICATION_ID",
                        "message": "Valid notification_id string is required.",
                    })
                    continue

                try:
                    n_id = uuid.UUID(notif_id_str.strip())
                except ValueError:
                    await websocket.send_json({
                        "type": "error",
                        "code": "INVALID_NOTIFICATION_ID",
                        "message": "Invalid notification_id format.",
                    })
                    continue

                try:
                    marked = False
                    with _open_ws_db_session(websocket) as db:
                        notif = (
                            db.query(Notification)
                            .filter(Notification.id == n_id, Notification.user_id == user_id_uuid)
                            .first()
                        )
                        if notif:
                            notif.is_read = True
                            db.commit()
                            marked = True
                    if marked:
                        await websocket.send_json({
                            "type": "notification_marked_read",
                            "notification_id": notif_id_str.strip(),
                        })
                    else:
                        await websocket.send_json({
                            "type": "error",
                            "code": "NOT_FOUND",
                            "message": "Notification not found for current user.",
                        })
                except Exception as ex:
                    logger.warning("Failed to mark notification read over WS for user=%s: %s", user_id_str, ex)
                    await websocket.send_json({
                        "type": "error",
                        "code": "DATABASE_ERROR",
                        "message": "Could not update notification status.",
                    })

            # Refresh missed events after reconnect
            elif msg_type == "refresh_missed_events":
                since_str = msg.get("since")
                if since_str is not None and not isinstance(since_str, str):
                    await websocket.send_json({
                        "type": "error",
                        "code": "INVALID_TIMESTAMP",
                        "message": "'since' must be an ISO-8601 string.",
                    })
                    continue

                try:
                    with _open_ws_db_session(websocket) as db:
                        query = db.query(Notification).filter(Notification.user_id == user_id_uuid)
                        if since_str:
                            try:
                                since_dt = datetime.fromisoformat(since_str.replace("Z", "+00:00"))
                                query = query.filter(Notification.created_at >= since_dt)
                            except ValueError:
                                pass
                        missed = query.order_by(Notification.created_at.desc()).limit(50).all()
                        serialized = [_serialize_ws_notification(n) for n in missed]
                    await websocket.send_json({
                        "type": "missed_events_refresh",
                        "data": serialized,
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                    })
                except Exception as db_err:
                    logger.warning("WS missed-events sync failed for user=%s: %s", user_id_str, db_err)
                    await websocket.send_json({
                        "type": "error",
                        "code": "DATABASE_ERROR",
                        "message": "Could not refresh missed events.",
                    })

            else:
                await websocket.send_json({
                    "type": "error",
                    "code": "UNSUPPORTED_MESSAGE_TYPE",
                    "received_type": msg_type,
                    "message": f"Unsupported message type '{msg_type}'.",
                })

    except WebSocketDisconnect:
        pass
    except asyncio.CancelledError:
        pass
    except Exception as e:
        logger.error("WebSocket session error (user=%s): %s", user_id_str, e, exc_info=True)
    finally:
        if registered:
            manager.disconnect(websocket)


@router.get("/ws/status", response_model=dict)
def get_realtime_status(
    current_user: Annotated[User, Depends(get_current_user)],
):
    """Returns active real-time WebSocket connection and Pub/Sub metrics."""
    return {
        "success": True,
        "data": {
            "service": "HiringWala Real-Time Service",
            "status": "online",
            "metrics": manager.get_stats(),
            "timestamp": datetime.now(timezone.utc).isoformat(),
        },
    }

"""
HiringWala Real-time WebSocket Connection Manager.
Handles multi-tenant connection registration, scoped channel routing (user-level and org-level),
Redis Pub/Sub cross-instance delivery, heartbeat keepalives, and thread-safe / async-safe broadcasting.
"""

import asyncio
import json
import logging
import time
import uuid
from datetime import datetime, timezone
from typing import Any
from fastapi import WebSocket

from app.core.config import get_settings
from app.core.redis import redis_manager

logger = logging.getLogger("hiringwala.realtime")
settings = get_settings()

PUBSUB_CHANNEL_PREFIX = "hw:ws"
PUBSUB_PATTERN = f"{PUBSUB_CHANNEL_PREFIX}:*"


class ConnectionManager:
    """Manages active WebSocket connections scoped to users and organizations,
    with optional Redis Pub/Sub fanout across multiple backend worker instances.
    """

    def __init__(self, instance_id: str | None = None, redis_mgr: Any = None) -> None:
        self._instance_id = instance_id or uuid.uuid4().hex
        self._redis_manager = redis_mgr or redis_manager
        # Maps user_id (str) -> set of active WebSocket connections
        self._user_connections: dict[str, set[WebSocket]] = {}
        # Maps org_id (str) -> set of active WebSocket connections
        self._org_connections: dict[str, set[WebSocket]] = {}
        # Maps WebSocket -> connection metadata dictionary
        self._connection_metadata: dict[WebSocket, dict[str, Any]] = {}
        self._lock = asyncio.Lock()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._pubsub_task: asyncio.Task | None = None
        self._stop_event: asyncio.Event | None = None
        self._pubsub_connected: bool = False

    @property
    def instance_id(self) -> str:
        return self._instance_id

    @property
    def pubsub_connected(self) -> bool:
        return self._pubsub_connected

    async def start_pubsub(self) -> None:
        """Starts the background Redis Pub/Sub listener (single connection per instance)."""
        try:
            self._loop = asyncio.get_running_loop()
        except RuntimeError:
            return

        if not getattr(settings, "redis_enabled", True):
            return

        if self._stop_event is None or self._stop_event.is_set():
            self._stop_event = asyncio.Event()

        if self._pubsub_task is not None and not self._pubsub_task.done():
            return

        self._pubsub_task = asyncio.create_task(self._pubsub_listener_loop(), name=f"ws_pubsub_{self._instance_id[:8]}")

    async def _close_pubsub(self, pubsub: Any) -> None:
        if pubsub is None:
            return
        try:
            if hasattr(pubsub, "punsubscribe"):
                await pubsub.punsubscribe(PUBSUB_PATTERN)
        except Exception:
            pass
        try:
            if hasattr(pubsub, "aclose"):
                await pubsub.aclose()
            elif hasattr(pubsub, "close"):
                res = pubsub.close()
                if asyncio.iscoroutine(res):
                    await res
        except Exception:
            pass

    async def _wait_or_stop(self, seconds: float) -> bool:
        """Sleeps up to `seconds`, returning True immediately if shutdown was requested."""
        if self._stop_event is None:
            await asyncio.sleep(seconds)
            return False
        if self._stop_event.is_set():
            return True
        try:
            await asyncio.wait_for(self._stop_event.wait(), timeout=seconds)
            return True
        except asyncio.TimeoutError:
            return self._stop_event.is_set()

    async def _pubsub_listener_loop(self) -> None:
        """Maintains a resilient single Redis Pub/Sub subscription with bounded reconnect backoff."""
        backoff = 1.0
        while self._stop_event is None or not self._stop_event.is_set():
            pubsub = None
            try:
                client = self._redis_manager.get_client()
                if client is None or not getattr(self._redis_manager, "is_connected", False):
                    client = await self._redis_manager.connect()

                if client is None or not hasattr(client, "pubsub"):
                    self._pubsub_connected = False
                    if await self._wait_or_stop(backoff):
                        break
                    backoff = min(backoff * 1.5, 10.0)
                    continue

                pubsub = client.pubsub()
                await pubsub.psubscribe(PUBSUB_PATTERN)
                self._pubsub_connected = True
                backoff = 1.0
                logger.info("WebSocket Redis Pub/Sub listener active (instance=%s)", self._instance_id[:8])

                while self._stop_event is None or not self._stop_event.is_set():
                    message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=0.5)
                    if message is None:
                        continue
                    await self._handle_pubsub_message(message)

            except asyncio.CancelledError:
                break
            except Exception as exc:
                self._pubsub_connected = False
                logger.warning(
                    "Redis Pub/Sub listener interrupted (instance=%s): %s. Reconnecting in %.1fs.",
                    self._instance_id[:8],
                    exc,
                    backoff,
                )
                await self._close_pubsub(pubsub)
                pubsub = None
                if await self._wait_or_stop(backoff):
                    break
                backoff = min(backoff * 1.5, 10.0)
            finally:
                self._pubsub_connected = False
                await self._close_pubsub(pubsub)

    async def _handle_pubsub_message(self, message: dict[str, Any]) -> None:
        """Validates and dispatches a cross-instance Pub/Sub event to authorized local connections."""
        if not isinstance(message, dict):
            return
        msg_type = message.get("type")
        if msg_type not in ("pmessage", "message", None):
            return

        raw_data = message.get("data")
        if raw_data is None:
            return
        if isinstance(raw_data, (bytes, bytearray)):
            raw_data = raw_data.decode("utf-8", errors="replace")

        try:
            envelope = json.loads(raw_data) if isinstance(raw_data, str) else raw_data
        except Exception:
            logger.warning("Ignoring malformed JSON on Redis Pub/Sub WebSocket channel.")
            return

        if not isinstance(envelope, dict):
            return

        # Skip self-originated echoes (local sockets already received immediate delivery)
        if envelope.get("origin_instance_id") == self._instance_id:
            return

        target_type = envelope.get("target_type")
        target_id = envelope.get("target_id")
        payload = envelope.get("payload")
        exclude_user_id = envelope.get("exclude_user_id")

        if not target_id or not isinstance(payload, dict):
            return

        if target_type == "user":
            await self.send_personal_message(str(target_id), payload)
        elif target_type == "org":
            await self.broadcast_to_organization(
                str(target_id),
                payload,
                exclude_user_id=str(exclude_user_id) if exclude_user_id else None,
            )

    async def _publish_event(
        self,
        *,
        target_type: str,
        target_id: str,
        payload: dict[str, Any],
        exclude_user_id: str | None = None,
    ) -> bool:
        """Publishes an event to Redis Pub/Sub for delivery to peer backend instances."""
        client = self._redis_manager.get_client()
        if client is None or not hasattr(client, "publish"):
            return False

        channel = f"{PUBSUB_CHANNEL_PREFIX}:{target_type}:{target_id}"
        envelope = {
            "origin_instance_id": self._instance_id,
            "target_type": target_type,
            "target_id": str(target_id),
            "exclude_user_id": str(exclude_user_id) if exclude_user_id else None,
            "payload": payload,
        }
        try:
            await client.publish(channel, json.dumps(envelope, default=str))
            return True
        except Exception as exc:
            logger.warning("Failed to publish WebSocket event to Redis channel %s: %s", channel, exc)
            return False

    async def connect(
        self,
        websocket: WebSocket,
        user_id: str,
        role: str,
        org_ids: set[str] | list[str] | None = None,
    ) -> None:
        """Registers an authenticated WebSocket connection under user and organization channels."""
        if getattr(websocket.client_state, "name", "") != "CONNECTED":
            await websocket.accept()
        try:
            self._loop = asyncio.get_running_loop()
        except RuntimeError:
            pass

        normalized_user_id = str(user_id)
        normalized_org_ids = {str(oid) for oid in (org_ids or []) if oid}

        async with self._lock:
            # Avoid duplicate metadata registration for the same socket instance
            if websocket in self._connection_metadata:
                self._remove_socket_locked(websocket)

            # 1. Register under user channel
            if normalized_user_id not in self._user_connections:
                self._user_connections[normalized_user_id] = set()
            self._user_connections[normalized_user_id].add(websocket)

            # 2. Register under organization channels (for recruiters/admins)
            for org_id in normalized_org_ids:
                if org_id not in self._org_connections:
                    self._org_connections[org_id] = set()
                self._org_connections[org_id].add(websocket)

            # 3. Store connection metadata
            self._connection_metadata[websocket] = {
                "user_id": normalized_user_id,
                "role": role,
                "org_ids": normalized_org_ids,
                "connected_at": time.time(),
            }

        logger.info(
            "WebSocket connected (instance=%s): user=%s, role=%s, orgs=%s. Total active users: %d",
            self._instance_id[:8],
            normalized_user_id,
            role,
            normalized_org_ids,
            len(self._user_connections),
        )

    def _remove_socket_locked(self, websocket: WebSocket) -> dict[str, Any] | None:
        meta = self._connection_metadata.pop(websocket, None)
        if not meta:
            return None

        user_id = meta.get("user_id")
        org_ids = meta.get("org_ids", set())

        if user_id and user_id in self._user_connections:
            self._user_connections[user_id].discard(websocket)
            if not self._user_connections[user_id]:
                del self._user_connections[user_id]

        for org_id in org_ids:
            if org_id in self._org_connections:
                self._org_connections[org_id].discard(websocket)
                if not self._org_connections[org_id]:
                    del self._org_connections[org_id]
        return meta

    def disconnect(self, websocket: WebSocket) -> None:
        """Removes a disconnected or broken WebSocket from all channel registries."""
        meta = self._remove_socket_locked(websocket)
        if meta:
            logger.info(
                "WebSocket disconnected (instance=%s): user=%s. Remaining users: %d",
                self._instance_id[:8],
                meta.get("user_id"),
                len(self._user_connections),
            )

    async def shutdown(self) -> None:
        """Gracefully stops the Pub/Sub listener and closes active WebSocket connections."""
        if self._stop_event is not None:
            self._stop_event.set()

        task = self._pubsub_task
        self._pubsub_task = None
        self._pubsub_connected = False
        if task is not None and not task.done():
            task.cancel()
            try:
                await asyncio.wait_for(task, timeout=2.0)
            except (asyncio.CancelledError, asyncio.TimeoutError):
                pass
            except Exception:
                pass

        sockets = list(self._connection_metadata.keys())
        for ws in sockets:
            try:
                await ws.close(code=1001, reason="Server shutting down")
            except Exception:
                pass
            self.disconnect(ws)

    async def send_personal_message(self, user_id: str, message: dict[str, Any]) -> int:
        """Delivers a JSON message to all active WebSocket sessions for a specific user."""
        normalized_user_id = str(user_id)
        sockets = list(self._user_connections.get(normalized_user_id, []))
        if not sockets:
            return 0

        delivered = 0
        dead_sockets: list[WebSocket] = []

        for ws in sockets:
            meta = self._connection_metadata.get(ws)
            if not meta or meta.get("user_id") != normalized_user_id:
                continue
            try:
                await ws.send_json(message)
                delivered += 1
            except Exception as e:
                logger.warning("Failed to send to socket for user %s: %s", normalized_user_id, e)
                dead_sockets.append(ws)

        for ws in dead_sockets:
            self.disconnect(ws)

        return delivered

    async def broadcast_to_organization(
        self,
        org_id: str,
        message: dict[str, Any],
        exclude_user_id: str | None = None,
    ) -> int:
        """Broadcasts a message to all verified active members of an organization."""
        normalized_org_id = str(org_id)
        sockets = list(self._org_connections.get(normalized_org_id, []))
        if not sockets:
            return 0

        delivered = 0
        dead_sockets: list[WebSocket] = []
        exclude_str = str(exclude_user_id) if exclude_user_id else None

        for ws in sockets:
            meta = self._connection_metadata.get(ws)
            if not meta:
                continue
            # Defense-in-depth: confirm socket is authorized for this organization
            if normalized_org_id not in meta.get("org_ids", set()):
                continue
            if exclude_str and meta.get("user_id") == exclude_str:
                continue

            try:
                await ws.send_json(message)
                delivered += 1
            except Exception as e:
                logger.warning("Failed to broadcast to org %s socket: %s", normalized_org_id, e)
                dead_sockets.append(ws)

        for ws in dead_sockets:
            self.disconnect(ws)

        return delivered

    async def broadcast_event(
        self,
        event_type: str,
        data: dict[str, Any],
        user_id: str | None = None,
        org_id: str | None = None,
        exclude_user_id: str | None = None,
    ) -> int:
        """Constructs an event envelope, delivers to local sockets, and publishes across Redis Pub/Sub."""
        payload = {
            "type": event_type,
            "data": data,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

        total_delivered = 0
        if user_id:
            uid_str = str(user_id)
            total_delivered += await self.send_personal_message(uid_str, payload)
            await self._publish_event(
                target_type="user",
                target_id=uid_str,
                payload=payload,
            )

        if org_id:
            oid_str = str(org_id)
            total_delivered += await self.broadcast_to_organization(
                oid_str, payload, exclude_user_id=exclude_user_id
            )
            await self._publish_event(
                target_type="org",
                target_id=oid_str,
                payload=payload,
                exclude_user_id=exclude_user_id,
            )

        return total_delivered

    def broadcast_event_sync(
        self,
        event_type: str,
        data: dict[str, Any],
        user_id: str | None = None,
        org_id: str | None = None,
        exclude_user_id: str | None = None,
    ) -> None:
        """Synchronous wrapper to safely fire real-time broadcasts from synchronous routes or worker threads."""
        coro = self.broadcast_event(
            event_type=event_type,
            data=data,
            user_id=user_id,
            org_id=org_id,
            exclude_user_id=exclude_user_id,
        )

        # 1. If currently inside a running event loop in this thread
        try:
            current_loop = asyncio.get_running_loop()
            if current_loop.is_running():
                current_loop.create_task(coro)
                return
        except RuntimeError:
            pass

        # 2. If called from worker thread / sync test, schedule thread-safe on active event loop
        if self._loop and self._loop.is_running():
            try:
                future = asyncio.run_coroutine_threadsafe(coro, self._loop)
                try:
                    future.result(timeout=1.0)
                except Exception:
                    pass
                return
            except Exception as e:
                logger.warning("Error submitting broadcast_event threadsafe: %s", e)

        # 3. If no active event loop exists, clean up coroutine to prevent unawaited warning
        coro.close()

    def get_stats(self) -> dict[str, Any]:
        """Returns snapshot of connected user, org, and Pub/Sub metrics."""
        return {
            "instance_id": self._instance_id,
            "pubsub_connected": self._pubsub_connected,
            "active_users_count": len(self._user_connections),
            "active_orgs_count": len(self._org_connections),
            "total_sockets_count": len(self._connection_metadata),
        }


# Global singleton connection manager
manager = ConnectionManager()

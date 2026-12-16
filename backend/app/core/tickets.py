"""
HiringWala Centralized Single-Use Ticket Service.
Provides cryptographically secure single-use tickets for WebSockets and Resume downloads.
Uses Redis for cross-process/worker state with atomic GETDEL or Lua script consumption.
In production, Redis is strictly required; failures trigger controlled 503 responses.
A thread-safe in-memory fallback is strictly restricted to development/testing environments.
"""
import asyncio
import json
import logging
import secrets
import threading
import time
from typing import Any, Optional
import uuid

from fastapi import HTTPException, status
from app.core.config import get_settings
from app.core.redis import redis_manager

logger = logging.getLogger("hiringwala.tickets")

# Thread-safe in-memory fallback cache when Redis is offline in non-production environments
# Structure: key -> (json_value_str, expires_at_timestamp)
_IN_MEMORY_TICKETS: dict[str, tuple[str, float]] = {}
_TICKETS_LOCK = threading.Lock()

_LUA_GETDEL = """
local val = redis.call('GET', KEYS[1])
if val then
    redis.call('DEL', KEYS[1])
end
return val
"""


def reset_in_memory_tickets() -> None:
    """Clears in-memory ticket cache (primarily for tests)."""
    with _TICKETS_LOCK:
        _IN_MEMORY_TICKETS.clear()


class TicketService:
    """Manages short-lived, single-use security tickets for distributed environments."""

    @staticmethod
    def _is_production() -> bool:
        settings = get_settings()
        return settings.app_env.lower() in ("production", "prod", "staging")

    @classmethod
    async def create_ticket(
        cls,
        prefix: str,
        payload: dict[str, Any],
        ttl_seconds: int = 60,
    ) -> str:
        """Issues a cryptographically secure, single-use ticket stored in Redis with short TTL.
        In production, Redis failure raises a 503 Service Unavailable error.
        In-memory fallback is permitted only in explicitly non-production (dev/test) environments.
        """
        raw_token = secrets.token_urlsafe(32)
        ticket = f"{prefix}_{raw_token}"
        key = f"ticket:{prefix}:{ticket}"

        # Serialize payload to JSON
        data_str = json.dumps(payload)
        is_prod = cls._is_production()

        # Handle zero or negative TTL
        if ttl_seconds <= 0:
            if is_prod:
                raise ValueError("Ticket TTL must be a positive integer greater than zero.")
            # For non-prod tests testing expired tickets, store with an already-expired timestamp
            with _TICKETS_LOCK:
                _IN_MEMORY_TICKETS[key] = (data_str, time.time() - 1.0)
            return ticket

        client = redis_manager.get_client()

        # Production enforcement: Redis is mandatory
        if is_prod:
            if client is None or not redis_manager.is_connected:
                logger.error("Ticket generation rejected in production: Redis connection is required but unavailable.")
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="Ticket service is temporarily unavailable. Redis is required in production.",
                )
            try:
                await client.set(key, data_str, ex=ttl_seconds)
                return ticket
            except Exception as exc:
                logger.error("Failed to store ticket in Redis in production: %s", exc)
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="Ticket service is temporarily unavailable. Please retry shortly.",
                )

        # Development / Testing fallback
        if client is not None and redis_manager.is_connected:
            try:
                await client.set(key, data_str, ex=ttl_seconds)
                return ticket
            except Exception as exc:
                logger.warning("Failed to store ticket in Redis (%s), falling back to in-memory store in dev/test.", exc)

        with _TICKETS_LOCK:
            _IN_MEMORY_TICKETS[key] = (data_str, time.time() + ttl_seconds)

        return ticket

    @classmethod
    async def consume_ticket(cls, prefix: str, ticket: str | None) -> Optional[dict[str, Any]]:
        """Atomically retrieves and deletes a ticket (single-use guarantee).
        Returns the ticket payload if valid and unexpired; returns None if invalid,
        expired, or already consumed (preventing replay attacks).
        In production, Redis outages raise a 503 Service Unavailable error.
        """
        if not ticket or not isinstance(ticket, str):
            return None

        clean_ticket = ticket.strip()
        if not clean_ticket.startswith(f"{prefix}_"):
            return None
        key = f"ticket:{prefix}:{clean_ticket}"
        is_prod = cls._is_production()

        client = redis_manager.get_client()

        # Production enforcement: Redis is mandatory
        if is_prod:
            if client is None or not redis_manager.is_connected:
                logger.error("Ticket consumption rejected in production: Redis connection is required but unavailable.")
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="Ticket service is temporarily unavailable. Redis is required in production.",
                )
            try:
                if hasattr(client, "getdel"):
                    raw = await client.getdel(key)
                else:
                    raw = await client.eval(_LUA_GETDEL, 1, key)

                if raw:
                    if isinstance(raw, bytes):
                        raw = raw.decode("utf-8")
                    return json.loads(raw)
                return None
            except Exception as exc:
                logger.error("Redis ticket consumption failed in production: %s", exc)
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="Ticket service is temporarily unavailable. Please retry shortly.",
                )

        # Development / Testing fallback
        if client is not None and redis_manager.is_connected:
            try:
                if hasattr(client, "getdel"):
                    raw = await client.getdel(key)
                else:
                    raw = await client.eval(_LUA_GETDEL, 1, key)

                if raw:
                    if isinstance(raw, bytes):
                        raw = raw.decode("utf-8")
                    return json.loads(raw)
                return None
            except Exception as exc:
                logger.warning("Redis ticket consumption failed (%s), checking in-memory fallback in dev/test.", exc)

        now = time.time()
        with _TICKETS_LOCK:
            record = _IN_MEMORY_TICKETS.pop(key, None)
            if not record:
                return None

            data_str, expires_at = record
            if now > expires_at:
                return None

            try:
                return json.loads(data_str)
            except Exception:
                return None

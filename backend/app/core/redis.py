import asyncio
import logging
import re
import time
from typing import Any, Optional
import redis.asyncio as aioredis
from redis.asyncio.connection import ConnectionPool

from app.core.config import get_settings

logger = logging.getLogger("hiringwala.redis")
settings = get_settings()


class RedisManager:
    """
    Centralized Redis connection manager providing shared connection pooling,
    lifecycle management (startup/shutdown), test client injection, and safe retrieval.
    Includes rate-limited reconnect backoff to prevent request latency when Redis is offline.
    """

    def __init__(self) -> None:
        self._pool: Optional[ConnectionPool] = None
        self._client: Optional[Any] = None
        self._is_connected: bool = False
        self._last_attempt_time: float = 0.0
        self._reconnect_cooldown_seconds: float = 10.0

    async def connect(self, force: bool = False) -> Optional[Any]:
        """
        Initializes connection pool and validates connectivity with ping.
        Fails gracefully without raising an exception if Redis is unreachable.
        Guarantees strict timeout and cooldown to prevent blocking during network partitions or offline states.
        """
        # If client was explicitly injected (e.g. for testing), return it
        if self._client is not None and self._is_connected:
            return self._client

        if not getattr(settings, "redis_enabled", True) or not settings.redis_url:
            return None

        # Cooldown guard: Avoid repeated socket retries on every request if recently failed
        now = time.monotonic()
        if not force and not self._is_connected and (now - self._last_attempt_time < self._reconnect_cooldown_seconds):
            return None

        self._last_attempt_time = now

        try:
            timeout = min(getattr(settings, "redis_connect_timeout", 1.0), 1.0)
            pool_kwargs: dict[str, Any] = {
                "max_connections": 50,
                "socket_timeout": getattr(settings, "redis_socket_timeout", 1.0),
                "socket_connect_timeout": timeout,
                "health_check_interval": 30,
                "decode_responses": True,
            }
            if getattr(settings, "redis_password", None):
                pool_kwargs["password"] = settings.redis_password

            self._pool = ConnectionPool.from_url(
                settings.redis_url,
                **pool_kwargs,
            )
            client = aioredis.Redis(connection_pool=self._pool)
            # Enforce strict asyncio timeout on ping so execution never hangs
            await asyncio.wait_for(client.ping(), timeout=timeout)
            self._client = client
            self._is_connected = True
            safe_url = re.sub(r":([^@]+)@", ":***@", settings.redis_url) if settings.redis_url else ""
            logger.info("Connected to Redis successfully at %s", safe_url)
            return self._client
        except Exception as exc:
            self._is_connected = False
            self._client = None
            if self._pool:
                try:
                    await self._pool.disconnect()
                except Exception:
                    pass
                self._pool = None
            logger.warning(
                "Redis connection failed (%s). Application will continue operating with direct DB fallback. Next retry in %ds.",
                exc,
                int(self._reconnect_cooldown_seconds),
            )
            return None

    async def close(self) -> None:
        """Closes client and disconnects the underlying connection pool on application shutdown."""
        if self._client is not None:
            try:
                if hasattr(self._client, "aclose"):
                    await self._client.aclose()
            except Exception as e:
                logger.warning("Error closing Redis client: %s", e)
            finally:
                self._client = None
                self._is_connected = False

        if self._pool is not None:
            try:
                await self._pool.disconnect()
            except Exception as e:
                logger.warning("Error disconnecting Redis pool: %s", e)
            finally:
                self._pool = None

    def set_client(self, client: Any) -> None:
        """Injects a custom/mock Redis client (primarily for testing)."""
        self._client = client
        self._is_connected = client is not None

    def get_client(self) -> Optional[Any]:
        """Returns the shared Redis client or None if disconnected."""
        return self._client

    @property
    def is_connected(self) -> bool:
        return self._is_connected

    async def ping(self) -> bool:
        """Sends a ping to Redis if connected, or attempts connection. Returns True if responsive."""
        if not self._is_connected or self._client is None:
            client = await self.connect()
            if client is None:
                return False
        try:
            return bool(await asyncio.wait_for(self._client.ping(), timeout=1.0))
        except Exception:
            return False


redis_manager = RedisManager()

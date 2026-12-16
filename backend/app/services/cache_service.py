from datetime import date, datetime
import json
import logging
from typing import Any, Optional
import uuid

from app.core.config import get_settings
from app.core.redis import redis_manager

logger = logging.getLogger("hiringwala.cache")
settings = get_settings()


def _json_default(obj: Any) -> Any:
    """JSON serialization helper for datetime, date, UUID, sets, and Pydantic models."""
    if isinstance(obj, (datetime, date)):
        return obj.isoformat()
    if isinstance(obj, uuid.UUID):
        return str(obj)
    if isinstance(obj, (set, frozenset)):
        return list(obj)
    if hasattr(obj, "model_dump"):
        return obj.model_dump()
    if hasattr(obj, "dict"):
        return obj.dict()
    raise TypeError(f"Object of type {type(obj).__name__} is not JSON serializable")


class CacheService:
    """
    High-performance asynchronous cache service implementing the Cache-Aside pattern,
    multi-tenant cache key generation, resilient error fallback, and domain-specific invalidation.
    """

    def __init__(self) -> None:
        self._manager = redis_manager

    async def _get_client(self):
        """Retrieves or lazily reconnects to Redis."""
        client = self._manager.get_client()
        if client is None:
            client = await self._manager.connect()
        return client

    def make_key(self, *parts: Any) -> str:
        """
        Generates a standardized colon-delimited cache key.
        e.g., make_key("dashboard", "stats", "org", org_id) -> "dashboard:stats:org:<org_id>"
        """
        clean_parts = []
        for p in parts:
            if p is None:
                continue
            p_str = str(p).strip().replace(" ", "_")
            if p_str:
                clean_parts.append(p_str)
        return ":".join(clean_parts)

    async def get(self, key: str) -> Optional[Any]:
        """
        Fetches an entry from Redis. Returns deserialized JSON or None.
        If Redis is down or times out, returns None safely so the caller falls back to DB.
        """
        try:
            client = await self._get_client()
            if not client:
                return None

            raw_val = await client.get(key)
            if raw_val is None:
                return None

            return json.loads(raw_val)
        except Exception as exc:
            logger.warning("Cache GET failed for key '%s': %s. Falling back to DB.", key, exc)
            return None

    async def set(self, key: str, value: Any, ttl: Optional[int] = None) -> bool:
        """
        Stores an entry in Redis with JSON serialization and a mandatory TTL.
        Fails safely without raising an exception if Redis is unreachable.
        """
        if value is None:
            return False

        try:
            client = await self._get_client()
            if not client:
                return False

            effective_ttl = ttl or getattr(settings, "redis_cache_ttl_jobs", 120)
            serialized = json.dumps(value, default=_json_default)
            await client.set(key, serialized, ex=effective_ttl)
            return True
        except Exception as exc:
            logger.warning("Cache SET failed for key '%s': %s.", key, exc)
            return False

    async def delete(self, key: str) -> bool:
        """
        Deletes a specific cache key.
        Fails safely if Redis is unreachable.
        """
        try:
            client = await self._get_client()
            if not client:
                return False

            await client.delete(key)
            return True
        except Exception as exc:
            logger.warning("Cache DELETE failed for key '%s': %s.", key, exc)
            return False

    async def delete_pattern_with_status(self, pattern: str) -> tuple[bool, int]:
        """
        Deletes keys matching a wildcard pattern using non-blocking SCAN iteration.
        Returns `(succeeded, deleted_count)` so callers can distinguish Redis outages
        from a clean zero-match scan without crashing or exposing secrets.
        """
        try:
            client = await self._get_client()
            if not client:
                logger.warning("Cache DELETE_PATTERN skipped for pattern '%s': Redis client unavailable.", pattern)
                return False, 0

            deleted_count = 0
            batch = []
            async for k in client.scan_iter(match=pattern, count=100):
                batch.append(k)
                if len(batch) >= 100:
                    deleted_count += await client.delete(*batch)
                    batch = []

            if batch:
                deleted_count += await client.delete(*batch)

            return True, deleted_count
        except Exception as exc:
            logger.warning("Cache DELETE_PATTERN failed for pattern '%s': %s.", pattern, type(exc).__name__)
            return False, 0

    async def delete_pattern(self, pattern: str) -> int:
        """
        Deletes keys matching a wildcard pattern using non-blocking SCAN iteration.
        Avoids global KEYS calls to preserve Redis availability.
        """
        _, deleted_count = await self.delete_pattern_with_status(pattern)
        return deleted_count

    # ── Domain-Specific Invalidation Routines ────────────────────────────────

    async def invalidate_job_caches(
        self,
        job_id: str | uuid.UUID | None = None,
        org_id: str | uuid.UUID | None = None,
    ) -> None:
        """
        Invalidates cached job details, tenant-scoped listings, public listings,
        and affected organization dashboard statistics.
        """
        if job_id:
            await self.delete(f"jobs:detail:{job_id}")

        if org_id:
            await self.delete(f"jobs:list:org:{org_id}")
            await self.delete(f"dashboard:stats:org:{org_id}")

        # Invalidate all public listings because job list filters may include/exclude this job
        await self.delete_pattern("jobs:list:public:*")
        # Legacy/generic pattern fallback
        await self.delete_pattern("jobs:list:*")

    async def invalidate_organization_caches(self, org_id: str | uuid.UUID) -> None:
        """Invalidates company details and settings caches for a specific organization."""
        org_str = str(org_id)
        await self.delete(f"organization:details:{org_str}")
        await self.delete(f"organization:settings:{org_str}")

    async def invalidate_dashboard_caches(self, org_id: str | uuid.UUID) -> None:
        """Invalidates HR dashboard statistics for a specific organization."""
        org_str = str(org_id)
        await self.delete(f"dashboard:stats:org:{org_str}")

    async def invalidate_application_caches(
        self,
        org_id: str | uuid.UUID | None = None,
        job_id: str | uuid.UUID | None = None,
    ) -> None:
        """
        Invalidates dashboard statistics and job applicant counts affected by application updates.
        """
        if org_id:
            await self.delete(f"dashboard:stats:org:{org_id}")
            await self.delete(f"jobs:list:org:{org_id}")

        if job_id:
            await self.delete(f"jobs:detail:{job_id}")

        await self.delete_pattern("jobs:list:public:*")
        await self.delete_pattern("jobs:list:*")


cache_service = CacheService()


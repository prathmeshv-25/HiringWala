import asyncio
import ipaddress
import logging
import threading
import time
from typing import Callable, Optional
from fastapi import HTTPException, Request, status

from app.core.config import get_settings
from app.core.redis import redis_manager

logger = logging.getLogger("hiringwala.ratelimit")

# In-memory thread-safe fallback cache when Redis is offline or disabled
# Structure: key -> list of timestamp floats
_IN_MEMORY_LIMITS: dict[str, list[float]] = {}
_MEMORY_LOCK = threading.Lock()


def reset_rate_limits() -> None:
    """Resets in-memory rate limiting state (used for testing and cache resets)."""
    with _MEMORY_LOCK:
        _IN_MEMORY_LIMITS.clear()


def _is_trusted_proxy(host: str | None) -> bool:
    """Determines whether a client IP originates from a known, trusted reverse proxy.

    'testclient' is the Starlette TestClient sentinel — it is accepted only in
    non-production environments (development / test) so that unit tests that use
    TestClient can still exercise the proxy-trusted code path.  In production it
    is explicitly rejected so a misconfigured TRUSTED_PROXIES value cannot grant
    trust to unexpected clients.
    """
    if not host:
        return False
    host = host.strip()
    if host == "testclient":
        # Accept only outside production; config validator already blocks 'testclient'
        # in TRUSTED_PROXIES, but guard here as a defence-in-depth measure.
        settings = get_settings()
        return settings.app_env.lower() != "production"

    settings = get_settings()
    trusted_raw = [p.strip() for p in settings.trusted_proxies.split(",") if p.strip()]
    if host in trusted_raw:
        return True

    try:
        ip = ipaddress.ip_address(host)
        if ip.is_loopback:
            return True
        for network_str in trusted_raw:
            try:
                network = ipaddress.ip_network(network_str, strict=False)
                if ip in network:
                    return True
            except ValueError:
                continue
    except ValueError:
        return False
    return False


def _is_private_or_loopback(host: str | None) -> bool:
    """Checks whether an IP address is private (RFC 1918 / RFC 4193) or loopback."""
    if not host:
        return False
    try:
        ip = ipaddress.ip_address(host.strip())
        return ip.is_private or ip.is_loopback
    except ValueError:
        return False


def get_client_ip(request: Request) -> str:
    """Extracts client IP securely.
    
    If the direct connection is NOT from a trusted reverse proxy (e.g., Nginx, localhost, Docker network),
    all proxy headers (X-Forwarded-For, X-Real-IP) are untrusted and ignored to prevent rate-limit spoofing.
    
    When behind a trusted proxy:
    - X-Real-IP is preferred because it is explicitly overwritten by our reverse proxy configuration ($remote_addr).
    - If X-Real-IP is absent and X-Forwarded-For is present, intermediate proxy hops (internal/trusted) are skipped
      to resolve the authentic client IP.
    """
    direct_ip = request.client.host if request.client else "127.0.0.1"

    if not _is_trusted_proxy(direct_ip):
        return direct_ip

    real_ip = request.headers.get("X-Real-IP")
    if real_ip and real_ip.strip():
        return real_ip.strip()

    forwarded = request.headers.get("X-Forwarded-For")
    if forwarded:
        parts = [p.strip() for p in forwarded.split(",") if p.strip()]
        for ip_candidate in reversed(parts):
            if not _is_trusted_proxy(ip_candidate) and not _is_private_or_loopback(ip_candidate):
                return ip_candidate
        if parts:
            return parts[0]

    return direct_ip


class RateLimiter:
    """Rate limiter supporting Redis with automatic graceful in-memory fallback.
    Returns HTTP 429 with Retry-After header when threshold is exceeded.
    """

    def __init__(
        self,
        times: int,
        seconds: int,
        prefix: str = "rate",
        key_func: Optional[Callable[[Request], str]] = None,
    ):
        self.times = times
        self.seconds = seconds
        self.prefix = prefix
        self.key_func = key_func or get_client_ip

    async def __call__(self, request: Request):
        client_key = self.key_func(request)
        rate_key = f"ratelimit:{self.prefix}:{client_key}"
        now = time.time()

        # 1. Attempt Redis-backed rate limiting if connected
        client = redis_manager.get_client()
        if client is not None and redis_manager.is_connected:
            try:
                # Use Redis fixed window counter with expiry
                current = await client.incr(rate_key)
                if current == 1:
                    await client.expire(rate_key, self.seconds)
                elif current > self.times:
                    ttl = await client.ttl(rate_key)
                    retry_after = max(1, ttl if ttl > 0 else self.seconds)
                    raise HTTPException(
                        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                        detail=f"Rate limit exceeded. Maximum {self.times} requests allowed per {self.seconds} seconds. Please try again later.",
                        headers={"Retry-After": str(retry_after)},
                    )
                return True
            except HTTPException:
                raise
            except Exception as e:
                logger.debug("Redis rate limit fallback to memory due to: %s", e)

        # 2. In-memory sliding window fallback
        with _MEMORY_LOCK:
            timestamps = _IN_MEMORY_LIMITS.setdefault(rate_key, [])
            cutoff = now - self.seconds
            # Remove outdated timestamps
            _IN_MEMORY_LIMITS[rate_key] = [t for t in timestamps if t > cutoff]
            valid_timestamps = _IN_MEMORY_LIMITS[rate_key]

            if len(valid_timestamps) >= self.times:
                oldest = valid_timestamps[0]
                retry_after = max(1, int(self.seconds - (now - oldest)))
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail=f"Rate limit exceeded. Maximum {self.times} requests allowed per {self.seconds} seconds. Please try again later.",
                    headers={"Retry-After": str(retry_after)},
                )

            valid_timestamps.append(now)

        return True


def rate_limit(times: int, seconds: int, prefix: str = "rate", key_func: Optional[Callable[[Request], str]] = None):
    return RateLimiter(times=times, seconds=seconds, prefix=prefix, key_func=key_func)

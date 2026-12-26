import asyncio
import base64
import hashlib
import hmac
import json
import logging
import os
import secrets
import time
import uuid
from datetime import datetime, timedelta, timezone
from enum import Enum
from types import SimpleNamespace
from typing import Annotated

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from fastapi import Depends, HTTPException, Request, Security, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
import jwt
from jwt.exceptions import (
    ExpiredSignatureError,
    InvalidSignatureError,
    InvalidTokenError,
    MissingRequiredClaimError,
)
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.redis import redis_manager
from app.core.database import get_db
from app.db.models.auth_security import UserSession
from app.db.models.organization import Organization, OrganizationMembership
from app.db.models.user import User

logger = logging.getLogger("hiringwala.security")
settings = get_settings()
security_scheme = HTTPBearer(auto_error=False)

# Argon2id password hasher (OWASP recommended standard)
_ph = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=4)


# ── Role & Permission Definitions ──────────────────────────────────────────
class PlatformRole(str, Enum):
    CANDIDATE = "candidate"
    RECRUITER = "recruiter"
    ADMIN = "admin"


class OrgRole(str, Enum):
    OWNER = "owner"
    ADMIN = "admin"
    RECRUITER = "recruiter"
    HIRING_MANAGER = "hiring_manager"


# Granular permissions mapped to organization roles
ORG_ROLE_PERMISSIONS: dict[str, set[str]] = {
    OrgRole.OWNER.value: {
        "manage_organization",
        "manage_organization_branding",
        "manage_members",
        "manage_settings",
        "manage_jobs",
        "manage_offers",
        "evaluate_interviews",
        "view_candidates",
        "view_rankings",
        "reverse_application_decisions",
        "delete_jobs",
    },
    OrgRole.ADMIN.value: {
        "manage_organization_branding",
        "manage_members",
        "manage_settings",
        "manage_jobs",
        "manage_offers",
        "evaluate_interviews",
        "view_candidates",
        "view_rankings",
        "reverse_application_decisions",
        "delete_jobs",
    },
    OrgRole.RECRUITER.value: {
        "manage_jobs",
        "manage_offers",
        "evaluate_interviews",
        "view_candidates",
        "view_rankings",
    },
    OrgRole.HIRING_MANAGER.value: {
        "view_jobs",
        "view_candidates",
        "evaluate_interviews",
        "view_rankings",
    },
}

# ── Distributed & In-Memory Token Revocation Store ──────────────────────────
# Defense-in-depth: Local memory cache stores identifier -> expiration_timestamp
_LOCAL_REVOKED_TOKENS: dict[str, float] = {}
_REVOKED_TOKENS: set[str] = set()  # Backwards compatibility alias


def get_token_identifier(token: str, payload: dict | None = None) -> str:
    """Derives a secure, privacy-preserving identifier for token revocation.
    Never persists raw JWT tokens, user claims, or passwords.
    - If payload has 'jti', returns 'jti:{jti}'.
    - If token is a standard JWT with signature, returns 'sig:{sha256(signature)}'.
    - Otherwise returns 'hash:{sha256(token)}'.
    """
    if payload and payload.get("jti"):
        return f"jti:{payload['jti']}"

    cleaned = token.strip()
    parts = cleaned.split(".")
    if len(parts) == 3:
        try:
            unverified_payload = jwt.decode(cleaned, options={"verify_signature": False})
            if unverified_payload.get("jti"):
                return f"jti:{unverified_payload['jti']}"
        except Exception:
            pass
        sig_hash = hashlib.sha256(parts[2].encode("utf-8")).hexdigest()
        return f"sig:{sig_hash}"

    token_hash = hashlib.sha256(cleaned.encode("utf-8")).hexdigest()
    return f"hash:{token_hash}"


def _is_strict_revocation() -> bool:
    """Enforces fail-closed revocation policy when strict mode is enabled or in production."""
    return bool(getattr(settings, "auth_strict_revocation", True)) or (
        (getattr(settings, "app_env", "") or "").strip().lower() == "production"
    )


async def revoke_token_async(token: str, payload: dict | None = None) -> bool:
    """Revokes a JWT token across distributed instances by storing its secure identifier
    in Redis with a TTL equal to its remaining validity period.
    Also caches locally for instant lookups and defense-in-depth.
    """
    cleaned = token.strip()
    identifier = get_token_identifier(cleaned, payload)

    exp = payload.get("exp") if payload else None
    if not exp:
        parts = cleaned.split(".")
        if len(parts) == 3:
            try:
                p_data = jwt.decode(cleaned, options={"verify_signature": False})
                exp = p_data.get("exp")
            except Exception:
                pass

    now = time.time()
    ttl = int(exp - now) if exp else settings.access_token_expire_minutes * 60
    if ttl <= 0:
        ttl = 60

    # 1. Update in-memory local cache
    _LOCAL_REVOKED_TOKENS[identifier] = now + ttl
    _REVOKED_TOKENS.add(identifier)
    parts = cleaned.split(".")
    if len(parts) == 3:
        _REVOKED_TOKENS.add(parts[2])

    # 2. Persist in Redis
    try:
        client = redis_manager.get_client()
        if client is None and redis_manager.is_connected:
            client = await redis_manager.connect()
        if client is not None:
            redis_key = f"{settings.auth_revocation_prefix}{identifier}"
            await client.set(redis_key, "1", ex=ttl)
            logger.info("Persisted token revocation in Redis for %s (TTL: %ds)", identifier, ttl)
            return True
    except Exception as exc:
        logger.warning("Failed to persist token revocation in Redis: %s", exc)
        if _is_strict_revocation():
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Authentication service temporarily unavailable: Unable to persist token revocation.",
            )
    return True


async def is_token_revoked_async(token: str, payload: dict | None = None) -> bool:
    """Asynchronously checks whether a token has been revoked across distributed instances.
    Checks:
    1. Local memory cache (fastest)
    2. Shared Redis revocation store
    Handles Redis outages according to settings.auth_strict_revocation.
    """
    cleaned = token.strip()
    identifier = get_token_identifier(cleaned, payload)
    now = time.time()

    # 1. Local check
    if identifier in _LOCAL_REVOKED_TOKENS:
        if now <= _LOCAL_REVOKED_TOKENS[identifier]:
            return True
        else:
            _LOCAL_REVOKED_TOKENS.pop(identifier, None)

    parts = cleaned.split(".")
    if len(parts) == 3 and parts[2] in _REVOKED_TOKENS:
        return True

    # 2. Redis check
    client = redis_manager.get_client()
    if client is None and redis_manager.is_connected:
        try:
            client = await redis_manager.connect()
        except Exception:
            client = None

    if client is not None:
        try:
            redis_key = f"{settings.auth_revocation_prefix}{identifier}"
            exists = await client.exists(redis_key)
            if exists:
                _LOCAL_REVOKED_TOKENS[identifier] = now + 300
                return True
            return False
        except Exception as exc:
            logger.warning("Redis error checking token revocation: %s", exc)
            if _is_strict_revocation():
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="Authentication service temporarily unavailable: Unable to verify revocation status.",
                )
            return False
    else:
        # Redis not reachable or disabled
        if _is_strict_revocation():
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Authentication service temporarily unavailable: Revocation service offline in strict mode.",
            )
        return False


def revoke_token(token: str, payload: dict | None = None) -> None:
    """Synchronous revocation helper for logout and non-async callers.
    Updates local memory cache and safely syncs to Redis.
    """
    cleaned = token.strip()
    identifier = get_token_identifier(cleaned, payload)
    now = time.time()
    ttl = settings.access_token_expire_minutes * 60
    if payload and payload.get("exp"):
        ttl = max(60, int(payload["exp"] - now))

    _LOCAL_REVOKED_TOKENS[identifier] = now + ttl
    _REVOKED_TOKENS.add(identifier)
    parts = cleaned.split(".")
    if len(parts) == 3:
        _REVOKED_TOKENS.add(parts[2])

    try:
        loop = asyncio.get_running_loop()
        loop.create_task(revoke_token_async(cleaned, payload))
    except RuntimeError:
        try:
            asyncio.run(revoke_token_async(cleaned, payload))
        except Exception as exc:
            logger.debug("Sync revocation Redis dispatch bypassed: %s", exc)


def is_token_revoked(token: str, payload: dict | None = None) -> bool:
    """Synchronous check for token revocation.
    Checks in-memory cache and attempts Redis check if outside active event loop.
    """
    cleaned = token.strip()
    identifier = get_token_identifier(cleaned, payload)
    now = time.time()

    if identifier in _LOCAL_REVOKED_TOKENS:
        if now <= _LOCAL_REVOKED_TOKENS[identifier]:
            return True
        else:
            _LOCAL_REVOKED_TOKENS.pop(identifier, None)

    parts = cleaned.split(".")
    if len(parts) == 3 and parts[2] in _REVOKED_TOKENS:
        return True

    client = redis_manager.get_client()
    if client is not None:
        try:
            redis_key = f"{settings.auth_revocation_prefix}{identifier}"
            try:
                asyncio.get_running_loop()
                return False
            except RuntimeError:
                res = asyncio.run(client.exists(redis_key))
                if res:
                    _LOCAL_REVOKED_TOKENS[identifier] = now + 300
                    return True
                return False
        except Exception as exc:
            logger.debug("Sync Redis lookup failed: %s", exc)
            if getattr(settings, "auth_strict_revocation", False):
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="Authentication service temporarily unavailable: Unable to verify revocation status.",
                )
    return False


# ── Password Hashing using Argon2id (OWASP Recommended) & Legacy PBKDF2 ─────
def hash_password(password: str) -> str:
    """Generates an Argon2id password hash (OWASP recommended standard)."""
    return _ph.hash(password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verifies a plain password against Argon2id hash with backward compatibility
    for PBKDF2 and legacy SHA-256 formats.
    """
    if not hashed_password or not plain_password:
        return False

    try:
        if hashed_password.startswith("$argon2"):
            return _ph.verify(hashed_password, plain_password)
        elif hashed_password.startswith("pbkdf2:sha256:"):
            parts = hashed_password.split("$")
            header = parts[0]  # pbkdf2:sha256:100000
            iterations = int(header.split(":")[-1])
            salt = parts[1]
            stored_key = parts[2]
            key = hashlib.pbkdf2_hmac("sha256", plain_password.encode("utf-8"), salt.encode("utf-8"), iterations)
            return secrets.compare_digest(key.hex(), stored_key)
        else:
            # Fallback simple sha256 for legacy migration compatibility
            return secrets.compare_digest(
                hashlib.sha256(plain_password.encode("utf-8")).hexdigest(),
                hashed_password,
            )
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False
    except Exception:
        return False


# ── RFC 7519 JSON Web Token (PyJWT HS256 Standard Implementation) ───────────
def _b64_url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("utf-8").rstrip("=")


def _b64_url_decode(data: str) -> bytes:
    padding = "=" * ((4 - len(data) % 4) % 4)
    return base64.urlsafe_b64decode(data + padding)


async def revoke_jti_async(jti: str | None, ttl_seconds: int | None = None) -> bool:
    """Revokes a JWT token ID (JTI) across distributed instances."""
    if not jti or not str(jti).strip():
        return True
    identifier = f"jti:{str(jti).strip()}"
    now = time.time()
    ttl = max(60, int(ttl_seconds or settings.refresh_token_expire_days * 86400))

    _LOCAL_REVOKED_TOKENS[identifier] = now + ttl
    _REVOKED_TOKENS.add(identifier)

    try:
        client = redis_manager.get_client()
        if client is None and redis_manager.is_connected:
            client = await redis_manager.connect()
        if client is not None:
            redis_key = f"{settings.auth_revocation_prefix}{identifier}"
            await client.set(redis_key, "1", ex=ttl)
            return True
    except Exception as exc:
        logger.warning("Failed to persist JTI revocation in Redis: %s", exc)
        if _is_strict_revocation():
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Authentication service temporarily unavailable: Unable to persist token revocation.",
            )
    return True


def parse_device_label(user_agent: str | None) -> str:
    """Parses a compact, safe human-readable device/browser label from User-Agent."""
    ua = (user_agent or "").strip()
    if not ua:
        return "Web Browser"
    ua_l = ua.lower()

    browser = "Browser"
    if "edg/" in ua_l:
        browser = "Microsoft Edge"
    elif "chrome/" in ua_l and "chromium" not in ua_l:
        browser = "Google Chrome"
    elif "firefox/" in ua_l:
        browser = "Mozilla Firefox"
    elif "safari/" in ua_l and "chrome/" not in ua_l:
        browser = "Safari"
    elif "testclient" in ua_l or "httpx" in ua_l or "python-requests" in ua_l:
        browser = "API Client"
    elif "curl" in ua_l:
        browser = "cURL Client"

    platform = "Unknown Device"
    if "iphone" in ua_l or "ipad" in ua_l:
        platform = "iOS"
    elif "android" in ua_l:
        platform = "Android"
    elif "windows" in ua_l:
        platform = "Windows"
    elif "mac os x" in ua_l or "macintosh" in ua_l:
        platform = "macOS"
    elif "linux" in ua_l:
        platform = "Linux"

    if platform == "Unknown Device":
        return browser
    return f"{browser} on {platform}"


def create_access_token(
    user_id: str | uuid.UUID,
    role: str,
    email: str,
    organization_id: str | uuid.UUID | None = None,
    expires_delta: timedelta | None = None,
    jti: str | None = None,
    session_id: str | uuid.UUID | None = None,
    min_iat_us: int | None = None,
) -> str:
    """Creates a short-lived (60 min) signed PyJWT access token with unique JTI."""
    now_float = time.time()
    now_us = int(now_float * 1_000_000)
    if min_iat_us is not None and now_us <= min_iat_us:
        now_us = min_iat_us + 1
    now = max(int(now_float), now_us // 1_000_000)
    expire = now + int((expires_delta or timedelta(minutes=settings.access_token_expire_minutes)).total_seconds())

    token_id = jti or str(uuid.uuid4())
    payload = {
        "jti": token_id,
        "sub": str(user_id),
        "role": role,
        "email": email,
        "org_id": str(organization_id) if organization_id else None,
        "type": "access",
        "iat": now,
        "iat_us": now_us,
        "exp": expire,
    }
    if session_id:
        payload["sid"] = str(session_id)
    return jwt.encode(payload, settings.secret_key, algorithm=settings.algorithm)


def create_refresh_token(
    user_id: str | uuid.UUID,
    role: str,
    email: str,
    organization_id: str | uuid.UUID | None = None,
    expires_delta: timedelta | None = None,
    jti: str | None = None,
    session_id: str | uuid.UUID | None = None,
    min_iat_us: int | None = None,
) -> str:
    """Creates a long-lived (7 days) rotatable PyJWT refresh token with unique JTI."""
    now_float = time.time()
    now_us = int(now_float * 1_000_000)
    if min_iat_us is not None and now_us <= min_iat_us:
        now_us = min_iat_us + 1
    now = max(int(now_float), now_us // 1_000_000)
    expire = now + int((expires_delta or timedelta(days=settings.refresh_token_expire_days)).total_seconds())

    token_id = jti or str(uuid.uuid4())
    payload = {
        "jti": token_id,
        "sub": str(user_id),
        "role": role,
        "email": email,
        "org_id": str(organization_id) if organization_id else None,
        "type": "refresh",
        "iat": now,
        "iat_us": now_us,
        "exp": expire,
    }
    if session_id:
        payload["sid"] = str(session_id)
    return jwt.encode(payload, settings.secret_key, algorithm=settings.algorithm)


def _decode_and_validate_jwt_claims(token: str, expected_type: str | None = None) -> dict:
    """Decodes JWT signature, validates expiration, required claims, and token type."""
    cleaned_token = token.strip()
    try:
        payload = jwt.decode(
            cleaned_token,
            settings.secret_key,
            algorithms=[settings.algorithm],
            options={"require": ["exp", "sub"]},
        )
    except ExpiredSignatureError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token has expired. Please log in again.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    except InvalidSignatureError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token signature",
            headers={"WWW-Authenticate": "Bearer"},
        )
    except MissingRequiredClaimError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Token missing required subject claim: {exc.claim}",
            headers={"WWW-Authenticate": "Bearer"},
        )
    except InvalidTokenError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Malformed token format",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # 1. Independent Expiration Check (expired tokens rejected independently of revocation store)
    exp = payload.get("exp")
    if exp and time.time() > exp:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token has expired. Please log in again.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user_id = payload.get("sub")
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token missing subject claim",
            headers={"WWW-Authenticate": "Bearer"},
        )

    token_type = payload.get("type")
    if expected_type == "access":
        if token_type == "refresh":
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Refresh token cannot be used as an access token.",
                headers={"WWW-Authenticate": "Bearer"},
            )
        if token_type != "access":
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid token type. Expected 'access' token.",
                headers={"WWW-Authenticate": "Bearer"},
            )
    elif expected_type and token_type != expected_type:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Invalid token type. Expected '{expected_type}' token.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return payload


def verify_token_payload(token: str, expected_type: str | None = None) -> dict:
    """Synchronous JWT verification for sync contexts and unit tests.
    Async request handlers must use verify_token_payload_async or authenticate_access_token.
    """
    cleaned_token = token.strip()
    payload = _decode_and_validate_jwt_claims(cleaned_token, expected_type=expected_type)

    if is_token_revoked(cleaned_token, payload):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token has been revoked. Please log in again.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return payload


async def verify_token_payload_async(token: str, expected_type: str | None = "access") -> dict:
    """Asynchronously verifies JWT signature, expiration, token type, and distributed Redis revocation."""
    cleaned_token = token.strip()
    payload = _decode_and_validate_jwt_claims(cleaned_token, expected_type=expected_type)

    if await is_token_revoked_async(cleaned_token, payload):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token has been revoked. Please log in again.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return payload


def validate_token_session_and_floor(db: Session, user: User, payload: dict) -> UserSession | None:
    """Validates global user token cutoff (`tokens_valid_after`) and per-session (`sid`) status."""
    valid_after = getattr(user, "tokens_valid_after", None)
    if valid_after is not None:
        if valid_after.tzinfo is None:
            valid_after = valid_after.replace(tzinfo=timezone.utc)
        valid_after_us = int(valid_after.timestamp() * 1_000_000)
        iat_us = payload.get("iat_us")
        if iat_us is not None:
            if int(iat_us) < valid_after_us:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Session has been invalidated. Please log in again.",
                    headers={"WWW-Authenticate": "Bearer"},
                )
        else:
            iat = payload.get("iat")
            if iat is not None and float(iat) < valid_after.timestamp():
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Session has been invalidated. Please log in again.",
                    headers={"WWW-Authenticate": "Bearer"},
                )

    sid = payload.get("sid")
    if not sid:
        return None

    try:
        sid_uuid = uuid.UUID(str(sid).strip())
    except (ValueError, TypeError):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid session identifier in token.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    session_row = (
        db.query(UserSession)
        .filter(UserSession.id == sid_uuid, UserSession.user_id == user.id)
        .populate_existing()
        .first()
    )
    if not session_row or session_row.revoked_at is not None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session has been revoked. Please log in again.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    now_utc = datetime.now(timezone.utc)
    if session_row.expires_at is not None:
        exp_dt = session_row.expires_at
        if exp_dt.tzinfo is None:
            exp_dt = exp_dt.replace(tzinfo=timezone.utc)
        if exp_dt < now_utc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Session has expired. Please log in again.",
                headers={"WWW-Authenticate": "Bearer"},
            )

    return session_row


async def authenticate_access_token(token: str, db: Session) -> User:
    """Shared async authentication helper enforcing access-token-only validation,
    async Redis revocation, session tracking, user lookup, and active status verification.
    """
    if not token or not token.strip():
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required. Please provide a Bearer token.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    payload = await verify_token_payload_async(token.strip(), expected_type="access")
    user_id_str = payload.get("sub")

    try:
        user_uuid = uuid.UUID(user_id_str)
    except (ValueError, TypeError):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Malformed user ID in token payload",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user = db.query(User).filter(User.id == user_uuid).first()
    if not user:
        email = payload.get("email")
        if email:
            user = db.query(User).filter(func.lower(User.email) == email.strip().lower()).first()

    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found in system",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account has been deactivated",
        )

    session_row = validate_token_session_and_floor(db, user, payload)
    if session_row is not None:
        try:
            client = redis_manager.get_client()
            if client is not None:
                await client.set(
                    f"auth:session:last_active:{session_row.id}",
                    datetime.now(timezone.utc).isoformat(),
                    ex=max(3600, settings.refresh_token_expire_days * 86400),
                )
        except Exception:
            pass

    return user


# ── User & Role Authentication Dependencies ─────────────────────────────────
async def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Security(security_scheme)],
    db: Annotated[Session, Depends(get_db)],
) -> User:
    if not credentials or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required. Please provide a Bearer token.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return await authenticate_access_token(credentials.credentials.strip(), db)


def require_role(*allowed_roles: str):
    """Enforces that the user has one of the required platform roles.
    Maps 'hr' synonym to 'recruiter' and vice versa.
    Platform 'admin' is always granted access.
    """
    def role_checker(current_user: Annotated[User, Depends(get_current_user)]) -> User:
        user_role = current_user.role.lower()
        allowed = [r.lower() for r in allowed_roles]

        if "hr" in allowed and "recruiter" not in allowed:
            allowed.append("recruiter")
        if "recruiter" in allowed and "hr" not in allowed:
            allowed.append("hr")

        if user_role not in allowed and user_role != "admin":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Access denied. Requires one of roles: {list(allowed_roles)}. Your role is '{current_user.role}'.",
            )
        return current_user

    return role_checker


def require_candidate(
    current_user: Annotated[User, Depends(require_role("candidate", "admin"))],
) -> User:
    """Convenience dependency guaranteeing the current user is a candidate or system admin."""
    return current_user


# ── Multi-Tenant Organization Membership & Role Resolution ───────────────────
def parse_requested_organization_id(request: Request | None) -> uuid.UUID | None:
    """Extracts and validates X-Organization-Id header or organization_id query parameter.
    Raises HTTP 400 when supplied with a malformed UUID.
    """
    if request is None:
        return None

    requested_org_id = (
        request.headers.get("x-organization-id")
        or request.headers.get("X-Organization-Id")
        or request.query_params.get("organization_id")
    )
    if not requested_org_id:
        return None

    try:
        return uuid.UUID(requested_org_id.strip())
    except (ValueError, TypeError):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid X-Organization-Id header format. Must be a valid UUID.",
        )


def _extract_token_org_id(request: Request | None) -> tuple[bool, uuid.UUID | None]:
    """Extracts and validates an optional 'org_id' claim from the Bearer access token.

    Returns ``(has_org_claim, parsed_uuid)``. If the token has a non-empty ``org_id``
    that is not a valid UUID, returns ``(True, None)``.
    """
    if request is None:
        return False, None
    auth_header = request.headers.get("Authorization")
    if not auth_header:
        return False, None
    scheme, _, param = auth_header.strip().partition(" ")
    if scheme.lower() != "bearer" or not param.strip():
        return False, None
    try:
        jwt_payload = _decode_and_validate_jwt_claims(param.strip(), expected_type="access")
    except HTTPException:
        return False, None
    raw_org_id = jwt_payload.get("org_id") if isinstance(jwt_payload, dict) else None
    if not raw_org_id:
        return False, None
    try:
        return True, uuid.UUID(str(raw_org_id).strip())
    except (ValueError, TypeError):
        return True, None


def _resolve_membership_for_org(
    db: Session,
    current_user: User,
    org_uuid: uuid.UUID,
) -> OrganizationMembership:
    """Resolves membership in ``org_uuid`` or creates transient admin context if org exists."""
    membership = (
        db.query(OrganizationMembership)
        .filter(
            OrganizationMembership.user_id == current_user.id,
            OrganizationMembership.organization_id == org_uuid,
        )
        .first()
    )
    if membership:
        return membership
    if current_user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"You do not have membership in organization '{org_uuid}'.",
        )
    org = db.query(Organization).filter(Organization.id == org_uuid).first()
    if not org:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Target organization '{org_uuid}' not found.",
        )
    # Do not assign ORM relationship `.organization = org` on an unsaved OrganizationMembership,
    # as SQLAlchemy's save-update cascade would attach it to db.new and persist/dirty the session.
    return SimpleNamespace(
        id=None,
        organization_id=org.id,
        user_id=current_user.id,
        role="admin",
        job_title="Platform Administrator",
        organization=org,
        settings={},
    )


def get_current_recruiter_membership(
    request: Request,
    current_user: Annotated[User, Depends(require_role("recruiter", "hr", "hiring_manager", "admin"))],
    db: Annotated[Session, Depends(get_db)],
) -> tuple[User, OrganizationMembership | None]:
    """Ensures deterministic, validated active organization context for HR/recruiter/admin callers.

    Precedence:
    1. Explicit ``X-Organization-Id`` header or ``organization_id`` query param (400 if malformed).
    2. Validated JWT ``org_id`` claim (never falls back to another org if invalid/unauthorized).
    3. Single-organization membership auto-resolution; fails closed (400) if the user has
       multiple organizations with no explicit or token organization context.
    """
    org_uuid = parse_requested_organization_id(request)
    if org_uuid is not None:
        return current_user, _resolve_membership_for_org(db, current_user, org_uuid)

    has_org_claim, token_org_uuid = _extract_token_org_id(request)
    if has_org_claim:
        if token_org_uuid is None:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Invalid organization claim in access token.",
            )
        return current_user, _resolve_membership_for_org(db, current_user, token_org_uuid)

    memberships = (
        db.query(OrganizationMembership)
        .filter(OrganizationMembership.user_id == current_user.id)
        .order_by(OrganizationMembership.created_at.asc(), OrganizationMembership.id.asc())
        .limit(2)
        .all()
    )
    if len(memberships) == 1:
        return current_user, memberships[0]
    if len(memberships) > 1:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Multiple organization memberships found. Please specify an active organization via X-Organization-Id.",
        )

    if current_user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You are not associated with any organization. Please contact your company administrator.",
        )

    return current_user, None


def require_org_role(*allowed_roles: str):
    """Enforces that the current user possesses one of the specified roles
    within their active organization (e.g. 'owner', 'admin', 'recruiter', 'hiring_manager').
    Platform admin always bypasses.
    """
    def org_role_checker(
        recruiter_ctx: Annotated[tuple[User, OrganizationMembership], Depends(get_current_recruiter_membership)],
    ) -> tuple[User, OrganizationMembership]:
        user, membership = recruiter_ctx
        if user.role == "admin":
            return user, membership

        user_org_role = (membership.role or "recruiter").lower()
        allowed = [r.lower() for r in allowed_roles]

        if user_org_role not in allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Action requires organization role in {allowed}. Your organization role is '{user_org_role}'.",
            )
        return user, membership

    return org_role_checker


def require_org_permission(permission: str):
    """Enforces that the current user's organization role grants the specified permission."""
    def permission_checker(
        recruiter_ctx: Annotated[tuple[User, OrganizationMembership], Depends(get_current_recruiter_membership)],
    ) -> tuple[User, OrganizationMembership]:
        user, membership = recruiter_ctx
        if user.role == "admin":
            return user, membership

        user_org_role = (membership.role or "recruiter").lower()
        granted_permissions = ORG_ROLE_PERMISSIONS.get(user_org_role, set())

        if permission not in granted_permissions:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Permission '{permission}' denied for organization role '{user_org_role}'.",
            )
        return user, membership

    return permission_checker


def resolve_active_recruiter_membership(
    user: User,
    db: Session,
    request: Request | None = None,
) -> OrganizationMembership | None:
    """Resolves the single active OrganizationMembership for an HR/recruiter/hiring_manager user.
    Precedence:
    1. Explicit 'X-Organization-Id' header or 'organization_id' query param (400 on malformed UUID).
    2. Verified JWT 'org_id' claim when no explicit header/query org is provided.
    3. User's deterministic primary OrganizationMembership ordered by (created_at, id).
    Returns None for candidates or non-recruiter roles even if unrelated memberships exist.
    """
    if user.role not in ("hr", "recruiter", "hiring_manager"):
        return None

    org_uuid = parse_requested_organization_id(request)
    if org_uuid is not None:
        return (
            db.query(OrganizationMembership)
            .filter(
                OrganizationMembership.user_id == user.id,
                OrganizationMembership.organization_id == org_uuid,
            )
            .first()
        )

    has_org_claim, token_org_uuid = _extract_token_org_id(request)
    if has_org_claim:
        if token_org_uuid is None:
            return None
        return (
            db.query(OrganizationMembership)
            .filter(
                OrganizationMembership.user_id == user.id,
                OrganizationMembership.organization_id == token_org_uuid,
            )
            .first()
        )

    return (
        db.query(OrganizationMembership)
        .filter(OrganizationMembership.user_id == user.id)
        .order_by(OrganizationMembership.created_at.asc(), OrganizationMembership.id.asc())
        .first()
    )


def is_authorized_org_user(
    user: User,
    target_org_id: uuid.UUID | None,
    db: Session,
    request: Request | None = None,
    required_permissions: tuple[str, ...] | set[str] = (),
) -> bool:
    """Checks whether `user` is authorized for `target_org_id` under their active org context.
    Explicitly validates any supplied X-Organization-Id / organization_id header before
    applying the global platform-admin authorization rule.
    """
    if user.role not in ("hr", "recruiter", "hiring_manager", "admin"):
        return False

    # Validate explicit org header even for platform admins so malformed UUIDs consistently return 400.
    parse_requested_organization_id(request)

    if user.role == "admin":
        return True

    if target_org_id is None:
        return False

    membership = resolve_active_recruiter_membership(user=user, db=db, request=request)
    if not membership or membership.organization_id != target_org_id:
        return False

    if required_permissions:
        granted = ORG_ROLE_PERMISSIONS.get((membership.role or "").lower(), set())
        if not (granted & set(required_permissions)):
            return False

    return True

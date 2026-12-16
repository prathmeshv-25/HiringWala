import asyncio
import time
import uuid
from datetime import timedelta
import pytest
from fastapi import HTTPException, status
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.core.redis import redis_manager
from app.core.security import (
    create_access_token,
    create_refresh_token,
    get_token_identifier,
    hash_password,
    is_token_revoked_async,
    revoke_token_async,
    verify_password,
    verify_token_payload,
)
from app.db.models.user import User

settings = get_settings()


@pytest.mark.security
def test_argon2id_hashing_and_multi_format_verification():
    """Verifies that Argon2id is the primary hashing algorithm while preserving
    transparent backward compatibility with PBKDF2 and legacy SHA-256 hashes.
    """
    password = "StrongPassword@2026!"

    # 1. New hashes use Argon2id format
    argon2_hash = hash_password(password)
    assert argon2_hash.startswith("$argon2id$")
    assert verify_password(password, argon2_hash) is True
    assert verify_password("WrongPassword!", argon2_hash) is False

    # 2. PBKDF2 backward compatibility
    import hashlib, secrets
    salt = secrets.token_hex(16)
    key = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 100_000)
    pbkdf2_hash = f"pbkdf2:sha256:100000${salt}${key.hex()}"
    assert verify_password(password, pbkdf2_hash) is True
    assert verify_password("WrongPassword!", pbkdf2_hash) is False

    # 3. Legacy SHA-256 fallback compatibility
    sha256_hash = hashlib.sha256(password.encode("utf-8")).hexdigest()
    assert verify_password(password, sha256_hash) is True
    assert verify_password("WrongPassword!", sha256_hash) is False


@pytest.mark.security
def test_pyjwt_token_creation_and_60min_expiration():
    """Verifies that PyJWT generates standard RFC 7519 tokens with 60 min access token TTL."""
    user_id = uuid.uuid4()
    email = "jwt.test@hiringwala.com"

    token = create_access_token(user_id=user_id, role="candidate", email=email)
    payload = verify_token_payload(token)

    assert payload["sub"] == str(user_id)
    assert payload["email"] == email
    assert payload["role"] == "candidate"
    assert payload["type"] == "access"
    assert "jti" in payload

    # Expiry must be approximately 60 minutes (3600 seconds) from now
    now = int(time.time())
    ttl = payload["exp"] - now
    assert 3500 <= ttl <= 3600


@pytest.mark.security
def test_refresh_token_creation_and_type_enforcement(client: TestClient, db):
    """Verifies that refresh tokens are valid for 7 days, contain type='refresh',
    and CANNOT be used as access tokens against protected API endpoints.
    """
    user_id = uuid.uuid4()
    user = User(
        id=user_id,
        email="refreshtest@hiringwala.com",
        full_name="Refresh Test User",
        role="candidate",
        password_hash=hash_password("Password@123"),
        is_active=True,
    )
    db.add(user)
    db.commit()

    refresh_token = create_refresh_token(user_id=user_id, role="candidate", email=user.email)
    payload = verify_token_payload(refresh_token)

    assert payload["type"] == "refresh"
    ttl = payload["exp"] - int(time.time())
    assert (7 * 86400 - 100) <= ttl <= (7 * 86400)

    # Attempt to use refresh token on a protected endpoint expecting access token
    resp = client.get("/api/users/me", headers={"Authorization": f"Bearer {refresh_token}"})
    assert resp.status_code == 401
    assert "refresh token cannot be used as an access token" in resp.json()["detail"].lower()


@pytest.mark.security
def test_refresh_token_endpoint_and_rotation(client: TestClient, db):
    """Verifies the /api/auth/refresh endpoint:
    1. Returns new access token + new rotated refresh token.
    2. Revokes the consumed refresh token to prevent replay attacks.
    3. Reusing a revoked refresh token fails with HTTP 401.
    """
    user_id = uuid.uuid4()
    user = User(
        id=user_id,
        email="rotation.test@hiringwala.com",
        full_name="Rotation Test",
        role="candidate",
        password_hash=hash_password("Password@123"),
        is_active=True,
    )
    db.add(user)
    db.commit()

    initial_refresh_token = create_refresh_token(user_id=user_id, role="candidate", email=user.email)

    # Step 1: Exchange refresh token for new access token
    res = client.post("/api/auth/refresh", json={"refresh_token": initial_refresh_token})
    assert res.status_code == 200
    data = res.json()

    assert data["success"] is True
    assert "token" in data
    assert "access_token" in data
    assert "refresh_token" in data
    assert data["token_type"] == "bearer"
    assert data["expires_in"] == 3600

    new_access_token = data["access_token"]
    new_refresh_token = data["refresh_token"]

    assert new_access_token != initial_refresh_token
    assert new_refresh_token != initial_refresh_token

    # Verify new access token works on protected endpoints
    me_res = client.get("/api/users/me", headers={"Authorization": f"Bearer {new_access_token}"})
    assert me_res.status_code == 200
    assert me_res.json()["user"]["email"] == user.email

    # Step 2: Replay attack prevention - attempting to reuse initial_refresh_token must fail!
    replay_res = client.post("/api/auth/refresh", json={"refresh_token": initial_refresh_token})
    assert replay_res.status_code == 401
    assert "revoked" in replay_res.json()["detail"].lower()

    # Step 3: The new refresh token works for the subsequent cycle
    next_res = client.post("/api/auth/refresh", json={"refresh_token": new_refresh_token})
    assert next_res.status_code == 200
    assert next_res.json()["success"] is True


@pytest.mark.security
def test_refresh_endpoint_rejects_access_token(client: TestClient, db):
    """Verifies that an access token cannot be presented to /api/auth/refresh."""
    user_id = uuid.uuid4()
    user = User(
        id=user_id,
        email="access.as.refresh@test.com",
        full_name="Type Check",
        role="candidate",
        password_hash=hash_password("Password@123"),
        is_active=True,
    )
    db.add(user)
    db.commit()

    access_token = create_access_token(user_id=user_id, role="candidate", email=user.email)

    res = client.post("/api/auth/refresh", json={"refresh_token": access_token})
    assert res.status_code == 401
    assert "expected 'refresh' token" in res.json()["detail"].lower()


@pytest.mark.security
def test_logout_revokes_both_access_and_refresh_tokens(client: TestClient, db):
    """Verifies that logging out revokes both the active access token and refresh token."""
    user_id = uuid.uuid4()
    user = User(
        id=user_id,
        email="logout.both@test.com",
        full_name="Logout Test",
        role="candidate",
        password_hash=hash_password("Password@123"),
        is_active=True,
    )
    db.add(user)
    db.commit()

    access_token = create_access_token(user_id=user_id, role="candidate", email=user.email)
    refresh_token = create_refresh_token(user_id=user_id, role="candidate", email=user.email)

    # Perform logout
    logout_res = client.post(
        "/api/auth/logout",
        headers={"Authorization": f"Bearer {access_token}"},
        json={"refresh_token": refresh_token},
    )
    assert logout_res.status_code == 200

    # Access token must now be rejected
    res_access = client.get("/api/users/me", headers={"Authorization": f"Bearer {access_token}"})
    assert res_access.status_code == 401
    assert "revoked" in res_access.json()["detail"].lower()

    # Refresh token must now be rejected
    res_refresh = client.post("/api/auth/refresh", json={"refresh_token": refresh_token})
    assert res_refresh.status_code == 401
    assert "revoked" in res_refresh.json()["detail"].lower()


@pytest.mark.security
def test_strict_revocation_policy_default_and_behavior(monkeypatch):
    """Verifies that auth_strict_revocation defaults to True in production / configuration,
    and fails closed with HTTP 503 during Redis outages.
    """
    assert settings.auth_strict_revocation is True

    token = create_access_token(user_id=uuid.uuid4(), role="candidate", email="strict@test.com")
    payload = verify_token_payload(token)

    async def run_test():
        redis_manager.set_client(None)

        # In strict mode, outage raises 503 Service Unavailable
        with pytest.raises(HTTPException) as exc_info:
            await is_token_revoked_async(token, payload)
        assert exc_info.value.status_code == status.HTTP_503_SERVICE_UNAVAILABLE

    asyncio.run(run_test())

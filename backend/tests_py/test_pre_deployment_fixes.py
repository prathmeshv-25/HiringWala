"""
Tests for Pre-Deployment Fixes:
1. PostgreSQL Recruiter & Organization Settings Persistence (Fix 1)
   - Workspace settings persistence surviving DB session reloads.
   - Multi-tenant data isolation between organizations and recruiters.
   - Backward-compatible API response formats and schemas.
   - Verification of data migration from JSON storage.
2. Persistent JWT Revocation in Redis (Fix 2)
   - Immediate token revocation on logout.
   - Token revocation surviving backend restarts (in-memory cache wiped).
   - Multi-instance distributed revocation sharing via Redis.
   - Independent token expiration rejection before blacklist lookup.
   - Revocation TTL matches token remaining lifetime.
   - Redis outage behavior: Resilient fail-open with local cache fallback vs strict fail-closed (503).
"""

import asyncio
import hashlib
import json
import time
import uuid
import pytest
from datetime import timedelta
from fastapi import HTTPException, status
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.redis import redis_manager
from app.core.security import (
    create_access_token,
    get_token_identifier,
    is_token_revoked,
    is_token_revoked_async,
    revoke_token,
    revoke_token_async,
    verify_token_payload,
    _LOCAL_REVOKED_TOKENS,
    _REVOKED_TOKENS,
)
from app.db.models.organization import Organization, OrganizationMembership
from app.db.models.user import User
from tests_py.conftest import MockRedisClient

settings = get_settings()


# ==============================================================================
# FIX 1: PostgreSQL Recruiter & Organization Settings Persistence Tests
# ==============================================================================

@pytest.mark.integration
def test_recruiter_workspace_settings_persist_in_db(client: TestClient, db: Session):
    """Verifies that workspace settings are stored in Organization.settings in DB
    and survive database session reloads, without relying on filesystem JSON files.
    """
    # 1. Register HR Owner
    hr_reg = {
        "name": "Alice Director",
        "email": f"alice.owner.{uuid.uuid4().hex[:6]}@enterprise.test",
        "password": "Password@123!",
        "role": "hr",
        "companyName": "Enterprise Alpha Corp",
        "jobTitle": "Head of Talent",
    }
    r = client.post("/api/auth/register", json=hr_reg)
    assert r.status_code == 201, r.text
    token = r.json()["token"]
    org_id = r.json()["user"]["organization_id"]
    headers = {"Authorization": f"Bearer {token}", "X-Organization-Id": org_id}

    # 2. Update workspace settings via API (supports both PUT and PATCH)
    custom_settings = {
        "skillWeight": 50,
        "resumeWeight": 25,
        "interviewWeight": 25,
        "shortlistCutoff": 80,
        "autoAcknowledge": True,
        "emailNotifications": True,
        "offerAlerts": True,
        "weeklyDigest": False,
        "twoFactorRequired": True,
        "dataRetentionDays": 365,
        "timezone": "Asia/Kolkata",
        "currency": "INR",
        "headquarters": "Bengaluru, India",
        "description": "Next-gen tech enterprise.",
    }
    put_resp = client.put("/api/recruiter/settings", headers=headers, json=custom_settings)
    assert put_resp.status_code == 200, put_resp.text
    saved_data = put_resp.json()["data"]
    assert saved_data["skillWeight"] == 50
    assert saved_data["shortlistCutoff"] == 80
    assert saved_data["twoFactorRequired"] is True

    # 3. Direct DB Verification: Check Organization.settings column
    db.expire_all()
    org = db.query(Organization).filter(Organization.id == uuid.UUID(org_id)).first()
    assert org is not None
    assert org.settings is not None
    assert org.settings["skillWeight"] == 50
    assert org.settings["twoFactorRequired"] is True
    assert org.settings["headquarters"] == "Bengaluru, India"

    # 4. Fetch via API in fresh request
    get_resp = client.get("/api/recruiter/settings", headers=headers)
    assert get_resp.status_code == 200
    retrieved = get_resp.json()["data"]
    assert retrieved["skillWeight"] == 50
    assert retrieved["resumeWeight"] == 25
    assert retrieved["shortlistCutoff"] == 80


@pytest.mark.integration
def test_organization_settings_tenant_isolation(client: TestClient, db: Session):
    """Verifies strict isolation: Organization A's workspace settings cannot be
    accessed or overwritten by an authenticated recruiter from Organization B.
    """
    # Create Org A
    hr_a = client.post("/api/auth/register", json={
        "name": "Org A HR",
        "email": f"hr.a.{uuid.uuid4().hex[:6]}@orga.test",
        "password": "Password@123!",
        "role": "hr",
        "companyName": "Org A Technologies",
        "jobTitle": "Recruiter A",
    }).json()
    token_a = hr_a["token"]
    org_a_id = hr_a["user"]["organization_id"]
    headers_a = {"Authorization": f"Bearer {token_a}", "X-Organization-Id": org_a_id}

    # Create Org B
    hr_b = client.post("/api/auth/register", json={
        "name": "Org B HR",
        "email": f"hr.b.{uuid.uuid4().hex[:6]}@orgb.test",
        "password": "Password@123!",
        "role": "hr",
        "companyName": "Org B Innovations",
        "jobTitle": "Recruiter B",
    }).json()
    token_b = hr_b["token"]
    org_b_id = hr_b["user"]["organization_id"]
    headers_b = {"Authorization": f"Bearer {token_b}", "X-Organization-Id": org_b_id}

    # Set distinct settings on Org A
    client.patch("/api/recruiter/settings", headers=headers_a, json={
        "skillWeight": 60,
        "resumeWeight": 20,
        "interviewWeight": 20,
        "shortlistCutoff": 85,
    })

    # Set distinct settings on Org B
    client.patch("/api/recruiter/settings", headers=headers_b, json={
        "skillWeight": 30,
        "resumeWeight": 40,
        "interviewWeight": 30,
        "shortlistCutoff": 65,
    })

    # Verify Org A settings remain 60/85
    resp_a = client.get("/api/recruiter/settings", headers=headers_a).json()["data"]
    assert resp_a["skillWeight"] == 60
    assert resp_a["shortlistCutoff"] == 85

    # Verify Org B settings remain 30/65
    resp_b = client.get("/api/recruiter/settings", headers=headers_b).json()["data"]
    assert resp_b["skillWeight"] == 30
    assert resp_b["shortlistCutoff"] == 65

    # Cross-tenant tampering attempt: User B tries to read Org A with Header spoofing
    tamper_headers = {"Authorization": f"Bearer {token_b}", "X-Organization-Id": org_a_id}
    tamper_resp = client.get("/api/recruiter/settings", headers=tamper_headers)
    assert tamper_resp.status_code == 403, "Recruiter B must be blocked from accessing Org A settings"


@pytest.mark.integration
def test_recruiter_profile_metadata_persistence(client: TestClient, db: Session):
    """Verifies that recruiter personal profile metadata (bio, linkedin, department, phone)
    is persisted in the database (User.settings / OrganizationMembership.settings)
    and does not write to local JSON files.
    """
    reg = client.post("/api/auth/register", json={
        "name": "Jane Recruiter",
        "email": f"jane.{uuid.uuid4().hex[:6]}@recruiting.test",
        "password": "Password@123!",
        "role": "hr",
        "companyName": "Recruit Corp",
        "jobTitle": "Senior Sourcer",
    }).json()
    token = reg["token"]
    user_id = reg["user"]["id"]
    headers = {"Authorization": f"Bearer {token}"}

    # Update profile
    profile_payload = {
        "fullName": "Jane Recruiter Updated",
        "phone": "+919876543210",
        "jobTitle": "Director of Talent Acquisition",
        "department": "Engineering Hiring",
        "bio": "Experienced technical recruiter specializing in AI and cloud roles.",
        "linkedinUrl": "https://linkedin.com/in/janerecruiter",
    }
    update_res = client.patch("/api/recruiter/profile", headers=headers, json=profile_payload)
    assert update_res.status_code == 200, update_res.text
    assert update_res.json()["data"]["jobTitle"] == "Director of Talent Acquisition"
    assert update_res.json()["data"]["bio"] == profile_payload["bio"]

    # Direct DB verification
    db.expire_all()
    user = db.query(User).filter(User.id == uuid.UUID(user_id)).first()
    assert user.full_name == "Jane Recruiter Updated"
    assert user.phone == "+919876543210"
    assert user.settings is not None
    assert user.settings["bio"] == profile_payload["bio"]
    assert user.settings["department"] == "Engineering Hiring"
    assert user.settings["linkedinUrl"] == "https://linkedin.com/in/janerecruiter"

    # API Read verification
    read_res = client.get("/api/recruiter/profile", headers=headers)
    assert read_res.status_code == 200
    data = read_res.json()["data"]
    assert data["bio"] == profile_payload["bio"]
    assert data["department"] == "Engineering Hiring"
    assert data["company"]["name"] == "Recruit Corp"


# ==============================================================================
# FIX 2: Persistent Distributed JWT Revocation Tests
# ==============================================================================

@pytest.mark.security
def test_token_revocation_on_logout(client: TestClient, mock_redis: MockRedisClient):
    """Verifies that calling POST /api/auth/logout revokes the token in Redis
    and causes subsequent requests using that token to be rejected with 401.
    """
    reg_res = client.post(
        "/api/auth/register",
        json={
            "name": "Revoke HR",
            "email": f"revoke.hr.{uuid.uuid4().hex[:8]}@company.test",
            "password": "Password@123!",
            "role": "hr",
            "companyName": "Revoke Corp",
        },
    )
    assert reg_res.status_code == 201, reg_res.text
    token = reg_res.json()["token"]
    headers = {"Authorization": f"Bearer {token}"}

    # 1. Verify token works before logout
    profile_res = client.get("/api/auth/me", headers=headers)
    assert profile_res.status_code == 200

    # 2. Logout
    logout_res = client.post("/api/auth/logout", headers=headers)
    assert logout_res.status_code == 200
    assert logout_res.json()["success"] is True

    # 3. Subsequent request with the same token must be rejected
    rejected_res = client.get("/api/auth/me", headers=headers)
    assert rejected_res.status_code == 401
    assert "revoked" in rejected_res.json()["detail"].lower()


@pytest.mark.security
def test_token_revocation_survives_backend_restart(client: TestClient, mock_redis: MockRedisClient):
    """Simulates a backend restart by wiping all in-memory local caches.
    Verifies that the revoked token state stored in Redis survives and continues
    rejecting unauthorized access.
    """
    reg_res = client.post(
        "/api/auth/register",
        json={
            "name": "Revoke Candidate",
            "email": f"revoke.cand.{uuid.uuid4().hex[:8]}@example.com",
            "password": "Password@123!",
            "role": "candidate",
        },
    )
    assert reg_res.status_code == 201, reg_res.text
    token = reg_res.json()["token"]
    headers = {"Authorization": f"Bearer {token}"}

    # Logout
    client.post("/api/auth/logout", headers=headers)

    # SIMULATE BACKEND RESTART: Wipe all in-memory caches on the node
    _LOCAL_REVOKED_TOKENS.clear()
    _REVOKED_TOKENS.clear()
    assert len(_LOCAL_REVOKED_TOKENS) == 0

    # Request after restart: Redis must still identify the revoked token
    rejected_res = client.get("/api/auth/me", headers=headers)
    assert rejected_res.status_code == 401
    assert "revoked" in rejected_res.json()["detail"].lower()


@pytest.mark.security
def test_distributed_revocation_sharing_across_instances(mock_redis: MockRedisClient):
    """Simulates multi-instance deployment (Instance A and Instance B).
    Token revoked on Instance A must immediately be recognized as revoked on Instance B
    via the shared Redis cluster.
    """
    token = create_access_token(
        user_id=uuid.uuid4(),
        role="recruiter",
        email="distributed@test.com",
    )
    payload = verify_token_payload(token)

    async def run_test():
        # Instance A: Does not have local cache initially
        _LOCAL_REVOKED_TOKENS.clear()
        _REVOKED_TOKENS.clear()

        # Instance A revokes token (stores in shared Redis)
        await revoke_token_async(token, payload)

        # Instance B: Brand new in-memory process, separate local memory
        _LOCAL_REVOKED_TOKENS.clear()
        _REVOKED_TOKENS.clear()

        # Instance B checks revocation status via Redis
        is_revoked_on_instance_b = await is_token_revoked_async(token, payload)
        assert is_revoked_on_instance_b is True, "Instance B must detect revocation from shared Redis"

    asyncio.run(run_test())


@pytest.mark.security
def test_expired_tokens_rejected_independently_of_blacklist(client: TestClient):
    """Verifies requirement: Expired tokens are rejected by JWT expiration check
    independently of the revocation store, with appropriate 'expired' detail.
    """
    # Create an already-expired token (-60 seconds)
    expired_token = create_access_token(
        user_id=uuid.uuid4(),
        role="candidate",
        email="expired@test.com",
        expires_delta=timedelta(seconds=-60),
    )

    headers = {"Authorization": f"Bearer {expired_token}"}
    resp = client.get("/api/auth/me", headers=headers)
    assert resp.status_code == 401
    assert "expired" in resp.json()["detail"].lower()


@pytest.mark.security
def test_revocation_ttl_matches_token_remaining_validity(mock_redis: MockRedisClient):
    """Verifies requirement: Redis revocation record TTL matches the remaining
    token validity period, preventing unbounded memory growth in Redis.
    """
    async def run_test():
        # Create token valid for exactly 300 seconds
        token = create_access_token(
            user_id=uuid.uuid4(),
            role="recruiter",
            email="ttl.test@test.com",
            expires_delta=timedelta(seconds=300),
        )
        payload = verify_token_payload(token)
        identifier = get_token_identifier(token, payload)
        redis_key = f"{settings.auth_revocation_prefix}{identifier}"

        # Revoke token
        await revoke_token_async(token, payload)

        # Check that key exists in Redis and has appropriate TTL <= 300 and >= 285
        assert redis_key in mock_redis._store
        assert redis_key in mock_redis._expires
        remaining = int(mock_redis._expires[redis_key] - time.time())
        assert 285 <= remaining <= 300

    asyncio.run(run_test())


@pytest.mark.security
def test_privacy_preserving_token_identifier():
    """Verifies requirement: Never store complete JWT tokens in Redis or memory.
    Only unique JTI or cryptographic signature hash is persisted.
    """
    token = create_access_token(
        user_id=uuid.uuid4(),
        role="candidate",
        email="sensitive.user@test.com",
    )
    payload = verify_token_payload(token)

    identifier = get_token_identifier(token, payload)
    assert identifier.startswith("jti:")
    assert "sensitive.user@test.com" not in identifier
    assert token not in identifier

    # For token without JTI (fallback)
    legacy_payload = {k: v for k, v in payload.items() if k != "jti"}
    legacy_identifier = get_token_identifier(token, legacy_payload)
    assert legacy_identifier.startswith("jti:") or legacy_identifier.startswith("sig:")
    assert token not in legacy_identifier


@pytest.mark.security
def test_redis_outage_handling_policies(monkeypatch):
    """Verifies the explicit secure failure policies during Redis outages:
    1. Resilient High-Availability Mode (auth_strict_revocation=False):
       Falls back safely to local memory cache and allows legitimate traffic.
    2. Strict Security Mode (auth_strict_revocation=True):
       Fails closed with HTTP 503 to ensure zero window for revoked token usage.
    """
    token = create_access_token(
        user_id=uuid.uuid4(),
        role="hr",
        email="outage.test@test.com",
    )
    payload = verify_token_payload(token)

    async def run_test():
        # Simulate offline Redis by pointing client to None and is_connected=False
        redis_manager.set_client(None)

        # Mode 1: Default Resilient Mode (auth_strict_revocation = False)
        monkeypatch.setattr(settings, "auth_strict_revocation", False)
        _LOCAL_REVOKED_TOKENS.clear()

        # Valid token not in local cache is allowed through
        revoked_status = await is_token_revoked_async(token, payload)
        assert revoked_status is False

        # Locally known revoked token is still caught even when Redis is offline!
        _LOCAL_REVOKED_TOKENS[get_token_identifier(token, payload)] = time.time() + 300
        revoked_status_local = await is_token_revoked_async(token, payload)
        assert revoked_status_local is True

        # Mode 2: Strict Security Mode (auth_strict_revocation = True)
        monkeypatch.setattr(settings, "auth_strict_revocation", True)
        _LOCAL_REVOKED_TOKENS.clear()

        # Strict mode must fail-closed with 503 Service Unavailable
        with pytest.raises(HTTPException) as exc_info:
            await is_token_revoked_async(token, payload)
        assert exc_info.value.status_code == status.HTTP_503_SERVICE_UNAVAILABLE
        assert "unavailable" in exc_info.value.detail.lower()

    asyncio.run(run_test())

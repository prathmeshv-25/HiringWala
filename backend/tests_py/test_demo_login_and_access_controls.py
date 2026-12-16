"""
Tests verifying complete removal of demo-login functionality across all environments
while preserving standard candidate/recruiter registration, login, invitation onboarding,
RBAC boundaries, and logout revocation.
"""

import uuid
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.db.models.audit_log import AuditLog
from app.db.models.organization import OrganizationMembership
from app.db.models.user import User
from app.main import app


def _collect_app_route_paths() -> set[str]:
    paths: set[str] = set(app.openapi().get("paths", {}).keys())

    def _walk(routes):
        for route in routes:
            if hasattr(route, "path"):
                paths.add(route.path)
            if hasattr(route, "routes"):
                _walk(route.routes)

    _walk(app.routes)
    return paths


@pytest.mark.security
def test_demo_login_endpoint_completely_removed(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
):
    """POST /api/auth/demo-login must return 404 across every environment, never issue JWTs,
    and never be registered in FastAPI routes.
    """
    route_paths = _collect_app_route_paths()
    assert len(route_paths) > 20
    assert "/api/auth/demo-login" not in route_paths
    assert "/auth/demo-login" not in route_paths
    assert all("demo-login" not in path.lower() for path in route_paths)

    for env in ("development", "testing", "staging", "production"):
        monkeypatch.setenv("APP_ENV", env)
        for payload in (
            {"role": "hr"},
            {"role": "candidate"},
            {"role": "admin"},
        ):
            resp = client.post("/api/auth/demo-login", json=payload)
            assert resp.status_code == 404, f"Expected 404 in {env}, got {resp.status_code}: {resp.text}"
            body = resp.json()
            assert "token" not in body
            assert "access_token" not in body
            assert "refresh_token" not in body

        assert client.get("/api/auth/demo-login").status_code == 404


@pytest.mark.security
def test_no_demo_seeding_through_authentication_or_in_production(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
):
    """Authentication endpoints must never invoke seed_data.seed(), and seed_data.seed()
    must refuse execution when APP_ENV is production.
    """
    import seed_data

    seed_calls = 0
    real_seed = seed_data.seed

    def _spy_seed(*args, **kwargs):
        nonlocal seed_calls
        seed_calls += 1

    monkeypatch.setattr(seed_data, "seed", _spy_seed)
    user_count_before = db.query(User).count()
    audit_count_before = db.query(AuditLog).filter(AuditLog.action == "demo_user_login").count()

    resp_404 = client.post("/api/auth/demo-login", json={"role": "hr"})
    assert resp_404.status_code == 404

    nonexistent_login = client.post(
        "/api/auth/login",
        json={"email": f"nonexistent_{uuid.uuid4().hex[:8]}@example.com", "password": "Password@123!"},
    )
    assert nonexistent_login.status_code == 401
    assert seed_calls == 0
    assert db.query(User).count() == user_count_before
    assert db.query(AuditLog).filter(AuditLog.action == "demo_user_login").count() == audit_count_before

    # Direct production execution of seed_data.seed() must be blocked
    monkeypatch.setattr(seed_data, "seed", real_seed)
    monkeypatch.setenv("APP_ENV", "production")
    with pytest.raises(RuntimeError, match="prohibited in production"):
        seed_data.seed(db_session=db)


def test_normal_candidate_registration_login_rbac_and_logout(client: TestClient):
    """Standard candidate registration, login, role boundary enforcement, and logout revocation work."""
    email = f"cand.{uuid.uuid4().hex[:8]}@example.com"
    password = "Candidate@2026!"

    reg = client.post(
        "/api/auth/register",
        json={
            "name": "Standard Candidate",
            "email": email,
            "password": password,
            "role": "candidate",
            "college": "NIT Surathkal",
        },
    )
    assert reg.status_code == 201, reg.text

    login = client.post("/api/auth/login", json={"email": email, "password": password})
    assert login.status_code == 200, login.text
    data = login.json()
    assert data["success"] is True
    assert data["token"]
    assert data["refresh_token"]
    assert data["user"]["email"] == email
    assert data["user"]["role"] == "candidate"

    headers = {"Authorization": f"Bearer {data['token']}"}
    assert client.get("/api/candidate/profile", headers=headers).status_code == 200
    assert client.get("/api/recruiter/company", headers=headers).status_code in (401, 403)

    logout = client.post("/api/auth/logout", headers=headers)
    assert logout.status_code == 200
    assert client.get("/api/users/me", headers=headers).status_code == 401


def test_normal_recruiter_registration_login_and_invitation_onboarding(
    client: TestClient, db: Session
):
    """Standard HR owner login, RBAC enforcement, and single-use invitation onboarding work."""
    owner_email = f"owner.{uuid.uuid4().hex[:8]}@acmerecruit.test"
    owner_pw = "Recruiter@2026!"

    owner_reg = client.post(
        "/api/auth/register",
        json={
            "name": "Org Owner",
            "email": owner_email,
            "password": owner_pw,
            "role": "hr",
            "companyName": f"Acme Recruit {uuid.uuid4().hex[:6]}",
            "jobTitle": "Head of Talent",
        },
    )
    assert owner_reg.status_code == 201, owner_reg.text

    owner_login = client.post("/api/auth/login", json={"email": owner_email, "password": owner_pw})
    assert owner_login.status_code == 200, owner_login.text
    owner_data = owner_login.json()
    assert owner_data["user"]["role"] == "hr"
    assert owner_data["user"]["organization_id"] is not None

    owner_headers = {"Authorization": f"Bearer {owner_data['token']}"}
    assert client.get("/api/recruiter/company", headers=owner_headers).status_code == 200
    assert client.get("/api/candidate/profile", headers=owner_headers).status_code in (401, 403)

    # Invite a new recruiter via organization invitations and onboard cleanly
    invitee_email = f"invitee.{uuid.uuid4().hex[:8]}@acmerecruit.test"
    inv_res = client.post(
        "/api/recruiter/invitations",
        headers=owner_headers,
        json={"email": invitee_email, "role": "recruiter"},
    )
    assert inv_res.status_code == 200, inv_res.text
    inv_token = inv_res.json()["invitation"]["token"]

    invitee_pw = "InviteePass@2026!"
    accept_res = client.post(
        "/api/auth/register",
        json={
            "name": "Invited Recruiter",
            "email": invitee_email,
            "password": invitee_pw,
            "role": "hr",
            "inviteToken": inv_token,
        },
    )
    assert accept_res.status_code == 201, accept_res.text
    accept_data = accept_res.json()
    assert accept_data["user"]["organization_id"] == owner_data["user"]["organization_id"]
    assert accept_data["user"]["org_role"] == "recruiter"

    # Invitee can log in normally and membership is recorded accurately
    invitee_login = client.post("/api/auth/login", json={"email": invitee_email, "password": invitee_pw})
    assert invitee_login.status_code == 200, invitee_login.text
    membership = (
        db.query(OrganizationMembership)
        .filter(
            OrganizationMembership.user_id == uuid.UUID(accept_data["user"]["id"]),
            OrganizationMembership.organization_id == uuid.UUID(owner_data["user"]["organization_id"]),
        )
        .first()
    )
    assert membership is not None
    assert membership.role == "recruiter"

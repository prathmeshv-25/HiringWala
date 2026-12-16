import uuid
from datetime import datetime, timedelta, timezone
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.security import create_access_token, hash_password
from app.db.models.organization import (
    Organization,
    OrganizationMembership,
    OrganizationInvitation,
)
from app.db.models.user import User


def test_hr_owner_registration_creates_org_and_owner_membership(client: TestClient, db: Session):
    """Phase 4: HR owner registration creates an organization and its first owner membership."""
    reg_payload = {
        "name": "Bruce Wayne",
        "email": "bruce@wayne-enterprises.com",
        "password": "WayneSecret@2026",
        "role": "hr",
        "companyName": "Wayne Enterprises",
        "jobTitle": "Chief Executive & Talent Head",
    }
    res = client.post("/api/auth/register", json=reg_payload)
    assert res.status_code == 201, res.text
    data = res.json()

    assert data["success"] is True
    assert "token" in data
    user_data = data["user"]
    assert user_data["email"] == "bruce@wayne-enterprises.com"
    assert user_data["company_name"] == "Wayne Enterprises"
    assert user_data["org_role"] == "owner"
    assert user_data["organization_id"] is not None

    # Verify database state
    org = db.query(Organization).filter(Organization.name == "Wayne Enterprises").first()
    assert org is not None

    membership = (
        db.query(OrganizationMembership)
        .filter(OrganizationMembership.organization_id == org.id)
        .first()
    )
    assert membership is not None
    assert membership.role == "owner"
    assert str(membership.user_id) == user_data["id"]


def test_expiring_single_use_invitation_lifecycle(client: TestClient, db: Session):
    """Phase 4: Owners invite members through expiring, single-use invitations."""
    # 1. Register Owner
    owner_res = client.post(
        "/api/auth/register",
        json={
            "name": "Tony Stark",
            "email": "tony@starkindustries.com",
            "password": "IronMan@2026!",
            "role": "hr",
            "companyName": "Stark Industries",
        },
    )
    assert owner_res.status_code == 201
    owner_token = owner_res.json()["token"]
    org_id = owner_res.json()["user"]["organization_id"]

    # 2. Owner invites a new recruiter
    invite_res = client.post(
        "/api/recruiter/invitations",
        headers={"Authorization": f"Bearer {owner_token}", "X-Organization-Id": org_id},
        json={
            "email": "pepper@starkindustries.com",
            "role": "recruiter",
            "expires_in_days": 3,
        },
    )
    assert invite_res.status_code == 200, invite_res.text
    inv_data = invite_res.json()["invitation"]
    token = inv_data["token"]
    inv_id = inv_data["id"]
    assert token is not None

    # 3. Public inspection of invitation
    inspect_res = client.get(f"/api/invitations/{token}")
    assert inspect_res.status_code == 200
    inspect_data = inspect_res.json()
    assert inspect_data["valid"] is True
    assert inspect_data["status"] == "pending"
    assert inspect_data["email"] == "pepper@starkindustries.com"
    assert inspect_data["organization"]["name"] == "Stark Industries"

    # 4. Accept invitation via registration with inviteToken
    accept_res = client.post(
        "/api/auth/register",
        json={
            "name": "Pepper Potts",
            "email": "pepper@starkindustries.com",
            "password": "PepperSecret@2026",
            "role": "candidate",  # Even if role says candidate, invite grants recruiter
            "inviteToken": token,
        },
    )
    assert accept_res.status_code == 201, accept_res.text
    accept_data = accept_res.json()
    assert accept_data["user"]["company_name"] == "Stark Industries"
    assert accept_data["user"]["org_role"] == "recruiter"
    assert accept_data["user"]["organization_id"] == org_id

    # 5. Single-use enforcement: Attempting to accept again must fail
    second_accept = client.post(
        "/api/auth/register",
        json={
            "name": "Imposter Potts",
            "email": "imposter@starkindustries.com",
            "password": "ImposterSecret@2026",
            "role": "hr",
            "inviteToken": token,
        },
    )
    assert second_accept.status_code == 400
    assert "already been accepted" in second_accept.text.lower()


def test_expired_and_revoked_invitations_rejected(client: TestClient, db: Session):
    """Phase 4: Expired or revoked invitations cannot be accepted."""
    # 1. Setup organization and owner
    owner = User(
        email="fury@shield.gov",
        full_name="Nick Fury",
        role="hr",
        password_hash=hash_password("ShieldBoss@2026"),
    )
    org = Organization(name="S.H.I.E.L.D.", slug="shield-ops")
    db.add_all([owner, org])
    db.flush()
    membership = OrganizationMembership(
        organization_id=org.id,
        user_id=owner.id,
        role="owner",
    )
    db.add(membership)
    db.commit()

    owner_token = create_access_token(user_id=owner.id, role="hr", email=owner.email, organization_id=org.id)

    # 2. Create an already-expired invitation
    expired_inv = OrganizationInvitation(
        organization_id=org.id,
        inviter_user_id=owner.id,
        email="hawkeye@shield.gov",
        role="recruiter",
        token="expired-token-12345",
        expires_at=datetime.now(timezone.utc) - timedelta(hours=2),
        status="pending",
    )
    db.add(expired_inv)
    db.commit()

    inspect_exp = client.get("/api/invitations/expired-token-12345")
    assert inspect_exp.status_code == 200
    assert inspect_exp.json()["valid"] is False
    assert inspect_exp.json()["status"] == "expired"

    # Attempt to accept expired invitation
    try_accept_exp = client.post(
        "/api/auth/register",
        json={
            "name": "Clint Barton",
            "email": "clint@shield.gov",
            "password": "HawkeyeSecret@2026",
            "inviteToken": "expired-token-12345",
        },
    )
    assert try_accept_exp.status_code == 400
    assert "expired" in try_accept_exp.text.lower()

    # 3. Create and revoke an invitation
    revoke_inv_res = client.post(
        "/api/recruiter/invitations",
        headers={"Authorization": f"Bearer {owner_token}", "X-Organization-Id": str(org.id)},
        json={"email": "natasha@shield.gov", "role": "admin"},
    )
    assert revoke_inv_res.status_code == 200
    inv_data = revoke_inv_res.json()["invitation"]
    token = inv_data["token"]
    inv_id = inv_data["id"]

    # Revoke it
    del_res = client.delete(
        f"/api/recruiter/invitations/{inv_id}",
        headers={"Authorization": f"Bearer {owner_token}", "X-Organization-Id": str(org.id)},
    )
    assert del_res.status_code == 200

    # Verify acceptance fails
    try_accept_rev = client.post(
        "/api/auth/register",
        json={
            "name": "Natasha Romanoff",
            "email": "natasha@shield.gov",
            "password": "BlackWidow@2026",
            "inviteToken": token,
        },
    )
    assert try_accept_rev.status_code == 400
    assert "revoked" in try_accept_rev.text.lower()


def test_membership_management_and_role_change_permissions(client: TestClient, db: Session):
    """Phase 4: Membership management, role hierarchy, and sole owner protection."""
    # 1. Create Organization with Owner and Admin
    owner = User(email="owner@corp.com", full_name="Company Owner", role="hr", password_hash=hash_password("OwnerPass@2026"))
    admin = User(email="admin@corp.com", full_name="Company Admin", role="hr", password_hash=hash_password("AdminPass@2026"))
    recruiter = User(email="recruiter@corp.com", full_name="Team Recruiter", role="hr", password_hash=hash_password("RecruiterPass@2026"))
    org = Organization(name="Apex Global", slug="apex-global")
    db.add_all([owner, admin, recruiter, org])
    db.flush()

    m_owner = OrganizationMembership(organization_id=org.id, user_id=owner.id, role="owner")
    m_admin = OrganizationMembership(organization_id=org.id, user_id=admin.id, role="admin")
    m_recruiter = OrganizationMembership(organization_id=org.id, user_id=recruiter.id, role="recruiter")
    db.add_all([m_owner, m_admin, m_recruiter])
    db.commit()

    owner_token = create_access_token(user_id=owner.id, role="hr", email=owner.email, organization_id=org.id)
    admin_token = create_access_token(user_id=admin.id, role="hr", email=admin.email, organization_id=org.id)

    # 2. Owner promotes recruiter to hiring_manager
    update_res = client.patch(
        f"/api/recruiter/company/members/{recruiter.id}",
        headers={"Authorization": f"Bearer {owner_token}", "X-Organization-Id": str(org.id)},
        json={"role": "hiring_manager", "jobTitle": "Engineering Manager"},
    )
    assert update_res.status_code == 200
    assert update_res.json()["member"]["role"] == "hiring_manager"

    # 3. Admin attempts to demote owner -> 403 Forbidden
    admin_try_demote = client.patch(
        f"/api/recruiter/company/members/{owner.id}",
        headers={"Authorization": f"Bearer {admin_token}", "X-Organization-Id": str(org.id)},
        json={"role": "recruiter"},
    )
    assert admin_try_demote.status_code == 403

    # 4. Admin attempts to promote someone to owner -> 403 Forbidden
    admin_try_promote = client.patch(
        f"/api/recruiter/company/members/{recruiter.id}",
        headers={"Authorization": f"Bearer {admin_token}", "X-Organization-Id": str(org.id)},
        json={"role": "owner"},
    )
    assert admin_try_promote.status_code == 403

    # 5. Sole owner attempts to demote self without another owner -> 400 Bad Request
    owner_demote_self = client.patch(
        f"/api/recruiter/company/members/{owner.id}",
        headers={"Authorization": f"Bearer {owner_token}", "X-Organization-Id": str(org.id)},
        json={"role": "admin"},
    )
    assert owner_demote_self.status_code == 400
    assert "only organization owner" in owner_demote_self.text.lower()


def test_multi_organization_memberships_and_switcher(client: TestClient, db: Session):
    """Phase 4: Support multiple organization memberships and prevent cross-org permission contamination."""
    # User belongs to two distinct companies:
    # - Org Alpha: user is 'admin'
    # - Org Beta: user is 'recruiter'
    user = User(email="consultant@multi.com", full_name="Multi Consultant", role="hr", password_hash=hash_password("MultiPass@2026"))
    org_alpha = Organization(name="Company Alpha", slug="company-alpha")
    org_beta = Organization(name="Company Beta", slug="company-beta")
    db.add_all([user, org_alpha, org_beta])
    db.flush()

    m_alpha = OrganizationMembership(organization_id=org_alpha.id, user_id=user.id, role="admin")
    m_beta = OrganizationMembership(organization_id=org_beta.id, user_id=user.id, role="recruiter")
    db.add_all([m_alpha, m_beta])
    db.commit()

    token_alpha = create_access_token(user_id=user.id, role="hr", email=user.email, organization_id=org_alpha.id)

    # 1. Fetch user organizations
    orgs_res = client.get(
        "/api/recruiter/organizations",
        headers={"Authorization": f"Bearer {token_alpha}", "X-Organization-Id": str(org_alpha.id)},
    )
    assert orgs_res.status_code == 200
    org_list = orgs_res.json()["data"]
    assert len(org_list) == 2
    alpha_entry = next(o for o in org_list if o["name"] == "Company Alpha")
    beta_entry = next(o for o in org_list if o["name"] == "Company Beta")
    assert alpha_entry["role"] == "admin"
    assert beta_entry["role"] == "recruiter"
    assert alpha_entry["is_active"] is True

    # 2. In Company Alpha, user is admin, so user CAN invite a recruiter
    invite_alpha = client.post(
        "/api/recruiter/invitations",
        headers={"Authorization": f"Bearer {token_alpha}", "X-Organization-Id": str(org_alpha.id)},
        json={"email": "alpha_recruit@multi.com", "role": "recruiter"},
    )
    assert invite_alpha.status_code == 200

    # 3. Switch organization context to Company Beta
    switch_res = client.post(
        "/api/recruiter/switch-organization",
        headers={"Authorization": f"Bearer {token_alpha}"},
        json={"organization_id": str(org_beta.id)},
    )
    assert switch_res.status_code == 200
    token_beta = switch_res.json()["token"]
    assert switch_res.json()["organization"]["name"] == "Company Beta"
    assert switch_res.json()["organization"]["role"] == "recruiter"

    # 4. Context Isolation: In Company Beta, user is only 'recruiter' (not admin or owner).
    # Attempting to invite a recruiter or edit workspace settings in Beta MUST fail with 403 Forbidden!
    invite_beta = client.post(
        "/api/recruiter/invitations",
        headers={"Authorization": f"Bearer {token_beta}", "X-Organization-Id": str(org_beta.id)},
        json={"email": "beta_recruit@multi.com", "role": "recruiter"},
    )
    assert invite_beta.status_code == 403, "Recruiter role in Company Beta must not inherit Admin privileges from Company Alpha"

    # 5. Attempting to spoof an organization the user does not belong to must return 403
    foreign_org_id = str(uuid.uuid4())
    spoof_res = client.get(
        "/api/recruiter/dashboard",
        headers={"Authorization": f"Bearer {token_alpha}", "X-Organization-Id": foreign_org_id},
    )
    assert spoof_res.status_code == 403
    assert "do not have membership" in spoof_res.text.lower()


def test_team_member_onboarding_uses_invitation_no_default_password(client: TestClient, db: Session):
    """Task 2: Team member creation endpoints must issue invitations instead of creating accounts with shared passwords."""
    owner_res = client.post(
        "/api/auth/register",
        json={
            "name": "Secure Owner",
            "email": "owner@secureteam.io",
            "password": "OwnerStrong@2026!",
            "role": "hr",
            "companyName": "SecureTeam Corp",
        },
    )
    assert owner_res.status_code == 201
    owner_token = owner_res.json()["token"]
    org_id = owner_res.json()["user"]["organization_id"]
    owner_headers = {"Authorization": f"Bearer {owner_token}", "X-Organization-Id": org_id}

    invited_email = "teammate@secureteam.io"
    add_res = client.post(
        "/api/recruiter/team/members",
        headers=owner_headers,
        json={"email": invited_email, "role": "hiring_manager", "name": "Teammate"},
    )
    assert add_res.status_code == 200, add_res.text
    body = add_res.json()
    assert body["success"] is True
    assert body["invitation_required"] is True
    assert "password" not in add_res.text.lower()
    assert "password_hash" not in add_res.text.lower()

    # No user account with default password was created
    assert db.query(User).filter(User.email == invited_email).first() is None
    bad_login = client.post(
        "/api/auth/login",
        json={"email": invited_email, "password": "Welcome@HiringWala2026"},
    )
    assert bad_login.status_code == 401

    # Invited user activates via the invitation token with their own chosen password
    inv_token = body["invitation"]["token"]
    reg_res = client.post(
        "/api/auth/register",
        json={
            "name": "Activated Teammate",
            "email": invited_email,
            "password": "ChosenStrong@2026!",
            "role": "candidate",  # Server must enforce invitation role
            "inviteToken": inv_token,
        },
    )
    assert reg_res.status_code == 201, reg_res.text
    user_data = reg_res.json()["user"]
    assert user_data["organization_id"] == org_id
    assert user_data["org_role"] == "hiring_manager"

    # Reusing the invitation token must be rejected
    reuse_res = client.post(
        "/api/auth/register",
        json={
            "name": "Replay User",
            "email": invited_email,
            "password": "ChosenStrong@2026!",
            "inviteToken": inv_token,
        },
    )
    assert reuse_res.status_code in (400, 409)

    # Unauthorized roles (hiring_manager or candidate) cannot invite members
    hm_token = reg_res.json()["token"]
    unauth_invite = client.post(
        "/api/recruiter/company/members",
        headers={"Authorization": f"Bearer {hm_token}", "X-Organization-Id": org_id},
        json={"email": "unauthorized.invite@secureteam.io", "role": "recruiter"},
    )
    assert unauth_invite.status_code == 403


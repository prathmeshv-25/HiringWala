import io
import uuid
import pytest
from fastapi.testclient import TestClient

from app.core.security import create_access_token, hash_password
from app.db.models.application import Application
from app.db.models.candidate_profile import CandidateProfile
from app.db.models.interview import Interview
from app.db.models.job import Job
from app.db.models.offer import Offer
from app.db.models.organization import Organization, OrganizationMembership
from app.db.models.resume import Resume
from app.db.models.user import User


def test_registration_and_password_hashing(client: TestClient, db):
    """Verifies candidate and HR registration, strong password enforcement, and PBKDF2 hashing."""
    # 1. Candidate Registration
    cand_payload = {
        "name": "Arjun Sharma",
        "email": "arjun.sharma@example.com",
        "password": "SecurePassword123!",
        "role": "candidate",
        "college": "IIT Bombay",
    }
    res = client.post("/api/auth/register", json=cand_payload)
    assert res.status_code == 201, res.text
    data = res.json()
    assert "token" in data
    assert data["user"]["email"] == "arjun.sharma@example.com"
    assert data["user"]["role"] == "candidate"

    # Verify Argon2id hash stored in DB
    user = db.query(User).filter(User.email == "arjun.sharma@example.com").first()
    assert user is not None
    assert user.password_hash.startswith("$argon2id$")
    assert user.candidate_profile is not None
    assert user.candidate_profile.college == "IIT Bombay"

    # 2. HR Registration
    hr_payload = {
        "name": "Kavita Nair",
        "email": "kavita.nair@techcorp.io",
        "password": "HrPassword2026#",
        "role": "hr",
        "companyName": "TechCorp Global",
        "jobTitle": "Lead Talent Partner",
    }
    res_hr = client.post("/api/auth/register", json=hr_payload)
    assert res_hr.status_code == 201, res_hr.text
    hr_data = res_hr.json()
    assert hr_data["user"]["role"] in ("hr", "recruiter")
    assert hr_data["user"]["company_name"] == "TechCorp Global"

    # Verify Organization & Owner Membership
    hr_user = db.query(User).filter(User.email == "kavita.nair@techcorp.io").first()
    assert hr_user is not None
    assert len(hr_user.memberships) == 1
    membership = hr_user.memberships[0]
    assert membership.role == "owner"
    assert membership.organization.name == "TechCorp Global"

    # 3. Duplicate email rejected
    res_dup = client.post("/api/auth/register", json=cand_payload)
    assert res_dup.status_code == 409

    # 4. Weak password rejected (< 8 chars, or missing uppercase/digit/symbol)
    weak_payload = {
        "name": "Weak User",
        "email": "weak@example.com",
        "password": "weakpassword",
        "role": "candidate",
    }
    res_weak = client.post("/api/auth/register", json=weak_payload)
    assert res_weak.status_code == 422


def test_login_and_logout_revocation_lifecycle(client: TestClient, db):
    """Verifies login, token claims, logout revocation, and rejection of revoked tokens."""
    # Register candidate
    email = "lifecycle.user@example.com"
    pwd = "LifecyclePassword2026!"
    client.post("/api/auth/register", json={"name": "Lifecycle User", "email": email, "password": pwd, "role": "candidate"})

    # Login
    login_res = client.post("/api/auth/login", json={"email": email, "password": pwd})
    assert login_res.status_code == 200
    token = login_res.json()["token"]

    # Verify protected route works with token
    headers = {"Authorization": f"Bearer {token}"}
    me_res = client.get("/api/users/me", headers=headers)
    assert me_res.status_code == 200
    assert me_res.json()["user"]["email"] == email

    # /auth/me alias works
    auth_me_res = client.get("/api/auth/me", headers=headers)
    assert auth_me_res.status_code == 200

    # Logout
    logout_res = client.post("/api/auth/logout", headers=headers)
    assert logout_res.status_code == 200
    assert logout_res.json()["success"] is True

    # Immediate rejection of revoked token
    rejected_res = client.get("/api/users/me", headers=headers)
    assert rejected_res.status_code == 401
    assert "revoked" in rejected_res.json()["detail"].lower()


def test_deactivated_user_forbidden(client: TestClient, db):
    """Verifies deactivated users are rejected with 403 Forbidden."""
    user = User(
        email="deactivated@example.com",
        full_name="Deactivated User",
        role="candidate",
        password_hash=hash_password("Password123!"),
        is_active=False,
    )
    db.add(user)
    db.commit()

    # Login attempt
    res = client.post("/api/auth/login", json={"email": "deactivated@example.com", "password": "Password123!"})
    assert res.status_code == 403
    assert "deactivated" in res.json()["detail"].lower()

    # Direct token attempt
    token = create_access_token(user.id, role="candidate", email=user.email)
    res_direct = client.get("/api/users/me", headers={"Authorization": f"Bearer {token}"})
    assert res_direct.status_code == 403


def test_candidate_cannot_access_recruiter_endpoints(client: TestClient, db):
    """Direct API test: candidates must be rejected with 403 from all HR/recruiter operations."""
    cand = User(
        email="candidate.attacker@example.com",
        full_name="Attacker Candidate",
        role="candidate",
        password_hash=hash_password("Password123!"),
    )
    db.add(cand)
    db.commit()

    token = create_access_token(cand.id, role="candidate", email=cand.email)
    headers = {"Authorization": f"Bearer {token}"}

    # 1. Candidate cannot create job
    res = client.post("/api/jobs", headers=headers, json={"title": "Hacked Job", "department": "Eng"})
    assert res.status_code == 403

    # 2. Candidate cannot access recruiter dashboard
    res = client.get("/api/recruiter/dashboard", headers=headers)
    assert res.status_code == 403

    # 3. Candidate cannot access recruiter interview queue
    res = client.get("/api/interviews", headers=headers)
    assert res.status_code == 403

    # 4. Candidate cannot access recruiter offers queue
    res = client.get("/api/offers", headers=headers)
    assert res.status_code == 403

    # 5. Candidate cannot access recruiter settings
    res = client.get("/api/recruiter/settings", headers=headers)
    assert res.status_code == 403


def test_recruiter_cannot_access_candidate_actions(client: TestClient, db):
    """Direct API test: recruiters cannot submit applications or delete candidate accounts."""
    org = Organization(name="Nexus Systems", slug="nexus-sys")
    db.add(org)
    db.flush()

    recruiter = User(
        email="recruiter.nexus@example.com",
        full_name="Nexus Recruiter",
        role="recruiter",
        password_hash=hash_password("Password123!"),
    )
    db.add(recruiter)
    db.flush()

    mem = OrganizationMembership(organization_id=org.id, user_id=recruiter.id, role="recruiter")
    db.add(mem)
    db.commit()

    token = create_access_token(recruiter.id, role="recruiter", email=recruiter.email, organization_id=org.id)
    headers = {"Authorization": f"Bearer {token}"}

    # Recruiter cannot submit candidate job applications
    res = client.post("/api/applications", headers=headers, json={"jobId": str(uuid.uuid4())})
    assert res.status_code == 403

    # Recruiter cannot trigger candidate right-to-erasure account deletion
    res = client.delete("/api/candidate/delete-account", headers=headers)
    assert res.status_code == 403


def test_multi_tenant_x_organization_id_header_scoping(client: TestClient, db):
    """Verifies that recruiters cannot access other organizations by spoofing X-Organization-Id."""
    # Org Alpha
    org_a = Organization(name="Alpha Corp", slug="alpha-corp-p3")
    # Org Beta
    org_b = Organization(name="Beta Ltd", slug="beta-ltd-p3")
    db.add_all([org_a, org_b])
    db.flush()

    # Recruiter in Alpha only
    recruiter_a = User(
        email="recruiter.alpha@example.com",
        full_name="Alpha Recruiter",
        role="recruiter",
        password_hash=hash_password("Password123!"),
    )
    db.add(recruiter_a)
    db.flush()

    mem_a = OrganizationMembership(organization_id=org_a.id, user_id=recruiter_a.id, role="recruiter")
    db.add(mem_a)
    db.commit()

    token_a = create_access_token(recruiter_a.id, role="recruiter", email=recruiter_a.email, organization_id=org_a.id)

    # 1. Accessing own org succeeds
    headers_valid = {
        "Authorization": f"Bearer {token_a}",
        "X-Organization-Id": str(org_a.id),
    }
    res_valid = client.get("/api/jobs/my", headers=headers_valid)
    assert res_valid.status_code == 200

    # 2. Accessing Org B with spoofed header is blocked with 403
    headers_spoofed = {
        "Authorization": f"Bearer {token_a}",
        "X-Organization-Id": str(org_b.id),
    }
    res_spoofed = client.get("/api/jobs/my", headers=headers_spoofed)
    assert res_spoofed.status_code == 403
    assert f"organization '{org_b.id}'" in res_spoofed.json()["detail"]

    # 3. Invalid UUID header rejected with 400
    headers_invalid = {
        "Authorization": f"Bearer {token_a}",
        "X-Organization-Id": "not-a-valid-uuid",
    }
    res_invalid = client.get("/api/jobs/my", headers=headers_invalid)
    assert res_invalid.status_code == 400


def test_granular_org_roles_and_permissions(client: TestClient, db):
    """Verifies owner vs admin vs recruiter vs hiring_manager permissions within the same organization."""
    org = Organization(name="Enterprise Tech", slug="ent-tech-roles")
    db.add(org)
    db.flush()

    # Owner
    owner = User(email="owner@ent.com", full_name="Org Owner", role="recruiter", password_hash=hash_password("Pass123!"))
    # Recruiter
    recruiter = User(email="recruiter@ent.com", full_name="Org Recruiter", role="recruiter", password_hash=hash_password("Pass123!"))
    # Hiring Manager
    hm = User(email="hm@ent.com", full_name="Org HM", role="recruiter", password_hash=hash_password("Pass123!"))
    db.add_all([owner, recruiter, hm])
    db.flush()

    m_owner = OrganizationMembership(organization_id=org.id, user_id=owner.id, role="owner", job_title="VP HR")
    m_recruiter = OrganizationMembership(organization_id=org.id, user_id=recruiter.id, role="recruiter", job_title="Recruiter")
    m_hm = OrganizationMembership(organization_id=org.id, user_id=hm.id, role="hiring_manager", job_title="Engineering Lead")
    db.add_all([m_owner, m_recruiter, m_hm])

    # Create job in org
    job = Job(
        organization_id=org.id,
        created_by_user_id=owner.id,
        title="Backend Engineer",
        required_skills="Python",
        raw_description="Develop scalable Python services.",
    )
    db.add(job)
    db.commit()

    token_owner = create_access_token(owner.id, role="recruiter", email=owner.email, organization_id=org.id)
    token_recruiter = create_access_token(recruiter.id, role="recruiter", email=recruiter.email, organization_id=org.id)
    token_hm = create_access_token(hm.id, role="recruiter", email=hm.email, organization_id=org.id)

    # 1. Settings update requires owner or admin:
    # Recruiter fails (403)
    res = client.patch(
        "/api/recruiter/settings",
        headers={"Authorization": f"Bearer {token_recruiter}"},
        json={"workspaceName": "Hacked Name"},
    )
    assert res.status_code == 403

    # Owner succeeds (200)
    res_owner = client.patch(
        "/api/recruiter/settings",
        headers={"Authorization": f"Bearer {token_owner}"},
        json={"workspaceName": "Enterprise Tech Renamed"},
    )
    assert res_owner.status_code == 200

    # 2. Team member invitation requires owner or admin:
    # Recruiter fails (403)
    res_add = client.post(
        "/api/recruiter/company/members",
        headers={"Authorization": f"Bearer {token_recruiter}"},
        json={"email": "new.member@ent.com", "role": "recruiter"},
    )
    assert res_add.status_code == 403

    # Owner succeeds (200)
    res_add_owner = client.post(
        "/api/recruiter/company/members",
        headers={"Authorization": f"Bearer {token_owner}"},
        json={"email": "new.member@ent.com", "role": "recruiter", "name": "New Recruiter"},
    )
    assert res_add_owner.status_code == 200

    # 3. Job Deletion requires owner or admin:
    # Recruiter cannot delete job (403)
    res_del_rec = client.delete(
        f"/api/jobs/{job.id}",
        headers={"Authorization": f"Bearer {token_recruiter}"},
    )
    assert res_del_rec.status_code == 403

    # Owner can delete job (200)
    res_del_owner = client.delete(
        f"/api/jobs/{job.id}",
        headers={"Authorization": f"Bearer {token_owner}"},
    )
    assert res_del_owner.status_code == 200


def test_cross_candidate_and_cross_company_isolation(client: TestClient, db):
    """Direct API test: unauthorized users cannot access another candidate's data or another company's records."""
    # Company A and Company B
    org_a = Organization(name="Company A", slug="comp-a-iso")
    org_b = Organization(name="Company B", slug="comp-b-iso")
    db.add_all([org_a, org_b])
    db.flush()

    rec_a = User(email="rec.a@compa.com", full_name="Recruiter A", role="recruiter", password_hash=hash_password("Pass123!"))
    rec_b = User(email="rec.b@compb.com", full_name="Recruiter B", role="recruiter", password_hash=hash_password("Pass123!"))
    db.add_all([rec_a, rec_b])
    db.flush()

    db.add_all([
        OrganizationMembership(organization_id=org_a.id, user_id=rec_a.id, role="recruiter"),
        OrganizationMembership(organization_id=org_b.id, user_id=rec_b.id, role="recruiter"),
    ])

    # Candidate 1 and Candidate 2
    cand1 = User(email="cand1@example.com", full_name="Candidate One", role="candidate", password_hash=hash_password("Pass123!"))
    cand2 = User(email="cand2@example.com", full_name="Candidate Two", role="candidate", password_hash=hash_password("Pass123!"))
    db.add_all([cand1, cand2])
    db.flush()

    # Job A in Company A
    job_a = Job(
        organization_id=org_a.id,
        created_by_user_id=rec_a.id,
        title="Frontend Dev",
        raw_description="Build React interfaces.",
        status="Active",
    )
    # Job B in Company B
    job_b = Job(
        organization_id=org_b.id,
        created_by_user_id=rec_b.id,
        title="Data Scientist",
        raw_description="Train ML models.",
        status="Active",
    )
    db.add_all([job_a, job_b])
    db.flush()

    # Candidate 1 applies to Job A
    app1 = Application(job_id=job_a.id, candidate_id=cand1.id, status="applied")
    # Candidate 2 applies to Job B
    app2 = Application(job_id=job_b.id, candidate_id=cand2.id, status="applied")
    db.add_all([app1, app2])
    db.flush()

    # Offer for Candidate 1 from Company A
    offer1 = Offer(
        application_id=app1.id,
        created_by_user_id=rec_a.id,
        designation="Dev",
        offered_salary="₹18,00,000",
        joining_date="2026-11-01",
        status="sent",
    )
    db.add(offer1)

    # Resume for Candidate 1 (applied only to Company A)
    storage_path = "storage/resumes/cand1_mock.pdf"
    resume1 = Resume(
        candidate_id=cand1.id,
        filename="cand1.pdf",
        file_type="pdf",
        file_size=1024,
        storage_path=storage_path,
    )
    db.add(resume1)

    db.commit()

    token_cand1 = create_access_token(cand1.id, role="candidate", email=cand1.email)
    token_cand2 = create_access_token(cand2.id, role="candidate", email=cand2.email)
    token_rec_a = create_access_token(rec_a.id, role="recruiter", email=rec_a.email, organization_id=org_a.id)
    token_rec_b = create_access_token(rec_b.id, role="recruiter", email=rec_b.email, organization_id=org_b.id)

    # 1. Candidate 2 cannot view Candidate 1's application details
    res = client.get(f"/api/applications/{app1.id}", headers={"Authorization": f"Bearer {token_cand2}"})
    assert res.status_code == 403

    # 2. Candidate 2 cannot respond to / accept Candidate 1's offer
    res = client.post(
        f"/api/offers/{offer1.id}/respond",
        headers={"Authorization": f"Bearer {token_cand2}"},
        json={"response": "accepted"},
    )
    assert res.status_code == 403

    # 3. Recruiter B (Company B) cannot view Candidate 1's application to Company A
    res = client.get(f"/api/applications/{app1.id}", headers={"Authorization": f"Bearer {token_rec_b}"})
    assert res.status_code == 403

    # 4. Recruiter B cannot update Candidate 1's application status
    res = client.patch(
        f"/api/applications/{app1.id}/status",
        headers={"Authorization": f"Bearer {token_rec_b}"},
        json={"status": "hired"},
    )
    assert res.status_code == 403

    # 5. Recruiter B cannot view Company A's rankings
    res = client.get(f"/api/rankings/job/{job_a.id}", headers={"Authorization": f"Bearer {token_rec_b}"})
    assert res.status_code == 403

    # 6. Recruiter B cannot download Candidate 1's resume because Candidate 1 never applied to Company B
    res = client.get(f"/api/resumes/{resume1.id}/download", headers={"Authorization": f"Bearer {token_rec_b}"})
    assert res.status_code == 403

    # 7. Candidate 1 CAN access their own application and offer
    res_cand1_app = client.get(f"/api/applications/{app1.id}", headers={"Authorization": f"Bearer {token_cand1}"})
    assert res_cand1_app.status_code == 200

    # 8. Candidate 1 CAN accept their own offer
    res_cand1_accept = client.post(
        f"/api/offers/{offer1.id}/respond",
        headers={"Authorization": f"Bearer {token_cand1}"},
        json={"response": "accepted"},
    )
    assert res_cand1_accept.status_code == 200
    assert res_cand1_accept.json()["data"]["status"] == "accepted"

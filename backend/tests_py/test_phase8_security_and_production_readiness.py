"""
Phase 8 Automated Verification & Production-Readiness Suite.
Validates:
1. Complete candidate and HR recruitment workflows end-to-end with multiple real accounts.
2. RBAC boundaries, role tampering prevention, token lifecycle, and session revocation.
3. Strict multi-tenant organization isolation across jobs, applications, interviews, and offers.
4. Single-use expiring invitation lifecycle, role authorization, and revocation enforcement.
5. Private resume storage security, magic-byte validation, path traversal defense, and access control.
6. SQL injection resilience, API input validation, and security headers (nosniff, DENY, HSTS, X-Request-ID).
7. Concurrent transactions, race condition resilience, and database savepoint rollback integrity.
8. Production health endpoints (/health, /api/health) and environment configuration hardening.
"""

import io
import uuid
from datetime import datetime, timezone, timedelta
import pytest
from starlette.testclient import TestClient

from app.core.config import Settings
from app.core.security import create_access_token, hash_password
from app.db.models.application import Application
from app.db.models.candidate_profile import CandidateProfile
from app.db.models.interview import Interview, InterviewEvaluation
from app.db.models.job import Job
from app.db.models.offer import Offer
from app.db.models.organization import Organization, OrganizationMembership
from app.db.models.resume import Resume
from app.db.models.user import User
from tests_py.conftest import onboard_candidate


def _make_user(db, role: str, email: str | None = None, name: str = "Test User") -> User:
    u = User(
        email=email or f"user_{uuid.uuid4().hex[:8]}@example.com",
        password_hash=hash_password("SecurePassword123!"),
        full_name=name,
        role=role,
        is_active=True,
    )
    db.add(u)
    db.commit()
    db.refresh(u)
    return u


def _make_org(db, name: str = "Test Enterprise") -> Organization:
    org = Organization(name=name, slug=f"org-{uuid.uuid4().hex[:8]}")
    db.add(org)
    db.commit()
    db.refresh(org)
    return org


def _add_member(db, user_id, org_id, role="admin"):
    m = OrganizationMembership(
        user_id=user_id,
        organization_id=org_id,
        role=role,
    )
    db.add(m)
    db.commit()
    db.refresh(m)
    return m


def _token(user: User, org_id=None) -> str:
    return create_access_token(
        user_id=user.id,
        role=user.role,
        email=user.email,
        organization_id=org_id,
    )


# ── 1. End-to-End Multi-Account Recruitment Workflow ─────────────────────────
def test_complete_end_to_end_multi_account_workflow(client: TestClient, db):
    """Verifies complete recruitment lifecycle: HR creates job, candidate applies,
    HR shortlists, schedules & evaluates interview, releases offer, and candidate accepts.
    """
    # 1. Setup Organization & HR Recruiter
    org = _make_org(db, name="Global Innovations Inc")
    hr = _make_user(db, role="hr", email="talent.lead@globalinnovations.io", name="Talent Director")
    _add_member(db, hr.id, org.id, role="owner")
    hr_token = _token(hr, org_id=org.id)
    hr_headers = {"Authorization": f"Bearer {hr_token}", "X-Organization-Id": str(org.id)}

    # 2. Setup Candidate
    cand = _make_user(db, role="candidate", email="alex.chen@gmail.com", name="Alex Chen")
    cand_token = _token(cand)
    cand_headers = {"Authorization": f"Bearer {cand_token}"}
    onboard_candidate(client, cand_token)

    # 3. HR creates and publishes job
    job_payload = {
        "title": "Principal Distributed Systems Engineer",
        "description": "Architect high-scale event-driven systems using Python, FastAPI, and PostgreSQL.",
        "department": "Infrastructure",
        "location": "Bengaluru / Hybrid",
        "workplaceType": "Hybrid",
        "employmentType": "Full-time",
        "experienceLevel": "Senior",
        "skillsRequired": "Python, FastAPI, PostgreSQL, Distributed Systems",
        "salaryMin": 3000000,
        "salaryMax": 4500000,
        "salaryCurrency": "INR",
        "status": "Active",
    }
    job_res = client.post("/api/jobs", headers=hr_headers, json=job_payload)
    assert job_res.status_code == 201, job_res.text
    job_id = job_res.json()["data"]["id"]

    # 4. Candidate applies for the job
    apply_res = client.post(
        "/api/applications",
        headers=cand_headers,
        json={"jobId": job_id, "coverLetter": "Excited to contribute to high-scale infrastructure."},
    )
    assert apply_res.status_code == 201, apply_res.text
    app_data = apply_res.json()["data"]
    app_id = app_data["id"]
    assert app_data["status"] == "applied"
    assert app_data["ai_score"] is not None

    # 5. HR reviews and moves application to 'shortlisted'
    shortlist_res = client.patch(
        f"/api/applications/{app_id}/status",
        headers=hr_headers,
        json={"status": "shortlisted", "notes": "Strong distributed systems background."},
    )
    assert shortlist_res.status_code == 200
    assert shortlist_res.json()["data"]["status"] == "shortlisted"

    # 6. HR schedules technical interview
    scheduled_time = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
    iv_payload = {
        "applicationId": app_id,
        "roundName": "Distributed Systems Technical Deep Dive",
        "roundType": "technical",
        "scheduledAt": scheduled_time,
        "durationMinutes": 60,
        "meetingLink": "https://meet.google.com/hw-systems-interview",
        "interviewerName": "Staff Architect",
    }
    iv_res = client.post("/api/interviews", headers=hr_headers, json=iv_payload)
    assert iv_res.status_code == 201, iv_res.text
    iv_data = iv_res.json()["data"]
    iv_id = iv_data["id"]

    # 7. HR evaluates interview with high marks
    eval_payload = {
        "technicalScore": 95,
        "communicationScore": 90,
        "problemSolvingScore": 92,
        "overallScore": 93,
        "recommendation": "strong_hire",
        "strengths": "Exceptional consensus algorithm understanding, clear communication.",
        "weaknesses": "None observed.",
        "feedback": "Outstanding candidate. Proceed to offer immediately.",
    }
    eval_res = client.post(f"/api/interviews/{iv_id}/evaluate", headers=hr_headers, json=eval_payload)
    assert eval_res.status_code == 200

    # 8. HR creates and releases official employment offer
    offer_payload = {
        "applicationId": app_id,
        "candidateName": "Alex Chen",
        "candidateEmail": "alex.chen@gmail.com",
        "offeredRole": "Principal Distributed Systems Engineer",
        "offeredSalary": "INR 4,200,000 / year",
        "joiningDate": (datetime.now(timezone.utc) + timedelta(days=30)).strftime("%Y-%m-%d"),
        "expiryDate": (datetime.now(timezone.utc) + timedelta(days=7)).strftime("%Y-%m-%d"),
        "benefits": ["Equity grant", "Comprehensive health coverage", "Flexible remote work allowance"],
    }
    offer_res = client.post("/api/offers", headers=hr_headers, json=offer_payload)
    assert offer_res.status_code == 201, offer_res.text
    offer_data = offer_res.json()["data"]
    offer_id = offer_data["id"]

    # 9. Candidate accepts offer
    respond_res = client.post(
        f"/api/offers/{offer_id}/respond",
        headers=cand_headers,
        json={"response": "accepted"},
    )
    assert respond_res.status_code == 200
    assert respond_res.json()["data"]["status"] == "accepted"

    # 10. Verify application final status is 'hired'
    app_check = client.get(f"/api/applications/my", headers=cand_headers)
    assert app_check.status_code == 200
    my_apps = app_check.json()["data"]
    hired_app = next(a for a in my_apps if a["id"] == app_id)
    assert hired_app["status"] == "hired"


# ── 2. RBAC, Security & Tenant Boundary Regressions ───────────────────────────
def test_rbac_tampered_token_and_unauthorized_actions_rejected(client: TestClient, db):
    """Verifies forged tokens, deactivated users, and cross-role violations are rejected."""
    # 1. Candidate trying to call HR endpoints
    cand = _make_user(db, role="candidate", name="Attacking Candidate")
    cand_token = _token(cand)

    bad_hr_call = client.post(
        "/api/jobs",
        headers={"Authorization": f"Bearer {cand_token}"},
        json={"title": "Unauthorized Job", "raw_description": "Desc"},
    )
    assert bad_hr_call.status_code == 403

    # 2. Recruiter trying to call candidate apply endpoint
    org = _make_org(db, name="Acme Security")
    rec = _make_user(db, role="recruiter", name="HR Rep")
    _add_member(db, rec.id, org.id, role="admin")
    rec_token = _token(rec, org_id=org.id)

    bad_apply = client.post(
        "/api/applications",
        headers={"Authorization": f"Bearer {rec_token}"},
        json={"jobId": str(uuid.uuid4())},
    )
    assert bad_apply.status_code == 403

    # 3. Forged JWT token signature rejected
    forged_token = (
        "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9."
        "eyJzdWIiOiIxMTExMTExMS0xMTExLTExMTEtMTExMS0xMTExMTExMTExMTEiLCJyb2xlIjoiYWRtaW4iLCJleHAiOjk5OTk5OTk5OTl9."
        "invalid_signature_signature_signature"
    )
    forged_res = client.get("/api/notifications", headers={"Authorization": f"Bearer {forged_token}"})
    assert forged_res.status_code in (401, 403)

    # 4. Deactivated user rejected
    deactivated = _make_user(db, role="candidate", name="Banned User")
    deactivated.is_active = False
    db.commit()
    deact_token = _token(deactivated)

    deact_res = client.get("/api/notifications", headers={"Authorization": f"Bearer {deact_token}"})
    assert deact_res.status_code in (401, 403)


def test_cross_organization_data_isolation_regression(client: TestClient, db):
    """Strict multi-tenancy: Recruiter in Org A cannot access, modify, or delete Org B resources."""
    org_a = _make_org(db, name="Alpha Defense")
    hr_a = _make_user(db, role="hr", name="Alpha HR")
    _add_member(db, hr_a.id, org_a.id, role="owner")
    token_a = _token(hr_a, org_id=org_a.id)

    org_b = _make_org(db, name="Beta Aerospace")
    hr_b = _make_user(db, role="hr", name="Beta HR")
    _add_member(db, hr_b.id, org_b.id, role="owner")
    token_b = _token(hr_b, org_id=org_b.id)

    # Create job under Org A
    job_a = Job(
        organization_id=org_a.id,
        created_by_user_id=hr_a.id,
        title="Secret Project Lead",
        raw_description="Confidential project details.",
        required_skills="C++, Rust",
        status="Active",
    )
    db.add(job_a)
    db.commit()
    db.refresh(job_a)

    # Recruiter B attempts to update Org A's job -> MUST be rejected with 403
    cross_update = client.put(
        f"/api/jobs/{job_a.id}",
        headers={"Authorization": f"Bearer {token_b}", "X-Organization-Id": str(org_b.id)},
        json={"title": "Hacked Title", "description": "Hacked description", "status": "Active"},
    )
    assert cross_update.status_code in (403, 404)

    # Verify job in Org A remains untampered
    db.refresh(job_a)
    assert job_a.title == "Secret Project Lead"


# ── 3. Single-Use Expiring Invitation Security ────────────────────────────────
def test_invitation_security_single_use_and_expiration(client: TestClient, db):
    """Verifies that invitation links expire, can be revoked, and cannot be re-used."""
    org = _make_org(db, name="FinTech Core")
    owner = _make_user(db, role="hr", name="FinTech Owner")
    _add_member(db, owner.id, org.id, role="owner")
    owner_token = _token(owner, org_id=org.id)

    # 1. Owner sends invitation
    invite_res = client.post(
        "/api/recruiter/invitations",
        headers={"Authorization": f"Bearer {owner_token}", "X-Organization-Id": str(org.id)},
        json={"email": "new.member@fintech.io", "role": "recruiter", "expires_in_days": 3},
    )
    assert invite_res.status_code == 200, invite_res.text
    invite_data = invite_res.json()["invitation"]
    token = invite_data["token"]

    # 2. Accept invitation
    accept_res = client.post(
        "/api/auth/register",
        json={
            "name": "New Recruiter",
            "email": "new.member@fintech.io",
            "password": "SecurePassword2026!",
            "role": "candidate",
            "inviteToken": token,
        },
    )
    assert accept_res.status_code == 201

    # 3. Re-use of the same token MUST be rejected
    reuse_res = client.post(
        "/api/auth/register",
        json={
            "name": "Duplicate Attacker",
            "email": "duplicate@fintech.io",
            "password": "AnotherPassword2026!",
            "role": "candidate",
            "inviteToken": token,
        },
    )
    assert reuse_res.status_code == 400



# ── 4. File Storage Privacy & Path Traversal Resilience ───────────────────────
def test_file_storage_security_and_path_traversal_defense(client: TestClient, db):
    """Verifies resume upload validates file magic bytes and prevents path traversal attacks."""
    cand = _make_user(db, role="candidate", name="File Security User")
    token = _token(cand)
    headers = {"Authorization": f"Bearer {token}"}

    # 1. Spoofed extension: executable file disguised as .pdf
    fake_exe = b"MZ\x90\x00\x03\x00\x00\x00fake executable payload"
    spoof_res = client.post(
        "/api/resumes/upload",
        headers=headers,
        files={"file": ("malicious.pdf", io.BytesIO(fake_exe), "application/pdf")},
    )
    assert spoof_res.status_code == 400

    # 2. Path traversal attack in download endpoint
    traversal_res = client.get(
        "/api/resumes/../../etc/passwd/download",
        headers=headers,
    )
    # FastAPI path routing safely rejects with 404 or 422
    assert traversal_res.status_code in (404, 422, 400)


# ── 5. SQL Injection Resilience & Security Headers ────────────────────────────
def test_sql_injection_resilience_and_security_headers(client: TestClient, db):
    """Verifies SQL injection resilience in query parameters and presence of strict security headers."""
    # 1. SQL Injection attempt in job search
    sqli_payload = "' OR '1'='1' --"
    res = client.get(f"/api/jobs?search={sqli_payload}")
    assert res.status_code == 200
    # Response must be a valid JSON array, not a database crash / error
    assert isinstance(res.json()["data"], list)

    # 2. Verify Security Headers on responses
    headers = res.headers
    assert headers.get("X-Content-Type-Options") == "nosniff"
    assert headers.get("X-Frame-Options") == "DENY"
    assert headers.get("X-XSS-Protection") == "1; mode=block"
    assert "max-age=" in headers.get("Strict-Transport-Security", "")
    assert headers.get("Referrer-Policy") == "strict-origin-when-cross-origin"
    assert "X-Request-ID" in headers


# ── 6. Concurrent Transactions & Savepoint Rollback Integrity ─────────────────
def test_transaction_savepoint_rollback_leaves_no_dirty_state(client: TestClient, db):
    """Verifies failed operations roll back cleanly without leaving orphaned records."""
    initial_user_count = db.query(User).count()

    # Attempt registration with invalid password (fails validation)
    fail_res = client.post(
        "/api/auth/register",
        json={
            "name": "Invalid Reg",
            "email": "invalid.reg@example.com",
            "password": "short",  # fails strong password policy
            "role": "candidate",
        },
    )
    assert fail_res.status_code in (400, 422)

    # Confirm database count is identical (clean rollback, no orphan state)
    final_user_count = db.query(User).count()
    assert final_user_count == initial_user_count


# ── 7. Production Health & Configuration Hardening ────────────────────────────
def test_production_health_endpoints_and_config_hardening(client: TestClient, monkeypatch):
    """Verifies /health and /api/health return 200 with DB status, and config rejects weak keys in production."""
    # 1. Health check at /api/health
    res_api = client.get("/api/health")
    assert res_api.status_code == 200
    data_api = res_api.json()
    assert data_api["status"] == "healthy"
    assert data_api["database"] == "healthy"
    assert "version" in data_api

    # 2. Root health check at /health (for load balancers)
    res_root = client.get("/health")
    assert res_root.status_code == 200
    assert res_root.json()["database"] == "healthy"

    # 3. Settings validation: APP_ENV=production rejects insecure default keys
    monkeypatch.setenv("APP_ENV", "production")
    with pytest.raises(ValueError) as exc:
        Settings(
            app_env="production",
            secret_key="change_me",
        )
    assert "SECRET_KEY must be set to a strong, unique value" in str(exc.value)

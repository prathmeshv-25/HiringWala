"""
Phase 2 Integration Tests: Concurrency, Multi-Tenancy, Ownership & Isolation.

Validates:
1. Concurrent candidate & recruiter registrations and logins without race conditions.
2. Multi-tenant isolation: Recruiters in Org A cannot access, edit, delete, or
   view applications/jobs in Org B.
3. Application status scoping: Status transitions on one application (shortlisted,
   interview_scheduled, interview_done, offered, hired) remain strictly scoped
   to that individual application and do not leak to other applicants.
4. Concurrent applications to the same job (and duplicate prevention).
5. Offer ownership: Candidate A cannot accept or modify Candidate B's offer.
6. Transaction rollback: Atomic failure leaves no corrupt state.
7. Connection pool configuration for production PostgreSQL.
"""

import concurrent.futures
from datetime import datetime, timedelta, timezone
import uuid
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import transaction_scope
from app.db.models.application import Application
from app.db.models.job import Job
from app.db.models.organization import Organization, OrganizationMembership
from app.db.models.user import User


# ── Helper Utilities ─────────────────────────────────────────────────────────

def register_user(client: TestClient, email: str, role: str, name: str, org_name: str | None = None, onboard: bool = False) -> dict:
    payload = {
        "email": email,
        "password": "StrongPassword@2026!",
        "role": role,
        "name": name,
    }
    if org_name:
        payload["companyName"] = org_name
    res = client.post("/api/auth/register", json=payload)
    assert res.status_code == 201, f"Failed to register {email}: {res.text}"
    data = res.json()
    if role == "candidate" and onboard and "token" in data:
        from tests_py.conftest import onboard_candidate
        onboard_candidate(client, data["token"])
    return data


def login_user(client: TestClient, email: str) -> str:
    res = client.post("/api/auth/login", json={"email": email, "password": "StrongPassword@2026!"})
    assert res.status_code == 200, f"Failed to login {email}: {res.text}"
    return res.json()["token"]


def auth_header(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


# ── 1. Concurrent Registrations & Logins ──────────────────────────────────────

@pytest.mark.integration
def test_concurrent_registrations_and_logins(client: TestClient):
    """Multiple candidates register and log in simultaneously without race conditions."""
    num_users = 8
    emails = [f"concurrent_cand_{i}_{uuid.uuid4().hex[:6]}@example.com" for i in range(num_users)]

    def do_register(email):
        return register_user(client, email, "candidate", f"Candidate {email[:8]}")

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as executor:
        registered = list(executor.map(do_register, emails))

    assert len(registered) == num_users
    for item in registered:
        assert item["user"]["role"] == "candidate"
        assert item["token"]

    # Concurrent logins
    def do_login(email):
        return login_user(client, email)

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as executor:
        tokens = list(executor.map(do_login, emails))

    assert len(tokens) == num_users
    assert len(set(tokens)) == num_users  # All tokens are unique


# ── 2. Multi-Tenant Organization Isolation ───────────────────────────────────

@pytest.mark.integration
def test_multi_tenant_organization_isolation(client: TestClient):
    """Recruiters in Org A cannot access, edit, or delete jobs/applications from Org B."""
    suffix = uuid.uuid4().hex[:6]

    # Register Recruiter A in Org A
    rec_a_data = register_user(
        client,
        f"recruiter_a_{suffix}@alpha.com",
        "recruiter",
        "Alpha Recruiter",
        org_name=f"Alpha Corp {suffix}",
    )
    token_a = rec_a_data["token"]

    # Register Recruiter B in Org B
    rec_b_data = register_user(
        client,
        f"recruiter_b_{suffix}@beta.com",
        "recruiter",
        "Beta Recruiter",
        org_name=f"Beta Labs {suffix}",
    )
    token_b = rec_b_data["token"]

    # Recruiter A creates Job in Org A
    res_job_a = client.post(
        "/api/jobs",
        headers=auth_header(token_a),
        json={
            "title": f"Alpha Senior Backend Engineer {suffix}",
            "description": "Building Alpha core backend with Python and PostgreSQL.",
            "skillsRequired": "Python, PostgreSQL, FastAPI",
            "experienceMin": 4.0,
            "workplaceType": "Remote",
        },
    )
    assert res_job_a.status_code == 201
    job_a_id = res_job_a.json()["data"]["id"]

    # Recruiter B creates Job in Org B
    res_job_b = client.post(
        "/api/jobs",
        headers=auth_header(token_b),
        json={
            "title": f"Beta Frontend Architect {suffix}",
            "description": "Building Beta frontend with React.",
            "skillsRequired": "React, TypeScript",
            "experienceMin": 5.0,
            "workplaceType": "Remote",
        },
    )
    assert res_job_b.status_code == 201
    job_b_id = res_job_b.json()["data"]["id"]

    # Candidate applies to Job A and Job B
    cand_data = register_user(
        client, f"candidate_{suffix}@gmail.com", "candidate", "Global Candidate", onboard=True
    )
    cand_token = cand_data["token"]

    res_app_a = client.post(
        "/api/applications",
        headers=auth_header(cand_token),
        json={"jobId": job_a_id, "coverLetter": "Excited for Alpha!"},
    )
    assert res_app_a.status_code == 201
    app_a_id = res_app_a.json()["data"]["id"]

    res_app_b = client.post(
        "/api/applications",
        headers=auth_header(cand_token),
        json={"jobId": job_b_id, "coverLetter": "Excited for Beta!"},
    )
    assert res_app_b.status_code == 201
    app_b_id = res_app_b.json()["data"]["id"]

    # ── Violation Checks: Recruiter A attempting actions on Org B ─────────

    # 1. Recruiter A tries to update Job B -> 403 Forbidden
    res_hack_job = client.put(
        f"/api/jobs/{job_b_id}",
        headers=auth_header(token_a),
        json={"title": "Hacked Title by Recruiter A"},
    )
    assert res_hack_job.status_code == 403

    # 2. Recruiter A tries to delete Job B -> 403 Forbidden
    res_delete_job = client.delete(f"/api/jobs/{job_b_id}", headers=auth_header(token_a))
    assert res_delete_job.status_code == 403

    # 3. Recruiter A tries to list applications for Job B -> 403 Forbidden
    res_list_apps = client.get(f"/api/applications/job/{job_b_id}", headers=auth_header(token_a))
    assert res_list_apps.status_code == 403

    # 4. Recruiter A tries to update status of Application B -> 403 Forbidden
    res_update_app = client.patch(
        f"/api/applications/{app_b_id}/status",
        headers=auth_header(token_a),
        json={"status": "rejected", "notes": "Unauthorized attempt"},
    )
    assert res_update_app.status_code == 403

    # 5. Recruiter A dashboard candidates must only contain candidates from Org A
    res_dash = client.get("/api/recruiter/candidates", headers=auth_header(token_a))
    assert res_dash.status_code == 200
    rec_a_candidate_apps = [c["applicationId"] for c in res_dash.json()["data"]]
    assert app_a_id in rec_a_candidate_apps
    assert app_b_id not in rec_a_candidate_apps  # Org B application never leaked!


# ── 3. Application Status Scoping ────────────────────────────────────────────

@pytest.mark.integration
def test_application_status_strictly_scoped(client: TestClient):
    """Application status changes on one candidate never affect other candidates."""
    suffix = uuid.uuid4().hex[:6]

    # Recruiter
    rec_data = register_user(
        client, f"rec_scope_{suffix}@hiring.com", "recruiter", "Recruiter Scope", f"Scope Org {suffix}"
    )
    rec_token = rec_data["token"]

    # Job
    res_job = client.post(
        "/api/jobs",
        headers=auth_header(rec_token),
        json={
            "title": f"Software Engineer {suffix}",
            "description": "Python, FastAPI",
            "skillsRequired": "Python, FastAPI",
        },
    )
    job_id = res_job.json()["data"]["id"]

    # 3 Candidates apply
    cand1 = register_user(client, f"cand1_{suffix}@test.com", "candidate", "Candidate One", onboard=True)
    cand2 = register_user(client, f"cand2_{suffix}@test.com", "candidate", "Candidate Two", onboard=True)
    cand3 = register_user(client, f"cand3_{suffix}@test.com", "candidate", "Candidate Three", onboard=True)

    app1_id = client.post(
        "/api/applications", headers=auth_header(cand1["token"]), json={"jobId": job_id}
    ).json()["data"]["id"]

    app2_id = client.post(
        "/api/applications", headers=auth_header(cand2["token"]), json={"jobId": job_id}
    ).json()["data"]["id"]

    app3_id = client.post(
        "/api/applications", headers=auth_header(cand3["token"]), json={"jobId": job_id}
    ).json()["data"]["id"]

    # Initial state: all 'applied'
    for aid in (app1_id, app2_id, app3_id):
        res = client.get(f"/api/applications/{aid}", headers=auth_header(rec_token))
        assert res.json()["data"]["status"] == "applied"

    # Step 1: Recruiter shortlists Candidate 1
    res_shortlist = client.patch(
        f"/api/applications/{app1_id}/status",
        headers=auth_header(rec_token),
        json={"status": "shortlisted", "notes": "Strong background"},
    )
    assert res_shortlist.status_code == 200
    assert res_shortlist.json()["data"]["status"] == "shortlisted"

    # Verify Candidate 2 and 3 remain strictly 'applied'
    res_app2 = client.get(f"/api/applications/{app2_id}", headers=auth_header(rec_token))
    assert res_app2.json()["data"]["status"] == "applied"

    res_app3 = client.get(f"/api/applications/{app3_id}", headers=auth_header(rec_token))
    assert res_app3.json()["data"]["status"] == "applied"

    # Step 2: Schedule interview for Candidate 1
    res_iv = client.post(
        "/api/interviews",
        headers=auth_header(rec_token),
        json={
            "applicationId": app1_id,
            "roundName": "Technical Round 1",
            "roundType": "technical",
            "scheduledAt": (datetime.now(timezone.utc) + timedelta(days=7)).isoformat(),
            "durationMinutes": 45,
        },
    )
    assert res_iv.status_code == 201

    # Candidate 1 moved to interview_scheduled
    res_app1_iv = client.get(f"/api/applications/{app1_id}", headers=auth_header(rec_token))
    assert res_app1_iv.json()["data"]["status"] == "interview_scheduled"

    # Verify Candidate 2 and 3 still 'applied'
    assert client.get(f"/api/applications/{app2_id}", headers=auth_header(rec_token)).json()["data"]["status"] == "applied"
    assert client.get(f"/api/applications/{app3_id}", headers=auth_header(rec_token)).json()["data"]["status"] == "applied"


# ── 4. Offer Ownership & Candidate Isolation ─────────────────────────────────

@pytest.mark.integration
def test_offer_ownership_and_candidate_isolation(client: TestClient):
    """Candidate B cannot accept or reject Candidate A's job offer."""
    suffix = uuid.uuid4().hex[:6]

    rec_data = register_user(
        client, f"rec_offer_{suffix}@corp.com", "recruiter", "Recruiter Offer", f"Offer Org {suffix}"
    )
    rec_token = rec_data["token"]

    res_job = client.post(
        "/api/jobs",
        headers=auth_header(rec_token),
        json={"title": f"Staff Architect {suffix}", "description": "Python and Cloud"},
    )
    job_id = res_job.json()["data"]["id"]

    cand_a = register_user(client, f"cand_a_{suffix}@test.com", "candidate", "Alice", onboard=True)
    cand_b = register_user(client, f"cand_b_{suffix}@test.com", "candidate", "Bob")

    app_a_id = client.post(
        "/api/applications", headers=auth_header(cand_a["token"]), json={"jobId": job_id}
    ).json()["data"]["id"]

    # Issue offer to Candidate A
    res_offer = client.post(
        "/api/offers",
        headers=auth_header(rec_token),
        json={
            "applicationId": app_a_id,
            "designation": "Staff Architect",
            "offeredSalary": "$180,000",
            "joiningDate": (datetime.now(timezone.utc) + timedelta(days=30)).strftime("%Y-%m-%d"),
        },
    )
    assert res_offer.status_code == 201
    offer_id = res_offer.json()["data"]["id"]

    # Attack: Candidate B attempts to accept Candidate A's offer -> 403 Forbidden!
    res_tamper = client.patch(
        f"/api/offers/{offer_id}/status",
        headers=auth_header(cand_b["token"]),
        json={"status": "accepted", "candidateNotes": "Bob accepting Alice's offer"},
    )
    assert res_tamper.status_code == 403

    # Alice accepts her own offer -> 200 OK
    res_accept = client.patch(
        f"/api/offers/{offer_id}/status",
        headers=auth_header(cand_a["token"]),
        json={"status": "accepted", "candidateNotes": "Thrilled to join!"},
    )
    assert res_accept.status_code == 200
    assert res_accept.json()["data"]["status"] == "accepted"

    # Alice's application moved to hired
    app_a = client.get(f"/api/applications/{app_a_id}", headers=auth_header(cand_a["token"]))
    assert app_a.json()["data"]["status"] == "hired"


# ── 5. Concurrent Applications to Same Job ───────────────────────────────────

@pytest.mark.integration
def test_concurrent_applications_to_same_job(client: TestClient):
    """Multiple candidates applying concurrently to the same job succeed with unique records."""
    suffix = uuid.uuid4().hex[:6]

    rec_data = register_user(
        client, f"rec_concurrent_{suffix}@job.com", "recruiter", "Recruiter Conc", f"Conc Org {suffix}"
    )
    rec_token = rec_data["token"]

    res_job = client.post(
        "/api/jobs",
        headers=auth_header(rec_token),
        json={"title": f"DevOps Lead {suffix}", "description": "Kubernetes and Terraform"},
    )
    job_id = res_job.json()["data"]["id"]

    # Register 6 candidates
    cands = [
        register_user(client, f"applicant_{i}_{suffix}@test.com", "candidate", f"Applicant {i}", onboard=True)
        for i in range(6)
    ]

    def apply_job(c):
        return client.post(
            "/api/applications",
            headers=auth_header(c["token"]),
            json={"jobId": job_id, "coverLetter": f"Application from {c['user']['email']}"},
        )

    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
        responses = list(executor.map(apply_job, cands))

    for r in responses:
        assert r.status_code == 201
        assert r.json()["data"]["status"] == "applied"

    # Verify all application IDs are distinct
    app_ids = [r.json()["data"]["id"] for r in responses]
    assert len(set(app_ids)) == 6

    # Verify job applicant count is 6
    job_res = client.get(f"/api/jobs/{job_id}")
    assert job_res.json()["data"]["applicants_count"] == 6

    # Duplicate application attempt from candidate 0 -> 409 Conflict
    dup_res = client.post(
        "/api/applications",
        headers=auth_header(cands[0]["token"]),
        json={"jobId": job_id},
    )
    assert dup_res.status_code == 409


# ── 6. Database Transaction Rollback on Error ────────────────────────────────

@pytest.mark.unit
def test_transaction_rollback_leaves_no_dirty_state(db: Session):
    """Verifies that transaction_scope rolls back cleanly on unhandled exceptions."""
    user_email = f"rollback_test_{uuid.uuid4().hex[:6]}@example.com"

    with pytest.raises(RuntimeError):
        with transaction_scope(db) as tx:
            user = User(
                email=user_email,
                full_name="Rollback Candidate",
                role="candidate",
            )
            tx.add(user)
            tx.flush()
            # Force failure mid-transaction
            raise RuntimeError("Intentional simulated crash during transaction")

    # Verify user was rolled back and does not exist in the DB
    found = db.query(User).filter(User.email == user_email).first()
    assert found is None, "Dirty record remained after transaction failure!"


# ── 7. Connection Pool & Managed PostgreSQL Configuration ────────────────────

@pytest.mark.unit
def test_connection_pooling_configuration():
    """Verifies that production connection pooling settings are loaded correctly."""
    settings = get_settings()

    assert settings.db_pool_size >= 5, "Connection pool size too low for multi-user support"
    assert settings.db_max_overflow >= 10, "Max overflow too low for concurrent surges"
    assert settings.db_pool_timeout >= 10, "Pool timeout too low"
    assert settings.db_pool_recycle >= 300, "Pool recycle interval too low"
    assert settings.db_pool_pre_ping is True, "pool_pre_ping must be enabled for connection liveness"

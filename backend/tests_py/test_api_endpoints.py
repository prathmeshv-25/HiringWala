"""
API endpoint integration tests.

Uses the `client` fixture from conftest.py which provides:
- An isolated in-memory SQLite database (never touches hiringwala.db)
- A TestClient wired to that database via dependency override

All helper payloads use Password@123! which satisfies the strong-password policy.
"""

import io
import pytest
from fastapi.testclient import TestClient


# ── Helper payloads ────────────────────────────────────────────────────────────
_STRONG_PASS = "Password@123!"

_CANDIDATE_REG = {
    "name": "Test Candidate",
    "email": "test.candidate@example.com",
    "password": _STRONG_PASS,
    "role": "candidate",
    "college": "Stanford University",
}

_HR_REG = {
    "name": "Sarah Recruiter",
    "email": "sarah.hr@techcorp.test",
    "password": _STRONG_PASS,
    "role": "hr",
    "companyName": "TechCorp Test Inc",
    "jobTitle": "Lead Recruiter",
}


# ── Tests ──────────────────────────────────────────────────────────────────────

@pytest.mark.api
def test_health_check_endpoint(client: TestClient):
    response = client.get("/api/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "healthy"
    assert "version" in data


@pytest.mark.api
def test_auth_registration_and_login_flow(client: TestClient):
    # 1. Register candidate
    reg_res = client.post("/api/auth/register", json=_CANDIDATE_REG)
    assert reg_res.status_code == 201, reg_res.text
    reg_data = reg_res.json()
    assert reg_data["success"] is True
    assert "token" in reg_data
    token = reg_data["token"]

    # 2. Access /api/users/me with token
    me_res = client.get("/api/users/me", headers={"Authorization": f"Bearer {token}"})
    assert me_res.status_code == 200
    me_data = me_res.json()
    assert me_data["user"]["email"] == _CANDIDATE_REG["email"]
    assert me_data["user"]["role"] == "candidate"

    # 3. Login with correct credentials
    login_res = client.post(
        "/api/auth/login",
        json={"email": _CANDIDATE_REG["email"], "password": _STRONG_PASS},
    )
    assert login_res.status_code == 200
    assert "token" in login_res.json()

    # 4. Login with wrong password returns 401
    bad_login = client.post(
        "/api/auth/login",
        json={"email": _CANDIDATE_REG["email"], "password": "WrongPassword"},
    )
    assert bad_login.status_code == 401

    # 5. Duplicate registration returns 409
    dup_res = client.post("/api/auth/register", json=_CANDIDATE_REG)
    assert dup_res.status_code == 409


@pytest.mark.api
def test_register_rejects_weak_password(client: TestClient):
    """Registration must reject passwords that don't meet the strength policy."""
    weak_payload = {**_CANDIDATE_REG, "email": "weak@example.com", "password": "password"}
    res = client.post("/api/auth/register", json=weak_payload)
    assert res.status_code == 422  # Pydantic validation error


@pytest.mark.api
def test_unauthenticated_request_rejected(client: TestClient):
    """Endpoints that require a token must return 401 without one."""
    res = client.get("/api/users/me")
    assert res.status_code == 401


@pytest.mark.api
def test_recruiter_job_creation_and_listing(client: TestClient):
    # 1. Register HR
    hr_res = client.post("/api/auth/register", json=_HR_REG)
    assert hr_res.status_code == 201, hr_res.text
    hr_token = hr_res.json()["token"]

    # 2. Create Job
    job_res = client.post(
        "/api/jobs",
        headers={"Authorization": f"Bearer {hr_token}"},
        json={
            "title": "Cloud Architect",
            "department": "Infrastructure",
            "location": "Remote",
            "description": "Looking for a cloud architect with AWS, Kubernetes, and Terraform expertise to lead cloud migration.",
            "skillsRequired": "AWS, Kubernetes, Terraform, Docker",
            "experienceMin": 4.0,
            "salaryMin": 120000,
            "salaryMax": 160000,
        },
    )
    assert job_res.status_code == 201, job_res.text
    job_data = job_res.json()["data"]
    job_id = job_data["id"]

    # 3. List public jobs
    list_res = client.get("/api/jobs")
    assert list_res.status_code == 200
    all_jobs = list_res.json()["data"]
    assert any(j["id"] == job_id for j in all_jobs)

    # 4. Candidate cannot create jobs (403)
    cand_res = client.post("/api/auth/register", json={
        **_CANDIDATE_REG,
        "email": "cand.jobtest@example.com",
    })
    cand_token = cand_res.json()["token"]
    forbidden_res = client.post(
        "/api/jobs",
        headers={"Authorization": f"Bearer {cand_token}"},
        json={"title": "Hack", "description": "bad", "skillsRequired": "none"},
    )
    assert forbidden_res.status_code == 403


@pytest.mark.api
def test_resume_upload_and_download_authorization(client: TestClient):
    # Register candidate
    cand_res = client.post(
        "/api/auth/register",
        json={
            "name": "David Resume",
            "email": "david.resume@example.com",
            "password": _STRONG_PASS,
            "role": "candidate",
        },
    )
    assert cand_res.status_code == 201, cand_res.text
    cand_token = cand_res.json()["token"]

    # Fake PDF file with valid header
    fake_pdf = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\nstartxref\n0\n%%EOF\nSkills: Python, FastAPI, React, SQL."
    upload_res = client.post(
        "/api/resumes/upload",
        headers={"Authorization": f"Bearer {cand_token}"},
        files={"file": ("david_resume.pdf", io.BytesIO(fake_pdf), "application/pdf")},
    )
    assert upload_res.status_code == 201, upload_res.text
    resume_id = upload_res.json()["data"]["id"]

    # Candidate downloads own resume
    download_res = client.get(
        f"/api/resumes/{resume_id}/download",
        headers={"Authorization": f"Bearer {cand_token}"},
    )
    assert download_res.status_code == 200
    assert download_res.content == fake_pdf

    # An unrelated user cannot download another candidate's resume (403)
    other_res = client.post(
        "/api/auth/register",
        json={
            "name": "Other User",
            "email": "other.user@example.com",
            "password": _STRONG_PASS,
            "role": "candidate",
        },
    )
    other_token = other_res.json()["token"]
    forbidden_dl = client.get(
        f"/api/resumes/{resume_id}/download",
        headers={"Authorization": f"Bearer {other_token}"},
    )
    assert forbidden_dl.status_code == 403


@pytest.mark.api
def test_ad_hoc_scoring_endpoint(client: TestClient):
    cand_res = client.post(
        "/api/auth/register",
        json={
            "name": "Alice Candidate",
            "email": "alice.scoring@example.com",
            "password": _STRONG_PASS,
            "role": "candidate",
        },
    )
    assert cand_res.status_code == 201, cand_res.text
    token = cand_res.json()["token"]

    score_res = client.post(
        "/api/analysis/score",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "resumeText": "Experienced Software Developer with 4 years in Python, FastAPI, React, and PostgreSQL.",
            "jobTitle": "Backend Developer",
            "jobDescription": "Seeking Python engineer with FastAPI and PostgreSQL background.",
            "requiredSkills": "Python, FastAPI, PostgreSQL",
        },
    )
    assert score_res.status_code == 200
    data = score_res.json()["data"]
    assert data["overallScore"] >= 70.0
    assert "breakdown" in data
    assert "skillMatch" in data["breakdown"]


@pytest.mark.api
def test_duplicate_application_rejected(client: TestClient):
    """Submitting a second application for the same job returns 409."""
    # Register HR and create a job
    hr_res = client.post("/api/auth/register", json={
        **_HR_REG,
        "email": "hr.dup@techcorp.test",
    })
    hr_token = hr_res.json()["token"]
    job_res = client.post(
        "/api/jobs",
        headers={"Authorization": f"Bearer {hr_token}"},
        json={
            "title": "Python Dev",
            "description": "We need Python engineers.",
            "skillsRequired": "Python",
            "location": "Remote",
        },
    )
    assert job_res.status_code == 201
    job_id = job_res.json()["data"]["id"]

    # Register candidate and apply
    cand_res = client.post("/api/auth/register", json={
        "name": "Dup Applicant",
        "email": "dup.applicant@example.com",
        "password": _STRONG_PASS,
        "role": "candidate",
    })
    cand_token = cand_res.json()["token"]
    from tests_py.conftest import onboard_candidate
    onboard_candidate(client, cand_token)

    first_app = client.post(
        "/api/applications",
        headers={"Authorization": f"Bearer {cand_token}"},
        json={"jobId": job_id, "coverLetter": "I love Python!"},
    )
    assert first_app.status_code == 201

    # Second application for same job → 409
    second_app = client.post(
        "/api/applications",
        headers={"Authorization": f"Bearer {cand_token}"},
        json={"jobId": job_id, "coverLetter": "Still love Python!"},
    )
    assert second_app.status_code == 409

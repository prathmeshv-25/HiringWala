"""
Unit and integration tests for:
- 85% Profile Completion Eligibility calculation
- Mandatory vs Optional field weighting (85 points mandatory, 15 points optional)
- Independent mandatory condition verification (optional cannot compensate for missing mandatory)
- Application submission eligibility enforcement in FastAPI
- Date of Birth validation (reject future dates)
- Gender selection (including 'Prefer not to say') and privacy guarantee
- Languages persistence with proficiency levels
"""

import io
import uuid
from datetime import date, timedelta
import pytest
from fastapi.testclient import TestClient

from app.services.profile.profile_completeness_service import (
    MANDATORY_WEIGHTS,
    OPTIONAL_WEIGHTS,
    MANDATORY_ALLOCATION,
    OPTIONAL_ALLOCATION,
    MAX_COMPLETION_PERCENTAGE,
    ELIGIBILITY_THRESHOLD,
    calculate_profile_completeness,
)

_STRONG_PASS = "ValidPass@2026!"
SAMPLE_PDF_BYTES = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\nstartxref\n0\n%%EOF\nSkills: Python, FastAPI.\nEducation: B.Tech CS\nSummary: Software developer."


def _register_cand(client: TestClient, name: str, email: str, phone: str = "+919876543210"):
    res = client.post(
        "/api/auth/register",
        json={
            "name": name,
            "email": email,
            "password": _STRONG_PASS,
            "role": "candidate",
            "phone": phone,
        },
    )
    assert res.status_code == 201, res.text
    return res.json()["token"]


def _register_hr_and_create_job(client: TestClient):
    hr_res = client.post(
        "/api/auth/register",
        json={
            "name": "Tech Recruiter",
            "email": f"recruiter_{uuid.uuid4().hex[:6]}@company.com",
            "password": _STRONG_PASS,
            "role": "hr",
            "companyName": "Apex Technologies",
            "jobTitle": "Head of People",
        },
    )
    assert hr_res.status_code == 201
    hr_token = hr_res.json()["token"]
    job_res = client.post(
        "/api/jobs",
        headers={"Authorization": f"Bearer {hr_token}"},
        json={
            "title": "Backend Python Engineer",
            "department": "Engineering",
            "location": "Bengaluru, India",
            "description": "Looking for a seasoned backend engineer.",
            "skillsRequired": "Python, FastAPI",
            "status": "Active",
        },
    )
    assert job_res.status_code == 201
    return hr_token, job_res.json()["data"]["id"]


# ── 1. Weighting math unit tests ───────────────────────────────────────────
@pytest.mark.unit
def test_mandatory_and_optional_weight_allocations():
    """Verify exact mandatory weights sum to 85.0 and optional weights sum to 15.0."""
    mandatory_sum = sum(MANDATORY_WEIGHTS.values())
    optional_sum = sum(OPTIONAL_WEIGHTS.values())

    assert mandatory_sum == 85.0, f"Mandatory weights must sum to 85.0, got {mandatory_sum}"
    assert optional_sum == 15.0, f"Optional weights must sum to 15.0, got {optional_sum}"
    assert mandatory_sum + optional_sum == 100.0
    assert ELIGIBILITY_THRESHOLD == 85.0
    assert MAX_COMPLETION_PERCENTAGE == 100.0

    # Verify proportional normalization from 100-point scale:
    # resume: 25 * 0.85 = 21.25
    # summary: 15 * 0.85 = 12.75
    # education: 15 * 0.85 = 12.75
    # skills: 15 * 0.85 = 12.75
    # name: 10 * 0.85 = 8.5
    # email: 10 * 0.85 = 8.5
    # phone: 10 * 0.85 = 8.5
    assert MANDATORY_WEIGHTS["resume"] == 21.25
    assert MANDATORY_WEIGHTS["summary"] == 12.75
    assert MANDATORY_WEIGHTS["education"] == 12.75
    assert MANDATORY_WEIGHTS["skills"] == 12.75
    assert MANDATORY_WEIGHTS["name"] == 8.5
    assert MANDATORY_WEIGHTS["email"] == 8.5
    assert MANDATORY_WEIGHTS["phone"] == 8.5

    # Optional weights:
    assert OPTIONAL_WEIGHTS["experience"] == 5.0
    assert OPTIONAL_WEIGHTS["projects"] == 4.0
    assert OPTIONAL_WEIGHTS["certifications"] == 3.0
    assert OPTIONAL_WEIGHTS["links"] == 3.0


# ── 2. Fresher 85% eligibility & Application Submission ────────────────────
@pytest.mark.api
def test_fresher_with_mandatory_only_reaches_85_and_is_eligible(client: TestClient):
    """A fresher with all mandatory fields completed earns exactly 85% and can apply."""
    _, job_id = _register_hr_and_create_job(client)
    cand_token = _register_cand(client, "Fresher Candidate", f"fresher_{uuid.uuid4().hex[:6]}@example.com")
    headers = {"Authorization": f"Bearer {cand_token}"}

    # Upload resume
    up_res = client.post(
        "/api/resumes/upload",
        headers=headers,
        files={"file": ("fresher_resume.pdf", io.BytesIO(SAMPLE_PDF_BYTES), "application/pdf")},
    )
    assert up_res.status_code == 201

    # Fill mandatory fields only (no experience, no projects, no certifications, no links)
    save_res = client.put(
        "/api/candidate/profile",
        headers=headers,
        json={
            "summary": "Motivated computer science graduate eager to build modern cloud microservices.",
            "college": "Indian Institute of Technology",
            "degree": "B.Tech Computer Science",
            "skills": ["Python", "FastAPI", "SQL"],
        },
    )
    assert save_res.status_code == 200
    profile_data = save_res.json()["data"]

    # Verify score is exactly 85.0% and candidate is eligible
    assert profile_data["completeness"]["percentage"] == 85.0
    assert profile_data["completeness"]["is_eligible"] is True
    assert len(profile_data["completeness"]["missing_mandatory_fields"]) == 0

    # Submit application -> must succeed
    app_res = client.post(
        "/api/applications",
        headers=headers,
        json={"jobId": job_id, "coverLetter": "Fresher applicant ready to contribute."},
    )
    assert app_res.status_code == 201, app_res.text
    assert app_res.json()["success"] is True


# ── 3. Optional fields cannot compensate for missing mandatory ─────────────
@pytest.mark.api
def test_optional_cannot_compensate_for_missing_mandatory(client: TestClient):
    """If a candidate fills all optional items (15%) but lacks a mandatory field (e.g. skills),
    they MUST remain ineligible despite scoring 87.25% overall.
    """
    _, job_id = _register_hr_and_create_job(client)
    cand_token = _register_cand(client, "Optional Heavy Candidate", f"optional_{uuid.uuid4().hex[:6]}@example.com")
    headers = {"Authorization": f"Bearer {cand_token}"}

    # Upload resume
    client.post(
        "/api/resumes/upload",
        headers=headers,
        files={"file": ("resume.pdf", io.BytesIO(SAMPLE_PDF_BYTES), "application/pdf")},
    )

    # Complete mandatory fields EXCEPT clear all skills, but add ALL optional fields (15%)
    save_res = client.put(
        "/api/candidate/profile",
        headers=headers,
        json={
            "summary": "Full stack engineer with extensive project and cloud credential background.",
            "college": "National Institute of Technology",
            "degree": "B.Tech",
            "skills": [],  # INTENTIONALLY EMPTY SKILLS (-12.75%)
            "experience": [{"title": "Software Intern", "company": "Tech Corp", "startDate": "2023-01"}],  # +5%
            "projects": [{"title": "Cloud Dashboard", "description": "React and FastAPI app"}],  # +4%
            "certifications": [{"name": "AWS Solutions Architect"}],  # +3%
            "linkedinUrl": "https://linkedin.com/in/testcandidate",  # +3%
        },
    )
    assert save_res.status_code == 200
    comp = save_res.json()["data"]["completeness"]

    # Overall percentage is 85 - 12.75 + 15 = 87.25%
    assert comp["percentage"] == 87.25
    # But because 'skills' is missing, is_eligible MUST be False
    assert comp["is_eligible"] is False
    assert "skills" in comp["missing_mandatory_fields"]

    # Attempting to apply must be blocked with HTTP 400 and structured detail
    app_res = client.post(
        "/api/applications",
        headers=headers,
        json={"jobId": job_id},
    )
    assert app_res.status_code == 400
    err_detail = app_res.json().get("detail", {})
    assert err_detail.get("error_code") == "ELIGIBILITY_REQUIREMENTS_UNMET"
    assert "skills" in err_detail.get("missing_mandatory_fields", [])


# ── 4. Date of Birth Validation & Non-Future Check ─────────────────────────
@pytest.mark.api
def test_date_of_birth_validation_and_persistence(client: TestClient):
    """Tests Date of Birth: valid date saved, future date rejected with 400."""
    cand_token = _register_cand(client, "DOB Tester", f"dob_{uuid.uuid4().hex[:6]}@example.com")
    headers = {"Authorization": f"Bearer {cand_token}"}

    # 1. Valid date in the past
    valid_dob = "1999-08-15"
    save_res = client.put(
        "/api/candidate/profile",
        headers=headers,
        json={"date_of_birth": valid_dob},
    )
    assert save_res.status_code == 200
    data = save_res.json()["data"]
    assert data["date_of_birth"] == valid_dob
    assert data["dateOfBirth"] == valid_dob

    # 2. Reject future date
    future_dob = (date.today() + timedelta(days=365)).isoformat()
    fut_res = client.put(
        "/api/candidate/profile",
        headers=headers,
        json={"date_of_birth": future_dob},
    )
    assert fut_res.status_code == 400
    assert "future" in fut_res.json()["detail"].lower()

    # 3. Reject invalid date format
    bad_res = client.put(
        "/api/candidate/profile",
        headers=headers,
        json={"date_of_birth": "invalid-date-string"},
    )
    assert bad_res.status_code == 400


# ── 5. Gender Selection (Including 'Prefer not to say') ────────────────────
@pytest.mark.api
def test_gender_selection_and_privacy(client: TestClient):
    """Tests Gender selection and ensures it is never required to apply or exposed to HR."""
    hr_token, job_id = _register_hr_and_create_job(client)
    cand_token = _register_cand(client, "Gender Privacy Tester", f"privacy_{uuid.uuid4().hex[:6]}@example.com")
    cand_headers = {"Authorization": f"Bearer {cand_token}"}
    hr_headers = {"Authorization": f"Bearer {hr_token}"}

    # Set gender to 'Prefer not to say'
    save_res = client.put(
        "/api/candidate/profile",
        headers=cand_headers,
        json={"gender": "Prefer not to say"},
    )
    assert save_res.status_code == 200
    assert save_res.json()["data"]["gender"] == "Prefer not to say"

    # Complete mandatory profile
    client.post(
        "/api/resumes/upload",
        headers=cand_headers,
        files={"file": ("privacy_resume.pdf", io.BytesIO(SAMPLE_PDF_BYTES), "application/pdf")},
    )
    client.put(
        "/api/candidate/profile",
        headers=cand_headers,
        json={
            "summary": "Experienced engineer maintaining strict privacy standards.",
            "college": "State University",
            "degree": "B.Tech",
            "skills": ["Python", "FastAPI"],
        },
    )

    # Submit application
    app_res = client.post(
        "/api/applications",
        headers=cand_headers,
        json={"jobId": job_id},
    )
    assert app_res.status_code == 201
    app_id = app_res.json()["data"]["id"]

    # Verify HR candidate listing does NOT expose gender or DOB
    hr_app_res = client.get(f"/api/applications/{app_id}", headers=hr_headers)
    assert hr_app_res.status_code == 200
    app_data = hr_app_res.json()["data"]
    assert "gender" not in app_data or app_data.get("gender") is None
    assert "date_of_birth" not in app_data or app_data.get("date_of_birth") is None


# ── 6. Languages with Proficiency Levels ───────────────────────────────────
@pytest.mark.api
def test_languages_persistence_and_proficiency(client: TestClient):
    """Tests recording multi-language proficiencies in structured format."""
    cand_token = _register_cand(client, "Multilingual Tester", f"lang_{uuid.uuid4().hex[:6]}@example.com")
    headers = {"Authorization": f"Bearer {cand_token}"}

    languages_payload = [
        {"language": "English", "proficiency": "Native/Fluent"},
        {"language": "Hindi", "proficiency": "Advanced"},
        {"language": "German", "proficiency": "Beginner"},
    ]

    save_res = client.put(
        "/api/candidate/profile",
        headers=headers,
        json={"languages": languages_payload},
    )
    assert save_res.status_code == 200
    data = save_res.json()["data"]
    assert len(data["languages"]) == 3
    assert data["languages"][0]["language"] == "English"
    assert data["languages"][0]["proficiency"] == "Native/Fluent"
    assert data["languages_list"] == ["English", "Hindi", "German"]

    # Verify reload on subsequent GET request
    get_res = client.get("/api/candidate/profile", headers=headers)
    assert get_res.status_code == 200
    reloaded = get_res.json()["data"]
    assert len(reloaded["languages"]) == 3
    assert reloaded["languages"][1]["language"] == "Hindi"
    assert reloaded["languages"][1]["proficiency"] == "Advanced"

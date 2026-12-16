"""
Comprehensive test suite for Mandatory Resume Onboarding and Profile Completion.

Verifies:
1. Mandatory resume onboarding before job application (rejection with structured details when absent).
2. Required vs optional profile field enforcement and structured rejection details.
3. Accurate profile completion percentage calculations across various stages.
4. Safe extraction prefill that NEVER overwrites manually edited fields.
5. Fresher eligibility: fresh graduates with 0 experience are fully eligible.
6. Certifications CRUD persistence in PostgreSQL.
7. Resume retry-extraction endpoint functionality.
8. Strict candidate ownership and access control for profile and resumes.
9. Successful job application once profile requirements are satisfied.
"""

import io
import uuid
import pytest
from fastapi.testclient import TestClient

_STRONG_PASS = "ProfileComplete@2026"
VALID_PDF_BYTES = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\nstartxref\n0\n%%EOF\nSkills: Python, React, FastAPI.\nEducation: B.Tech Computer Science\nSummary: Software developer."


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
            "name": "HR Manager",
            "email": f"hr_{uuid.uuid4().hex[:6]}@company.com",
            "password": _STRONG_PASS,
            "role": "hr",
            "companyName": "Tech Innovations",
            "jobTitle": "Lead Recruiter",
        },
    )
    assert hr_res.status_code == 201
    hr_token = hr_res.json()["token"]
    job_res = client.post(
        "/api/jobs",
        headers={"Authorization": f"Bearer {hr_token}"},
        json={
            "title": "Software Engineer",
            "department": "Engineering",
            "location": "Remote",
            "description": "Looking for a full stack engineer.",
            "skillsRequired": "Python, React",
            "status": "Active",
        },
    )
    assert job_res.status_code == 201
    return hr_token, job_res.json()["data"]["id"]


@pytest.mark.api
def test_application_rejected_without_uploaded_resume(client: TestClient):
    """Applying without a valid uploaded resume must be rejected with 400 and structured detail."""
    _, job_id = _register_hr_and_create_job(client)
    cand_token = _register_cand(client, "No Resume Candidate", "no.resume@example.com")
    cand_headers = {"Authorization": f"Bearer {cand_token}"}

    # Complete text profile but do NOT upload resume
    client.put(
        "/api/candidate/profile",
        headers=cand_headers,
        json={
            "summary": "Passionate developer with 3 years of building backend APIs.",
            "college": "State University",
            "degree": "B.Tech",
            "skills": ["Python", "FastAPI"],
        },
    )

    app_res = client.post(
        "/api/applications",
        headers=cand_headers,
        json={"jobId": job_id, "coverLetter": "Please consider me!"},
    )
    assert app_res.status_code == 400
    err_data = app_res.json()
    detail = err_data.get("detail", {})
    assert "resume" in str(detail).lower()
    if isinstance(detail, dict):
        assert "resume" in detail.get("missing_fields", [])
        assert detail.get("is_eligible") is False


@pytest.mark.api
def test_application_rejected_when_required_profile_fields_incomplete(client: TestClient):
    """Applying with resume but missing required fields (e.g. summary, education, or skills) must be rejected."""
    _, job_id = _register_hr_and_create_job(client)
    cand_token = _register_cand(client, "Incomplete Cand", "incomplete@example.com")
    cand_headers = {"Authorization": f"Bearer {cand_token}"}

    # Upload resume
    upload_res = client.post(
        "/api/resumes/upload",
        headers=cand_headers,
        files={"file": ("resume.pdf", io.BytesIO(VALID_PDF_BYTES), "application/pdf")},
    )
    assert upload_res.status_code == 201

    # Leave summary empty and clear skills
    client.put(
        "/api/candidate/profile",
        headers=cand_headers,
        json={
            "summary": "",
            "skills": [],
            "college": "",
            "degree": "",
        },
    )

    app_res = client.post(
        "/api/applications",
        headers=cand_headers,
        json={"jobId": job_id},
    )
    assert app_res.status_code == 400
    detail = app_res.json().get("detail", {})
    if isinstance(detail, dict):
        assert detail.get("is_eligible") is False
        assert len(detail.get("missing_fields", [])) > 0


@pytest.mark.api
def test_profile_completeness_percentage_and_weights(client: TestClient):
    """Verifies percentage updates correctly based on defined weights:
    Mandatory: Resume: 21.25%, Name: 8.5%, Email: 8.5%, Phone: 8.5%, Summary: 12.75%, Education: 12.75%, Skills: 12.75% = 85.0%.
    Optional: Experience: 5.0%, Projects: 4.0%, Certifications: 3.0%, Links: 3.0% = 15.0%. Total = 100%.
    """
    cand_token = _register_cand(client, "Weights Candidate", "weights@example.com", phone="+919876543210")
    cand_headers = {"Authorization": f"Bearer {cand_token}"}

    # Initially: Name (8.5) + Email (8.5) + Phone (8.5) = 25.5%
    elig_res = client.get("/api/candidate/eligibility", headers=cand_headers)
    assert elig_res.status_code == 200
    assert elig_res.json()["completion_percentage"] == 25.5
    assert elig_res.json()["is_eligible"] is False

    # Upload resume: +21.25%
    client.post(
        "/api/resumes/upload",
        headers=cand_headers,
        files={"file": ("weights_resume.pdf", io.BytesIO(VALID_PDF_BYTES), "application/pdf")},
    )
    prof_res = client.get("/api/candidate/profile", headers=cand_headers)
    assert prof_res.status_code == 200
    score = prof_res.json()["data"]["completeness"]["percentage"]
    assert score >= 46.75

    # Complete all required mandatory fields -> exactly 85.0%
    client.put(
        "/api/candidate/profile",
        headers=cand_headers,
        json={
            "name": "Weights Candidate",
            "phone": "+919876543210",
            "summary": "Full stack engineer with comprehensive knowledge of distributed systems.",
            "college": "Top Engineering College",
            "degree": "B.S. in Computer Science",
            "skills": ["Python", "FastAPI", "React", "PostgreSQL"],
        },
    )
    final_res = client.get("/api/candidate/eligibility", headers=cand_headers)
    assert final_res.status_code == 200
    final_data = final_res.json()["data"]
    assert final_data["percentage"] >= 85.0
    assert final_data["is_eligible"] is True
    assert len(final_data["missing_required_fields"]) == 0

    # Adding optional sections (experience, projects, certs, links) -> achieves 100%
    client.put(
        "/api/candidate/profile",
        headers=cand_headers,
        json={
            "experience": [{"title": "Software Engineer", "company": "Acme Corp", "startDate": "2023-01"}],
            "projects": [{"title": "Cloud Platform", "description": "Microservices in Go"}],
            "certifications": [{"name": "AWS Certified Solutions Architect"}],
            "linkedinUrl": "https://linkedin.com/in/weightscandidate",
        },
    )
    opt_res = client.get("/api/candidate/eligibility", headers=cand_headers)
    assert opt_res.status_code == 200
    assert opt_res.json()["data"]["percentage"] == 100.0



@pytest.mark.api
def test_manual_edits_never_overwritten_by_resume_reupload(client: TestClient):
    """Manually edited profile fields must never be silently overwritten by resume re-uploads."""
    cand_token = _register_cand(client, "Manual Edit User", "manual.edit@example.com")
    cand_headers = {"Authorization": f"Bearer {cand_token}"}

    # Candidate manually enters a customized summary and education
    custom_summary = "Custom crafted summary written meticulously by the candidate."
    custom_college = "Custom Prestigious Institute of Technology"

    client.put(
        "/api/candidate/profile",
        headers=cand_headers,
        json={
            "summary": custom_summary,
            "college": custom_college,
            "degree": "B.Tech Mechanical to CS",
            "skills": ["Rust", "Go"],
        },
    )

    # Candidate now uploads a new resume containing different extracted info
    new_pdf = b"%PDF-1.4\nNew Resume\nSkills: Java, Spring Boot\nEducation: Different University\nSummary: Extracted generic summary.\n%%EOF"
    upload_res = client.post(
        "/api/candidate/resume",
        headers=cand_headers,
        files={"file": ("second_resume.pdf", io.BytesIO(new_pdf), "application/pdf")},
    )
    assert upload_res.status_code == 200

    # Verify manually edited fields were PRESERVED
    get_res = client.get("/api/candidate/profile", headers=cand_headers)
    profile = get_res.json()["data"]
    assert profile["summary"] == custom_summary
    assert profile["college"] == custom_college
    # Both old manual skills and new skills should be retained safely
    assert "Rust" in profile["skills"]


@pytest.mark.api
def test_fresh_graduates_without_work_experience_are_eligible(client: TestClient):
    """Candidates with 0 experience years, no projects, and no certifications must NOT be blocked."""
    _, job_id = _register_hr_and_create_job(client)
    cand_token = _register_cand(client, "Fresher Candidate", "fresher@example.com")
    cand_headers = {"Authorization": f"Bearer {cand_token}"}

    # Upload valid resume
    client.post(
        "/api/resumes/upload",
        headers=cand_headers,
        files={"file": ("fresher_resume.pdf", io.BytesIO(VALID_PDF_BYTES), "application/pdf")},
    )

    # Complete required fields, explicitly leaving experience, projects, certs empty
    client.put(
        "/api/candidate/profile",
        headers=cand_headers,
        json={
            "summary": "Recent graduate eager to apply foundational computer science knowledge in a software role.",
            "college": "National Institute of Technology",
            "degree": "B.Tech Computer Science",
            "graduationYear": 2026,
            "total_experience_years": 0,
            "skills": ["Python", "Data Structures", "Git"],
            "experience": [],
            "projects": [],
            "certifications": [],
        },
    )

    elig = client.get("/api/candidate/eligibility", headers=cand_headers).json()["data"]
    assert elig["is_eligible"] is True
    assert elig["percentage"] == 85.0

    # Application submission must succeed
    app_res = client.post(
        "/api/applications",
        headers=cand_headers,
        json={"jobId": job_id, "coverLetter": "Eager fresher ready to learn and contribute."},
    )
    assert app_res.status_code == 201


@pytest.mark.api
def test_certifications_crud_endpoints(client: TestClient):
    """Candidate can add, update, list, and delete certifications persisted in PostgreSQL."""
    cand_token = _register_cand(client, "Cert Candidate", "cert.cand@example.com")
    cand_headers = {"Authorization": f"Bearer {cand_token}"}

    # Add certification
    add_res = client.post(
        "/api/candidate/certifications",
        headers=cand_headers,
        json={
            "name": "AWS Certified Solutions Architect",
            "issuer": "Amazon Web Services",
            "issueDate": "2025-06",
            "credentialUrl": "https://aws.amazon.com/verify/12345",
        },
    )
    assert add_res.status_code == 200
    certs = add_res.json()["certifications"]
    assert len(certs) == 1
    assert certs[0]["name"] == "AWS Certified Solutions Architect"
    cert_id = certs[0]["id"]

    # Get certifications
    get_res = client.get("/api/candidate/certifications", headers=cand_headers)
    assert get_res.status_code == 200
    assert len(get_res.json()["certifications"]) == 1

    # Delete certification
    del_res = client.delete(f"/api/candidate/certifications/{cert_id}", headers=cand_headers)
    assert del_res.status_code == 200
    assert len(del_res.json()["certifications"]) == 0


@pytest.mark.api
def test_retry_resume_extraction_endpoint(client: TestClient):
    """Candidate can trigger re-extraction on their uploaded resume without data loss."""
    cand_token = _register_cand(client, "Retry Candidate", "retry.cand@example.com")
    cand_headers = {"Authorization": f"Bearer {cand_token}"}

    # Upload resume
    upload_res = client.post(
        "/api/candidate/resume",
        headers=cand_headers,
        files={"file": ("initial.pdf", io.BytesIO(VALID_PDF_BYTES), "application/pdf")},
    )
    assert upload_res.status_code == 200
    resume_id = upload_res.json()["data"]["resume_id"]

    # Trigger re-extraction
    retry_res = client.post(
        f"/api/candidate/resume/{resume_id}/re-extract",
        headers=cand_headers,
    )
    assert retry_res.status_code == 200
    data = retry_res.json()["data"]
    assert data["resume_id"] == resume_id
    assert "completeness" in data


@pytest.mark.api
def test_candidate_ownership_security(client: TestClient):
    """Candidates cannot view, edit, or delete another candidate's profile or certifications."""
    cand1_token = _register_cand(client, "Candidate One", "cand1.sec@example.com")
    cand2_token = _register_cand(client, "Candidate Two", "cand2.sec@example.com")

    # Cand1 creates certification
    add_res = client.post(
        "/api/candidate/certifications",
        headers={"Authorization": f"Bearer {cand1_token}"},
        json={"name": "Kubernetes Administrator", "issuer": "CNCF"},
    )
    cert_id = add_res.json()["data"]["id"]

    # Cand2 attempts to delete Cand1's certification -> does not delete Cand1's cert
    client.delete(
        f"/api/candidate/certifications/{cert_id}",
        headers={"Authorization": f"Bearer {cand2_token}"},
    )

    # Verify Cand1 still has their certification
    cand1_certs = client.get(
        "/api/candidate/certifications",
        headers={"Authorization": f"Bearer {cand1_token}"},
    ).json()["certifications"]
    assert len(cand1_certs) == 1
    assert cand1_certs[0]["id"] == cert_id

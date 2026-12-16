"""
Phase 6 — Resume Storage & AI Screening Test Suite

Validates:
1. Magic bytes validation (PDF, DOCX, TXT) and spoofed file rejection.
2. File size enforcement (zero-byte and >15MB boundaries).
3. Private storage persistence (Supabase / secure local fallback with proper hashes).
4. Authorized streaming downloads via Bearer header and ?token= query parameter.
5. Strict tenant-scoped and candidate-owned access control (cross-company recruiter isolation, 401 unauthenticated, 403 forbidden).
6. Multi-layer explainable AI screening pipeline execution and persistence in PostgreSQL (screenings and screening_skill_results).
7. On-demand re-screening (POST /api/analysis/application/{id}) and analysis retrieval (GET /api/analysis/application/{id}).
8. Recruiter candidate pool enrichment with resume links and explainable screening cards.
"""

import io
import uuid
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.security import create_access_token
from app.db.models.application import Application
from app.db.models.candidate_profile import CandidateProfile
from app.db.models.job import Job
from app.db.models.organization import Organization, OrganizationMembership
from app.db.models.resume import Resume
from app.db.models.screening import Screening, ScreeningSkillResult
from app.db.models.user import User

_STRONG_PASS = "TestSecurePassword@2026"


def _create_org_with_recruiter(client: TestClient, company_name: str, email: str):
    res = client.post(
        "/api/auth/register",
        json={
            "name": f"{company_name} HR",
            "email": email,
            "password": _STRONG_PASS,
            "role": "hr",
            "companyName": company_name,
            "jobTitle": "Talent Acquisition",
        },
    )
    assert res.status_code == 201, res.text
    data = res.json()
    return data["token"], data["user"]


def _create_candidate(client: TestClient, name: str, email: str, complete_profile: bool = True):
    res = client.post(
        "/api/auth/register",
        json={
            "name": name,
            "email": email,
            "password": _STRONG_PASS,
            "role": "candidate",
            "phone": "+919876543210",
        },
    )
    assert res.status_code == 201, res.text
    data = res.json()
    if complete_profile:
        client.put(
            "/api/candidate/profile",
            headers={"Authorization": f"Bearer {data['token']}"},
            json={
                "summary": "Experienced software engineer specializing in backend systems and cloud APIs.",
                "college": "State Engineering University",
                "degree": "B.Tech Computer Science",
                "skills": ["Python", "FastAPI", "React", "SQL"],
            },
        )
    return data["token"], data["user"]


# ── 1. Magic Bytes & File Type Validation ────────────────────────────────────

def test_resume_upload_magic_bytes_valid_formats(client: TestClient):
    """Test valid PDF, DOCX, and TXT magic bytes are accepted."""
    cand_token, _ = _create_candidate(client, "Format Tester", "fmt.tester@example.com")
    cand_headers = {"Authorization": f"Bearer {cand_token}"}

    # 1. Valid PDF header
    valid_pdf_content = b"%PDF-1.7\n%Fake PDF binary\nstream\nSkills: Python, React\nendstream\n%%EOF"
    pdf_res = client.post(
        "/api/resumes/upload",
        headers=cand_headers,
        files={"file": ("my_resume.pdf", io.BytesIO(valid_pdf_content), "application/pdf")},
    )
    assert pdf_res.status_code == 201, pdf_res.text
    pdf_data = pdf_res.json()["data"]
    assert pdf_data["fileType"] == "pdf"
    assert pdf_data["fileSize"] == len(valid_pdf_content)

    # 2. Valid DOCX header (PK zip header)
    valid_docx_content = b"PK\x03\x04\x14\x00\x00\x00\x08\x00Fake docx xml content with Skills: Python, FastAPI"
    docx_res = client.post(
        "/api/resumes/upload",
        headers=cand_headers,
        files={"file": ("my_resume.docx", io.BytesIO(valid_docx_content), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
    )
    assert docx_res.status_code == 201, docx_res.text
    docx_data = docx_res.json()["data"]
    assert docx_data["fileType"] == "docx"

    # 3. Valid plain text resume
    valid_txt_content = b"Candidate Resume\nSkills: Python, SQL, Docker\nExperience: 4 years"
    txt_res = client.post(
        "/api/resumes/upload",
        headers=cand_headers,
        files={"file": ("my_resume.txt", io.BytesIO(valid_txt_content), "text/plain")},
    )
    assert txt_res.status_code == 201, txt_res.text
    txt_data = txt_res.json()["data"]
    assert txt_data["fileType"] == "txt"


def test_resume_upload_spoofed_extension_rejection(client: TestClient):
    """Extension spoofing (e.g. executable or binary disguised as PDF) is rejected."""
    cand_token, _ = _create_candidate(client, "Security Tester", "sec.tester@example.com")
    cand_headers = {"Authorization": f"Bearer {cand_token}"}

    # Windows PE executable disguised as PDF
    spoofed_exe = b"MZ\x90\x00\x03\x00\x00\x00\x04\x00\x00\x00\xff\xff\x00\x00This program cannot be run in DOS mode."
    exe_res = client.post(
        "/api/resumes/upload",
        headers=cand_headers,
        files={"file": ("malicious.pdf", io.BytesIO(spoofed_exe), "application/pdf")},
    )
    assert exe_res.status_code == 400
    assert "signature mismatch" in exe_res.json()["detail"].lower() or "invalid" in exe_res.json()["detail"].lower()

    # Disallowed file extension (.sh)
    sh_script = b"#!/bin/bash\necho 'exploit'\n"
    disallowed_res = client.post(
        "/api/resumes/upload",
        headers=cand_headers,
        files={"file": ("script.sh", io.BytesIO(sh_script), "application/x-sh")},
    )
    assert disallowed_res.status_code == 400


# ── 2. File Size Boundary Enforcement ────────────────────────────────────────

def test_resume_upload_size_limits(client: TestClient):
    """Enforces non-empty and strict 15MB upper limits."""
    cand_token, _ = _create_candidate(client, "Size Tester", "size.tester@example.com")
    cand_headers = {"Authorization": f"Bearer {cand_token}"}

    # 1. Zero-byte file rejected
    empty_res = client.post(
        "/api/resumes/upload",
        headers=cand_headers,
        files={"file": ("empty.pdf", io.BytesIO(b""), "application/pdf")},
    )
    assert empty_res.status_code == 400
    assert "empty" in empty_res.json()["detail"].lower()

    # 2. Oversized file (> 15MB) rejected with 413
    oversized_bytes = b"%PDF-1.4\n" + b"X" * (15 * 1024 * 1024 + 10)
    oversized_res = client.post(
        "/api/resumes/upload",
        headers=cand_headers,
        files={"file": ("huge.pdf", io.BytesIO(oversized_bytes), "application/pdf")},
    )
    assert oversized_res.status_code == 413
    assert "exceeds" in oversized_res.json()["detail"].lower()


# ── 3. Database Persistence & Metadata ───────────────────────────────────────

def test_resume_db_record_and_candidate_profile_persistence(client: TestClient, db: Session):
    """Resume upload updates Resume row and CandidateProfile.resume_url."""
    cand_token, cand_user = _create_candidate(client, "Persist Tester", "persist.tester@example.com")
    cand_headers = {"Authorization": f"Bearer {cand_token}"}

    pdf_content = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\nSkills: Python, Django, PostgreSQL, AWS\n%%EOF"
    upload_res = client.post(
        "/api/resumes/upload",
        headers=cand_headers,
        files={"file": ("persist_resume.pdf", io.BytesIO(pdf_content), "application/pdf")},
    )
    assert upload_res.status_code == 201
    resume_id = upload_res.json()["data"]["id"]

    # Verify Resume record in DB
    resume_row = db.query(Resume).filter(Resume.id == resume_id).first()
    assert resume_row is not None
    assert str(resume_row.candidate_id) == str(cand_user["id"])
    assert resume_row.file_type == "pdf"
    assert resume_row.file_size == len(pdf_content)
    assert resume_row.storage_provider in ("supabase", "local")
    assert resume_row.storage_bucket == "resumes"
    assert resume_row.sha256_hash is not None
    assert "Python" in (resume_row.raw_text or "") or "Python" in (resume_row.parsed_data or "")
    assert "Python" in upload_res.json()["data"]["skills"]

    # Verify CandidateProfile record in DB and candidate profile endpoint
    cand_profile = db.query(CandidateProfile).filter(CandidateProfile.user_id == cand_user["id"]).first()
    assert cand_profile is not None

    profile_res = client.get("/api/candidate/profile", headers=cand_headers)
    assert profile_res.status_code == 200
    prof_data = profile_res.json()["data"]
    assert prof_data["resume"] is not None
    assert f"/api/resumes/{resume_id}/download" in prof_data["resume"]["url"]


# ── 4. Authorized Downloads (Bearer & Query Token) ───────────────────────────

def test_authorized_resume_download_bearer_and_query_token(client: TestClient):
    """Authorizes downloads via both Authorization header and ?token= query parameter."""
    cand_token, _ = _create_candidate(client, "Download Tester", "dl.tester@example.com")
    cand_headers = {"Authorization": f"Bearer {cand_token}"}

    pdf_content = b"%PDF-1.4\nUnique download content 123456789\n%%EOF"
    upload_res = client.post(
        "/api/resumes/upload",
        headers=cand_headers,
        files={"file": ("download_test.pdf", io.BytesIO(pdf_content), "application/pdf")},
    )
    assert upload_res.status_code == 201
    resume_id = upload_res.json()["data"]["id"]

    # 1. Candidate downloads via Bearer header
    header_dl = client.get(
        f"/api/resumes/{resume_id}/download",
        headers=cand_headers,
    )
    assert header_dl.status_code == 200
    assert header_dl.content == pdf_content
    assert header_dl.headers["content-type"] == "application/pdf"

    # 2. Candidate downloads via ?token= query param is rejected for security (P0-B)
    query_dl = client.get(
        f"/api/resumes/{resume_id}/download?token={cand_token}"
    )
    assert query_dl.status_code == 400

    # Secure download via single-use ticket
    ticket_res = client.post(
        f"/api/resumes/{resume_id}/ticket",
        headers=cand_headers,
    )
    assert ticket_res.status_code == 200
    ticket = ticket_res.json()["ticket"]
    ticket_dl = client.get(
        f"/api/resumes/{resume_id}/download?ticket={ticket}"
    )
    assert ticket_dl.status_code == 200
    assert ticket_dl.content == pdf_content

    # 3. Resume metadata endpoint
    meta_res = client.get(
        f"/api/resumes/{resume_id}",
        headers=cand_headers,
    )
    assert meta_res.status_code == 200
    assert meta_res.json()["data"]["id"] == resume_id

    # 4. Signed URL endpoint
    signed_res = client.get(
        f"/api/resumes/{resume_id}/signed-url",
        headers=cand_headers,
    )
    assert signed_res.status_code == 200
    assert "signedUrl" in signed_res.json()["data"]


# ── 5. Multi-Tenant Privacy and Access Control ───────────────────────────────

def test_resume_access_control_privacy(client: TestClient, db: Session):
    """Tests strict multi-tenant privacy:
    - 401 unauthenticated
    - 403 unrelated candidate
    - 200 authorized recruiter (candidate applied to their company)
    - 403 unauthorized recruiter (candidate did NOT apply to their company)
    """
    # Create Recruiter A (Acme Corp)
    recruiter_a_token, hr_user_a = _create_org_with_recruiter(client, "Acme Corp", "hr@acme.com")
    hr_a_headers = {"Authorization": f"Bearer {recruiter_a_token}"}

    # Create Recruiter B (Beta LLC)
    recruiter_b_token, _ = _create_org_with_recruiter(client, "Beta LLC", "hr@beta.com")
    hr_b_headers = {"Authorization": f"Bearer {recruiter_b_token}"}

    # Recruiter A posts a job
    job_res = client.post(
        "/api/jobs",
        headers=hr_a_headers,
        json={
            "title": "Backend Architect",
            "department": "Engineering",
            "location": "Bengaluru",
            "description": "Building mission-critical microservices.",
            "skillsRequired": "Python, FastAPI, PostgreSQL",
            "experienceMin": 3.0,
        },
    )
    assert job_res.status_code == 201
    job_id = job_res.json()["data"]["id"]

    # Create Candidate 1
    cand1_token, _ = _create_candidate(client, "Applicant Cand", "applicant@example.com")
    cand1_headers = {"Authorization": f"Bearer {cand1_token}"}

    # Candidate 1 uploads resume
    pdf_content = b"%PDF-1.4\nCandidate 1 Sensitive Resume Content\n%%EOF"
    upload_res = client.post(
        "/api/resumes/upload",
        headers=cand1_headers,
        files={"file": ("applicant_resume.pdf", io.BytesIO(pdf_content), "application/pdf")},
    )
    assert upload_res.status_code == 201
    resume1_id = upload_res.json()["data"]["id"]

    # Candidate 1 applies to Recruiter A's job
    app_res = client.post(
        "/api/applications",
        headers=cand1_headers,
        json={"jobId": job_id, "coverLetter": "Excited for this role!"},
    )
    assert app_res.status_code == 201

    # Create Candidate 2 (Unrelated candidate)
    cand2_token, _ = _create_candidate(client, "Unrelated Cand", "unrelated@example.com")
    cand2_headers = {"Authorization": f"Bearer {cand2_token}"}

    # 1. Unauthenticated download -> 401
    unauth_res = client.get(f"/api/resumes/{resume1_id}/download")
    assert unauth_res.status_code == 401

    # 2. Candidate 2 attempts to download Candidate 1's resume -> 403 Forbidden
    cand2_res = client.get(f"/api/resumes/{resume1_id}/download", headers=cand2_headers)
    assert cand2_res.status_code == 403

    # 3. Recruiter A (authorized company where candidate applied) -> 200 OK
    recruiter_a_dl = client.get(f"/api/resumes/{resume1_id}/download", headers=hr_a_headers)
    assert recruiter_a_dl.status_code == 200
    assert recruiter_a_dl.content == pdf_content

    # 4. Recruiter B (unrelated company where candidate never applied) -> 403 Forbidden
    recruiter_b_dl = client.get(f"/api/resumes/{resume1_id}/download", headers=hr_b_headers)
    assert recruiter_b_dl.status_code == 403


# ── 6. Multi-Layer Explainable AI Screening Execution ────────────────────────

def test_explainable_ai_screening_pipeline_execution(client: TestClient, db: Session):
    """Validates that application submission runs explainable screening and persists scores and skill breakdown."""
    hr_token, _ = _create_org_with_recruiter(client, "InnovateTech", "recruiter@innovate.com")
    hr_headers = {"Authorization": f"Bearer {hr_token}"}

    job_res = client.post(
        "/api/jobs",
        headers=hr_headers,
        json={
            "title": "Senior Python Engineer",
            "department": "Engineering",
            "location": "Remote",
            "description": "Looking for deep expertise in Python, FastAPI, Docker, and Redis.",
            "skillsRequired": "Python, FastAPI, Docker, Redis",
            "experienceMin": 2.0,
        },
    )
    assert job_res.status_code == 201
    job_id = job_res.json()["data"]["id"]

    cand_token, cand_user = _create_candidate(client, "Devon Expert", "devon.ai@example.com")
    cand_headers = {"Authorization": f"Bearer {cand_token}"}

    # Upload resume with matching and non-matching skills
    resume_bytes = b"%PDF-1.4\nResume with skills: Python, FastAPI, AWS, SQL\nExperience: 3 years\n%%EOF"
    upload_res = client.post(
        "/api/resumes/upload",
        headers=cand_headers,
        files={"file": ("devon_resume.pdf", io.BytesIO(resume_bytes), "application/pdf")},
    )
    assert upload_res.status_code == 201

    # Candidate submits application
    app_res = client.post(
        "/api/applications",
        headers=cand_headers,
        json={"jobId": job_id, "coverLetter": "Experienced in Python and FastAPI backend architectures."},
    )
    assert app_res.status_code == 201
    app_id = app_res.json()["data"]["id"]

    # Verify Application DB record has ai_score
    app_db = db.query(Application).filter(Application.id == app_id).first()
    assert app_db is not None
    assert app_db.ai_score is not None
    assert app_db.ai_score > 0

    # Verify Screening DB record was created
    screening_db = db.query(Screening).filter(Screening.application_id == app_id).first()
    assert screening_db is not None
    assert screening_db.overall_score is not None
    assert screening_db.skills_score is not None
    assert screening_db.experience_score is not None
    assert screening_db.education_score is not None
    assert screening_db.semantic_score is not None
    assert screening_db.explanation is not None

    # Verify ScreeningSkillResult DB breakdown rows
    skill_results = db.query(ScreeningSkillResult).filter(ScreeningSkillResult.screening_id == screening_db.id).all()
    assert len(skill_results) > 0
    skill_names = [sr.skill_name.lower() for sr in skill_results]
    assert "python" in skill_names or "fastapi" in skill_names


# ── 7. On-Demand Re-screening and Analysis Retrieval ─────────────────────────

def test_on_demand_rescreening_and_analysis_retrieval(client: TestClient, db: Session):
    """POST /api/analysis/application/{id} re-evaluates screening;
    GET /api/analysis/application/{id} returns explainable 3-layer data.
    """
    hr_token, _ = _create_org_with_recruiter(client, "QuantumCorp", "hr@quantum.com")
    hr_headers = {"Authorization": f"Bearer {hr_token}"}

    job_res = client.post(
        "/api/jobs",
        headers=hr_headers,
        json={
            "title": "Machine Learning Engineer",
            "department": "Data Science",
            "location": "Bengaluru",
            "description": "PyTorch, TensorFlow, NLP, and MLOps expertise.",
            "skillsRequired": "PyTorch, TensorFlow, NLP",
            "experienceMin": 1.0,
        },
    )
    assert job_res.status_code == 201
    job_id = job_res.json()["data"]["id"]

    cand_token, _ = _create_candidate(client, "Ravi ML", "ravi.ml@example.com")
    cand_headers = {"Authorization": f"Bearer {cand_token}"}

    pdf_bytes = b"%PDF-1.4\nSkills: PyTorch, NLP, Python\nEducation: M.Tech AI\n%%EOF"
    upload_res = client.post(
        "/api/resumes/upload",
        headers=cand_headers,
        files={"file": ("ravi_resume.pdf", io.BytesIO(pdf_bytes), "application/pdf")},
    )
    assert upload_res.status_code == 201

    app_res = client.post(
        "/api/applications",
        headers=cand_headers,
        json={"jobId": job_id, "coverLetter": "Applying for ML position."},
    )
    assert app_res.status_code == 201
    app_id = app_res.json()["data"]["id"]

    # 1. On-demand re-screening triggered by HR
    rescreen_res = client.post(
        f"/api/analysis/application/{app_id}",
        headers=hr_headers,
    )
    assert rescreen_res.status_code == 200, rescreen_res.text
    rescreen_data = rescreen_res.json()["data"]
    assert "overallScore" in rescreen_data
    assert "skillsScore" in rescreen_data
    assert "experienceScore" in rescreen_data
    assert "educationScore" in rescreen_data
    assert "semanticScore" in rescreen_data
    assert "eligibilityPassed" in rescreen_data
    assert "skillResults" in rescreen_data
    assert isinstance(rescreen_data["skillResults"], list)

    # 2. Candidate retrieves their own analysis
    cand_analysis_res = client.get(
        f"/api/analysis/application/{app_id}",
        headers=cand_headers,
    )
    assert cand_analysis_res.status_code == 200
    cand_analysis = cand_analysis_res.json()["data"]
    assert cand_analysis["overallScore"] == rescreen_data["overallScore"]

    # 3. Unauthorized other recruiter receives 403 Forbidden
    other_hr_token, _ = _create_org_with_recruiter(client, "Unrelated Org", "hr@unrelated.com")
    forbidden_analysis = client.get(
        f"/api/analysis/application/{app_id}",
        headers={"Authorization": f"Bearer {other_hr_token}"},
    )
    assert forbidden_analysis.status_code == 403


# ── 8. Recruiter Candidates View Enrichment ──────────────────────────────────

def test_recruiter_candidates_card_enrichment(client: TestClient):
    """GET /api/recruiter/candidates returns cards with resumeUrl, resumeId, and screening breakdown."""
    hr_token, _ = _create_org_with_recruiter(client, "Starlight Tech", "talent@starlight.com")
    hr_headers = {"Authorization": f"Bearer {hr_token}"}

    job_res = client.post(
        "/api/jobs",
        headers=hr_headers,
        json={
            "title": "Frontend Lead",
            "department": "UI/UX",
            "location": "Hyderabad",
            "description": "React, Tailwind, TypeScript",
            "skillsRequired": "React, TypeScript, CSS",
            "experienceMin": 2.0,
        },
    )
    assert job_res.status_code == 201
    job_id = job_res.json()["data"]["id"]

    cand_token, _ = _create_candidate(client, "Priya Sharma", "priya.frontend@example.com")
    cand_headers = {"Authorization": f"Bearer {cand_token}"}

    pdf_bytes = b"%PDF-1.4\nSkills: React, TypeScript, Redux, CSS\nExperience: 4 years\n%%EOF"
    upload_res = client.post(
        "/api/resumes/upload",
        headers=cand_headers,
        files={"file": ("priya_resume.pdf", io.BytesIO(pdf_bytes), "application/pdf")},
    )
    assert upload_res.status_code == 201
    resume_id = upload_res.json()["data"]["id"]

    app_res = client.post(
        "/api/applications",
        headers=cand_headers,
        json={"jobId": job_id, "coverLetter": "Ready to lead frontend."},
    )
    assert app_res.status_code == 201

    # Fetch recruiter candidates list
    candidates_res = client.get(
        "/api/recruiter/candidates",
        headers=hr_headers,
    )
    assert candidates_res.status_code == 200
    candidates = candidates_res.json()["data"]
    assert len(candidates) >= 1

    matched = next((c for c in candidates if c["name"] == "Priya Sharma"), None)
    assert matched is not None
    assert matched["resumeUploaded"] is True
    assert matched["resumeId"] == resume_id
    assert f"/api/resumes/{resume_id}/download" in matched["resumeUrl"]
    assert matched["screening"] is not None
    assert "overallScore" in matched["screening"]
    assert "skillsScore" in matched["screening"]
    assert "skillResults" in matched["screening"]


def test_resume_upload_role_authorization(client: TestClient, db: Session):
    """B1 regression: POST /api/resumes/upload allows candidate/admin and rejects unauthenticated/HR/recruiter/hiring_manager."""
    from app.core.security import create_access_token, hash_password
    from app.db.models.user import User

    pdf_content = b"%PDF-1.4\nAuthorized Resume Upload Test\n%%EOF"

    # 1. Unauthenticated -> 401
    unauth = client.post(
        "/api/resumes/upload",
        files={"file": ("unauth.pdf", io.BytesIO(pdf_content), "application/pdf")},
    )
    assert unauth.status_code == 401

    # 2. HR / Recruiter / Hiring Manager -> 403
    hr_token, _ = _create_org_with_recruiter(client, "UploadGuardOrg", "hr_upload_guard@test.com")
    hr_res = client.post(
        "/api/resumes/upload",
        headers={"Authorization": f"Bearer {hr_token}"},
        files={"file": ("hr.pdf", io.BytesIO(pdf_content), "application/pdf")},
    )
    assert hr_res.status_code == 403

    recruiter_user = User(
        email="rec_only_upload@test.com",
        full_name="Recruiter Only",
        role="recruiter",
        password_hash=hash_password(_STRONG_PASS),
        is_verified=True,
    )
    hm_user = User(
        email="hm_only_upload@test.com",
        full_name="Hiring Manager Only",
        role="hiring_manager",
        password_hash=hash_password(_STRONG_PASS),
        is_verified=True,
    )
    admin_user = User(
        email="admin_upload@test.com",
        full_name="Platform Admin",
        role="admin",
        password_hash=hash_password(_STRONG_PASS),
        is_verified=True,
    )
    db.add_all([recruiter_user, hm_user, admin_user])
    db.commit()

    rec_token = create_access_token(user_id=recruiter_user.id, role="recruiter", email=recruiter_user.email)
    hm_token = create_access_token(user_id=hm_user.id, role="hiring_manager", email=hm_user.email)
    admin_token = create_access_token(user_id=admin_user.id, role="admin", email=admin_user.email)

    rec_res = client.post(
        "/api/resumes/upload",
        headers={"Authorization": f"Bearer {rec_token}"},
        files={"file": ("rec.pdf", io.BytesIO(pdf_content), "application/pdf")},
    )
    assert rec_res.status_code == 403

    hm_res = client.post(
        "/api/resumes/upload",
        headers={"Authorization": f"Bearer {hm_token}"},
        files={"file": ("hm.pdf", io.BytesIO(pdf_content), "application/pdf")},
    )
    assert hm_res.status_code == 403

    # 3. Candidate & Admin -> 201 (and invalid extension still rejected 400 for authorized users)
    cand_token, _ = _create_candidate(client, "Legit Cand", "legit_cand_upload@test.com", complete_profile=False)
    cand_res = client.post(
        "/api/resumes/upload",
        headers={"Authorization": f"Bearer {cand_token}"},
        files={"file": ("cand.pdf", io.BytesIO(pdf_content), "application/pdf")},
    )
    assert cand_res.status_code == 201, cand_res.text

    admin_res = client.post(
        "/api/resumes/upload",
        headers={"Authorization": f"Bearer {admin_token}"},
        files={"file": ("admin.pdf", io.BytesIO(pdf_content), "application/pdf")},
    )
    assert admin_res.status_code == 201, admin_res.text

    bad_ext = client.post(
        "/api/resumes/upload",
        headers={"Authorization": f"Bearer {cand_token}"},
        files={"file": ("bad.exe", io.BytesIO(b"MZ12345"), "application/octet-stream")},
    )
    assert bad_ext.status_code == 400

    # Clean up generated files via DELETE
    client.delete(f"/api/resumes/{cand_res.json()['data']['id']}", headers={"Authorization": f"Bearer {cand_token}"})
    client.delete(f"/api/resumes/{admin_res.json()['data']['id']}", headers={"Authorization": f"Bearer {admin_token}"})


def test_b2_resume_access_strict_application_and_active_org_isolation(client: TestClient, db: Session):
    """B2 regression:
    - Recruiter access requires Application.resume_id match + active organization scope.
    - Same candidate's other resumes (unsubmitted or submitted to another org) are denied (403).
    - Applications with resume_id=None never unlock candidate's other resumes.
    - Multi-org recruiters only see resumes in their currently active org (header/JWT/default),
      and download tickets remain bound to the issuing org.
    - Enforced across metadata, signed-url, ticket, download, embeddings/status, embeddings/regenerate.
    """
    from unittest.mock import AsyncMock, patch
    from app.core.security import create_access_token, hash_password

    hr_a_token, hr_a_user = _create_org_with_recruiter(client, "B2OrgAlpha", "hr_b2_alpha@test.com")
    hr_b_token, hr_b_user = _create_org_with_recruiter(client, "B2OrgBeta", "hr_b2_beta@test.com")
    hr_c_token, hr_c_user = _create_org_with_recruiter(client, "B2OrgGamma", "hr_b2_gamma@test.com")

    org_a_id = str(hr_a_user["organization_id"])
    org_b_id = str(hr_b_user["organization_id"])
    org_c_id = str(hr_c_user["organization_id"])

    org_a_uuid = uuid.UUID(org_a_id)
    org_b_uuid = uuid.UUID(org_b_id)
    org_c_uuid = uuid.UUID(org_c_id)

    cand_token, cand_user = _create_candidate(client, "MultiResume Cand", "cand_b2_multi@test.com")
    cand_id = str(cand_user["id"])
    other_cand_token, _ = _create_candidate(client, "Other Cand B2", "other_cand_b2@test.com")

    # Upload 3 distinct resumes for the same candidate
    uploaded_ids = []
    for label in ("alpha", "beta", "private"):
        pdf_bytes = f"%PDF-1.4\nResume-{label}-{uuid.uuid4().hex}\n%%EOF".encode("utf-8")
        up = client.post(
            "/api/resumes/upload",
            headers={"Authorization": f"Bearer {cand_token}"},
            files={"file": (f"{label}.pdf", io.BytesIO(pdf_bytes), "application/pdf")},
        )
        assert up.status_code == 201, up.text
        uploaded_ids.append(up.json()["data"]["id"])

    resume_a_id, resume_b_id, resume_priv_id = uploaded_ids

    # Create one job in each org and matching applications
    job_a = Job(
        organization_id=org_a_uuid,
        title="Backend Engineer Alpha",
        raw_description="FastAPI Python Engineer",
        status="Active",
    )
    job_b = Job(
        organization_id=org_b_uuid,
        title="Backend Engineer Beta",
        raw_description="FastAPI Python Engineer",
        status="Active",
    )
    job_c = Job(
        organization_id=org_c_uuid,
        title="Backend Engineer Gamma",
        raw_description="FastAPI Python Engineer",
        status="Active",
    )
    db.add_all([job_a, job_b, job_c])
    db.flush()

    cand_uuid = uuid.UUID(cand_id)
    db.add(Application(job_id=job_a.id, candidate_id=cand_uuid, resume_id=uuid.UUID(resume_a_id), status="Applied"))
    db.add(Application(job_id=job_b.id, candidate_id=cand_uuid, resume_id=uuid.UUID(resume_b_id), status="Applied"))
    # Gamma application has NO resume attached: must NOT unlock candidate's other resumes
    db.add(Application(job_id=job_c.id, candidate_id=cand_uuid, resume_id=None, status="Applied"))

    from app.services.consent import CURRENT_AI_CONSENT_POLICY_VERSION, ConsentService

    cand_obj = db.query(User).filter(User.id == cand_uuid).first()
    ConsentService.grant_consent(db, cand_obj, policy_version=CURRENT_AI_CONSENT_POLICY_VERSION)

    # Multi-org recruiter belonging to both Alpha and Beta, plus restricted-role member & admin
    multi_rec = User(
        email="multi_org_rec_b2@test.com",
        full_name="Multi Org Recruiter",
        role="recruiter",
        password_hash=hash_password(_STRONG_PASS),
        is_verified=True,
    )
    guest_rec = User(
        email="guest_role_b2@test.com",
        full_name="Limited Member",
        role="recruiter",
        password_hash=hash_password(_STRONG_PASS),
        is_verified=True,
    )
    admin_user = User(
        email="admin_b2@test.com",
        full_name="Admin User B2",
        role="admin",
        password_hash=hash_password(_STRONG_PASS),
        is_verified=True,
    )
    db.add_all([multi_rec, guest_rec, admin_user])
    db.flush()

    m_alpha = OrganizationMembership(organization_id=org_a_uuid, user_id=multi_rec.id, role="recruiter")
    m_beta = OrganizationMembership(organization_id=org_b_uuid, user_id=multi_rec.id, role="hiring_manager")
    m_guest = OrganizationMembership(organization_id=org_a_uuid, user_id=guest_rec.id, role="guest")
    db.add_all([m_alpha, m_beta, m_guest])
    db.commit()

    multi_token_no_org = create_access_token(user_id=multi_rec.id, role="recruiter", email=multi_rec.email)
    multi_token_beta = create_access_token(
        user_id=multi_rec.id, role="recruiter", email=multi_rec.email, organization_id=org_b_uuid
    )
    guest_token = create_access_token(
        user_id=guest_rec.id, role="recruiter", email=guest_rec.email, organization_id=org_a_uuid
    )
    admin_token = create_access_token(user_id=admin_user.id, role="admin", email=admin_user.email)

    mock_pipeline_res = {
        "status": "completed",
        "total_sections": 1,
        "sections_generated": 1,
        "sections_reused": 0,
        "model_name": "gemini-embedding-2",
        "dimensions": 768,
    }

    try:
        with patch(
            "app.services.embedding_pipeline.process_resume_embeddings",
            new_callable=AsyncMock,
            return_value=mock_pipeline_res,
        ):
            def _assert_all_endpoints(res_id: str, headers: dict, expected_status: int):
                assert client.get(f"/api/resumes/{res_id}", headers=headers).status_code == expected_status
                assert client.get(f"/api/resumes/{res_id}/signed-url", headers=headers).status_code == expected_status
                assert client.post(f"/api/resumes/{res_id}/ticket", headers=headers).status_code == expected_status
                assert client.get(f"/api/resumes/{res_id}/download", headers=headers).status_code == expected_status
                assert client.get(f"/api/resumes/{res_id}/embeddings/status", headers=headers).status_code == expected_status
                assert client.post(f"/api/resumes/{res_id}/embeddings/regenerate", headers=headers).status_code == expected_status

            # 1. Alpha HR accesses resume_a (200) but NEVER resume_b or private resume (403)
            _assert_all_endpoints(resume_a_id, {"Authorization": f"Bearer {hr_a_token}"}, 200)
            _assert_all_endpoints(resume_b_id, {"Authorization": f"Bearer {hr_a_token}"}, 403)
            _assert_all_endpoints(resume_priv_id, {"Authorization": f"Bearer {hr_a_token}"}, 403)

            # 2. Gamma HR (cand applied without resume_id) cannot access ANY resume of cand (403)
            _assert_all_endpoints(resume_a_id, {"Authorization": f"Bearer {hr_c_token}"}, 403)
            _assert_all_endpoints(resume_b_id, {"Authorization": f"Bearer {hr_c_token}"}, 403)
            _assert_all_endpoints(resume_priv_id, {"Authorization": f"Bearer {hr_c_token}"}, 403)

            # 3. Multi-org recruiter switching active org via X-Organization-Id or JWT org_id
            alpha_headers = {"Authorization": f"Bearer {multi_token_no_org}", "X-Organization-Id": org_a_id}
            beta_headers = {"Authorization": f"Bearer {multi_token_no_org}", "X-Organization-Id": org_b_id}
            _assert_all_endpoints(resume_a_id, alpha_headers, 200)
            _assert_all_endpoints(resume_b_id, alpha_headers, 403)
            _assert_all_endpoints(resume_b_id, beta_headers, 200)
            _assert_all_endpoints(resume_a_id, beta_headers, 403)

            # JWT org_id claim scopes access when no X-Organization-Id header is present
            _assert_all_endpoints(resume_b_id, {"Authorization": f"Bearer {multi_token_beta}"}, 200)
            _assert_all_endpoints(resume_a_id, {"Authorization": f"Bearer {multi_token_beta}"}, 403)

            # Malformed or unauthorized X-Organization-Id
            bad_org = client.get(
                f"/api/resumes/{resume_a_id}",
                headers={"Authorization": f"Bearer {multi_token_no_org}", "X-Organization-Id": "not-a-uuid"},
            )
            assert bad_org.status_code == 400
            _assert_all_endpoints(
                resume_a_id,
                {"Authorization": f"Bearer {multi_token_no_org}", "X-Organization-Id": org_c_id},
                403,
            )

            # 4. Org role without view_candidates permission is denied (403)
            _assert_all_endpoints(resume_a_id, {"Authorization": f"Bearer {guest_token}"}, 403)

            # 5. Ticket issued for Alpha works via ?ticket=, rejects conflicting org header, and fails if membership removed
            t_res1 = client.post(f"/api/resumes/{resume_a_id}/ticket", headers=alpha_headers)
            assert t_res1.status_code == 200
            ticket_1 = t_res1.json()["ticket"]
            dl_mismatch = client.get(
                f"/api/resumes/{resume_a_id}/download?ticket={ticket_1}",
                headers={"X-Organization-Id": org_b_id},
            )
            assert dl_mismatch.status_code == 403

            t_res2 = client.post(f"/api/resumes/{resume_a_id}/ticket", headers=alpha_headers)
            assert t_res2.status_code == 200
            ticket_2 = t_res2.json()["ticket"]
            dl_ok = client.get(f"/api/resumes/{resume_a_id}/download?ticket={ticket_2}")
            assert dl_ok.status_code == 200

            t_res3 = client.post(f"/api/resumes/{resume_a_id}/ticket", headers=alpha_headers)
            assert t_res3.status_code == 200
            ticket_3 = t_res3.json()["ticket"]
            db.delete(m_alpha)
            db.commit()
            dl_revoked = client.get(f"/api/resumes/{resume_a_id}/download?ticket={ticket_3}")
            assert dl_revoked.status_code == 403

            # 6. Other candidate rejected (403); candidate owner & platform admin allowed (200)
            _assert_all_endpoints(resume_a_id, {"Authorization": f"Bearer {other_cand_token}"}, 403)
            _assert_all_endpoints(resume_priv_id, {"Authorization": f"Bearer {cand_token}"}, 200)
            _assert_all_endpoints(resume_priv_id, {"Authorization": f"Bearer {admin_token}"}, 200)
    finally:
        for rid in uploaded_ids:
            client.delete(f"/api/resumes/{rid}", headers={"Authorization": f"Bearer {cand_token}"})


def test_b5_candidate_analysis_strips_internal_review_and_override_fields(client: TestClient, db: Session):
    """B5 regression: GET /api/analysis/application/{app_id} must omit internal HR/recruiter
    fields (recruiterOverride*, needsHumanReview, humanReviewReasons) from candidate owners while
    still returning them to authorized owning-org recruiters and platform admins.
    """
    import json
    from app.core.security import hash_password

    hr_a_token, hr_a_user = _create_org_with_recruiter(client, "B5PrivacyAlpha", "hr_b5_alpha@test.com")
    hr_b_token, hr_b_user = _create_org_with_recruiter(client, "B5PrivacyBeta", "hr_b5_beta@test.com")
    cand_token, cand_user = _create_candidate(client, "Privacy Cand", "cand_b5@test.com")
    other_cand_token, _ = _create_candidate(client, "Other Cand B5", "other_cand_b5@test.com")

    org_a_uuid = uuid.UUID(str(hr_a_user["organization_id"]))
    org_b_uuid = uuid.UUID(str(hr_b_user["organization_id"]))
    cand_uuid = uuid.UUID(str(cand_user["id"]))

    admin_user = User(
        email="admin_b5@test.com",
        full_name="Admin B5",
        role="admin",
        password_hash=hash_password(_STRONG_PASS),
        is_verified=True,
    )
    db.add(admin_user)
    db.flush()
    admin_token = create_access_token(user_id=admin_user.id, role="admin", email=admin_user.email)

    # Also test multi-org recruiter belonging to both Alpha & Beta
    multi_rec = User(
        email="multi_b5@test.com",
        full_name="Multi Rec B5",
        role="recruiter",
        password_hash=hash_password(_STRONG_PASS),
        is_verified=True,
    )
    db.add(multi_rec)
    db.flush()
    db.add(OrganizationMembership(organization_id=org_a_uuid, user_id=multi_rec.id, role="recruiter"))
    db.add(OrganizationMembership(organization_id=org_b_uuid, user_id=multi_rec.id, role="recruiter"))

    job = Job(
        organization_id=org_a_uuid,
        title="Staff Backend Engineer",
        raw_description="Python, FastAPI, PostgreSQL",
        required_skills="Python, FastAPI, PostgreSQL",
        status="Active",
    )
    db.add(job)
    db.flush()

    app_obj = Application(job_id=job.id, candidate_id=cand_uuid, status="Applied")
    db.add(app_obj)
    db.flush()

    secret_note = "CONFIDENTIAL: Strong hire override pending compensation review."
    screening = Screening(
        application_id=app_obj.id,
        job_id=job.id,
        candidate_id=cand_uuid,
        overall_score=72.0,
        skills_score=80.0,
        experience_score=70.0,
        education_score=85.0,
        semantic_score=65.0,
        eligibility_passed=True,
        eligibility_reasons=json.dumps(["All hard requirements met."]),
        needs_human_review=True,
        human_review_reasons=json.dumps(["Manual salary expectation verification required."]),
        strengths=json.dumps(["Python", "FastAPI"]),
        gaps=json.dumps(["PostgreSQL tuning"]),
        explanation="Candidate matches core backend skills.",
        recruiter_override=True,
        recruiter_override_score=91.5,
        recruiter_override_notes=secret_note,
    )
    db.add(screening)
    db.commit()

    multi_token = create_access_token(user_id=multi_rec.id, role="recruiter", email=multi_rec.email)

    # 1. Unauthenticated -> 401
    assert client.get(f"/api/analysis/application/{app_obj.id}").status_code == 401

    # 2. Candidate owner receives 200 with public breakdown and ZERO internal review/override fields
    cand_res = client.get(
        f"/api/analysis/application/{app_obj.id}",
        headers={"Authorization": f"Bearer {cand_token}"},
    )
    assert cand_res.status_code == 200, cand_res.text
    cand_data = cand_res.json()["data"]
    assert cand_data["overallScore"] == 72.0
    assert cand_data["skillsScore"] == 80.0
    assert cand_data["explanation"] == "Candidate matches core backend skills."
    assert cand_data["strengths"] == ["Python", "FastAPI"]
    assert cand_data["gaps"] == ["PostgreSQL tuning"]

    for forbidden_key in (
        "recruiterOverride",
        "recruiterOverrideScore",
        "recruiterOverrideNotes",
        "needsHumanReview",
        "humanReviewReasons",
    ):
        assert forbidden_key not in cand_data
    assert secret_note not in cand_res.text
    assert "Manual salary expectation" not in cand_res.text

    # 3. Other candidate & cross-org recruiter -> 403
    assert client.get(
        f"/api/analysis/application/{app_obj.id}",
        headers={"Authorization": f"Bearer {other_cand_token}"},
    ).status_code == 403
    assert client.get(
        f"/api/analysis/application/{app_obj.id}",
        headers={"Authorization": f"Bearer {hr_b_token}"},
    ).status_code == 403

    # Multi-org recruiter scoped to Org B must NOT view Org A analysis (403)
    assert client.get(
        f"/api/analysis/application/{app_obj.id}",
        headers={"Authorization": f"Bearer {multi_token}", "X-Organization-Id": str(org_b_uuid)},
    ).status_code == 403

    # 4. Authorized Org A HR and Platform Admin see full internal fields
    for tok in (hr_a_token, admin_token):
        auth_res = client.get(
            f"/api/analysis/application/{app_obj.id}",
            headers={"Authorization": f"Bearer {tok}"},
        )
        assert auth_res.status_code == 200, auth_res.text
        auth_data = auth_res.json()["data"]
        assert auth_data["needsHumanReview"] is True
        assert auth_data["humanReviewReasons"] == ["Manual salary expectation verification required."]
        assert auth_data["recruiterOverride"] is True
        assert auth_data["recruiterOverrideScore"] == 91.5
        assert auth_data["recruiterOverrideNotes"] == secret_note

    # 5. Admin without OrganizationMembership can also trigger POST re-screening without AttributeError
    rescreen_admin = client.post(
        f"/api/analysis/application/{app_obj.id}",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert rescreen_admin.status_code == 200, rescreen_admin.text


def test_b5_applications_endpoints_strip_human_review_from_analysis_data(client: TestClient, db: Session):
    """B5 remediation regression:
    - Candidate-facing /api/applications/* responses must omit analysis_data.humanReview while
      preserving legitimate candidate-visible analysis fields and leaving ORM/DB data untouched.
    - Applies across POST /api/applications, GET /api/applications, /mine, /my, /candidate, and /{app_id}.
    - A candidate owner who also has an unrelated/inactive-context recruiter membership still receives
      candidate-safe serialization, while authorized owning-org recruiters and admins retain humanReview.
    """
    import json
    from app.core.security import hash_password

    hr_a_token, hr_a_user = _create_org_with_recruiter(client, "B5AppAlpha", "hr_b5app_alpha@test.com")
    hr_b_token, hr_b_user = _create_org_with_recruiter(client, "B5AppBeta", "hr_b5app_beta@test.com")
    hr_a_headers = {"Authorization": f"Bearer {hr_a_token}"}

    org_a_uuid = uuid.UUID(str(hr_a_user["organization_id"]))
    org_b_uuid = uuid.UUID(str(hr_b_user["organization_id"]))

    # Create a job whose high experience bar triggers needsHumanReview=True during POST /api/applications
    job_res = client.post(
        "/api/jobs",
        headers=hr_a_headers,
        json={
            "title": "Principal Systems Engineer",
            "department": "Platform",
            "location": "Bengaluru",
            "description": "Deep distributed systems expertise required.",
            "skillsRequired": "Python, FastAPI",
            "experienceMin": 12.0,
            "status": "Active",
        },
    )
    assert job_res.status_code == 201, job_res.text
    job_id = job_res.json()["data"]["id"]

    cand_token, cand_user = _create_candidate(client, "App Privacy Cand", "cand_b5app@test.com")
    cand_headers = {"Authorization": f"Bearer {cand_token}"}
    cand_uuid = uuid.UUID(str(cand_user["id"]))

    pdf_bytes = b"%PDF-1.4\nSkills: Python, FastAPI\nExperience: 2 years\n%%EOF"
    up_res = client.post(
        "/api/resumes/upload",
        headers=cand_headers,
        files={"file": ("cand_b5app.pdf", io.BytesIO(pdf_bytes), "application/pdf")},
    )
    assert up_res.status_code == 201, up_res.text
    uploaded_resume_id = up_res.json()["data"]["id"]

    try:
        # 1. POST /api/applications response must exclude humanReview while DB persists it
        post_app = client.post(
            "/api/applications",
            headers=cand_headers,
            json={"jobId": job_id, "coverLetter": "Applying for Principal role."},
        )
        assert post_app.status_code == 201, post_app.text
        post_data = post_app.json()["data"]
        app_id = post_data["id"]

        post_analysis = json.loads(post_data["analysis_data"])
        assert "humanReview" not in post_analysis
        assert "eligibility" in post_analysis
        assert "semanticMatch" in post_analysis

        # Verify ORM / DB record was NOT stripped or mutated and inject explicit sentinel reason
        db.expire_all()
        app_db = db.query(Application).filter(Application.id == uuid.UUID(app_id)).first()
        assert app_db is not None and app_db.analysis_data is not None
        db_analysis = json.loads(app_db.analysis_data)
        assert "humanReview" in db_analysis
        sentinel_reason = "CONFIDENTIAL_INTERNAL_HUMAN_REVIEW_CALIBRATION"
        db_analysis["humanReview"] = {"needsReview": True, "reasons": [sentinel_reason]}
        app_db.analysis_data = json.dumps(db_analysis)
        db.commit()

        # Even if candidate user has a stray OrganizationMembership row in Org A, role=candidate stays candidate-safe
        db.add(OrganizationMembership(organization_id=org_a_uuid, user_id=cand_uuid, role="recruiter"))
        db.commit()

        def _assert_candidate_safe_item(item: dict):
            assert item["analysis_data"] is not None
            parsed = json.loads(item["analysis_data"])
            assert "humanReview" not in parsed
            assert "human_review" not in parsed
            assert "needsHumanReview" not in parsed
            assert "humanReviewReasons" not in parsed
            assert "eligibility" in parsed
            assert "semanticMatch" in parsed
            assert sentinel_reason not in json.dumps(item)

        def _assert_recruiter_retained_item(item: dict):
            assert item["analysis_data"] is not None
            parsed = json.loads(item["analysis_data"])
            assert "humanReview" in parsed
            assert parsed["humanReview"]["needsReview"] is True
            assert sentinel_reason in parsed["humanReview"]["reasons"]

        # 2. All candidate-facing endpoints omit humanReview
        for path in (
            "/api/applications",
            "/api/applications/mine",
            "/api/applications/my",
            "/api/applications/candidate",
        ):
            res = client.get(path, headers=cand_headers)
            assert res.status_code == 200, f"{path}: {res.text}"
            items = res.json()["data"]
            matched = [it for it in items if it["id"] == app_id]
            assert len(matched) == 1
            _assert_candidate_safe_item(matched[0])

        cand_detail = client.get(f"/api/applications/{app_id}", headers=cand_headers)
        assert cand_detail.status_code == 200
        _assert_candidate_safe_item(cand_detail.json()["data"])

        # 3. Recruiter who applied as candidate to Org A while holding Org B (or Org B active context)
        # still receives candidate-safe serialization on their own application
        dual_rec = User(
            email="dual_role_b5app@test.com",
            full_name="Dual Role Recruiter",
            role="recruiter",
            password_hash=hash_password(_STRONG_PASS),
            is_verified=True,
        )
        admin_user = User(
            email="admin_b5app@test.com",
            full_name="Admin B5App",
            role="admin",
            password_hash=hash_password(_STRONG_PASS),
            is_verified=True,
        )
        db.add_all([dual_rec, admin_user])
        db.flush()
        # Dual recruiter belongs to Org B (primary) and Org A (secondary)
        db.add(OrganizationMembership(organization_id=org_b_uuid, user_id=dual_rec.id, role="recruiter"))
        db.add(OrganizationMembership(organization_id=org_a_uuid, user_id=dual_rec.id, role="recruiter"))

        dual_app = Application(
            job_id=uuid.UUID(job_id),
            candidate_id=dual_rec.id,
            status="applied",
            ai_score=76.0,
            analysis_data=json.dumps(
                {
                    "skills": {"score": 80.0, "matched": ["Python"], "missing": []},
                    "eligibility": {"passed": True, "reasons": []},
                    "semanticMatch": {"score": 72.0},
                    "humanReview": {"needsReview": True, "reasons": [sentinel_reason]},
                }
            ),
        )
        db.add(dual_app)
        db.commit()

        dual_token_org_b = create_access_token(
            user_id=dual_rec.id, role="recruiter", email=dual_rec.email, organization_id=org_b_uuid
        )
        dual_token_org_a = create_access_token(
            user_id=dual_rec.id, role="recruiter", email=dual_rec.email, organization_id=org_a_uuid
        )
        admin_token = create_access_token(user_id=admin_user.id, role="admin", email=admin_user.email)

        # Dual recruiter accessing via active Org B (header or JWT org_b) -> candidate-safe ONLY
        for headers in (
            {"Authorization": f"Bearer {dual_token_org_b}"},
            {"Authorization": f"Bearer {dual_token_org_a}", "X-Organization-Id": str(org_b_uuid)},
        ):
            res_dual_cand = client.get(f"/api/applications/{dual_app.id}", headers=headers)
            assert res_dual_cand.status_code == 200
            _assert_candidate_safe_item(res_dual_cand.json()["data"])

        # Dual recruiter viewing own candidate list (/mine) -> candidate-safe
        mine_dual = client.get("/api/applications/mine", headers={"Authorization": f"Bearer {dual_token_org_a}"})
        assert mine_dual.status_code == 200
        matched_dual = [it for it in mine_dual.json()["data"] if it["id"] == str(dual_app.id)]
        assert len(matched_dual) == 1
        _assert_candidate_safe_item(matched_dual[0])

        # 4. Authorized owning-org HR / Org A recruiter & admin retain internal humanReview
        for auth_headers in (
            hr_a_headers,
            {"Authorization": f"Bearer {dual_token_org_a}"},
            {"Authorization": f"Bearer {admin_token}"},
        ):
            rec_detail = client.get(f"/api/applications/{app_id}", headers=auth_headers)
            assert rec_detail.status_code == 200
            _assert_recruiter_retained_item(rec_detail.json()["data"])

        for list_path in (
            "/api/applications",
            "/api/applications/organization",
            f"/api/applications/job/{job_id}",
        ):
            rec_list = client.get(list_path, headers=hr_a_headers)
            assert rec_list.status_code == 200
            matched_hr = [it for it in rec_list.json()["data"] if it["id"] == app_id]
            assert len(matched_hr) == 1
            _assert_recruiter_retained_item(matched_hr[0])

        status_res = client.patch(
            f"/api/applications/{app_id}/status",
            headers=hr_a_headers,
            json={"status": "shortlisted"},
        )
        assert status_res.status_code == 200
        _assert_recruiter_retained_item(status_res.json()["data"])

        # Cross-org recruiter gets 403 on detail
        assert (
            client.get(
                f"/api/applications/{app_id}",
                headers={"Authorization": f"Bearer {hr_b_token}"},
            ).status_code
            == 403
        )

        # 5. Confirm DB record still retains original humanReview (no ORM mutation)
        db.expire_all()
        final_db_app = db.query(Application).filter(Application.id == uuid.UUID(app_id)).first()
        final_db_analysis = json.loads(final_db_app.analysis_data)
        assert final_db_analysis["humanReview"]["needsReview"] is True
        assert sentinel_reason in final_db_analysis["humanReview"]["reasons"]
    finally:
        client.delete(f"/api/resumes/{uploaded_resume_id}", headers=cand_headers)


def test_issue4_case_insensitive_nested_and_fail_closed_analysis_sanitization(client: TestClient, db: Session):
    """Issue 4 regression:
    - Case-insensitive removal of all mixed-case humanReview / recruiterOverride variants.
    - Recursive removal across dicts, lists, and valid nested JSON strings without mutating ORM data.
    - Preserves original legitimate field names and values.
    - Fails closed (returns None) on unparseable/malformed strings for candidate-facing responses
      while preserving authorized HR/admin visibility.
    """
    import json
    from app.api.applications import _serialize_analysis_data, application_to_dict
    from app.core.security import hash_password

    hr_token, hr_user = _create_org_with_recruiter(client, "Issue4Org", "hr_issue4@test.com")
    cand_token, cand_user = _create_candidate(client, "Issue4 Cand", "cand_issue4@test.com", complete_profile=False)
    admin_user = User(
        email="admin_issue4@test.com",
        full_name="Admin Issue4",
        role="admin",
        password_hash=hash_password(_STRONG_PASS),
        is_verified=True,
    )
    db.add(admin_user)
    db.flush()

    org_uuid = uuid.UUID(str(hr_user["organization_id"]))
    cand_uuid = uuid.UUID(str(cand_user["id"]))
    job = Job(
        organization_id=org_uuid,
        title="Backend Security Role",
        raw_description="FastAPI, Security",
        required_skills="Python, FastAPI",
        status="Active",
    )
    job2 = Job(
        organization_id=org_uuid,
        title="Platform Security Role",
        raw_description="FastAPI, Security",
        required_skills="Python, FastAPI",
        status="Active",
    )
    db.add_all([job, job2])
    db.flush()

    secret_1 = "SECRET_MIXED_CASE_REASON_1"
    secret_2 = "SECRET_UPPER_OVERRIDE_NOTE_2"
    secret_3 = "SECRET_NESTED_LIST_REASON_3"
    secret_4 = "SECRET_NESTED_JSON_STRING_4"

    complex_payload = {
        "HumanReview": {"needsReview": True, "reasons": [secret_1]},
        "HUMANREVIEW": {"flag": True},
        "hUmAn_ReViEw": "hidden_snake_mixed",
        "NeedsHumanReview": True,
        "HumanReviewReasons": [secret_1],
        "RecruiterOverride": True,
        "RecruiterOverrideScore": 95,
        "RECRUITER_OVERRIDE_NOTES": secret_2,
        "skills": {"score": 88.0, "matched": ["Python"], "customVisibleKey": "keep"},
        "sections": [
            {"name": "summary", "HUMAN_REVIEW_REASONS": [secret_3], "score": 80},
            {"embeddedJson": json.dumps({"recruiterOverrideNotes": secret_4, "publicScore": 77})},
        ],
        "eligibility": {"passed": True, "reasons": ["Meets degree requirement."]},
    }
    raw_complex_json = json.dumps(complex_payload)

    app_complex = Application(
        job_id=job.id,
        candidate_id=cand_uuid,
        status="applied",
        ai_score=85.0,
        analysis_data=raw_complex_json,
    )
    raw_corrupt = "{broken json HumanReview='LEAK_RAW_SECRET_5' needs_human_review=true"
    app_corrupt = Application(
        job_id=job2.id,
        candidate_id=cand_uuid,
        status="applied",
        ai_score=60.0,
        analysis_data=raw_corrupt,
    )
    db.add_all([app_complex, app_corrupt])
    db.commit()

    cand_headers = {"Authorization": f"Bearer {cand_token}"}
    hr_headers = {"Authorization": f"Bearer {hr_token}"}
    admin_token = create_access_token(user_id=admin_user.id, role="admin", email=admin_user.email)
    admin_headers = {"Authorization": f"Bearer {admin_token}"}

    # 1. Direct helper checks for Python dict / list / JSON strings / double-encoded string
    sanitized_dict = _serialize_analysis_data(complex_payload, include_internal_review=False)
    assert isinstance(sanitized_dict, dict)
    for forbidden_secret in (secret_1, secret_2, secret_3, secret_4, "hidden_snake_mixed"):
        assert forbidden_secret not in json.dumps(sanitized_dict)
    assert sanitized_dict["skills"]["customVisibleKey"] == "keep"
    assert sanitized_dict["eligibility"]["passed"] is True
    assert json.loads(sanitized_dict["sections"][1]["embeddedJson"]) == {"publicScore": 77}
    assert sanitized_dict["sections"][0] == {"name": "summary", "score": 80}
    # Original Python dict wasn't mutated either
    assert "HumanReview" in complex_payload

    list_payload = [{"HumanReview": {"reasons": [secret_3]}, "score": 90}]
    sanitized_list = _serialize_analysis_data(list_payload, include_internal_review=False)
    assert sanitized_list == [{"score": 90}]
    assert "HumanReview" in list_payload[0]

    sanitized_list_str = _serialize_analysis_data(json.dumps(list_payload), include_internal_review=False)
    assert json.loads(sanitized_list_str) == [{"score": 90}]

    # Malformed string & JSON-encoded primitive string fail closed to None
    assert _serialize_analysis_data(raw_corrupt, include_internal_review=False) is None
    assert _serialize_analysis_data(json.dumps("RecruiterOverrideNotes: raw leak"), include_internal_review=False) is None

    # 2. HTTP candidate endpoints remove all mixed-case / nested keys and fail closed on unparseable strings
    for path in ("/api/applications/mine", "/api/applications/candidate"):
        list_res = client.get(path, headers=cand_headers)
        assert list_res.status_code == 200
        body = list_res.text
        for forbidden_secret in (secret_1, secret_2, secret_3, secret_4, "hidden_snake_mixed", "LEAK_RAW_SECRET_5"):
            assert forbidden_secret not in body

        by_id = {item["id"]: item for item in list_res.json()["data"]}
        clean_parsed = json.loads(by_id[str(app_complex.id)]["analysis_data"])
        assert clean_parsed["skills"]["customVisibleKey"] == "keep"
        assert clean_parsed["eligibility"]["passed"] is True
        assert by_id[str(app_corrupt.id)]["analysis_data"] is None

    cand_detail_complex = client.get(f"/api/applications/{app_complex.id}", headers=cand_headers)
    assert cand_detail_complex.status_code == 200
    assert all(s not in cand_detail_complex.text for s in (secret_1, secret_2, secret_3, secret_4, "hidden_snake_mixed"))
    assert json.loads(cand_detail_complex.json()["data"]["analysis_data"])["skills"]["customVisibleKey"] == "keep"

    cand_detail_corrupt = client.get(f"/api/applications/{app_corrupt.id}", headers=cand_headers)
    assert cand_detail_corrupt.status_code == 200
    assert cand_detail_corrupt.json()["data"]["analysis_data"] is None
    assert "LEAK_RAW_SECRET_5" not in cand_detail_corrupt.text

    # 3. Authorized HR and Admin retain original internal review data
    for auth_headers in (hr_headers, admin_headers):
        hr_res = client.get(f"/api/applications/{app_complex.id}", headers=auth_headers)
        assert hr_res.status_code == 200
        hr_parsed = json.loads(hr_res.json()["data"]["analysis_data"])
        assert hr_parsed["HumanReview"]["reasons"] == [secret_1]
        assert hr_parsed["RECRUITER_OVERRIDE_NOTES"] == secret_2

    # 4. Verify ORM / DB values were never mutated
    db.expire_all()
    assert db.query(Application).filter(Application.id == app_complex.id).first().analysis_data == raw_complex_json
    assert db.query(Application).filter(Application.id == app_corrupt.id).first().analysis_data == raw_corrupt
    assert application_to_dict(app_complex)["analysis_data"] != raw_complex_json

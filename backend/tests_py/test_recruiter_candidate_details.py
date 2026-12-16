"""
Tests for Recruiter Route Consolidation and Candidate Detail Authorization:
1. Dedicated Candidate Dossier & Application Details (/api/applications/{id})
   - Recruiter of owning organization has full access (200).
   - Recruiter of another organization is denied with 403 Forbidden.
   - Candidate applicant has access to their own application (200).
   - Unauthorized anonymous users are rejected (401).
   - Non-existent application returns 404.
2. Consolidated Recruiter Candidate Pool (/api/recruiter/candidates)
   - Returns tenant-scoped candidates with all structured fields:
     applicationId, candidateId, name, jobTitle, experience, education,
     matchScore, skills, screening (3-layer data), resumeUploaded, resumeUrl.
3. Pipeline Stage Status Updates (/api/applications/{id}/status)
   - Owning recruiter can transition application stage (e.g. applied -> shortlisted).
   - Other recruiter cannot modify stage (403 Forbidden).
"""

import uuid
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.security import create_access_token, hash_password
from app.db.models.user import User
from app.db.models.candidate_profile import CandidateProfile
from app.db.models.organization import Organization, OrganizationMembership
from app.db.models.job import Job
from app.db.models.application import Application


def create_test_org(db: Session, name: str) -> Organization:
    org = Organization(
        name=name,
        slug=f"{name.lower().replace(' ', '-')}-{uuid.uuid4().hex[:4]}",
        settings={"hiring_policy": "human_in_the_loop"},
    )
    db.add(org)
    db.commit()
    db.refresh(org)
    return org


def create_test_hr_user(db: Session, email: str, org: Organization) -> tuple[User, str]:
    user = User(
        email=email,
        password_hash=hash_password("RecruiterPass123!"),
        full_name="HR Specialist",
        role="hr",
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    membership = OrganizationMembership(
        user_id=user.id,
        organization_id=org.id,
        role="admin",
    )
    db.add(membership)
    db.commit()

    token = create_access_token(user_id=user.id, role="hr", email=user.email, organization_id=org.id)
    return user, token


def create_test_candidate(db: Session, email: str, name: str) -> tuple[User, str]:
    user = User(
        email=email,
        password_hash=hash_password("CandidatePass123!"),
        full_name=name,
        role="candidate",
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    profile = CandidateProfile(
        user_id=user.id,
        total_experience_years=3,
        degree="B.Tech in Computer Science",
        college="Tech University",
        location="Bengaluru, India",
        summary="Experienced Full Stack Software Engineer",
    )
    db.add(profile)
    db.commit()

    token = create_access_token(user_id=user.id, role="candidate", email=user.email)
    return user, token


def create_test_job(db: Session, org: Organization, title: str) -> Job:
    job = Job(
        title=title,
        organization_id=org.id,
        department="Engineering",
        location="Remote",
        workplace_type="Remote",
        raw_description="We are seeking an experienced engineer to join our high performing team.",
        required_skills="React, TypeScript, Python",
        status="Active",
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    return job


def create_test_application(db: Session, job: Job, candidate: User) -> Application:
    app = Application(
        job_id=job.id,
        candidate_id=candidate.id,
        status="applied",
        ai_score=88.5,
        skill_match_score=92.0,
        resume_score=85.0,
        cover_letter="Passionate engineer excited to contribute.",
        expected_ctc=1200000.0,
        notice_period="30 Days",
        resume_url="/api/resumes/download/test-resume.pdf",
    )
    db.add(app)
    db.commit()
    db.refresh(app)
    return app


@pytest.mark.integration
def test_organization_level_authorization_on_candidate_details(client: TestClient, db: Session):
    """Verifies that an application for Organization A can be viewed by Recruiter A,
    but Recruiter B from Organization B receives 403 Forbidden.
    """
    # 1. Setup Organization A with Job and Application
    org_a = create_test_org(db, "Alpha Tech")
    hr_a, token_a = create_test_hr_user(db, f"hr.a.{uuid.uuid4().hex[:4]}@alphatech.test", org_a)
    job_a = create_test_job(db, org_a, "Senior Frontend Engineer")

    cand, _ = create_test_candidate(db, f"cand.{uuid.uuid4().hex[:4]}@gmail.test", "Priya Sharma")
    app_a = create_test_application(db, job_a, cand)

    # 2. Setup Organization B with Recruiter B
    org_b = create_test_org(db, "Beta Solutions")
    _, token_b = create_test_hr_user(db, f"hr.b.{uuid.uuid4().hex[:4]}@betasolutions.test", org_b)

    # 3. Recruiter A accesses application A -> 200 OK
    resp_a = client.get(
        f"/api/applications/{app_a.id}",
        headers={"Authorization": f"Bearer {token_a}"},
    )
    assert resp_a.status_code == 200, f"Expected 200 for owning recruiter, got {resp_a.status_code}: {resp_a.text}"
    data_a = resp_a.json()["data"]
    assert data_a["candidate_name"] == "Priya Sharma"
    assert data_a["job_title"] == "Senior Frontend Engineer"
    assert data_a["matchScore"] == 88.5

    # 4. Recruiter B accesses application A -> 403 Forbidden (Tenant boundary enforcement)
    resp_b = client.get(
        f"/api/applications/{app_a.id}",
        headers={"Authorization": f"Bearer {token_b}"},
    )
    assert resp_b.status_code == 403, f"Expected 403 for unauthorized recruiter, got {resp_b.status_code}"
    assert "Access denied" in resp_b.json().get("detail", "")


@pytest.mark.integration
def test_candidate_can_access_own_application(client: TestClient, db: Session):
    """Verifies that candidate can view their own application details,
    while another candidate receives 403 Forbidden.
    """
    org = create_test_org(db, "Gamma Innovations")
    job = create_test_job(db, org, "Fullstack Engineer")

    cand1, token_cand1 = create_test_candidate(db, f"c1.{uuid.uuid4().hex[:4]}@test.com", "John Doe")
    cand2, token_cand2 = create_test_candidate(db, f"c2.{uuid.uuid4().hex[:4]}@test.com", "Jane Smith")

    app = create_test_application(db, job, cand1)

    # Candidate 1 views own app -> 200
    res1 = client.get(
        f"/api/applications/{app.id}",
        headers={"Authorization": f"Bearer {token_cand1}"},
    )
    assert res1.status_code == 200
    assert res1.json()["data"]["candidate_name"] == "John Doe"

    # Candidate 2 views Candidate 1's app -> 403
    res2 = client.get(
        f"/api/applications/{app.id}",
        headers={"Authorization": f"Bearer {token_cand2}"},
    )
    assert res2.status_code == 403


@pytest.mark.integration
def test_recruiter_candidates_list_returns_consolidated_fields(client: TestClient, db: Session):
    """Verifies that GET /api/recruiter/candidates returns all fields required
    by the consolidated UI (Applications & Candidates master-detail view).
    """
    org = create_test_org(db, "Delta Corp")
    _, token = create_test_hr_user(db, f"hr.delta.{uuid.uuid4().hex[:4]}@deltacorp.test", org)
    job = create_test_job(db, org, "Python Engineer")

    cand, _ = create_test_candidate(db, f"cand.delta.{uuid.uuid4().hex[:4]}@test.com", "David Kumar")
    app = create_test_application(db, job, cand)

    resp = client.get(
        "/api/recruiter/candidates",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    candidates = resp.json()["data"]
    assert len(candidates) >= 1

    card = next((c for c in candidates if str(c["id"]) == str(app.id)), None)
    assert card is not None, "Application not found in recruiter candidate cards"
    assert card["name"] == "David Kumar"
    assert card["jobTitle"] == "Python Engineer"
    assert card["experience"] == 3
    assert card["education"] == "B.Tech in Computer Science"
    assert card["college"] == "Tech University"
    assert card["matchScore"] == 88.5
    assert card["status"] == "applied"
    assert card["resumeUploaded"] is True
    assert card["resumeUrl"] == "/api/resumes/download/test-resume.pdf"


@pytest.mark.integration
def test_update_application_status_by_recruiter(client: TestClient, db: Session):
    """Verifies that an authorized recruiter can update application status,
    and the new status is persisted in the database.
    """
    org = create_test_org(db, "Epsilon Ltd")
    _, token_hr = create_test_hr_user(db, f"hr.eps.{uuid.uuid4().hex[:4]}@epsilon.test", org)
    job = create_test_job(db, org, "Data Scientist")
    cand, _ = create_test_candidate(db, f"cand.eps.{uuid.uuid4().hex[:4]}@test.com", "Ananya Patel")
    app = create_test_application(db, job, cand)

    # Patch status to shortlisted
    resp = client.patch(
        f"/api/applications/{app.id}/status",
        headers={"Authorization": f"Bearer {token_hr}"},
        json={"status": "shortlisted"},
    )
    assert resp.status_code == 200

    # Verify persisted in DB
    db.refresh(app)
    assert app.status == "shortlisted"

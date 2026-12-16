"""
Phase 5 — Core Recruitment Workflows Test Suite

Tests the complete, end-to-end recruitment lifecycle across candidates and recruiters:
1. Candidate profile creation and profile editing.
2. HR job creation, editing, publishing, closing, and listing.
3. Candidate job discovery, search, and filters.
4. Applications, duplicate-application prevention, and application status.
5. HR applicant management and candidate-specific views.
6. Interview scheduling, interview outcomes, and offers.
7. Notifications and relevant activity history.

Completion criterion: a candidate applies for a job and the relevant HR user
can view and manage that application from another account/session.
"""

import uuid
from datetime import datetime, timedelta, timezone
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.security import create_access_token
from app.db.models.application import Application
from app.db.models.candidate_profile import CandidateProfile
from app.db.models.interview import Interview
from app.db.models.job import Job
from app.db.models.notification import Notification
from app.db.models.offer import Offer
from app.db.models.organization import Organization, OrganizationMembership
from app.db.models.user import User


def test_candidate_profile_creation_and_editing(client: TestClient, db: Session):
    """1. Candidate profile editing and retrieval with full metadata fields."""
    cand_reg = client.post(
        "/api/auth/register",
        json={
            "name": "Jane Developer",
            "email": "jane.dev@example.com",
            "password": "StrongPassword@2026",
            "role": "candidate",
            "phone": "+919876543210",
        },
    )
    assert cand_reg.status_code == 201, cand_reg.text
    cand_token = cand_reg.json()["token"]
    cand_headers = {"Authorization": f"Bearer {cand_token}"}

    # 1a. Update profile
    update_payload = {
        "headline": "Lead Full-Stack Engineer | Python & React",
        "summary": "Seasoned developer with 5+ years building scalable distributed systems.",
        "about": "Seasoned developer with 5+ years building scalable distributed systems.",
        "skills": ["Python", "FastAPI", "React", "PostgreSQL", "Docker"],
        "college": "Indian Institute of Technology, Bombay",
        "degree": "B.Tech in Computer Science",
        "graduationYear": 2021,
        "experienceYrs": 5.0,
        "location": "Bengaluru, Karnataka",
        "linkedinUrl": "https://linkedin.com/in/janedev",
        "githubUrl": "https://github.com/janedev",
        "portfolioUrl": "https://janedev.io",
    }
    update_res = client.put("/api/candidate/profile", json=update_payload, headers=cand_headers)
    assert update_res.status_code == 200, update_res.text
    assert update_res.json()["success"] is True

    # 1b. Get profile and verify persistence
    get_res = client.get("/api/candidate/profile", headers=cand_headers)
    assert get_res.status_code == 200, get_res.text
    profile_data = get_res.json()["data"]

    assert profile_data["name"] == "Jane Developer"
    assert profile_data["headline"] == "Lead Full-Stack Engineer | Python & React"
    assert profile_data["college"] == "Indian Institute of Technology, Bombay"
    assert profile_data["degree"] == "B.Tech in Computer Science"
    assert profile_data["experienceYrs"] == 5.0
    assert profile_data["location"] == "Bengaluru, Karnataka"
    assert "Python" in profile_data["skills"]
    assert "FastAPI" in profile_data["skills"]


def test_hr_job_crud_publish_close_and_listing(client: TestClient, db: Session):
    """2. HR job creation, editing, publishing, closing, and listing."""
    hr_reg = client.post(
        "/api/auth/register",
        json={
            "name": "Alex Recruiter",
            "email": "alex@acmecorp.com",
            "password": "CorporatePassword@2026",
            "role": "hr",
            "companyName": "Acme Innovations",
            "jobTitle": "Head of Engineering Hiring",
        },
    )
    assert hr_reg.status_code == 201, hr_reg.text
    hr_token = hr_reg.json()["token"]
    hr_headers = {"Authorization": f"Bearer {hr_token}"}

    # 2a. Create a job requisition
    job_payload = {
        "title": "Principal Backend Architect",
        "department": "Platform Engineering",
        "location": "Bengaluru",
        "workplaceType": "Hybrid",
        "employmentType": "Full-time",
        "experienceLevel": "Senior (5+ yrs)",
        "experienceMin": 4.0,
        "educationRequirement": "Bachelor's Degree",
        "description": "Architect high-throughput microservices using FastAPI and PostgreSQL.",
        "skillsRequired": "Python, FastAPI, Redis, PostgreSQL, Kubernetes",
        "salaryCurrency": "INR",
        "status": "Active",
    }
    create_res = client.post("/api/jobs", json=job_payload, headers=hr_headers)
    assert create_res.status_code == 201, create_res.text
    created_job = create_res.json()["data"]
    job_id = created_job["id"]
    assert created_job["title"] == "Principal Backend Architect"
    assert created_job["status"] == "Active"

    # 2b. List recruiter's own jobs
    my_jobs_res = client.get("/api/jobs/my", headers=hr_headers)
    assert my_jobs_res.status_code == 200
    my_jobs = my_jobs_res.json()["data"]
    assert any(j["id"] == job_id for j in my_jobs)

    # 2c. Update the job requisition
    update_res = client.put(
        f"/api/jobs/{job_id}",
        json={
            "title": "Lead Backend Architect",
            "department": "Platform Engineering",
            "skillsRequired": "Python, FastAPI, Redis, PostgreSQL, AWS",
        },
        headers=hr_headers,
    )
    assert update_res.status_code == 200, update_res.text
    assert update_res.json()["data"]["title"] == "Lead Backend Architect"

    # 2d. Toggle job status to Closed
    status_res = client.patch(f"/api/jobs/{job_id}/status", json={"status": "Closed"}, headers=hr_headers)
    assert status_res.status_code == 200
    assert status_res.json()["data"]["status"] == "Closed"

    # 2e. Toggle back to Active
    reactivate_res = client.patch(f"/api/jobs/{job_id}/status", json={"status": "Active"}, headers=hr_headers)
    assert reactivate_res.status_code == 200
    assert reactivate_res.json()["data"]["status"] == "Active"

    # 2f. Create and delete temporary job
    temp_res = client.post(
        "/api/jobs",
        json={
            "title": "Temporary Contractor",
            "department": "QA",
            "location": "Remote",
            "description": "Temporary QA contractor role",
            "status": "Active",
        },
        headers=hr_headers,
    )
    assert temp_res.status_code == 201
    temp_id = temp_res.json()["data"]["id"]

    del_res = client.delete(f"/api/jobs/{temp_id}", headers=hr_headers)
    assert del_res.status_code == 200
    assert del_res.json()["success"] is True


def test_candidate_job_discovery_search_and_filters(client: TestClient, db: Session):
    """3. Candidate job discovery, search, and filters."""
    # Set up HR with posted active jobs
    hr_res = client.post(
        "/api/auth/register",
        json={
            "name": "Sarah HR",
            "email": "sarah@fintech.io",
            "password": "FintechSecret@2026",
            "role": "hr",
            "companyName": "Fintech Global",
        },
    )
    hr_token = hr_res.json()["token"]
    hr_headers = {"Authorization": f"Bearer {hr_token}"}

    client.post(
        "/api/jobs",
        json={
            "title": "Senior Rust Engineer",
            "department": "Trading Infrastructure",
            "location": "Mumbai",
            "workplaceType": "On-site",
            "description": "High frequency trading low-latency backend.",
            "skillsRequired": "Rust, C++, Low Latency",
            "status": "Active",
        },
        headers=hr_headers,
    )
    client.post(
        "/api/jobs",
        json={
            "title": "Frontend React Specialist",
            "department": "Product Design",
            "location": "Bengaluru",
            "workplaceType": "Remote",
            "description": "Next.js and Tailwind CSS frontend developer.",
            "skillsRequired": "React, Next.js, TypeScript",
            "status": "Active",
        },
        headers=hr_headers,
    )

    # 3a. Candidate queries active jobs
    jobs_res = client.get("/api/jobs")
    assert jobs_res.status_code == 200
    all_jobs = jobs_res.json()["data"]
    assert len(all_jobs) >= 2

    # 3b. Search filter for 'Rust'
    rust_search = client.get("/api/jobs?search=Rust")
    assert rust_search.status_code == 200
    rust_results = rust_search.json()["data"]
    assert any("Rust" in j["title"] for j in rust_results)

    # 3c. Fetch individual job details
    first_job_id = rust_results[0]["id"]
    detail_res = client.get(f"/api/jobs/{first_job_id}")
    assert detail_res.status_code == 200
    detail = detail_res.json()["data"]
    assert detail["id"] == first_job_id
    assert "Rust" in detail["title"]


def test_complete_recruitment_workflow_end_to_end(client: TestClient, db: Session):
    """
    End-to-End Recruitment Workflow (Steps 4, 5, 6, 7):
    - Recruiter posts job.
    - Candidate submits application with resume text.
    - Candidate attempting duplicate application receives 409 Conflict.
    - Recruiter reviews applicant, checks match score, shortlists candidate.
    - Recruiter schedules interview round.
    - Candidate views scheduled interview.
    - Recruiter evaluates interview round.
    - Recruiter creates and releases job offer.
    - Candidate reviews offer and accepts.
    - Application updates to 'hired'.
    - Notifications & activity history verified across both accounts.
    """
    # ── 1. Create Recruiter & Active Job ──────────────────────────────────────
    hr_reg = client.post(
        "/api/auth/register",
        json={
            "name": "Rohan Mehta",
            "email": "rohan.mehta@zenithtech.com",
            "password": "ZenithSecret@2026",
            "role": "hr",
            "companyName": "Zenith Technologies",
            "jobTitle": "Talent Acquisition Lead",
        },
    )
    assert hr_reg.status_code == 201, hr_reg.text
    hr_token = hr_reg.json()["token"]
    hr_user_id = hr_reg.json()["user"]["id"]
    hr_headers = {"Authorization": f"Bearer {hr_token}"}

    job_res = client.post(
        "/api/jobs",
        json={
            "title": "Full Stack Cloud Engineer",
            "department": "Core Platform",
            "location": "Bengaluru",
            "workplaceType": "Hybrid",
            "employmentType": "Full-time",
            "experienceLevel": "Mid Level (3-5 yrs)",
            "experienceMin": 2.0,
            "educationRequirement": "Bachelor's Degree",
            "description": "Develop full-stack web platforms using Python, FastAPI, and React.",
            "skillsRequired": "Python, FastAPI, React, SQL, Cloud",
            "status": "Active",
        },
        headers=hr_headers,
    )
    assert job_res.status_code == 201, job_res.text
    job_id = job_res.json()["data"]["id"]

    # ── 2. Create Candidate & Profile ─────────────────────────────────────────
    cand_reg = client.post(
        "/api/auth/register",
        json={
            "name": "Vikram Adve",
            "email": "vikram.adve@example.com",
            "password": "VikramPassword@2026",
            "role": "candidate",
            "phone": "+919988776655",
        },
    )
    assert cand_reg.status_code == 201, cand_reg.text
    cand_token = cand_reg.json()["token"]
    cand_user_id = cand_reg.json()["user"]["id"]
    cand_headers = {"Authorization": f"Bearer {cand_token}"}

    from tests_py.conftest import onboard_candidate
    onboard_candidate(client, cand_token, phone="+919988776655")

    client.put(
        "/api/candidate/profile",
        json={
            "headline": "Full Stack Python Developer",
            "summary": "Full Stack Python Developer with 3.5 years building FastAPI backends and modern React web applications.",
            "skills": ["Python", "FastAPI", "React", "SQL", "Cloud"],
            "college": "National Institute of Technology",
            "degree": "B.Tech Computer Science",
            "experienceYrs": 3.5,
            "location": "Bengaluru",
        },
        headers=cand_headers,
    )

    # ── 3. Candidate Applies for the Job ─────────────────────────────────────
    app_payload = {
        "jobId": job_id,
        "resumeText": (
            "Vikram Adve - Full Stack Engineer. 3.5 years of production experience "
            "designing backend APIs with Python and FastAPI, frontend with React, and relational SQL databases."
        ),
        "coverLetter": "Excited to join Zenith Technologies and scale the core platform.",
        "skills": ["Python", "FastAPI", "React", "SQL"],
    }
    app_res = client.post("/api/applications", json=app_payload, headers=cand_headers)
    assert app_res.status_code == 201, app_res.text
    app_data = app_res.json()["data"]
    app_id = app_data["id"]
    assert app_data["status"] == "applied"
    assert app_data["job_id"] == job_id
    assert app_data["candidate_id"] == cand_user_id

    # ── 4. Duplicate Application Prevention (409 Conflict) ────────────────────
    dup_res = client.post("/api/applications", json=app_payload, headers=cand_headers)
    assert dup_res.status_code == 409, dup_res.text
    assert "already submitted an application" in dup_res.json()["detail"].lower()

    # Verify candidate can fetch their own application
    cand_apps_res = client.get("/api/applications/mine", headers=cand_headers)
    assert cand_apps_res.status_code == 200
    cand_apps = cand_apps_res.json()["data"]
    assert any(a["id"] == app_id for a in cand_apps)

    # ── 5. Recruiter Views Applicants & Shortlists Candidate ──────────────────
    recruiter_apps_res = client.get(f"/api/recruiter/candidates?job_id={job_id}", headers=hr_headers)
    assert recruiter_apps_res.status_code == 200
    recruiter_apps = recruiter_apps_res.json()["data"]
    matched_app = next((a for a in recruiter_apps if a["id"] == app_id), None)
    assert matched_app is not None
    assert matched_app["candidate_name"] == "Vikram Adve"

    # Recruiter shortlists candidate
    shortlist_res = client.patch(
        f"/api/applications/{app_id}/status",
        json={"status": "shortlisted"},
        headers=hr_headers,
    )
    assert shortlist_res.status_code == 200
    assert shortlist_res.json()["data"]["status"] == "shortlisted"

    # ── 6. Recruiter Schedules Interview Round ───────────────────────────────
    scheduled_time = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
    interview_payload = {
        "applicationId": app_id,
        "roundName": "Technical Architecture Round",
        "roundType": "Technical",
        "scheduledAt": scheduled_time,
        "durationMinutes": 45,
        "meetingLink": "https://meet.google.com/zenith-interview-101",
        "interviewerName": "Deepak Architect",
        "notes": "Deep dive into FastAPI concurrency and async database connections.",
    }
    interview_res = client.post("/api/interviews/schedule", json=interview_payload, headers=hr_headers)
    assert interview_res.status_code == 201, interview_res.text
    interview_data = interview_res.json()["data"]
    interview_id = interview_data["id"]
    assert interview_data["status"] == "scheduled"
    assert interview_data["round_name"] == "Technical Architecture Round"

    # Candidate sees interview schedule on /api/interviews/candidate
    cand_int_res = client.get("/api/interviews/candidate", headers=cand_headers)
    assert cand_int_res.status_code == 200
    cand_interviews = cand_int_res.json()["data"]
    assert any(iv["id"] == interview_id for iv in cand_interviews)

    # ── 7. Recruiter Evaluates Interview ─────────────────────────────────────
    eval_payload = {
        "technicalScore": 92.0,
        "communicationScore": 88.0,
        "problemSolvingScore": 90.0,
        "overallScore": 90.0,
        "recommendation": "strong_hire",
        "feedback": "Outstanding understanding of distributed state and clean API design.",
    }
    eval_res = client.post(
        f"/api/interviews/{interview_id}/evaluate",
        json=eval_payload,
        headers=hr_headers,
    )
    assert eval_res.status_code == 200, eval_res.text

    # ── 8. Recruiter Drafts & Releases Offer ──────────────────────────────────
    offer_payload = {
        "applicationId": app_id,
        "designation": "Senior Full Stack Cloud Engineer",
        "offeredSalary": "₹28,00,000",
        "joiningDate": (datetime.now(timezone.utc) + timedelta(days=15)).strftime("%Y-%m-%d"),
        "expiryDate": (datetime.now(timezone.utc) + timedelta(days=7)).strftime("%Y-%m-%d"),
        "offerText": "We are thrilled to offer you the Senior Full Stack Cloud Engineer role at Zenith Technologies.",
    }
    offer_res = client.post("/api/offers", json=offer_payload, headers=hr_headers)
    assert offer_res.status_code == 201, offer_res.text
    offer_data = offer_res.json()["data"]
    offer_id = offer_data["id"]

    # Candidate sees released offer on /api/offers/candidate
    cand_offers_res = client.get("/api/offers/candidate", headers=cand_headers)
    assert cand_offers_res.status_code == 200
    cand_offers = cand_offers_res.json()["data"]
    assert any(o["id"] == offer_id for o in cand_offers)

    # ── 9. Candidate Accepts Offer ───────────────────────────────────────────
    respond_res = client.post(
        f"/api/offers/{offer_id}/respond",
        json={"response": "accepted"},
        headers=cand_headers,
    )
    assert respond_res.status_code == 200, respond_res.text

    # Verify application status transitioned to 'hired'
    app_db = db.query(Application).filter(Application.id == uuid.UUID(app_id)).first()
    assert app_db.status == "hired"

    offer_db = db.query(Offer).filter(Offer.id == uuid.UUID(offer_id)).first()
    assert offer_db.status == "accepted"

    # ── 10. Notifications & Audit Logs Verification ──────────────────────────
    cand_notifs_res = client.get("/api/notifications", headers=cand_headers)
    assert cand_notifs_res.status_code == 200
    cand_notifs = cand_notifs_res.json()["data"]
    notif_titles = [n["title"] for n in cand_notifs]
    # Check that key recruitment workflow events triggered candidate notifications
    assert any("Interview" in t or "Offer" in t or "Application" in t for t in notif_titles)

    # Recruiter notifications
    recruiter_notifs_res = client.get("/api/notifications", headers=hr_headers)
    assert recruiter_notifs_res.status_code == 200
    recruiter_notifs = recruiter_notifs_res.json()["data"]
    assert any("Accepted" in n["title"] or "Offer" in n["title"] for n in recruiter_notifs)


def test_b4_public_job_visibility_and_cache_isolation(client: TestClient, db: Session):
    """B4 regression:
    - GET /api/jobs strictly exposes only Active jobs regardless of status_filter=Draft|Paused|Closed|all.
    - GET /api/jobs/{job_id} hides Draft/Paused/Closed jobs (404) from unauthenticated callers,
      candidates, and cross-org HR, while preserving access for owning-org HR and admin.
    - Owning HR reading a Draft job never poisons the shared public cache.
    """
    from app.core.security import hash_password

    org_a = Organization(name="PublicVis Alpha", slug=f"pubvis-a-{uuid.uuid4().hex[:6]}")
    org_b = Organization(name="PublicVis Beta", slug=f"pubvis-b-{uuid.uuid4().hex[:6]}")
    hr_a = User(email="hr_a_b4@test.com", full_name="HR A", role="hr", password_hash=hash_password("StrongPass@2026!"), is_verified=True)
    hr_b = User(email="hr_b_b4@test.com", full_name="HR B", role="hr", password_hash=hash_password("StrongPass@2026!"), is_verified=True)
    cand = User(email="cand_b4@test.com", full_name="Cand B4", role="candidate", password_hash=hash_password("StrongPass@2026!"), is_verified=True)
    admin = User(email="admin_b4@test.com", full_name="Admin B4", role="admin", password_hash=hash_password("StrongPass@2026!"), is_verified=True)
    db.add_all([org_a, org_b, hr_a, hr_b, cand, admin])
    db.flush()

    db.add(OrganizationMembership(organization_id=org_a.id, user_id=hr_a.id, role="owner"))
    db.add(OrganizationMembership(organization_id=org_b.id, user_id=hr_b.id, role="owner"))

    active_job = Job(organization_id=org_a.id, created_by_user_id=hr_a.id, title="Public Active Role", raw_description="Active desc", status="Active")
    draft_job = Job(organization_id=org_a.id, created_by_user_id=hr_a.id, title="Secret Draft Role", raw_description="Confidential draft", status="Draft")
    paused_job = Job(organization_id=org_a.id, created_by_user_id=hr_a.id, title="Internal Paused Role", raw_description="Paused role", status="Paused")
    closed_job = Job(organization_id=org_a.id, created_by_user_id=hr_a.id, title="Archived Closed Role", raw_description="Closed role", status="Closed")
    db.add_all([active_job, draft_job, paused_job, closed_job])
    db.commit()

    tok_a = create_access_token(user_id=hr_a.id, role="hr", email=hr_a.email, organization_id=org_a.id)
    tok_b = create_access_token(user_id=hr_b.id, role="hr", email=hr_b.email, organization_id=org_b.id)
    tok_cand = create_access_token(user_id=cand.id, role="candidate", email=cand.email)
    tok_admin = create_access_token(user_id=admin.id, role="admin", email=admin.email)

    hidden_ids = {str(draft_job.id), str(paused_job.id), str(closed_job.id)}

    # 1. Public list endpoint never exposes Draft, Paused, or Closed across all status_filter values
    for qs in ("", "?status_filter=Active", "?status_filter=all", "?status_filter=Draft", "?status_filter=Paused", "?status_filter=Closed"):
        pub = client.get(f"/api/jobs{qs}")
        assert pub.status_code == 200
        returned = pub.json()["data"]
        returned_ids = {j["id"] for j in returned}
        assert hidden_ids.isdisjoint(returned_ids)
        assert all(j["status"] == "Active" for j in returned)
        if qs in ("", "?status_filter=Active", "?status_filter=all"):
            assert str(active_job.id) in returned_ids

    # Candidate token also sees only Active jobs on /api/jobs?status_filter=all
    cand_all = client.get("/api/jobs?status_filter=all", headers={"Authorization": f"Bearer {tok_cand}"})
    assert cand_all.status_code == 200
    assert hidden_ids.isdisjoint({j["id"] for j in cand_all.json()["data"]})

    # 2. Owning HR still sees all own org jobs on /api/jobs/my
    my_a = client.get("/api/jobs/my", headers={"Authorization": f"Bearer {tok_a}"})
    assert my_a.status_code == 200
    my_a_ids = {j["id"] for j in my_a.json()["data"]}
    assert {str(active_job.id), str(draft_job.id), str(paused_job.id), str(closed_job.id)}.issubset(my_a_ids)

    # 3. GET /api/jobs/{id} allows owning HR + admin for Draft/Paused/Closed without poisoning public cache
    for hidden_id in (draft_job.id, paused_job.id, closed_job.id):
        res_owner = client.get(f"/api/jobs/{hidden_id}", headers={"Authorization": f"Bearer {tok_a}"})
        assert res_owner.status_code == 200
        res_admin = client.get(f"/api/jobs/{hidden_id}", headers={"Authorization": f"Bearer {tok_admin}"})
        assert res_admin.status_code == 200

        assert client.get(f"/api/jobs/{hidden_id}").status_code == 404
        assert client.get(f"/api/jobs/{hidden_id}", headers={"Authorization": f"Bearer {tok_cand}"}).status_code == 404
        assert client.get(f"/api/jobs/{hidden_id}", headers={"Authorization": f"Bearer {tok_b}"}).status_code == 404

    # 4. Active job is publicly viewable (cached), then closing it invalidates cache and hides it from public
    assert client.get(f"/api/jobs/{active_job.id}").status_code == 200
    close_res = client.patch(
        f"/api/jobs/{active_job.id}/status",
        json={"status": "Closed"},
        headers={"Authorization": f"Bearer {tok_a}"},
    )
    assert close_res.status_code == 200
    assert client.get(f"/api/jobs/{active_job.id}").status_code == 404
    assert client.get(f"/api/jobs/{active_job.id}", headers={"Authorization": f"Bearer {tok_a}"}).status_code == 200


def test_b4_ad_hoc_score_protects_non_active_job_requirements(client: TestClient, db: Session):
    """B4 remediation regression: POST /api/analysis/score allows scoring against Active jobs
    for authorized callers, but restricts Draft/Paused/Closed jobs exclusively to authorized
    admins and active owning-org members with manage_jobs/view_jobs permissions (returning
    non-disclosing 404 for candidates, cross-org recruiters, and unpermitted org members,
    and 401 for unauthenticated requests).
    """
    from app.core.security import hash_password

    org_a = Organization(name="ScoreVis Alpha", slug=f"scorevis-a-{uuid.uuid4().hex[:6]}")
    org_b = Organization(name="ScoreVis Beta", slug=f"scorevis-b-{uuid.uuid4().hex[:6]}")
    hr_a = User(email="hr_a_score@test.com", full_name="HR A", role="hr", password_hash=hash_password("StrongPass@2026!"), is_verified=True)
    hm_a = User(email="hm_a_score@test.com", full_name="HM A", role="hiring_manager", password_hash=hash_password("StrongPass@2026!"), is_verified=True)
    guest_a = User(email="guest_a_score@test.com", full_name="Guest A", role="recruiter", password_hash=hash_password("StrongPass@2026!"), is_verified=True)
    hr_b = User(email="hr_b_score@test.com", full_name="HR B", role="hr", password_hash=hash_password("StrongPass@2026!"), is_verified=True)
    multi_rec = User(email="multi_score@test.com", full_name="Multi Rec", role="recruiter", password_hash=hash_password("StrongPass@2026!"), is_verified=True)
    cand = User(email="cand_score@test.com", full_name="Cand Score", role="candidate", password_hash=hash_password("StrongPass@2026!"), is_verified=True)
    admin = User(email="admin_score@test.com", full_name="Admin Score", role="admin", password_hash=hash_password("StrongPass@2026!"), is_verified=True)
    db.add_all([org_a, org_b, hr_a, hm_a, guest_a, hr_b, multi_rec, cand, admin])
    db.flush()

    db.add(OrganizationMembership(organization_id=org_a.id, user_id=hr_a.id, role="owner"))
    db.add(OrganizationMembership(organization_id=org_a.id, user_id=hm_a.id, role="hiring_manager"))
    db.add(OrganizationMembership(organization_id=org_a.id, user_id=guest_a.id, role="guest"))
    db.add(OrganizationMembership(organization_id=org_b.id, user_id=hr_b.id, role="owner"))
    db.add(OrganizationMembership(organization_id=org_a.id, user_id=multi_rec.id, role="recruiter"))
    db.add(OrganizationMembership(organization_id=org_b.id, user_id=multi_rec.id, role="recruiter"))

    active_job = Job(
        organization_id=org_a.id,
        created_by_user_id=hr_a.id,
        title="Active Python Role",
        raw_description="Python and FastAPI",
        required_skills="Python, FastAPI",
        minimum_experience_years=2.0,
        status="Active",
    )
    secret_skill = "QuantumCobolX99"
    draft_job = Job(
        organization_id=org_a.id,
        created_by_user_id=hr_a.id,
        title="Confidential Stealth M&A Role",
        raw_description=f"Stealth architecture using {secret_skill}",
        required_skills=secret_skill,
        minimum_experience_years=14.0,
        education_requirement="PhD",
        status="Draft",
    )
    paused_job = Job(
        organization_id=org_a.id,
        created_by_user_id=hr_a.id,
        title="Confidential Paused Lead",
        raw_description=f"Paused project requiring {secret_skill}",
        required_skills=secret_skill,
        minimum_experience_years=11.0,
        status="Paused",
    )
    closed_job = Job(
        organization_id=org_a.id,
        created_by_user_id=hr_a.id,
        title="Confidential Closed Architect",
        raw_description=f"Closed role requiring {secret_skill}",
        required_skills=secret_skill,
        minimum_experience_years=9.0,
        status="Closed",
    )
    db.add_all([active_job, draft_job, paused_job, closed_job])
    db.commit()

    tok_hr_a = create_access_token(user_id=hr_a.id, role="hr", email=hr_a.email, organization_id=org_a.id)
    tok_hm_a = create_access_token(user_id=hm_a.id, role="hiring_manager", email=hm_a.email, organization_id=org_a.id)
    tok_guest_a = create_access_token(user_id=guest_a.id, role="recruiter", email=guest_a.email, organization_id=org_a.id)
    tok_hr_b = create_access_token(user_id=hr_b.id, role="hr", email=hr_b.email, organization_id=org_b.id)
    tok_multi_a = create_access_token(user_id=multi_rec.id, role="recruiter", email=multi_rec.email, organization_id=org_a.id)
    tok_cand = create_access_token(user_id=cand.id, role="candidate", email=cand.email)
    tok_admin = create_access_token(user_id=admin.id, role="admin", email=admin.email)

    resume_text = "Experienced engineer with 4 years in Python, FastAPI, PostgreSQL."

    # 1. Active job works for candidate, cross-org HR, owning HR, and admin
    for tok in (tok_cand, tok_hr_b, tok_hr_a, tok_admin):
        res_active = client.post(
            "/api/analysis/score",
            headers={"Authorization": f"Bearer {tok}"},
            json={"resumeText": resume_text, "jobId": str(active_job.id)},
        )
        assert res_active.status_code == 200, res_active.text
        assert "overallScore" in res_active.json()["data"]
        assert "breakdown" in res_active.json()["data"]

    # 2-5, 7-8, 10. Draft, Paused, and Closed jobs reject unauthenticated (401) and unauthorized users (404, non-disclosing)
    for hidden_job in (draft_job, paused_job, closed_job):
        unauth_res = client.post(
            "/api/analysis/score",
            json={"resumeText": resume_text, "jobId": str(hidden_job.id)},
        )
        assert unauth_res.status_code == 401
        assert secret_skill not in unauth_res.text

        unauthorized_calls = [
            ({"Authorization": f"Bearer {tok_cand}"}, "candidate"),
            ({"Authorization": f"Bearer {tok_hr_b}"}, "cross-org hr"),
            ({"Authorization": f"Bearer {tok_guest_a}"}, "unpermitted org role"),
            ({"Authorization": f"Bearer {tok_multi_a}", "X-Organization-Id": str(org_b.id)}, "multi-org wrong active org"),
        ]
        for headers, label in unauthorized_calls:
            resp = client.post(
                "/api/analysis/score",
                headers=headers,
                json={"resumeText": resume_text, "jobId": str(hidden_job.id)},
            )
            assert resp.status_code == 404, f"{label} got {resp.status_code}: {resp.text}"
            body_text = resp.text
            assert secret_skill not in body_text
            assert hidden_job.title not in body_text
            assert "breakdown" not in body_text
            assert "14.0" not in body_text
            assert "PhD" not in body_text

        # Compare against non-existent UUID: identical 404 status and detail (prevents existence probing)
        missing_resp = client.post(
            "/api/analysis/score",
            headers={"Authorization": f"Bearer {tok_cand}"},
            json={"resumeText": resume_text, "jobId": str(uuid.uuid4())},
        )
        assert missing_resp.status_code == 404
        assert missing_resp.json()["detail"] == "Job not found."

        # 6 & 9. Owning-org HR, Hiring Manager (with view_jobs), multi-org scoped to Org A, and Admin succeed (200)
        for headers, label in (
            ({"Authorization": f"Bearer {tok_hr_a}"}, "owning hr"),
            ({"Authorization": f"Bearer {tok_hm_a}"}, "owning hm"),
            ({"Authorization": f"Bearer {tok_multi_a}", "X-Organization-Id": str(org_a.id)}, "multi-org org A"),
            ({"Authorization": f"Bearer {tok_admin}"}, "admin"),
        ):
            ok_resp = client.post(
                "/api/analysis/score",
                headers=headers,
                json={"resumeText": resume_text, "jobId": str(hidden_job.id)},
            )
            assert ok_resp.status_code == 200, f"{label} got {ok_resp.status_code}: {ok_resp.text}"
            assert secret_skill in ok_resp.json()["data"]["breakdown"]["skillMatch"]["missing"]


def test_issue1_non_active_job_org_context_consistency(client: TestClient, db: Session):
    """Issue 1 regression: GET /api/jobs/{job_id} and POST /api/analysis/score apply
    identical active-organization context resolution and manage_jobs|view_jobs rules.
    """
    from app.core.security import hash_password

    org_a = Organization(name="SyncCtx Alpha", slug=f"sync-a-{uuid.uuid4().hex[:6]}")
    org_b = Organization(name="SyncCtx Beta", slug=f"sync-b-{uuid.uuid4().hex[:6]}")
    single_a = User(email="single_a_i1@test.com", full_name="Single A", role="recruiter", password_hash=hash_password("StrongPass@2026!"), is_verified=True)
    cross_b = User(email="cross_b_i1@test.com", full_name="Cross B", role="recruiter", password_hash=hash_password("StrongPass@2026!"), is_verified=True)
    multi = User(email="multi_i1@test.com", full_name="Multi AB", role="recruiter", password_hash=hash_password("StrongPass@2026!"), is_verified=True)
    guest_a = User(email="guest_i1@test.com", full_name="Guest A", role="recruiter", password_hash=hash_password("StrongPass@2026!"), is_verified=True)
    cand = User(email="cand_i1@test.com", full_name="Cand I1", role="candidate", password_hash=hash_password("StrongPass@2026!"), is_verified=True)
    admin = User(email="admin_i1@test.com", full_name="Admin I1", role="admin", password_hash=hash_password("StrongPass@2026!"), is_verified=True)
    db.add_all([org_a, org_b, single_a, cross_b, multi, guest_a, cand, admin])
    db.flush()

    m_single = OrganizationMembership(organization_id=org_a.id, user_id=single_a.id, role="recruiter")
    m_cross = OrganizationMembership(organization_id=org_b.id, user_id=cross_b.id, role="recruiter")
    m_multi_a = OrganizationMembership(organization_id=org_a.id, user_id=multi.id, role="recruiter")
    m_multi_b = OrganizationMembership(organization_id=org_b.id, user_id=multi.id, role="hiring_manager")
    m_guest = OrganizationMembership(organization_id=org_a.id, user_id=guest_a.id, role="guest")
    db.add_all([m_single, m_cross, m_multi_a, m_multi_b, m_guest])

    # Ensure deterministic primary membership ordering between multi's two memberships
    # by making m_multi_a explicitly older than m_multi_b if timestamps share a second.
    from datetime import timedelta
    base_ts = datetime.now(timezone.utc)
    m_multi_a.created_at = base_ts - timedelta(minutes=10)
    m_multi_b.created_at = base_ts

    active_a = Job(organization_id=org_a.id, created_by_user_id=single_a.id, title="I1 Active A", raw_description="Active desc", required_skills="Python", status="Active")
    draft_a = Job(organization_id=org_a.id, created_by_user_id=single_a.id, title="I1 Draft A", raw_description="Secret Draft A", required_skills="Rust", status="Draft")
    draft_b = Job(organization_id=org_b.id, created_by_user_id=cross_b.id, title="I1 Draft B", raw_description="Secret Draft B", required_skills="Go", status="Draft")
    db.add_all([active_a, draft_a, draft_b])
    db.commit()

    tok_single_a = create_access_token(single_a.id, "recruiter", single_a.email)
    tok_cross_b = create_access_token(cross_b.id, "recruiter", cross_b.email, organization_id=org_b.id)
    tok_multi_no_org = create_access_token(multi.id, "recruiter", multi.email)
    tok_multi_jwt_b = create_access_token(multi.id, "recruiter", multi.email, organization_id=org_b.id)
    tok_guest = create_access_token(guest_a.id, "recruiter", guest_a.email, organization_id=org_a.id)
    tok_cand = create_access_token(cand.id, "candidate", cand.email)
    tok_admin = create_access_token(admin.id, "admin", admin.email)
    resume_text = "Experienced engineer with 5 years in Python, Rust, and Go systems."

    def _assert_both(job_obj: Job, headers: dict, expected: int, label: str):
        r_get = client.get(f"/api/jobs/{job_obj.id}", headers=headers)
        r_score = client.post(
            "/api/analysis/score",
            headers=headers,
            json={"resumeText": resume_text, "jobId": str(job_obj.id)},
        )
        assert r_get.status_code == expected, f"[{label}] GET /jobs/{job_obj.id} expected {expected}, got {r_get.status_code}: {r_get.text}"
        assert r_score.status_code == expected, f"[{label}] POST /analysis/score expected {expected}, got {r_score.status_code}: {r_score.text}"

    # 1. Single-org recruiter
    _assert_both(draft_a, {"Authorization": f"Bearer {tok_single_a}"}, 200, "single_a -> own draft")
    _assert_both(draft_b, {"Authorization": f"Bearer {tok_single_a}"}, 404, "single_a -> org B draft")

    # 2. Cross-org recruiter, candidate, and unprivileged org member (lacking manage_jobs|view_jobs)
    _assert_both(draft_a, {"Authorization": f"Bearer {tok_cross_b}"}, 404, "cross_b -> org A draft")
    _assert_both(draft_a, {"Authorization": f"Bearer {tok_cand}"}, 404, "cand -> org A draft")
    _assert_both(draft_a, {"Authorization": f"Bearer {tok_guest}"}, 404, "guest -> org A draft")

    # 3. Multi-org recruiter explicitly selecting Org A
    _assert_both(draft_a, {"Authorization": f"Bearer {tok_multi_no_org}", "X-Organization-Id": str(org_a.id)}, 200, "multi hdr A -> draft A")
    _assert_both(draft_b, {"Authorization": f"Bearer {tok_multi_no_org}", "X-Organization-Id": str(org_a.id)}, 404, "multi hdr A -> draft B")

    # 4. Multi-org recruiter explicitly selecting Org B (via header or query param)
    _assert_both(draft_b, {"Authorization": f"Bearer {tok_multi_no_org}", "X-Organization-Id": str(org_b.id)}, 200, "multi hdr B -> draft B")
    _assert_both(draft_a, {"Authorization": f"Bearer {tok_multi_no_org}", "X-Organization-Id": str(org_b.id)}, 404, "multi hdr B -> draft A")

    # 5. Multi-org recruiter WITHOUT explicit header and WITHOUT JWT org_id -> deterministic primary org (Org A) only
    _assert_both(draft_a, {"Authorization": f"Bearer {tok_multi_no_org}"}, 200, "multi default -> draft A")
    _assert_both(draft_b, {"Authorization": f"Bearer {tok_multi_no_org}"}, 404, "multi default -> draft B denied")

    # 6. Multi-org recruiter with JWT org_id selecting secondary Org B
    _assert_both(draft_b, {"Authorization": f"Bearer {tok_multi_jwt_b}"}, 200, "multi jwt B -> draft B")
    _assert_both(draft_a, {"Authorization": f"Bearer {tok_multi_jwt_b}"}, 404, "multi jwt B -> draft A denied")

    # 7. Admin accesses both
    _assert_both(draft_a, {"Authorization": f"Bearer {tok_admin}"}, 200, "admin -> draft A")
    _assert_both(draft_b, {"Authorization": f"Bearer {tok_admin}"}, 200, "admin -> draft B")

    # 8. Public Active job visibility preserved
    assert client.get(f"/api/jobs/{active_a.id}").status_code == 200
    assert client.post("/api/analysis/score", headers={"Authorization": f"Bearer {tok_cand}"}, json={"resumeText": resume_text, "jobId": str(active_a.id)}).status_code == 200

    # 9. Removed membership revokes access even with valid unexpired JWT org_id
    db.delete(m_multi_b)
    db.commit()
    _assert_both(draft_b, {"Authorization": f"Bearer {tok_multi_jwt_b}"}, 404, "removed membership -> draft B denied")
    _assert_both(draft_b, {"Authorization": f"Bearer {tok_multi_no_org}", "X-Organization-Id": str(org_b.id)}, 404, "removed membership hdr -> draft B denied")


def test_issue2_admin_and_recruiter_org_header_validation(client: TestClient, db: Session):
    """Issue 2 regression: Malformed X-Organization-Id headers return 400 consistently
    for both admins and recruiters across all org-context endpoints, while valid org UUIDs
    preserve global admin access even without membership.
    """
    from app.core.security import hash_password

    org_a = Organization(name="HdrVal Alpha", slug=f"hdrval-a-{uuid.uuid4().hex[:6]}")
    org_b = Organization(name="HdrVal Beta", slug=f"hdrval-b-{uuid.uuid4().hex[:6]}")
    rec_a = User(email="rec_i2@test.com", full_name="Rec A", role="recruiter", password_hash=hash_password("StrongPass@2026!"), is_verified=True)
    cand = User(email="cand_i2@test.com", full_name="Cand I2", role="candidate", password_hash=hash_password("StrongPass@2026!"), is_verified=True)
    admin = User(email="admin_i2@test.com", full_name="Admin I2", role="admin", password_hash=hash_password("StrongPass@2026!"), is_verified=True)
    db.add_all([org_a, org_b, rec_a, cand, admin])
    db.flush()

    db.add(OrganizationMembership(organization_id=org_a.id, user_id=rec_a.id, role="recruiter"))
    draft_a = Job(organization_id=org_a.id, created_by_user_id=rec_a.id, title="I2 Draft", raw_description="Secret I2", required_skills="Python", status="Draft")
    db.add(draft_a)
    db.flush()
    app_a = Application(job_id=draft_a.id, candidate_id=cand.id, status="applied", ai_score=80.0, analysis_data='{"skills": {"score": 80}}')
    db.add(app_a)
    db.commit()

    tok_admin = create_access_token(admin.id, "admin", admin.email)
    tok_rec = create_access_token(rec_a.id, "recruiter", rec_a.email, organization_id=org_a.id)
    resume_text = "Senior Python engineer with 6 years of production experience."
    unrelated_org_uuid = str(uuid.uuid4())

    def _call_all(headers: dict):
        return {
            "get_job": client.get(f"/api/jobs/{draft_a.id}", headers=headers),
            "score": client.post("/api/analysis/score", headers=headers, json={"resumeText": resume_text, "jobId": str(draft_a.id)}),
            "analysis_app": client.get(f"/api/analysis/application/{app_a.id}", headers=headers),
            "app_detail": client.get(f"/api/applications/{app_a.id}", headers=headers),
        }

    # 1. Admin + malformed X-Organization-Id (header or query) -> 400 across all endpoints
    for hdrs in (
        {"Authorization": f"Bearer {tok_admin}", "X-Organization-Id": "not-a-uuid"},
        {"Authorization": f"Bearer {tok_admin}"},
    ):
        if "X-Organization-Id" in hdrs:
            for name, resp in _call_all(hdrs).items():
                assert resp.status_code == 400, f"admin malformed header {name}: {resp.status_code} {resp.text}"
        else:
            assert client.get(f"/api/jobs/{draft_a.id}?organization_id=bad", headers=hdrs).status_code == 400
            assert client.post("/api/analysis/score?organization_id=bad", headers=hdrs, json={"resumeText": resume_text, "jobId": str(draft_a.id)}).status_code == 400
            assert client.get(f"/api/analysis/application/{app_a.id}?organization_id=bad", headers=hdrs).status_code == 400
            assert client.get(f"/api/applications/{app_a.id}?organization_id=bad", headers=hdrs).status_code == 400

    # 2. Admin + valid org UUID (even without membership / unrelated org UUID) -> 200
    for hdrs in (
        {"Authorization": f"Bearer {tok_admin}", "X-Organization-Id": str(org_a.id)},
        {"Authorization": f"Bearer {tok_admin}", "X-Organization-Id": unrelated_org_uuid},
        {"Authorization": f"Bearer {tok_admin}"},
    ):
        for name, resp in _call_all(hdrs).items():
            assert resp.status_code == 200, f"admin valid/no header {name}: {resp.status_code} {resp.text}"

    # 3. Recruiter + malformed header -> 400
    for name, resp in _call_all({"Authorization": f"Bearer {tok_rec}", "X-Organization-Id": "bad-uuid"}).items():
        assert resp.status_code == 400, f"recruiter malformed {name}: {resp.status_code} {resp.text}"

    # 4. Recruiter + valid authorized org -> 200
    for name, resp in _call_all({"Authorization": f"Bearer {tok_rec}", "X-Organization-Id": str(org_a.id)}).items():
        assert resp.status_code == 200, f"recruiter authorized {name}: {resp.status_code} {resp.text}"

    # 5. Recruiter + valid unauthorized org -> 404 (job/score) and 403 (app/analysis)
    res_unauth = _call_all({"Authorization": f"Bearer {tok_rec}", "X-Organization-Id": str(org_b.id)})
    assert res_unauth["get_job"].status_code == 404
    assert res_unauth["score"].status_code == 404
    assert res_unauth["analysis_app"].status_code == 403
    assert res_unauth["app_detail"].status_code == 403


def test_issue3_ad_hoc_score_skips_heuristics_on_rejected_job(client: TestClient, db: Session):
    """Issue 3 regression: extract_candidate_heuristics must NOT execute when jobId is
    malformed, nonexistent, or refers to an unauthorized Draft/Paused/Closed job.
    """
    from unittest.mock import patch
    from app.api import analysis as analysis_module
    from app.core.security import hash_password

    org = Organization(name="PerfOrder Org", slug=f"perforder-{uuid.uuid4().hex[:6]}")
    hr = User(email="hr_i3@test.com", full_name="HR I3", role="hr", password_hash=hash_password("StrongPass@2026!"), is_verified=True)
    cand = User(email="cand_i3@test.com", full_name="Cand I3", role="candidate", password_hash=hash_password("StrongPass@2026!"), is_verified=True)
    db.add_all([org, hr, cand])
    db.flush()
    db.add(OrganizationMembership(organization_id=org.id, user_id=hr.id, role="owner"))

    active_job = Job(organization_id=org.id, created_by_user_id=hr.id, title="I3 Active", raw_description="Python dev", required_skills="Python", status="Active")
    draft_job = Job(organization_id=org.id, created_by_user_id=hr.id, title="I3 Draft", raw_description="Secret draft", required_skills="Rust", status="Draft")
    paused_job = Job(organization_id=org.id, created_by_user_id=hr.id, title="I3 Paused", raw_description="Secret paused", required_skills="Rust", status="Paused")
    closed_job = Job(organization_id=org.id, created_by_user_id=hr.id, title="I3 Closed", raw_description="Secret closed", required_skills="Rust", status="Closed")
    db.add_all([active_job, draft_job, paused_job, closed_job])
    db.commit()

    tok_hr = create_access_token(hr.id, "hr", hr.email, organization_id=org.id)
    tok_cand = create_access_token(cand.id, "candidate", cand.email)
    resume_text = "Python backend developer with 3 years FastAPI and PostgreSQL experience."

    with patch.object(
        analysis_module,
        "extract_candidate_heuristics",
        wraps=analysis_module.extract_candidate_heuristics,
    ) as spy_heuristics:
        # Rejected paths must NOT invoke extract_candidate_heuristics
        assert client.post("/api/analysis/score", headers={"Authorization": f"Bearer {tok_cand}"}, json={"resumeText": resume_text, "jobId": "not-a-uuid"}).status_code == 400
        assert client.post("/api/analysis/score", headers={"Authorization": f"Bearer {tok_cand}"}, json={"resumeText": resume_text, "jobId": str(uuid.uuid4())}).status_code == 404
        for private_job in (draft_job, paused_job, closed_job):
            r = client.post(
                "/api/analysis/score",
                headers={"Authorization": f"Bearer {tok_cand}"},
                json={"resumeText": resume_text, "jobId": str(private_job.id)},
            )
            assert r.status_code == 404
            assert private_job.title not in r.text
            assert "Rust" not in r.text
        assert spy_heuristics.call_count == 0

        # Permitted paths MUST invoke extract_candidate_heuristics once each
        r_active = client.post("/api/analysis/score", headers={"Authorization": f"Bearer {tok_cand}"}, json={"resumeText": resume_text, "jobId": str(active_job.id)})
        assert r_active.status_code == 200
        assert spy_heuristics.call_count == 1

        r_draft_hr = client.post("/api/analysis/score", headers={"Authorization": f"Bearer {tok_hr}"}, json={"resumeText": resume_text, "jobId": str(draft_job.id)})
        assert r_draft_hr.status_code == 200
        assert spy_heuristics.call_count == 2

        r_no_job = client.post("/api/analysis/score", headers={"Authorization": f"Bearer {tok_cand}"}, json={"resumeText": resume_text, "jobTitle": "Python Engineer", "requiredSkills": "Python"})
        assert r_no_job.status_code == 200
        assert spy_heuristics.call_count == 3


def test_admin_nonexistent_org_uuid_returns_404_on_recruiter_membership_routes(client: TestClient, db: Session):
    """Correction 1 regression: Admin supplying a syntactically valid UUID for a nonexistent
    organization on get_current_recruiter_membership / require_org_role guarded endpoints
    returns HTTP 404 (not NameError / 500), while valid existing org UUIDs work without membership
    and malformed org IDs return HTTP 400.
    """
    from app.core.security import hash_password

    org_a = Organization(name="MemCheck Alpha", slug=f"memcheck-a-{uuid.uuid4().hex[:6]}")
    rec_a = User(email="rec_mc1@test.com", full_name="Rec MC1", role="recruiter", password_hash=hash_password("StrongPass@2026!"), is_verified=True)
    admin = User(email="admin_mc1@test.com", full_name="Admin MC1", role="admin", password_hash=hash_password("StrongPass@2026!"), is_verified=True)
    db.add_all([org_a, rec_a, admin])
    db.flush()

    db.add(OrganizationMembership(organization_id=org_a.id, user_id=rec_a.id, role="recruiter"))
    job_a = Job(
        organization_id=org_a.id,
        created_by_user_id=rec_a.id,
        title="MemCheck Job",
        raw_description="Build APIs",
        required_skills="Python",
        status="Active",
    )
    db.add(job_a)
    db.commit()

    tok_admin = create_access_token(admin.id, "admin", admin.email)
    tok_rec = create_access_token(rec_a.id, "recruiter", rec_a.email, organization_id=org_a.id)
    nonexistent_org_id = str(uuid.uuid4())

    membership_routes = (
        "/api/jobs/my",
        f"/api/applications/job/{job_a.id}",
        f"/api/jobs/{job_a.id}/embeddings/status",
    )

    # 1. Admin + valid UUID for nonexistent organization -> clean 404 (no NameError / 500)
    for path in membership_routes:
        resp_hdr = client.get(
            path,
            headers={"Authorization": f"Bearer {tok_admin}", "X-Organization-Id": nonexistent_org_id},
        )
        assert resp_hdr.status_code == 404, f"{path} header got {resp_hdr.status_code}: {resp_hdr.text}"
        assert nonexistent_org_id in resp_hdr.json()["detail"]

        resp_qp = client.get(
            f"{path}?organization_id={nonexistent_org_id}",
            headers={"Authorization": f"Bearer {tok_admin}"},
        )
        assert resp_qp.status_code == 404, f"{path} query got {resp_qp.status_code}: {resp_qp.text}"
        assert nonexistent_org_id in resp_qp.json()["detail"]

    # 2. Admin + valid UUID for existing organization where admin has no membership -> 200
    for path in membership_routes:
        resp_ok = client.get(
            path,
            headers={"Authorization": f"Bearer {tok_admin}", "X-Organization-Id": str(org_a.id)},
        )
        assert resp_ok.status_code == 200, f"{path} valid org got {resp_ok.status_code}: {resp_ok.text}"

    # 3. Admin and Recruiter + malformed org header/query -> 400
    for tok in (tok_admin, tok_rec):
        for path in membership_routes:
            r_hdr = client.get(
                path,
                headers={"Authorization": f"Bearer {tok}", "X-Organization-Id": "not-a-uuid"},
            )
            assert r_hdr.status_code == 400, f"{path} malformed header got {r_hdr.status_code}: {r_hdr.text}"

            r_qp = client.get(
                f"{path}?organization_id=bad-uuid",
                headers={"Authorization": f"Bearer {tok}"},
            )
            assert r_qp.status_code == 400, f"{path} malformed query got {r_qp.status_code}: {r_qp.text}"


def test_admin_and_recruiter_org_header_consistency_on_application_listings(client: TestClient, db: Session):
    """Correction 2A regression: GET /api/applications and GET /api/applications/organization
    reject malformed X-Organization-Id / organization_id with 400 for both admins and recruiters,
    while preserving global admin access when omitted or given a valid UUID (with no membership).
    """
    from app.core.security import hash_password

    org_a = Organization(name="AppList Alpha", slug=f"applist-a-{uuid.uuid4().hex[:6]}")
    org_b = Organization(name="AppList Beta", slug=f"applist-b-{uuid.uuid4().hex[:6]}")
    rec_a = User(email="rec_al1@test.com", full_name="Rec AL1", role="recruiter", password_hash=hash_password("StrongPass@2026!"), is_verified=True)
    cand = User(email="cand_al1@test.com", full_name="Cand AL1", role="candidate", password_hash=hash_password("StrongPass@2026!"), is_verified=True)
    admin = User(email="admin_al1@test.com", full_name="Admin AL1", role="admin", password_hash=hash_password("StrongPass@2026!"), is_verified=True)
    db.add_all([org_a, org_b, rec_a, cand, admin])
    db.flush()

    db.add(OrganizationMembership(organization_id=org_a.id, user_id=rec_a.id, role="recruiter"))
    job_a = Job(organization_id=org_a.id, created_by_user_id=rec_a.id, title="AL Job A", raw_description="Desc A", status="Active")
    job_b = Job(organization_id=org_b.id, created_by_user_id=rec_a.id, title="AL Job B", raw_description="Desc B", status="Active")
    db.add_all([job_a, job_b])
    db.flush()

    app_a = Application(job_id=job_a.id, candidate_id=cand.id, status="applied")
    app_b = Application(job_id=job_b.id, candidate_id=cand.id, status="applied")
    db.add_all([app_a, app_b])
    db.commit()

    tok_admin = create_access_token(admin.id, "admin", admin.email)
    tok_rec = create_access_token(rec_a.id, "recruiter", rec_a.email, organization_id=org_a.id)

    for path in ("/api/applications", "/api/applications/organization"):
        # 1. Admin + malformed header/query -> 400
        assert client.get(path, headers={"Authorization": f"Bearer {tok_admin}", "X-Organization-Id": "not-a-uuid"}).status_code == 400
        assert client.get(f"{path}?organization_id=bad", headers={"Authorization": f"Bearer {tok_admin}"}).status_code == 400

        # 2. Recruiter + malformed header/query -> 400
        assert client.get(path, headers={"Authorization": f"Bearer {tok_rec}", "X-Organization-Id": "not-a-uuid"}).status_code == 400
        assert client.get(f"{path}?organization_id=bad", headers={"Authorization": f"Bearer {tok_rec}"}).status_code == 400

        # 3. Admin + omitted org header -> 200 global access across both orgs
        admin_omitted = client.get(path, headers={"Authorization": f"Bearer {tok_admin}"})
        assert admin_omitted.status_code == 200, admin_omitted.text
        admin_ids_omitted = {item["id"] for item in admin_omitted.json()["data"]}
        assert {str(app_a.id), str(app_b.id)}.issubset(admin_ids_omitted)

        # 4. Admin + valid UUID (even org_b or nonexistent UUID with zero memberships) -> 200 global access preserved
        for valid_hdr in (str(org_b.id), str(uuid.uuid4())):
            admin_valid = client.get(path, headers={"Authorization": f"Bearer {tok_admin}", "X-Organization-Id": valid_hdr})
            assert admin_valid.status_code == 200, admin_valid.text
            admin_ids_valid = {item["id"] for item in admin_valid.json()["data"]}
            assert {str(app_a.id), str(app_b.id)}.issubset(admin_ids_valid)

        # 5. Recruiter + Org A -> scoped 200; Org B -> 403
        rec_ok = client.get(path, headers={"Authorization": f"Bearer {tok_rec}", "X-Organization-Id": str(org_a.id)})
        assert rec_ok.status_code == 200
        rec_ids = {item["id"] for item in rec_ok.json()["data"]}
        assert str(app_a.id) in rec_ids
        assert str(app_b.id) not in rec_ids

        rec_forbidden = client.get(path, headers={"Authorization": f"Bearer {tok_rec}", "X-Organization-Id": str(org_b.id)})
        assert rec_forbidden.status_code == 403

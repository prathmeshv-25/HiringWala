import uuid
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.security import create_access_token
from app.db.models.application import Application
from app.db.models.job import Job
from app.db.models.organization import Organization, OrganizationMembership
from app.db.models.user import User


def test_rankings_leaderboard_and_interview_evaluation(client: TestClient, db: Session):
    """Test candidate rankings leaderboard calculation, interview evaluation, and HR decisions."""
    # 1. Setup Organization & Recruiter
    org = Organization(name="HireWala Labs", slug="hirewala-labs")
    db.add(org)
    db.flush()

    recruiter = User(
        email="recruiter.rankings@example.com",
        full_name="Rankings Recruiter",
        role="recruiter",
        is_active=True,
    )
    db.add(recruiter)
    db.flush()

    mem = OrganizationMembership(
        organization_id=org.id,
        user_id=recruiter.id,
        role="recruiter",
    )
    db.add(mem)
    db.flush()

    # 2. Setup Candidates (one with profile, one WITHOUT profile to verify null-safety)
    cand1 = User(
        email="cand1.rankings@example.com",
        full_name="Alice Candidate",
        role="candidate",
        is_active=True,
    )
    cand2 = User(
        email="cand2.rankings@example.com",
        full_name="Bob Candidate",
        role="candidate",
        is_active=True,
    )
    db.add_all([cand1, cand2])
    db.flush()

    # 3. Setup Job
    job = Job(
        organization_id=org.id,
        created_by_user_id=recruiter.id,
        title="Full Stack Software Engineer",
        raw_description="Looking for top talent",
        status="Active",
    )
    db.add(job)
    db.flush()

    # 4. Setup Applications with scores
    app1 = Application(
        job_id=job.id,
        candidate_id=cand1.id,
        status="applied",
        skill_match_score=90.0,
        resume_score=80.0,
    )
    app2 = Application(
        job_id=job.id,
        candidate_id=cand2.id,
        status="applied",
        skill_match_score=75.0,
        resume_score=70.0,
    )
    db.add_all([app1, app2])
    db.commit()

    rec_token = create_access_token(
        user_id=recruiter.id,
        role="recruiter",
        email=recruiter.email,
        organization_id=org.id,
    )
    headers = {"Authorization": f"Bearer {rec_token}"}

    # 5. GET /api/rankings/job/{job_id}
    res = client.get(f"/api/rankings/job/{job.id}", headers=headers)
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["success"] is True
    assert len(data["leaderboard"]) == 2

    # Verify rank order (Alice should be #1 with higher score)
    top_cand = data["leaderboard"][0]
    second_cand = data["leaderboard"][1]
    assert top_cand["id"] == str(app1.id)
    assert top_cand["rank"] == 1
    assert second_cand["id"] == str(app2.id)
    assert second_cand["rank"] == 2
    assert top_cand["ranking_stage"] == "pre_interview"

    # 6. POST /api/rankings/evaluate (Evaluate Interview for Bob)
    eval_res = client.post(
        "/api/rankings/evaluate",
        headers=headers,
        json={
            "applicationId": str(app2.id),
            "technicalRating": 95,
            "communicationRating": 90,
            "problemSolvingRating": 95,
            "notes": "Exceptional problem solving and communication.",
        },
    )
    assert eval_res.status_code == 200, eval_res.text
    eval_data = eval_res.json()
    assert eval_data["success"] is True
    assert eval_data["data"]["interviewScore"] > 0

    # 7. Refresh leaderboard and check updated post-interview ranks
    res_after_eval = client.get(f"/api/rankings/job/{job.id}", headers=headers)
    assert res_after_eval.status_code == 200
    after_data = res_after_eval.json()
    bob_entry = next(c for c in after_data["leaderboard"] if c["id"] == str(app2.id))
    assert bob_entry["ranking_stage"] == "post_interview"
    assert bob_entry["interview_score"] is not None

    # 8. PATCH /api/rankings/decision/{application_id} (HR Decision)
    dec_res = client.patch(
        f"/api/rankings/decision/{app2.id}",
        headers=headers,
        json={
            "decision": "shortlisted",
            "notes": "Shortlisted for executive panel round.",
        },
    )
    assert dec_res.status_code == 200, dec_res.text
    dec_data = dec_res.json()
    assert dec_data["success"] is True
    assert dec_data["data"]["decision"] == "shortlisted"

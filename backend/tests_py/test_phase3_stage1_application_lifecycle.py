"""Phase 3 Stage 1 — Application Lifecycle, State Machine & Activity History Tests.

Covers:
1. Canonical status validation, alias normalization, and disallowed transitions (400 / 409).
2. Authorized decision reversals with confirmation and written reason (403 / 409 / 400 / 200).
3. Viewing endpoints never mutate Application.status.
4. Soft withdrawal preserving Application, Screening, Interview, InterviewEvaluation, Offer, and AuditLog.
5. Re-application policy and concurrent duplicate submission IntegrityError handling (without masking unrelated DB errors).
6. Closed job preservation and controlled recruiter transition policy.
7. Role-aware paginated GET /api/applications/{app_id}/timeline (candidate redaction vs recruiter audit details, no fabricated events).
8. Alembic migration 0018 upgrade/downgrade index & row preservation.
9. Live PostgreSQL concurrency verification (duplicate submission race + withdrawal vs recruiter transition race).
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from urllib.parse import urlsplit, urlunsplit
import os
import subprocess
import sys
import threading
import uuid

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.core.database import Base, get_db
from app.core.rate_limit import reset_rate_limits
from app.core.security import create_access_token, hash_password
from app.db.models.application import Application
from app.db.models.audit_log import AuditLog
from app.db.models.interview import Interview, InterviewEvaluation
from app.db.models.job import Job
from app.db.models.offer import Offer
from app.db.models.organization import Organization, OrganizationMembership
from app.db.models.screening import Screening
from app.db.models.user import User
from app.main import app
from tests_py.conftest import onboard_candidate
from tests_py.pg_test_utils import require_safe_test_postgres_url


def _setup_org_job_and_cand(client: TestClient, db: Session, *, job_status: str = "Active"):
    org = Organization(name="Lifecycle Corp", slug=f"lifecycle-{uuid.uuid4().hex[:8]}")
    other_org = Organization(name="Outside Corp", slug=f"outside-{uuid.uuid4().hex[:8]}")
    db.add_all([org, other_org])
    db.flush()

    owner = User(
        email=f"owner_{uuid.uuid4().hex[:6]}@lc.test",
        full_name="Owner User",
        role="hr",
        password_hash=hash_password("StrongPass@2026!"),
        is_verified=True,
        is_active=True,
    )
    recruiter = User(
        email=f"rec_{uuid.uuid4().hex[:6]}@lc.test",
        full_name="Recruiter User",
        role="recruiter",
        password_hash=hash_password("StrongPass@2026!"),
        is_verified=True,
        is_active=True,
    )
    other_hr = User(
        email=f"other_{uuid.uuid4().hex[:6]}@out.test",
        full_name="Outside HR",
        role="hr",
        password_hash=hash_password("StrongPass@2026!"),
        is_verified=True,
        is_active=True,
    )
    cand = User(
        email=f"cand_{uuid.uuid4().hex[:6]}@cand.test",
        full_name="Priya Candidate",
        role="candidate",
        password_hash=hash_password("StrongPass@2026!"),
        is_verified=True,
        is_active=True,
    )
    db.add_all([owner, recruiter, other_hr, cand])
    db.flush()

    db.add_all(
        [
            OrganizationMembership(organization_id=org.id, user_id=owner.id, role="owner"),
            OrganizationMembership(organization_id=org.id, user_id=recruiter.id, role="recruiter"),
            OrganizationMembership(organization_id=other_org.id, user_id=other_hr.id, role="owner"),
        ]
    )

    job = Job(
        organization_id=org.id,
        created_by_user_id=owner.id,
        title="Backend Systems Engineer",
        location="Remote",
        raw_description=(
            "Design, build, and operate scalable distributed Python and PostgreSQL services "
            "for enterprise hiring workflows with strict auditability and concurrency guarantees."
        ),
        required_skills="Python, FastAPI, PostgreSQL",
        status=job_status,
    )
    db.add(job)
    db.commit()

    cand_token = create_access_token(user_id=cand.id, role="candidate", email=cand.email)
    onboard_candidate(client, cand_token)

    owner_headers = {
        "Authorization": f"Bearer {create_access_token(user_id=owner.id, role=owner.role, email=owner.email, organization_id=org.id)}",
        "X-Organization-Id": str(org.id),
    }
    rec_headers = {
        "Authorization": f"Bearer {create_access_token(user_id=recruiter.id, role=recruiter.role, email=recruiter.email, organization_id=org.id)}",
        "X-Organization-Id": str(org.id),
    }
    other_headers = {
        "Authorization": f"Bearer {create_access_token(user_id=other_hr.id, role=other_hr.role, email=other_hr.email, organization_id=other_org.id)}",
        "X-Organization-Id": str(other_org.id),
    }
    cand_headers = {"Authorization": f"Bearer {cand_token}"}

    return {
        "org": org,
        "other_org": other_org,
        "owner": owner,
        "recruiter": recruiter,
        "other_hr": other_hr,
        "cand": cand,
        "job": job,
        "owner_headers": owner_headers,
        "rec_headers": rec_headers,
        "other_headers": other_headers,
        "cand_headers": cand_headers,
    }


def _submit_application(client: TestClient, cand_headers: dict, job_id: uuid.UUID) -> str:
    res = client.post(
        "/api/applications",
        headers=cand_headers,
        json={"jobId": str(job_id), "coverLetter": "Excited to contribute."},
    )
    assert res.status_code == 201, res.text
    return res.json()["data"]["id"]


def test_state_machine_validation_aliases_and_view_non_mutation(client: TestClient, db: Session):
    ctx = _setup_org_job_and_cand(client, db)
    app_id = _submit_application(client, ctx["cand_headers"], ctx["job"].id)

    # Employer viewing records activity without mutating Application.status
    view_res = client.get(f"/api/applications/{app_id}?track_view=true", headers=ctx["rec_headers"])
    assert view_res.status_code == 200
    assert view_res.json()["data"]["status"] == "applied"
    assert view_res.json()["data"]["viewed_at"] is not None

    # Arbitrary status -> 400
    bad_status = client.patch(
        f"/api/applications/{app_id}/status",
        headers=ctx["rec_headers"],
        json={"status": "super_shortlisted_magic"},
    )
    assert bad_status.status_code == 400

    # Direct recruiter attempt to set 'withdrawn' -> 400
    rec_withdraw = client.patch(
        f"/api/applications/{app_id}/status",
        headers=ctx["rec_headers"],
        json={"status": "withdrawn"},
    )
    assert rec_withdraw.status_code == 400

    # Disallowed skip: applied -> hired -> 409
    skip_hire = client.patch(
        f"/api/applications/{app_id}/status",
        headers=ctx["owner_headers"],
        json={"status": "hired"},
    )
    assert skip_hire.status_code == 409

    # Legacy alias 'screening' normalizes cleanly to 'under_review'
    alias_res = client.patch(
        f"/api/applications/{app_id}/status",
        headers=ctx["rec_headers"],
        json={"status": "screening"},
    )
    assert alias_res.status_code == 200
    assert alias_res.json()["data"]["status"] == "under_review"

    # Forward pipeline including multi-round interview_done -> interview_scheduled -> interview_done -> offered -> hired
    for step_status, expected in (
        ("shortlisted", "shortlisted"),
        ("interview_scheduled", "interview_scheduled"),
        ("interview_completed", "interview_done"),
        ("interview_scheduled", "interview_scheduled"),
        ("interview_done", "interview_done"),
        ("offered", "offered"),
        ("hired", "hired"),
    ):
        r = client.patch(
            f"/api/applications/{app_id}/status",
            headers=ctx["rec_headers"],
            json={"status": step_status},
        )
        assert r.status_code == 200, r.text
        assert r.json()["data"]["status"] == expected


def test_decision_reversal_authorization_confirmation_and_audit(client: TestClient, db: Session):
    ctx = _setup_org_job_and_cand(client, db)
    app_id = _submit_application(client, ctx["cand_headers"], ctx["job"].id)

    # Move candidate to rejected
    rej = client.patch(
        f"/api/applications/{app_id}/status",
        headers=ctx["rec_headers"],
        json={"status": "rejected", "notes": "Role requirements shifted"},
    )
    assert rej.status_code == 200
    assert rej.json()["data"]["status"] == "rejected"

    # Regular recruiter cannot reverse a rejected hiring decision -> 403
    rec_reverse = client.patch(
        f"/api/applications/{app_id}/status",
        headers=ctx["rec_headers"],
        json={
            "status": "shortlisted",
            "confirmReversal": True,
            "reason": "Role reopened after budget approval.",
        },
    )
    assert rec_reverse.status_code == 403

    # Owner without confirmReversal -> 409
    no_confirm = client.patch(
        f"/api/applications/{app_id}/status",
        headers=ctx["owner_headers"],
        json={"status": "shortlisted", "reason": "Valid long reason here"},
    )
    assert no_confirm.status_code == 409

    # Owner with short/missing reason -> 400
    short_reason = client.patch(
        f"/api/applications/{app_id}/status",
        headers=ctx["owner_headers"],
        json={"status": "shortlisted", "confirmReversal": True, "reason": "oops"},
    )
    assert short_reason.status_code == 400

    # Owner with confirmation + meaningful reason succeeds and writes immutable reversal audit
    ok_reverse = client.patch(
        f"/api/applications/{app_id}/status",
        headers=ctx["owner_headers"],
        json={
            "status": "shortlisted",
            "confirmReversal": True,
            "reason": "Hiring panel reconsidered architecture round score.",
        },
    )
    assert ok_reverse.status_code == 200, ok_reverse.text
    assert ok_reverse.json()["data"]["status"] == "shortlisted"

    rev_audit = (
        db.query(AuditLog)
        .filter(
            AuditLog.entity_type == "application",
            AuditLog.entity_id == app_id,
            AuditLog.action == "application_decision_reversed",
        )
        .first()
    )
    assert rev_audit is not None
    parsed_rev_details = json.loads(rev_audit.details) if isinstance(rev_audit.details, str) else rev_audit.details
    assert parsed_rev_details["previous_status"] == "rejected"
    assert parsed_rev_details["new_status"] == "shortlisted"
    assert "architecture round score" in parsed_rev_details["reason"]


def test_soft_withdrawal_preserves_history_and_blocks_mutations_and_reapply(client: TestClient, db: Session):
    ctx = _setup_org_job_and_cand(client, db)
    app_id = _submit_application(client, ctx["cand_headers"], ctx["job"].id)

    # Progress through interview + offer so child records exist
    assert (
        client.patch(
            f"/api/applications/{app_id}/status",
            headers=ctx["rec_headers"],
            json={"status": "shortlisted"},
        ).status_code
        == 200
    )

    iv_res = client.post(
        "/api/interviews/schedule",
        headers=ctx["rec_headers"],
        json={
            "applicationId": app_id,
            "roundName": "System Design",
            "roundType": "technical",
            "scheduledAt": (datetime.now(timezone.utc) + timedelta(days=1)).isoformat(),
            "durationMinutes": 45,
        },
    )
    assert iv_res.status_code == 201, iv_res.text
    iv_id = iv_res.json()["data"]["id"]

    eval_res = client.post(
        f"/api/interviews/{iv_id}/evaluate",
        headers=ctx["rec_headers"],
        json={
            "technicalScore": 85,
            "communicationScore": 84,
            "problemSolvingScore": 86,
            "overallScore": 85,
            "recommendation": "hire",
            "feedback": "Strong fundamentals.",
        },
    )
    assert eval_res.status_code == 200, eval_res.text

    offer_res = client.post(
        "/api/offers",
        headers=ctx["rec_headers"],
        json={
            "applicationId": app_id,
            "designation": "Backend Systems Engineer",
            "offeredSalary": "2400000",
            "joiningDate": "2027-02-01",
            "expiryDate": "2027-01-15",
        },
    )
    assert offer_res.status_code == 201, offer_res.text
    offer_id = offer_res.json()["data"]["id"]

    # Outside user cannot withdraw
    assert client.delete(f"/api/applications/{app_id}", headers=ctx["other_headers"]).status_code == 403

    # Candidate withdraws -> soft state change only
    w_res = client.delete(f"/api/applications/{app_id}", headers=ctx["cand_headers"])
    assert w_res.status_code == 200, w_res.text
    assert w_res.json()["data"]["status"] == "withdrawn"

    db.expire_all()
    a_uuid = uuid.UUID(app_id)
    app_row = db.query(Application).filter(Application.id == a_uuid).first()
    assert app_row is not None
    assert app_row.status == "withdrawn"
    assert db.query(Interview).filter(Interview.id == uuid.UUID(iv_id)).first() is not None
    assert db.query(InterviewEvaluation).filter(InterviewEvaluation.interview_id == uuid.UUID(iv_id)).first() is not None
    assert db.query(Offer).filter(Offer.id == uuid.UUID(offer_id)).first() is not None
    assert (
        db.query(AuditLog)
        .filter(AuditLog.entity_type == "application", AuditLog.entity_id == app_id, AuditLog.action == "application_withdrawn")
        .first()
        is not None
    )

    # Candidate still sees preserved withdrawn application in /api/applications/my
    my_apps = client.get("/api/applications/my", headers=ctx["cand_headers"])
    assert my_apps.status_code == 200
    assert any(item["id"] == app_id and item["status"] == "withdrawn" for item in my_apps.json()["data"])

    # Repeated withdrawal rejected cleanly -> 409
    w_again = client.delete(f"/api/applications/{app_id}", headers=ctx["cand_headers"])
    assert w_again.status_code == 409

    # Recruiter cannot mutate withdrawn application -> 409
    rec_edit = client.patch(
        f"/api/applications/{app_id}/status",
        headers=ctx["owner_headers"],
        json={"status": "shortlisted", "confirmReversal": True, "reason": "Try reopening withdrawn app"},
    )
    assert rec_edit.status_code == 409

    # Scheduling new interview or offer on withdrawn application -> 409
    assert (
        client.post(
            "/api/interviews/schedule",
            headers=ctx["rec_headers"],
            json={
                "applicationId": app_id,
                "roundName": "Follow-up",
                "roundType": "hr",
                "scheduledAt": (datetime.now(timezone.utc) + timedelta(days=2)).isoformat(),
                "durationMinutes": 30,
            },
        ).status_code
        == 409
    )

    # Reapplying to the same job respects unique constraint history cleanly -> 409
    reapply = client.post(
        "/api/applications",
        headers=ctx["cand_headers"],
        json={"jobId": str(ctx["job"].id)},
    )
    assert reapply.status_code == 409
    assert "withdrew" in reapply.json()["detail"].lower()


def test_post_hire_withdrawal_blocked(client: TestClient, db: Session):
    ctx = _setup_org_job_and_cand(client, db)
    app_id = _submit_application(client, ctx["cand_headers"], ctx["job"].id)

    for st in ("shortlisted", "offered", "hired"):
        r = client.patch(f"/api/applications/{app_id}/status", headers=ctx["owner_headers"], json={"status": st})
        assert r.status_code == 200

    res = client.delete(f"/api/applications/{app_id}", headers=ctx["cand_headers"])
    assert res.status_code == 409
    assert "hired" in res.json()["detail"].lower()


def test_withdrawal_matrix_closed_job_and_terminal_application_states(client: TestClient, db: Session):
    """Independently verifies all 5 withdrawal cases distinguishing Job.status vs terminal Application.status."""
    ctx = _setup_org_job_and_cand(client, db)

    # Helper to create additional active jobs in the same org cleanly
    def _new_job(title: str) -> Job:
        j = Job(
            organization_id=ctx["org"].id,
            created_by_user_id=ctx["owner"].id,
            title=title,
            location="Remote",
            raw_description="Enterprise backend distributed architecture role.",
            required_skills="Python, FastAPI",
            status="Active",
        )
        db.add(j)
        db.commit()
        db.refresh(j)
        return j

    # Case 1: Candidate withdraws an existing active application while its Job is Closed -> 200
    job_closed = _new_job("Closed Job Withdrawal Role")
    app_closed_job_id = _submit_application(client, ctx["cand_headers"], job_closed.id)
    assert client.patch(
        f"/api/jobs/{job_closed.id}/status",
        headers=ctx["owner_headers"],
        json={"status": "Closed"},
    ).status_code == 200
    w_closed_job = client.delete(f"/api/applications/{app_closed_job_id}", headers=ctx["cand_headers"])
    assert w_closed_job.status_code == 200, w_closed_job.text
    assert w_closed_job.json()["data"]["status"] == "withdrawn"

    # Case 2: Candidate withdraws an existing active application while its Job is Open -> 200
    job_open = _new_job("Open Job Withdrawal Role")
    app_open_job_id = _submit_application(client, ctx["cand_headers"], job_open.id)
    w_open_job = client.delete(f"/api/applications/{app_open_job_id}", headers=ctx["cand_headers"])
    assert w_open_job.status_code == 200, w_open_job.text
    assert w_open_job.json()["data"]["status"] == "withdrawn"

    # Case 3: Candidate attempts to withdraw an already-withdrawn application -> 409
    w_repeat = client.delete(f"/api/applications/{app_open_job_id}", headers=ctx["cand_headers"])
    assert w_repeat.status_code == 409

    # Case 4: Candidate attempts to withdraw after being hired -> 409
    job_hired = _new_job("Hired Withdrawal Guard Role")
    app_hired_id = _submit_application(client, ctx["cand_headers"], job_hired.id)
    for st in ("shortlisted", "offered", "hired"):
        assert client.patch(
            f"/api/applications/{app_hired_id}/status",
            headers=ctx["owner_headers"],
            json={"status": st},
        ).status_code == 200
    w_hired = client.delete(f"/api/applications/{app_hired_id}", headers=ctx["cand_headers"])
    assert w_hired.status_code == 409

    # Case 5: Candidate attempts to withdraw after rejection -> 409
    job_rejected = _new_job("Rejected Withdrawal Guard Role")
    app_rejected_id = _submit_application(client, ctx["cand_headers"], job_rejected.id)
    assert client.patch(
        f"/api/applications/{app_rejected_id}/status",
        headers=ctx["owner_headers"],
        json={"status": "rejected", "notes": "Role requirements not met."},
    ).status_code == 200
    w_rejected = client.delete(f"/api/applications/{app_rejected_id}", headers=ctx["cand_headers"])
    assert w_rejected.status_code == 409


def test_duplicate_application_integrity_error_handled_and_unrelated_not_masked(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
):
    ctx = _setup_org_job_and_cand(client, db)

    # Case 1: Unique constraint IntegrityError on uq_job_candidate_application -> clean 409 without DB error leak
    orig_commit = db.commit

    def _raise_uq_commit():
        raise IntegrityError(
            "INSERT INTO applications ...",
            {},
            Exception("UNIQUE constraint failed: applications.job_id, applications.candidate_id"),
        )

    monkeypatch.setattr(db, "commit", _raise_uq_commit)
    res_dup = client.post(
        "/api/applications",
        headers=ctx["cand_headers"],
        json={"jobId": str(ctx["job"].id)},
    )
    assert res_dup.status_code == 409
    assert "UNIQUE constraint failed" not in res_dup.text
    assert "already" in res_dup.json()["detail"].lower()

    # Case 2: Unrelated IntegrityError (NOT duplicate application) is NOT masked as 409
    def _raise_other_integrity():
        raise IntegrityError(
            "INSERT INTO applications ...",
            {},
            Exception("NOT NULL constraint failed: audit_logs.action"),
        )

    monkeypatch.setattr(db, "commit", _raise_other_integrity)
    non_raising_client = TestClient(app, raise_server_exceptions=False)
    res_other = non_raising_client.post(
        "/api/applications",
        headers=ctx["cand_headers"],
        json={"jobId": str(ctx["job"].id)},
    )
    assert res_other.status_code == 500
    monkeypatch.setattr(db, "commit", orig_commit)


def test_closed_job_preserves_applications_and_requires_reopen_to_advance(client: TestClient, db: Session):
    ctx = _setup_org_job_and_cand(client, db)
    app_id = _submit_application(client, ctx["cand_headers"], ctx["job"].id)

    # Close job
    close_res = client.patch(
        f"/api/jobs/{ctx['job'].id}/status",
        headers=ctx["owner_headers"],
        json={"status": "Closed"},
    )
    assert close_res.status_code == 200

    # Existing application and timeline stay accessible
    assert client.get(f"/api/applications/{app_id}", headers=ctx["cand_headers"]).status_code == 200
    assert client.get(f"/api/applications/{app_id}/timeline", headers=ctx["rec_headers"]).status_code == 200

    # Advancing on a closed job is blocked (409) until reopened
    adv_closed = client.patch(
        f"/api/applications/{app_id}/status",
        headers=ctx["owner_headers"],
        json={"status": "shortlisted"},
    )
    assert adv_closed.status_code == 409

    # Controlled rejection finalization remains allowed on Closed job
    rej_closed = client.patch(
        f"/api/applications/{app_id}/status",
        headers=ctx["owner_headers"],
        json={"status": "rejected", "notes": "Position closed before selection."},
    )
    assert rej_closed.status_code == 200

    # New candidate cannot apply to Closed job -> 400
    cand2 = User(
        email=f"cand2_{uuid.uuid4().hex[:6]}@cand.test",
        full_name="Second Candidate",
        role="candidate",
        password_hash=hash_password("StrongPass@2026!"),
        is_verified=True,
        is_active=True,
    )
    db.add(cand2)
    db.commit()
    cand2_token = create_access_token(user_id=cand2.id, role="candidate", email=cand2.email)
    onboard_candidate(client, cand2_token)

    apply_closed = client.post(
        "/api/applications",
        headers={"Authorization": f"Bearer {cand2_token}"},
        json={"jobId": str(ctx["job"].id)},
    )
    assert apply_closed.status_code == 400

    # Reopening the job permits normal advancement again
    reopen_res = client.patch(
        f"/api/jobs/{ctx['job'].id}/status",
        headers=ctx["owner_headers"],
        json={"status": "Active"},
    )
    assert reopen_res.status_code == 200
    rev_res = client.patch(
        f"/api/applications/{app_id}/status",
        headers=ctx["owner_headers"],
        json={
            "status": "shortlisted",
            "confirmReversal": True,
            "reason": "Job requisition was reopened cleanly.",
        },
    )
    assert rev_res.status_code == 200
    assert rev_res.json()["data"]["status"] == "shortlisted"


def test_role_aware_paginated_timeline_redaction_and_no_fabricated_events(client: TestClient, db: Session):
    ctx = _setup_org_job_and_cand(client, db)
    app_id = _submit_application(client, ctx["cand_headers"], ctx["job"].id)

    # Trigger view + forward transition + reversal with confidential internal notes/reason
    assert client.get(f"/api/applications/{app_id}?track_view=true", headers=ctx["rec_headers"]).status_code == 200
    assert (
        client.patch(
            f"/api/applications/{app_id}/status",
            headers=ctx["rec_headers"],
            json={"status": "rejected", "notes": "CONFIDENTIAL_HR_NOTE: compensate expectation mismatch"},
        ).status_code
        == 200
    )
    assert (
        client.patch(
            f"/api/applications/{app_id}/status",
            headers=ctx["owner_headers"],
            json={
                "status": "shortlisted",
                "confirmReversal": True,
                "reason": "CONFIDENTIAL_REVERSAL_REASON: VP approved exception",
                "notes": "CONFIDENTIAL_PANEL_NOTE: move to shortlist",
            },
        ).status_code
        == 200
    )

    # Cross-org HR gets 403, missing app gets 404
    assert client.get(f"/api/applications/{app_id}/timeline", headers=ctx["other_headers"]).status_code == 403
    assert client.get(f"/api/applications/{uuid.uuid4()}/timeline", headers=ctx["rec_headers"]).status_code == 404

    # Recruiter timeline has all events in ascending order with actor + audit details
    rec_tl = client.get(f"/api/applications/{app_id}/timeline?limit=2&offset=0", headers=ctx["rec_headers"])
    assert rec_tl.status_code == 200, rec_tl.text
    p1 = rec_tl.json()["data"]
    assert p1["pagination"]["total"] == 4
    assert p1["pagination"]["has_more"] is True
    assert len(p1["events"]) == 2
    assert [e["action"] for e in p1["events"]] == ["application_submitted", "application_viewed"]

    rec_tl_2 = client.get(f"/api/applications/{app_id}/timeline?limit=2&offset=2", headers=ctx["rec_headers"])
    assert rec_tl_2.status_code == 200
    p2 = rec_tl_2.json()["data"]
    assert p2["pagination"]["has_more"] is False
    assert [e["action"] for e in p2["events"]] == ["application_status_updated", "application_decision_reversed"]
    assert p2["events"][1]["actor"]["id"] == str(ctx["owner"].id)
    assert "CONFIDENTIAL_REVERSAL_REASON" in p2["events"][1]["metadata"]["reason"]

    # Candidate timeline includes lifecycle events but strictly redacts confidential HR notes, reversal reasons, and internal HR names
    cand_tl = client.get(f"/api/applications/{app_id}/timeline", headers=ctx["cand_headers"])
    assert cand_tl.status_code == 200
    cand_payload = cand_tl.json()["data"]
    raw_text = str(cand_payload)
    assert "CONFIDENTIAL_HR_NOTE" not in raw_text
    assert "CONFIDENTIAL_REVERSAL_REASON" not in raw_text
    assert "CONFIDENTIAL_PANEL_NOTE" not in raw_text
    assert ctx["owner"].full_name not in raw_text
    assert ctx["recruiter"].full_name not in raw_text
    assert cand_payload["events"][1]["actor"]["role"] == "hiring_team"

    # Never fabricate fake events for an application with zero audit logs
    bare_app = Application(job_id=ctx["job"].id, candidate_id=ctx["owner"].id, status="applied")
    db.add(bare_app)
    db.commit()
    empty_tl = client.get(f"/api/applications/{bare_app.id}/timeline", headers=ctx["rec_headers"])
    assert empty_tl.status_code == 200
    assert empty_tl.json()["data"]["events"] == []
    assert empty_tl.json()["data"]["pagination"]["total"] == 0


def test_alembic_0018_upgrade_downgrade_preserves_rows(tmp_path):
    db_file = tmp_path / "test_mig_0018.db"
    backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    env = dict(os.environ)
    env["DATABASE_URL"] = f"sqlite:///{db_file.as_posix()}"
    env["APP_ENV"] = "development"

    up_17 = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "b8c9d0e1f2a3"],
        cwd=backend_dir,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert up_17.returncode == 0, up_17.stderr + up_17.stdout

    eng = create_engine(env["DATABASE_URL"])
    existing_log_id = str(uuid.uuid4())
    with eng.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO audit_logs (id, action, entity_type, entity_id, details, created_at, updated_at) "
                "VALUES (:id, 'application_submitted', 'application', 'app-1', '{}', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
            ),
            {"id": existing_log_id},
        )

    up_head = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=backend_dir,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert up_head.returncode == 0, up_head.stderr + up_head.stdout

    idx_names = {idx["name"] for idx in inspect(eng).get_indexes("audit_logs")}
    assert "ix_audit_entity_created_at" in idx_names
    assert "ix_audit_action_entity" in idx_names

    with eng.begin() as conn:
        cnt = conn.execute(text("SELECT COUNT(*) FROM audit_logs WHERE id = :id"), {"id": existing_log_id}).scalar()
        assert cnt == 1

    down_17 = subprocess.run(
        [sys.executable, "-m", "alembic", "downgrade", "b8c9d0e1f2a3"],
        cwd=backend_dir,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert down_17.returncode == 0, down_17.stderr + down_17.stdout
    idx_after = {idx["name"] for idx in inspect(eng).get_indexes("audit_logs")}
    assert "ix_audit_entity_created_at" not in idx_after
    assert "ix_audit_action_entity" not in idx_after
    eng.dispose()


def _create_pg_sessionmaker():
    pg_url = require_safe_test_postgres_url("PostgreSQL lifecycle concurrency test requires HIRINGWALA_TEST_POSTGRES_URL.")
    engine = create_engine(pg_url, pool_pre_ping=True)
    with engine.begin() as conn:
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
    Base.metadata.create_all(bind=engine)
    return engine, sessionmaker(autocommit=False, autoflush=False, bind=engine)


def test_postgres_concurrent_duplicate_submit_and_withdrawal_race():
    pg_engine, PgSession = _create_pg_sessionmaker()
    reset_rate_limits()

    def _override_pg_db():
        s = PgSession()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = _override_pg_db

    s = PgSession()
    org = Organization(name="PG Race Org", slug=f"pg-race-{uuid.uuid4().hex[:8]}")
    hr = User(email=f"hr_pg_{uuid.uuid4().hex[:6]}@pg.test", full_name="PG HR", role="hr", password_hash=hash_password("StrongPass@2026!"), is_verified=True, is_active=True)
    cand = User(email=f"cand_pg_{uuid.uuid4().hex[:6]}@pg.test", full_name="PG Cand", role="candidate", password_hash=hash_password("StrongPass@2026!"), is_verified=True, is_active=True)
    s.add_all([org, hr, cand])
    s.flush()
    s.add(OrganizationMembership(organization_id=org.id, user_id=hr.id, role="owner"))
    job1 = Job(organization_id=org.id, created_by_user_id=hr.id, title="PG Race Role 1", raw_description="Desc", status="Active")
    job2 = Job(organization_id=org.id, created_by_user_id=hr.id, title="PG Race Role 2", raw_description="Desc", status="Active")
    s.add_all([job1, job2])
    s.commit()

    cand_tok = create_access_token(user_id=cand.id, role="candidate", email=cand.email)
    hr_tok = create_access_token(user_id=hr.id, role="hr", email=hr.email, organization_id=org.id)
    cand_hdr = {"Authorization": f"Bearer {cand_tok}"}
    hr_hdr = {"Authorization": f"Bearer {hr_tok}", "X-Organization-Id": str(org.id)}

    try:
        setup_client = TestClient(app)
        onboard_candidate(setup_client, cand_tok)

        # 1. Concurrent duplicate POST /api/applications on job1
        barrier = threading.Barrier(2)
        results: list[tuple[int, str]] = []
        lock = threading.Lock()

        def _submit_worker():
            c = TestClient(app)
            barrier.wait(timeout=5)
            r = c.post("/api/applications", headers=cand_hdr, json={"jobId": str(job1.id)})
            with lock:
                results.append((r.status_code, r.text))

        t1 = threading.Thread(target=_submit_worker)
        t2 = threading.Thread(target=_submit_worker)
        t1.start()
        t2.start()
        t1.join(timeout=15)
        t2.join(timeout=15)

        statuses = sorted(code for code, _ in results)
        assert statuses == [201, 409], f"Expected [201, 409], got {results}"

        check_s = PgSession()
        try:
            cnt = check_s.query(Application).filter(Application.job_id == job1.id, Application.candidate_id == cand.id).count()
            assert cnt == 1
        finally:
            check_s.close()

        # 2. Concurrent withdrawal vs recruiter shortlist on job2 under FOR UPDATE locking
        app2_res = setup_client.post("/api/applications", headers=cand_hdr, json={"jobId": str(job2.id)})
        assert app2_res.status_code == 201
        app2_id = app2_res.json()["data"]["id"]

        barrier2 = threading.Barrier(2)
        race_results: dict[str, int] = {}

        def _withdraw_worker():
            c = TestClient(app)
            barrier2.wait(timeout=5)
            r = c.delete(f"/api/applications/{app2_id}", headers=cand_hdr)
            with lock:
                race_results["withdraw"] = r.status_code

        def _shortlist_worker():
            c = TestClient(app)
            barrier2.wait(timeout=5)
            r = c.patch(f"/api/applications/{app2_id}/status", headers=hr_hdr, json={"status": "shortlisted"})
            with lock:
                race_results["shortlist"] = r.status_code

        tw = threading.Thread(target=_withdraw_worker)
        ts = threading.Thread(target=_shortlist_worker)
        tw.start()
        ts.start()
        tw.join(timeout=15)
        ts.join(timeout=15)

        # Either shortlist won first (200) and withdraw still succeeded on non-terminal shortlist (200 -> withdrawn),
        # OR withdraw won first (200 -> withdrawn) and shortlist failed with 409! Never silent corruption.
        assert race_results["withdraw"] == 200
        assert race_results["shortlist"] in (200, 409)
        final_s = PgSession()
        try:
            final_app = final_s.query(Application).filter(Application.id == uuid.UUID(app2_id)).first()
            assert final_app is not None
            assert final_app.status == "withdrawn"
        finally:
            final_s.close()

        # 3. Concurrent duplicate withdrawals on job3: strictly one 200 and one 409
        job3 = Job(organization_id=org.id, created_by_user_id=hr.id, title="PG Race Role 3", raw_description="Desc", status="Active")
        s_extra = PgSession()
        try:
            s_extra.add(job3)
            s_extra.commit()
            s_extra.refresh(job3)
        finally:
            s_extra.close()

        app3_res = setup_client.post("/api/applications", headers=cand_hdr, json={"jobId": str(job3.id)})
        assert app3_res.status_code == 201
        app3_id = app3_res.json()["data"]["id"]

        b_dup_w = threading.Barrier(2)
        dup_w_codes: list[int] = []

        def _dup_withdraw_worker():
            c = TestClient(app)
            b_dup_w.wait(timeout=5)
            r = c.delete(f"/api/applications/{app3_id}", headers=cand_hdr)
            with lock:
                dup_w_codes.append(r.status_code)

        dw1 = threading.Thread(target=_dup_withdraw_worker)
        dw2 = threading.Thread(target=_dup_withdraw_worker)
        dw1.start()
        dw2.start()
        dw1.join(timeout=15)
        dw2.join(timeout=15)
        assert sorted(dup_w_codes) == [200, 409], f"Expected [200, 409], got {dup_w_codes}"

        # 4. Concurrent recruiter status updates + SELECT ... FOR UPDATE blocking proof + timeline check
        job4 = Job(organization_id=org.id, created_by_user_id=hr.id, title="PG Race Role 4", raw_description="Desc", status="Active")
        s_extra2 = PgSession()
        try:
            s_extra2.add(job4)
            s_extra2.commit()
            s_extra2.refresh(job4)
        finally:
            s_extra2.close()

        app4_res = setup_client.post("/api/applications", headers=cand_hdr, json={"jobId": str(job4.id)})
        assert app4_res.status_code == 201
        app4_id = app4_res.json()["data"]["id"]

        # Hold FOR UPDATE OF applications in Session A and prove Session B blocks until commit
        lock_sess = PgSession()
        locked_row = (
            lock_sess.query(Application)
            .filter(Application.id == uuid.UUID(app4_id))
            .with_for_update()
            .first()
        )
        assert locked_row is not None
        status_attempt_done = threading.Event()
        status_attempt_result: dict[str, int] = {}

        def _blocked_status_update():
            c = TestClient(app)
            r = c.patch(
                f"/api/applications/{app4_id}/status",
                headers=hr_hdr,
                json={"status": "shortlisted"},
            )
            status_attempt_result["code"] = r.status_code
            status_attempt_done.set()

        t_blocked = threading.Thread(target=_blocked_status_update)
        t_blocked.start()
        assert not status_attempt_done.wait(timeout=0.4), "Recruiter update did not block behind FOR UPDATE lock"
        locked_row.status = "rejected"
        lock_sess.commit()
        lock_sess.close()

        assert status_attempt_done.wait(timeout=10)
        # Since lock holder committed 'rejected', blocked update sees 'rejected' and fails with 409
        assert status_attempt_result["code"] == 409

        # Timeline query returns chronological persisted history on PostgreSQL
        tl_res = setup_client.get(f"/api/applications/{app4_id}/timeline", headers=hr_hdr)
        assert tl_res.status_code == 200
        assert len(tl_res.json()["data"]["events"]) >= 1

        # Transaction rollback verification: failed DB error leaves no partial application/audit row
        fail_s = PgSession()
        before_apps = fail_s.query(Application).filter(Application.candidate_id == cand.id).count()
        try:
            fail_s.add(Application(job_id=uuid.uuid4(), candidate_id=cand.id, status="applied"))
            with pytest.raises(IntegrityError):
                fail_s.commit()
            fail_s.rollback()
            after_apps = fail_s.query(Application).filter(Application.candidate_id == cand.id).count()
            assert after_apps == before_apps
        finally:
            fail_s.close()
    finally:
        app.dependency_overrides.clear()
        cleanup = PgSession()
        try:
            cleanup.execute(text("DELETE FROM audit_logs WHERE user_id IN (:c, :h)"), {"c": cand.id, "h": hr.id})
            cleanup.execute(text("DELETE FROM applications WHERE candidate_id = :c"), {"c": cand.id})
            cleanup.execute(text("DELETE FROM resumes WHERE candidate_id = :c"), {"c": cand.id})
            cleanup.execute(text("DELETE FROM candidate_profiles WHERE user_id = :c"), {"c": cand.id})
            cleanup.execute(text("DELETE FROM jobs WHERE organization_id = :o"), {"o": org.id})
            cleanup.execute(text("DELETE FROM organization_memberships WHERE organization_id = :o"), {"o": org.id})
            cleanup.execute(text("DELETE FROM organizations WHERE id = :o"), {"o": org.id})
            cleanup.execute(text("DELETE FROM users WHERE id IN (:c, :h)"), {"c": cand.id, "h": hr.id})
            cleanup.commit()
        finally:
            cleanup.close()
        s.close()
        pg_engine.dispose()


def test_alembic_0018_postgres_upgrade_downgrade_and_indexes():
    pg_url = require_safe_test_postgres_url("PostgreSQL Alembic 0018 test requires HIRINGWALA_TEST_POSTGRES_URL.")
    parts = urlsplit(pg_url)
    mig_db_name = f"hiringwala_test_mig_{uuid.uuid4().hex[:8]}"
    admin_url = urlunsplit((parts.scheme, parts.netloc, "/postgres", parts.query, parts.fragment))
    mig_url = urlunsplit((parts.scheme, parts.netloc, f"/{mig_db_name}", parts.query, parts.fragment))

    admin_engine = create_engine(admin_url, isolation_level="AUTOCOMMIT", pool_pre_ping=True)
    with admin_engine.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{mig_db_name}"'))

    mig_engine = None
    try:
        mig_engine = create_engine(mig_url, pool_pre_ping=True)
        with mig_engine.begin() as conn:
            conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))

        backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
        env = dict(os.environ)
        env["DATABASE_URL"] = mig_url
        env["APP_ENV"] = "development"

        up17 = subprocess.run(
            [sys.executable, "-m", "alembic", "upgrade", "b8c9d0e1f2a3"],
            cwd=backend_dir,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert up17.returncode == 0, up17.stderr + up17.stdout

        log_id = uuid.uuid4()
        with mig_engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO audit_logs (id, action, entity_type, entity_id, details, created_at, updated_at) "
                    "VALUES (:id, 'application_submitted', 'application', 'pg-app-1', '{}', NOW(), NOW())"
                ),
                {"id": log_id},
            )

        up18 = subprocess.run(
            [sys.executable, "-m", "alembic", "upgrade", "head"],
            cwd=backend_dir,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert up18.returncode == 0, up18.stderr + up18.stdout

        idx_after_up = {idx["name"] for idx in inspect(mig_engine).get_indexes("audit_logs")}
        assert "ix_audit_entity_created_at" in idx_after_up
        assert "ix_audit_action_entity" in idx_after_up

        with mig_engine.begin() as conn:
            assert conn.execute(text("SELECT COUNT(*) FROM audit_logs WHERE id = :id"), {"id": log_id}).scalar() == 1

        down17 = subprocess.run(
            [sys.executable, "-m", "alembic", "downgrade", "b8c9d0e1f2a3"],
            cwd=backend_dir,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert down17.returncode == 0, down17.stderr + down17.stdout

        idx_after_down = {idx["name"] for idx in inspect(mig_engine).get_indexes("audit_logs")}
        assert "ix_audit_entity_created_at" not in idx_after_down
        assert "ix_audit_action_entity" not in idx_after_down

        reup = subprocess.run(
            [sys.executable, "-m", "alembic", "upgrade", "head"],
            cwd=backend_dir,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert reup.returncode == 0, reup.stderr + reup.stdout
        idx_final = {idx["name"] for idx in inspect(mig_engine).get_indexes("audit_logs")}
        assert "ix_audit_entity_created_at" in idx_final
        assert "ix_audit_action_entity" in idx_final
    finally:
        if mig_engine is not None:
            mig_engine.dispose()
        with admin_engine.connect() as conn:
            conn.execute(
                text(
                    "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                    "WHERE datname = :db AND pid <> pg_backend_pid()"
                ),
                {"db": mig_db_name},
            )
            conn.execute(text(f'DROP DATABASE IF EXISTS "{mig_db_name}"'))
        admin_engine.dispose()

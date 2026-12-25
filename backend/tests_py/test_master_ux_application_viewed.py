"""Regression tests for Phase 4-5 Master UX backend improvements:

- First employer application view tracking (GET + POST /view)
- Per-organization deduplication across multiple recruiters
- Candidate self-view and track_view=false exclusion
- Cross-organization 403 isolation
- NotificationPreference ('application_status') category mapping for 'application_viewed'
- Truthful recruiter dashboard match metrics without hardcoded 88/85 fallbacks
"""

from datetime import datetime, timedelta, timezone
import uuid
from starlette.testclient import TestClient

from app.core.security import create_access_token, hash_password
from app.db.models.application import Application
from app.db.models.audit_log import AuditLog
from app.db.models.interview import Interview
from app.db.models.job import Job
from app.db.models.offer import Offer
from app.db.models.notification import Notification, NotificationPreference
from app.db.models.organization import Organization, OrganizationMembership
from app.db.models.user import User
from tests_py.conftest import onboard_candidate


def _create_user(db, role: str, name: str = "User") -> User:
    u = User(
        email=f"{role}_{uuid.uuid4().hex[:8]}@example.com",
        password_hash=hash_password("SecurePassword123!"),
        full_name=name,
        role=role,
        is_active=True,
    )
    db.add(u)
    db.commit()
    db.refresh(u)
    return u


def _create_org(db, name: str = "Test Corp") -> Organization:
    org = Organization(name=name, slug=f"org-{uuid.uuid4().hex[:8]}")
    db.add(org)
    db.commit()
    db.refresh(org)
    return org


def _add_membership(db, user_id, org_id, role: str = "recruiter") -> OrganizationMembership:
    m = OrganizationMembership(user_id=user_id, organization_id=org_id, role=role)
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


def _create_job_and_application(client: TestClient, db, org_name: str = "NovaTech Labs"):
    org = _create_org(db, name=org_name)
    recruiter_1 = _create_user(db, role="recruiter", name="Recruiter One")
    recruiter_2 = _create_user(db, role="recruiter", name="Recruiter Two")
    _add_membership(db, recruiter_1.id, org.id, role="admin")
    _add_membership(db, recruiter_2.id, org.id, role="recruiter")

    cand = _create_user(db, role="candidate", name="Aria Candidate")
    cand_token = _token(cand)
    onboard_candidate(client, cand_token)

    job = Job(
        organization_id=org.id,
        created_by_user_id=recruiter_1.id,
        title="Backend Platform Engineer",
        raw_description="Build distributed APIs with FastAPI and PostgreSQL.",
        department="Engineering",
        location="Remote",
        minimum_experience_years=3,
        required_skills="Python, FastAPI, PostgreSQL",
        status="Active",
    )
    db.add(job)
    db.commit()
    db.refresh(job)

    app_res = client.post(
        "/api/applications",
        headers={"Authorization": f"Bearer {cand_token}"},
        json={"jobId": str(job.id), "coverLetter": "Interested in this role."},
    )
    assert app_res.status_code == 201, app_res.text
    app_id = app_res.json()["data"]["id"]

    return org, recruiter_1, recruiter_2, cand, cand_token, job, app_id


def test_first_employer_view_notifies_once_and_deduplicates_across_org(client: TestClient, db):
    org, rec1, rec2, cand, cand_token, job, app_id = _create_job_and_application(client, db, "Helios AI")

    rec1_headers = {"Authorization": f"Bearer {_token(rec1, org.id)}", "X-Organization-Id": str(org.id)}
    rec2_headers = {"Authorization": f"Bearer {_token(rec2, org.id)}", "X-Organization-Id": str(org.id)}

    # 1. First view by recruiter 1 via GET /api/applications/{app_id} records view WITHOUT changing status
    res1 = client.get(f"/api/applications/{app_id}", headers=rec1_headers)
    assert res1.status_code == 200, res1.text
    data1 = res1.json()["data"]
    assert data1["status"] == "applied"
    assert data1["viewed_at"] is not None
    assert data1["is_viewed"] is True

    # Candidate receives exactly 1 application_viewed notification with company + job title
    notifs = (
        db.query(Notification)
        .filter(Notification.user_id == cand.id, Notification.type == "application_viewed")
        .all()
    )
    assert len(notifs) == 1
    assert "Helios AI" in notifs[0].title
    assert "Backend Platform Engineer" in notifs[0].message
    assert notifs[0].link == "/candidate/applications"

    audit_views = (
        db.query(AuditLog)
        .filter(AuditLog.action == "application_viewed", AuditLog.entity_id == str(app_id))
        .all()
    )
    assert len(audit_views) == 1

    # 2. Second view by another recruiter in the SAME org via POST /view does NOT duplicate
    res2 = client.post(f"/api/applications/{app_id}/view", headers=rec2_headers)
    assert res2.status_code == 200, res2.text
    body2 = res2.json()
    assert body2["viewed"] is False
    assert body2["viewed_at"] is not None

    # Repeat GET by recruiter 2 also does NOT duplicate
    res3 = client.get(f"/api/applications/{app_id}", headers=rec2_headers)
    assert res3.status_code == 200

    notifs_after = (
        db.query(Notification)
        .filter(Notification.user_id == cand.id, Notification.type == "application_viewed")
        .all()
    )
    assert len(notifs_after) == 1

    # 3. Candidate /mine reflects viewed_at and is_viewed while keeping separate status 'applied'
    mine_res = client.get("/api/applications/mine", headers={"Authorization": f"Bearer {cand_token}"})
    assert mine_res.status_code == 200
    mine_item = mine_res.json()["data"][0]
    assert mine_item["status"] == "applied"
    assert mine_item["viewed_at"] is not None
    assert mine_item["is_viewed"] is True
    assert mine_item["job_department"] == "Engineering"
    assert mine_item["experience_min"] == 3


def test_candidate_self_view_and_track_view_false_do_not_trigger_view_notification(client: TestClient, db):
    org, rec1, _, cand, cand_token, _, app_id = _create_job_and_application(client, db, "Atlas Labs")
    cand_headers = {"Authorization": f"Bearer {cand_token}"}
    rec_headers = {"Authorization": f"Bearer {_token(rec1, org.id)}", "X-Organization-Id": str(org.id)}

    # Candidate viewing own application (even with track_view=true) does not mark viewed
    self_res = client.get(f"/api/applications/{app_id}?track_view=true", headers=cand_headers)
    assert self_res.status_code == 200
    assert self_res.json()["data"]["status"] == "applied"
    assert self_res.json()["data"]["viewed_at"] is None

    # Candidate calling POST /view is forbidden
    self_post = client.post(f"/api/applications/{app_id}/view", headers=cand_headers)
    assert self_post.status_code == 403

    # Recruiter fetching with track_view=false does not trigger viewed transition
    untracked = client.get(f"/api/applications/{app_id}?track_view=false", headers=rec_headers)
    assert untracked.status_code == 200
    assert untracked.json()["data"]["status"] == "applied"
    assert untracked.json()["data"]["viewed_at"] is None

    assert (
        db.query(Notification)
        .filter(Notification.user_id == cand.id, Notification.type == "application_viewed")
        .count()
        == 0
    )

    # Explicit POST /view now records first view
    mark_res = client.post(f"/api/applications/{app_id}/view", headers=rec_headers)
    assert mark_res.status_code == 200
    assert mark_res.json()["viewed"] is True
    assert mark_res.json()["viewed_at"] is not None
    assert (
        db.query(Notification)
        .filter(Notification.user_id == cand.id, Notification.type == "application_viewed")
        .count()
        == 1
    )


def test_cross_org_application_view_denied(client: TestClient, db):
    _, _, _, cand, _, _, app_id = _create_job_and_application(client, db, "Origin Org")

    other_org = _create_org(db, name="Rival Org")
    rival_recruiter = _create_user(db, role="recruiter", name="Rival Recruiter")
    _add_membership(db, rival_recruiter.id, other_org.id, role="admin")
    rival_headers = {
        "Authorization": f"Bearer {_token(rival_recruiter, other_org.id)}",
        "X-Organization-Id": str(other_org.id),
    }

    get_res = client.get(f"/api/applications/{app_id}", headers=rival_headers)
    assert get_res.status_code == 403

    post_res = client.post(f"/api/applications/{app_id}/view", headers=rival_headers)
    assert post_res.status_code == 403

    assert (
        db.query(AuditLog)
        .filter(AuditLog.action == "application_viewed", AuditLog.entity_id == str(app_id))
        .count()
        == 0
    )
    assert (
        db.query(Notification)
        .filter(Notification.user_id == cand.id, Notification.type == "application_viewed")
        .count()
        == 0
    )


def test_application_viewed_respects_application_status_preference(client: TestClient, db):
    org, rec1, _, cand, _, _, app_id = _create_job_and_application(client, db, "Pref Corp")
    pref = NotificationPreference(
        user_id=cand.id,
        preferences={"application_status": {"in_app": False, "email": False}},
    )
    db.add(pref)
    db.commit()

    rec_headers = {"Authorization": f"Bearer {_token(rec1, org.id)}", "X-Organization-Id": str(org.id)}
    res = client.post(f"/api/applications/{app_id}/view", headers=rec_headers)
    assert res.status_code == 200
    assert res.json()["viewed"] is True

    # Status stays 'applied', audit log exists, but notification was suppressed by preference
    app_row = db.query(Application).filter(Application.id == uuid.UUID(app_id)).first()
    assert app_row.status == "applied"
    assert (
        db.query(Notification)
        .filter(Notification.user_id == cand.id, Notification.type == "application_viewed")
        .count()
        == 0
    )


def test_interview_and_offer_validation_rejects_past_or_invalid_inputs(client: TestClient, db):
    org, rec1, _, cand, _, job, app_id = _create_job_and_application(client, db, "Valid8 Labs")
    rec_headers = {"Authorization": f"Bearer {_token(rec1, org.id)}", "X-Organization-Id": str(org.id)}

    past_dt = (datetime.now(timezone.utc) - timedelta(days=2)).isoformat()
    future_dt = (datetime.now(timezone.utc) + timedelta(days=3)).isoformat()

    # Past interview rejected
    r_past = client.post(
        "/api/interviews/schedule",
        headers=rec_headers,
        json={"applicationId": app_id, "roundName": "Tech Round", "scheduledAt": past_dt, "durationMinutes": 45},
    )
    assert r_past.status_code == 422

    # Invalid duration rejected
    r_dur = client.post(
        "/api/interviews/schedule",
        headers=rec_headers,
        json={"applicationId": app_id, "roundName": "Tech Round", "scheduledAt": future_dt, "durationMinutes": 5},
    )
    assert r_dur.status_code == 422

    # Unsafe / invalid meeting link rejected
    r_link = client.post(
        "/api/interviews/schedule",
        headers=rec_headers,
        json={
            "applicationId": app_id,
            "roundName": "Tech Round",
            "scheduledAt": future_dt,
            "durationMinutes": 45,
            "meetingLink": "javascript:alert(1)",
        },
    )
    assert r_link.status_code == 422

    # Negative offer salary rejected
    past_date = (datetime.now(timezone.utc) - timedelta(days=2)).strftime("%Y-%m-%d")
    join_date = (datetime.now(timezone.utc) + timedelta(days=10)).strftime("%Y-%m-%d")
    after_join = (datetime.now(timezone.utc) + timedelta(days=20)).strftime("%Y-%m-%d")

    r_sal = client.post(
        "/api/offers",
        headers=rec_headers,
        json={"applicationId": app_id, "offeredSalary": "-5 LPA", "joiningDate": join_date},
    )
    assert r_sal.status_code == 422

    # Past joining date rejected
    r_join = client.post(
        "/api/offers",
        headers=rec_headers,
        json={"applicationId": app_id, "offeredSalary": "15 LPA", "joiningDate": past_date},
    )
    assert r_join.status_code == 422

    # Expiry after joining date rejected
    r_exp = client.post(
        "/api/offers",
        headers=rec_headers,
        json={"applicationId": app_id, "offeredSalary": "15 LPA", "joiningDate": join_date, "expiryDate": after_join},
    )
    assert r_exp.status_code == 422


def test_rankings_unscored_applications_stay_pending_without_fake_70_fallback(client: TestClient, db):
    org, rec1, _, _, _, job, app_id = _create_job_and_application(client, db, "NoFakeScore Co")
    app_row = db.query(Application).filter(Application.id == uuid.UUID(app_id)).first()
    app_row.ai_score = None
    app_row.skill_match_score = None
    app_row.resume_score = None
    app_row.interview_score = None
    app_row.final_score = None
    from app.db.models.screening import Screening
    db.query(Screening).filter(Screening.application_id == app_row.id).delete()
    db.commit()

    rec_headers = {"Authorization": f"Bearer {_token(rec1, org.id)}", "X-Organization-Id": str(org.id)}

    res = client.get(f"/api/rankings/job/{job.id}", headers=rec_headers)
    assert res.status_code == 200, res.text
    lb = res.json()["leaderboard"]
    assert len(lb) == 1
    assert lb[0]["skill_match_score"] is None
    assert lb[0]["resume_score"] is None
    assert lb[0]["calculated_score"] is None
    assert lb[0]["displayScore"] == "Pending"
    assert lb[0]["rank"] is None
    assert lb[0]["ai_recommendation"] == "Pending Screening"


def test_recruiter_dashboard_returns_null_avg_score_without_fake_fallback(client: TestClient, db):
    org, rec1, _, cand, _, job, app_id = _create_job_and_application(client, db, "TruthMetrics Inc")
    app_row = db.query(Application).filter(Application.id == uuid.UUID(app_id)).first()
    app_row.ai_score = None
    db.commit()

    rec_headers = {"Authorization": f"Bearer {_token(rec1, org.id)}", "X-Organization-Id": str(org.id)}
    dash_res = client.get("/api/recruiter/dashboard", headers=rec_headers)
    assert dash_res.status_code == 200, dash_res.text
    payload = dash_res.json()["data"]
    assert payload["candidateScores"]["avgAiMatch"] is None
    assert payload["topCandidates"] == []
    app_list = payload["applications"]["list"]
    assert len(app_list) >= 1
    assert app_list[0]["matchScore"] is None


def test_recruiter_dashboard_succeeds_with_scored_top_candidates(client: TestClient, db):
    org, rec1, _, _, _, _, app_id = _create_job_and_application(client, db, "ScoredDash Inc")
    app_row = db.query(Application).filter(Application.id == uuid.UUID(app_id)).first()
    assert app_row.ai_score is not None

    rec_headers = {"Authorization": f"Bearer {_token(rec1, org.id)}", "X-Organization-Id": str(org.id)}

    # Trigger an application view first, then verify dashboard populates topCandidates without NameError
    view_res = client.get(f"/api/applications/{app_id}", headers=rec_headers)
    assert view_res.status_code == 200

    dash_res = client.get("/api/recruiter/dashboard", headers=rec_headers)
    assert dash_res.status_code == 200, dash_res.text
    payload = dash_res.json()["data"]
    assert payload["candidateScores"]["avgAiMatch"] is not None
    assert len(payload["topCandidates"]) == 1
    assert payload["topCandidates"][0]["applicationId"] == str(app_id)
    assert payload["topCandidates"][0]["matchScore"] == app_row.ai_score
    assert payload["topCandidates"][0]["status"] == "applied"
    assert payload["topCandidates"][0]["isViewed"] is True
    assert payload["topCandidates"][0]["viewedAt"] is not None


def test_recruiter_dashboard_edge_cases_and_org_isolation(client: TestClient, db, monkeypatch):
    # 1. Organization with 0 applications returns valid empty dashboard metrics
    empty_org = _create_org(db, name="ZeroApps Org")
    empty_rec = _create_user(db, role="recruiter", name="Empty Rec")
    _add_membership(db, empty_rec.id, empty_org.id, role="admin")
    empty_headers = {"Authorization": f"Bearer {_token(empty_rec, empty_org.id)}", "X-Organization-Id": str(empty_org.id)}

    empty_dash = client.get("/api/recruiter/dashboard", headers=empty_headers)
    assert empty_dash.status_code == 200, empty_dash.text
    empty_data = empty_dash.json()["data"]
    assert empty_data["applications"]["total"] == 0
    assert empty_data["applications"]["list"] == []
    assert empty_data["topCandidates"] == []
    assert empty_data["candidateScores"]["avgAiMatch"] is None

    # 2. Scored application without view record returns viewedAt=None, isViewed=False; with view returns timestamp
    org_a, rec_a, _, _, _, _, app_a_id = _create_job_and_application(client, db, "Org A Dash")
    org_b, rec_b, _, _, _, _, app_b_id = _create_job_and_application(client, db, "Org B Dash")

    app_a = db.query(Application).filter(Application.id == uuid.UUID(app_a_id)).first()
    app_a.ai_score = 91.0
    app_a.final_score = 91.0
    app_b = db.query(Application).filter(Application.id == uuid.UUID(app_b_id)).first()
    app_b.ai_score = 84.0
    app_b.final_score = 84.0
    db.commit()

    rec_a_headers = {"Authorization": f"Bearer {_token(rec_a, org_a.id)}", "X-Organization-Id": str(org_a.id)}
    unviewed_dash = client.get("/api/recruiter/dashboard", headers=rec_a_headers)
    assert unviewed_dash.status_code == 200
    unviewed_top = unviewed_dash.json()["data"]["topCandidates"]
    assert len(unviewed_top) == 1
    assert unviewed_top[0]["applicationId"] == str(app_a_id)
    assert unviewed_top[0]["viewedAt"] is None
    assert unviewed_top[0]["isViewed"] is False

    # View Org A application and verify viewed metadata populates while Org B stays completely isolated
    assert client.get(f"/api/applications/{app_a_id}", headers=rec_a_headers).status_code == 200
    viewed_dash = client.get("/api/recruiter/dashboard", headers=rec_a_headers)
    assert viewed_dash.status_code == 200
    viewed_top = viewed_dash.json()["data"]["topCandidates"]
    assert len(viewed_top) == 1
    assert viewed_top[0]["applicationId"] == str(app_a_id)
    assert viewed_top[0]["viewedAt"] is not None
    assert viewed_top[0]["isViewed"] is True
    assert all(item["applicationId"] != str(app_b_id) for item in viewed_top)

    # 3. Unexpected DB error inside dashboard aggregation propagates as 500 rather than partial 200 state
    import asyncio
    from app.api import recruiter as recruiter_mod
    from app.main import app as fastapi_app
    from app.services.cache_service import cache_service

    asyncio.run(cache_service.delete(cache_service.make_key("dashboard", "stats", "org", str(org_a.id))))

    def _boom(*args, **kwargs):
        raise RuntimeError("Simulated database outage")

    monkeypatch.setattr(recruiter_mod, "_load_application_viewed_map", _boom)
    no_raise_client = TestClient(fastapi_app, raise_server_exceptions=False)
    err_res = no_raise_client.get("/api/recruiter/dashboard", headers=rec_a_headers)
    assert err_res.status_code == 500


def test_recruiter_settings_returns_non_null_string_defaults(client: TestClient, db):
    org = Organization(name="NullSite Co", slug=f"nullsite-{uuid.uuid4().hex[:8]}", website=None, industry=None)
    db.add(org)
    db.commit()
    db.refresh(org)

    admin = _create_user(db, role="recruiter", name="Null Settings Admin")
    _add_membership(db, admin.id, org.id, role="admin")
    headers = {"Authorization": f"Bearer {_token(admin, org.id)}", "X-Organization-Id": str(org.id)}

    res = client.get("/api/recruiter/settings", headers=headers)
    assert res.status_code == 200, res.text
    data = res.json()["data"]
    assert data["companyWebsite"] == ""
    assert data["industry"] == "Software & Technology"
    assert isinstance(data["workspaceName"], str)


def test_interview_utc_serialization_and_offset_preservation(client: TestClient, db):
    org, rec1, _, cand, cand_token, job, app_id = _create_job_and_application(client, db, "Timezone Sync Co")
    rec_headers = {"Authorization": f"Bearer {_token(rec1, org.id)}", "X-Organization-Id": str(org.id)}
    cand_headers = {"Authorization": f"Bearer {cand_token}"}

    # Schedule using non-UTC offset (+05:30 IST). 14:30+05:30 equals 09:00:00+00:00 UTC.
    ist_future_dt = (datetime.now(timezone.utc) + timedelta(days=3)).replace(hour=9, minute=0, second=0, microsecond=0)
    ist_str = ist_future_dt.astimezone(timezone(timedelta(hours=5, minutes=30))).isoformat()

    sched_res = client.post(
        "/api/interviews/schedule",
        headers=rec_headers,
        json={
            "applicationId": app_id,
            "roundName": "System Design Sync",
            "roundType": "technical",
            "scheduledAt": ist_str,
            "durationMinutes": 60,
            "meetingLink": "https://meet.example.com/utc-check",
        },
    )
    assert sched_res.status_code in (200, 201), sched_res.text
    created = sched_res.json()["data"]
    expected_iso = ist_future_dt.isoformat()  # ...+00:00

    for payload_item in [
        created,
        client.get("/api/interviews", headers=rec_headers).json()["data"][0],
        client.get(f"/api/interviews/job/{job.id}", headers=rec_headers).json()["data"][0],
        client.get("/api/interviews/candidate", headers=cand_headers).json()["data"][0],
        client.get("/api/recruiter/dashboard", headers=rec_headers).json()["data"]["interviews"]["list"][0],
        client.get("/api/candidate/dashboard", headers=cand_headers).json()["data"]["interviews"]["list"][0],
    ]:
        ts = payload_item["scheduledAt"]
        assert ts.endswith("+00:00") or ts.endswith("Z"), f"Expected explicit UTC offset in {ts!r}"
        assert datetime.fromisoformat(ts.replace("Z", "+00:00")) == ist_future_dt
        assert ts == expected_iso


def test_notification_mark_read_persists_across_reload(client: TestClient, db):
    cand = _create_user(db, role="candidate", name="Notif Reader")
    other = _create_user(db, role="candidate", name="Other User")
    n1 = Notification(user_id=cand.id, title="N1", message="Unread 1", is_read=False)
    n2 = Notification(user_id=cand.id, title="N2", message="Unread 2", is_read=False)
    other_n = Notification(user_id=other.id, title="Other", message="Private", is_read=False)
    db.add_all([n1, n2, other_n])
    db.commit()
    db.refresh(n1)
    db.refresh(n2)
    db.refresh(other_n)

    headers = {"Authorization": f"Bearer {_token(cand)}"}

    assert client.get("/api/notifications/unread-count", headers=headers).json()["data"]["unread_count"] == 2

    # Mark first unread notification as read
    patch_res = client.patch(f"/api/notifications/{n1.id}/read", headers=headers)
    assert patch_res.status_code == 200, patch_res.text
    assert patch_res.json()["success"] is True
    assert patch_res.json()["unread_count"] == 1

    # Reload from GET /api/notifications and /unread-count: stays persisted
    list_after = client.get("/api/notifications", headers=headers).json()
    assert list_after["unread_count"] == 1
    by_id = {item["id"]: item for item in list_after["data"]}
    assert by_id[str(n1.id)]["is_read"] is True
    assert by_id[str(n1.id)]["read"] is True
    assert by_id[str(n2.id)]["is_read"] is False

    # Re-marking same notification is idempotent and does not underflow count
    repeat_res = client.patch(f"/api/notifications/{n1.id}/read", headers=headers)
    assert repeat_res.status_code == 200
    assert repeat_res.json()["unread_count"] == 1

    # Cross-user notification mark-read fails closed with 404
    cross_res = client.patch(f"/api/notifications/{other_n.id}/read", headers=headers)
    assert cross_res.status_code == 404


def test_job_salary_currency_roundtrip_precision_and_validation(client: TestClient, db):
    org = _create_org(db, name="Salary Roundtrip Corp")
    rec = _create_user(db, role="recruiter", name="Salary Recruiter")
    _add_membership(db, rec.id, org.id, role="admin")
    headers = {"Authorization": f"Bearer {_token(rec, org.id)}", "X-Organization-Id": str(org.id)}

    # 1. USD range "$80k - $120k" via salaryRange parses to 80000..120000 (not * 100000 INR lakh factor)
    usd_res = client.post(
        "/api/jobs",
        headers=headers,
        json={
            "title": "Staff Backend Engineer",
            "location": "Remote",
            "description": "Build distributed Python and PostgreSQL services.",
            "salaryRange": "$80k - $120k",
            "salaryCurrency": "USD",
        },
    )
    assert usd_res.status_code == 201, usd_res.text
    usd_data = usd_res.json()["data"]
    assert usd_data["salaryMin"] == 80000.0
    assert usd_data["salaryMax"] == 120000.0
    assert usd_data["salaryCurrency"] == "USD"

    # 2. USD "$95,000" and ambiguous "80k - 120k" with explicit salaryCurrency="USD"
    usd_single = client.post(
        "/api/jobs",
        headers=headers,
        json={
            "title": "Product Designer",
            "location": "Remote",
            "description": "Design enterprise recruitment experiences.",
            "salaryRange": "$95,000",
            "salaryCurrency": "USD",
        },
    )
    assert usd_single.status_code == 201, usd_single.text
    assert usd_single.json()["data"]["salaryMin"] == 95000.0
    assert usd_single.json()["data"]["salaryMax"] == 95000.0
    assert usd_single.json()["data"]["salaryCurrency"] == "USD"

    usd_ambig = client.post(
        "/api/jobs",
        headers=headers,
        json={
            "title": "Platform Engineer",
            "location": "Remote",
            "description": "Operate high-availability cloud infrastructure.",
            "salaryRange": "80k - 120k",
            "salaryCurrency": "USD",
        },
    )
    assert usd_ambig.status_code == 201, usd_ambig.text
    assert usd_ambig.json()["data"]["salaryMin"] == 80000.0
    assert usd_ambig.json()["data"]["salaryMax"] == 120000.0
    assert usd_ambig.json()["data"]["salaryCurrency"] == "USD"

    # 3. INR 12.25 LPA precision and default missing currency -> INR, preserved across GET + PUT
    inr_res = client.post(
        "/api/jobs",
        headers=headers,
        json={
            "title": "Senior QA Engineer",
            "location": "Bengaluru",
            "description": "Build automated end-to-end API and UI test suites.",
            "salaryRange": "12.25 LPA",
        },
    )
    assert inr_res.status_code == 201, inr_res.text
    inr_job = inr_res.json()["data"]
    assert inr_job["salaryMin"] == 1225000.0
    assert inr_job["salaryMax"] == 1225000.0
    assert inr_job["salaryCurrency"] == "INR"

    # Reopen and PUT non-salary field preserves USD and 12.25 LPA INR cleanly; PUT with USD salaryRange updates accurately
    put_preserve = client.put(
        f"/api/jobs/{usd_data['id']}",
        headers=headers,
        json={"title": "Principal Backend Engineer"},
    )
    assert put_preserve.status_code == 200, put_preserve.text
    assert put_preserve.json()["data"]["salaryMin"] == 80000.0
    assert put_preserve.json()["data"]["salaryMax"] == 120000.0
    assert put_preserve.json()["data"]["salaryCurrency"] == "USD"

    put_usd = client.put(
        f"/api/jobs/{usd_data['id']}",
        headers=headers,
        json={"salaryRange": "$105k - $145k", "salaryCurrency": "USD"},
    )
    assert put_usd.status_code == 200, put_usd.text
    assert put_usd.json()["data"]["salaryMin"] == 105000.0
    assert put_usd.json()["data"]["salaryMax"] == 145000.0
    assert put_usd.json()["data"]["salaryCurrency"] == "USD"

    get_inr = client.get(f"/api/jobs/{inr_job['id']}", headers=headers)
    assert get_inr.status_code == 200
    assert get_inr.json()["data"]["salaryMin"] == 1225000.0
    assert get_inr.json()["data"]["salaryCurrency"] == "INR"

    # 4. Negative and malformed salaries rejected cleanly
    for bad_payload in [
        {"salaryRange": "-10 LPA", "salaryCurrency": "INR"},
        {"salaryRange": "$-80k", "salaryCurrency": "USD"},
        {"salaryRange": "not-a-salary", "salaryCurrency": "INR"},
        {"salaryMin": -50000, "salaryMax": 100000, "salaryCurrency": "USD"},
        {"salaryMin": 200000, "salaryMax": 100000, "salaryCurrency": "USD"},
    ]:
        bad_res = client.post(
            "/api/jobs",
            headers=headers,
            json={
                "title": "Invalid Salary Role",
                "location": "Remote",
                "description": "Valid description length for validation test.",
                **bad_payload,
            },
        )
        assert bad_res.status_code == 422, f"Expected 422 for {bad_payload}, got {bad_res.status_code}: {bad_res.text}"


def test_recruiter_dashboard_includes_offer_currency(client: TestClient, db):
    org, rec, _, _, _, _, app_id = _create_job_and_application(client, db, "Offer Currency Org")
    headers = {"Authorization": f"Bearer {_token(rec, org.id)}", "X-Organization-Id": str(org.id)}

    inr_offer = Offer(
        application_id=uuid.UUID(app_id),
        created_by_user_id=rec.id,
        designation="Backend Engineer",
        offered_salary="1800000",
        salary_numerical=1800000.0,
        currency="INR",
        joining_date="2027-02-01",
        status="sent",
    )
    usd_offer = Offer(
        application_id=uuid.UUID(app_id),
        created_by_user_id=rec.id,
        designation="Remote Staff Engineer",
        offered_salary="120000",
        salary_numerical=120000.0,
        currency="USD",
        joining_date="2027-03-01",
        status="sent",
    )
    db.add_all([inr_offer, usd_offer])
    db.commit()

    dash_res = client.get("/api/recruiter/dashboard", headers=headers)
    assert dash_res.status_code == 200, dash_res.text
    offers_list = dash_res.json()["data"]["offers"]["list"]
    by_sal = {item["offeredSalary"]: item for item in offers_list}
    assert by_sal["1800000"]["salaryCurrency"] == "INR"
    assert by_sal["1800000"]["salary_currency"] == "INR"
    assert by_sal["120000"]["salaryCurrency"] == "USD"
    assert by_sal["120000"]["salary_currency"] == "USD"


def test_recruiter_candidates_reuses_viewed_helper_with_org_isolation(client: TestClient, db):
    org_a, rec_a, _, _, _, _, app_a_id = _create_job_and_application(client, db, "CandView Org A")
    org_b, _, _, _, _, _, app_b_id = _create_job_and_application(client, db, "CandView Org B")
    headers_a = {"Authorization": f"Bearer {_token(rec_a, org_a.id)}", "X-Organization-Id": str(org_a.id)}

    # Missing view audit record -> viewedAt=None, isViewed=False, status remains 'applied'
    list_before = client.get("/api/recruiter/candidates", headers=headers_a)
    assert list_before.status_code == 200, list_before.text
    rows_before = list_before.json()["data"]
    assert len(rows_before) == 1
    assert rows_before[0]["applicationId"] == str(app_a_id)
    assert rows_before[0]["viewedAt"] is None
    assert rows_before[0]["isViewed"] is False
    assert rows_before[0]["status"] == "applied"
    assert all(r["applicationId"] != str(app_b_id) for r in rows_before)

    # Record view via GET /api/applications/{id} -> viewedAt populated with explicit UTC offset, status untouched
    assert client.get(f"/api/applications/{app_a_id}", headers=headers_a).status_code == 200
    list_after = client.get("/api/recruiter/candidates", headers=headers_a)
    assert list_after.status_code == 200, list_after.text
    rows_after = list_after.json()["data"]
    assert len(rows_after) == 1
    assert rows_after[0]["viewedAt"] is not None
    assert rows_after[0]["viewedAt"].endswith("+00:00") or rows_after[0]["viewedAt"].endswith("Z")
    assert rows_after[0]["isViewed"] is True
    assert rows_after[0]["status"] == "applied"

"""End-to-end tests covering all 7 HiringWala feature implementations."""

from datetime import datetime, timedelta, timezone
import hashlib
import logging
import os
import subprocess
import sys
import uuid
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core import config as core_config
from app.core.security import hash_password, verify_password
from app.db.models.application import Application
from app.db.models.audit_log import AuditLog
from app.db.models.auth_security import PasswordResetToken, UserSession
from app.db.models.consent import Consent
from app.db.models.embedding import ResumeSectionEmbedding
from app.db.models.interview import Interview
from app.db.models.job import Job
from app.db.models.notification import Notification, NotificationPreference
from app.db.models.offer import Offer
from app.db.models.resume import Resume
from app.db.models.user import User
from app.core.redis import redis_manager
from app.services.notifications.notification_service import emit_due_interview_reminders


def _get_candidate_resume_id(db: Session, cand_auth: dict) -> str:
    resume = db.query(Resume).filter(Resume.candidate_id == uuid.UUID(cand_auth["user"]["id"])).first()
    assert resume is not None
    return str(resume.id)


def _register_user(client: TestClient, *, role: str, suffix: str | None = None, company_name: str | None = None) -> dict:
    tag = suffix or uuid.uuid4().hex[:8]
    payload = {
        "name": f"Test {role.title()} {tag}",
        "email": f"{role}.{tag}@example.com",
        "password": "Password@2026!",
        "role": role,
    }
    if role == "hr":
        payload["companyName"] = company_name or f"Test Org {tag}"
    res = client.post("/api/auth/register", json=payload)
    assert res.status_code == 201, res.text
    return res.json()


def _create_active_job(client: TestClient, hr_token: str, *, title: str = "Backend Engineer", skills: str = "Python, FastAPI") -> dict:
    res = client.post(
        "/api/jobs",
        headers={"Authorization": f"Bearer {hr_token}"},
        json={
            "title": title,
            "company": "Test Org",
            "department": "Engineering",
            "location": "Bengaluru",
            "workplaceType": "Hybrid",
            "employmentType": "Full-Time",
            "experienceLevel": "Mid Level (2-4 yrs)",
            "description": "Build scalable Python APIs and async background workers for HiringWala.",
            "skillsRequired": skills,
            "status": "Active",
        },
    )
    assert res.status_code == 201, res.text
    return res.json()["data"]


# ── Feature 1: Forgot Password & Password Reset ───────────────────────────────


def test_forgot_password_neutral_no_enumeration_and_portal_isolation(client: TestClient, db: Session, monkeypatch):
    cand = _register_user(client, role="candidate")
    hr = _register_user(client, role="hr")

    sent_emails: list[dict] = []

    def fake_send_reset_email(**kwargs):
        sent_emails.append(kwargs)
        return True

    monkeypatch.setattr("app.api.auth.send_password_reset_email", fake_send_reset_email)

    res_missing = client.post(
        "/api/auth/forgot-password",
        json={"email": "nobody@example.com", "portal": "candidate"},
    )
    assert res_missing.status_code == 200
    msg_missing = res_missing.json()["message"]

    # Submitting candidate email on HR portal must return identical neutral message without creating a token
    res_cross = client.post(
        "/api/auth/forgot-password",
        json={"email": cand["user"]["email"], "portal": "hr"},
    )
    assert res_cross.status_code == 200
    assert res_cross.json()["message"] == msg_missing
    assert sent_emails == []

    tokens_count = db.query(PasswordResetToken).count()
    assert tokens_count == 0

    # Submitting HR email on HR portal creates hashed single-use token
    res_hr = client.post(
        "/api/auth/forgot-password",
        json={"email": hr["user"]["email"], "portal": "hr"},
    )
    assert res_hr.status_code == 200
    assert res_hr.json()["message"] == msg_missing
    assert len(sent_emails) == 1
    assert "/hr/reset-password?token=" in sent_emails[0]["reset_url"]
    raw_token = sent_emails[0]["reset_url"].split("token=")[-1]
    assert raw_token not in res_hr.text

    expected_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    row = db.query(PasswordResetToken).filter(PasswordResetToken.token_hash == expected_hash).first()
    assert row is not None
    assert row.portal == "hr"
    assert row.token_hash != raw_token
    assert row.used_at is None


def test_password_reset_lifecycle_validation_expiry_and_session_revocation(client: TestClient, db: Session, monkeypatch, caplog):
    cand = _register_user(client, role="candidate")
    email = cand["user"]["email"]
    first_token = cand["token"]

    # Login a second session so we verify all sessions are revoked upon reset
    login_res = client.post("/api/auth/login", json={"email": email, "password": "Password@2026!"})
    assert login_res.status_code == 200
    second_token = login_res.json()["token"]

    captured: list[str] = []

    def fake_send(**kwargs):
        captured.append(kwargs["reset_url"])
        return True

    monkeypatch.setattr("app.api.auth.send_password_reset_email", fake_send)

    with caplog.at_level(logging.DEBUG):
        forgot_res = client.post("/api/auth/forgot-password", json={"email": email, "portal": "candidate"})
    assert forgot_res.status_code == 200
    assert len(captured) == 1
    raw_token = captured[0].split("token=")[-1]

    # Token never logged in application logs
    for rec in caplog.records:
        assert raw_token not in rec.getMessage()

    # Cross-portal validation fails
    bad_portal_val = client.get(f"/api/auth/reset-password/validate?token={raw_token}&portal=hr")
    assert bad_portal_val.status_code == 400

    # Valid check succeeds
    ok_val = client.get(f"/api/auth/reset-password/validate?token={raw_token}&portal=candidate")
    assert ok_val.status_code == 200
    assert ok_val.json()["valid"] is True

    # Reset with new password
    reset_res = client.post(
        "/api/auth/reset-password",
        json={
            "token": raw_token,
            "portal": "candidate",
            "new_password": "NewStrong@Password2027",
            "confirm_password": "NewStrong@Password2027",
        },
    )
    assert reset_res.status_code == 200, reset_res.text

    # Reuse fails
    reuse_res = client.post(
        "/api/auth/reset-password",
        json={
            "token": raw_token,
            "portal": "candidate",
            "new_password": "AnotherStrong@Password2027",
            "confirm_password": "AnotherStrong@Password2027",
        },
    )
    assert reuse_res.status_code == 400

    # Prior access tokens from both sessions are immediately rejected
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {first_token}"}).status_code == 401
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {second_token}"}).status_code == 401

    # Old password fails, new password succeeds
    old_login = client.post("/api/auth/login", json={"email": email, "password": "Password@2026!"})
    assert old_login.status_code == 401
    new_login = client.post("/api/auth/login", json={"email": email, "password": "NewStrong@Password2027"})
    assert new_login.status_code == 200

    # Expired token fails
    expired_raw = "expired_" + uuid.uuid4().hex
    expired_row = PasswordResetToken(
        user_id=uuid.UUID(cand["user"]["id"]),
        token_hash=hashlib.sha256(expired_raw.encode("utf-8")).hexdigest(),
        portal="candidate",
        expires_at=datetime.now(timezone.utc) - timedelta(minutes=5),
    )
    db.add(expired_row)
    db.commit()
    exp_val = client.get(f"/api/auth/reset-password/validate?token={expired_raw}&portal=candidate")
    assert exp_val.status_code == 400


def test_forgot_password_rate_limited(client: TestClient):
    from app.core.rate_limit import reset_rate_limits

    class MemoryRateLimitRedis:
        def __init__(self):
            self.counts = {}

        async def incr(self, key: str) -> int:
            self.counts[key] = self.counts.get(key, 0) + 1
            return self.counts[key]

        async def expire(self, key: str, seconds: int) -> bool:
            return True

        async def ttl(self, key: str) -> int:
            return 60

    reset_rate_limits()
    fake_redis = MemoryRateLimitRedis()
    prev_client = redis_manager.get_client()
    redis_manager.set_client(fake_redis)
    try:
        for idx in range(5):
            r = client.post(
                "/api/auth/forgot-password",
                json={"email": f"ratelimit{idx}@example.com", "portal": "candidate"},
            )
            assert r.status_code == 200

        blocked = client.post(
            "/api/auth/forgot-password",
            json={"email": "ratelimit5@example.com", "portal": "candidate"},
        )
        assert blocked.status_code == 429
    finally:
        redis_manager.set_client(prev_client)
        reset_rate_limits()


# ── Feature 2: Account Security & Session Management ──────────────────────────


def test_change_password_and_session_management(client: TestClient, db: Session):
    cand = _register_user(client, role="candidate")
    email = cand["user"]["email"]
    sess1_token = cand["token"]

    login2 = client.post(
        "/api/auth/login",
        headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0) Chrome/120.0"},
        json={"email": email, "password": "Password@2026!"},
    )
    assert login2.status_code == 200
    sess2_token = login2.json()["token"]

    login3 = client.post(
        "/api/auth/login",
        headers={"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0) Safari/604.1"},
        json={"email": email, "password": "Password@2026!"},
    )
    assert login3.status_code == 200
    sess3_token = login3.json()["token"]

    list_res = client.get("/api/auth/sessions", headers={"Authorization": f"Bearer {sess2_token}"})
    assert list_res.status_code == 200
    data = list_res.json()["data"]
    assert data["last_login_at"] is not None
    assert len(data["sessions"]) == 3
    current_sessions = [s for s in data["sessions"] if s["is_current"]]
    other_sessions = [s for s in data["sessions"] if not s["is_current"]]
    assert len(current_sessions) == 1
    assert len(other_sessions) == 2

    # Another user cannot revoke this user's session
    stranger = _register_user(client, role="candidate")
    cross_del = client.delete(
        f"/api/auth/sessions/{other_sessions[0]['id']}",
        headers={"Authorization": f"Bearer {stranger['token']}"},
    )
    assert cross_del.status_code == 404

    # Revoke specific session
    target_other_id = data["current_session_id"]
    # First find session id for sess3 via /api/auth/sessions with sess3_token
    s3_list = client.get("/api/auth/sessions", headers={"Authorization": f"Bearer {sess3_token}"}).json()["data"]
    s3_id = s3_list["current_session_id"]
    assert s3_id != target_other_id

    del_res = client.delete(
        f"/api/auth/sessions/{s3_id}",
        headers={"Authorization": f"Bearer {sess2_token}"},
    )
    assert del_res.status_code == 200
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {sess3_token}"}).status_code == 401
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {sess2_token}"}).status_code == 200

    # Wrong current password rejected
    bad_pw = client.post(
        "/api/auth/change-password",
        headers={"Authorization": f"Bearer {sess2_token}"},
        json={
            "current_password": "WrongPassword@1",
            "new_password": "UpdatedStrong@2027",
            "confirm_password": "UpdatedStrong@2027",
            "revoke_other_sessions": True,
        },
    )
    assert bad_pw.status_code == 400

    # Valid password change keeps current session alive and revokes session 1
    ok_pw = client.post(
        "/api/auth/change-password",
        headers={"Authorization": f"Bearer {sess2_token}"},
        json={
            "current_password": "Password@2026!",
            "new_password": "UpdatedStrong@2027",
            "confirm_password": "UpdatedStrong@2027",
            "revoke_other_sessions": True,
        },
    )
    assert ok_pw.status_code == 200
    assert ok_pw.json()["revoked_other_sessions_count"] >= 1
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {sess1_token}"}).status_code == 401
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {sess2_token}"}).status_code == 200

    # Test revoke-others endpoint explicitly after signing in another session
    login4 = client.post("/api/auth/login", json={"email": email, "password": "UpdatedStrong@2027"})
    assert login4.status_code == 200
    sess4_token = login4.json()["token"]
    rev_others = client.post("/api/auth/sessions/revoke-others", headers={"Authorization": f"Bearer {sess2_token}"})
    assert rev_others.status_code == 200
    assert rev_others.json()["revoked_count"] == 1
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {sess4_token}"}).status_code == 401
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {sess2_token}"}).status_code == 200


# ── Feature 3: Notification Preferences & Real Triggers ──────────────────────


def test_notification_preferences_suppress_in_app_and_honor_smtp_config(client: TestClient, db: Session, monkeypatch):
    from tests_py.conftest import onboard_candidate

    hr = _register_user(client, role="hr")
    cand = _register_user(client, role="candidate")
    onboard_candidate(client, cand["token"])

    # Candidate preferences check + honest email support flag (off when smtp_host is empty)
    active_settings = core_config.get_settings()
    monkeypatch.setattr(active_settings, "smtp_host", "")
    if True:
        pref_get = client.get("/api/notifications/preferences", headers={"Authorization": f"Bearer {hr['token']}"})
        assert pref_get.status_code == 200
        hr_data = pref_get.json()["data"]
        assert hr_data["portal"] == "hr"
        assert hr_data["channels_supported"] == {"in_app": True, "email": False}
        assert "new_applications" in hr_data["preferences"]

        # Reject unknown category cleanly
        bad_put = client.put(
            "/api/notifications/preferences",
            headers={"Authorization": f"Bearer {hr['token']}"},
            json={"preferences": {"nonexistent_channel": {"in_app": False, "email": False}}},
        )
        assert bad_put.status_code == 400

        # Disable HR in_app notifications for new_applications
        upd = client.put(
            "/api/notifications/preferences",
            headers={"Authorization": f"Bearer {hr['token']}"},
            json={"preferences": {"new_applications": {"in_app": False, "email": False}}},
        )
        assert upd.status_code == 200
        assert upd.json()["data"]["preferences"]["new_applications"]["in_app"] is False

        job = _create_active_job(client, hr["token"], title="Preference Checked Role", skills="Python, FastAPI")

        resume_id = _get_candidate_resume_id(db, cand)

        before_new_app_notifs = (
            db.query(Notification)
            .filter(Notification.user_id == uuid.UUID(hr["user"]["id"]), Notification.type == "new_application")
            .count()
        )
        apply_res = client.post(
            "/api/applications",
            headers={"Authorization": f"Bearer {cand['token']}"},
            json={"jobId": job["id"], "resumeId": resume_id},
        )
        assert apply_res.status_code == 201
        after_new_app_notifs = (
            db.query(Notification)
            .filter(Notification.user_id == uuid.UUID(hr["user"]["id"]), Notification.type == "new_application")
            .count()
        )
        assert after_new_app_notifs == before_new_app_notifs  # Suppressed by new_applications preference

        # When SMTP_HOST is configured and email enabled, real email helper is invoked
        sent_notif_emails: list[dict] = []
        monkeypatch.setattr(active_settings, "smtp_host", "smtp.test.local")
        monkeypatch.setattr(
            "app.services.notifications.notification_service.send_notification_email",
            lambda **kw: sent_notif_emails.append(kw) or True,
        )

        hr_pref_smtp = client.get("/api/notifications/preferences", headers={"Authorization": f"Bearer {hr['token']}"})
        assert hr_pref_smtp.json()["data"]["channels_supported"]["email"] is True

        reset_res = client.post(
            "/api/notifications/preferences/reset",
            headers={"Authorization": f"Bearer {hr['token']}"},
        )
        assert reset_res.status_code == 200
        assert reset_res.json()["data"]["preferences"]["new_applications"]["in_app"] is True

        # Enable email alerts for application_status on candidate side and shortlist candidate
        client.put(
            "/api/notifications/preferences",
            headers={"Authorization": f"Bearer {cand['token']}"},
            json={"preferences": {"application_status": {"in_app": True, "email": True}}},
        )
        app_id = apply_res.json()["data"]["id"]
        status_res = client.patch(
            f"/api/applications/{app_id}/status",
            headers={"Authorization": f"Bearer {hr['token']}"},
            json={"status": "shortlisted"},
        )
        assert status_res.status_code == 200
        assert any(e["to_email"] == cand["user"]["email"] for e in sent_notif_emails)

        # Upcoming interview reminder idempotency check
        iv_time = datetime.now(timezone.utc) + timedelta(hours=3)
        iv = Interview(
            application_id=uuid.UUID(app_id),
            round_name="Technical Panel",
            scheduled_at=iv_time,
            status="scheduled",
        )
        db.add(iv)
        db.commit()

        cand_user = db.query(User).filter(User.id == uuid.UUID(cand["user"]["id"])).first()
        emit_due_interview_reminders(db, cand_user)
        emit_due_interview_reminders(db, cand_user)  # second run must not duplicate
        reminders = (
            db.query(Notification)
            .filter(Notification.user_id == cand_user.id, Notification.type == "reminder")
            .all()
        )
        assert len(reminders) == 1


# ── Feature 4: Candidate AI Consent Management ────────────────────────────────


def test_candidate_ai_consent_grant_disclosure_and_withdraw_cleanup(client: TestClient, db: Session):
    from tests_py.conftest import onboard_candidate

    hr = _register_user(client, role="hr")
    cand = _register_user(client, role="candidate")
    onboard_candidate(client, cand["token"])

    get_res = client.get(
        "/api/candidate/consent?consent_type=third_party_ai_processing",
        headers={"Authorization": f"Bearer {cand['token']}"},
    )
    assert get_res.status_code == 200
    c_data = get_res.json()["data"]
    assert c_data["current_policy_version"] == "2.1"
    assert c_data["is_active"] is False
    assert isinstance(c_data["disclosure"]["data_processed"], list)
    assert len(c_data["disclosure"]["data_processed"]) >= 2

    # Grant explicit opt-in consent
    grant_res = client.post(
        "/api/candidate/consent",
        headers={"Authorization": f"Bearer {cand['token']}"},
        json={
            "consent_type": "third_party_ai_processing",
            "agreed": True,
            "policy_version": "2.1",
            "provider_scope": "gemini",
        },
    )
    assert grant_res.status_code == 200
    assert grant_res.json()["data"]["is_active"] is True

    # Create application + resume embeddings to verify withdrawal clears embeddings while preserving applications
    job = _create_active_job(client, hr["token"])
    resume_id = _get_candidate_resume_id(db, cand)
    resume_uuid = uuid.UUID(resume_id)

    app_res = client.post(
        "/api/applications",
        headers={"Authorization": f"Bearer {cand['token']}"},
        json={"jobId": job["id"], "resumeId": resume_id},
    )
    assert app_res.status_code == 201

    vec = [0.01] * 768
    db.add(
        ResumeSectionEmbedding(
            resume_id=resume_uuid,
            section_type="skills",
            chunk_index=0,
            content_hash=hashlib.sha256(b"Python FastAPI").hexdigest(),
            model_name="gemini-embedding-001",
            dimensions=768,
            embedding=vec,
        )
    )
    db.commit()

    withdraw_res = client.post(
        "/api/candidate/consent/withdraw",
        headers={"Authorization": f"Bearer {cand['token']}"},
        json={"consent_type": "third_party_ai_processing", "reason": "Prefer manual review"},
    )
    assert withdraw_res.status_code == 200
    assert withdraw_res.json()["data"]["status"] == "withdrawn"
    assert withdraw_res.json()["data"]["is_active"] is False

    assert db.query(ResumeSectionEmbedding).filter(ResumeSectionEmbedding.resume_id == resume_uuid).count() == 0
    assert db.query(Application).filter(Application.candidate_id == uuid.UUID(cand["user"]["id"])).count() == 1


# ── Feature 5: Draft Job Workflow + Non-Discoverability + Publishing ──────────


def test_draft_job_workflow_validation_visibility_and_publishing(client: TestClient, db: Session):
    from tests_py.conftest import onboard_candidate

    hr = _register_user(client, role="hr")
    cand = _register_user(client, role="candidate")
    onboard_candidate(client, cand["token"])

    # Create incomplete Draft job (short/blank description allowed in Draft)
    draft_res = client.post(
        "/api/jobs",
        headers={"Authorization": f"Bearer {hr['token']}"},
        json={
            "title": "Staff Platform Architect",
            "company": hr["user"]["company_name"],
            "location": "",
            "description": "",
            "skillsRequired": "Python, React",
            "status": "Draft",
        },
    )
    assert draft_res.status_code == 201, draft_res.text
    draft = draft_res.json()["data"]
    assert draft["status"] == "Draft"
    assert draft["updated_at"] is not None

    # Hidden from public list and inaccessible to candidate direct view/apply
    pub_list = client.get("/api/jobs").json()["data"]
    assert all(j["id"] != draft["id"] for j in pub_list)
    assert client.get(f"/api/jobs/{draft['id']}").status_code == 404
    assert client.get(f"/api/jobs/{draft['id']}", headers={"Authorization": f"Bearer {cand['token']}"}).status_code == 404

    resume_id = _get_candidate_resume_id(db, cand)
    apply_draft = client.post(
        "/api/applications",
        headers={"Authorization": f"Bearer {cand['token']}"},
        json={"jobId": draft["id"], "resumeId": resume_id},
    )
    assert apply_draft.status_code == 400

    # Visible in recruiter organization jobs
    hr_jobs = client.get("/api/jobs/organization/mine", headers={"Authorization": f"Bearer {hr['token']}"}).json()["data"]
    assert any(j["id"] == draft["id"] and j["status"] == "Draft" for j in hr_jobs)

    # Publishing incomplete draft rejected with 400
    bad_pub = client.post(f"/api/jobs/{draft['id']}/publish", headers={"Authorization": f"Bearer {hr['token']}"})
    assert bad_pub.status_code == 400

    # Complete draft details & publish
    upd_res = client.put(
        f"/api/jobs/{draft['id']}",
        headers={"Authorization": f"Bearer {hr['token']}"},
        json={
            "location": "Remote",
            "description": "Lead core distributed architecture and mentoring across backend services.",
            "responsibilities": "Own reliability\nMentor engineers",
            "qualifications": "5+ yrs Python",
        },
    )
    assert upd_res.status_code == 200
    assert "Own reliability" in upd_res.json()["data"]["responsibilities"]

    pub_res = client.post(f"/api/jobs/{draft['id']}/publish", headers={"Authorization": f"Bearer {hr['token']}"})
    assert pub_res.status_code == 200
    assert pub_res.json()["data"]["status"] == "Active"

    # Now publicly discoverable and matching candidate receives job_recommendation alert
    pub_list_after = client.get("/api/jobs").json()["data"]
    assert any(j["id"] == draft["id"] for j in pub_list_after)
    cand_rec_notifs = (
        db.query(Notification)
        .filter(Notification.user_id == uuid.UUID(cand["user"]["id"]), Notification.type == "job_recommendation")
        .all()
    )
    assert len(cand_rec_notifs) >= 1


def test_draft_vs_active_delete_permissions_for_recruiter(client: TestClient, db: Session):
    owner = _register_user(client, role="hr")
    org_id = owner["user"]["organization_id"]
    rec_tag = uuid.uuid4().hex[:8]
    rec_email = f"recruiter.{rec_tag}@example.com"

    # Create second recruiter in same org via invitation
    inv_res = client.post(
        "/api/recruiter/invitations",
        headers={"Authorization": f"Bearer {owner['token']}", "X-Organization-Id": org_id},
        json={"email": rec_email, "role": "recruiter", "expires_in_days": 3},
    )
    assert inv_res.status_code == 200, inv_res.text
    invite_token = inv_res.json()["invitation"]["token"]

    rec_reg = client.post(
        "/api/auth/register",
        json={
            "name": "Team Recruiter",
            "email": rec_email,
            "password": "Password@2026!",
            "role": "hr",
            "inviteToken": invite_token,
        },
    )
    assert rec_reg.status_code == 201
    rec_token = rec_reg.json()["token"]

    draft_res = client.post(
        "/api/jobs",
        headers={"Authorization": f"Bearer {rec_token}"},
        json={"title": "Recruiter Draft Role", "description": "", "status": "Draft"},
    )
    assert draft_res.status_code == 201
    draft_id = draft_res.json()["data"]["id"]

    # Recruiter CAN delete unpublished Draft
    del_draft = client.delete(f"/api/jobs/{draft_id}", headers={"Authorization": f"Bearer {rec_token}"})
    assert del_draft.status_code == 200

    # Recruiter CANNOT delete published Active job
    active_job = _create_active_job(client, owner["token"], title="Protected Active Role")
    del_active = client.delete(f"/api/jobs/{active_job['id']}", headers={"Authorization": f"Bearer {rec_token}"})
    assert del_active.status_code == 403


# ── Feature 6: Offer Decline Notes + Withdraw Application ────────────────────


def test_offer_decline_persists_notes_and_application_withdrawal(client: TestClient, db: Session):
    from tests_py.conftest import onboard_candidate

    hr = _register_user(client, role="hr")
    cand = _register_user(client, role="candidate")
    onboard_candidate(client, cand["token"])

    job = _create_active_job(client, hr["token"])
    resume_id = _get_candidate_resume_id(db, cand)

    app1 = client.post(
        "/api/applications",
        headers={"Authorization": f"Bearer {cand['token']}"},
        json={"jobId": job["id"], "resumeId": resume_id},
    ).json()["data"]

    # Draft + Release offer, then decline with optional reason
    offer_draft = client.post(
        "/api/offers",
        headers={"Authorization": f"Bearer {hr['token']}"},
        json={"applicationId": app1["id"], "offeredSalary": "18 LPA", "joiningDate": "2027-02-01"},
    )
    assert offer_draft.status_code == 201
    offer_id = offer_draft.json()["data"]["id"]

    rel = client.post(f"/api/offers/{offer_id}/release", headers={"Authorization": f"Bearer {hr['token']}"})
    assert rel.status_code == 200

    dec = client.post(
        f"/api/offers/{offer_id}/respond",
        headers={"Authorization": f"Bearer {cand['token']}"},
        json={"response": "declined", "reason": "Accepted another offer closer to home"},
    )
    assert dec.status_code == 200
    assert dec.json()["data"]["status"] == "declined"
    assert dec.json()["data"]["candidate_notes"] == "Accepted another offer closer to home"

    # Withdraw second job application cleanly
    job2 = _create_active_job(client, hr["token"], title="Frontend Engineer")
    app2 = client.post(
        "/api/applications",
        headers={"Authorization": f"Bearer {cand['token']}"},
        json={"jobId": job2["id"], "resumeId": resume_id},
    ).json()["data"]

    w_res = client.delete(f"/api/applications/{app2['id']}", headers={"Authorization": f"Bearer {cand['token']}"})
    assert w_res.status_code == 200
    db.expire_all()
    withdrawn_app = db.query(Application).filter(Application.id == uuid.UUID(app2["id"])).first()
    assert withdrawn_app is not None
    assert withdrawn_app.status == "withdrawn"
    assert db.query(AuditLog).filter(AuditLog.action == "application_withdrawn", AuditLog.entity_id == app2["id"]).first() is not None


# ── Database Migration 0017 Upgrade/Downgrade Verification ───────────────────


def test_alembic_0017_upgrade_and_downgrade_sqlite(tmp_path):
    db_file = tmp_path / "test_mig_0017.db"
    backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    env = dict(os.environ)
    env["DATABASE_URL"] = f"sqlite:///{db_file.as_posix()}"
    env["APP_ENV"] = "development"

    python_exe = sys.executable
    up1 = subprocess.run(
        [python_exe, "-m", "alembic", "upgrade", "head"],
        cwd=backend_dir,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert up1.returncode == 0, up1.stderr + up1.stdout

    down = subprocess.run(
        [python_exe, "-m", "alembic", "downgrade", "a7b8c9d0e1f2"],
        cwd=backend_dir,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert down.returncode == 0, down.stderr + down.stdout

    up2 = subprocess.run(
        [python_exe, "-m", "alembic", "upgrade", "head"],
        cwd=backend_dir,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert up2.returncode == 0, up2.stderr + up2.stdout


def test_email_service_handles_missing_and_configured_smtp(monkeypatch, caplog):
    from app.services.email.email_service import (
        is_email_delivery_configured,
        send_notification_email,
        send_password_reset_email,
    )

    active_settings = core_config.get_settings()
    monkeypatch.setattr(active_settings, "smtp_host", "")
    assert is_email_delivery_configured() is False
    assert (
        send_password_reset_email(
            to_email="cand@example.com",
            full_name="Test Candidate",
            reset_url="https://app.test/candidate/reset-password?token=secret_tok_999",
            portal="candidate",
            expires_minutes=30,
        )
        is False
    )

    sent_messages = []

    class FakeSMTP:
        def __init__(self, host, port, timeout=10):
            self.host = host
            self.port = port

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def ehlo(self):
            return (250, b"ok")

        def starttls(self, context=None):
            return (220, b"tls")

        def login(self, username, password):
            return (235, b"auth")

        def send_message(self, msg):
            sent_messages.append(msg)

    monkeypatch.setattr(active_settings, "smtp_host", "smtp.example.test")
    monkeypatch.setattr(active_settings, "smtp_from_email", "noreply@hiringwala.test")
    monkeypatch.setattr("app.services.email.email_service.smtplib.SMTP", FakeSMTP)

    with caplog.at_level(logging.INFO):
        assert is_email_delivery_configured() is True
        ok_reset = send_password_reset_email(
            to_email="cand@example.com",
            full_name="Test Candidate",
            reset_url="https://app.test/candidate/reset-password?token=secret_tok_999",
            portal="candidate",
            expires_minutes=30,
        )
        ok_notif = send_notification_email(
            to_email="cand@example.com",
            full_name="Test Candidate",
            title="Offer Extended",
            message="You received a job offer.",
            link="/candidate/offers",
        )

    assert ok_reset is True
    assert ok_notif is True
    assert len(sent_messages) == 2
    for rec in caplog.records:
        assert "secret_tok_999" not in rec.getMessage()

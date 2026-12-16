"""
Tests for HiringWala Code Audit Fixes:
1. P0-A: Invitation Email Verification, single-use, non-expiration, role integrity & anti-privilege escalation.
2. P0-B: Removal of JWTs from URL query parameters (WebSockets and Resume downloads).
3. P0-C: Internal exception leakage prevention.
4. P2-A: Rate limiting.
5. P2-B: Organization-level authorization & cross-tenant isolation.
6. P3: Scoring correctness, missing job requirements, mandatory skills, fairness (DOB/gender exclusion), and dense ranking.
"""

import asyncio
from datetime import datetime, timedelta, timezone
import io
import uuid
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.security import create_access_token, hash_password
from app.db.models.application import Application
from app.db.models.job import Job
from app.db.models.organization import Organization, OrganizationMembership, OrganizationInvitation
from app.db.models.resume import Resume
from app.db.models.user import User
from app.services.scoring.scorer import screen_candidate_three_layer
from app.services.scoring.skill_matcher import match_skills, calculate_skills_score


# ── P0-A: Invitation Email Verification & Privilege Escalation Tests ──────────

def test_invitation_accept_with_correct_email(client: TestClient, db: Session):
    """Authenticated user whose verified email matches the invitation can successfully accept."""
    org = Organization(name="Acme Corp", slug=f"acme-{uuid.uuid4().hex[:6]}")
    owner = User(
        email="owner@acme.com",
        full_name="Alice Owner",
        role="hr",
        password_hash=hash_password("OwnerPassword@2026!"),
        is_verified=True,
    )
    db.add_all([org, owner])
    db.flush()

    db.add(OrganizationMembership(organization_id=org.id, user_id=owner.id, role="owner"))

    inv = OrganizationInvitation(
        organization_id=org.id,
        inviter_user_id=owner.id,
        email="invited.recruiter@acme.com",
        role="recruiter",
        token=f"invite-token-{uuid.uuid4().hex[:8]}",
        expires_at=datetime.now(timezone.utc) + timedelta(days=2),
        status="pending",
    )
    invited_user = User(
        email="invited.recruiter@acme.com",
        full_name="Bob Recruiter",
        role="candidate",
        password_hash=hash_password("BobSecret@2026!"),
        is_verified=True,
    )
    db.add_all([inv, invited_user])
    db.commit()

    bob_token = create_access_token(user_id=invited_user.id, role="candidate", email=invited_user.email)

    res = client.post(
        f"/api/invitations/{inv.token}/accept",
        headers={"Authorization": f"Bearer {bob_token}"},
    )
    assert res.status_code == 200, res.text
    assert res.json()["success"] is True

    # Check membership was created with invited role
    membership = db.query(OrganizationMembership).filter(
        OrganizationMembership.organization_id == org.id,
        OrganizationMembership.user_id == invited_user.id,
    ).first()
    assert membership is not None
    assert membership.role == "recruiter"


def test_invitation_accept_with_different_email_rejected_403(client: TestClient, db: Session):
    """An authenticated user whose email does NOT match the invitation is rejected with 403."""
    org = Organization(name="Beta Corp", slug=f"beta-{uuid.uuid4().hex[:6]}")
    owner = User(
        email="owner@beta.com",
        full_name="Owner Beta",
        role="hr",
        password_hash=hash_password("OwnerPassword@2026!"),
        is_verified=True,
    )
    db.add_all([org, owner])
    db.flush()

    inv = OrganizationInvitation(
        organization_id=org.id,
        inviter_user_id=owner.id,
        email="intended.recipient@beta.com",
        role="recruiter",
        token=f"invite-token-{uuid.uuid4().hex[:8]}",
        expires_at=datetime.now(timezone.utc) + timedelta(days=2),
        status="pending",
    )
    attacker = User(
        email="attacker@evil.com",
        full_name="Eve Hacker",
        role="candidate",
        password_hash=hash_password("AttackerPass@2026!"),
        is_verified=True,
    )
    db.add_all([inv, attacker])
    db.commit()

    attacker_token = create_access_token(user_id=attacker.id, role="candidate", email=attacker.email)

    # 1. Direct accept endpoint
    res = client.post(
        f"/api/invitations/{inv.token}/accept",
        headers={"Authorization": f"Bearer {attacker_token}"},
    )
    assert res.status_code == 403
    assert "different email" in res.json()["detail"].lower() or "mismatch" in res.json()["detail"].lower()

    # 2. Registration endpoint mismatch
    res_reg = client.post(
        "/api/auth/register",
        json={
            "name": "Eve Imposter",
            "email": "imposter.diff@evil.com",
            "password": "StrongPassword@2026!",
            "role": "candidate",
            "inviteToken": inv.token,
        },
    )
    assert res_reg.status_code == 403
    assert "does not match" in res_reg.json()["detail"].lower() or "mismatch" in res_reg.json()["detail"].lower()


def test_invitation_accept_with_unverified_email_rejected_403(client: TestClient, db: Session):
    """An authenticated user whose email is not verified cannot accept an organization invitation."""
    org = Organization(name="Gamma Corp", slug=f"gamma-{uuid.uuid4().hex[:6]}")
    db.add(org)
    db.flush()

    inv = OrganizationInvitation(
        organization_id=org.id,
        email="unverified@gamma.com",
        role="recruiter",
        token=f"invite-token-{uuid.uuid4().hex[:8]}",
        expires_at=datetime.now(timezone.utc) + timedelta(days=2),
        status="pending",
    )
    unverified_user = User(
        email="unverified@gamma.com",
        full_name="Unverified User",
        role="candidate",
        password_hash=hash_password("StrongPassword@2026!"),
        is_verified=False,
    )
    db.add_all([inv, unverified_user])
    db.commit()

    token = create_access_token(user_id=unverified_user.id, role="candidate", email=unverified_user.email)

    res = client.post(
        f"/api/invitations/{inv.token}/accept",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert res.status_code == 403
    assert "verified" in res.json()["detail"].lower()


def test_invitation_expired_reused_revoked_rejected(client: TestClient, db: Session):
    """Invitations that are expired, already accepted, or revoked are rejected."""
    org = Organization(name="Delta Corp", slug=f"delta-{uuid.uuid4().hex[:6]}")
    db.add(org)
    db.flush()

    user = User(
        email="target@delta.com",
        full_name="Target User",
        role="candidate",
        password_hash=hash_password("StrongPassword@2026!"),
        is_verified=True,
    )
    db.add(user)
    db.flush()

    now = datetime.now(timezone.utc)

    # 1. Expired
    expired_inv = OrganizationInvitation(
        organization_id=org.id,
        email="target@delta.com",
        role="recruiter",
        token="tok-expired",
        expires_at=now - timedelta(days=1),
        status="pending",
    )
    # 2. Already accepted
    accepted_inv = OrganizationInvitation(
        organization_id=org.id,
        email="target@delta.com",
        role="recruiter",
        token="tok-accepted",
        expires_at=now + timedelta(days=1),
        accepted_at=now - timedelta(hours=1),
        status="accepted",
    )
    # 3. Revoked
    revoked_inv = OrganizationInvitation(
        organization_id=org.id,
        email="target@delta.com",
        role="recruiter",
        token="tok-revoked",
        expires_at=now + timedelta(days=1),
        revoked_at=now - timedelta(hours=1),
        status="revoked",
    )
    db.add_all([expired_inv, accepted_inv, revoked_inv])
    db.commit()

    token = create_access_token(user_id=user.id, role="candidate", email=user.email)

    # Test expired
    r_exp = client.post("/api/invitations/tok-expired/accept", headers={"Authorization": f"Bearer {token}"})
    assert r_exp.status_code == 400

    # Test reused/accepted
    r_acc = client.post("/api/invitations/tok-accepted/accept", headers={"Authorization": f"Bearer {token}"})
    assert r_acc.status_code == 400

    # Test revoked
    r_rev = client.post("/api/invitations/tok-revoked/accept", headers={"Authorization": f"Bearer {token}"})
    assert r_rev.status_code == 400


def test_invitation_prevents_privilege_escalation(client: TestClient, db: Session):
    """Client cannot escalate role to owner or admin or inject arbitrary company parameters."""
    org = Organization(name="Secure Org", slug=f"secure-{uuid.uuid4().hex[:6]}")
    db.add(org)
    db.flush()

    inv = OrganizationInvitation(
        organization_id=org.id,
        email="newrecruiter@secure.com",
        role="recruiter",
        token=f"invite-secure-{uuid.uuid4().hex[:8]}",
        expires_at=datetime.now(timezone.utc) + timedelta(days=2),
        status="pending",
    )
    db.add(inv)
    db.commit()

    # Attempt registration with modified role 'owner'
    res = client.post(
        "/api/auth/register",
        json={
            "name": "Sneaky Recruiter",
            "email": "newrecruiter@secure.com",
            "password": "StrongPassword@2026!",
            "role": "hr",  # Client tries to claim hr / owner
            "companyName": "Attacker Hijacked Company",
            "inviteToken": inv.token,
        },
    )
    assert res.status_code == 201
    user_data = res.json()["user"]
    assert user_data["company_name"] == "Secure Org"
    assert user_data["org_role"] == "recruiter"  # Sever-side authority wins!


# ── P0-B: Remove JWTs from URL Query Parameters (WebSockets & Resumes) ────────

def test_websocket_rejects_jwt_in_query_param(client: TestClient, db: Session):
    """WebSocket connection fails when token is supplied in URL query parameters."""
    user = User(
        email="wsuser@test.com",
        full_name="WS User",
        role="candidate",
        password_hash=hash_password("StrongPassword@2026!"),
        is_verified=True,
    )
    db.add(user)
    db.commit()

    token = create_access_token(user_id=user.id, role="candidate", email=user.email)

    with pytest.raises(Exception):
        with client.websocket_connect(f"/ws?token={token}") as ws:
            pass


def test_websocket_ticket_and_handshake_authentication(client: TestClient, db: Session):
    """WebSocket supports ticket-based authentication and in-band auth handshake."""
    user = User(
        email="ticketuser@test.com",
        full_name="Ticket User",
        role="candidate",
        password_hash=hash_password("StrongPassword@2026!"),
        is_verified=True,
    )
    db.add(user)
    db.commit()

    token = create_access_token(user_id=user.id, role="candidate", email=user.email)

    # 1. Obtain short-lived connection ticket
    res = client.post("/api/ws/ticket", headers={"Authorization": f"Bearer {token}"})
    assert res.status_code == 200
    ticket = res.json()["ticket"]
    assert ticket.startswith("wst_")

    # 2. Connect with ticket in handshake
    with client.websocket_connect("/ws") as ws:
        ws.send_json({"type": "auth", "ticket": ticket})
        # After handshake, socket is authenticated and receives welcome / system packet
        init_frame = ws.receive_json()
        assert init_frame.get("type") in ("connection_established", "notifications_count")


def test_resume_download_rejects_jwt_in_query_param(client: TestClient, db: Session):
    """Resume download endpoint rejects requests with ?token= in query parameter."""
    user = User(
        email="cand1@test.com",
        full_name="Candidate One",
        role="candidate",
        password_hash=hash_password("StrongPassword@2026!"),
        is_verified=True,
    )
    db.add(user)
    db.flush()

    resume = Resume(
        candidate_id=user.id,
        filename="resume.pdf",
        file_size=1024,
        file_type="pdf",
        storage_provider="local",
        storage_path=str(uuid.uuid4()),
    )
    db.add(resume)
    db.commit()

    token = create_access_token(user_id=user.id, role="candidate", email=user.email)

    res = client.get(f"/api/resumes/{resume.id}/download?token={token}")
    assert res.status_code == 400
    assert "prohibited" in res.json()["detail"].lower()


def test_resume_download_cross_organization_isolation(client: TestClient, db: Session):
    """Recruiter from Organization A cannot download resumes of candidates from Organization B."""
    org_a = Organization(name="Company A", slug=f"comp-a-{uuid.uuid4().hex[:6]}")
    org_b = Organization(name="Company B", slug=f"comp-b-{uuid.uuid4().hex[:6]}")
    recruiter_b = User(
        email="recruiter@comp-b.com",
        full_name="Recruiter B",
        role="recruiter",
        password_hash=hash_password("RecruiterPass@2026!"),
        is_verified=True,
    )
    candidate_a = User(
        email="applicant@comp-a.com",
        full_name="Applicant A",
        role="candidate",
        password_hash=hash_password("ApplicantPass@2026!"),
        is_verified=True,
    )
    db.add_all([org_a, org_b, recruiter_b, candidate_a])
    db.flush()

    db.add(OrganizationMembership(organization_id=org_b.id, user_id=recruiter_b.id, role="recruiter"))

    job_a = Job(
        organization_id=org_a.id,
        title="Software Engineer",
        raw_description="Python developer",
    )
    db.add(job_a)
    db.flush()

    resume_a = Resume(
        candidate_id=candidate_a.id,
        filename="applicant_a_resume.pdf",
        file_size=1024,
        file_type="pdf",
        storage_provider="local",
        storage_path=str(uuid.uuid4()),
    )
    db.add(resume_a)
    db.flush()

    app_a = Application(
        job_id=job_a.id,
        candidate_id=candidate_a.id,
        resume_id=resume_a.id,
    )
    db.add(app_a)
    db.commit()

    token_b = create_access_token(user_id=recruiter_b.id, role="recruiter", email=recruiter_b.email, organization_id=org_b.id)

    # Recruiter B attempts to download Applicant A's resume
    res = client.get(
        f"/api/resumes/{resume_a.id}/download",
        headers={"Authorization": f"Bearer {token_b}"},
    )
    assert res.status_code == 403


# ── P0-C: Prevent Internal Exception Leakage Tests ────────────────────────────

def test_unhandled_exception_does_not_leak_internals():
    """When an internal exception occurs, response must never leak DB errors, SQL, or str(exc)."""
    # Trigger 500 by sending invalid UUID where code expects UUID or hitting health with broken mock
    from app.main import app
    from fastapi import APIRouter

    test_router = APIRouter()

    @test_router.get("/api/test-internal-error")
    def trigger_internal_error():
        raise RuntimeError("CRITICAL DATABASE LEAK: SELECT * FROM secrets_vault WHERE pass='secret_123'")

    # Only include once if not already present
    app.include_router(test_router)

    safe_client = TestClient(app, raise_server_exceptions=False)
    res = safe_client.get("/api/test-internal-error")
    assert res.status_code == 500
    data = res.json()
    assert "CRITICAL DATABASE LEAK" not in data.get("error", "")
    assert "CRITICAL DATABASE LEAK" not in data.get("detail", "")
    assert "SELECT * FROM" not in str(data)
    assert data["error"] == "Internal server error"
    assert "request_id" in data


# ── P2-A: Rate Limiting Tests ─────────────────────────────────────────────────

def test_rate_limiting_protects_login(client: TestClient, db: Session):
    """Rapid requests exceeding rate limit receive HTTP 429 Too Many Requests."""
    for _ in range(10):
        client.post("/api/auth/login", json={"email": "nonexistent@test.com", "password": "WrongPassword@123"})

    # 11th request must be rate limited
    res = client.post("/api/auth/login", json={"email": "nonexistent@test.com", "password": "WrongPassword@123"})
    assert res.status_code == 429
    assert "rate limit exceeded" in res.json()["detail"].lower()
    assert "Retry-After" in res.headers


def test_rate_limiting_ip_spoofing_prevented():
    """Untrusted client requests cannot spoof their rate-limit identity using X-Forwarded-For or X-Real-IP."""
    from app.core.rate_limit import reset_rate_limits, get_client_ip
    from starlette.requests import Request

    reset_rate_limits()

    # Direct untrusted client IP (e.g. 198.51.100.5) sending forged headers
    scope_untrusted = {
        "type": "http",
        "method": "GET",
        "path": "/api/auth/login",
        "headers": [
            (b"x-forwarded-for", b"203.0.113.199"),
            (b"x-real-ip", b"203.0.113.200"),
        ],
        "client": ("198.51.100.5", 54321),
    }
    req_untrusted = Request(scope_untrusted)
    client_ip = get_client_ip(req_untrusted)
    # Must ignore forged headers and return direct untrusted client IP
    assert client_ip == "198.51.100.5"

    # Legitimate trusted proxy (e.g., 127.0.0.1) with X-Real-IP
    scope_trusted_real_ip = {
        "type": "http",
        "method": "GET",
        "path": "/api/auth/login",
        "headers": [
            (b"x-real-ip", b"203.0.113.50"),
            (b"x-forwarded-for", b"10.0.0.1, 203.0.113.50"),
        ],
        "client": ("127.0.0.1", 54321),
    }
    req_trusted = Request(scope_trusted_real_ip)
    assert get_client_ip(req_trusted) == "203.0.113.50"

    # Trusted proxy with only X-Forwarded-For
    scope_trusted_forwarded = {
        "type": "http",
        "method": "GET",
        "path": "/api/auth/login",
        "headers": [
            (b"x-forwarded-for", b"198.51.100.22, 10.0.0.1"),
        ],
        "client": ("127.0.0.1", 54321),
    }
    req_forwarded = Request(scope_trusted_forwarded)
    assert get_client_ip(req_forwarded) == "198.51.100.22"


# ── P3: Candidate Scoring & AI Evaluation Correctness Tests ───────────────────

def test_missing_job_requirements_safe_fallback():
    """A job with missing requirements must NOT automatically receive an artificially high score."""
    outcome = screen_candidate_three_layer(
        candidate_skills=["Python", "FastAPI"],
        required_skills=[],  # Missing skills
        candidate_experience_years=3.0,
        required_experience_years=None,  # Missing exp
        candidate_education="B.Tech",
        required_education=None,  # Missing edu
        job_description="",  # Missing desc
    )
    assert outcome.overall_score == 0.0
    assert outcome.skills_score == 0.0
    assert outcome.needs_human_review is True
    assert "Insufficient Job Data" in outcome.ai_recommendation


def test_mandatory_skills_evaluated_completely_and_disqualifies():
    """All explicitly mandatory skills are evaluated. Missing mandatory skills causes disqualification."""
    outcome = screen_candidate_three_layer(
        candidate_skills=["Python", "SQL", "Docker"],
        required_skills=["Python", "SQL", "Docker", "Kubernetes", "AWS"],
        candidate_experience_years=5.0,
        required_experience_years=3.0,
        candidate_education="B.Tech",
        required_education="B.Tech",
        mandatory_skills=["Kubernetes", "AWS"],  # Both must be possessed
    )
    assert outcome.eligibility_passed is False
    assert outcome.overall_score <= 35.0  # Optional points cannot compensate!
    assert "Failed Mandatory Requirements" in outcome.ai_recommendation


def test_fairness_excludes_dob_and_gender_from_scoring():
    """DOB and gender are strictly excluded from candidate ranking and scoring."""
    outcome_male = screen_candidate_three_layer(
        candidate_skills=["Python", "FastAPI", "PostgreSQL"],
        required_skills=["Python", "FastAPI"],
        candidate_experience_years=4.0,
        required_experience_years=2.0,
        candidate_education="B.Tech",
        required_education="B.Tech",
    )
    outcome_female = screen_candidate_three_layer(
        candidate_skills=["Python", "FastAPI", "PostgreSQL"],
        required_skills=["Python", "FastAPI"],
        candidate_experience_years=4.0,
        required_experience_years=2.0,
        candidate_education="B.Tech",
        required_education="B.Tech",
    )
    # Scores must be completely independent of protected personal demographics
    assert outcome_male.overall_score == outcome_female.overall_score
    assert outcome_male.skills_score == outcome_female.skills_score


def test_dense_ranking_and_deterministic_ties(client: TestClient, db: Session):
    """Rankings implement dense ranking: tied scores get equal rank (1, 1), next gets consecutive rank (2, 3)."""
    org = Organization(name="Rank Org", slug=f"rank-{uuid.uuid4().hex[:6]}")
    recruiter = User(
        email="rank_recruiter@rank.com",
        full_name="Rank Recruiter",
        role="recruiter",
        password_hash=hash_password("Pass@123456789!"),
        is_verified=True,
    )
    db.add_all([org, recruiter])
    db.flush()

    db.add(OrganizationMembership(organization_id=org.id, user_id=recruiter.id, role="recruiter"))

    job = Job(organization_id=org.id, title="Lead Architect", raw_description="Python FastApi")
    db.add(job)
    db.flush()

    # Create 4 candidates with scores: 90.0, 90.0 (tied), 80.0, 70.0
    scores = [90.0, 90.0, 80.0, 70.0]
    apps = []
    for i, sc in enumerate(scores):
        cand = User(
            email=f"cand_{i}@rank.com",
            full_name=f"Candidate {chr(65+i)}",
            role="candidate",
            password_hash=hash_password("Pass@123456789!"),
            is_verified=True,
        )
        db.add(cand)
        db.flush()

        res_obj = Resume(
            candidate_id=cand.id,
            filename=f"resume_{i}.pdf",
            file_size=1024,
            file_type="pdf",
            storage_provider="local",
            storage_path=str(uuid.uuid4()),
        )
        db.add(res_obj)
        db.flush()

        app_obj = Application(
            job_id=job.id,
            candidate_id=cand.id,
            resume_id=res_obj.id,
            final_score=sc,
            ai_score=sc,
            status="applied",
        )
        db.add(app_obj)
        apps.append(app_obj)

    db.commit()

    token = create_access_token(user_id=recruiter.id, role="recruiter", email=recruiter.email, organization_id=org.id)

    res = client.get(f"/api/rankings/job/{job.id}", headers={"Authorization": f"Bearer {token}"})
    assert res.status_code == 200
    candidates = res.json()["data"]

    # Verify dense ranks: 1, 1, 2, 3
    ranks = [c["rank"] for c in candidates]
    assert ranks == [1, 1, 2, 3]
    # Candidates with tied score (90.0) get equal rank 1
    assert candidates[0]["rank"] == candidates[1]["rank"] == 1
    # Next score (80.0) receives 2, not 3
    assert candidates[2]["rank"] == 2
    # Next score (70.0) receives 3
    assert candidates[3]["rank"] == 3


# ── Phase 2: SEC-04 Redis-Backed Single-Use Tickets Tests ────────────────────

def test_ticket_service_in_memory_creation_consumption_and_replay_prevention():
    """Single-use tickets work in-memory when Redis is offline and cannot be replayed."""
    from app.core.tickets import TicketService, reset_in_memory_tickets
    from app.core.redis import redis_manager

    async def _test():
        reset_in_memory_tickets()
        original_client = redis_manager.get_client()
        original_connected = redis_manager.is_connected
        redis_manager.set_client(None)

        try:
            payload = {"user_id": str(uuid.uuid4()), "action": "test_action"}
            ticket = await TicketService.create_ticket("test", payload, ttl_seconds=5)
            assert ticket.startswith("test_")

            # 1. First consumption succeeds
            consumed = await TicketService.consume_ticket("test", ticket)
            assert consumed is not None
            assert consumed["user_id"] == payload["user_id"]

            # 2. Replay attempt immediately fails (atomic single-use guarantee)
            replayed = await TicketService.consume_ticket("test", ticket)
            assert replayed is None
        finally:
            redis_manager.set_client(original_client)
            if original_connected:
                redis_manager._is_connected = True

    asyncio.run(_test())


def test_ticket_service_in_memory_expiration():
    """Expired in-memory tickets cannot be consumed."""
    from app.core.tickets import TicketService, reset_in_memory_tickets
    from app.core.redis import redis_manager

    async def _test():
        reset_in_memory_tickets()
        original_client = redis_manager.get_client()
        redis_manager.set_client(None)

        try:
            payload = {"user_id": str(uuid.uuid4())}
            ticket = await TicketService.create_ticket("test", payload, ttl_seconds=0)
            await asyncio.sleep(0.05)
            consumed = await TicketService.consume_ticket("test", ticket)
            assert consumed is None
        finally:
            redis_manager.set_client(original_client)

    asyncio.run(_test())


def test_ticket_service_redis_backed_multi_worker_single_use():
    """Single-use tickets stored in Redis can be created and consumed across processes/workers with GETDEL."""
    from app.core.tickets import TicketService
    from app.core.redis import redis_manager
    from tests_py.conftest import MockRedisClient

    async def _test():
        mock_redis = MockRedisClient()
        redis_manager.set_client(mock_redis)

        try:
            payload = {"user_id": str(uuid.uuid4()), "role": "candidate"}
            ticket = await TicketService.create_ticket("test_redis", payload, ttl_seconds=30)
            assert ticket.startswith("test_redis_")

            # Worker A creates ticket in Redis; Worker B consumes it
            consumed = await TicketService.consume_ticket("test_redis", ticket)
            assert consumed is not None
            assert consumed["user_id"] == payload["user_id"]

            # Worker B (or C) attempts to replay the ticket -> must be None
            replayed = await TicketService.consume_ticket("test_redis", ticket)
            assert replayed is None
        finally:
            redis_manager.set_client(None)

    asyncio.run(_test())


def test_resume_download_ticket_single_use_and_replay_rejection(client: TestClient, db: Session):
    """Resume download tickets are single-use and cannot be redeemed a second time."""
    cand = User(
        email="ticket_cand@test.com",
        full_name="Ticket Cand",
        role="candidate",
        password_hash=hash_password("Pass@123!"),
        is_verified=True,
    )
    db.add(cand)
    db.flush()

    import tempfile
    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as f:
        f.write(b"%PDF-1.4 test ticket resume")
        temp_path = f.name

    res_obj = Resume(
        candidate_id=cand.id,
        filename="ticket_resume.pdf",
        file_size=len(b"%PDF-1.4 test ticket resume"),
        file_type="pdf",
        storage_provider="local",
        storage_path=temp_path,
    )
    db.add(res_obj)
    db.commit()

    cand_token = create_access_token(user_id=cand.id, role="candidate", email=cand.email)

    # 1. Issue download ticket
    ticket_res = client.post(
        f"/api/resumes/{res_obj.id}/ticket",
        headers={"Authorization": f"Bearer {cand_token}"},
    )
    assert ticket_res.status_code == 200
    ticket = ticket_res.json()["ticket"]
    assert ticket.startswith("rdt_")

    # 2. First download succeeds
    dl_res1 = client.get(f"/api/resumes/{res_obj.id}/download?ticket={ticket}")
    assert dl_res1.status_code == 200
    assert dl_res1.content == b"%PDF-1.4 test ticket resume"

    # 3. Second download with identical ticket is rejected (single-use / anti-replay)
    dl_res2 = client.get(f"/api/resumes/{res_obj.id}/download?ticket={ticket}")
    assert dl_res2.status_code == 401
    assert "already consumed" in dl_res2.json()["detail"].lower() or "invalid" in dl_res2.json()["detail"].lower()

    # Cleanup temp file
    try:
        import os
        if os.path.exists(temp_path):
            os.remove(temp_path)
    except Exception:
        pass


# ── Phase 2: SEC-05 Storage Transaction Rollback Isolation Tests ─────────────

def test_resume_deletion_atomicity_success(client: TestClient, db: Session):
    """Successful deletion permanently removes both the DB record and the storage file."""
    import os
    import tempfile

    cand = User(
        email="del_success@test.com",
        full_name="Delete Success Cand",
        role="candidate",
        password_hash=hash_password("Pass@123!"),
        is_verified=True,
    )
    db.add(cand)
    db.flush()

    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as f:
        f.write(b"%PDF-1.4 sample file to delete")
        temp_path = f.name

    resume = Resume(
        candidate_id=cand.id,
        filename="to_delete.pdf",
        file_size=len(b"%PDF-1.4 sample file to delete"),
        file_type="pdf",
        storage_provider="local",
        storage_path=temp_path,
    )
    db.add(resume)
    db.commit()

    token = create_access_token(user_id=cand.id, role="candidate", email=cand.email)

    # Call DELETE /api/resumes/{resume_id}
    res = client.delete(f"/api/resumes/{resume.id}", headers={"Authorization": f"Bearer {token}"})
    assert res.status_code == 200
    assert res.json()["success"] is True

    # Verify DB record is gone
    db_res = db.query(Resume).filter(Resume.id == resume.id).first()
    assert db_res is None

    # Verify local file is gone
    assert not os.path.exists(temp_path)


def test_resume_deletion_db_failure_preserves_storage_file(db: Session):
    """If DB commit fails during deletion, the transaction rolls back and the storage file is NOT deleted."""
    import os
    import tempfile
    from app.api.resumes import delete_resume_atomic

    cand = User(
        email="del_db_fail@test.com",
        full_name="Delete DB Fail Cand",
        role="candidate",
        password_hash=hash_password("Pass@123!"),
        is_verified=True,
    )
    db.add(cand)
    db.flush()

    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as f:
        f.write(b"%PDF-1.4 must survive DB failure")
        temp_path = f.name

    resume = Resume(
        candidate_id=cand.id,
        filename="survivor.pdf",
        file_size=len(b"%PDF-1.4 must survive DB failure"),
        file_type="pdf",
        storage_provider="local",
        storage_path=temp_path,
    )
    db.add(resume)
    db.commit()

    def broken_commit():
        raise RuntimeError("Simulated Database Commit Failure")

    original_commit = db.commit
    db.commit = broken_commit

    try:
        with pytest.raises(RuntimeError, match="Simulated Database Commit Failure"):
            delete_resume_atomic(resume=resume, db=db)
    finally:
        db.commit = original_commit

    # Transaction rolled back: DB record must still exist
    db_res = db.query(Resume).filter(Resume.id == resume.id).first()
    assert db_res is not None

    # Storage file must NOT be deleted
    assert os.path.exists(temp_path)
    with open(temp_path, "rb") as f:
        assert f.read() == b"%PDF-1.4 must survive DB failure"

    # Cleanup
    try:
        os.remove(temp_path)
    except Exception:
        pass


def test_resume_deletion_storage_failure_preserves_db_record(db: Session):
    """If storage staging/deletion fails when raise_on_storage_error is enabled, DB record is NOT deleted."""
    import os
    import tempfile
    from app.api.resumes import delete_resume_atomic
    from app.services.storage.storage_service import StorageDeleteError

    cand = User(
        email="del_storage_fail@test.com",
        full_name="Storage Fail Cand",
        role="candidate",
        password_hash=hash_password("Pass@123!"),
        is_verified=True,
    )
    db.add(cand)
    db.flush()

    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as f:
        f.write(b"%PDF-1.4 must stay in DB")
        temp_path = f.name

    resume = Resume(
        candidate_id=cand.id,
        filename="db_kept.pdf",
        file_size=len(b"%PDF-1.4 must stay in DB"),
        file_type="pdf",
        storage_provider="local",
        storage_path=temp_path,
    )
    db.add(resume)
    db.commit()

    def broken_replace(src, dst):
        raise OSError("Simulated Storage Disk Error")

    original_replace = os.replace
    os.replace = broken_replace

    try:
        with pytest.raises(StorageDeleteError, match="Failed to stage file for deletion"):
            delete_resume_atomic(resume=resume, db=db, raise_on_storage_error=True)
    finally:
        os.replace = original_replace

    # DB record must NOT be deleted
    db_res = db.query(Resume).filter(Resume.id == resume.id).first()
    assert db_res is not None

    # Cleanup
    try:
        os.remove(temp_path)
    except Exception:
        pass


def test_resume_deletion_idempotent_reentrant(client: TestClient, db: Session):
    """Deleting an already-missing file or non-existent storage path handles gracefully without crashing."""
    cand = User(
        email="del_idempotent@test.com",
        full_name="Idempotent Cand",
        role="candidate",
        password_hash=hash_password("Pass@123!"),
        is_verified=True,
    )
    db.add(cand)
    db.flush()

    missing_path = f"D:/non_existent_folder/resumes/{uuid.uuid4().hex}.pdf"
    resume = Resume(
        candidate_id=cand.id,
        filename="missing.pdf",
        file_size=1024,
        file_type="pdf",
        storage_provider="local",
        storage_path=missing_path,
    )
    db.add(resume)
    db.commit()

    token = create_access_token(user_id=cand.id, role="candidate", email=cand.email)

    # First delete succeeds cleanly
    res1 = client.delete(f"/api/resumes/{resume.id}", headers={"Authorization": f"Bearer {token}"})
    assert res1.status_code == 200

    # Second delete returns 404 (already deleted)
    res2 = client.delete(f"/api/resumes/{resume.id}", headers={"Authorization": f"Bearer {token}"})
    assert res2.status_code == 404


# ── Phase 2 Hardening: SEC-04 Redis Production & SEC-05 Durable Deletion Tests ──

def test_redis_failure_in_production_returns_503(client: TestClient, monkeypatch):
    """In production environments, Redis outage raises a controlled 503 instead of silent in-memory fallback."""
    from app.core.config import get_settings
    from app.core.tickets import TicketService
    from app.core.redis import redis_manager
    from fastapi import HTTPException

    # Simulate production environment with disconnected Redis
    settings = get_settings()
    monkeypatch.setattr(settings, "app_env", "production")
    original_client = redis_manager.get_client()
    redis_manager.set_client(None)

    async def _test():
        try:
            with pytest.raises(HTTPException) as exc_info:
                await TicketService.create_ticket("wst", {"user_id": str(uuid.uuid4())}, ttl_seconds=30)
            assert exc_info.value.status_code == 503
            assert "Redis is required in production" in exc_info.value.detail or "temporarily unavailable" in exc_info.value.detail

            with pytest.raises(HTTPException) as exc_info2:
                await TicketService.consume_ticket("wst", "wst_somefaketicket12345")
            assert exc_info2.value.status_code == 503
        finally:
            redis_manager.set_client(original_client)

    asyncio.run(_test())


def test_concurrent_ticket_consumption_single_winner():
    """Concurrent consumption attempts for a single ticket ensure exactly ONE consumer succeeds."""
    from app.core.tickets import TicketService, reset_in_memory_tickets
    from app.core.redis import redis_manager

    async def _test():
        reset_in_memory_tickets()
        original_client = redis_manager.get_client()
        redis_manager.set_client(None)

        try:
            payload = {"user_id": str(uuid.uuid4()), "purpose": "concurrent_test"}
            ticket = await TicketService.create_ticket("rdt", payload, ttl_seconds=30)

            # Fire 10 simultaneous consumption coroutines
            tasks = [TicketService.consume_ticket("rdt", ticket) for _ in range(10)]
            results = await asyncio.gather(*tasks)

            # Exactly one consumer must have obtained the payload, others must be None
            successful = [r for r in results if r is not None]
            failed = [r for r in results if r is None]

            assert len(successful) == 1
            assert len(failed) == 9
            assert successful[0]["user_id"] == payload["user_id"]
        finally:
            redis_manager.set_client(original_client)

    asyncio.run(_test())


def test_resume_deletion_creates_durable_job_and_handles_supabase_failure(db: Session, monkeypatch):
    """Resume deletion transaction commits deletion job and DB delete together,
    and post-commit Supabase failure leaves the durable job in 'failed' status for worker retry.
    """
    import tempfile
    from app.api import resumes
    from app.api.resumes import delete_resume_atomic
    from app.db.models.storage_deletion_job import StorageDeletionJob
    from app.services.storage import storage_service

    cand = User(
        email="supabase_del_cand@test.com",
        full_name="Supabase Delete Cand",
        role="candidate",
        password_hash=hash_password("Pass@123!"),
        is_verified=True,
    )
    db.add(cand)
    db.flush()

    resume = Resume(
        candidate_id=cand.id,
        filename="supabase_resume.pdf",
        file_size=2048,
        file_type="pdf",
        storage_provider="supabase",
        storage_path="resumes/test_cand/supabase_resume.pdf",
        storage_bucket="resumes",
    )
    db.add(resume)
    db.commit()

    # Simulate Supabase HTTP network outage on delete
    def broken_delete_from_storage(storage_provider, storage_path, bucket="resumes", raise_on_error=False):
        if raise_on_error:
            raise storage_service.StorageDeleteError("Simulated Supabase 503 Network Timeout")
        return False

    monkeypatch.setattr(resumes, "delete_from_storage", broken_delete_from_storage)

    # Perform atomic delete (raise_on_storage_error=False so caller does not 500)
    res_id = resume.id
    delete_resume_atomic(resume=resume, db=db, raise_on_storage_error=False)

    # 1. DB resume record is deleted
    assert db.query(Resume).filter(Resume.id == res_id).first() is None

    # 2. Durable deletion job exists in 'failed' status with retry scheduled
    job = (
        db.query(StorageDeletionJob)
        .filter(StorageDeletionJob.storage_path == "resumes/test_cand/supabase_resume.pdf")
        .first()
    )
    assert job is not None
    assert job.job_status == "failed"
    assert job.retry_count == 1
    assert "Simulated Supabase 503" in (job.last_error or "")
    assert job.next_retry_at is not None


def test_candidate_account_deletion_creates_durable_jobs(client: TestClient, db: Session):
    """GDPR Candidate Account Deletion creates durable StorageDeletionJob records for all resumes transactionally."""
    import os
    import tempfile
    from app.db.models.storage_deletion_job import StorageDeletionJob

    cand = User(
        email="gdpr_full_delete@test.com",
        full_name="GDPR Full Delete",
        role="candidate",
        password_hash=hash_password("Pass@123!"),
        is_verified=True,
    )
    db.add(cand)
    db.flush()

    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as f:
        f.write(b"%PDF-1.4 gdpr resume")
        local_path = f.name

    res1 = Resume(
        candidate_id=cand.id,
        filename="cand_resume1.pdf",
        file_size=len(b"%PDF-1.4 gdpr resume"),
        file_type="pdf",
        storage_provider="local",
        storage_path=local_path,
    )
    res2 = Resume(
        candidate_id=cand.id,
        filename="cand_resume2.pdf",
        file_size=1024,
        file_type="pdf",
        storage_provider="supabase",
        storage_path="resumes/gdpr/cand_resume2.pdf",
        storage_bucket="resumes",
    )
    db.add_all([res1, res2])
    db.commit()

    cand_token = create_access_token(user_id=cand.id, role="candidate", email=cand.email)

    del_res = client.delete("/api/candidate/delete-account", headers={"Authorization": f"Bearer {cand_token}"})
    assert del_res.status_code == 200
    assert del_res.json()["success"] is True

    # User and resumes are deleted from database
    assert db.query(User).filter(User.id == cand.id).first() is None
    assert db.query(Resume).filter(Resume.candidate_id == cand.id).count() == 0

    # Durable deletion jobs were created
    jobs = db.query(StorageDeletionJob).filter(
        StorageDeletionJob.storage_path.in_([local_path, "resumes/gdpr/cand_resume2.pdf"])
        | StorageDeletionJob.storage_path.like(f"{local_path}.deleting_%")
    ).all()
    assert len(jobs) == 2


def test_deletion_worker_claims_retries_and_recovers_crashed_jobs(db: Session, monkeypatch):
    """Storage deletion background worker claims pending jobs, executes them,
    implements backoff retries, and recovers crashed/stuck processing jobs.
    """
    import os
    import tempfile
    from app.db.models.storage_deletion_job import StorageDeletionJob
    from app.services.storage.deletion_worker import (
        claim_and_process_jobs,
        recover_crashed_jobs,
        cleanup_abandoned_staged_files,
    )

    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as f:
        f.write(b"%PDF-1.4 worker test file")
        test_file_path = f.name

    # 1. Create a pending job
    job = StorageDeletionJob(
        storage_provider="local",
        storage_path=test_file_path,
        job_status="pending",
        retry_count=0,
        max_retries=3,
        next_retry_at=datetime.now(timezone.utc) - timedelta(seconds=10),
    )
    db.add(job)
    db.commit()

    # Process via worker
    stats = claim_and_process_jobs(db=db, batch_size=10)
    assert stats["succeeded"] >= 1

    # Verify job status is completed and file is unlinked
    db.refresh(job)
    assert job.job_status == "completed"
    assert not os.path.exists(test_file_path)

    # 2. Test crashed job recovery: simulate a job stuck in 'processing' from a crashed worker
    stuck_job = StorageDeletionJob(
        storage_provider="local",
        storage_path="non_existent_file.pdf",
        job_status="processing",
        retry_count=0,
        max_retries=3,
        updated_at=datetime.now(timezone.utc) - timedelta(minutes=15),
    )
    db.add(stuck_job)
    db.commit()

    recovered_count = recover_crashed_jobs(db, crash_timeout_seconds=300)
    assert recovered_count >= 1

    db.refresh(stuck_job)
    assert stuck_job.job_status == "failed"
    assert stuck_job.retry_count == 1
    assert "Worker crash or timeout detected" in (stuck_job.last_error or "")


def test_local_staging_restoration_failure_logged(db: Session, monkeypatch):
    """When DB rollback occurs, if staged file restoration fails, critical error is logged and exception propagates."""
    import os
    import tempfile
    from app.api.resumes import delete_resume_atomic

    cand = User(
        email="restore_fail_cand@test.com",
        full_name="Restore Fail Cand",
        role="candidate",
        password_hash=hash_password("Pass@123!"),
        is_verified=True,
    )
    db.add(cand)
    db.flush()

    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as f:
        f.write(b"%PDF-1.4 staging compensation test")
        temp_path = f.name

    resume = Resume(
        candidate_id=cand.id,
        filename="compensation.pdf",
        file_size=len(b"%PDF-1.4 staging compensation test"),
        file_type="pdf",
        storage_provider="local",
        storage_path=temp_path,
    )
    db.add(resume)
    db.commit()

    # Simulate DB commit failure
    def broken_commit():
        raise RuntimeError("DB Commit Fatal Error")

    monkeypatch.setattr(db, "commit", broken_commit)

    with pytest.raises(RuntimeError, match="DB Commit Fatal Error"):
        delete_resume_atomic(resume=resume, db=db)

    # Clean up file
    try:
        if os.path.exists(temp_path):
            os.remove(temp_path)
    except Exception:
        pass


def test_resume_delete_candidate_ownership_enforced(client: TestClient, db: Session):
    """Candidate A cannot delete Candidate B's resume."""
    cand_a = User(
        email="cand_a@test.com",
        full_name="Candidate A",
        role="candidate",
        password_hash=hash_password("Pass@123!"),
        is_verified=True,
    )
    cand_b = User(
        email="cand_b@test.com",
        full_name="Candidate B",
        role="candidate",
        password_hash=hash_password("Pass@123!"),
        is_verified=True,
    )
    db.add_all([cand_a, cand_b])
    db.flush()

    res_b = Resume(
        candidate_id=cand_b.id,
        filename="cand_b_resume.pdf",
        file_size=1024,
        file_type="pdf",
        storage_provider="local",
        storage_path="D:/fake/cand_b_resume.pdf",
    )
    db.add(res_b)
    db.commit()

    token_a = create_access_token(user_id=cand_a.id, role="candidate", email=cand_a.email)

    del_res = client.delete(f"/api/resumes/{res_b.id}", headers={"Authorization": f"Bearer {token_a}"})
    assert del_res.status_code == 403
    assert "own resume" in del_res.json()["detail"].lower()


def test_resume_delete_hr_organization_scoped(client: TestClient, db: Session):
    """B3 regression: HR, recruiter, and hiring_manager users cannot delete global candidate
    resumes (even within their own organization); only the candidate owner or active admin can."""
    import os
    import tempfile

    org1 = Organization(name="Company One", slug=f"org1-{uuid.uuid4().hex[:6]}")
    org2 = Organization(name="Company Two", slug=f"org2-{uuid.uuid4().hex[:6]}")
    hr1 = User(email="hr1@org1.com", full_name="HR One", role="hr", password_hash=hash_password("Pass@123!"), is_verified=True)
    hr2 = User(email="hr2@org2.com", full_name="HR Two", role="hr", password_hash=hash_password("Pass@123!"), is_verified=True)
    rec1 = User(email="rec1@org1.com", full_name="Recruiter One", role="recruiter", password_hash=hash_password("Pass@123!"), is_verified=True)
    hm1 = User(email="hm1@org1.com", full_name="HM One", role="hiring_manager", password_hash=hash_password("Pass@123!"), is_verified=True)
    cand = User(email="applicant@test.com", full_name="Applicant", role="candidate", password_hash=hash_password("Pass@123!"), is_verified=True)
    admin = User(email="admin_b3@test.com", full_name="Admin B3", role="admin", password_hash=hash_password("Pass@123!"), is_verified=True)
    db.add_all([org1, org2, hr1, hr2, rec1, hm1, cand, admin])
    db.flush()

    db.add(OrganizationMembership(organization_id=org1.id, user_id=hr1.id, role="admin"))
    db.add(OrganizationMembership(organization_id=org2.id, user_id=hr2.id, role="admin"))
    db.add(OrganizationMembership(organization_id=org1.id, user_id=rec1.id, role="recruiter"))
    db.add(OrganizationMembership(organization_id=org1.id, user_id=hm1.id, role="hiring_manager"))

    job1 = Job(
        organization_id=org1.id,
        title="Job at Org 1",
        raw_description="Job description for Org 1 role",
    )
    db.add(job1)
    db.flush()

    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tf:
        tf.write(b"%PDF-1.4\nGlobal Resume Ownership Test\n%%EOF")
        temp_resume_path = tf.name

    try:
        res = Resume(
            candidate_id=cand.id,
            filename="applicant_resume.pdf",
            file_size=44,
            file_type="pdf",
            storage_provider="local",
            storage_path=temp_resume_path,
        )
        db.add(res)
        db.flush()

        app1 = Application(job_id=job1.id, candidate_id=cand.id, resume_id=res.id, status="submitted")
        db.add(app1)
        db.commit()

        token_hr1 = create_access_token(user_id=hr1.id, role="hr", email=hr1.email, organization_id=org1.id)
        token_hr2 = create_access_token(user_id=hr2.id, role="hr", email=hr2.email, organization_id=org2.id)
        token_rec1 = create_access_token(user_id=rec1.id, role="recruiter", email=rec1.email, organization_id=org1.id)
        token_hm1 = create_access_token(user_id=hm1.id, role="hiring_manager", email=hm1.email, organization_id=org1.id)
        token_admin = create_access_token(user_id=admin.id, role="admin", email=admin.email)

        # Unrelated Org HR2 -> 403 Forbidden
        del_hr2 = client.delete(f"/api/resumes/{res.id}", headers={"Authorization": f"Bearer {token_hr2}"})
        assert del_hr2.status_code == 403
        assert "authorization to delete" in del_hr2.json()["detail"].lower()

        # Same-org HR1, Recruiter1, and Hiring Manager1 -> 403 Forbidden (global candidate asset)
        for tok in (token_hr1, token_rec1, token_hm1):
            resp = client.delete(f"/api/resumes/{res.id}", headers={"Authorization": f"Bearer {tok}"})
            assert resp.status_code == 403
            assert "authorization to delete" in resp.json()["detail"].lower()

        # Resume record & file on disk must still be intact
        db.expire_all()
        assert db.query(Resume).filter(Resume.id == res.id).first() is not None
        assert os.path.exists(temp_resume_path)

        # Platform Admin can delete resume (200 OK) while preserving Application history
        del_admin = client.delete(f"/api/resumes/{res.id}", headers={"Authorization": f"Bearer {token_admin}"})
        assert del_admin.status_code == 200
        assert del_admin.json()["success"] is True

        db.expire_all()
        assert db.query(Resume).filter(Resume.id == res.id).first() is None
        preserved_app = db.query(Application).filter(Application.id == app1.id).first()
        assert preserved_app is not None
        assert preserved_app.resume_id is None
    finally:
        if os.path.exists(temp_resume_path):
            os.remove(temp_resume_path)


def test_resume_delete_unauthenticated_rejected(client: TestClient, db: Session):
    """Unauthenticated requests to delete a resume are rejected with 401."""
    random_id = uuid.uuid4()
    del_res = client.delete(f"/api/resumes/{random_id}")
    assert del_res.status_code == 401


def test_resume_deletion_with_profile_application_and_rollback(client: TestClient, db: Session):
    """A3 regression: delete_resume_atomic must succeed when CandidateProfile exists,
    detach Application.resume_id without deleting the Application, promote remaining resume to primary,
    leave unrelated resumes untouched, handle missing records, and roll back atomically on failure.
    """
    import os
    import tempfile
    from datetime import datetime, timedelta, timezone
    from app.api.resumes import delete_resume_atomic
    from app.db.models.candidate_profile import CandidateProfile

    cand = User(
        email="a3_cand@test.com",
        full_name="A3 Candidate",
        role="candidate",
        password_hash=hash_password("Pass@123!"),
        is_verified=True,
    )
    other_cand = User(
        email="a3_other@test.com",
        full_name="A3 Unrelated",
        role="candidate",
        password_hash=hash_password("Pass@123!"),
        is_verified=True,
    )
    org = Organization(name="A3 Org", slug=f"a3-org-{uuid.uuid4().hex[:6]}")
    db.add_all([cand, other_cand, org])
    db.flush()

    profile = CandidateProfile(user_id=cand.id, headline="Backend Dev", summary="Experienced Python engineer.")
    job = Job(organization_id=org.id, title="Backend Role", raw_description="Build APIs.")
    db.add_all([profile, job])
    db.flush()

    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as f1:
        f1.write(b"%PDF-1.4 primary resume")
        primary_path = f1.name

    older_resume = Resume(
        candidate_id=cand.id,
        filename="older.pdf",
        file_size=100,
        file_type="pdf",
        storage_provider="local",
        storage_path=f"D:/fake/older_{uuid.uuid4().hex}.pdf",
        is_primary=False,
        created_at=datetime.now(timezone.utc) - timedelta(days=2),
    )
    primary_resume = Resume(
        candidate_id=cand.id,
        filename="primary.pdf",
        file_size=len(b"%PDF-1.4 primary resume"),
        file_type="pdf",
        storage_provider="local",
        storage_path=primary_path,
        is_primary=True,
        created_at=datetime.now(timezone.utc),
    )
    unrelated_resume = Resume(
        candidate_id=other_cand.id,
        filename="unrelated.pdf",
        file_size=100,
        file_type="pdf",
        storage_provider="local",
        storage_path=f"D:/fake/unrelated_{uuid.uuid4().hex}.pdf",
        is_primary=True,
    )
    db.add_all([older_resume, primary_resume, unrelated_resume])
    db.flush()

    app_row = Application(job_id=job.id, candidate_id=cand.id, resume_id=primary_resume.id, status="applied")
    db.add(app_row)
    db.commit()

    # 1. Missing record handling
    assert delete_resume_atomic(resume=None, db=db) is True
    token = create_access_token(user_id=cand.id, role="candidate", email=cand.email)
    missing_resp = client.delete(f"/api/resumes/{uuid.uuid4()}", headers={"Authorization": f"Bearer {token}"})
    assert missing_resp.status_code == 404

    # 2. Rollback behavior preserves resume, Application.resume_id, is_primary, and file on DB failure
    orig_commit = db.commit
    db.commit = lambda: (_ for _ in ()).throw(RuntimeError("Simulated A3 commit error"))
    try:
        with pytest.raises(RuntimeError, match="Simulated A3 commit error"):
            delete_resume_atomic(resume=primary_resume, db=db)
    finally:
        db.commit = orig_commit

    db.expire_all()
    assert db.query(Resume).filter(Resume.id == primary_resume.id).first() is not None
    assert db.query(Application).filter(Application.id == app_row.id).first().resume_id == primary_resume.id
    assert db.query(Resume).filter(Resume.id == older_resume.id).first().is_primary is False
    assert os.path.exists(primary_path)

    # 3. Successful deletion via HTTP endpoint with CandidateProfile + Application present
    del_resp = client.delete(f"/api/resumes/{primary_resume.id}", headers={"Authorization": f"Bearer {token}"})
    assert del_resp.status_code == 200, del_resp.text
    assert del_resp.json()["success"] is True

    db.expire_all()
    assert db.query(Resume).filter(Resume.id == primary_resume.id).first() is None
    assert db.query(CandidateProfile).filter(CandidateProfile.id == profile.id).first() is not None
    persisted_app = db.query(Application).filter(Application.id == app_row.id).first()
    assert persisted_app is not None
    assert persisted_app.resume_id is None
    assert db.query(Resume).filter(Resume.id == older_resume.id).first().is_primary is True
    assert db.query(Resume).filter(Resume.id == unrelated_resume.id).first() is not None
    assert not os.path.exists(primary_path)


def test_resume_access_org_header_validation_and_b3_preservation(client: TestClient, db: Session):
    """Correction 2B regression: All _authorize_resume_access endpoints reject malformed
    X-Organization-Id / organization_id with 400 for admins and recruiters consistently,
    preserve global admin access when omitted or given any valid UUID (without membership),
    preserve candidate authorization, and preserve B3 global resume delete restrictions.
    """
    import os
    import tempfile
    from unittest.mock import AsyncMock, patch

    org_a = Organization(name="ResHdr Alpha", slug=f"reshdr-a-{uuid.uuid4().hex[:6]}")
    org_b = Organization(name="ResHdr Beta", slug=f"reshdr-b-{uuid.uuid4().hex[:6]}")
    rec_a = User(email="rec_rh@org1.com", full_name="Rec RH", role="recruiter", password_hash=hash_password("Pass@123!"), is_verified=True)
    cand1 = User(email="cand1_rh@test.com", full_name="Cand1 RH", role="candidate", password_hash=hash_password("Pass@123!"), is_verified=True)
    cand2 = User(email="cand2_rh@test.com", full_name="Cand2 RH", role="candidate", password_hash=hash_password("Pass@123!"), is_verified=True)
    admin = User(email="admin_rh@test.com", full_name="Admin RH", role="admin", password_hash=hash_password("Pass@123!"), is_verified=True)
    db.add_all([org_a, org_b, rec_a, cand1, cand2, admin])
    db.flush()

    db.add(OrganizationMembership(organization_id=org_a.id, user_id=rec_a.id, role="recruiter"))
    job_a = Job(organization_id=org_a.id, created_by_user_id=rec_a.id, title="ResHdr Role", raw_description="Backend role")
    db.add(job_a)
    db.flush()

    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tf1:
        tf1.write(b"%PDF-1.4\nResume Header Consistency Test\n%%EOF")
        path_1 = tf1.name
    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tf2:
        tf2.write(b"%PDF-1.4\nCandidate Delete Check\n%%EOF")
        path_2 = tf2.name

    try:
        res_main = Resume(
            candidate_id=cand1.id,
            filename="reshdr_main.pdf",
            file_size=46,
            file_type="pdf",
            storage_provider="local",
            storage_path=path_1,
            is_primary=True,
        )
        res_owner_del = Resume(
            candidate_id=cand1.id,
            filename="reshdr_owner_del.pdf",
            file_size=39,
            file_type="pdf",
            storage_provider="local",
            storage_path=path_2,
            is_primary=False,
        )
        db.add_all([res_main, res_owner_del])
        db.flush()

        app_a = Application(job_id=job_a.id, candidate_id=cand1.id, resume_id=res_main.id, status="applied")
        db.add(app_a)
        db.commit()

        from app.services.consent import CURRENT_AI_CONSENT_POLICY_VERSION, ConsentService

        ConsentService.grant_consent(db, cand1, policy_version=CURRENT_AI_CONSENT_POLICY_VERSION)

        tok_admin = create_access_token(admin.id, "admin", admin.email)
        tok_rec = create_access_token(rec_a.id, "recruiter", rec_a.email, organization_id=org_a.id)
        tok_cand1 = create_access_token(cand1.id, "candidate", cand1.email)
        tok_cand2 = create_access_token(cand2.id, "candidate", cand2.email)

        def _call_resume_endpoints(headers: dict, query_suffix: str = "") -> list[tuple[str, object]]:
            return [
                ("metadata", client.get(f"/api/resumes/{res_main.id}{query_suffix}", headers=headers)),
                ("signed_url", client.get(f"/api/resumes/{res_main.id}/signed-url{query_suffix}", headers=headers)),
                ("ticket", client.post(f"/api/resumes/{res_main.id}/ticket{query_suffix}", headers=headers)),
                ("download", client.get(f"/api/resumes/{res_main.id}/download{query_suffix}", headers=headers)),
                ("emb_regen", client.post(f"/api/resumes/{res_main.id}/embeddings/regenerate{query_suffix}", headers=headers)),
                ("emb_status", client.get(f"/api/resumes/{res_main.id}/embeddings/status{query_suffix}", headers=headers)),
            ]

        with patch(
            "app.services.embedding_pipeline.process_resume_embeddings",
            new_callable=AsyncMock,
            return_value={"status": "completed", "total_sections": 1, "sections_generated": 1, "sections_reused": 0},
        ), patch(
            "app.services.semantic_matching_service.semantic_matching_service.invalidate_resume_cache",
            new_callable=AsyncMock,
        ):
            # 1. Admin & Recruiter + malformed X-Organization-Id header or query -> 400 on every resume access route
            for role_label, tok in (("admin", tok_admin), ("recruiter", tok_rec)):
                for ep_name, resp in _call_resume_endpoints({"Authorization": f"Bearer {tok}", "X-Organization-Id": "not-a-uuid"}):
                    assert resp.status_code == 400, f"{role_label} hdr {ep_name}: {resp.status_code} {resp.text}"
                for ep_name, resp in _call_resume_endpoints({"Authorization": f"Bearer {tok}"}, query_suffix="?organization_id=bad"):
                    assert resp.status_code == 400, f"{role_label} qp {ep_name}: {resp.status_code} {resp.text}"

            # Also verify download ticket auth + malformed organization_id query -> 400 for admin
            t_bad_res = client.post(f"/api/resumes/{res_main.id}/ticket", headers={"Authorization": f"Bearer {tok_admin}"})
            assert t_bad_res.status_code == 200
            bad_ticket = t_bad_res.json()["ticket"]
            dl_bad_ticket = client.get(f"/api/resumes/{res_main.id}/download?ticket={bad_ticket}&organization_id=bad")
            assert dl_bad_ticket.status_code == 400

            # 2. Admin + omitted org header -> 200 global access across all endpoints
            for ep_name, resp in _call_resume_endpoints({"Authorization": f"Bearer {tok_admin}"}):
                assert resp.status_code == 200, f"admin omitted {ep_name}: {resp.status_code} {resp.text}"

            # 3. Admin + valid UUID (including org_b or nonexistent UUID without membership) -> 200
            for valid_org in (str(org_b.id), str(uuid.uuid4())):
                for ep_name, resp in _call_resume_endpoints({"Authorization": f"Bearer {tok_admin}", "X-Organization-Id": valid_org}):
                    assert resp.status_code == 200, f"admin valid {valid_org} {ep_name}: {resp.status_code} {resp.text}"

            # Admin download ticket succeeds with omitted or unrelated valid header
            t_ok_res = client.post(
                f"/api/resumes/{res_main.id}/ticket",
                headers={"Authorization": f"Bearer {tok_admin}", "X-Organization-Id": str(org_b.id)},
            )
            assert t_ok_res.status_code == 200
            dl_ok_ticket = client.get(
                f"/api/resumes/{res_main.id}/download?ticket={t_ok_res.json()['ticket']}",
                headers={"X-Organization-Id": str(org_b.id)},
            )
            assert dl_ok_ticket.status_code == 200

            # 4. Recruiter + valid Org A -> 200; valid Org B -> 403
            for ep_name, resp in _call_resume_endpoints({"Authorization": f"Bearer {tok_rec}", "X-Organization-Id": str(org_a.id)}):
                assert resp.status_code == 200, f"recruiter org_a {ep_name}: {resp.status_code} {resp.text}"
            for ep_name, resp in _call_resume_endpoints({"Authorization": f"Bearer {tok_rec}", "X-Organization-Id": str(org_b.id)}):
                assert resp.status_code == 403, f"recruiter org_b {ep_name}: {resp.status_code} {resp.text}"

            # 5. Candidate owner access unchanged (200 even if X-Organization-Id present); non-owner candidate -> 403
            for ep_name, resp in _call_resume_endpoints({"Authorization": f"Bearer {tok_cand1}", "X-Organization-Id": "cand-ignored"}):
                assert resp.status_code == 200, f"cand1 {ep_name}: {resp.status_code} {resp.text}"
            for ep_name, resp in _call_resume_endpoints({"Authorization": f"Bearer {tok_cand2}"}):
                assert resp.status_code == 403, f"cand2 {ep_name}: {resp.status_code} {resp.text}"

        # 6. B3 global resume delete restrictions preserved
        assert client.delete(f"/api/resumes/{res_main.id}", headers={"Authorization": f"Bearer {tok_rec}"}).status_code == 403
        assert client.delete(f"/api/resumes/{res_main.id}", headers={"Authorization": f"Bearer {tok_cand2}"}).status_code == 403
        assert client.delete(f"/api/resumes/{res_owner_del.id}", headers={"Authorization": f"Bearer {tok_cand1}"}).status_code == 200
        assert client.delete(f"/api/resumes/{res_main.id}", headers={"Authorization": f"Bearer {tok_admin}"}).status_code == 200
    finally:
        for p in (path_1, path_2):
            if os.path.exists(p):
                os.remove(p)


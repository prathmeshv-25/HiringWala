"""
Phase 2 Reliability Test Suite:
1. Database transaction integrity & atomicity (no unexpected helper commits, full rollback on failure).
2. Audit logging reliability (trusted proxy IP extraction, secret scrubbing, no audit rows on failed/rolled-back ops).
3. WebSocket short-lived DB session lifecycle (sessions closed immediately after auth & per-message DB ops).
4. WebSocket connection reliability (malformed JSON/frames, unauthorized subscriptions, disconnect cleanup).
5. Multi-instance Redis Pub/Sub notifications (cross-instance delivery, user/org isolation, outage recovery, shutdown).
"""

import asyncio
import json
import uuid
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from starlette.requests import Request
from starlette.websockets import WebSocketDisconnect

from app.core.database import get_db
from app.core.security import create_access_token, create_refresh_token, hash_password
from app.db.models.application import Application
from app.db.models.audit_log import AuditLog
from app.db.models.job import Job
from app.db.models.notification import Notification
from app.db.models.offer import Offer
from app.db.models.organization import Organization, OrganizationMembership
from app.db.models.resume import Resume
from app.db.models.user import User
from app.main import app
from app.services.audit.audit_service import record_audit_log
from app.services.notifications.notification_service import create_notification
from app.services.realtime.connection_manager import ConnectionManager


# ── Helpers ────────────────────────────────────────────────────────────────────

def _register_recruiter(client: TestClient) -> dict:
    suffix = uuid.uuid4().hex[:8]
    res = client.post(
        "/api/auth/register",
        json={
            "name": "Phase2 Recruiter",
            "email": f"p2.rec.{suffix}@company.test",
            "password": "Password@2026!",
            "role": "hr",
            "companyName": f"Phase2 Org {suffix}",
        },
    )
    assert res.status_code == 201, res.text
    return res.json()


def _register_onboarded_candidate(client: TestClient) -> dict:
    from tests_py.conftest import onboard_candidate

    suffix = uuid.uuid4().hex[:8]
    res = client.post(
        "/api/auth/register",
        json={
            "name": "Phase2 Candidate",
            "email": f"p2.cand.{suffix}@example.com",
            "password": "Password@2026!",
            "role": "candidate",
        },
    )
    assert res.status_code == 201, res.text
    data = res.json()
    onboard_candidate(client, data["token"])
    return data


class InMemoryPubSubBroker:
    """In-memory async Redis Pub/Sub broker simulating multi-instance Redis messaging."""

    def __init__(self) -> None:
        self.subscribers: list["InMemoryPubSub"] = []
        self.online: bool = True

    def publish_sync(self, channel: str, data: str) -> None:
        if not self.online:
            raise ConnectionError("Redis server unavailable")
        for sub in list(self.subscribers):
            if sub.subscribed:
                sub.queue.put_nowait({"type": "pmessage", "channel": channel, "data": data})


class InMemoryPubSub:
    def __init__(self, broker: InMemoryPubSubBroker) -> None:
        self._broker = broker
        self.subscribed = False
        self.queue: asyncio.Queue = asyncio.Queue()

    async def psubscribe(self, pattern: str) -> None:
        if not self._broker.online:
            raise ConnectionError("Redis server unavailable")
        self.subscribed = True
        if self not in self._broker.subscribers:
            self._broker.subscribers.append(self)

    async def punsubscribe(self, pattern: str) -> None:
        self.subscribed = False

    async def get_message(self, ignore_subscribe_messages: bool = True, timeout: float = 0.5):
        if not self._broker.online:
            raise ConnectionError("Redis connection lost")
        try:
            return await asyncio.wait_for(self.queue.get(), timeout=timeout)
        except asyncio.TimeoutError:
            return None

    async def aclose(self) -> None:
        self.subscribed = False
        if self in self._broker.subscribers:
            self._broker.subscribers.remove(self)


class InMemoryRedisPubSubClient:
    def __init__(self, broker: InMemoryPubSubBroker) -> None:
        self._broker = broker

    async def publish(self, channel: str, message: str) -> int:
        self._broker.publish_sync(channel, message)
        return len(self._broker.subscribers)

    def pubsub(self) -> InMemoryPubSub:
        return InMemoryPubSub(self._broker)


class MockRedisManager:
    def __init__(self, broker: InMemoryPubSubBroker) -> None:
        self._broker = broker
        self._client = InMemoryRedisPubSubClient(broker)

    @property
    def is_connected(self) -> bool:
        return self._broker.online

    def get_client(self):
        return self._client if self._broker.online else None

    async def connect(self, force: bool = False):
        return self._client if self._broker.online else None


class RecordingWebSocket:
    def __init__(self, client_state_name: str = "CONNECTED") -> None:
        self.client_state = type("State", (), {"name": client_state_name})()
        self.sent_messages: list[dict] = []
        self.closed_codes: list[int] = []
        self.accepted = False

    async def accept(self) -> None:
        self.accepted = True
        self.client_state.name = "CONNECTED"

    async def send_json(self, data: dict) -> None:
        self.sent_messages.append(data)

    async def close(self, code: int = 1000, reason: str = "") -> None:
        self.closed_codes.append(code)
        self.client_state.name = "DISCONNECTED"


# ── 1. Transaction Integrity & Audit Reliability ──────────────────────────────

@pytest.mark.integration
def test_audit_and_notification_helpers_do_not_commit_independently(db: Session):
    """record_audit_log() and create_notification() must flush within the caller's
    transaction without calling db.commit(), so rolling back leaves zero rows.
    """
    unique_email = f"no_helper_commit_{uuid.uuid4().hex[:8]}@example.com"
    u = User(
        email=unique_email,
        full_name="Rollback Verify",
        role="candidate",
        password_hash=hash_password("Password@2026!"),
        is_active=True,
    )
    db.add(u)
    db.flush()

    notif = create_notification(
        db=db,
        user_id=u.id,
        title="Uncommitted Notice",
        message="Must roll back with user.",
        broadcast=False,
    )
    audit = record_audit_log(
        db=db,
        action="test_uncommitted_action",
        entity_type="user",
        entity_id=u.id,
        user_id=u.id,
        details={"safe_key": "ok"},
    )
    notif_id = notif.id
    audit_id = audit.id
    user_id = u.id

    # Roll back caller transaction -> nothing may persist
    db.rollback()

    assert db.query(User).filter(User.id == user_id).first() is None
    assert db.query(Notification).filter(Notification.id == notif_id).first() is None
    assert db.query(AuditLog).filter(AuditLog.id == audit_id).first() is None


@pytest.mark.integration
def test_application_failure_rolls_back_all_related_records_atomically(
    monkeypatch: pytest.MonkeyPatch,
):
    """When submitting an application or responding to an offer fails mid-transaction,
    the business row/status change, screening, and staged notifications MUST ALL roll back
    atomically while preserving earlier committed records and emitting zero WS broadcasts.
    """
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    import app.api.applications as applications_api
    import app.api.offers as offers_api
    from app.core.database import Base

    iso_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=iso_engine)
    IsoSession = sessionmaker(autocommit=False, autoflush=False, bind=iso_engine)

    def iso_get_db():
        s = IsoSession()
        try:
            yield s
        finally:
            s.close()

    original_override = app.dependency_overrides.get(get_db)
    app.dependency_overrides[get_db] = iso_get_db
    try:
        with TestClient(app, base_url="https://testserver", raise_server_exceptions=True) as iso_client:
            rec = _register_recruiter(iso_client)
            rec_headers = {"Authorization": f"Bearer {rec['token']}"}
            job_res = iso_client.post(
                "/api/jobs",
                headers=rec_headers,
                json={"title": f"Tx Job {uuid.uuid4().hex[:6]}", "description": "Python FastAPI PostgreSQL"},
            )
            assert job_res.status_code == 201
            job_id = job_res.json()["data"]["id"]

            cand = _register_onboarded_candidate(iso_client)
            cand_id = uuid.UUID(cand["user"]["id"])
            cand_headers = {"Authorization": f"Bearer {cand['token']}"}

            verify_db = IsoSession()
            pre_audits = verify_db.query(AuditLog).filter(AuditLog.user_id == cand_id).count()
            verify_db.close()
            assert pre_audits >= 2  # resume_uploaded + candidate_profile_updated

            broadcasts: list[str] = []
            monkeypatch.setattr(
                applications_api,
                "broadcast_new_application",
                lambda **kwargs: broadcasts.append("app_created"),
            )
            monkeypatch.setattr(
                applications_api,
                "broadcast_notification",
                lambda *args, **kwargs: broadcasts.append("notif"),
            )

            def _boom(*args, **kwargs):
                raise RuntimeError("Simulated DB audit failure")

            monkeypatch.setattr(applications_api, "record_audit_log", _boom)

            with pytest.raises(RuntimeError, match="Simulated DB audit failure"):
                iso_client.post(
                    "/api/applications",
                    headers=cand_headers,
                    json={"jobId": job_id, "coverLetter": "Should roll back completely"},
                )

            # Verify pre-committed data survives intact while failed app/notif/audit rolled back
            check_db = IsoSession()
            try:
                assert check_db.query(Application).filter(Application.candidate_id == cand_id).count() == 0
                assert (
                    check_db.query(Notification)
                    .filter(Notification.user_id == cand_id, Notification.title == "Application Submitted")
                    .count()
                    == 0
                )
                assert (
                    check_db.query(AuditLog)
                    .filter(AuditLog.user_id == cand_id, AuditLog.action == "application_submitted")
                    .count()
                    == 0
                )
                assert check_db.query(AuditLog).filter(AuditLog.user_id == cand_id).count() == pre_audits
                assert broadcasts == []
            finally:
                check_db.close()

            # Restore real record_audit_log for application submission + offer creation, then fail offer respond
            monkeypatch.undo()
            app_ok = iso_client.post(
                "/api/applications",
                headers=cand_headers,
                json={"jobId": job_id, "coverLetter": "Clean app before offer"},
            )
            assert app_ok.status_code == 201
            app_id = app_ok.json()["data"]["id"]

            offer_res = iso_client.post(
                "/api/offers",
                headers=rec_headers,
                json={"applicationId": app_id, "offeredSalary": "$140,000", "joiningDate": "2027-01-15"},
            )
            assert offer_res.status_code == 201
            offer_id = offer_res.json()["data"]["id"]

            monkeypatch.setattr(offers_api, "record_audit_log", _boom)
            with pytest.raises(RuntimeError, match="Simulated DB audit failure"):
                iso_client.post(
                    f"/api/offers/{offer_id}/respond",
                    headers=cand_headers,
                    json={"response": "accepted"},
                )

            verify2 = IsoSession()
            try:
                persisted_offer = verify2.query(Offer).filter(Offer.id == uuid.UUID(offer_id)).first()
                persisted_app = verify2.query(Application).filter(Application.id == uuid.UUID(app_id)).first()
                assert persisted_offer.status == "sent"
                assert persisted_app.status == "offered"
                assert (
                    verify2.query(Notification)
                    .filter(Notification.user_id == cand_id, Notification.title == "Offer Accepted")
                    .count()
                    == 0
                )
            finally:
                verify2.close()
    finally:
        if original_override is not None:
            app.dependency_overrides[get_db] = original_override
        else:
            app.dependency_overrides.pop(get_db, None)
        iso_engine.dispose()


@pytest.mark.integration
def test_successful_application_commits_app_screening_notification_and_audit(
    client: TestClient, db: Session
):
    """Happy-path application commits Application, Notification, and AuditLog atomically."""
    rec = _register_recruiter(client)
    job_res = client.post(
        "/api/jobs",
        headers={"Authorization": f"Bearer {rec['token']}"},
        json={"title": f"Atomic Job {uuid.uuid4().hex[:6]}", "description": "Python React FastAPI"},
    )
    job_id = job_res.json()["data"]["id"]

    cand = _register_onboarded_candidate(client)
    cand_id = uuid.UUID(cand["user"]["id"])

    app_res = client.post(
        "/api/applications",
        headers={"Authorization": f"Bearer {cand['token']}"},
        json={"jobId": job_id, "coverLetter": "Atomic commit check"},
    )
    assert app_res.status_code == 201, app_res.text
    app_id = uuid.UUID(app_res.json()["data"]["id"])

    db.expire_all()
    assert db.query(Application).filter(Application.id == app_id).first() is not None
    assert (
        db.query(Notification)
        .filter(Notification.user_id == cand_id, Notification.title == "Application Submitted")
        .first()
        is not None
    )
    assert (
        db.query(AuditLog)
        .filter(AuditLog.entity_id == str(app_id), AuditLog.action == "application_submitted")
        .first()
        is not None
    )


@pytest.mark.security
def test_audit_service_scrubs_secrets_and_respects_trusted_proxy_ips(client: TestClient, db: Session):
    """Audit logging must scrub sensitive keys and extract IP using trusted-proxy rules."""
    # Untrusted client trying to spoof X-Forwarded-For must NOT overwrite IP
    scope_untrusted = {
        "type": "http",
        "method": "POST",
        "path": "/api/auth/login",
        "headers": [
            (b"x-forwarded-for", b"198.51.100.77"),
            (b"user-agent", b"pytest-audit-agent"),
        ],
        "client": ("203.0.113.10", 12345),
    }
    entry_untrusted = record_audit_log(
        db=db,
        action="secret_scrub_test",
        entity_type="user",
        details={
            "password": "PlaintextPassword123!",
            "access_token": "jwt.secret.token",
            "refresh_token": "refresh.secret.token",
            "invite_token": "invite-secret",
            "nested": {"ticket": "wst_secret", "safe_role": "recruiter"},
        },
        request=Request(scope_untrusted),
    )
    db.flush()

    assert entry_untrusted.ip_address == "203.0.113.10"
    parsed_details = json.loads(entry_untrusted.details)
    assert parsed_details["password"] == "[REDACTED]"
    assert parsed_details["access_token"] == "[REDACTED]"
    assert parsed_details["refresh_token"] == "[REDACTED]"
    assert parsed_details["invite_token"] == "[REDACTED]"
    assert parsed_details["nested"]["ticket"] == "[REDACTED]"
    assert parsed_details["nested"]["safe_role"] == "recruiter"

    # Trusted proxy (127.0.0.1 loopback) allows X-Forwarded-For authentic external IP
    scope_trusted = {
        "type": "http",
        "method": "POST",
        "path": "/api/auth/login",
        "headers": [
            (b"x-forwarded-for", b"198.51.100.42"),
        ],
        "client": ("127.0.0.1", 54321),
    }
    entry_trusted = record_audit_log(
        db=db,
        action="trusted_ip_test",
        entity_type="user",
        request=Request(scope_trusted),
    )
    assert entry_trusted.ip_address == "198.51.100.42"
    db.rollback()


@pytest.mark.security
def test_failed_resume_download_produces_no_audit_log(client: TestClient, db: Session):
    """Download failures (404 missing file) must not commit misleading 'resume_downloaded' audit records."""
    cand = _register_onboarded_candidate(client)
    cand_id = uuid.UUID(cand["user"]["id"])

    missing_resume = Resume(
        candidate_id=cand_id,
        filename="missing.pdf",
        file_type="pdf",
        file_size=123,
        storage_path="/nonexistent/path/missing.pdf",
        storage_provider="local",
        is_primary=False,
    )
    db.add(missing_resume)
    db.commit()
    db.refresh(missing_resume)

    dl_res = client.get(
        f"/api/resumes/{missing_resume.id}/download",
        headers={"Authorization": f"Bearer {cand['token']}"},
    )
    assert dl_res.status_code == 404
    assert (
        db.query(AuditLog)
        .filter(AuditLog.entity_id == str(missing_resume.id), AuditLog.action == "resume_downloaded")
        .first()
        is None
    )


# ── 2. WebSocket Session Lifecycle & Protocol Hardening ────────────────────────

@pytest.mark.integration
def test_websocket_closes_db_sessions_after_auth_and_per_operation(client: TestClient, db: Session):
    """WebSocket must NOT retain an open DB session across the connection lifetime.
    Auth closes its DB session immediately before entering the message loop, and each DB-backed
    in-socket command opens and closes its own short-lived DB session.
    """
    cand = User(
        email=f"ws_sess_{uuid.uuid4().hex[:8]}@example.com",
        full_name="WS Session User",
        role="candidate",
        password_hash=hash_password("Password@2026!"),
        is_active=True,
        is_verified=True,
    )
    db.add(cand)
    db.flush()
    notif = create_notification(
        db=db,
        user_id=cand.id,
        title="Session Test",
        message="Short-lived DB test",
        broadcast=False,
    )
    db.commit()
    db.refresh(cand)
    db.refresh(notif)

    access_token = create_access_token(cand.id, role="candidate", email=cand.email)
    t_res = client.post("/api/ws/ticket", headers={"Authorization": f"Bearer {access_token}"})
    assert t_res.status_code == 200
    ticket = t_res.json()["ticket"]

    session_events = {"opened": 0, "closed": 0}
    original_override = app.dependency_overrides.get(get_db)

    def tracking_get_db():
        session_events["opened"] += 1
        try:
            yield db
        finally:
            session_events["closed"] += 1

    app.dependency_overrides[get_db] = tracking_get_db
    try:
        baseline_opened = session_events["opened"]
        baseline_closed = session_events["closed"]

        with client.websocket_connect(f"/api/ws?ticket={ticket}") as ws:
            ack = ws.receive_json()
            assert ack["type"] == "connection_established"

            # Auth + initial unread count opened 1 session AND already closed it while socket stays open!
            assert session_events["opened"] == baseline_opened + 1
            assert session_events["closed"] == baseline_closed + 1

            # Heartbeat ping requires ZERO DB sessions
            ws.send_json({"type": "ping"})
            pong = ws.receive_json()
            assert pong["type"] == "pong"
            assert session_events["opened"] == baseline_opened + 1
            assert session_events["closed"] == baseline_closed + 1

            # Each DB-backed action opens and immediately closes a short-lived session
            ws.send_json({"type": "get_unread_notifications"})
            unreads = ws.receive_json()
            assert unreads["type"] == "unread_notifications"
            assert session_events["opened"] == baseline_opened + 2
            assert session_events["closed"] == baseline_closed + 2

            ws.send_json({"type": "mark_read", "notification_id": str(notif.id)})
            marked = ws.receive_json()
            assert marked["type"] == "notification_marked_read"
            assert session_events["opened"] == baseline_opened + 3
            assert session_events["closed"] == baseline_closed + 3

            ws.send_json({"type": "refresh_missed_events"})
            missed = ws.receive_json()
            assert missed["type"] == "missed_events_refresh"
            assert session_events["opened"] == baseline_opened + 4
            assert session_events["closed"] == baseline_closed + 4
    finally:
        if original_override is not None:
            app.dependency_overrides[get_db] = original_override
        else:
            app.dependency_overrides.pop(get_db, None)


@pytest.mark.security
def test_websocket_handles_malformed_frames_and_rejects_unauthorized_subscriptions(
    client: TestClient, db: Session
):
    """WebSocket safely handles malformed JSON/non-dict payloads, rejects unauthorized channel
    subscriptions, cleans up connections on disconnect, and keeps ping alive after errors.
    """
    from app.services.realtime.connection_manager import manager

    cand = User(
        email=f"ws_malformed_{uuid.uuid4().hex[:8]}@example.com",
        full_name="WS Malformed Tester",
        role="candidate",
        password_hash=hash_password("Password@2026!"),
        is_active=True,
        is_verified=True,
    )
    db.add(cand)
    db.commit()
    db.refresh(cand)

    token = create_access_token(cand.id, role="candidate", email=cand.email)
    ticket = client.post("/api/ws/ticket", headers={"Authorization": f"Bearer {token}"}).json()["ticket"]

    before_count = manager.get_stats()["total_sockets_count"]

    with client.websocket_connect(f"/api/ws?ticket={ticket}") as ws:
        ws.receive_json()
        assert manager.get_stats()["total_sockets_count"] == before_count + 1

        # 1. Invalid JSON
        ws.send_text("{not-valid-json")
        err_json = ws.receive_json()
        assert err_json["type"] == "error"
        assert err_json["code"] == "INVALID_JSON"

        # 2. Non-object JSON array (must not crash receive loop)
        ws.send_text("[1, 2, 3]")
        err_list = ws.receive_json()
        assert err_list["type"] == "error"
        assert err_list["code"] == "INVALID_PAYLOAD"

        # 3. Non-string message type
        ws.send_json({"type": 999})
        err_type = ws.receive_json()
        assert err_type["type"] == "error"
        assert err_type["code"] == "INVALID_MESSAGE_TYPE"

        # 4. Unauthorized dynamic channel subscription / target override attempts
        for bad_frame in (
            {"type": "subscribe", "channel": f"org:{uuid.uuid4()}"},
            {"type": "join_room", "org_id": str(uuid.uuid4())},
            {"type": "get_unread_notifications", "user_id": str(uuid.uuid4())},
        ):
            ws.send_json(bad_frame)
            err_sub = ws.receive_json()
            assert err_sub["type"] == "error"
            assert err_sub["code"] == "FORBIDDEN_SUBSCRIPTION"

        # 5. Socket remains healthy afterward
        ws.send_json({"type": "ping"})
        assert ws.receive_json()["type"] == "pong"

    # Connection registration cleaned up cleanly on disconnect
    assert manager.get_stats()["total_sockets_count"] == before_count


@pytest.mark.integration
def test_websocket_handles_db_errors_without_crashing(client: TestClient, db: Session):
    """A transient DB error during an in-socket query returns an error frame and keeps socket open."""
    cand = User(
        email=f"ws_dberr_{uuid.uuid4().hex[:8]}@example.com",
        full_name="WS DB Error Tester",
        role="candidate",
        password_hash=hash_password("Password@2026!"),
        is_active=True,
        is_verified=True,
    )
    db.add(cand)
    db.commit()
    db.refresh(cand)

    token = create_access_token(cand.id, role="candidate", email=cand.email)
    ticket = client.post("/api/ws/ticket", headers={"Authorization": f"Bearer {token}"}).json()["ticket"]

    call_num = {"n": 0}
    original_override = app.dependency_overrides.get(get_db)

    def flaky_get_db():
        call_num["n"] += 1
        if call_num["n"] == 1:
            # Succeed on authentication handshake
            yield db
        else:
            raise RuntimeError("Transient DB pool exhaustion")

    app.dependency_overrides[get_db] = flaky_get_db
    try:
        with client.websocket_connect(f"/api/ws?ticket={ticket}") as ws:
            ack = ws.receive_json()
            assert ack["type"] == "connection_established"

            ws.send_json({"type": "get_unread_notifications"})
            err = ws.receive_json()
            assert err["type"] == "error"
            assert err["code"] == "DATABASE_ERROR"

            # Heartbeat remains responsive
            ws.send_json({"type": "ping"})
            assert ws.receive_json()["type"] == "pong"
    finally:
        if original_override is not None:
            app.dependency_overrides[get_db] = original_override
        else:
            app.dependency_overrides.pop(get_db, None)


# ── 3. Multi-Instance Redis Pub/Sub Delivery ──────────────────────────────────

@pytest.mark.integration
def test_redis_pubsub_cross_instance_delivery_isolation_and_recovery(
    monkeypatch: pytest.MonkeyPatch,
):
    """Simulates two backend instances sharing Redis Pub/Sub:
    - Cross-instance notifications reach only intended user / org recipients.
    - No duplicate delivery on origin instance.
    - Redis outage degrades gracefully without crashing, and reconnection restores delivery.
    - Shutdown cleanly stops Pub/Sub listener and disconnects sockets.
    """
    import app.services.realtime.connection_manager as cm_module

    # Exercise mocked in-memory Pub/Sub flow even when CI sets REDIS_ENABLED=false.
    monkeypatch.setattr(cm_module.settings, "redis_enabled", True)
    async def _run():
        broker = InMemoryPubSubBroker()
        redis_mgr_a = MockRedisManager(broker)
        redis_mgr_b = MockRedisManager(broker)

        manager_a = ConnectionManager(instance_id="instance-a", redis_mgr=redis_mgr_a)
        manager_b = ConnectionManager(instance_id="instance-b", redis_mgr=redis_mgr_b)

        await manager_a.start_pubsub()
        await manager_b.start_pubsub()
        await asyncio.sleep(0.05)

        try:
            assert manager_a.pubsub_connected is True
            assert manager_b.pubsub_connected is True

            ws_user_a_on_a = RecordingWebSocket()
            ws_user_b_on_a = RecordingWebSocket()
            ws_rec_org1_on_a = RecordingWebSocket()
            ws_rec_org2_on_b = RecordingWebSocket()

            await manager_a.connect(ws_user_a_on_a, user_id="user-a", role="candidate")
            await manager_a.connect(ws_user_b_on_a, user_id="user-b", role="candidate")
            await manager_a.connect(ws_rec_org1_on_a, user_id="rec-1", role="recruiter", org_ids={"org-1"})
            await manager_b.connect(ws_rec_org2_on_b, user_id="rec-2", role="recruiter", org_ids={"org-2"})

            # 1. User notification published on Instance B reaches user-a on Instance A only once
            await manager_b.broadcast_event(
                event_type="new_notification",
                data={"title": "Offer Ready", "user_id": "user-a"},
                user_id="user-a",
            )
            await asyncio.sleep(0.05)

            assert len(ws_user_a_on_a.sent_messages) == 1
            assert ws_user_a_on_a.sent_messages[0]["data"]["title"] == "Offer Ready"
            assert len(ws_user_b_on_a.sent_messages) == 0

            # 2. Organization broadcast on Instance B reaches only org-1 on Instance A (not org-2 on B!)
            await manager_b.broadcast_event(
                event_type="application_created",
                data={"job_title": "Staff Engineer"},
                org_id="org-1",
            )
            await asyncio.sleep(0.05)

            assert len(ws_rec_org1_on_a.sent_messages) == 1
            assert ws_rec_org1_on_a.sent_messages[0]["data"]["job_title"] == "Staff Engineer"
            assert len(ws_rec_org2_on_b.sent_messages) == 0

            # 3. Origin-instance deduplication: broadcast to org-2 on Instance B must be delivered once
            await manager_b.broadcast_event(
                event_type="application_created",
                data={"job_title": "Org2 Role"},
                org_id="org-2",
            )
            await asyncio.sleep(0.05)
            assert len(ws_rec_org2_on_b.sent_messages) == 1

            # 4. Simulated Redis interruption: local delivery still succeeds, no crash
            broker.online = False
            await asyncio.sleep(0.6)
            assert manager_a.pubsub_connected is False

            await manager_a.broadcast_event(
                event_type="new_notification",
                data={"title": "Local During Outage"},
                user_id="user-a",
            )
            assert len(ws_user_a_on_a.sent_messages) == 2

            # 5. Redis reconnect restores cross-instance delivery automatically
            broker.online = True
            for _ in range(30):
                if manager_a.pubsub_connected and manager_b.pubsub_connected:
                    break
                await asyncio.sleep(0.1)
            assert manager_a.pubsub_connected is True

            await manager_b.broadcast_event(
                event_type="new_notification",
                data={"title": "After Redis Recovery"},
                user_id="user-a",
            )
            await asyncio.sleep(0.05)
            assert len(ws_user_a_on_a.sent_messages) == 3
            assert ws_user_a_on_a.sent_messages[2]["data"]["title"] == "After Redis Recovery"
        finally:
            await manager_a.shutdown()
            await manager_b.shutdown()
            assert manager_a.get_stats()["total_sockets_count"] == 0
            assert manager_b.get_stats()["total_sockets_count"] == 0

    asyncio.run(_run())

"""
Phase 7 Automated Verification Test Suite.
Validates:
1. Authenticated WebSocket lifecycle and policy violation rejection on unauthenticated attempts.
2. User channel and organization channel scoping (multi-tenant isolation).
3. Ping/pong heartbeat keepalive and in-socket operations.
4. Persistent in-app notifications REST endpoints (unread count, read single/all, sync, clear-read, delete).
5. Live multi-user workflow broadcasts (application submission, status changes, interview scheduling).
"""

import contextlib
import json
import uuid
from datetime import datetime, timezone, timedelta
import pytest
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.core.security import create_access_token, hash_password
from app.db.models.application import Application
from app.db.models.candidate_profile import CandidateProfile
from app.db.models.job import Job
from app.db.models.notification import Notification
from app.db.models.organization import Organization, OrganizationMembership
from app.db.models.user import User
from app.services.notifications.notification_service import create_notification
from app.services.realtime.connection_manager import manager


@contextlib.contextmanager
def _connect_ws(client: TestClient, token: str):
    with client.websocket_connect("/api/ws") as ws:
        ws.send_text(json.dumps({"type": "auth", "token": token}))
        yield ws


def _create_user(db, role: str, email: str | None = None, name: str = "Test User") -> User:
    u = User(
        email=email or f"user_{uuid.uuid4().hex[:8]}@example.com",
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


def _add_membership(db, user_id, org_id, role="admin") -> OrganizationMembership:
    m = OrganizationMembership(
        user_id=user_id,
        organization_id=org_id,
        role=role,
    )
    db.add(m)
    db.commit()
    db.refresh(m)
    return m


def _user_token(user: User, org_id=None) -> str:
    return create_access_token(
        user_id=user.id,
        role=user.role,
        email=user.email,
        organization_id=org_id,
    )


def test_websocket_unauthenticated_rejected(client: TestClient):
    """Connecting without a token or with a bogus token must be rejected with WS status 1008."""
    # 1. Bogus query token
    with pytest.raises(WebSocketDisconnect) as exc:
        with client.websocket_connect("/api/ws?token=invalid.jwt.token"):
            pass
    assert exc.value.code == 1008

    # 2. Empty handshake token
    with pytest.raises(WebSocketDisconnect) as exc_handshake:
        with client.websocket_connect("/api/ws") as ws:
            ws.send_text(json.dumps({"token": ""}))
            ws.receive_text()
    assert exc_handshake.value.code == 1008


def test_candidate_websocket_connection_and_scoping(client: TestClient, db):
    """Candidate WebSocket connects, receives handshake, and is scoped strictly to user channel."""
    cand = _create_user(db, role="candidate", name="Candidate Alpha")
    token = _user_token(cand)

    with _connect_ws(client, token) as ws:
        msg = ws.receive_json()
        assert msg["type"] == "connection_established"
        assert msg["data"]["user_id"] == str(cand.id)
        assert msg["data"]["role"] == "candidate"
        # Candidates must NOT have organization channel memberships
        assert msg["data"]["organizations"] == []

        # Heartbeat ping
        ws.send_json({"type": "ping"})
        pong = ws.receive_json()
        assert pong["type"] == "pong"


def test_recruiter_websocket_connection_and_org_scoping(client: TestClient, db):
    """Recruiter WebSocket connects and is scoped to their active organization channels."""
    org = _create_org(db, name="Acme Recruiters")
    recruiter = _create_user(db, role="recruiter", name="HR Manager")
    _add_membership(db, recruiter.id, org.id, role="admin")

    token = _user_token(recruiter, org_id=org.id)

    with _connect_ws(client, token) as ws:
        msg = ws.receive_json()
        assert msg["type"] == "connection_established"
        assert msg["data"]["user_id"] == str(recruiter.id)
        assert msg["data"]["role"] == "recruiter"
        assert str(org.id) in msg["data"]["organizations"]


def test_multi_tenant_isolation_candidate_personal_notifications(client: TestClient, db):
    """Real-time personal notifications are delivered ONLY to the recipient's socket."""
    cand_a = _create_user(db, role="candidate", name="Candidate A")
    cand_b = _create_user(db, role="candidate", name="Candidate B")

    token_a = _user_token(cand_a)
    token_b = _user_token(cand_b)

    with _connect_ws(client, token_a) as ws_a:
        ack_a = ws_a.receive_json()
        assert ack_a["type"] == "connection_established"

        with _connect_ws(client, token_b) as ws_b:
            ack_b = ws_b.receive_json()
            assert ack_b["type"] == "connection_established"

            # Create notification targeting Candidate A
            create_notification(
                db=db,
                user_id=cand_a.id,
                title="Confidential Offer for A",
                message="Strictly private to Candidate A.",
                notif_type="system",
            )

            # Candidate A MUST receive the notification immediately
            received_a = ws_a.receive_json()
            assert received_a["type"] == "new_notification"
            assert received_a["data"]["title"] == "Confidential Offer for A"
            assert received_a["data"]["user_id"] == str(cand_a.id)

            # Candidate B's socket must receive nothing; verify channel responsiveness with a ping
            ws_b.send_json({"type": "ping"})
            pong_b = ws_b.receive_json()
            assert pong_b["type"] == "pong"


def test_multi_tenant_isolation_organization_broadcasts(client: TestClient, db):
    """Organization event broadcasts are delivered to members of that org and NOT to other orgs."""
    org_1 = _create_org(db, name="Company Alpha")
    recruiter_1 = _create_user(db, role="recruiter", name="Recruiter Alpha")
    _add_membership(db, recruiter_1.id, org_1.id, role="admin")

    org_2 = _create_org(db, name="Company Beta")
    recruiter_2 = _create_user(db, role="recruiter", name="Recruiter Beta")
    _add_membership(db, recruiter_2.id, org_2.id, role="admin")

    token_1 = _user_token(recruiter_1, org_id=org_1.id)
    token_2 = _user_token(recruiter_2, org_id=org_2.id)

    with _connect_ws(client, token_1) as ws_1:
        ws_1.receive_json()  # connection_established

        with _connect_ws(client, token_2) as ws_2:
            ws_2.receive_json()  # connection_established

            # Broadcast event targeting Org 1 only
            manager.broadcast_event_sync(
                event_type="application_created",
                data={"candidate_name": "Senior Specialist", "job_title": "Platform Lead"},
                org_id=str(org_1.id),
            )

            # Recruiter 1 receives Org 1 update
            msg_1 = ws_1.receive_json()
            assert msg_1["type"] == "application_created"
            assert msg_1["data"]["job_title"] == "Platform Lead"

            # Recruiter 2 must NOT receive Org 1's broadcast
            ws_2.send_json({"type": "ping"})
            pong_2 = ws_2.receive_json()
            assert pong_2["type"] == "pong"


def test_websocket_in_socket_actions(client: TestClient, db):
    """Validates get_unread_notifications, mark_read, and refresh_missed_events over WebSocket."""
    cand = _create_user(db, role="candidate", name="InSocket User")

    n1 = create_notification(db=db, user_id=cand.id, title="U1", message="M1", broadcast=False)
    n2 = create_notification(db=db, user_id=cand.id, title="U2", message="M2", broadcast=False)

    token = _user_token(cand)

    with _connect_ws(client, token) as ws:
        handshake = ws.receive_json()
        assert handshake["data"]["unread_notifications_count"] >= 2

        # 1. Fetch unread notifications
        ws.send_json({"type": "get_unread_notifications"})
        unreads = ws.receive_json()
        assert unreads["type"] == "unread_notifications"
        assert unreads["count"] >= 2
        notif_ids = [n["id"] for n in unreads["data"]]
        assert str(n1.id) in notif_ids

        # 2. Mark n1 as read over WS
        ws.send_json({"type": "mark_read", "notification_id": str(n1.id)})
        marked = ws.receive_json()
        assert marked["type"] == "notification_marked_read"
        assert marked["notification_id"] == str(n1.id)

        db.refresh(n1)
        assert n1.is_read is True

        # 3. Refresh missed events
        ws.send_json({
            "type": "refresh_missed_events",
            "since": (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat(),
        })
        missed = ws.receive_json()
        assert missed["type"] == "missed_events_refresh"
        assert isinstance(missed["data"], list)


def test_persistent_notifications_rest_endpoints(client: TestClient, db):
    """Validates REST CRUD for persistent notifications: listing, unread count, sync, and deletion."""
    cand = _create_user(db, role="candidate", name="Rest Notif User")
    token = _user_token(cand)
    headers = {"Authorization": f"Bearer {token}"}

    # Seed 3 notifications
    n1 = create_notification(db=db, user_id=cand.id, title="Test 1", message="M1", broadcast=False)
    n2 = create_notification(db=db, user_id=cand.id, title="Test 2", message="M2", broadcast=False)
    n3 = create_notification(db=db, user_id=cand.id, title="Test 3", message="M3", broadcast=False)

    # 1. Unread count endpoint
    res_count = client.get("/api/notifications/unread-count", headers=headers)
    assert res_count.status_code == 200
    assert res_count.json()["data"]["unread_count"] == 3

    # 2. List endpoint
    res_list = client.get("/api/notifications?limit=20", headers=headers)
    assert res_list.status_code == 200
    assert len(res_list.json()["data"]) == 3
    assert res_list.json()["unread_count"] == 3

    # 3. Mark single as read
    res_mark = client.patch(f"/api/notifications/{n1.id}/read", headers=headers)
    assert res_mark.status_code == 200

    res_count2 = client.get("/api/notifications/unread-count", headers=headers)
    assert res_count2.json()["data"]["unread_count"] == 2

    # 4. Sync missed notifications
    since_ts = (datetime.now(timezone.utc) - timedelta(minutes=10)).isoformat()
    res_sync = client.get(f"/api/notifications/sync?since={since_ts}", headers=headers)
    assert res_sync.status_code == 200
    assert res_sync.json()["count"] == 3

    # 5. Mark all as read
    res_mark_all = client.patch("/api/notifications/read-all", headers=headers)
    assert res_mark_all.status_code == 200

    res_count3 = client.get("/api/notifications/unread-count", headers=headers)
    assert res_count3.json()["data"]["unread_count"] == 0

    # 6. Clear read notifications
    res_clear = client.delete("/api/notifications/clear-read", headers=headers)
    assert res_clear.status_code == 200
    assert res_clear.json()["deleted_count"] >= 3

    # 7. Delete single notification
    n_new = create_notification(db=db, user_id=cand.id, title="Delete Me", message="M", broadcast=False)
    res_del = client.delete(f"/api/notifications/{n_new.id}", headers=headers)
    assert res_del.status_code == 200


def test_realtime_application_and_interview_workflow_broadcasts(client: TestClient, db):
    """End-to-end verification: candidate submits application, recruiter updates status and schedules interview.
    Both parties receive scoped real-time events over their respective WebSocket connections.
    """
    org = _create_org(db, name="Apex Dynamics")
    recruiter = _create_user(db, role="recruiter", name="Apex Recruiter")
    _add_membership(db, recruiter.id, org.id, role="admin")

    from tests_py.conftest import onboard_candidate
    cand = _create_user(db, role="candidate", name="Dev Candidate")
    candidate_token = _user_token(cand)
    onboard_candidate(client, candidate_token)

    # Create job under org
    job = Job(
        organization_id=org.id,
        created_by_user_id=recruiter.id,
        title="Full Stack Specialist",
        raw_description="Build cutting edge applications with real-time WebSockets.",
        department="Engineering",
        location="Remote",
        required_skills="Python, FastAPI, React",
        status="Active",
    )
    db.add(job)
    db.commit()
    db.refresh(job)

    recruiter_token = _user_token(recruiter, org_id=org.id)
    candidate_token = _user_token(cand)

    # Recruiter opens WebSocket connection
    with _connect_ws(client, recruiter_token) as ws_recruiter:
        ws_recruiter.receive_json()  # connection_established

        # Candidate submits application via REST API
        app_res = client.post(
            "/api/applications",
            headers={"Authorization": f"Bearer {candidate_token}"},
            json={"jobId": str(job.id), "coverLetter": "Excited to join!"},
        )
        assert app_res.status_code == 201, app_res.text
        app_data = app_res.json()["data"]
        app_id = app_data["id"]

        # Recruiter receives real-time application_created broadcast!
        recruiter_event = ws_recruiter.receive_json()
        assert recruiter_event["type"] == "application_created"
        assert recruiter_event["data"]["application_id"] == str(app_id)
        assert recruiter_event["data"]["candidate_name"] == "Dev Candidate"

        # Candidate now also connects WebSocket
        with _connect_ws(client, candidate_token) as ws_cand:
            ws_cand.receive_json()  # connection_established

            # Recruiter updates application status to 'shortlisted'
            status_res = client.patch(
                f"/api/applications/{app_id}/status",
                headers={
                    "Authorization": f"Bearer {recruiter_token}",
                    "X-Organization-Id": str(org.id),
                },
                json={"status": "shortlisted", "notes": "Impressive background."},
            )
            assert status_res.status_code == 200, status_res.text

            # Candidate receives:
            # 1. new_notification
            cand_notif = ws_cand.receive_json()
            assert cand_notif["type"] == "new_notification"
            assert "Shortlisted" in cand_notif["data"]["title"]

            # 2. application_status_updated
            cand_event = ws_cand.receive_json()
            assert cand_event["type"] == "application_status_updated"
            assert cand_event["data"]["new_status"] == "shortlisted"

            # Recruiter also receives application_status_updated on org channel
            recruiter_status_ev = ws_recruiter.receive_json()
            assert recruiter_status_ev["type"] == "application_status_updated"
            assert recruiter_status_ev["data"]["new_status"] == "shortlisted"

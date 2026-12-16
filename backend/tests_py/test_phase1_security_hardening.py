"""
Phase 1 Critical Security Hardening Regression Suite.

Covers:
- Task 3: Async JWT revocation enforcement (distributed Redis check inside async handlers),
  strict access-token-only enforcement (refresh/expired/malformed rejection), and
  fail-closed behavior on Redis outages for both Resumes and WebSockets.
- Task 4: Single-use, user-bound WebSocket ticket authentication, replay/expiry rejection,
  and raw refresh-token rejection.
"""

import json
import tempfile
import uuid
from datetime import timedelta
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from starlette.websockets import WebSocketDisconnect

from app.core.config import get_settings
from app.core.redis import redis_manager
from app.core.security import (
    _LOCAL_REVOKED_TOKENS,
    _REVOKED_TOKENS,
    create_access_token,
    create_refresh_token,
    hash_password,
    revoke_token_async,
)
from app.core.tickets import TicketService, reset_in_memory_tickets
from app.db.models.resume import Resume
from app.db.models.user import User


def _make_candidate_with_resume(db: Session) -> tuple[User, Resume, str]:
    cand = User(
        email=f"sec_cand_{uuid.uuid4().hex[:8]}@example.com",
        full_name="Security Test Candidate",
        role="candidate",
        password_hash=hash_password("StrongPass@2026!"),
        is_active=True,
        is_verified=True,
    )
    db.add(cand)
    db.flush()

    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as f:
        f.write(b"%PDF-1.4\nSecurity test resume content")
        path = f.name

    resume = Resume(
        candidate_id=cand.id,
        filename="sec_resume.pdf",
        file_type="pdf",
        file_size=38,
        storage_provider="local",
        storage_path=path,
    )
    db.add(resume)
    db.commit()
    db.refresh(cand)
    db.refresh(resume)
    return cand, resume, path


def _cleanup_file(path: str) -> None:
    import os
    try:
        if path and os.path.exists(path):
            os.remove(path)
    except Exception:
        pass


@pytest.mark.security
def test_resume_download_enforces_async_redis_revocation_and_access_token_only(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
):
    """Task 3: Resume download must check Redis revocation asynchronously (even when local cache is cold),
    reject refresh/expired/malformed tokens, and fail closed (503) if Redis is offline in strict mode.
    """
    cand, resume, temp_path = _make_candidate_with_resume(db)
    try:
        access_token = create_access_token(cand.id, role="candidate", email=cand.email)
        refresh_token = create_refresh_token(cand.id, role="candidate", email=cand.email)
        expired_token = create_access_token(
            cand.id, role="candidate", email=cand.email, expires_delta=timedelta(seconds=-30)
        )

        # 1. Valid access token succeeds
        ok_res = client.get(
            f"/api/resumes/{resume.id}/download",
            headers={"Authorization": f"Bearer {access_token}"},
        )
        assert ok_res.status_code == 200

        # 2. Refresh token MUST be rejected
        ref_res = client.get(
            f"/api/resumes/{resume.id}/download",
            headers={"Authorization": f"Bearer {refresh_token}"},
        )
        assert ref_res.status_code == 401
        assert "refresh" in ref_res.json()["detail"].lower()

        # 3. Expired token MUST be rejected
        exp_res = client.get(
            f"/api/resumes/{resume.id}/download",
            headers={"Authorization": f"Bearer {expired_token}"},
        )
        assert exp_res.status_code == 401
        assert "expired" in exp_res.json()["detail"].lower()

        # 4. Malformed token MUST be rejected
        bad_res = client.get(
            f"/api/resumes/{resume.id}/download",
            headers={"Authorization": "Bearer not.a.valid.jwt"},
        )
        assert bad_res.status_code == 401

        # 5. Distributed revocation: revoke via logout, wipe local node cache, Redis must still block download
        logout_res = client.post(
            "/api/auth/logout",
            headers={"Authorization": f"Bearer {access_token}"},
        )
        assert logout_res.status_code == 200
        _LOCAL_REVOKED_TOKENS.clear()
        _REVOKED_TOKENS.clear()

        revoked_res = client.get(
            f"/api/resumes/{resume.id}/download",
            headers={"Authorization": f"Bearer {access_token}"},
        )
        assert revoked_res.status_code == 401
        assert "revoked" in revoked_res.json()["detail"].lower()

        # 6. Redis outage in production strict mode must fail closed with 503 (never silently allow)
        fresh_token = create_access_token(cand.id, role="candidate", email=cand.email)
        settings = get_settings()
        monkeypatch.setattr(settings, "app_env", "production")
        monkeypatch.setattr(settings, "auth_strict_revocation", True)
        redis_manager.set_client(None)

        outage_res = client.get(
            f"/api/resumes/{resume.id}/download",
            headers={"Authorization": f"Bearer {fresh_token}"},
        )
        assert outage_res.status_code == 503
    finally:
        _cleanup_file(temp_path)


@pytest.mark.security
def test_websocket_enforces_async_revocation_access_only_and_strict_redis(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
):
    """Task 3: WebSocket auth must enforce async Redis revocation, reject refresh/expired/malformed tokens,
    and fail closed (never authenticate) if Redis is offline in production.
    """
    import asyncio

    cand = User(
        email=f"ws_sec_{uuid.uuid4().hex[:8]}@example.com",
        full_name="WS Security User",
        role="candidate",
        password_hash=hash_password("StrongPass@2026!"),
        is_active=True,
        is_verified=True,
    )
    db.add(cand)
    db.commit()
    db.refresh(cand)

    access_token = create_access_token(cand.id, role="candidate", email=cand.email)
    refresh_token = create_refresh_token(cand.id, role="candidate", email=cand.email)
    expired_token = create_access_token(
        cand.id, role="candidate", email=cand.email, expires_delta=timedelta(seconds=-30)
    )

    # 1. Valid access token in handshake succeeds
    with client.websocket_connect("/api/ws") as ws:
        ws.send_text(json.dumps({"type": "auth", "token": access_token}))
        ack = ws.receive_json()
        assert ack["type"] == "connection_established"

    # 2. Refresh token in handshake rejected (1008)
    with pytest.raises(WebSocketDisconnect) as exc_ref:
        with client.websocket_connect("/api/ws") as ws:
            ws.send_text(json.dumps({"type": "auth", "token": refresh_token}))
            ws.receive_text()
    assert exc_ref.value.code == 1008

    # 3. Refresh token in query param rejected (1008)
    with pytest.raises(WebSocketDisconnect) as exc_qref:
        with client.websocket_connect(f"/api/ws?token={refresh_token}"):
            pass
    assert exc_qref.value.code == 1008

    # 4. Expired access token rejected (1008)
    with pytest.raises(WebSocketDisconnect) as exc_exp:
        with client.websocket_connect("/api/ws") as ws:
            ws.send_text(json.dumps({"type": "auth", "token": expired_token}))
            ws.receive_text()
    assert exc_exp.value.code == 1008

    # 5. Malformed token rejected (1008)
    with pytest.raises(WebSocketDisconnect) as exc_bad:
        with client.websocket_connect("/api/ws") as ws:
            ws.send_text(json.dumps({"type": "auth", "token": "malformed.token"}))
            ws.receive_text()
    assert exc_bad.value.code == 1008

    # 6. Distributed Redis revocation enforced (even with cold local cache!)
    asyncio.run(revoke_token_async(access_token))
    _LOCAL_REVOKED_TOKENS.clear()
    _REVOKED_TOKENS.clear()

    with pytest.raises(WebSocketDisconnect) as exc_rev:
        with client.websocket_connect("/api/ws") as ws:
            ws.send_text(json.dumps({"type": "auth", "token": access_token}))
            ws.receive_text()
    assert exc_rev.value.code == 1008

    # 7. Redis outage in production strict mode must NOT allow WS authentication
    fresh_token = create_access_token(cand.id, role="candidate", email=cand.email)
    settings = get_settings()
    monkeypatch.setattr(settings, "app_env", "production")
    monkeypatch.setattr(settings, "auth_strict_revocation", True)
    redis_manager.set_client(None)

    with pytest.raises(WebSocketDisconnect) as exc_outage:
        with client.websocket_connect("/api/ws") as ws:
            ws.send_text(json.dumps({"type": "auth", "token": fresh_token}))
            ws.receive_text()
    assert exc_outage.value.code == 1011


@pytest.mark.security
def test_ws_ticket_lifecycle_single_use_and_rejection(
    client: TestClient, db: Session
):
    """Task 4: Valid POST /api/ws/ticket tickets connect cleanly, are single-use,
    enforce ticket prefix boundaries, and reject invalid/reused/refresh-token auth.
    """
    import asyncio

    reset_in_memory_tickets()

    cand = User(
        email=f"ws_tkt_{uuid.uuid4().hex[:8]}@example.com",
        full_name="WS Ticket User",
        role="candidate",
        password_hash=hash_password("StrongPass@2026!"),
        is_active=True,
        is_verified=True,
    )
    db.add(cand)
    db.commit()
    db.refresh(cand)

    access_token = create_access_token(cand.id, role="candidate", email=cand.email)
    refresh_token = create_refresh_token(cand.id, role="candidate", email=cand.email)

    # 1. Unauthenticated / refresh-token callers cannot mint WS tickets
    assert client.post("/api/ws/ticket").status_code == 401
    assert (
        client.post(
            "/api/ws/ticket",
            headers={"Authorization": f"Bearer {refresh_token}"},
        ).status_code
        == 401
    )

    # 2. Valid ticket issuance + query-param WS connection + ping/pong
    t1_res = client.post(
        "/api/ws/ticket",
        headers={"Authorization": f"Bearer {access_token}"},
    )
    assert t1_res.status_code == 200
    t1_body = t1_res.json()
    assert t1_body["success"] is True
    assert t1_body["expires_in"] == 30
    ticket1 = t1_body["ticket"]
    assert ticket1.startswith("wst_")

    with client.websocket_connect(f"/api/ws?ticket={ticket1}") as ws:
        ack = ws.receive_json()
        assert ack["type"] == "connection_established"
        assert ack["data"]["user_id"] == str(cand.id)
        ws.send_text(json.dumps({"type": "ping"}))
        pong = ws.receive_json()
        assert pong["type"] == "pong"

    # 3. Reusing consumed ticket (query param or in-band) is rejected (1008)
    with pytest.raises(WebSocketDisconnect) as exc_replay_q:
        with client.websocket_connect(f"/api/ws?ticket={ticket1}"):
            pass
    assert exc_replay_q.value.code == 1008

    with pytest.raises(WebSocketDisconnect) as exc_replay_msg:
        with client.websocket_connect("/api/ws") as ws:
            ws.send_text(json.dumps({"type": "auth", "ticket": ticket1}))
            ws.receive_text()
    assert exc_replay_msg.value.code == 1008

    # 4. In-band ticket authentication works for a fresh ticket too
    t2_res = client.post(
        "/api/ws/ticket",
        headers={"Authorization": f"Bearer {access_token}"},
    )
    ticket2 = t2_res.json()["ticket"]
    with client.websocket_connect("/api/ws") as ws:
        ws.send_text(json.dumps({"type": "auth", "ticket": ticket2}))
        ack2 = ws.receive_json()
        assert ack2["type"] == "connection_established"
        assert ack2["data"]["user_id"] == str(cand.id)

    # 5. Invalid, empty, and cross-prefix (rdt_) tickets are rejected (1008)
    for bad_url in (
        "/api/ws?ticket=",
        "/api/ws?ticket=wst_forged_invalid_ticket",
        "/api/ws?ticket=arbitrary_unprefixed_value",
    ):
        with pytest.raises(WebSocketDisconnect) as exc_bad:
            with client.websocket_connect(bad_url):
                pass
        assert exc_bad.value.code == 1008

    rdt_ticket = asyncio.run(
        TicketService.create_ticket("rdt", {"user_id": str(cand.id)}, ttl_seconds=30)
    )
    with pytest.raises(WebSocketDisconnect) as exc_cross_prefix:
        with client.websocket_connect(f"/api/ws?ticket={rdt_ticket}"):
            pass
    assert exc_cross_prefix.value.code == 1008

    # 6. Raw refresh tokens cannot authenticate WS either via query or handshake
    with pytest.raises(WebSocketDisconnect) as exc_ref_q:
        with client.websocket_connect(f"/api/ws?token={refresh_token}"):
            pass
    assert exc_ref_q.value.code == 1008

    with pytest.raises(WebSocketDisconnect) as exc_ref_m:
        with client.websocket_connect("/api/ws") as ws:
            ws.send_text(json.dumps({"type": "auth", "token": refresh_token}))
            ws.receive_text()
    assert exc_ref_m.value.code == 1008


@pytest.mark.security
def test_ws_ticket_expired_user_binding_and_redis_outage(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
):
    """Task 4: Expired tickets and tickets for deactivated users are rejected (1008),
    and production Redis outages fail closed for ticket issuance/consumption.
    """
    import asyncio
    import time

    reset_in_memory_tickets()

    cand = User(
        email=f"ws_exp_{uuid.uuid4().hex[:8]}@example.com",
        full_name="WS Expiry User",
        role="candidate",
        password_hash=hash_password("StrongPass@2026!"),
        is_active=True,
        is_verified=True,
    )
    db.add(cand)
    db.commit()
    db.refresh(cand)

    # 1. Expired ticket (1s TTL elapsed) is rejected with 1008
    exp_ticket = asyncio.run(
        TicketService.create_ticket("wst", {"user_id": str(cand.id)}, ttl_seconds=1)
    )
    time.sleep(1.15)
    with pytest.raises(WebSocketDisconnect) as exc_exp:
        with client.websocket_connect(f"/api/ws?ticket={exp_ticket}"):
            pass
    assert exc_exp.value.code == 1008

    # 2. Ticket bound to a now-deactivated user is rejected with 1008
    bound_ticket = asyncio.run(
        TicketService.create_ticket("wst", {"user_id": str(cand.id)}, ttl_seconds=30)
    )
    cand.is_active = False
    db.commit()
    with pytest.raises(WebSocketDisconnect) as exc_inactive:
        with client.websocket_connect(f"/api/ws?ticket={bound_ticket}"):
            pass
    assert exc_inactive.value.code == 1008

    # Reactivate for Redis outage check
    cand.is_active = True
    db.commit()
    valid_ticket = asyncio.run(
        TicketService.create_ticket("wst", {"user_id": str(cand.id)}, ttl_seconds=30)
    )
    access_token = create_access_token(cand.id, role="candidate", email=cand.email)

    # 3. Redis outage in production fails closed on ticket minting and WS consumption
    settings = get_settings()
    monkeypatch.setattr(settings, "app_env", "production")
    monkeypatch.setattr(settings, "auth_strict_revocation", True)
    redis_manager.set_client(None)

    mint_outage = client.post(
        "/api/ws/ticket",
        headers={"Authorization": f"Bearer {access_token}"},
    )
    assert mint_outage.status_code == 503

    with pytest.raises(WebSocketDisconnect) as exc_ws_outage:
        with client.websocket_connect(f"/api/ws?ticket={valid_ticket}"):
            pass
    assert exc_ws_outage.value.code == 1011


"""
Phase 3, Step 2.1 Audit Fix Regression Tests.

Covers:
1. Multi-organization HR context resolution (`get_current_recruiter_membership` & `resolve_active_recruiter_membership`).
2. Signed URL response headers on `/api/auth/login` and `/api/auth/refresh` (and middleware preservation).
3. Platform-admin explicit organization scoping across `/api/recruiter/candidates` & candidate avatar endpoints.
4. Local avatar cache staleness prevention (monotonic `?v=` versioning & `no-store, no-cache, must-revalidate`).
5. Malformed `job_id` filter validation (`400`) on `GET /api/recruiter/candidates`.
"""

from __future__ import annotations

import io
import uuid
from datetime import datetime, timezone

from fastapi.testclient import TestClient
import httpx
from PIL import Image
import pytest
from sqlalchemy.orm import Session

from app.core.rate_limit import reset_rate_limits
from app.core.security import create_access_token, create_refresh_token, hash_password
from app.db.models.application import Application
from app.db.models.job import Job
from app.db.models.organization import Organization, OrganizationMembership
from app.db.models.user import User
from app.services.storage import storage_service


def _img_bytes(color: tuple[int, int, int] = (20, 100, 220)) -> bytes:
    img = Image.new("RGB", (120, 120), color)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


class _StubSyncClient:
    def __init__(self, handler):
        self._handler = handler

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def post(self, url: str, content=None, json=None, headers=None):
        return self._handler("POST", url, json=json, content=content, headers=headers)


@pytest.fixture(autouse=True)
def reset_state(monkeypatch, tmp_path):
    reset_rate_limits()
    monkeypatch.setattr(storage_service.settings, "storage_dir", str(tmp_path))
    monkeypatch.setattr(storage_service.settings, "app_env", "testing")
    monkeypatch.setattr(storage_service.settings, "supabase_url", None)
    monkeypatch.setattr(storage_service.settings, "supabase_service_role_key", None)
    monkeypatch.setattr(storage_service.settings, "supabase_key", None)
    monkeypatch.setattr(storage_service.settings, "supabase_anon_key", None)
    yield
    reset_rate_limits()


def _mk_user(db: Session, *, email: str, role: str = "candidate", name: str = "User") -> User:
    u = User(
        email=email,
        full_name=name,
        role=role,
        password_hash=hash_password("StrongPass@2026!"),
        is_verified=True,
        is_active=True,
    )
    db.add(u)
    db.flush()
    return u


# ── 1. Multi-organization HR context resolution ───────────────────────────────


def test_multi_org_hr_context_resolution_and_fail_closed_behavior(client: TestClient, db: Session):
    org_a = Organization(name="Org Alpha", slug=f"alpha-{uuid.uuid4().hex[:6]}")
    org_b = Organization(name="Org Beta", slug=f"beta-{uuid.uuid4().hex[:6]}")
    org_c = Organization(name="Org Gamma", slug=f"gamma-{uuid.uuid4().hex[:6]}")
    db.add_all([org_a, org_b, org_c])
    db.flush()

    single_hr = _mk_user(db, email="single_hr_21@test.com", role="recruiter")
    multi_hr = _mk_user(db, email="multi_hr_21@test.com", role="recruiter")
    admin_u = _mk_user(db, email="admin_21@test.com", role="admin")

    cand_a = _mk_user(db, email="cand_a_21@test.com", role="candidate", name="Cand Alpha")
    cand_b = _mk_user(db, email="cand_b_21@test.com", role="candidate", name="Cand Beta")

    db.add(OrganizationMembership(organization_id=org_a.id, user_id=single_hr.id, role="recruiter"))
    db.add(OrganizationMembership(organization_id=org_a.id, user_id=multi_hr.id, role="recruiter"))
    db.add(OrganizationMembership(organization_id=org_b.id, user_id=multi_hr.id, role="recruiter"))

    job_a = Job(organization_id=org_a.id, title="Alpha Role", raw_description="Desc", status="Active")
    job_b = Job(organization_id=org_b.id, title="Beta Role", raw_description="Desc", status="Active")
    db.add_all([job_a, job_b])
    db.flush()

    app_a = Application(job_id=job_a.id, candidate_id=cand_a.id, status="applied")
    app_b = Application(job_id=job_b.id, candidate_id=cand_b.id, status="applied")
    db.add_all([app_a, app_b])
    db.commit()

    # 1. Single-organization HR user without X-Organization-Id works cleanly
    single_tok = create_access_token(user_id=single_hr.id, role="recruiter", email=single_hr.email)
    res_single = client.get("/api/recruiter/candidates", headers={"Authorization": f"Bearer {single_tok}"})
    assert res_single.status_code == 200
    assert [c["email"] for c in res_single.json()["data"]] == ["cand_a_21@test.com"]

    # 2. Multi-organization HR user with valid X-Organization-Id scopes strictly to that org
    multi_no_org_tok = create_access_token(user_id=multi_hr.id, role="recruiter", email=multi_hr.email)
    res_hdr_a = client.get(
        "/api/recruiter/candidates",
        headers={"Authorization": f"Bearer {multi_no_org_tok}", "X-Organization-Id": str(org_a.id)},
    )
    assert res_hdr_a.status_code == 200
    assert [c["email"] for c in res_hdr_a.json()["data"]] == ["cand_a_21@test.com"]

    res_hdr_b = client.get(
        "/api/recruiter/candidates",
        headers={"Authorization": f"Bearer {multi_no_org_tok}", "X-Organization-Id": str(org_b.id)},
    )
    assert res_hdr_b.status_code == 200
    assert [c["email"] for c in res_hdr_b.json()["data"]] == ["cand_b_21@test.com"]

    # 3. Multi-organization HR user without header uses valid JWT org_id claim
    multi_tok_b = create_access_token(
        user_id=multi_hr.id, role="recruiter", email=multi_hr.email, organization_id=org_b.id
    )
    res_jwt_b = client.get("/api/recruiter/candidates", headers={"Authorization": f"Bearer {multi_tok_b}"})
    assert res_jwt_b.status_code == 200
    assert [c["email"] for c in res_jwt_b.json()["data"]] == ["cand_b_21@test.com"]

    # Also applies to resolve_active_recruiter_membership consumers (e.g. GET /api/applications/{id})
    assert client.get(
        f"/api/applications/{app_b.id}",
        headers={"Authorization": f"Bearer {multi_tok_b}"},
    ).status_code == 200
    assert client.get(
        f"/api/applications/{app_a.id}",
        headers={"Authorization": f"Bearer {multi_tok_b}"},
    ).status_code == 403

    # 4. Multi-org HR user with missing JWT org context & no header FAILS CLOSED (400)
    assert client.get(
        "/api/recruiter/candidates",
        headers={"Authorization": f"Bearer {multi_no_org_tok}"},
    ).status_code == 400
    assert client.get(
        f"/api/recruiter/candidates/{cand_a.id}/avatar-url",
        headers={"Authorization": f"Bearer {multi_no_org_tok}"},
    ).status_code == 400

    # Multi-org HR user with unauthorized JWT org_id (org_c) FAILS CLOSED (403) and does not switch to org_a/org_b
    multi_bad_jwt_tok = create_access_token(
        user_id=multi_hr.id, role="recruiter", email=multi_hr.email, organization_id=org_c.id
    )
    assert client.get(
        "/api/recruiter/candidates",
        headers={"Authorization": f"Bearer {multi_bad_jwt_tok}"},
    ).status_code == 403

    # 5. Malformed X-Organization-Id returns 400
    assert client.get(
        "/api/recruiter/candidates",
        headers={"Authorization": f"Bearer {multi_no_org_tok}", "X-Organization-Id": "not-a-uuid"},
    ).status_code == 400

    # 6. User attempting to access an organization they do not belong to (org_c) returns 403
    assert client.get(
        "/api/recruiter/candidates",
        headers={"Authorization": f"Bearer {multi_no_org_tok}", "X-Organization-Id": str(org_c.id)},
    ).status_code == 403

    # 7. Existing platform-admin header validation preserved (malformed -> 400, nonexistent -> 404, valid -> 200)
    admin_tok = create_access_token(user_id=admin_u.id, role="admin", email=admin_u.email)
    assert client.get(
        "/api/recruiter/candidates",
        headers={"Authorization": f"Bearer {admin_tok}", "X-Organization-Id": "bad-uuid"},
    ).status_code == 400
    assert client.get(
        "/api/recruiter/candidates",
        headers={"Authorization": f"Bearer {admin_tok}", "X-Organization-Id": str(uuid.uuid4())},
    ).status_code == 404
    assert client.get(
        "/api/recruiter/candidates",
        headers={"Authorization": f"Bearer {admin_tok}", "X-Organization-Id": str(org_a.id)},
    ).status_code == 200


# ── 2. Signed URL response headers on login & refresh ─────────────────────────


def test_login_and_refresh_set_signed_avatar_security_headers(
    client: TestClient, db: Session, monkeypatch
):
    monkeypatch.setattr(storage_service.settings, "supabase_url", "https://example.supabase.co")
    monkeypatch.setattr(storage_service.settings, "supabase_service_role_key", "sb_secret")
    monkeypatch.setattr(storage_service.settings, "supabase_avatars_bucket", "avatars")

    cand_sb = _mk_user(db, email="login_sb@test.com", role="candidate", name="SB Cand")
    cand_sb.avatar_storage_provider = "supabase"
    cand_sb.avatar_storage_bucket = "avatars"
    cand_sb.avatar_storage_path = f"avatars/{cand_sb.id}/pic.webp"
    cand_sb.avatar_updated_at = datetime.now(timezone.utc)

    cand_none = _mk_user(db, email="login_none@test.com", role="candidate", name="No Avatar Cand")
    db.commit()

    def _handler(method: str, url: str, json=None, content=None, headers=None):
        if method == "POST" and "/storage/v1/object/sign/" in url:
            return httpx.Response(200, json={"signedURL": f"/object/sign/avatars/{cand_sb.id}/pic.webp?token=tok123"})
        return httpx.Response(404)

    monkeypatch.setattr(httpx, "Client", lambda *a, **kw: _StubSyncClient(_handler))

    # Login WITH Supabase avatar -> strict Cache-Control & Referrer-Policy preserved through middleware
    login_res = client.post(
        "/api/auth/login",
        json={"email": "login_sb@test.com", "password": "StrongPass@2026!"},
    )
    assert login_res.status_code == 200, login_res.text
    assert login_res.headers.get("cache-control") == "private, no-store"
    assert login_res.headers.get("referrer-policy") == "no-referrer"
    assert "token=tok123" in login_res.json()["user"]["avatar_url"]

    # Refresh WITH Supabase avatar -> strict Cache-Control & Referrer-Policy
    refresh_tok = create_refresh_token(user_id=cand_sb.id, role=cand_sb.role, email=cand_sb.email)
    refresh_res = client.post(
        "/api/auth/refresh",
        json={"refresh_token": refresh_tok},
    )
    assert refresh_res.status_code == 200, refresh_res.text
    assert refresh_res.headers.get("cache-control") == "private, no-store"
    assert refresh_res.headers.get("referrer-policy") == "no-referrer"
    assert "token=tok123" in refresh_res.json()["user"]["avatar_url"]

    # Login WITHOUT Supabase avatar -> middleware default Referrer-Policy preserved
    login_none = client.post(
        "/api/auth/login",
        json={"email": "login_none@test.com", "password": "StrongPass@2026!"},
    )
    assert login_none.status_code == 200
    assert login_none.headers.get("referrer-policy") == "strict-origin-when-cross-origin"


# ── 3 & 5. Platform-admin scoping + invalid job_id validation ─────────────────


def test_platform_admin_explicit_org_scoping_and_invalid_job_id_400(client: TestClient, db: Session):
    org_a = Organization(name="Scope Alpha", slug=f"scope-a-{uuid.uuid4().hex[:6]}")
    org_b = Organization(name="Scope Beta", slug=f"scope-b-{uuid.uuid4().hex[:6]}")
    db.add_all([org_a, org_b])
    db.flush()

    admin_u = _mk_user(db, email="admin_scope_21@test.com", role="admin")
    hr_b = _mk_user(db, email="hr_scope_b_21@test.com", role="recruiter")
    cand_a = _mk_user(db, email="cand_scope_a_21@test.com", role="candidate", name="Scope Cand A")
    db.add(OrganizationMembership(organization_id=org_b.id, user_id=hr_b.id, role="recruiter"))

    job_a = Job(organization_id=org_a.id, title="OrgA Only Job", raw_description="Desc", status="Active")
    db.add(job_a)
    db.flush()
    db.add(Application(job_id=job_a.id, candidate_id=cand_a.id, status="applied"))
    db.commit()

    cand_tok = create_access_token(user_id=cand_a.id, role="candidate", email=cand_a.email)
    assert client.post(
        "/api/candidate/avatar",
        headers={"Authorization": f"Bearer {cand_tok}"},
        files={"file": ("a.png", io.BytesIO(_img_bytes()), "image/png")},
    ).status_code == 200

    admin_tok = create_access_token(user_id=admin_u.id, role="admin", email=admin_u.email)

    # Admin WITHOUT X-Organization-Id -> consistently rejected 400 on list and single-candidate endpoints
    assert client.get("/api/recruiter/candidates", headers={"Authorization": f"Bearer {admin_tok}"}).status_code == 400
    assert client.get(
        f"/api/recruiter/candidates/{cand_a.id}/avatar-url",
        headers={"Authorization": f"Bearer {admin_tok}"},
    ).status_code == 400
    assert client.get(
        f"/api/recruiter/candidates/{cand_a.id}/avatar",
        headers={"Authorization": f"Bearer {admin_tok}"},
    ).status_code == 400

    # Admin WITH explicit org_a (where cand_a applied) -> 200
    assert client.get(
        "/api/recruiter/candidates",
        headers={"Authorization": f"Bearer {admin_tok}", "X-Organization-Id": str(org_a.id)},
    ).status_code == 200
    assert client.get(
        f"/api/recruiter/candidates/{cand_a.id}/avatar-url",
        headers={"Authorization": f"Bearer {admin_tok}", "X-Organization-Id": str(org_a.id)},
    ).status_code == 200
    assert client.get(
        f"/api/recruiter/candidates/{cand_a.id}/avatar",
        headers={"Authorization": f"Bearer {admin_tok}", "X-Organization-Id": str(org_a.id)},
    ).status_code == 200

    # Admin WITH explicit org_b accessing cand_a (only applied to org_a) -> 403!
    assert client.get(
        f"/api/recruiter/candidates/{cand_a.id}/avatar-url",
        headers={"Authorization": f"Bearer {admin_tok}", "X-Organization-Id": str(org_b.id)},
    ).status_code == 403
    assert client.get(
        f"/api/recruiter/candidates/{cand_a.id}/avatar",
        headers={"Authorization": f"Bearer {admin_tok}", "X-Organization-Id": str(org_b.id)},
    ).status_code == 403

    # Fix 5: Invalid job_id filter in GET /api/recruiter/candidates returns 400 (not all org jobs)
    bad_job_res = client.get(
        "/api/recruiter/candidates?job_id=not-a-valid-uuid",
        headers={"Authorization": f"Bearer {admin_tok}", "X-Organization-Id": str(org_a.id)},
    )
    assert bad_job_res.status_code == 400


# ── 4. Local avatar cache staleness prevention ────────────────────────────────


def test_local_avatar_cache_busting_and_revalidation_headers_on_replace_and_delete(
    client: TestClient, db: Session
):
    org = Organization(name="Cache Org", slug=f"cache-{uuid.uuid4().hex[:6]}")
    db.add(org)
    db.flush()
    hr_u = _mk_user(db, email="hr_cache_21@test.com", role="recruiter")
    cand_u = _mk_user(db, email="cand_cache_21@test.com", role="candidate", name="Cache Cand")
    db.add(OrganizationMembership(organization_id=org.id, user_id=hr_u.id, role="recruiter"))
    job = Job(organization_id=org.id, title="Role", raw_description="Desc", status="Active")
    db.add(job)
    db.flush()
    db.add(Application(job_id=job.id, candidate_id=cand_u.id, status="applied"))
    db.commit()

    cand_tok = create_access_token(user_id=cand_u.id, role="candidate", email=cand_u.email)
    hr_tok = create_access_token(user_id=hr_u.id, role="recruiter", email=hr_u.email, organization_id=org.id)
    cand_hdr = {"Authorization": f"Bearer {cand_tok}"}
    hr_hdr = {"Authorization": f"Bearer {hr_tok}"}

    # 1. Upload v1
    up1 = client.post(
        "/api/candidate/avatar",
        headers=cand_hdr,
        files={"file": ("v1.png", io.BytesIO(_img_bytes((200, 20, 20))), "image/png")},
    )
    assert up1.status_code == 200
    url1 = up1.json()["data"]["avatarUrl"]
    assert url1.startswith("/api/candidate/avatar?v=")
    assert "storage" not in url1 and str(cand_u.id) not in url1

    stream1 = client.get(url1, headers=cand_hdr)
    assert stream1.status_code == 200
    cc_cand = (stream1.headers.get("cache-control") or "").lower()
    assert "no-store" in cc_cand and "no-cache" in cc_cand and "must-revalidate" in cc_cand
    assert stream1.headers.get("pragma") == "no-cache"
    bytes1 = stream1.content

    hr_url1 = client.get(f"/api/recruiter/candidates/{cand_u.id}/avatar-url", headers=hr_hdr).json()["data"]["avatarUrl"]
    hr_stream1 = client.get(hr_url1, headers=hr_hdr)
    assert hr_stream1.status_code == 200
    cc_hr = (hr_stream1.headers.get("cache-control") or "").lower()
    assert "no-store" in cc_hr and "no-cache" in cc_hr and "must-revalidate" in cc_hr

    # 2. Replace with v2 -> versioned URL strictly changes and endpoints serve new bytes immediately
    up2 = client.put(
        "/api/candidate/avatar",
        headers=cand_hdr,
        files={"file": ("v2.png", io.BytesIO(_img_bytes((20, 220, 40))), "image/png")},
    )
    assert up2.status_code == 200
    url2 = up2.json()["data"]["avatarUrl"]
    assert url2.startswith("/api/candidate/avatar?v=")
    assert url2 != url1

    stream2 = client.get(url2, headers=cand_hdr)
    assert stream2.status_code == 200
    assert stream2.content != bytes1

    hr_url2 = client.get(f"/api/recruiter/candidates/{cand_u.id}/avatar-url", headers=hr_hdr).json()["data"]["avatarUrl"]
    assert hr_url2 != hr_url1
    assert client.get(hr_url2, headers=hr_hdr).content == stream2.content

    # 3. Delete avatar -> URL endpoints & image streams immediately reflect absence (404), no stale 5-min hit
    assert client.delete("/api/candidate/avatar", headers=cand_hdr).status_code == 200
    assert client.get("/api/candidate/avatar-url", headers=cand_hdr).status_code == 404
    assert client.get("/api/candidate/avatar", headers=cand_hdr).status_code == 404
    assert client.get(f"/api/recruiter/candidates/{cand_u.id}/avatar-url", headers=hr_hdr).status_code == 404
    assert client.get(f"/api/recruiter/candidates/{cand_u.id}/avatar", headers=hr_hdr).status_code == 404

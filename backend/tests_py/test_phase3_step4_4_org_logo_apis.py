"""
Phase 3 Step 4.4 — Organization Logo Backend APIs Tests:
1. RBAC & tenant isolation (OWNER, ADMIN, Platform Admin scoped, RECRUITER/HIRING_MANAGER/CANDIDATE denied, cross-org denied).
2. Upload, replacement, idempotent deletion, and worker-only deletion guarantees.
3. Invalid files, >5 MB limits, Supabase storage errors, and post-upload DB rollback orphan cleanup.
4. Organization & job cache invalidation strictly post-commit.
5. Public GET /api/organizations/{org_id}/logo streaming, headers, missing org/logo/object 404, DB path containment, no metadata leakage.
"""

from __future__ import annotations

import io
import uuid
from pathlib import Path

from fastapi.testclient import TestClient
import httpx
from PIL import Image, ImageDraw
import pytest
from sqlalchemy.orm import Session

from app.api import recruiter as recruiter_api
from app.core import rate_limit as rate_limit_module
from app.core.rate_limit import reset_rate_limits
from app.core.security import create_access_token, hash_password
from app.db.models.audit_log import AuditLog
from app.db.models.organization import Organization, OrganizationMembership
from app.db.models.storage_deletion_job import StorageDeletionJob
from app.db.models.user import User
from app.services.cache_service import cache_service
from app.services.storage import deletion_worker, storage_service
from datetime import datetime, timezone


def _png_bytes(size: tuple[int, int] = (240, 120), transparent: bool = True) -> bytes:
    mode = "RGBA" if transparent else "RGB"
    bg = (0, 0, 0, 0) if transparent else (25, 70, 180)
    img = Image.new(mode, size, bg)
    draw = ImageDraw.Draw(img)
    fill = (37, 99, 235, 255) if transparent else (240, 240, 240)
    draw.rectangle([20, 20, size[0] - 20, size[1] - 20], fill=fill)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _make_org_user(
    db: Session,
    *,
    email: str,
    platform_role: str = "recruiter",
    org: Organization | None = None,
    org_role: str | None = None,
) -> tuple[User, str]:
    u = User(
        email=email,
        full_name=email.split("@")[0],
        role=platform_role,
        password_hash=hash_password("StrongPass@2026!"),
        is_verified=True,
        is_active=True,
    )
    db.add(u)
    db.flush()
    if org is not None and org_role is not None:
        db.add(OrganizationMembership(organization_id=org.id, user_id=u.id, role=org_role))
        db.flush()
    token = create_access_token(
        user_id=u.id,
        role=u.role,
        email=u.email,
        organization_id=org.id if org else None,
    )
    return u, token


@pytest.fixture
def isolated_logo_env(monkeypatch, tmp_path):
    reset_rate_limits()
    monkeypatch.setattr(rate_limit_module.redis_manager, "get_client", lambda: None)
    monkeypatch.setattr(storage_service.settings, "storage_dir", str(tmp_path))
    monkeypatch.setattr(storage_service.settings, "app_env", "testing")
    monkeypatch.setattr(storage_service.settings, "supabase_url", None)
    monkeypatch.setattr(storage_service.settings, "supabase_service_role_key", None)
    monkeypatch.setattr(storage_service.settings, "supabase_key", None)
    monkeypatch.setattr(storage_service.settings, "supabase_anon_key", None)
    monkeypatch.setattr(storage_service.settings, "supabase_org_logos_bucket", "organization-logos")
    return tmp_path


class _StubSbHttp:
    def __init__(self, handler, calls: list[dict]):
        self._handler = handler
        self._calls = calls

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def post(self, url: str, content=None, json=None, headers=None):
        self._calls.append({"method": "POST", "url": url, "content": content, "json": json})
        return self._handler("POST", url, content=content, json=json, headers=headers)

    def get(self, url: str, headers=None):
        self._calls.append({"method": "GET", "url": url})
        return self._handler("GET", url, headers=headers)

    def delete(self, url: str, headers=None):
        self._calls.append({"method": "DELETE", "url": url})
        return self._handler("DELETE", url, headers=headers)


# ── 1. RBAC & Tenant Isolation ────────────────────────────────────────────────


def test_org_logo_rbac_and_cross_org_isolation(client: TestClient, db: Session, isolated_logo_env):
    org_a = Organization(name="OrgAlpha", slug=f"alpha-{uuid.uuid4().hex[:6]}")
    org_b = Organization(name="OrgBeta", slug=f"beta-{uuid.uuid4().hex[:6]}")
    db.add_all([org_a, org_b])
    db.flush()

    _, owner_a_tok = _make_org_user(db, email="owner_a@test.com", org=org_a, org_role="owner")
    _, admin_a_tok = _make_org_user(db, email="admin_a@test.com", org=org_a, org_role="admin")
    _, rec_a_tok = _make_org_user(db, email="rec_a@test.com", org=org_a, org_role="recruiter")
    _, hm_a_tok = _make_org_user(db, email="hm_a@test.com", org=org_a, org_role="hiring_manager")
    _, cand_tok = _make_org_user(db, email="cand@test.com", platform_role="candidate")
    _, plat_admin_tok = _make_org_user(db, email="plat@test.com", platform_role="admin")
    db.commit()

    valid_img = _png_bytes((200, 100))

    # Denied roles on upload & delete (use distinct IPs so RBAC assertions do not share a rate-limit bucket)
    for idx, denied_tok in enumerate((rec_a_tok, hm_a_tok, cand_tok), start=1):
        client_ip = f"10.10.0.{idx}"
        up = client.post(
            "/api/recruiter/company/logo",
            headers={"Authorization": f"Bearer {denied_tok}", "X-Real-IP": client_ip},
            files={"file": ("logo.png", io.BytesIO(valid_img), "image/png")},
        )
        assert up.status_code == 403
        de = client.delete(
            "/api/recruiter/company/logo",
            headers={"Authorization": f"Bearer {denied_tok}", "X-Real-IP": client_ip},
        )
        assert de.status_code == 403

    # Unauthenticated upload & delete rejected
    assert client.post(
        "/api/recruiter/company/logo",
        headers={"X-Real-IP": "10.10.0.10"},
        files={"file": ("logo.png", io.BytesIO(valid_img), "image/png")},
    ).status_code in (401, 403)
    assert client.delete(
        "/api/recruiter/company/logo",
        headers={"X-Real-IP": "10.10.0.10"},
    ).status_code in (401, 403)

    # Cross-org access denied (Org A owner targeting Org B)
    assert client.post(
        "/api/recruiter/company/logo",
        headers={
            "Authorization": f"Bearer {owner_a_tok}",
            "X-Organization-Id": str(org_b.id),
            "X-Real-IP": "10.10.0.11",
        },
        files={"file": ("logo.png", io.BytesIO(valid_img), "image/png")},
    ).status_code == 403
    assert client.delete(
        "/api/recruiter/company/logo",
        headers={
            "Authorization": f"Bearer {owner_a_tok}",
            "X-Organization-Id": str(org_b.id),
            "X-Real-IP": "10.10.0.11",
        },
    ).status_code == 403

    reset_rate_limits()

    # Platform Admin without explicit X-Organization-Id rejected (400), no DB changes
    assert client.post(
        "/api/recruiter/company/logo",
        headers={"Authorization": f"Bearer {plat_admin_tok}", "X-Real-IP": "10.10.0.12"},
        files={"file": ("logo.png", io.BytesIO(valid_img), "image/png")},
    ).status_code == 400
    assert client.delete(
        "/api/recruiter/company/logo",
        headers={"Authorization": f"Bearer {plat_admin_tok}", "X-Real-IP": "10.10.0.12"},
    ).status_code == 400

    # Platform Admin WITH explicit X-Organization-Id scoped strictly to Org B
    pa_up = client.post(
        "/api/recruiter/company/logo",
        headers={
            "Authorization": f"Bearer {plat_admin_tok}",
            "X-Organization-Id": str(org_b.id),
            "X-Real-IP": "10.10.0.12",
        },
        files={"file": ("logo_b.png", io.BytesIO(valid_img), "image/png")},
    )
    assert pa_up.status_code == 200, pa_up.text
    assert pa_up.json()["data"]["organizationId"] == str(org_b.id)
    db.refresh(org_a)
    db.refresh(org_b)
    assert org_a.logo_storage_path is None
    assert org_b.logo_storage_path is not None

    # ADMIN can upload, replace, and delete on their own org (Org A) without affecting Org B
    admin_up = client.post(
        "/api/recruiter/company/logo",
        headers={"Authorization": f"Bearer {admin_a_tok}", "X-Real-IP": "10.10.0.13"},
        files={"file": ("logo_a.png", io.BytesIO(valid_img), "image/png")},
    )
    assert admin_up.status_code == 200, admin_up.text
    assert admin_up.json()["data"]["organizationId"] == str(org_a.id)

    admin_replace = client.post(
        "/api/recruiter/company/logo",
        headers={"Authorization": f"Bearer {admin_a_tok}", "X-Real-IP": "10.10.0.13"},
        files={"file": ("logo_a2.png", io.BytesIO(_png_bytes((180, 180))), "image/png")},
    )
    assert admin_replace.status_code == 200, admin_replace.text

    admin_del = client.delete(
        "/api/recruiter/company/logo",
        headers={"Authorization": f"Bearer {admin_a_tok}", "X-Real-IP": "10.10.0.13"},
    )
    assert admin_del.status_code == 200

    # OWNER upload & delete on Org A leaves Org B untouched
    owner_up = client.post(
        "/api/recruiter/company/logo",
        headers={"Authorization": f"Bearer {owner_a_tok}", "X-Real-IP": "10.10.0.11"},
        files={"file": ("logo_a3.png", io.BytesIO(valid_img), "image/png")},
    )
    assert owner_up.status_code == 200
    owner_del = client.delete(
        "/api/recruiter/company/logo",
        headers={"Authorization": f"Bearer {owner_a_tok}", "X-Real-IP": "10.10.0.11"},
    )
    assert owner_del.status_code == 200
    db.expire_all()
    assert db.query(Organization).filter(Organization.id == org_a.id).first().logo_storage_path is None
    assert db.query(Organization).filter(Organization.id == org_b.id).first().logo_storage_path is not None

    # Platform Admin delete on Org B
    pa_del = client.delete(
        "/api/recruiter/company/logo",
        headers={
            "Authorization": f"Bearer {plat_admin_tok}",
            "X-Organization-Id": str(org_b.id),
            "X-Real-IP": "10.10.0.12",
        },
    )
    assert pa_del.status_code == 200


# ── 2. Lifecycle, Worker Queueing, Cache Invalidation, Rollback ───────────────


def test_org_logo_upload_replace_delete_worker_and_cache_invalidation(
    client: TestClient, db: Session, isolated_logo_env, monkeypatch
):
    org = Organization(name="BrandLifecycleOrg", slug=f"brand-life-{uuid.uuid4().hex[:6]}")
    db.add(org)
    db.flush()
    owner, tok = _make_org_user(db, email="life_owner@test.com", org=org, org_role="owner")
    db.commit()

    invalidations: list[tuple[str, str]] = []

    async def _spy_org_inv(org_id):
        invalidations.append(("org", str(org_id)))

    async def _spy_job_inv(job_id=None, org_id=None):
        invalidations.append(("job", str(org_id)))

    monkeypatch.setattr(cache_service, "invalidate_organization_caches", _spy_org_inv)
    monkeypatch.setattr(cache_service, "invalidate_job_caches", _spy_job_inv)

    # 1. Initial upload
    r1 = client.post(
        "/api/recruiter/company/logo",
        headers={"Authorization": f"Bearer {tok}"},
        files={"file": ("logo1.png", io.BytesIO(_png_bytes((320, 160))), "image/png")},
    )
    assert r1.status_code == 200, r1.text
    d1 = r1.json()["data"]
    assert d1["hasLogo"] is True
    assert d1["logoUrl"].startswith(f"/api/organizations/{org.id}/logo?v=")
    assert "storage_path" not in r1.text and "organization-logos" not in d1["logoUrl"]

    db.refresh(org)
    path1 = Path(org.logo_storage_path)
    assert path1.is_file()
    assert org.logo_url is None  # Never persisted in DB
    assert org.logo_storage_provider == "local"
    assert org.logo_storage_bucket == "organization-logos"
    assert invalidations == [("org", str(org.id)), ("job", str(org.id))]

    # 2. Replace logo -> old logo preserved until commit, DeletionJob queued, cache invalidated
    invalidations.clear()
    r2 = client.post(
        "/api/recruiter/company/logo",
        headers={"Authorization": f"Bearer {tok}"},
        files={"file": ("logo2.png", io.BytesIO(_png_bytes((400, 100))), "image/png")},
    )
    assert r2.status_code == 200
    d2 = r2.json()["data"]
    assert d2["logoUrl"] != d1["logoUrl"]

    db.refresh(org)
    path2 = Path(org.logo_storage_path)
    assert path2.is_file() and path2 != path1
    # Old file preserved until worker runs, and job enqueued cleanly
    assert path1.is_file()
    jobs = db.query(StorageDeletionJob).filter(StorageDeletionJob.resource_type == "organization_logo").all()
    assert len(jobs) == 1
    assert jobs[0].storage_provider == "local"
    assert jobs[0].storage_bucket == "organization-logos"
    assert Path(jobs[0].storage_path) == path1
    assert jobs[0].job_status == "pending"
    assert invalidations == [("org", str(org.id)), ("job", str(org.id))]

    # Worker safely removes old path1 while preserving active path2
    w_stats = deletion_worker.claim_and_process_jobs(db, batch_size=10)
    assert w_stats["succeeded"] == 1
    assert not path1.exists()
    assert path2.is_file()

    # 3. Delete logo -> HTTP endpoint NEVER directly deletes path2; enqueues job cleanly
    invalidations.clear()
    del_res = client.delete(
        "/api/recruiter/company/logo",
        headers={"Authorization": f"Bearer {tok}"},
    )
    assert del_res.status_code == 200
    assert del_res.json()["data"]["hasLogo"] is False
    assert del_res.json()["data"]["logoUrl"] is None

    db.refresh(org)
    assert org.logo_storage_path is None
    assert org.logo_storage_provider is None
    assert org.logo_storage_bucket is None
    assert org.logo_mime_type is None
    assert org.logo_file_size is None
    assert org.logo_updated_at is None
    assert path2.is_file()  # Still untouched during HTTP delete!
    assert invalidations == [("org", str(org.id)), ("job", str(org.id))]

    # Idempotent repeated DELETE does NOT duplicate deletion jobs
    del_res2 = client.delete(
        "/api/recruiter/company/logo",
        headers={"Authorization": f"Bearer {tok}"},
    )
    assert del_res2.status_code == 200
    del_jobs = (
        db.query(StorageDeletionJob)
        .filter(
            StorageDeletionJob.resource_type == "organization_logo",
            StorageDeletionJob.job_status == "pending",
        )
        .all()
    )
    assert len(del_jobs) == 1
    assert Path(del_jobs[0].storage_path) == path2

    # Worker completes post-commit deletion of path2
    w_stats2 = deletion_worker.claim_and_process_jobs(db, batch_size=10)
    assert w_stats2["succeeded"] == 1
    assert not path2.exists()

    # Audit logs recorded without errors
    actions = {a.action for a in db.query(AuditLog).filter(AuditLog.organization_id == org.id).all()}
    assert {"organization_logo_uploaded", "organization_logo_replaced", "organization_logo_deleted"} <= actions

    # Check GET /api/recruiter/company does not leak paths/buckets
    comp_res = client.get("/api/recruiter/company", headers={"Authorization": f"Bearer {tok}"})
    assert comp_res.status_code == 200
    assert comp_res.json()["data"]["hasLogo"] is False
    assert comp_res.json()["data"]["logoUrl"] is None
    assert "logo_storage_path" not in comp_res.text


def test_org_logo_validation_storage_error_and_db_rollback_orphan_cleanup(
    client: TestClient, db: Session, isolated_logo_env, monkeypatch
):
    org = Organization(name="RollbackOrg", slug=f"rollback-{uuid.uuid4().hex[:6]}")
    db.add(org)
    db.flush()
    _, tok = _make_org_user(db, email="rollback@test.com", org=org, org_role="owner")
    db.commit()

    # Invalid file types & oversized upload
    assert client.post(
        "/api/recruiter/company/logo",
        headers={"Authorization": f"Bearer {tok}"},
        files={"file": ("bad.svg", io.BytesIO(b"<svg></svg>"), "image/svg+xml")},
    ).status_code == 400

    gif_buf = io.BytesIO()
    Image.new("RGB", (32, 32), (1, 2, 3)).save(gif_buf, format="GIF")
    assert client.post(
        "/api/recruiter/company/logo",
        headers={"Authorization": f"Bearer {tok}"},
        files={"file": ("anim.gif", io.BytesIO(gif_buf.getvalue()), "image/gif")},
    ).status_code == 400

    oversized = b"\x89PNG\r\n\x1a\n" + b"0" * (5 * 1024 * 1024 + 10)
    assert client.post(
        "/api/recruiter/company/logo",
        headers={"Authorization": f"Bearer {tok}"},
        files={"file": ("huge.png", io.BytesIO(oversized), "image/png")},
    ).status_code == 413

    # Seed valid initial logo first
    seed_res = client.post(
        "/api/recruiter/company/logo",
        headers={"Authorization": f"Bearer {tok}"},
        files={"file": ("seed.png", io.BytesIO(_png_bytes()), "image/png")},
    )
    assert seed_res.status_code == 200
    db.refresh(org)
    orig_logo_path = Path(org.logo_storage_path)
    assert orig_logo_path.is_file()

    # Production Supabase upload failure -> 503 safe error, no secret leak, old logo intact
    monkeypatch.setattr(storage_service.settings, "app_env", "production")
    monkeypatch.setattr(storage_service.settings, "supabase_url", "https://example.supabase.co")
    monkeypatch.setattr(storage_service.settings, "supabase_service_role_key", "sb_super_secret")
    sb_calls: list[dict] = []
    monkeypatch.setattr(
        httpx,
        "Client",
        lambda *a, **kw: _StubSbHttp(
            lambda m, u, **k: httpx.Response(500, text="sb_super_secret https://example.supabase.co"),
            sb_calls,
        ),
    )
    fail_res = client.post(
        "/api/recruiter/company/logo",
        headers={"Authorization": f"Bearer {tok}"},
        files={"file": ("fail.png", io.BytesIO(_png_bytes()), "image/png")},
    )
    assert fail_res.status_code == 503
    assert "sb_super_secret" not in fail_res.text
    assert "example.supabase.co" not in fail_res.text
    db.refresh(org)
    assert Path(org.logo_storage_path) == orig_logo_path

    # DB transaction failure after local upload -> cleans up ONLY newly uploaded orphan file, preserves old logo, no cache invalidation
    monkeypatch.setattr(storage_service.settings, "app_env", "testing")
    monkeypatch.setattr(storage_service.settings, "supabase_url", None)
    monkeypatch.setattr(storage_service.settings, "supabase_service_role_key", None)

    invalidations: list[str] = []

    async def _fail_if_called(*a, **kw):
        invalidations.append("called")

    monkeypatch.setattr(cache_service, "invalidate_organization_caches", _fail_if_called)
    monkeypatch.setattr(cache_service, "invalidate_job_caches", _fail_if_called)

    orig_audit = recruiter_api.record_audit_log
    commit_armed = False

    def _arm_on_audit(*args, **kwargs):
        nonlocal commit_armed
        commit_armed = True
        return orig_audit(*args, **kwargs)

    orig_commit = Session.commit

    def _boom_commit(self_sess):
        if commit_armed:
            raise RuntimeError("Simulated DB commit failure")
        return orig_commit(self_sess)

    monkeypatch.setattr(recruiter_api, "record_audit_log", _arm_on_audit)
    monkeypatch.setattr(Session, "commit", _boom_commit)
    with pytest.raises(RuntimeError, match="Simulated DB commit failure"):
        # FastAPI TestClient re-raises unhandled exceptions unless raise_server_exceptions=False
        client.post(
            "/api/recruiter/company/logo",
            headers={"Authorization": f"Bearer {tok}"},
            files={"file": ("db_fail.png", io.BytesIO(_png_bytes()), "image/png")},
        )
    monkeypatch.setattr(Session, "commit", orig_commit)
    monkeypatch.setattr(recruiter_api, "record_audit_log", orig_audit)

    db.expire_all()
    org_reloaded = db.query(Organization).filter(Organization.id == org.id).first()
    assert Path(org_reloaded.logo_storage_path) == orig_logo_path
    assert orig_logo_path.is_file()
    org_dir = isolated_logo_env / "organization-logos" / str(org.id)
    assert list(org_dir.iterdir()) == [orig_logo_path]
    assert invalidations == []


# ── 3. Public Organization Logo Streaming Endpoint ────────────────────────────


def test_public_org_logo_retrieval_local_supabase_and_security(
    client: TestClient, db: Session, isolated_logo_env, monkeypatch
):
    org_local = Organization(name="PublicLocalOrg", slug=f"pub-local-{uuid.uuid4().hex[:6]}")
    org_sb = Organization(name="PublicSbOrg", slug=f"pub-sb-{uuid.uuid4().hex[:6]}")
    org_empty = Organization(name="EmptyLogoOrg", slug=f"empty-{uuid.uuid4().hex[:6]}")
    db.add_all([org_local, org_sb, org_empty])
    db.flush()
    _, tok_local = _make_org_user(db, email="pub_local@test.com", org=org_local, org_role="owner")
    db.commit()

    # Missing org & invalid UUID & org without logo
    assert client.get("/api/organizations/not-a-uuid/logo").status_code == 400
    assert client.get(f"/api/organizations/{uuid.uuid4()}/logo").status_code == 404
    assert client.get(f"/api/organizations/{org_empty.id}/logo").status_code == 404

    # Upload valid local logo then fetch PUBLICLY (zero Auth headers)
    up = client.post(
        "/api/recruiter/company/logo",
        headers={"Authorization": f"Bearer {tok_local}"},
        files={"file": ("public_logo.png", io.BytesIO(_png_bytes((300, 120))), "image/png")},
    )
    assert up.status_code == 200
    versioned_url = up.json()["data"]["logoUrl"]

    pub_ver = client.get(versioned_url)
    assert pub_ver.status_code == 200
    assert pub_ver.headers["content-type"].startswith("image/webp")
    assert pub_ver.headers["x-content-type-options"] == "nosniff"
    assert pub_ver.headers["content-security-policy"] == "default-src 'none'"
    assert pub_ver.headers["cache-control"] == "public, max-age=0, must-revalidate"
    assert pub_ver.headers.get("etag")
    assert len(pub_ver.content) > 20
    with Image.open(io.BytesIO(pub_ver.content)) as parsed:
        assert parsed.format == "WEBP"

    pub_unver = client.get(f"/api/organizations/{org_local.id}/logo")
    assert pub_unver.status_code == 200
    assert pub_unver.headers["cache-control"] == "public, max-age=0, must-revalidate"
    assert pub_unver.headers.get("etag") == pub_ver.headers.get("etag")

    # Missing file on disk -> 404 gracefully (no stack trace or local path leak)
    db.refresh(org_local)
    Path(org_local.logo_storage_path).unlink()
    missing_disk = client.get(f"/api/organizations/{org_local.id}/logo")
    assert missing_disk.status_code == 404
    assert "organization-logos" not in missing_disk.text

    # Tampered DB path pointing to another org or sibling directory rejected (404)
    other_org_file = Path(
        storage_service.save_organization_logo(_png_bytes(), org_sb.id).storage_path
    )
    org_local.logo_storage_path = str(other_org_file)
    db.commit()
    cross_db_res = client.get(f"/api/organizations/{org_local.id}/logo")
    assert cross_db_res.status_code == 404
    assert str(other_org_file) not in cross_db_res.text

    # Supabase private streaming + missing object 404 + no signed URL / secret leakage
    monkeypatch.setattr(storage_service.settings, "supabase_url", "https://example.supabase.co")
    monkeypatch.setattr(storage_service.settings, "supabase_service_role_key", "sb_private_secret")
    sb_logo_bytes = _png_bytes((200, 200))
    org_sb.logo_storage_provider = "supabase"
    org_sb.logo_storage_bucket = "custom-org-logos"
    org_sb.logo_storage_path = f"custom-org-logos/{org_sb.id}/logo.webp"
    org_sb.logo_mime_type = "image/webp"
    db.commit()

    sb_calls: list[dict] = []

    def _sb_handler(method: str, url: str, **kw):
        if method == "GET" and url.endswith(f"/object/custom-org-logos/{org_sb.id}/logo.webp"):
            return httpx.Response(200, content=sb_logo_bytes)
        return httpx.Response(404)

    monkeypatch.setattr(httpx, "Client", lambda *a, **kw: _StubSbHttp(_sb_handler, sb_calls))
    sb_pub = client.get(f"/api/organizations/{org_sb.id}/logo")
    assert sb_pub.status_code == 200
    assert sb_pub.content == sb_logo_bytes
    assert "sb_private_secret" not in str(sb_pub.headers)
    assert sb_calls[0]["url"] == f"https://example.supabase.co/storage/v1/object/custom-org-logos/{org_sb.id}/logo.webp"

    # Missing Supabase object -> 404 gracefully
    monkeypatch.setattr(httpx, "Client", lambda *a, **kw: _StubSbHttp(lambda m, u, **k: httpx.Response(404), sb_calls))
    assert client.get(f"/api/organizations/{org_sb.id}/logo").status_code == 404


# ── 4. Step 4.4.2 Audit Fixes: ETag/304, Rate Limit, Ownership, SB Rollback ──


def test_public_org_logo_etag_304_replacement_and_delete_no_stale_serving(
    client: TestClient, db: Session, isolated_logo_env, monkeypatch
):
    org = Organization(name="EtagOrg", slug=f"etag-{uuid.uuid4().hex[:6]}")
    db.add(org)
    db.flush()
    _, tok = _make_org_user(db, email="etag_owner@test.com", org=org, org_role="owner")
    db.commit()

    # Upload initial logo locally
    r1 = client.post(
        "/api/recruiter/company/logo",
        headers={"Authorization": f"Bearer {tok}"},
        files={"file": ("v1.png", io.BytesIO(_png_bytes((220, 110))), "image/png")},
    )
    assert r1.status_code == 200
    url1 = r1.json()["data"]["logoUrl"]

    res1 = client.get(url1)
    assert res1.status_code == 200
    etag1 = res1.headers["etag"]
    assert res1.headers["cache-control"] == "public, max-age=0, must-revalidate"
    assert str(org.id) not in etag1
    assert "organization-logos" not in etag1

    # Conditional GET returns 304 for exact, weak, comma-list, and wildcard If-None-Match
    for inm in (etag1, f"W/{etag1}", f'"other", {etag1}', "*"):
        not_mod = client.get(url1, headers={"If-None-Match": inm})
        assert not_mod.status_code == 304
        assert not_mod.content == b""
        assert not_mod.headers["etag"] == etag1
        assert not_mod.headers["cache-control"] == "public, max-age=0, must-revalidate"
        assert not_mod.headers["x-content-type-options"] == "nosniff"
        assert not_mod.headers["content-security-policy"] == "default-src 'none'"
        assert not_mod.headers["cross-origin-resource-policy"] == "cross-origin"

    # Replace logo -> distinct ?v= URL and different ETag; stale ETag returns 200 with updated bytes
    r2 = client.post(
        "/api/recruiter/company/logo",
        headers={"Authorization": f"Bearer {tok}"},
        files={"file": ("v2.png", io.BytesIO(_png_bytes((300, 150), transparent=False)), "image/png")},
    )
    assert r2.status_code == 200
    url2 = r2.json()["data"]["logoUrl"]
    assert url2 != url1

    stale_check = client.get(url1, headers={"If-None-Match": etag1})
    assert stale_check.status_code == 200
    etag2 = stale_check.headers["etag"]
    assert etag2 != etag1

    # Delete logo -> old versioned URL and unversioned URL immediately return 404 (no stale serving), even with If-None-Match
    del_res = client.delete("/api/recruiter/company/logo", headers={"Authorization": f"Bearer {tok}"})
    assert del_res.status_code == 200

    for target_url in (url1, url2, f"/api/organizations/{org.id}/logo"):
        after_del = client.get(target_url, headers={"If-None-Match": etag2})
        assert after_del.status_code == 404
        assert after_del.headers.get("cache-control") == "no-store"

    # Supabase conditional GET answers 304 from DB metadata WITHOUT downloading remote object
    monkeypatch.setattr(storage_service.settings, "supabase_url", "https://example.supabase.co")
    monkeypatch.setattr(storage_service.settings, "supabase_service_role_key", "sb_secret_key")
    org.logo_storage_provider = "supabase"
    org.logo_storage_bucket = "organization-logos"
    org.logo_storage_path = f"organization-logos/{org.id}/sb_v1.webp"
    org.logo_mime_type = "image/webp"
    org.logo_file_size = 1234
    org.logo_updated_at = datetime.now(timezone.utc)
    db.commit()

    sb_payload = _png_bytes((150, 150))
    sb_calls: list[dict] = []
    monkeypatch.setattr(
        httpx,
        "Client",
        lambda *a, **kw: _StubSbHttp(lambda m, u, **k: httpx.Response(200, content=sb_payload), sb_calls),
    )

    first_sb = client.get(f"/api/organizations/{org.id}/logo")
    assert first_sb.status_code == 200
    assert len(sb_calls) == 1
    sb_etag = first_sb.headers["etag"]

    sb_calls.clear()
    cond_sb = client.get(f"/api/organizations/{org.id}/logo", headers={"If-None-Match": sb_etag})
    assert cond_sb.status_code == 304
    assert sb_calls == []  # Zero Supabase HTTP GET requests on matching If-None-Match!


def test_public_org_logo_rate_limit_and_redis_failure_fallback(
    client: TestClient, db: Session, isolated_logo_env, monkeypatch
):
    org = Organization(name="RateOrg", slug=f"rate-{uuid.uuid4().hex[:6]}")
    db.add(org)
    db.flush()
    _, tok = _make_org_user(db, email="rate_owner@test.com", org=org, org_role="owner")
    db.commit()

    up = client.post(
        "/api/recruiter/company/logo",
        headers={"Authorization": f"Bearer {tok}"},
        files={"file": ("rate.png", io.BytesIO(_png_bytes()), "image/png")},
    )
    assert up.status_code == 200
    logo_url = up.json()["data"]["logoUrl"]

    # Simulate realistic Explore Jobs load (e.g. 30 requests) succeeds cleanly without 429
    for _ in range(30):
        assert client.get(logo_url, headers={"X-Real-IP": "198.51.100.10"}).status_code == 200

    # Simulate Redis failure -> falls back seamlessly to in-memory limiter and enforces 429 after 120 requests
    class _BrokenRedis:
        async def incr(self, key):
            raise ConnectionError("Redis connection lost")

    monkeypatch.setattr(rate_limit_module.redis_manager, "get_client", lambda: _BrokenRedis())
    monkeypatch.setattr(rate_limit_module.redis_manager, "_is_connected", True)

    for _ in range(120):
        res = client.get(logo_url, headers={"X-Real-IP": "198.51.100.20"})
        assert res.status_code == 200

    blocked = client.get(logo_url, headers={"X-Real-IP": "198.51.100.20"})
    assert blocked.status_code == 429
    assert "retry-after" in blocked.headers


def test_org_logo_enqueue_ownership_validation_and_supabase_rollback_cleanup(
    client: TestClient, db: Session, isolated_logo_env, monkeypatch
):
    org_a = Organization(name="OwnerOrgA", slug=f"own-a-{uuid.uuid4().hex[:6]}")
    org_b = Organization(name="OwnerOrgB", slug=f"own-b-{uuid.uuid4().hex[:6]}")
    db.add_all([org_a, org_b])
    db.flush()
    _, tok_a = _make_org_user(db, email="own_a@test.com", org=org_a, org_role="owner")
    db.commit()

    # Direct helper checks: cross-org & malformed paths must never enqueue deletion jobs
    now = datetime.now(timezone.utc)
    other_local = storage_service.save_organization_logo(_png_bytes(), org_b.id).storage_path
    assert (
        recruiter_api._queue_previous_org_logo_deletion(
            db,
            expected_org_id=org_a.id,
            old_path=other_local,
            old_provider="local",
            old_bucket="organization-logos",
            now=now,
        )
        is None
    )
    assert (
        recruiter_api._queue_previous_org_logo_deletion(
            db,
            expected_org_id=org_a.id,
            old_path=f"organization-logos/{org_b.id}/foreign.webp",
            old_provider="supabase",
            old_bucket="organization-logos",
            now=now,
        )
        is None
    )
    assert (
        recruiter_api._queue_previous_org_logo_deletion(
            db,
            expected_org_id=org_a.id,
            old_path=f"avatars/{org_a.id}/wrong_resource.webp",
            old_provider="supabase",
            old_bucket="avatars",
            now=now,
        )
        is None
    )
    assert (
        recruiter_api._queue_previous_org_logo_deletion(
            db,
            expected_org_id=org_a.id,
            old_path="../escape.webp",
            old_provider="local",
            old_bucket="organization-logos",
            now=now,
        )
        is None
    )
    assert db.query(StorageDeletionJob).filter(StorageDeletionJob.resource_type == "organization_logo").count() == 0

    # End-to-end tampered DB path on Org A pointing to Org B's local file must NOT enqueue deletion on DELETE
    org_a.logo_storage_provider = "local"
    org_a.logo_storage_bucket = "organization-logos"
    org_a.logo_storage_path = other_local
    db.commit()

    tampered_del = client.delete("/api/recruiter/company/logo", headers={"Authorization": f"Bearer {tok_a}"})
    assert tampered_del.status_code == 200
    assert db.query(StorageDeletionJob).filter(StorageDeletionJob.resource_type == "organization_logo").count() == 0
    assert Path(other_local).is_file()

    # Supabase rollback cleanup: POST upload succeeds remotely, DB commit fails -> remote DELETE cleans up uncommitted object
    monkeypatch.setattr(storage_service.settings, "app_env", "production")
    monkeypatch.setattr(storage_service.settings, "supabase_url", "https://example.supabase.co")
    monkeypatch.setattr(storage_service.settings, "supabase_service_role_key", "sb_rollback_secret")

    org_a.logo_storage_provider = "supabase"
    org_a.logo_storage_bucket = "organization-logos"
    org_a.logo_storage_path = f"organization-logos/{org_a.id}/existing_sb.webp"
    db.commit()

    sb_calls: list[dict] = []
    monkeypatch.setattr(
        httpx,
        "Client",
        lambda *a, **kw: _StubSbHttp(lambda m, u, **k: httpx.Response(200, json={"Key": "ok"}), sb_calls),
    )

    orig_audit = recruiter_api.record_audit_log
    sb_commit_armed = False

    def _arm_sb_on_audit(*args, **kwargs):
        nonlocal sb_commit_armed
        sb_commit_armed = True
        return orig_audit(*args, **kwargs)

    orig_commit = Session.commit

    def _boom_sb_commit(self_sess):
        if sb_commit_armed:
            raise RuntimeError("Simulated Supabase DB commit failure")
        return orig_commit(self_sess)

    monkeypatch.setattr(recruiter_api, "record_audit_log", _arm_sb_on_audit)
    monkeypatch.setattr(Session, "commit", _boom_sb_commit)
    with pytest.raises(RuntimeError, match="Simulated Supabase DB commit failure"):
        client.post(
            "/api/recruiter/company/logo",
            headers={"Authorization": f"Bearer {tok_a}"},
            files={"file": ("sb_fail.png", io.BytesIO(_png_bytes()), "image/png")},
        )
    monkeypatch.setattr(Session, "commit", orig_commit)
    monkeypatch.setattr(recruiter_api, "record_audit_log", orig_audit)

    methods = [c["method"] for c in sb_calls]
    assert methods == ["POST", "DELETE"]
    uploaded_url = sb_calls[0]["url"]
    deleted_url = sb_calls[1]["url"]
    assert f"/object/organization-logos/{org_a.id}/" in uploaded_url
    assert deleted_url == uploaded_url

    db.expire_all()
    org_a_after = db.query(Organization).filter(Organization.id == org_a.id).first()
    assert org_a_after.logo_storage_path == f"organization-logos/{org_a.id}/existing_sb.webp"

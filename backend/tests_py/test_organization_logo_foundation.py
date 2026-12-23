"""
Phase 3 Step 1 Tests — Organization Logo Foundation:
1. Dedicated `manage_organization_branding` RBAC permission isolation (OWNER, ADMIN, Platform Admin).
2. Organization model logo storage metadata fields & `supabase_org_logos_bucket` setting.
3. Logo validation & sanitization (wide, square, transparent PNG, EXIF strip, SVG/GIF/animated/malformed/size/bomb).
4. Isolated storage paths (`organization-logos/`), production fail-closed 503, and local fallback.
5. Deletion worker `resource_type="organization_logo"` containment, retries, bucket drift, and abandoned cleanup recovery.
"""

from __future__ import annotations

import io
import os
import tempfile
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
from PIL import Image, ImageDraw
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker
from starlette.requests import Request

from app.core.config import Settings
from app.core.database import Base
from app.core.security import (
    ORG_ROLE_PERMISSIONS,
    OrgRole,
    hash_password,
    is_authorized_org_user,
)
from app.db.models.organization import Organization, OrganizationMembership
from app.db.models.storage_deletion_job import StorageDeletionJob
from app.db.models.user import User
from app.services.consent import ConsentService
from app.services.storage import deletion_worker, storage_service
from app.services.storage.avatar_image_service import (
    MAX_ORG_LOGO_HEIGHT,
    MAX_ORG_LOGO_UPLOAD_BYTES,
    MAX_ORG_LOGO_WIDTH,
    OrganizationLogoValidationError,
    validate_and_sanitize_organization_logo,
)
from app.services.storage.deletion_worker import (
    _WORKER_SUPABASE_DELETE_TIMEOUT_SECONDS,
    claim_and_process_jobs,
    cleanup_abandoned_staged_files,
)
from tests_py.pg_test_utils import require_safe_test_postgres_url
from app.services.storage.storage_service import (
    OrganizationLogoStorageError,
    StorageDeleteError,
    delete_from_storage,
    get_org_logos_bucket,
    get_private_avatars_dir,
    get_private_org_logos_dir,
    get_private_storage_dir,
    save_candidate_avatar,
    save_organization_logo,
    validate_safe_local_storage_path,
)


def _make_img(
    fmt: str = "PNG",
    size: tuple[int, int] = (200, 100),
    mode: str = "RGBA",
    color: tuple[int, ...] = (15, 90, 200, 255),
) -> bytes:
    img = Image.new(mode, size, color)
    buf = io.BytesIO()
    img.save(buf, format=fmt)
    return buf.getvalue()


def _make_transparent_logo_png(size: tuple[int, int] = (400, 100)) -> bytes:
    # Fully transparent canvas with opaque brand badge in the middle
    img = Image.new("RGBA", size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rectangle([100, 20, 300, 80], fill=(37, 99, 235, 255))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _make_exif_logo_jpg(size: tuple[int, int] = (400, 200), orientation: int = 6) -> bytes:
    img = Image.new("RGB", size, (25, 65, 190))
    draw = ImageDraw.Draw(img)
    draw.rectangle([0, 0, 120, 80], fill=(220, 40, 40))

    exif = Image.Exif()
    exif[0x0112] = orientation
    exif[0x010F] = "CameraBrand"
    gps_ifd = exif.get_ifd(0x8825)
    gps_ifd[1] = "N"
    gps_ifd[2] = (12.0, 34.0, 56.0)

    buf = io.BytesIO()
    img.save(buf, format="JPEG", exif=exif.tobytes(), quality=95)
    return buf.getvalue()


def _make_animated(fmt: str = "WEBP") -> bytes:
    f1 = Image.new("RGBA", (64, 64), (255, 0, 0, 255))
    f2 = Image.new("RGBA", (64, 64), (0, 255, 0, 255))
    buf = io.BytesIO()
    f1.save(buf, format=fmt, save_all=True, append_images=[f2], duration=100, loop=0)
    return buf.getvalue()


def _dummy_request(org_id: uuid.UUID | None = None) -> Request:
    headers = []
    if org_id is not None:
        headers.append((b"x-organization-id", str(org_id).encode("utf-8")))
    return Request({"type": "http", "headers": headers})


class _StubHttpxClient:
    def __init__(self, outcomes: dict[str, list[httpx.Response | Exception]], calls: list[dict], timeout=None):
        self._outcomes = outcomes
        self._calls = calls
        self._timeout = timeout

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def _next(self, method: str, url: str, **kwargs) -> httpx.Response:
        self._calls.append({"method": method, "url": url, "timeout": self._timeout, **kwargs})
        queue = self._outcomes.get(method, [])
        if not queue:
            return httpx.Response(200)
        item = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(item, Exception):
            raise item
        return item

    def post(self, url: str, content=None, json=None, headers=None):
        return self._next("POST", url, content=content, json=json, headers=headers)

    def delete(self, url: str, headers=None):
        return self._next("DELETE", url, headers=headers)


def _configure_supabase(monkeypatch, bucket: str = "organization-logos") -> None:
    monkeypatch.setattr(storage_service.settings, "supabase_url", "https://example.supabase.co")
    monkeypatch.setattr(storage_service.settings, "supabase_service_role_key", "sb_service_role_secret")
    monkeypatch.setattr(storage_service.settings, "supabase_key", None)
    monkeypatch.setattr(storage_service.settings, "supabase_anon_key", None)
    monkeypatch.setattr(storage_service.settings, "supabase_org_logos_bucket", bucket)


@pytest.fixture
def isolated_org_storage(monkeypatch, tmp_path):
    monkeypatch.setattr(storage_service.settings, "storage_dir", str(tmp_path))
    monkeypatch.setattr(storage_service.settings, "app_env", "testing")
    monkeypatch.setattr(storage_service.settings, "supabase_url", None)
    monkeypatch.setattr(storage_service.settings, "supabase_service_role_key", None)
    monkeypatch.setattr(storage_service.settings, "supabase_key", None)
    monkeypatch.setattr(storage_service.settings, "supabase_anon_key", None)
    monkeypatch.setattr(storage_service.settings, "supabase_org_logos_bucket", "organization-logos")
    monkeypatch.setattr(storage_service.settings, "supabase_avatars_bucket", "avatars")
    return tmp_path


# ── 1. Permissions & Configuration ────────────────────────────────────────────


def test_manage_organization_branding_permission_isolation(db: Session):
    assert "manage_organization_branding" in ORG_ROLE_PERMISSIONS[OrgRole.OWNER.value]
    assert "manage_organization_branding" in ORG_ROLE_PERMISSIONS[OrgRole.ADMIN.value]
    assert "manage_organization_branding" not in ORG_ROLE_PERMISSIONS[OrgRole.RECRUITER.value]
    assert "manage_organization_branding" not in ORG_ROLE_PERMISSIONS[OrgRole.HIRING_MANAGER.value]

    # Other organization permissions must remain unchanged
    assert "manage_organization" not in ORG_ROLE_PERMISSIONS[OrgRole.ADMIN.value]
    assert "manage_settings" not in ORG_ROLE_PERMISSIONS[OrgRole.RECRUITER.value]

    org1 = Organization(name="BrandCorp", slug=f"brand-{uuid.uuid4().hex[:6]}")
    org2 = Organization(name="OtherCorp", slug=f"other-{uuid.uuid4().hex[:6]}")
    db.add_all([org1, org2])
    db.flush()

    def _make_member(email: str, platform_role: str, org_role: str | None, org: Organization | None) -> User:
        u = User(
            email=email,
            full_name=email,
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
        return u

    owner_u = _make_member("owner@brand.com", "recruiter", OrgRole.OWNER.value, org1)
    admin_u = _make_member("orgadmin@brand.com", "recruiter", OrgRole.ADMIN.value, org1)
    recruiter_u = _make_member("rec@brand.com", "recruiter", OrgRole.RECRUITER.value, org1)
    hm_u = _make_member("hm@brand.com", "recruiter", OrgRole.HIRING_MANAGER.value, org1)
    cand_u = _make_member("cand@brand.com", "candidate", None, None)
    plat_admin_u = _make_member("sysadmin@brand.com", "admin", None, None)
    other_org_owner_u = _make_member("owner@other.com", "recruiter", OrgRole.OWNER.value, org2)
    db.commit()

    perms = ("manage_organization_branding",)
    assert is_authorized_org_user(owner_u, org1.id, db, _dummy_request(org1.id), perms) is True
    assert is_authorized_org_user(admin_u, org1.id, db, _dummy_request(org1.id), perms) is True
    assert is_authorized_org_user(plat_admin_u, org1.id, db, _dummy_request(org1.id), perms) is True

    assert is_authorized_org_user(recruiter_u, org1.id, db, _dummy_request(org1.id), perms) is False
    assert is_authorized_org_user(hm_u, org1.id, db, _dummy_request(org1.id), perms) is False
    assert is_authorized_org_user(cand_u, org1.id, db, _dummy_request(org1.id), perms) is False
    assert is_authorized_org_user(other_org_owner_u, org1.id, db, _dummy_request(org1.id), perms) is False


def test_org_logo_bucket_setting_and_nullable_model_columns(db: Session):
    assert Settings().supabase_org_logos_bucket == "organization-logos"

    org = Organization(name="NullableLogoOrg", slug=f"null-logo-{uuid.uuid4().hex[:6]}")
    db.add(org)
    db.commit()
    db.refresh(org)

    assert org.logo_url is None
    assert org.logo_storage_path is None
    assert org.logo_storage_provider is None
    assert org.logo_storage_bucket is None
    assert org.logo_mime_type is None
    assert org.logo_file_size is None
    assert org.logo_updated_at is None


# ── 2. Logo Validation & Processing ───────────────────────────────────────────


def test_org_logo_validation_wide_square_and_transparent_png():
    # 1. Wide 4:1 logo (2048x512) -> scaled proportionally to 1024x256
    wide_png = _make_img(fmt="PNG", size=(2048, 512), mode="RGB", color=(10, 40, 120))
    wide_res = validate_and_sanitize_organization_logo(wide_png)
    assert wide_res.mime_type == "image/webp"
    assert wide_res.extension == "webp"
    assert wide_res.width == MAX_ORG_LOGO_WIDTH == 1024
    assert wide_res.height == 256
    assert wide_res.file_size == len(wide_res.content)

    # 2. Square 1:1 logo (1024x1024) -> scaled proportionally to 512x512 without distortion
    sq_webp = _make_img(fmt="WEBP", size=(1024, 1024), mode="RGB", color=(20, 140, 90))
    sq_res = validate_and_sanitize_organization_logo(sq_webp)
    assert sq_res.width == MAX_ORG_LOGO_HEIGHT == 512
    assert sq_res.height == 512

    # 3. Smaller logo (400x200) -> preserves dimensions and transparent PNG background
    trans_png = _make_transparent_logo_png(size=(400, 100))
    trans_res = validate_and_sanitize_organization_logo(trans_png)
    assert trans_res.has_transparency is True
    assert trans_res.width == 400
    assert trans_res.height == 100
    with Image.open(io.BytesIO(trans_res.content)) as out:
        assert out.format == "WEBP"
        assert out.mode == "RGBA"
        # Top-left corner stays transparent (alpha == 0); center badge stays opaque
        assert out.getpixel((5, 5))[3] == 0
        assert out.getpixel((200, 50))[3] == 255


def test_org_logo_validation_applies_exif_and_strips_metadata():
    oriented = _make_exif_logo_jpg(size=(400, 200), orientation=6)
    res = validate_and_sanitize_organization_logo(oriented)
    assert res.width == 200
    assert res.height == 400

    with Image.open(io.BytesIO(res.content)) as out:
        assert len(out.getexif()) == 0
        assert "exif" not in out.info
        assert "xmp" not in out.info


def test_org_logo_validation_rejects_svg_gif_animated_malformed_oversized_and_bombs(monkeypatch):
    svg = b'<svg xmlns="http://www.w3.org/2000/svg"><circle cx="5" cy="5" r="5"/></svg>'
    gif = _make_img(fmt="GIF", size=(64, 64), mode="RGB", color=(1, 2, 3))
    anim_webp = _make_animated("WEBP")
    anim_png = _make_animated("PNG")
    valid_png = _make_img(fmt="PNG", size=(128, 128), mode="RGB", color=(10, 20, 30))
    truncated_png = valid_png[: len(valid_png) // 2]

    for bad in (b"", svg, gif, anim_webp, anim_png, truncated_png, b"not-an-image"):
        with pytest.raises(OrganizationLogoValidationError) as exc:
            validate_and_sanitize_organization_logo(bad)
        assert exc.value.status_code == 400

    oversized = b"\x89PNG\r\n\x1a\n" + b"0" * MAX_ORG_LOGO_UPLOAD_BYTES
    with pytest.raises(OrganizationLogoValidationError) as over_exc:
        validate_and_sanitize_organization_logo(oversized)
    assert over_exc.value.status_code == 413

    bomb_png = _make_img(fmt="PNG", size=(4096, 4096), mode="RGB", color=(255, 255, 255))
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 2_000_000)
    with pytest.raises(OrganizationLogoValidationError, match="decompression"):
        validate_and_sanitize_organization_logo(bomb_png)


# ── 3. Isolated Storage Paths & Production Fail-Closed ────────────────────────


def test_save_organization_logo_supabase_and_local_path_isolation(monkeypatch, tmp_path):
    org_id = uuid.uuid4()
    logo_bytes = _make_transparent_logo_png((300, 120))

    # 1. Production + successful Supabase upload -> private organization-logos bucket (no auto-creation, no local file)
    monkeypatch.setattr(storage_service.settings, "storage_dir", str(tmp_path))
    monkeypatch.setattr(storage_service.settings, "app_env", "production")
    _configure_supabase(monkeypatch, bucket="custom-org-logos")

    calls: list[dict] = []
    outcomes = {
        "POST": [
            httpx.Response(201, json={"Key": "ok"}),
        ]
    }
    monkeypatch.setattr(httpx, "Client", lambda *a, **kw: _StubHttpxClient(outcomes, calls))

    stored = save_organization_logo(logo_bytes, org_id)
    assert stored.storage_provider == "supabase"
    assert stored.storage_bucket == "custom-org-logos"
    assert stored.storage_path.startswith(f"custom-org-logos/{org_id}/")
    assert stored.storage_path.endswith(".webp")
    assert stored.has_transparency is True
    assert len(calls) == 1
    assert not (tmp_path / "organization-logos").exists()

    # 1b. Development + missing bucket -> auto-creates private bucket (public=False) and retries cleanly
    monkeypatch.setattr(storage_service.settings, "app_env", "development")
    dev_calls: list[dict] = []
    dev_outcomes = {
        "POST": [
            httpx.Response(404, json={"message": "Bucket not found"}),
            httpx.Response(200, json={"name": "custom-org-logos"}),
            httpx.Response(201, json={"Key": "ok"}),
        ]
    }
    monkeypatch.setattr(httpx, "Client", lambda *a, **kw: _StubHttpxClient(dev_outcomes, dev_calls))
    dev_stored = save_organization_logo(logo_bytes, org_id)
    assert dev_stored.storage_provider == "supabase"
    assert dev_calls[1]["json"] == {"id": "custom-org-logos", "name": "custom-org-logos", "public": False}

    # 2. Local fallback in testing -> isolated inside organization-logos/{org_id}/, separate from avatars/resumes
    monkeypatch.setattr(storage_service.settings, "app_env", "testing")
    monkeypatch.setattr(storage_service.settings, "supabase_url", None)
    monkeypatch.setattr(storage_service.settings, "supabase_service_role_key", None)
    monkeypatch.setattr(storage_service.settings, "supabase_org_logos_bucket", "organization-logos")

    local_stored = save_organization_logo(logo_bytes, org_id)
    local_p = Path(local_stored.storage_path)
    assert local_stored.storage_provider == "local"
    assert local_stored.storage_bucket == get_org_logos_bucket() == "organization-logos"
    assert local_p.is_file()
    assert local_p.resolve().is_relative_to(get_private_org_logos_dir().resolve())
    assert not local_p.resolve().is_relative_to(get_private_avatars_dir().resolve())
    assert not local_p.resolve().is_relative_to(get_private_storage_dir().resolve())


def test_save_organization_logo_production_fails_closed_503(monkeypatch, tmp_path):
    monkeypatch.setattr(storage_service.settings, "storage_dir", str(tmp_path))
    monkeypatch.setattr(storage_service.settings, "app_env", "production")
    org_id = uuid.uuid4()
    logo_bytes = _make_transparent_logo_png((200, 100))

    # Unconfigured Supabase -> 503, no local file
    monkeypatch.setattr(storage_service.settings, "supabase_url", None)
    monkeypatch.setattr(storage_service.settings, "supabase_service_role_key", None)
    with pytest.raises(OrganizationLogoStorageError) as err1:
        save_organization_logo(logo_bytes, org_id)
    assert err1.value.status_code == 503
    assert not (tmp_path / "organization-logos").exists()

    # Failed HTTP upload in production -> 503, no secret leak, no local write
    _configure_supabase(monkeypatch, bucket="organization-logos")
    calls: list[dict] = []
    outcomes = {"POST": [httpx.Response(500, text="sb_service_role_secret https://example.supabase.co")]}
    monkeypatch.setattr(httpx, "Client", lambda *a, **kw: _StubHttpxClient(outcomes, calls))
    with pytest.raises(OrganizationLogoStorageError) as err2:
        save_organization_logo(logo_bytes, org_id)
    assert err2.value.status_code == 503
    assert "sb_service_role_secret" not in err2.value.detail
    assert "example.supabase.co" not in err2.value.detail
    assert not (tmp_path / "organization-logos").exists()


def test_org_logo_path_validation_isolates_from_avatars_and_resumes(isolated_org_storage):
    avatar_file = Path(save_candidate_avatar(_make_img("PNG", (64, 64)), uuid.uuid4()).storage_path)
    resume_file = get_private_storage_dir() / "secret_cv.pdf"
    resume_file.write_bytes(b"%PDF-1.4\nKeep\n")

    for forbidden in (str(avatar_file), str(resume_file), "../../etc/passwd"):
        with pytest.raises(StorageDeleteError, match="Security violation"):
            validate_safe_local_storage_path(forbidden, require_org_logos_dir=True)
        with pytest.raises(StorageDeleteError, match="Security violation"):
            delete_from_storage(
                "local",
                forbidden,
                bucket="organization-logos",
                raise_on_error=True,
                require_org_logos_dir=True,
            )

    assert avatar_file.is_file()
    assert resume_file.is_file()


# ── 4. Worker Deletion, Bucket Drift & Abandoned Cleanup Recovery ─────────────


def test_worker_organization_logo_deletion_containment_and_bucket_drift(
    db: Session, monkeypatch, isolated_org_storage
):
    db.query(StorageDeletionJob).delete()
    db.commit()

    org_id = uuid.uuid4()
    org = Organization(id=org_id, name="DriftCorp", slug=f"drift-{uuid.uuid4().hex[:6]}")
    db.add(org)
    db.flush()

    valid_logo = Path(save_organization_logo(_make_transparent_logo_png((200, 100)), org_id).storage_path)
    avatar_target = Path(save_candidate_avatar(_make_img("PNG", (64, 64)), uuid.uuid4()).storage_path)
    resume_target = get_private_storage_dir() / "resume_target.pdf"
    resume_target.write_bytes(b"%PDF-1.4\nKeep\n")

    _configure_supabase(monkeypatch, bucket="org-logos-v1")
    calls: list[dict] = []
    outcomes = {
        "DELETE": [
            httpx.Response(503, text="Transient failure"),
            httpx.Response(200, json={"message": "Deleted"}),
        ]
    }
    monkeypatch.setattr(httpx, "Client", lambda *a, **kw: _StubHttpxClient(outcomes, calls, timeout=kw.get("timeout")))

    j_local_ok = StorageDeletionJob(
        storage_provider="local",
        storage_path=str(valid_logo),
        storage_bucket="org-logos-v1",
        resource_type="organization_logo",
        job_status="pending",
        retry_count=0,
        max_retries=5,
        next_retry_at=datetime.now(timezone.utc) - timedelta(seconds=1),
    )
    j_local_bad_avatar = StorageDeletionJob(
        storage_provider="local",
        storage_path=str(avatar_target),
        storage_bucket="org-logos-v1",
        resource_type="organization_logo",
        job_status="pending",
        retry_count=0,
        max_retries=5,
        next_retry_at=datetime.now(timezone.utc) - timedelta(seconds=1),
    )
    j_local_bad_resume = StorageDeletionJob(
        storage_provider="local",
        storage_path=str(resume_target),
        storage_bucket="org-logos-v1",
        resource_type="organization_logo",
        job_status="pending",
        retry_count=0,
        max_retries=5,
        next_retry_at=datetime.now(timezone.utc) - timedelta(seconds=1),
    )
    j_sb_logo = StorageDeletionJob(
        storage_provider="supabase",
        storage_path=f"org-logos-v1/{org_id}/brand.webp",
        storage_bucket="org-logos-v1",
        resource_type="organization_logo",
        job_status="pending",
        retry_count=0,
        max_retries=5,
        next_retry_at=datetime.now(timezone.utc) - timedelta(seconds=1),
    )
    # Cross-boundary check: resume job cannot target valid_logo in organization-logos/
    j_resume_bad_logo = StorageDeletionJob(
        storage_provider="local",
        storage_path=str(valid_logo),
        storage_bucket="resumes",
        resource_type="resume",
        job_status="pending",
        retry_count=0,
        max_retries=5,
        next_retry_at=datetime.now(timezone.utc) - timedelta(seconds=1),
    )
    db.add_all([j_local_ok, j_local_bad_avatar, j_local_bad_resume, j_sb_logo, j_resume_bad_logo])
    db.commit()

    # Change configured org logo bucket after jobs were created
    monkeypatch.setattr(storage_service.settings, "supabase_org_logos_bucket", "org-logos-v2")

    first = claim_and_process_jobs(db, batch_size=20)
    assert first["succeeded"] == 1
    assert first["failed"] == 4

    db.refresh(j_local_ok)
    assert j_local_ok.job_status == "completed"
    assert not valid_logo.exists()

    for bad_job in (j_local_bad_avatar, j_local_bad_resume, j_resume_bad_logo):
        db.refresh(bad_job)
        assert bad_job.job_status == "exhausted"
        assert "Security violation" in (bad_job.last_error or "")

    assert avatar_target.is_file()
    assert resume_target.is_file()

    # Supabase org-logo job retries using persisted bucket "org-logos-v1" and succeeds
    db.refresh(j_sb_logo)
    assert j_sb_logo.job_status == "failed"
    assert j_sb_logo.retry_count == 1
    assert calls[0]["url"] == f"https://example.supabase.co/storage/v1/object/org-logos-v1/{org_id}/brand.webp"

    j_sb_logo.next_retry_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    db.commit()
    second = claim_and_process_jobs(db, batch_size=10)
    assert second["succeeded"] == 1
    db.refresh(j_sb_logo)
    assert j_sb_logo.job_status == "completed"
    assert calls[1]["url"] == f"https://example.supabase.co/storage/v1/object/org-logos-v1/{org_id}/brand.webp"


def test_cleanup_abandoned_staged_files_covers_org_logos_and_recovers_crash(
    db: Session, isolated_org_storage
):
    db.query(StorageDeletionJob).delete()
    db.commit()

    # 1. Uncommitted crash recovery: Organization still owns original logo path
    org = Organization(name="LogoCrashOrg", slug=f"logo-crash-{uuid.uuid4().hex[:6]}")
    db.add(org)
    db.flush()
    stored = save_organization_logo(_make_transparent_logo_png((200, 100)), org.id)
    orig_logo = Path(stored.storage_path)
    staged_crash_logo = Path(f"{orig_logo}.deleting_1234abcd")
    os.replace(orig_logo, staged_crash_logo)
    org.logo_storage_path = str(orig_logo)
    org.logo_storage_provider = "local"
    org.logo_storage_bucket = "organization-logos"
    db.commit()

    # 2. Truly abandoned stale staged logo file -> removed
    abandoned_dir = get_private_org_logos_dir() / str(uuid.uuid4())
    abandoned_dir.mkdir(parents=True, exist_ok=True)
    stale_abandoned = abandoned_dir / "old_brand.webp.deleting_deadbeef"
    stale_abandoned.write_bytes(b"stale")
    fresh_staged = abandoned_dir / "fresh_brand.webp.deleting_cafebabe"
    fresh_staged.write_bytes(b"fresh")
    live_logo = abandoned_dir / "live_brand.webp"
    live_logo.write_bytes(b"live")

    stale_ts = time.time() - 7200
    os.utime(staged_crash_logo, (stale_ts, stale_ts))
    os.utime(stale_abandoned, (stale_ts, stale_ts))
    os.utime(live_logo, (stale_ts, stale_ts))

    removed = cleanup_abandoned_staged_files(max_age_seconds=1800, db=db)
    assert removed == 1
    assert orig_logo.is_file()
    assert not staged_crash_logo.exists()
    assert not stale_abandoned.exists()
    assert fresh_staged.is_file()
    assert live_logo.is_file()


# ── 5. Organization Logo Ownership Protection & Locking ───────────────────────


def test_org_logo_active_reference_protection_local_staged_and_supabase_with_retry_and_exhaustion(
    db: Session, monkeypatch, isolated_org_storage
):
    db.query(StorageDeletionJob).delete()
    db.commit()

    # 1. Local staged `.deleting_*` referencing active Organization.logo_storage_path (original path)
    org_local = Organization(name="ActiveLocalOrg", slug=f"active-local-{uuid.uuid4().hex[:6]}")
    db.add(org_local)
    db.flush()
    stored_local = save_organization_logo(_make_transparent_logo_png((200, 100)), org_local.id)
    orig_local = Path(stored_local.storage_path)
    staged_local = Path(f"{orig_local}.deleting_deadbeef")
    os.replace(orig_local, staged_local)
    org_local.logo_storage_path = str(orig_local)
    org_local.logo_storage_provider = "local"
    org_local.logo_storage_bucket = "organization-logos"

    # 2. Supabase active reference (bucket-prefixed on org, tested against bounded 3s timeout when cleared)
    org_sb = Organization(name="ActiveSbOrg", slug=f"active-sb-{uuid.uuid4().hex[:6]}")
    db.add(org_sb)
    db.flush()
    sb_key = f"{org_sb.id}/brand.webp"
    sb_full = f"organization-logos/{sb_key}"
    org_sb.logo_storage_path = sb_full
    org_sb.logo_storage_provider = "supabase"
    org_sb.logo_storage_bucket = "organization-logos"
    db.commit()

    _configure_supabase(monkeypatch, bucket="organization-logos")
    sb_calls: list[dict] = []
    monkeypatch.setattr(
        httpx,
        "Client",
        lambda *a, **kw: _StubHttpxClient({"DELETE": [httpx.Response(200)]}, sb_calls, timeout=kw.get("timeout")),
    )

    j_local_staged = StorageDeletionJob(
        storage_provider="local",
        storage_path=str(staged_local),
        storage_bucket="organization-logos",
        resource_type="organization_logo",
        job_status="pending",
        max_retries=2,
        next_retry_at=datetime.now(timezone.utc) - timedelta(seconds=1),
    )
    j_sb_active = StorageDeletionJob(
        storage_provider="supabase",
        storage_path=sb_key,  # bucket-relative key matching org's bucket-prefixed logo_storage_path
        storage_bucket="organization-logos",
        resource_type="organization_logo",
        job_status="pending",
        max_retries=3,
        next_retry_at=datetime.now(timezone.utc) - timedelta(seconds=1),
    )
    db.add_all([j_local_staged, j_sb_active])
    db.commit()

    # Both fail with bounded ActiveOrganizationLogoReferenceError (retryable, zero deletions)
    first = claim_and_process_jobs(db, batch_size=10)
    assert first["succeeded"] == 0
    assert first["failed"] == 2
    assert staged_local.is_file()
    assert sb_calls == []

    db.refresh(j_local_staged)
    db.refresh(j_sb_active)
    assert j_local_staged.job_status == "failed"
    assert j_local_staged.retry_count == 1
    assert "Security violation" not in (j_local_staged.last_error or "")
    assert "Active reference conflict" in (j_local_staged.last_error or "")
    assert j_local_staged.next_retry_at is not None

    # Second conflict on local job reaches max_retries=2 -> exhausted permanently without deleting file
    j_local_staged.next_retry_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    j_sb_active.next_retry_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    # Clear Supabase org reference before retry #2 -> succeeds with bounded 3s timeout
    org_sb.logo_storage_path = None
    db.commit()

    second = claim_and_process_jobs(db, batch_size=10)
    assert second["succeeded"] == 1
    assert second["failed"] == 1

    db.refresh(j_local_staged)
    db.refresh(j_sb_active)
    assert j_local_staged.job_status == "exhausted"
    assert j_local_staged.retry_count == 2
    assert staged_local.is_file()

    assert j_sb_active.job_status == "completed"
    assert len(sb_calls) == 1
    assert sb_calls[0]["method"] == "DELETE"
    assert sb_calls[0]["timeout"] == _WORKER_SUPABASE_DELETE_TIMEOUT_SECONDS
    assert sb_calls[0]["url"] == f"https://example.supabase.co/storage/v1/object/organization-logos/{sb_key}"


def test_org_logo_malformed_flat_nested_and_missing_org_fail_closed_zero_deletes(
    db: Session, monkeypatch, isolated_org_storage
):
    db.query(StorageDeletionJob).delete()
    db.commit()

    real_org = Organization(name="RealOrg", slug=f"real-org-{uuid.uuid4().hex[:6]}")
    db.add(real_org)
    db.commit()

    logos_dir = get_private_org_logos_dir()
    flat_local = logos_dir / "flat_logo.webp"
    flat_local.write_bytes(b"KEEP_FLAT")

    bad_uuid_dir = logos_dir / "not-a-uuid"
    bad_uuid_dir.mkdir(parents=True, exist_ok=True)
    malformed_uuid_local = bad_uuid_dir / "brand.webp"
    malformed_uuid_local.write_bytes(b"KEEP_BAD_UUID")

    nested_dir = logos_dir / str(real_org.id) / "extra"
    nested_dir.mkdir(parents=True, exist_ok=True)
    nested_local = nested_dir / "nested.webp"
    nested_local.write_bytes(b"KEEP_NESTED")

    missing_org_id = uuid.uuid4()
    missing_org_local = Path(save_organization_logo(_make_transparent_logo_png((120, 60)), missing_org_id).storage_path)

    _configure_supabase(monkeypatch, bucket="organization-logos")
    sb_calls: list[dict] = []
    monkeypatch.setattr(
        httpx,
        "Client",
        lambda *a, **kw: _StubHttpxClient({"DELETE": [httpx.Response(200)]}, sb_calls, timeout=kw.get("timeout")),
    )

    rejected = [
        StorageDeletionJob(
            storage_provider="local",
            storage_path=str(flat_local),
            storage_bucket="organization-logos",
            resource_type="organization_logo",
            job_status="pending",
            next_retry_at=datetime.now(timezone.utc) - timedelta(seconds=1),
        ),
        StorageDeletionJob(
            storage_provider="local",
            storage_path=str(malformed_uuid_local),
            storage_bucket="organization-logos",
            resource_type="organization_logo",
            job_status="pending",
            next_retry_at=datetime.now(timezone.utc) - timedelta(seconds=1),
        ),
        StorageDeletionJob(
            storage_provider="local",
            storage_path=str(nested_local),
            storage_bucket="organization-logos",
            resource_type="organization_logo",
            job_status="pending",
            next_retry_at=datetime.now(timezone.utc) - timedelta(seconds=1),
        ),
        StorageDeletionJob(
            storage_provider="local",
            storage_path=str(missing_org_local),
            storage_bucket="organization-logos",
            resource_type="organization_logo",
            job_status="pending",
            next_retry_at=datetime.now(timezone.utc) - timedelta(seconds=1),
        ),
        StorageDeletionJob(
            storage_provider="supabase",
            storage_path="organization-logos/flat.webp",
            storage_bucket="organization-logos",
            resource_type="organization_logo",
            job_status="pending",
            next_retry_at=datetime.now(timezone.utc) - timedelta(seconds=1),
        ),
        StorageDeletionJob(
            storage_provider="supabase",
            storage_path="organization-logos/not-a-uuid/brand.webp",
            storage_bucket="organization-logos",
            resource_type="organization_logo",
            job_status="pending",
            next_retry_at=datetime.now(timezone.utc) - timedelta(seconds=1),
        ),
        StorageDeletionJob(
            storage_provider="supabase",
            storage_path=f"organization-logos/{real_org.id}/nested/brand.webp",
            storage_bucket="organization-logos",
            resource_type="organization_logo",
            job_status="pending",
            next_retry_at=datetime.now(timezone.utc) - timedelta(seconds=1),
        ),
        StorageDeletionJob(
            storage_provider="supabase",
            storage_path=f"organization-logos/{missing_org_id}/brand.webp",
            storage_bucket="organization-logos",
            resource_type="organization_logo",
            job_status="pending",
            next_retry_at=datetime.now(timezone.utc) - timedelta(seconds=1),
        ),
        StorageDeletionJob(
            storage_provider="local",
            storage_path=str(missing_org_local),
            storage_bucket="organization-logos",
            resource_type="unknown_type",
            job_status="pending",
            next_retry_at=datetime.now(timezone.utc) - timedelta(seconds=1),
        ),
    ]
    db.add_all(rejected)
    db.commit()

    stats = claim_and_process_jobs(db, batch_size=20)
    assert stats["succeeded"] == 0
    assert stats["failed"] == len(rejected)
    assert sb_calls == []

    for job in rejected:
        db.refresh(job)
        assert job.job_status == "exhausted"

    assert flat_local.is_file()
    assert malformed_uuid_local.is_file()
    assert nested_local.is_file()
    assert missing_org_local.is_file()


def test_org_logo_legacy_null_resource_and_cross_org_lock_isolation(
    db: Session, monkeypatch, isolated_org_storage
):
    db.query(StorageDeletionJob).delete()
    db.commit()

    org_a = Organization(name="OrgA", slug=f"orga-{uuid.uuid4().hex[:6]}")
    org_b = Organization(name="OrgB", slug=f"orgb-{uuid.uuid4().hex[:6]}")
    db.add_all([org_a, org_b])
    db.flush()

    logo_a_old = Path(save_organization_logo(_make_transparent_logo_png((120, 60)), org_a.id).storage_path)
    logo_b_active = Path(save_organization_logo(_make_transparent_logo_png((120, 60)), org_b.id).storage_path)
    org_a.logo_storage_path = None
    org_b.logo_storage_path = str(logo_b_active)
    org_b.logo_storage_provider = "local"
    org_b.logo_storage_bucket = "organization-logos"
    db.commit()

    locked_ids: list[uuid.UUID] = []
    orig_lock = ConsentService.lock_organization_row

    def _spy_lock(session, org_id):
        locked_ids.append(uuid.UUID(str(org_id)))
        return orig_lock(session, org_id)

    monkeypatch.setattr(ConsentService, "lock_organization_row", classmethod(lambda cls, s, oid: _spy_lock(s, oid)))

    _configure_supabase(monkeypatch, bucket="organization-logos")
    sb_calls: list[dict] = []
    monkeypatch.setattr(
        httpx,
        "Client",
        lambda *a, **kw: _StubHttpxClient({"DELETE": [httpx.Response(200)]}, sb_calls, timeout=kw.get("timeout")),
    )

    # 1. Legacy null-resource local job targeting Org A's cleared logo -> locks Org A and deletes
    j_legacy_local_ok = StorageDeletionJob(
        storage_provider="local",
        storage_path=str(logo_a_old),
        storage_bucket="organization-logos",
        resource_type=None,
        job_status="pending",
        next_retry_at=datetime.now(timezone.utc) - timedelta(seconds=1),
    )
    # 2. Legacy null-resource Supabase job targeting Org B's active logo -> locks Org B, blocks
    j_legacy_sb_active_b = StorageDeletionJob(
        storage_provider="supabase",
        storage_path=f"organization-logos/{org_b.id}/active.webp",
        storage_bucket="organization-logos",
        resource_type=None,
        job_status="pending",
        next_retry_at=datetime.now(timezone.utc) - timedelta(seconds=1),
    )
    # 3. Cross-org job targeting Org B's active local logo -> locks Org B (not Org A!), blocks
    org_b.logo_storage_path = str(logo_b_active)
    j_cross_local_b = StorageDeletionJob(
        storage_provider="local",
        storage_path=str(logo_b_active),
        storage_bucket="organization-logos",
        resource_type="organization_logo",
        job_status="pending",
        next_retry_at=datetime.now(timezone.utc) - timedelta(seconds=1),
    )
    # 4. Ambiguous legacy Supabase job with missing bucket + organization-logos/ prefix -> fails closed
    j_legacy_sb_missing_bucket = StorageDeletionJob(
        storage_provider="supabase",
        storage_path=f"organization-logos/{org_a.id}/ambiguous.webp",
        storage_bucket=None,
        resource_type=None,
        job_status="pending",
        next_retry_at=datetime.now(timezone.utc) - timedelta(seconds=1),
    )
    # Set org_b active Supabase logo for j_legacy_sb_active_b test after capturing local path check cleanly:
    # Run j_legacy_local_ok, j_cross_local_b, j_legacy_sb_missing_bucket first, then set Supabase active ref
    db.add_all([j_legacy_local_ok, j_cross_local_b, j_legacy_sb_missing_bucket])
    db.commit()

    first = claim_and_process_jobs(db, batch_size=10)
    assert first["succeeded"] == 1
    assert first["failed"] == 2
    assert org_a.id in locked_ids
    assert org_b.id in locked_ids
    assert not logo_a_old.exists()
    assert logo_b_active.is_file()

    db.refresh(j_legacy_local_ok)
    db.refresh(j_cross_local_b)
    db.refresh(j_legacy_sb_missing_bucket)
    assert j_legacy_local_ok.job_status == "completed"
    assert j_cross_local_b.job_status == "failed"
    assert j_legacy_sb_missing_bucket.job_status == "exhausted"

    # Now verify legacy null-resource Supabase job locks Org B and protects its active Supabase logo
    org_b.logo_storage_path = f"organization-logos/{org_b.id}/active.webp"
    org_b.logo_storage_provider = "supabase"
    db.add(j_legacy_sb_active_b)
    db.commit()

    second = claim_and_process_jobs(db, batch_size=10)
    assert second["succeeded"] == 0
    assert second["failed"] >= 1
    assert sb_calls == []
    db.refresh(j_legacy_sb_active_b)
    assert j_legacy_sb_active_b.job_status == "failed"
    assert "Active reference conflict" in (j_legacy_sb_active_b.last_error or "")


def test_cross_resource_avatar_and_org_logo_isolation(db: Session, isolated_org_storage):
    db.query(StorageDeletionJob).delete()
    db.commit()

    org = Organization(name="IsoOrg", slug=f"iso-{uuid.uuid4().hex[:6]}")
    db.add(org)
    db.flush()

    org_logo = Path(save_organization_logo(_make_transparent_logo_png((120, 60)), org.id).storage_path)
    avatar_file = Path(save_candidate_avatar(_make_img("PNG", (64, 64)), uuid.uuid4()).storage_path)
    db.commit()

    j_avatar_on_logo = StorageDeletionJob(
        storage_provider="local",
        storage_path=str(org_logo),
        storage_bucket="avatars",
        resource_type="avatar",
        job_status="pending",
        next_retry_at=datetime.now(timezone.utc) - timedelta(seconds=1),
    )
    j_logo_on_avatar = StorageDeletionJob(
        storage_provider="local",
        storage_path=str(avatar_file),
        storage_bucket="organization-logos",
        resource_type="organization_logo",
        job_status="pending",
        next_retry_at=datetime.now(timezone.utc) - timedelta(seconds=1),
    )
    db.add_all([j_avatar_on_logo, j_logo_on_avatar])
    db.commit()

    stats = claim_and_process_jobs(db, batch_size=10)
    assert stats["succeeded"] == 0
    assert stats["failed"] == 2
    assert org_logo.is_file()
    assert avatar_file.is_file()

    db.refresh(j_avatar_on_logo)
    db.refresh(j_logo_on_avatar)
    assert j_avatar_on_logo.job_status == "exhausted"
    assert j_logo_on_avatar.job_status == "exhausted"


def test_pg_worker_org_logo_deletion_synchronizes_on_for_update(monkeypatch, tmp_path):
    """Live PostgreSQL FOR UPDATE synchronization proof for organization_logo deletion."""
    pg_url = require_safe_test_postgres_url(
        "Set HIRINGWALA_TEST_POSTGRES_URL to a dedicated PostgreSQL test DB to run org-logo PG concurrency tests."
    )

    engine = create_engine(pg_url, pool_pre_ping=True)
    Base.metadata.create_all(bind=engine)
    PgSession = sessionmaker(bind=engine, autocommit=False, autoflush=False)

    monkeypatch.setattr(storage_service.settings, "storage_dir", str(tmp_path))
    monkeypatch.setattr(storage_service.settings, "app_env", "testing")
    monkeypatch.setattr(storage_service.settings, "supabase_url", None)
    monkeypatch.setattr(storage_service.settings, "supabase_service_role_key", None)
    monkeypatch.setattr(storage_service.settings, "supabase_org_logos_bucket", "organization-logos")

    sess = PgSession()
    org = Organization(name="PgLockOrg", slug=f"pglock-{uuid.uuid4().hex[:6]}")
    sess.add(org)
    sess.commit()
    sess.refresh(org)
    org_id = org.id
    sess.close()

    try:
        stale_logo = Path(save_organization_logo(_make_transparent_logo_png((160, 80)), org_id).storage_path)
        js = PgSession()
        job = StorageDeletionJob(
            storage_provider="local",
            storage_path=str(stale_logo),
            storage_bucket="organization-logos",
            resource_type="organization_logo",
            job_status="pending",
            next_retry_at=datetime.now(timezone.utc) - timedelta(seconds=1),
        )
        js.add(job)
        js.commit()
        job_id = job.id
        js.close()

        orig_lock = ConsentService.lock_organization_row
        orig_session_commit = Session.commit
        holder_locked = threading.Event()
        waiter_entering = threading.Event()
        waiter_acquired = threading.Event()
        holder_committed = threading.Event()
        observations: dict[str, bool] = {
            "waiter_blocked_while_holder_uncommitted": False,
            "waiter_acquired_after_holder_commit": False,
        }

        def _tracked_commit(self_sess):
            if threading.current_thread().name == "pg-org-worker" and holder_locked.is_set() and waiter_entering.is_set():
                holder_committed.set()
            return orig_session_commit(self_sess)

        def _guarded_lock(cls, db_sess, oid):
            tname = threading.current_thread().name
            if tname == "pg-org-worker":
                locked = orig_lock(db_sess, oid)
                holder_locked.set()
                assert waiter_entering.wait(timeout=10)
                observations["waiter_blocked_while_holder_uncommitted"] = not waiter_acquired.wait(timeout=0.4)
                return locked
            if tname == "pg-org-replacer":
                assert holder_locked.wait(timeout=10)
                waiter_entering.set()
                locked = orig_lock(db_sess, oid)
                waiter_acquired.set()
                observations["waiter_acquired_after_holder_commit"] = holder_committed.is_set()
                return locked
            return orig_lock(db_sess, oid)

        monkeypatch.setattr(Session, "commit", _tracked_commit)
        monkeypatch.setattr(ConsentService, "lock_organization_row", classmethod(_guarded_lock))

        errs: list[Exception] = []
        worker_stats: dict[str, int] = {}

        def _run_worker():
            ws = PgSession()
            try:
                worker_stats.update(claim_and_process_jobs(ws, batch_size=5))
            except Exception as exc:
                errs.append(exc)
            finally:
                ws.close()

        def _run_concurrent_replacer():
            rs = PgSession()
            try:
                locked_org = ConsentService.lock_organization_row(rs, org_id)
                assert locked_org is not None
                new_stored = save_organization_logo(_make_transparent_logo_png((160, 80)), org_id)
                locked_org.logo_storage_path = new_stored.storage_path
                locked_org.logo_storage_provider = "local"
                locked_org.logo_storage_bucket = "organization-logos"
                rs.commit()
            except Exception as exc:
                errs.append(exc)
                rs.rollback()
            finally:
                rs.close()

        tw = threading.Thread(target=_run_worker, name="pg-org-worker")
        tr = threading.Thread(target=_run_concurrent_replacer, name="pg-org-replacer")
        tw.start()
        tr.start()
        tw.join(timeout=15)
        tr.join(timeout=15)

        assert not errs
        assert worker_stats.get("succeeded") == 1
        assert observations["waiter_blocked_while_holder_uncommitted"] is True
        assert observations["waiter_acquired_after_holder_commit"] is True

        chk = PgSession()
        try:
            final_org = chk.query(Organization).filter(Organization.id == org_id).first()
            assert final_org is not None and final_org.logo_storage_path is not None
            assert Path(final_org.logo_storage_path).is_file()
            assert not stale_logo.exists()
            assert chk.query(StorageDeletionJob).filter(StorageDeletionJob.id == job_id).first().job_status == "completed"
        finally:
            chk.close()
    finally:
        cln = PgSession()
        try:
            cln.execute(text("DELETE FROM storage_deletion_jobs WHERE storage_path LIKE :p"), {"p": f"%{org_id}%"})
            cln.execute(text("DELETE FROM organizations WHERE id = :id"), {"id": org_id})
            cln.commit()
        finally:
            cln.close()
        engine.dispose()


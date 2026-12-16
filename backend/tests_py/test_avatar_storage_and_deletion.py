"""
Phase 2 Tests — Candidate Avatar Validation, Sanitization, Private Storage,
Durable Deletion Worker Integration, and Account Deletion Cleanup.
"""

from __future__ import annotations

import io
import os
import tempfile
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient
import httpx
from PIL import Image, ImageDraw
import pytest
from sqlalchemy.orm import Session

from app.api import candidate as candidate_api
from app.core.security import create_access_token, hash_password
from app.db.models.resume import Resume
from app.db.models.storage_deletion_job import StorageDeletionJob
from app.db.models.user import User
from app.services.storage import deletion_worker, storage_service
from app.services.storage.avatar_image_service import (
    MAX_AVATAR_DIMENSION,
    MAX_AVATAR_UPLOAD_BYTES,
    AvatarValidationError,
    validate_and_sanitize_avatar,
)
from app.services.storage.deletion_worker import (
    claim_and_process_jobs,
    cleanup_abandoned_staged_files,
)
from app.services.storage.storage_service import (
    AvatarStorageError,
    StorageDeleteError,
    delete_from_storage,
    get_avatars_bucket,
    get_private_avatars_dir,
    get_private_storage_dir,
    save_candidate_avatar,
    validate_safe_local_storage_path,
    validate_supabase_object_path,
)


def _make_image_bytes(
    fmt: str = "JPEG",
    size: tuple[int, int] = (200, 100),
    mode: str = "RGB",
    color: tuple[int, ...] | str = (30, 120, 210),
    exif_bytes: bytes | None = None,
) -> bytes:
    img = Image.new(mode, size, color)
    buf = io.BytesIO()
    save_kwargs: dict = {"format": fmt}
    if exif_bytes is not None:
        save_kwargs["exif"] = exif_bytes
    img.save(buf, **save_kwargs)
    return buf.getvalue()


def _make_oriented_image_bytes(exif_orientation: int = 6) -> bytes:
    """Create a 400x200 image with a distinct red top-left quadrant and EXIF orientation."""
    img = Image.new("RGB", (400, 200), (20, 40, 200))
    draw = ImageDraw.Draw(img)
    draw.rectangle([0, 0, 199, 99], fill=(220, 30, 30))

    exif = Image.Exif()
    exif[0x0112] = exif_orientation  # Orientation
    exif[0x010F] = "TestCamera"       # Make
    exif[0x0110] = "ModelX"           # Model
    # GPS IFD pointer tag (34853) / GPSVersionID + GPSLatitudeRef inside IFD 0x8825
    gps_ifd = exif.get_ifd(0x8825)
    gps_ifd[1] = "N"
    gps_ifd[2] = (19.0, 4.0, 34.0)
    gps_ifd[3] = "E"
    gps_ifd[4] = (72.0, 52.0, 39.0)

    buf = io.BytesIO()
    img.save(buf, format="JPEG", exif=exif.tobytes(), quality=95)
    return buf.getvalue()


def _make_animated_bytes(fmt: str = "WEBP") -> bytes:
    f1 = Image.new("RGBA", (64, 64), (255, 0, 0, 255))
    f2 = Image.new("RGBA", (64, 64), (0, 0, 255, 255))
    buf = io.BytesIO()
    f1.save(
        buf,
        format=fmt,
        save_all=True,
        append_images=[f2],
        duration=100,
        loop=0,
    )
    return buf.getvalue()


def _configure_supabase(monkeypatch, bucket: str = "avatars") -> None:
    monkeypatch.setattr(storage_service.settings, "supabase_url", "https://example.supabase.co")
    monkeypatch.setattr(storage_service.settings, "supabase_service_role_key", "sb_service_role_secret")
    monkeypatch.setattr(storage_service.settings, "supabase_key", None)
    monkeypatch.setattr(storage_service.settings, "supabase_anon_key", None)
    monkeypatch.setattr(storage_service.settings, "supabase_avatars_bucket", bucket)


def _create_candidate_user(db: Session, email: str) -> tuple[User, str]:
    user = User(
        email=email,
        full_name="Avatar Test Candidate",
        role="candidate",
        password_hash=hash_password("StrongPass@2026!"),
        is_verified=True,
        is_active=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    token = create_access_token(user_id=user.id, role=user.role, email=user.email)
    return user, token


class _StubHttpxClient:
    def __init__(self, outcomes: dict[str, list[httpx.Response | Exception]], calls: list[dict]):
        self._outcomes = outcomes
        self._calls = calls

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def _next(self, method: str, url: str, **kwargs) -> httpx.Response:
        self._calls.append({"method": method, "url": url, **kwargs})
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


@pytest.fixture
def isolated_storage(monkeypatch, tmp_path):
    monkeypatch.setattr(storage_service.settings, "storage_dir", str(tmp_path))
    monkeypatch.setattr(storage_service.settings, "supabase_url", None)
    monkeypatch.setattr(storage_service.settings, "supabase_service_role_key", None)
    monkeypatch.setattr(storage_service.settings, "supabase_key", None)
    monkeypatch.setattr(storage_service.settings, "supabase_anon_key", None)
    monkeypatch.setattr(storage_service.settings, "supabase_avatars_bucket", "avatars")
    return tmp_path


# ── 1. Image Validation & Sanitization ────────────────────────────────────────


@pytest.mark.parametrize(
    ("fmt", "mode", "color"),
    [
        ("JPEG", "RGB", (20, 140, 200)),
        ("PNG", "RGBA", (20, 140, 200, 180)),
        ("WEBP", "RGB", (60, 180, 90)),
    ],
)
def test_avatar_validation_accepts_jpeg_png_webp_and_reencodes_webp(fmt, mode, color):
    raw = _make_image_bytes(fmt=fmt, size=(300, 200), mode=mode, color=color)
    result = validate_and_sanitize_avatar(raw)

    assert result.mime_type == "image/webp"
    assert result.extension == "webp"
    assert result.file_size == len(result.content)
    assert result.width == 300
    assert result.height == 200
    assert result.source_format == fmt

    with Image.open(io.BytesIO(result.content)) as out_img:
        assert out_img.format == "WEBP"
        assert out_img.size == (300, 200)
        assert len(out_img.getexif()) == 0


def test_avatar_validation_rejects_svg_gif_animated_and_spoofed_bytes():
    svg_bytes = b'<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"><script>alert(1)</script></svg>'
    xml_svg_bytes = b'<?xml version="1.0"?><svg xmlns="http://www.w3.org/2000/svg"></svg>'
    gif_bytes = _make_image_bytes(fmt="GIF", size=(64, 64), mode="RGB", color=(10, 20, 30))
    bmp_bytes = _make_image_bytes(fmt="BMP", size=(64, 64), mode="RGB", color=(10, 20, 30))
    animated_webp = _make_animated_bytes("WEBP")
    animated_png = _make_animated_bytes("PNG")
    spoofed_exe = b"MZ\x90\x00\x03\x00\x00\x00This is an executable pretending to be JPEG"
    spoofed_pdf = b"%PDF-1.7\n1 0 obj\n<<>>\nendobj\n"

    for bad_payload in (
        b"",
        svg_bytes,
        xml_svg_bytes,
        gif_bytes,
        bmp_bytes,
        animated_webp,
        animated_png,
        spoofed_exe,
        spoofed_pdf,
        b"not-an-image-at-all",
    ):
        with pytest.raises(AvatarValidationError) as exc_info:
            validate_and_sanitize_avatar(bad_payload)
        assert exc_info.value.status_code == 400


def test_avatar_validation_rejects_oversized_and_malformed_images():
    oversized = b"\xff\xd8\xff" + b"0" * MAX_AVATAR_UPLOAD_BYTES
    with pytest.raises(AvatarValidationError) as exc_info:
        validate_and_sanitize_avatar(oversized)
    assert exc_info.value.status_code == 413

    valid_png = _make_image_bytes(fmt="PNG", size=(200, 200))
    truncated_png = valid_png[: len(valid_png) // 2]
    with pytest.raises(AvatarValidationError):
        validate_and_sanitize_avatar(truncated_png)

    valid_jpg = _make_image_bytes(fmt="JPEG", size=(200, 200))
    truncated_jpg = valid_jpg[: len(valid_jpg) // 2]
    with pytest.raises(AvatarValidationError):
        validate_and_sanitize_avatar(truncated_jpg)


def test_avatar_validation_rejects_decompression_bomb(monkeypatch):
    # Highly compressible 4096x4096 uniform PNG (small byte size, 16.7M pixels)
    bomb_png = _make_image_bytes(fmt="PNG", size=(4096, 4096), color=(255, 255, 255))
    assert len(bomb_png) < MAX_AVATAR_UPLOAD_BYTES

    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 2_000_000)
    with pytest.raises(AvatarValidationError, match="decompression"):
        validate_and_sanitize_avatar(bomb_png)


def test_avatar_validation_applies_exif_orientation_strips_metadata_and_resizes():
    # Input is 400x200 landscape with EXIF orientation 6 (90 deg CW -> portrait 200x400) + GPS IFD
    oriented_jpg = _make_oriented_image_bytes(exif_orientation=6)
    result = validate_and_sanitize_avatar(oriented_jpg)

    assert result.width == 200
    assert result.height == 400

    with Image.open(io.BytesIO(result.content)) as out_img:
        assert out_img.size == (200, 400)
        assert len(out_img.getexif()) == 0
        assert "exif" not in out_img.info
        assert "xmp" not in out_img.info
        # After 90 deg CW rotation, original top-left red block moves to top-right
        top_right_px = out_img.getpixel((175, 25))
        top_left_px = out_img.getpixel((25, 25))
        assert top_right_px[0] > 180 and top_right_px[2] < 80
        assert top_left_px[2] > 150 and top_left_px[0] < 80

    # Large non-square image scales proportionally so neither side exceeds 512px
    large_png = _make_image_bytes(fmt="PNG", size=(1600, 800))
    resized = validate_and_sanitize_avatar(large_png)
    assert resized.width == MAX_AVATAR_DIMENSION
    assert resized.height == 256


# ── 2. Storage Integration (Supabase & Local) & Path Validation ───────────────


def test_save_candidate_avatar_supabase_private_bucket_and_object_path(monkeypatch, tmp_path):
    monkeypatch.setattr(storage_service.settings, "storage_dir", str(tmp_path))
    _configure_supabase(monkeypatch, bucket="custom-avatars")

    calls: list[dict] = []
    # First POST returns 404 (bucket missing), creates private bucket, second POST succeeds 201
    outcomes = {
        "POST": [
            httpx.Response(404, json={"message": "Bucket not found"}),
            httpx.Response(200, json={"name": "custom-avatars"}),
            httpx.Response(201, json={"Key": "ok"}),
        ]
    }
    monkeypatch.setattr(httpx, "Client", lambda *a, **kw: _StubHttpxClient(outcomes, calls))

    uid = uuid.uuid4()
    raw_png = _make_image_bytes(fmt="PNG", size=(128, 128))
    stored = save_candidate_avatar(raw_png, uid)

    assert stored.storage_provider == "supabase"
    assert stored.storage_bucket == "custom-avatars"
    assert stored.storage_path.startswith(f"custom-avatars/{uid}/")
    assert stored.storage_path.endswith(".webp")
    assert stored.mime_type == "image/webp"

    assert len(calls) == 3
    assert calls[0]["url"].startswith(f"https://example.supabase.co/storage/v1/object/custom-avatars/{uid}/")
    assert calls[0]["headers"]["Authorization"] == "Bearer sb_service_role_secret"
    assert calls[0]["headers"]["Content-Type"] == "image/webp"
    assert calls[1]["url"] == "https://example.supabase.co/storage/v1/bucket"
    assert calls[1]["json"] == {"id": "custom-avatars", "name": "custom-avatars", "public": False}

    # No duplicate file placed in resumes directory
    assert not any(get_private_storage_dir().iterdir())


def test_save_candidate_avatar_local_directory_isolation(isolated_storage):
    uid = uuid.uuid4()
    raw_jpg = _make_image_bytes(fmt="JPEG", size=(600, 300))
    stored = save_candidate_avatar(raw_jpg, uid)

    assert stored.storage_provider == "local"
    assert stored.storage_bucket == get_avatars_bucket() == "avatars"
    stored_path = Path(stored.storage_path)
    assert stored_path.is_file()
    assert stored_path.suffix == ".webp"
    assert stored_path.resolve().is_relative_to(get_private_avatars_dir().resolve())
    assert not stored_path.resolve().is_relative_to(get_private_storage_dir().resolve())


def test_avatar_safe_path_validation_blocks_traversal_and_resumes_dir(isolated_storage):
    resumes_file = get_private_storage_dir() / "resume.pdf"
    resumes_file.write_bytes(b"%PDF-1.4\n")

    with pytest.raises(StorageDeleteError, match="Security violation"):
        validate_safe_local_storage_path(str(resumes_file), require_avatars_dir=True)

    with pytest.raises(StorageDeleteError, match="Security violation"):
        validate_safe_local_storage_path("../../etc/passwd", require_avatars_dir=True)

    with pytest.raises(StorageDeleteError, match="Security violation"):
        validate_supabase_object_path("avatars/../../resumes/secret.pdf", bucket="avatars")

    with pytest.raises(StorageDeleteError, match="Security violation"):
        validate_supabase_object_path("avatars/%2e%2e/secret.webp", bucket="avatars")

    with pytest.raises(StorageDeleteError, match="Security violation"):
        validate_supabase_object_path("avatars/user/file.webp?token=jwt", bucket="avatars")

    assert (
        validate_supabase_object_path("avatars/user-1/pic.webp", bucket="avatars")
        == "user-1/pic.webp"
    )


# ── 3. Durable Deletion Worker, Retries & Abandoned File Cleanup ──────────────


def test_worker_processes_avatar_jobs_supabase_and_retries(db: Session, monkeypatch, isolated_storage):
    db.query(StorageDeletionJob).delete()
    db.commit()

    _configure_supabase(monkeypatch, bucket="avatars")
    calls: list[dict] = []
    outcomes = {
        "DELETE": [
            httpx.Response(503, text="Upstream outage"),
            httpx.Response(200, json={"message": "Deleted"}),
        ]
    }
    monkeypatch.setattr(httpx, "Client", lambda *a, **kw: _StubHttpxClient(outcomes, calls))

    uid = uuid.uuid4()
    sb_job = StorageDeletionJob(
        storage_provider="supabase",
        storage_path=f"avatars/{uid}/photo.webp",
        storage_bucket="avatars",
        job_status="pending",
        retry_count=0,
        max_retries=3,
        next_retry_at=datetime.now(timezone.utc) - timedelta(seconds=1),
    )
    malicious_job = StorageDeletionJob(
        storage_provider="supabase",
        storage_path="avatars/../../etc/passwd",
        storage_bucket="avatars",
        job_status="pending",
        retry_count=0,
        max_retries=3,
        next_retry_at=datetime.now(timezone.utc) - timedelta(seconds=1),
    )
    db.add_all([sb_job, malicious_job])
    db.commit()

    first_run = claim_and_process_jobs(db, batch_size=10)
    assert first_run["failed"] == 2

    db.refresh(sb_job)
    db.refresh(malicious_job)
    assert sb_job.job_status == "failed"
    assert sb_job.retry_count == 1
    assert sb_job.next_retry_at is not None
    # Traversal job is immediately exhausted with zero HTTP calls
    assert malicious_job.job_status == "exhausted"
    assert "Security violation" in (malicious_job.last_error or "")
    assert len(calls) == 1
    assert calls[0]["url"] == f"https://example.supabase.co/storage/v1/object/avatars/{uid}/photo.webp"

    # Make retry immediately eligible and run worker again
    sb_job.next_retry_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    db.commit()

    second_run = claim_and_process_jobs(db, batch_size=10)
    assert second_run["succeeded"] == 1
    db.refresh(sb_job)
    assert sb_job.job_status == "completed"
    assert sb_job.last_error is None


def test_cleanup_abandoned_staged_files_covers_avatars_and_resumes_safely(isolated_storage, db: Session):
    resumes_dir = get_private_storage_dir()
    avatars_user_dir = get_private_avatars_dir() / str(uuid.uuid4())
    avatars_user_dir.mkdir(parents=True, exist_ok=True)

    stale_resume = resumes_dir / "old.pdf.deleting_abc12345"
    fresh_resume = resumes_dir / "new.pdf.deleting_def67890"
    stale_avatar = avatars_user_dir / "old.webp.deleting_11223344"
    fresh_avatar = avatars_user_dir / "new.webp.deleting_55667788"
    live_avatar = avatars_user_dir / "live.webp"

    for p in (stale_resume, fresh_resume, stale_avatar, fresh_avatar, live_avatar):
        p.write_bytes(b"data")

    outside_dir = Path(tempfile.mkdtemp())
    outside_stale = outside_dir / "outside.webp.deleting_99999999"
    outside_stale.write_bytes(b"keep-me")

    stale_ts = time.time() - 7200
    os.utime(stale_resume, (stale_ts, stale_ts))
    os.utime(stale_avatar, (stale_ts, stale_ts))
    os.utime(live_avatar, (stale_ts, stale_ts))
    os.utime(outside_stale, (stale_ts, stale_ts))

    try:
        removed = cleanup_abandoned_staged_files(max_age_seconds=1800, db=db)
        assert removed == 2
        assert not stale_resume.exists()
        assert not stale_avatar.exists()
        assert fresh_resume.exists()
        assert fresh_avatar.exists()
        assert live_avatar.exists()
        assert outside_stale.exists()
    finally:
        if outside_stale.exists():
            outside_stale.unlink()
        if outside_dir.exists():
            outside_dir.rmdir()


# ── 4. Account Deletion Integration & Resume Regressions ─────────────────────


def test_delete_account_with_local_avatar_and_resume_cleans_both(
    client: TestClient, db: Session, isolated_storage
):
    db.query(StorageDeletionJob).delete()
    db.commit()

    cand, token = _create_candidate_user(db, "acct_with_avatar@test.com")
    stored_avatar = save_candidate_avatar(_make_image_bytes("PNG", (200, 200)), cand.id)
    avatar_file = Path(stored_avatar.storage_path)
    assert avatar_file.is_file()

    resume_file = get_private_storage_dir() / f"{uuid.uuid4()}_cv.pdf"
    resume_file.write_bytes(b"%PDF-1.4\nCandidate CV\n")

    cand.avatar_storage_path = stored_avatar.storage_path
    cand.avatar_storage_provider = stored_avatar.storage_provider
    cand.avatar_storage_bucket = stored_avatar.storage_bucket
    cand.avatar_mime_type = stored_avatar.mime_type
    cand.avatar_file_size = stored_avatar.file_size
    cand.avatar_updated_at = datetime.now(timezone.utc)

    db.add(
        Resume(
            candidate_id=cand.id,
            filename="cv.pdf",
            file_type="pdf",
            file_size=resume_file.stat().st_size,
            storage_provider="local",
            storage_path=str(resume_file),
            storage_bucket="resumes",
        )
    )
    db.commit()

    res = client.delete(
        "/api/candidate/delete-account",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert res.status_code == 200, res.text
    assert res.json()["success"] is True

    assert db.query(User).filter(User.id == cand.id).first() is None
    assert not avatar_file.exists()
    assert not resume_file.exists()

    jobs = db.query(StorageDeletionJob).all()
    assert len(jobs) == 2
    buckets = {j.storage_bucket for j in jobs}
    assert buckets == {"avatars", "resumes"}
    assert {j.resource_type for j in jobs} == {"avatar", "resume"}
    assert all(j.job_status == "completed" for j in jobs)


def test_delete_account_with_supabase_avatar_defers_failed_delete_to_worker(
    client: TestClient, db: Session, monkeypatch, isolated_storage
):
    db.query(StorageDeletionJob).delete()
    db.commit()
    _configure_supabase(monkeypatch, bucket="avatars")

    cand, token = _create_candidate_user(db, "acct_sb_avatar@test.com")
    avatar_obj_path = f"avatars/{cand.id}/{uuid.uuid4()}.webp"
    cand.avatar_storage_path = avatar_obj_path
    cand.avatar_storage_provider = "supabase"
    cand.avatar_storage_bucket = "avatars"
    cand.avatar_mime_type = "image/webp"
    cand.avatar_file_size = 1234
    db.commit()

    calls: list[dict] = []
    outcomes = {
        "DELETE": [
            httpx.Response(500, text="Transient Supabase error"),
            httpx.Response(200, json={"message": "Deleted"}),
        ]
    }
    monkeypatch.setattr(httpx, "Client", lambda *a, **kw: _StubHttpxClient(outcomes, calls))

    res = client.delete(
        "/api/candidate/delete-account",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert res.status_code == 200, res.text
    assert db.query(User).filter(User.id == cand.id).first() is None

    job = db.query(StorageDeletionJob).filter(
        StorageDeletionJob.storage_path == avatar_obj_path
    ).first()
    assert job is not None
    assert job.storage_bucket == "avatars"
    assert job.job_status == "failed"
    assert job.retry_count == 1

    # Worker picks up retry and deletes from Supabase avatars bucket
    job.next_retry_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    db.commit()
    stats = claim_and_process_jobs(db, batch_size=10)
    assert stats["succeeded"] == 1
    db.refresh(job)
    assert job.job_status == "completed"


def test_delete_account_without_avatar_and_rollback_preserves_staged_avatar(
    client: TestClient, db: Session, monkeypatch, isolated_storage
):
    db.query(StorageDeletionJob).delete()
    db.commit()

    # 1. Candidate with external avatar_url only and NULL avatar_storage_path -> no avatar deletion job
    cand_no_avatar, token1 = _create_candidate_user(db, "acct_no_avatar@test.com")
    cand_no_avatar.avatar_url = "https://example.com/oauth-photo.png"
    cand_no_avatar.avatar_storage_path = None
    db.commit()

    res1 = client.delete(
        "/api/candidate/delete-account",
        headers={"Authorization": f"Bearer {token1}"},
    )
    assert res1.status_code == 200
    assert db.query(StorageDeletionJob).count() == 0

    # 2. Failed DB commit must NOT delete stored avatar and must restore staged local avatar file
    cand_rollback, token2 = _create_candidate_user(db, "acct_rollback_avatar@test.com")
    stored = save_candidate_avatar(_make_image_bytes("PNG", (120, 120)), cand_rollback.id)
    avatar_file = Path(stored.storage_path)
    cand_rollback.avatar_storage_path = stored.storage_path
    cand_rollback.avatar_storage_provider = "local"
    cand_rollback.avatar_storage_bucket = "avatars"
    db.commit()

    orig_commit = db.commit

    def _boom_commit():
        if cand_rollback in db.deleted:
            raise RuntimeError("Simulated DB failure before commit")
        return orig_commit()

    monkeypatch.setattr(db, "commit", _boom_commit)
    with pytest.raises(RuntimeError, match="Simulated DB failure"):
        client.delete(
            "/api/candidate/delete-account",
            headers={"Authorization": f"Bearer {token2}"},
        )
    monkeypatch.setattr(db, "commit", orig_commit)

    assert avatar_file.is_file()
    assert not any(avatar_file.parent.glob("*.deleting_*"))
    assert db.query(User).filter(User.id == cand_rollback.id).first() is not None


def test_delete_account_skips_duplicate_and_invalid_avatar_jobs(
    client: TestClient, db: Session, isolated_storage
):
    db.query(StorageDeletionJob).delete()
    db.commit()

    # Duplicate suppression: pre-existing pending job for same supabase avatar path
    cand_dup, tok_dup = _create_candidate_user(db, "acct_dup_avatar@test.com")
    dup_path = f"avatars/{cand_dup.id}/dup.webp"
    cand_dup.avatar_storage_path = dup_path
    cand_dup.avatar_storage_provider = "supabase"
    cand_dup.avatar_storage_bucket = "avatars"
    db.add(
        StorageDeletionJob(
            storage_provider="supabase",
            storage_path=dup_path,
            storage_bucket="avatars",
            job_status="pending",
            retry_count=0,
            max_retries=5,
        )
    )
    db.commit()

    res_dup = client.delete(
        "/api/candidate/delete-account",
        headers={"Authorization": f"Bearer {tok_dup}"},
    )
    assert res_dup.status_code == 200
    assert (
        db.query(StorageDeletionJob)
        .filter(StorageDeletionJob.storage_path == dup_path)
        .count()
        == 1
    )

    # Invalid local traversal path on User is never staged, deleted, or queued
    db.query(StorageDeletionJob).delete()
    db.commit()
    cand_bad, tok_bad = _create_candidate_user(db, "acct_bad_avatar@test.com")
    cand_bad.avatar_storage_path = "../../etc/passwd"
    cand_bad.avatar_storage_provider = "local"
    cand_bad.avatar_storage_bucket = "avatars"
    db.commit()

    res_bad = client.delete(
        "/api/candidate/delete-account",
        headers={"Authorization": f"Bearer {tok_bad}"},
    )
    assert res_bad.status_code == 200
    assert db.query(StorageDeletionJob).count() == 0


def test_resume_storage_and_deletion_regression_unaffected(monkeypatch, isolated_storage):
    # Resume local deletion + Supabase resumes bucket remain isolated from avatars
    resume_file = get_private_storage_dir() / "reg_resume.pdf"
    resume_file.write_bytes(b"%PDF-1.4\nResume regression\n")
    assert delete_from_storage("local", str(resume_file), bucket="resumes", raise_on_error=True) is True
    assert not resume_file.exists()

    _configure_supabase(monkeypatch, bucket="avatars")
    calls: list[dict] = []
    outcomes = {"DELETE": [httpx.Response(200)]}
    monkeypatch.setattr(httpx, "Client", lambda *a, **kw: _StubHttpxClient(outcomes, calls))

    assert (
        delete_from_storage(
            "supabase",
            "resumes/cand-9/cv.pdf",
            bucket="resumes",
            raise_on_error=True,
        )
        is True
    )
    assert calls[0]["url"] == "https://example.supabase.co/storage/v1/object/resumes/cand-9/cv.pdf"


# ── 5. Phase 2.1 Audit: Production Storage Fallback & Deletion Safety ────────


def test_save_candidate_avatar_production_supabase_success_and_no_local_write(
    monkeypatch, tmp_path
):
    monkeypatch.setattr(storage_service.settings, "storage_dir", str(tmp_path))
    monkeypatch.setattr(storage_service.settings, "app_env", "production")
    _configure_supabase(monkeypatch, bucket="avatars")

    calls: list[dict] = []
    outcomes = {"POST": [httpx.Response(201, json={"Key": "ok"})]}
    monkeypatch.setattr(httpx, "Client", lambda *a, **kw: _StubHttpxClient(outcomes, calls))

    uid = uuid.uuid4()
    stored = save_candidate_avatar(_make_image_bytes("PNG", (128, 128)), uid)

    assert stored.storage_provider == "supabase"
    assert stored.storage_bucket == "avatars"
    assert stored.storage_path.startswith(f"avatars/{uid}/")
    assert stored.storage_path.endswith(".webp")
    assert not (tmp_path / "avatars").exists()


def test_save_candidate_avatar_production_failure_never_falls_back_to_local(
    monkeypatch, tmp_path
):
    monkeypatch.setattr(storage_service.settings, "storage_dir", str(tmp_path))
    monkeypatch.setattr(storage_service.settings, "app_env", "production")

    # Case 1: Supabase configured, HTTP upload fails 500
    _configure_supabase(monkeypatch, bucket="avatars")
    calls: list[dict] = []
    outcomes = {"POST": [httpx.Response(500, text="internal_supabase_error_token_leak")]}
    monkeypatch.setattr(httpx, "Client", lambda *a, **kw: _StubHttpxClient(outcomes, calls))

    uid = uuid.uuid4()
    raw = _make_image_bytes("JPEG", (200, 200))
    with pytest.raises(AvatarStorageError) as exc_info:
        save_candidate_avatar(raw, uid)

    assert exc_info.value.status_code == 503
    assert "internal_supabase_error_token_leak" not in exc_info.value.detail
    assert "sb_service_role_secret" not in exc_info.value.detail
    assert "example.supabase.co" not in exc_info.value.detail
    assert not (tmp_path / "avatars").exists()

    # Case 2: Production + unconfigured Supabase -> also fails closed without local write
    monkeypatch.setattr(storage_service.settings, "supabase_url", None)
    monkeypatch.setattr(storage_service.settings, "supabase_service_role_key", None)
    with pytest.raises(AvatarStorageError) as unconf_exc:
        save_candidate_avatar(raw, uid)
    assert unconf_exc.value.status_code == 503
    assert not (tmp_path / "avatars").exists()


@pytest.mark.parametrize("env_name", ["development", "testing"])
def test_save_candidate_avatar_non_production_local_fallback(
    monkeypatch, tmp_path, env_name: str
):
    monkeypatch.setattr(storage_service.settings, "storage_dir", str(tmp_path))
    monkeypatch.setattr(storage_service.settings, "app_env", env_name)
    _configure_supabase(monkeypatch, bucket="avatars")

    # Simulate unavailable Supabase (ConnectError) in non-production
    calls: list[dict] = []
    outcomes = {"POST": [httpx.ConnectError("Network down")]}
    monkeypatch.setattr(httpx, "Client", lambda *a, **kw: _StubHttpxClient(outcomes, calls))

    uid = uuid.uuid4()
    stored = save_candidate_avatar(_make_image_bytes("WEBP", (128, 128)), uid)

    assert stored.storage_provider == "local"
    assert stored.storage_bucket == "avatars"
    assert Path(stored.storage_path).is_file()
    assert Path(stored.storage_path).resolve().is_relative_to((tmp_path / "avatars").resolve())


def test_delete_account_existing_local_job_does_not_orphan_staged_file(
    client: TestClient, db: Session, isolated_storage
):
    db.query(StorageDeletionJob).delete()
    db.commit()

    cand, token = _create_candidate_user(db, "acct_existing_local_job@test.com")
    stored = save_candidate_avatar(_make_image_bytes("PNG", (120, 120)), cand.id)
    avatar_file = Path(stored.storage_path)

    cand.avatar_storage_path = stored.storage_path
    cand.avatar_storage_provider = "local"
    cand.avatar_storage_bucket = "avatars"
    # Pre-existing pending deletion job referencing raw local avatar path
    existing_job = StorageDeletionJob(
        storage_provider="local",
        storage_path=stored.storage_path,
        storage_bucket="avatars",
        job_status="pending",
        retry_count=0,
        max_retries=5,
        next_retry_at=datetime.now(timezone.utc) - timedelta(seconds=1),
    )
    db.add(existing_job)
    db.commit()

    res = client.delete(
        "/api/candidate/delete-account",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert res.status_code == 200
    assert db.query(StorageDeletionJob).count() == 1
    # Must NOT have renamed/orphaned a .deleting_* file outside the job's path
    assert not any(avatar_file.parent.glob("*.deleting_*"))
    assert avatar_file.is_file()

    # Worker runs existing job cleanly and deletes the original file
    stats = claim_and_process_jobs(db, batch_size=10)
    assert stats["succeeded"] == 1
    db.refresh(existing_job)
    assert existing_job.job_status == "completed"
    assert not avatar_file.exists()


def test_delete_account_post_commit_unlink_failure_never_marks_completed(
    client: TestClient, db: Session, monkeypatch, isolated_storage
):
    db.query(StorageDeletionJob).delete()
    db.commit()

    cand, token = _create_candidate_user(db, "acct_unlink_fail@test.com")
    stored = save_candidate_avatar(_make_image_bytes("PNG", (120, 120)), cand.id)
    avatar_file = Path(stored.storage_path)
    cand.avatar_storage_path = stored.storage_path
    cand.avatar_storage_provider = "local"
    cand.avatar_storage_bucket = "avatars"
    db.commit()

    orig_unlink = Path.unlink

    def _deny_deleting_unlink(self, *args, **kwargs):
        if ".deleting_" in self.name:
            raise PermissionError("Simulated OS lock during immediate unlink")
        return orig_unlink(self, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", _deny_deleting_unlink)
    res = client.delete(
        "/api/candidate/delete-account",
        headers={"Authorization": f"Bearer {token}"},
    )
    monkeypatch.setattr(Path, "unlink", orig_unlink)
    assert res.status_code == 200

    job = db.query(StorageDeletionJob).filter(StorageDeletionJob.storage_bucket == "avatars").first()
    assert job is not None
    assert ".deleting_" in job.storage_path
    assert Path(job.storage_path).is_file()
    # Must be failed (not completed) while staged file remains on disk
    assert job.job_status == "failed"
    assert job.retry_count == 1

    # Worker retries after backoff and finishes deleting staged file
    job.next_retry_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    db.commit()
    stats = claim_and_process_jobs(db, batch_size=10)
    assert stats["succeeded"] == 1
    db.refresh(job)
    assert job.job_status == "completed"
    assert not Path(job.storage_path).exists()
    assert not avatar_file.exists()


def test_cleanup_recovers_avatar_staged_before_uncommitted_crash_and_preserves_committed_jobs(
    db: Session, isolated_storage
):
    db.query(StorageDeletionJob).delete()
    db.commit()

    # Case 1: Crash after rename (os.replace) BEFORE DB commit -> User still owns original path
    cand, _ = _create_candidate_user(db, "crash_before_commit@test.com")
    stored = save_candidate_avatar(_make_image_bytes("PNG", (128, 128)), cand.id)
    original_path = Path(stored.storage_path)
    staged_before_crash = Path(f"{original_path}.deleting_deadbeef")
    os.replace(original_path, staged_before_crash)
    cand.avatar_storage_path = str(original_path)
    cand.avatar_storage_provider = "local"
    cand.avatar_storage_bucket = "avatars"
    db.commit()

    # Case 2: Crash AFTER DB commit -> User gone, committed job owns .deleting_* file
    orphan_user_dir = get_private_avatars_dir() / str(uuid.uuid4())
    orphan_user_dir.mkdir(parents=True, exist_ok=True)
    committed_staged = orphan_user_dir / f"{uuid.uuid4()}.webp.deleting_cafebabe"
    committed_staged.write_bytes(b"committed-delete-target")
    committed_job = StorageDeletionJob(
        storage_provider="local",
        storage_path=str(committed_staged),
        storage_bucket="avatars",
        job_status="failed",
        retry_count=1,
        max_retries=5,
        next_retry_at=datetime.now(timezone.utc) + timedelta(minutes=30),
    )
    db.add(committed_job)
    db.commit()

    stale_ts = time.time() - 7200
    os.utime(staged_before_crash, (stale_ts, stale_ts))
    os.utime(committed_staged, (stale_ts, stale_ts))

    removed = cleanup_abandoned_staged_files(max_age_seconds=1800, db=db)
    assert removed == 0
    # Uncommitted crash avatar recovered back to User's original path
    assert original_path.is_file()
    assert not staged_before_crash.exists()
    # Active committed job's staged file left intact for worker retry
    assert committed_staged.is_file()


def test_delete_from_storage_enforces_avatar_root_and_provider_separation(isolated_storage):
    resumes_file = get_private_storage_dir() / "important_resume.pdf"
    resumes_file.write_bytes(b"%PDF-1.4\nKeep\n")

    # require_avatars_dir=True rejects files outside avatars/ regardless of bucket name
    with pytest.raises(StorageDeleteError, match="Security violation"):
        delete_from_storage(
            "local",
            str(resumes_file),
            bucket="avatars-v1",
            raise_on_error=True,
            require_avatars_dir=True,
        )
    assert resumes_file.is_file()

    # Even if supabase provider is passed while unconfigured, local files must NEVER be unlinked
    avatar_dir_file = get_private_avatars_dir() / str(uuid.uuid4())
    avatar_dir_file.mkdir(parents=True, exist_ok=True)
    local_target = avatar_dir_file / "keep.webp"
    local_target.write_bytes(b"RIFF....WEBP")
    assert delete_from_storage("supabase", str(local_target), bucket="avatars", raise_on_error=False) is False
    assert local_target.is_file()


# ── 6. Phase 2.2 Audit: Bucket Config Drift & Error Consistency ───────────────


def test_worker_and_account_deletion_survive_avatar_bucket_config_change(
    client: TestClient, db: Session, monkeypatch, isolated_storage
):
    db.query(StorageDeletionJob).delete()
    db.commit()

    _configure_supabase(monkeypatch, bucket="avatars-v1")
    calls: list[dict] = []
    outcomes = {"DELETE": [httpx.Response(200), httpx.Response(200)]}
    monkeypatch.setattr(httpx, "Client", lambda *a, **kw: _StubHttpxClient(outcomes, calls))

    uid = uuid.uuid4()
    avatar_user_dir = get_private_avatars_dir() / str(uid)
    avatar_user_dir.mkdir(parents=True, exist_ok=True)
    local_avatar_file = avatar_user_dir / f"{uuid.uuid4()}.webp"
    local_avatar_file.write_bytes(b"RIFFWEBP")

    local_resume_file = get_private_storage_dir() / f"{uuid.uuid4()}_cv.pdf"
    local_resume_file.write_bytes(b"%PDF-1.4\nResume")

    sb_avatar_job = StorageDeletionJob(
        storage_provider="supabase",
        storage_path=f"avatars-v1/{uid}/historical.webp",
        storage_bucket="avatars-v1",
        resource_type="avatar",
        job_status="pending",
        retry_count=0,
        max_retries=5,
        next_retry_at=datetime.now(timezone.utc) - timedelta(seconds=1),
    )
    local_avatar_job = StorageDeletionJob(
        storage_provider="local",
        storage_path=str(local_avatar_file),
        storage_bucket="avatars-v1",
        resource_type="avatar",
        job_status="pending",
        retry_count=0,
        max_retries=5,
        next_retry_at=datetime.now(timezone.utc) - timedelta(seconds=1),
    )
    local_resume_job = StorageDeletionJob(
        storage_provider="local",
        storage_path=str(local_resume_file),
        storage_bucket="resumes",
        resource_type="resume",
        job_status="pending",
        retry_count=0,
        max_retries=5,
        next_retry_at=datetime.now(timezone.utc) - timedelta(seconds=1),
    )
    db.add_all([sb_avatar_job, local_avatar_job, local_resume_job])
    db.commit()

    # Simulate bucket config colliding with "resumes" and later changing to "avatars-v2"
    monkeypatch.setattr(storage_service.settings, "supabase_avatars_bucket", "resumes")
    stats = claim_and_process_jobs(db, batch_size=10)
    assert stats["succeeded"] == 3
    assert stats["failed"] == 0

    for j in (sb_avatar_job, local_avatar_job, local_resume_job):
        db.refresh(j)
        assert j.job_status == "completed"
    assert not local_avatar_file.exists()
    assert not local_resume_file.exists()
    # Supabase worker used persisted job.storage_bucket ("avatars-v1"), never current setting
    assert calls[0]["url"] == f"https://example.supabase.co/storage/v1/object/avatars-v1/{uid}/historical.webp"

    # Account deletion with historical avatar_storage_bucket ("avatars-v1") after config changed to "avatars-v2"
    monkeypatch.setattr(storage_service.settings, "supabase_avatars_bucket", "avatars-v2")
    cand, token = _create_candidate_user(db, "acct_bucket_drift@test.com")
    cand.avatar_storage_provider = "supabase"
    cand.avatar_storage_bucket = "avatars-v1"
    cand.avatar_storage_path = f"avatars-v1/{cand.id}/legacy.webp"
    db.commit()

    res = client.delete(
        "/api/candidate/delete-account",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert res.status_code == 200
    assert calls[1]["url"] == f"https://example.supabase.co/storage/v1/object/avatars-v1/{cand.id}/legacy.webp"


def test_save_candidate_avatar_production_returns_consistent_503_across_all_failures(
    monkeypatch, tmp_path
):
    monkeypatch.setattr(storage_service.settings, "storage_dir", str(tmp_path))
    monkeypatch.setattr(storage_service.settings, "app_env", "production")

    uid = uuid.uuid4()
    raw = _make_image_bytes("PNG", (128, 128))

    # 1. Unconfigured Supabase -> HTTP 503 AvatarStorageError, no local write
    monkeypatch.setattr(storage_service.settings, "supabase_url", None)
    monkeypatch.setattr(storage_service.settings, "supabase_service_role_key", None)
    with pytest.raises(AvatarStorageError) as err_unconf:
        save_candidate_avatar(raw, uid)
    assert err_unconf.value.status_code == 503
    assert not (tmp_path / "avatars").exists()

    # 2. Transient HTTP failure from Supabase -> HTTP 503 AvatarStorageError, no secret/URL leak
    _configure_supabase(monkeypatch, bucket="avatars")
    calls: list[dict] = []
    outcomes = {"POST": [httpx.Response(500, text="sb_service_role_secret https://example.supabase.co")]}
    monkeypatch.setattr(httpx, "Client", lambda *a, **kw: _StubHttpxClient(outcomes, calls))
    with pytest.raises(AvatarStorageError) as err_http:
        save_candidate_avatar(raw, uid)
    assert err_http.value.status_code == 503
    assert "sb_service_role_secret" not in err_http.value.detail
    assert "example.supabase.co" not in err_http.value.detail
    assert not (tmp_path / "avatars").exists()

    # 3. Unexpected exception inside upload_to_supabase_storage -> still HTTP 503 (never 500!)
    def _boom_upload(*args, **kwargs):
        raise RuntimeError("Unexpected secret https://example.supabase.co sb_service_role_secret crash")

    monkeypatch.setattr(storage_service, "upload_to_supabase_storage", _boom_upload)
    with pytest.raises(AvatarStorageError) as err_exc:
        save_candidate_avatar(raw, uid)
    assert err_exc.value.status_code == 503
    assert "sb_service_role_secret" not in err_exc.value.detail
    assert "example.supabase.co" not in err_exc.value.detail
    assert not (tmp_path / "avatars").exists()


# ── 7. Phase 2.2.1 Audit: Local Avatar Deletion Path Containment ─────────────


def test_worker_local_avatar_containment_and_bucket_drift_protection(
    db: Session, monkeypatch, isolated_storage
):
    db.query(StorageDeletionJob).delete()
    db.commit()

    uid = uuid.uuid4()
    valid_avatar = Path(save_candidate_avatar(_make_image_bytes("PNG", (64, 64)), uid).storage_path)

    protected_resume = get_private_storage_dir() / "protected_cv.pdf"
    protected_resume.write_bytes(b"%PDF-1.4\nProtected Resume\n")

    legacy_resume = get_private_storage_dir() / "legacy_cv.pdf"
    legacy_resume.write_bytes(b"%PDF-1.4\nLegacy Resume\n")

    broader_storage_file = isolated_storage / "other_bucket_file.txt"
    broader_storage_file.write_bytes(b"must-not-delete-from-avatar-job")

    temp_outside_file = Path(tempfile.gettempdir()) / f"outside_{uuid.uuid4().hex[:8]}.txt"
    temp_outside_file.write_bytes(b"must-not-delete-temp")

    try:
        # 1. Valid local avatar job with custom bucket -> succeeds even after bucket config drift
        valid_avatar_job = StorageDeletionJob(
            storage_provider="local",
            storage_path=str(valid_avatar),
            storage_bucket="custom-avatars-v1",
            resource_type="avatar",
            job_status="pending",
            retry_count=0,
            max_retries=5,
            next_retry_at=datetime.now(timezone.utc) - timedelta(seconds=1),
        )
        # 2. Local avatar job targeting resumes directory (even with changed bucket) -> rejected
        avatar_targeting_resume = StorageDeletionJob(
            storage_provider="local",
            storage_path=str(protected_resume),
            storage_bucket="custom-avatars-v1",
            resource_type="avatar",
            job_status="pending",
            retry_count=0,
            max_retries=5,
            next_retry_at=datetime.now(timezone.utc) - timedelta(seconds=1),
        )
        # 3. Local avatar job targeting broader storage_dir outside avatars/ -> rejected
        avatar_targeting_broader = StorageDeletionJob(
            storage_provider="local",
            storage_path=str(broader_storage_file),
            storage_bucket="custom-avatars-v1",
            resource_type="avatar",
            job_status="pending",
            retry_count=0,
            max_retries=5,
            next_retry_at=datetime.now(timezone.utc) - timedelta(seconds=1),
        )
        # 4. Local avatar job targeting tempfile outside avatars/ -> rejected
        avatar_targeting_temp = StorageDeletionJob(
            storage_provider="local",
            storage_path=str(temp_outside_file),
            storage_bucket="custom-avatars-v1",
            resource_type="avatar",
            job_status="pending",
            retry_count=0,
            max_retries=5,
            next_retry_at=datetime.now(timezone.utc) - timedelta(seconds=1),
        )
        # 5. Legacy pre-migration avatar job (resource_type=None, storage_bucket="avatars") -> rejected
        legacy_avatar_targeting_resume = StorageDeletionJob(
            storage_provider="local",
            storage_path=str(protected_resume),
            storage_bucket="avatars",
            resource_type=None,
            job_status="pending",
            retry_count=0,
            max_retries=5,
            next_retry_at=datetime.now(timezone.utc) - timedelta(seconds=1),
        )
        # 6. Legacy pre-migration resume job (resource_type=None, storage_bucket="resumes") -> works
        legacy_resume_job = StorageDeletionJob(
            storage_provider="local",
            storage_path=str(legacy_resume),
            storage_bucket="resumes",
            resource_type=None,
            job_status="pending",
            retry_count=0,
            max_retries=5,
            next_retry_at=datetime.now(timezone.utc) - timedelta(seconds=1),
        )

        db.add_all(
            [
                valid_avatar_job,
                avatar_targeting_resume,
                avatar_targeting_broader,
                avatar_targeting_temp,
                legacy_avatar_targeting_resume,
                legacy_resume_job,
            ]
        )
        db.commit()

        # Change configured bucket after jobs exist; validation must remain strict
        monkeypatch.setattr(storage_service.settings, "supabase_avatars_bucket", "avatars-v2")

        stats = claim_and_process_jobs(db, batch_size=20)
        assert stats["succeeded"] == 2
        assert stats["failed"] == 4

        db.refresh(valid_avatar_job)
        db.refresh(legacy_resume_job)
        assert valid_avatar_job.job_status == "completed"
        assert legacy_resume_job.job_status == "completed"
        assert not valid_avatar.exists()
        assert not legacy_resume.exists()

        for rejected_job in (
            avatar_targeting_resume,
            avatar_targeting_broader,
            avatar_targeting_temp,
            legacy_avatar_targeting_resume,
        ):
            db.refresh(rejected_job)
            assert rejected_job.job_status == "exhausted"
            assert "Security violation" in (rejected_job.last_error or "")

        # Protected files outside avatars/ remain completely untouched
        assert protected_resume.is_file()
        assert broader_storage_file.is_file()
        assert temp_outside_file.is_file()
    finally:
        for p in (protected_resume, legacy_resume, broader_storage_file, temp_outside_file):
            if p.exists():
                p.unlink()


def test_worker_existing_supabase_jobs_backward_compatible_across_resource_types(
    db: Session, monkeypatch, isolated_storage
):
    db.query(StorageDeletionJob).delete()
    db.commit()

    _configure_supabase(monkeypatch, bucket="avatars-v2")
    calls: list[dict] = []
    outcomes = {
        "DELETE": [
            httpx.Response(200),
            httpx.Response(200),
            httpx.Response(200),
        ]
    }
    monkeypatch.setattr(httpx, "Client", lambda *a, **kw: _StubHttpxClient(outcomes, calls))

    uid = uuid.uuid4()
    legacy_sb_resume = StorageDeletionJob(
        storage_provider="supabase",
        storage_path=f"resumes/{uid}/legacy_resume.pdf",
        storage_bucket=None,
        resource_type=None,
        job_status="pending",
        retry_count=0,
        max_retries=5,
        next_retry_at=datetime.now(timezone.utc) - timedelta(seconds=1),
    )
    typed_sb_resume = StorageDeletionJob(
        storage_provider="supabase",
        storage_path=f"resumes/{uid}/typed_resume.pdf",
        storage_bucket="resumes",
        resource_type="resume",
        job_status="pending",
        retry_count=0,
        max_retries=5,
        next_retry_at=datetime.now(timezone.utc) - timedelta(seconds=1),
    )
    typed_sb_avatar = StorageDeletionJob(
        storage_provider="supabase",
        storage_path=f"avatars-v1/{uid}/typed_avatar.webp",
        storage_bucket="avatars-v1",
        resource_type="avatar",
        job_status="pending",
        retry_count=0,
        max_retries=5,
        next_retry_at=datetime.now(timezone.utc) - timedelta(seconds=1),
    )
    db.add_all([legacy_sb_resume, typed_sb_resume, typed_sb_avatar])
    db.commit()

    stats = claim_and_process_jobs(db, batch_size=10)
    assert stats["succeeded"] == 3
    assert stats["failed"] == 0
    assert calls[0]["url"] == f"https://example.supabase.co/storage/v1/object/resumes/{uid}/legacy_resume.pdf"
    assert calls[1]["url"] == f"https://example.supabase.co/storage/v1/object/resumes/{uid}/typed_resume.pdf"
    assert calls[2]["url"] == f"https://example.supabase.co/storage/v1/object/avatars-v1/{uid}/typed_avatar.webp"


def test_legacy_null_resource_type_local_jobs_enforce_containment_and_fail_closed(
    db: Session, monkeypatch, isolated_storage
):
    db.query(StorageDeletionJob).delete()
    db.commit()

    uid = uuid.uuid4()
    legacy_default_avatar = Path(save_candidate_avatar(_make_image_bytes("PNG", (64, 64)), uid).storage_path)
    legacy_custom_avatar = Path(save_candidate_avatar(_make_image_bytes("JPEG", (64, 64)), uid).storage_path)
    new_typed_avatar = Path(save_candidate_avatar(_make_image_bytes("WEBP", (64, 64)), uid).storage_path)
    kept_avatar = Path(save_candidate_avatar(_make_image_bytes("PNG", (64, 64)), uid).storage_path)

    legacy_resume = get_private_storage_dir() / "hist_resume.pdf"
    legacy_resume.write_bytes(b"%PDF-1.4\nLegacy Resume\n")
    new_resume = get_private_storage_dir() / "new_resume.pdf"
    new_resume.write_bytes(b"%PDF-1.4\nNew Resume\n")
    protected_resume = get_private_storage_dir() / "protected_hist_resume.pdf"
    protected_resume.write_bytes(b"%PDF-1.4\nProtected\n")

    broader_file = isolated_storage / "ambiguous_target.txt"
    broader_file.write_bytes(b"keep-me")
    temp_file = Path(tempfile.gettempdir()) / f"ambiguous_tmp_{uuid.uuid4().hex[:8]}.txt"
    temp_file.write_bytes(b"keep-temp")

    try:
        # 1. Legacy local avatar job with default bucket ("avatars") -> succeeds in avatars/
        j_legacy_default_ok = StorageDeletionJob(
            storage_provider="local",
            storage_path=str(legacy_default_avatar),
            storage_bucket="avatars",
            resource_type=None,
            job_status="pending",
            retry_count=0,
            max_retries=5,
            next_retry_at=datetime.now(timezone.utc) - timedelta(seconds=1),
        )
        # 2. Legacy local avatar job with custom bucket ("custom-avatars-v1") -> succeeds in avatars/
        j_legacy_custom_ok = StorageDeletionJob(
            storage_provider="local",
            storage_path=str(legacy_custom_avatar),
            storage_bucket="custom-avatars-v1",
            resource_type=None,
            job_status="pending",
            retry_count=0,
            max_retries=5,
            next_retry_at=datetime.now(timezone.utc) - timedelta(seconds=1),
        )
        # 3. Legacy custom-bucket avatar job targeting resumes/ -> rejected (protected!)
        j_legacy_custom_bad_resume = StorageDeletionJob(
            storage_provider="local",
            storage_path=str(protected_resume),
            storage_bucket="custom-avatars-v1",
            resource_type=None,
            job_status="pending",
            retry_count=0,
            max_retries=5,
            next_retry_at=datetime.now(timezone.utc) - timedelta(seconds=1),
        )
        # 4. Legacy local resume job -> deletes resume cleanly
        j_legacy_resume_ok = StorageDeletionJob(
            storage_provider="local",
            storage_path=str(legacy_resume),
            storage_bucket="resumes",
            resource_type=None,
            job_status="pending",
            retry_count=0,
            max_retries=5,
            next_retry_at=datetime.now(timezone.utc) - timedelta(seconds=1),
        )
        # 5. Ambiguous legacy job with unknown bucket targeting broader storage_dir -> fails closed
        j_ambiguous_unknown_bucket = StorageDeletionJob(
            storage_provider="local",
            storage_path=str(broader_file),
            storage_bucket="unknown-legacy-bucket",
            resource_type=None,
            job_status="pending",
            retry_count=0,
            max_retries=5,
            next_retry_at=datetime.now(timezone.utc) - timedelta(seconds=1),
        )
        # 6. Ambiguous legacy job with unknown bucket targeting temp file -> fails closed
        j_ambiguous_temp = StorageDeletionJob(
            storage_provider="local",
            storage_path=str(temp_file),
            storage_bucket="unknown-legacy-bucket",
            resource_type=None,
            job_status="pending",
            retry_count=0,
            max_retries=5,
            next_retry_at=datetime.now(timezone.utc) - timedelta(seconds=1),
        )
        # 7. Ambiguous legacy job with BOTH resource_type=None AND storage_bucket=NULL/blank -> fails closed even in avatars/
        j_ambiguous_no_metadata = StorageDeletionJob(
            storage_provider="local",
            storage_path=str(kept_avatar),
            storage_bucket="",
            resource_type=None,
            job_status="pending",
            retry_count=0,
            max_retries=5,
            next_retry_at=datetime.now(timezone.utc) - timedelta(seconds=1),
        )
        # 8. Legacy "resumes" bucket job attempting to target avatars/ -> fails closed
        j_legacy_resume_targeting_avatar = StorageDeletionJob(
            storage_provider="local",
            storage_path=str(kept_avatar),
            storage_bucket="resumes",
            resource_type=None,
            job_status="pending",
            retry_count=0,
            max_retries=5,
            next_retry_at=datetime.now(timezone.utc) - timedelta(seconds=1),
        )
        # 9. New typed avatar & resume jobs
        j_new_avatar_ok = StorageDeletionJob(
            storage_provider="local",
            storage_path=str(new_typed_avatar),
            storage_bucket="custom-avatars-v1",
            resource_type="avatar",
            job_status="pending",
            retry_count=0,
            max_retries=5,
            next_retry_at=datetime.now(timezone.utc) - timedelta(seconds=1),
        )
        j_new_resume_ok = StorageDeletionJob(
            storage_provider="local",
            storage_path=str(new_resume),
            storage_bucket="resumes",
            resource_type="resume",
            job_status="pending",
            retry_count=0,
            max_retries=5,
            next_retry_at=datetime.now(timezone.utc) - timedelta(seconds=1),
        )

        db.add_all(
            [
                j_legacy_default_ok,
                j_legacy_custom_ok,
                j_legacy_custom_bad_resume,
                j_legacy_resume_ok,
                j_ambiguous_unknown_bucket,
                j_ambiguous_temp,
                j_ambiguous_no_metadata,
                j_legacy_resume_targeting_avatar,
                j_new_avatar_ok,
                j_new_resume_ok,
            ]
        )
        db.commit()

        # Also explicitly persist SQL NULL for j_ambiguous_no_metadata.storage_bucket
        db.query(StorageDeletionJob).filter(StorageDeletionJob.id == j_ambiguous_no_metadata.id).update(
            {StorageDeletionJob.storage_bucket: None}
        )
        db.commit()

        # Configuration changes after job creation (even colliding with "resumes")
        monkeypatch.setattr(storage_service.settings, "supabase_avatars_bucket", "resumes")

        stats = claim_and_process_jobs(db, batch_size=20)
        assert stats["succeeded"] == 5
        assert stats["failed"] == 5

        for ok_job in (
            j_legacy_default_ok,
            j_legacy_custom_ok,
            j_legacy_resume_ok,
            j_new_avatar_ok,
            j_new_resume_ok,
        ):
            db.refresh(ok_job)
            assert ok_job.job_status == "completed"

        for blocked_job in (
            j_legacy_custom_bad_resume,
            j_ambiguous_unknown_bucket,
            j_ambiguous_temp,
            j_ambiguous_no_metadata,
            j_legacy_resume_targeting_avatar,
        ):
            db.refresh(blocked_job)
            assert blocked_job.job_status == "exhausted"
            assert "Security violation" in (blocked_job.last_error or "")

        assert not legacy_default_avatar.exists()
        assert not legacy_custom_avatar.exists()
        assert not new_typed_avatar.exists()
        assert not legacy_resume.exists()
        assert not new_resume.exists()

        # Protected & ambiguous targets remain completely untouched
        assert protected_resume.is_file()
        assert broader_file.is_file()
        assert temp_file.is_file()
        assert kept_avatar.is_file()
    finally:
        for p in (
            kept_avatar,
            legacy_resume,
            new_resume,
            protected_resume,
            broader_file,
            temp_file,
        ):
            if p.exists():
                p.unlink()

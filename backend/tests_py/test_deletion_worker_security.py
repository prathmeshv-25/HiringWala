"""
Security and reliability tests for HiringWala Storage Deletion Worker:
1. Path traversal prevention (directory escaping, absolute paths outside storage root)
2. Symlink attack prevention (symlink targets outside storage root rejected)
3. Immediate exhaustion on security violations
4. Idempotent deletion on already-absent files
5. Retry limits and exponential backoff behavior
6. Worker crash recovery for stuck processing jobs
7. Abandoned staging file cleanup with symlink protection
"""

import os
import tempfile
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
import pytest
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.models.storage_deletion_job import StorageDeletionJob
from app.services.storage.deletion_worker import (
    claim_and_process_jobs,
    cleanup_abandoned_staged_files,
    recover_crashed_jobs,
    validate_safe_storage_path,
)
from app.services.storage.storage_service import (
    get_private_storage_dir,
    StorageDeleteError,
)

settings = get_settings()


@pytest.fixture(autouse=True)
def clean_storage_jobs(db: Session):
    """Ensures each test starts with an empty StorageDeletionJob table."""
    db.query(StorageDeletionJob).delete()
    db.commit()
    yield
    db.query(StorageDeletionJob).delete()
    db.commit()


def test_validate_safe_storage_path_accepts_valid_storage_file():
    """Valid storage file inside the private storage directory is accepted."""
    storage_dir = get_private_storage_dir()
    test_file = storage_dir / f"valid_test_{uuid.uuid4().hex[:8]}.pdf"
    test_file.write_bytes(b"%PDF-1.4 sample content")

    try:
        resolved = validate_safe_storage_path(str(test_file))
        assert resolved == test_file.resolve()
    finally:
        if test_file.exists():
            test_file.unlink()


def test_validate_safe_storage_path_rejects_empty_and_whitespace():
    """Empty or whitespace-only paths are rejected."""
    with pytest.raises(StorageDeleteError, match="cannot be empty"):
        validate_safe_storage_path("")
    with pytest.raises(StorageDeleteError, match="cannot be empty"):
        validate_safe_storage_path("   \t\n")


def test_validate_safe_storage_path_rejects_path_traversal():
    """Paths attempting directory traversal outside allowed roots are rejected."""
    traversal_paths = [
        "../../etc/passwd",
        "../../../etc/shadow",
        "../core/config.py",
        "/etc/passwd",
        "/var/run/docker.sock",
    ]
    for path in traversal_paths:
        with pytest.raises(StorageDeleteError, match="Security violation.*path traversal"):
            validate_safe_storage_path(path)


def test_validate_safe_storage_path_rejects_symlinks():
    """Symlink targets are rejected to prevent symlink race or redirection attacks."""
    storage_dir = get_private_storage_dir()
    real_file = storage_dir / f"real_{uuid.uuid4().hex[:8]}.pdf"
    real_file.write_bytes(b"sample data")

    symlink_file = storage_dir / f"symlink_{uuid.uuid4().hex[:8]}.pdf"
    try:
        os.symlink(real_file, symlink_file)
    except OSError:
        # On Windows without developer mode/privileges, symlink creation may require elevation
        real_file.unlink()
        pytest.skip("Symlink creation requires elevation on this platform")

    try:
        with pytest.raises(StorageDeleteError, match="Security violation.*symlink"):
            validate_safe_storage_path(str(symlink_file))
    finally:
        if symlink_file.is_symlink() or symlink_file.exists():
            symlink_file.unlink()
        if real_file.exists():
            real_file.unlink()


def test_claim_and_process_jobs_exhausts_malicious_path_traversal(db: Session):
    """Malicious storage paths cause immediate job exhaustion without deletion."""
    malicious_job = StorageDeletionJob(
        storage_provider="local",
        storage_path="../../etc/malicious_delete_target.conf",
        job_status="pending",
        retry_count=0,
        max_retries=5,
        next_retry_at=datetime.now(timezone.utc) - timedelta(seconds=1),
    )
    db.add(malicious_job)
    db.commit()

    target_job_id = malicious_job.id
    stats = claim_and_process_jobs(db, batch_size=10)
    assert stats["failed"] >= 1

    reloaded = db.query(StorageDeletionJob).filter(StorageDeletionJob.id == target_job_id).first()
    assert reloaded is not None
    # Immediately exhausted due to security violation
    assert reloaded.job_status == "exhausted"
    assert "Security violation" in (reloaded.last_error or "")


def test_claim_and_process_jobs_idempotent_on_missing_file(db: Session):
    """Processing a job for a file that does not exist succeeds idempotently."""
    storage_dir = get_private_storage_dir()
    missing_file = storage_dir / f"already_deleted_{uuid.uuid4().hex[:8]}.pdf"

    job = StorageDeletionJob(
        storage_provider="local",
        storage_path=str(missing_file),
        job_status="pending",
        retry_count=0,
        max_retries=3,
        next_retry_at=datetime.now(timezone.utc) - timedelta(seconds=1),
    )
    db.add(job)
    db.commit()

    stats = claim_and_process_jobs(db, batch_size=10)
    assert stats["succeeded"] >= 1

    db.refresh(job)
    assert job.job_status == "completed"
    assert job.last_error is None


def test_claim_and_process_jobs_retry_and_backoff(db: Session, monkeypatch):
    """Job failures increment retry count, set exponential backoff, and eventually exhaust."""
    from app.services.storage import deletion_worker

    storage_dir = get_private_storage_dir()
    test_file = storage_dir / f"retry_test_{uuid.uuid4().hex[:8]}.pdf"
    test_file.write_bytes(b"content")

    job = StorageDeletionJob(
        storage_provider="local",
        storage_path=str(test_file),
        job_status="pending",
        retry_count=0,
        max_retries=2,
        next_retry_at=datetime.now(timezone.utc) - timedelta(seconds=1),
    )
    db.add(job)
    db.commit()

    # Simulate transient filesystem error
    def broken_validate(path):
        raise RuntimeError("Transient disk I/O error")

    monkeypatch.setattr(deletion_worker, "validate_safe_storage_path", broken_validate)

    target_job_id = job.id

    # First attempt: failure -> retry_count=1, status=failed
    before_tick = datetime.now(timezone.utc)
    claim_and_process_jobs(db, batch_size=10)
    reloaded = db.query(StorageDeletionJob).filter(StorageDeletionJob.id == target_job_id).first()
    assert reloaded is not None
    assert reloaded.job_status == "failed"
    assert reloaded.retry_count == 1
    assert reloaded.next_retry_at is not None
    retry_time = reloaded.next_retry_at if reloaded.next_retry_at.tzinfo else reloaded.next_retry_at.replace(tzinfo=timezone.utc)
    assert retry_time >= before_tick + timedelta(seconds=14)

    # Force job to be immediately eligible again
    reloaded.next_retry_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    db.commit()

    # Second attempt: failure -> retry_count=2 >= max_retries(2) -> status=exhausted
    claim_and_process_jobs(db, batch_size=10)
    reloaded2 = db.query(StorageDeletionJob).filter(StorageDeletionJob.id == target_job_id).first()
    assert reloaded2 is not None
    assert reloaded2.job_status == "exhausted"
    assert reloaded2.retry_count == 2

    # Clean up test file
    if test_file.exists():
        test_file.unlink()


def test_recover_crashed_jobs_resets_stuck_workers(db: Session):
    """Jobs stuck in 'processing' for longer than the timeout are recovered."""
    now = datetime.now(timezone.utc)
    stuck_old = StorageDeletionJob(
        storage_provider="local",
        storage_path="some_file.pdf",
        job_status="processing",
        retry_count=0,
        max_retries=3,
        updated_at=now - timedelta(seconds=400),
    )
    fresh_processing = StorageDeletionJob(
        storage_provider="local",
        storage_path="some_file_2.pdf",
        job_status="processing",
        retry_count=0,
        max_retries=3,
        updated_at=now - timedelta(seconds=30),
    )
    db.add_all([stuck_old, fresh_processing])
    db.commit()

    recovered = recover_crashed_jobs(db, crash_timeout_seconds=300)
    assert recovered >= 1

    db.refresh(stuck_old)
    db.refresh(fresh_processing)
    assert stuck_old.job_status == "failed"
    assert stuck_old.retry_count == 1
    assert fresh_processing.job_status == "processing"  # Left untouched


def test_cleanup_abandoned_staged_files_removes_stale_files_only(db: Session):
    """Stale .deleting_* files older than threshold are unlinked; fresh ones remain."""
    storage_dir = get_private_storage_dir()
    stale_file = storage_dir / f"stale_{uuid.uuid4().hex[:8]}.pdf.deleting_old"
    stale_file.write_bytes(b"stale")

    fresh_file = storage_dir / f"fresh_{uuid.uuid4().hex[:8]}.pdf.deleting_new"
    fresh_file.write_bytes(b"fresh")

    # Set stale mtime to 2 hours ago
    stale_mtime = time.time() - 7200
    os.utime(stale_file, (stale_mtime, stale_mtime))

    try:
        removed = cleanup_abandoned_staged_files(storage_dir=storage_dir, max_age_seconds=1800, db=db)
        assert removed >= 1
        assert not stale_file.exists()
        assert fresh_file.exists()
    finally:
        if stale_file.exists():
            stale_file.unlink()
        if fresh_file.exists():
            fresh_file.unlink()

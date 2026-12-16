"""
Focused regression tests for production resume storage fail-closed hardening
and temporary local-file lifecycle cleanup.
"""

import io
import logging
import os
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.security import create_access_token, hash_password
from app.db.models.organization import Organization
from app.db.models.resume import Resume
from app.db.models.storage_deletion_job import StorageDeletionJob
from app.db.models.user import User
from app.services.storage import storage_service
from app.services.storage.deletion_worker import cleanup_abandoned_staged_files


def _make_pdf(text: str = "Senior Backend Engineer Python FastAPI PostgreSQL") -> bytes:
    return (
        f"%PDF-1.4\n1 0 obj\n<<>>\nendobj\n{text}\n5 years experience.\ntrailer\n<<>>\nstartxref\n0\n%%EOF\n"
    ).encode("utf-8")


def _make_candidate(db: Session, email: str) -> tuple[User, dict[str, str]]:
    user = User(
        email=email,
        full_name="Resume FailClosed Candidate",
        role="candidate",
        password_hash=hash_password("StrongPass@2026!"),
        is_verified=True,
        is_active=True,
    )
    db.add(user)
    db.flush()
    token = create_access_token(user_id=user.id, role=user.role, email=user.email)
    return user, {"Authorization": f"Bearer {token}"}


def _configure_prod_supabase(
    monkeypatch,
    *,
    bucket: str = "resumes",
    service_role_key: str | None = "sb_secret_prod_role_key",
    url: str | None = "https://prod-proj.supabase.co",
    anon_key: str | None = None,
) -> None:
    monkeypatch.setattr(storage_service.settings, "app_env", "production")
    monkeypatch.setattr(storage_service.settings, "supabase_url", url)
    monkeypatch.setattr(storage_service.settings, "supabase_service_role_key", service_role_key)
    monkeypatch.setattr(storage_service.settings, "supabase_key", None)
    monkeypatch.setattr(storage_service.settings, "supabase_anon_key", anon_key)
    monkeypatch.setattr(storage_service.settings, "supabase_resumes_bucket", bucket)


class _ScriptedHttpxClient:
    def __init__(self, outcomes: dict[str, list[object]], calls: list[dict]):
        self.outcomes = outcomes
        self.calls = calls

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def _next(self, method: str, url: str, headers: dict | None = None) -> httpx.Response:
        self.calls.append({"method": method, "url": url, "headers": dict(headers or {})})
        queue = self.outcomes.get(method, [])
        if not queue:
            raise AssertionError(f"Unexpected {method} call to {url}")
        nxt = queue.pop(0)
        if isinstance(nxt, Exception):
            raise nxt
        return nxt

    def post(self, url: str, content=None, json=None, headers=None, **kwargs) -> httpx.Response:
        return self._next("POST", url, headers)

    def delete(self, url: str, headers=None, **kwargs) -> httpx.Response:
        return self._next("DELETE", url, headers)


@pytest.fixture
def isolated_resumes_dir(monkeypatch, tmp_path) -> Path:
    monkeypatch.setattr(storage_service.settings, "storage_dir", str(tmp_path))
    return tmp_path


@pytest.mark.parametrize("endpoint", ["/api/resumes/upload", "/api/candidate/resume"])
def test_production_resume_upload_unconfigured_supabase_fails_closed_503(
    client: TestClient, db: Session, monkeypatch, isolated_resumes_dir: Path, endpoint: str
):
    """Missing Supabase URL or service-role key in production must fail closed with HTTP 503."""
    user, hdrs = _make_candidate(db, f"unconf_{uuid.uuid4().hex[:6]}@test.com")
    _configure_prod_supabase(monkeypatch, url=None, service_role_key=None)

    res = client.post(
        endpoint,
        headers=hdrs,
        files={"file": ("cv.pdf", io.BytesIO(_make_pdf()), "application/pdf")},
    )
    assert res.status_code == 503
    assert db.query(Resume).filter(Resume.candidate_id == user.id).count() == 0
    resumes_dir = isolated_resumes_dir / "resumes"
    assert not resumes_dir.exists() or list(resumes_dir.iterdir()) == []

    # Anon key alone without service-role key in production also fails closed with 503
    _configure_prod_supabase(
        monkeypatch,
        url="https://prod-proj.supabase.co",
        service_role_key="",
        anon_key="sb_anon_only",
    )
    res2 = client.post(
        endpoint,
        headers=hdrs,
        files={"file": ("cv2.pdf", io.BytesIO(_make_pdf()), "application/pdf")},
    )
    assert res2.status_code == 503
    assert db.query(Resume).filter(Resume.candidate_id == user.id).count() == 0


@pytest.mark.parametrize("endpoint", ["/api/resumes/upload", "/api/candidate/resume"])
@pytest.mark.parametrize(
    "scenario,outcome",
    [
        ("timeout", httpx.ReadTimeout("Timed out connecting to supabase")),
        ("dns_tls", httpx.ConnectError("TLS handshake failed for https://prod-proj.supabase.co")),
        ("auth_401", httpx.Response(401, text="Invalid JWT sb_secret_prod_role_key")),
        ("auth_403", httpx.Response(403, text="Forbidden service_role mismatch")),
        ("missing_bucket_404", httpx.Response(404, text="Bucket not found")),
        ("server_500", httpx.Response(500, text="Internal bucket error")),
    ],
)
def test_production_resume_upload_supabase_failures_never_fallback_or_create_bucket(
    client: TestClient,
    db: Session,
    monkeypatch,
    isolated_resumes_dir: Path,
    caplog,
    endpoint: str,
    scenario: str,
    outcome: object,
):
    """Production timeouts, network/TLS errors, 401/403, missing bucket 404, and 5xx all return 503 without local fallback."""
    user, hdrs = _make_candidate(db, f"{scenario}_{uuid.uuid4().hex[:6]}@test.com")
    _configure_prod_supabase(monkeypatch)
    calls: list[dict] = []
    outcomes = {"POST": [outcome]}
    monkeypatch.setattr(httpx, "Client", lambda *a, **kw: _ScriptedHttpxClient(outcomes, calls))

    secret_resume_text = "CONFIDENTIAL_RESUME_CONTENT_DO_NOT_LOG"
    pdf_bytes = _make_pdf(secret_resume_text)

    with caplog.at_level(logging.WARNING, logger="hiringwala.storage"):
        res = client.post(
            endpoint,
            headers=hdrs,
            files={"file": (f"{scenario}.pdf", io.BytesIO(pdf_bytes), "application/pdf")},
        )

    assert res.status_code == 503, res.text
    detail = res.json().get("detail", "")
    assert "sb_secret_prod_role_key" not in detail
    assert "prod-proj.supabase.co" not in detail
    assert secret_resume_text not in detail

    # Never attempt silent bucket auto-creation in production
    assert len(calls) == 1
    assert "/storage/v1/bucket" not in calls[0]["url"]

    # Zero DB records and zero leftover files on disk
    assert db.query(Resume).filter(Resume.candidate_id == user.id).count() == 0
    resumes_dir = isolated_resumes_dir / "resumes"
    assert not resumes_dir.exists() or list(resumes_dir.iterdir()) == []
    assert "sb_secret_prod_role_key" not in caplog.text
    assert secret_resume_text not in caplog.text


@pytest.mark.parametrize("env_name", ["development", "testing"])
def test_dev_and_testing_retain_local_fallback_and_download(
    client: TestClient, db: Session, monkeypatch, isolated_resumes_dir: Path, env_name: str
):
    """Non-production environments continue supporting local fallback when Supabase is unavailable."""
    user, hdrs = _make_candidate(db, f"{env_name}_{uuid.uuid4().hex[:6]}@test.com")
    monkeypatch.setattr(storage_service.settings, "app_env", env_name)
    monkeypatch.setattr(storage_service.settings, "supabase_url", "https://dev-proj.supabase.co")
    monkeypatch.setattr(storage_service.settings, "supabase_service_role_key", "sb_dev_key")
    monkeypatch.setattr(storage_service.settings, "supabase_resumes_bucket", "resumes")

    calls: list[dict] = []
    outcomes = {"POST": [httpx.ConnectError("Offline local dev")]}
    monkeypatch.setattr(httpx, "Client", lambda *a, **kw: _ScriptedHttpxClient(outcomes, calls))

    res = client.post(
        "/api/candidate/resume",
        headers=hdrs,
        files={"file": ("dev_resume.pdf", io.BytesIO(_make_pdf()), "application/pdf")},
    )
    assert res.status_code == 200, res.text
    resume_id = res.json()["data"]["resume_id"]
    row = db.query(Resume).filter(Resume.id == uuid.UUID(resume_id)).first()
    assert row is not None
    assert row.storage_provider == "local"
    assert Path(row.storage_path).is_file()
    assert not Path(row.storage_path).name.startswith(".tmp_")

    dl = client.get(f"/api/resumes/{resume_id}/download", headers=hdrs)
    assert dl.status_code == 200
    assert dl.content.startswith(b"%PDF-1.4")


@pytest.mark.parametrize("endpoint", ["/api/resumes/upload", "/api/candidate/resume"])
def test_successful_supabase_upload_leaves_no_permanent_local_duplicate(
    client: TestClient, db: Session, monkeypatch, isolated_resumes_dir: Path, endpoint: str
):
    """Successful production Supabase upload extracts text and cleans temporary local staging file."""
    user, hdrs = _make_candidate(db, f"supa_ok_{uuid.uuid4().hex[:6]}@test.com")
    _configure_prod_supabase(monkeypatch, bucket="resumes-prod")

    calls: list[dict] = []
    outcomes = {"POST": [httpx.Response(200, json={"Key": "resumes-prod/obj.pdf"})]}
    monkeypatch.setattr(httpx, "Client", lambda *a, **kw: _ScriptedHttpxClient(outcomes, calls))

    res = client.post(
        endpoint,
        headers=hdrs,
        files={"file": ("prod_cv.pdf", io.BytesIO(_make_pdf("Python React SQL Architect")), "application/pdf")},
    )
    assert res.status_code in (200, 201), res.text
    payload = res.json()["data"]
    assert payload["extraction_status"] == "completed"
    assert "Python" in (payload.get("skills") or [])

    row = db.query(Resume).filter(Resume.candidate_id == user.id).order_by(Resume.created_at.desc()).first()
    assert row is not None
    assert row.storage_provider == "supabase"
    assert row.storage_bucket == "resumes-prod"
    assert row.storage_path.startswith(f"resumes-prod/{user.id}/")

    # Zero permanent duplicate or leftover .tmp_* file on local disk
    resumes_dir = isolated_resumes_dir / "resumes"
    assert not resumes_dir.exists() or list(resumes_dir.iterdir()) == []


@pytest.mark.parametrize(
    "endpoint,api_module_name",
    [
        ("/api/resumes/upload", "app.api.resumes"),
        ("/api/candidate/resume", "app.api.candidate"),
    ],
)
def test_db_commit_failure_after_supabase_upload_cleans_remote_object_and_temp_file(
    client: TestClient,
    db: Session,
    monkeypatch,
    isolated_resumes_dir: Path,
    endpoint: str,
    api_module_name: str,
):
    """If DB commit fails after Supabase upload succeeds, both the uncommitted remote object and local temp file are removed."""
    import importlib

    user, hdrs = _make_candidate(db, f"commit_fail_{uuid.uuid4().hex[:6]}@test.com")
    _configure_prod_supabase(monkeypatch, bucket="resumes")

    calls: list[dict] = []
    outcomes = {
        "POST": [httpx.Response(200, json={"Key": "resumes/ok.pdf"})],
        "DELETE": [httpx.Response(200, json={})],
    }
    monkeypatch.setattr(httpx, "Client", lambda *a, **kw: _ScriptedHttpxClient(outcomes, calls))

    target_api = importlib.import_module(api_module_name)

    orig_commit = db.commit
    orig_enqueue = target_api.enqueue_resume_embedding_job_if_consented
    arm_commit_failure = {"armed": False}

    def _arming_enqueue(*args, **kwargs):
        res_val = orig_enqueue(*args, **kwargs)
        arm_commit_failure["armed"] = True
        return res_val

    def _conditional_failing_commit():
        if arm_commit_failure["armed"]:
            raise RuntimeError("Simulated DB commit failure")
        return orig_commit()

    # Arm commit failure right after Resume/audit/embedding rows are flushed, directly before db.commit()
    monkeypatch.setattr(target_api, "enqueue_resume_embedding_job_if_consented", _arming_enqueue)
    monkeypatch.setattr(db, "commit", _conditional_failing_commit)
    with pytest.raises(RuntimeError, match="Simulated DB commit failure"):
        client.post(
            endpoint,
            headers=hdrs,
            files={"file": ("rollback.pdf", io.BytesIO(_make_pdf()), "application/pdf")},
        )
    monkeypatch.setattr(db, "commit", orig_commit)

    assert arm_commit_failure["armed"] is True

    assert len(calls) == 2
    assert calls[0]["method"] == "POST"
    assert calls[1]["method"] == "DELETE"
    assert f"/storage/v1/object/resumes/{user.id}/" in calls[1]["url"]
    assert db.query(Resume).filter(Resume.candidate_id == user.id).count() == 0
    resumes_dir = isolated_resumes_dir / "resumes"
    assert not resumes_dir.exists() or list(resumes_dir.iterdir()) == []


def test_temp_cleanup_failure_logged_safely_and_worker_protects_referenced_tmp_files(
    client: TestClient, db: Session, monkeypatch, isolated_resumes_dir: Path, caplog
):
    """Post-commit temp unlink error is logged safely without failing upload, and worker skips active references."""
    user, hdrs = _make_candidate(db, f"cleanup_warn_{uuid.uuid4().hex[:6]}@test.com")
    _configure_prod_supabase(monkeypatch, bucket="resumes")

    calls: list[dict] = []
    outcomes = {"POST": [httpx.Response(200, json={"Key": "resumes/ok.pdf"})]}
    monkeypatch.setattr(httpx, "Client", lambda *a, **kw: _ScriptedHttpxClient(outcomes, calls))

    orig_unlink = Path.unlink

    def _blocked_unlink(self: Path, *args, **kwargs):
        if self.name.startswith(".tmp_"):
            raise PermissionError("Simulated Windows file lock")
        return orig_unlink(self, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", _blocked_unlink)
    with caplog.at_level(logging.WARNING, logger="hiringwala.storage"):
        res = client.post(
            "/api/resumes/upload",
            headers=hdrs,
            files={"file": ("locked_tmp.pdf", io.BytesIO(_make_pdf()), "application/pdf")},
        )
    assert res.status_code == 201
    assert "Temporary local resume staging cleanup failed: PermissionError" in caplog.text
    monkeypatch.setattr(Path, "unlink", orig_unlink)

    resumes_dir = isolated_resumes_dir / "resumes"
    leftover_tmps = list(resumes_dir.glob(".tmp_*"))
    assert len(leftover_tmps) == 1
    abandoned_tmp = leftover_tmps[0]

    # Create a referenced .tmp_ file tied to an active Resume and one tied to an active StorageDeletionJob
    referenced_tmp = resumes_dir / ".tmp_referenced_keep.pdf"
    referenced_tmp.write_bytes(b"%PDF-1.4\nKeep\n")
    job_tmp = resumes_dir / ".tmp_job_keep.pdf"
    job_tmp.write_bytes(b"%PDF-1.4\nJobKeep\n")

    db.add(
        Resume(
            candidate_id=user.id,
            filename="referenced.pdf",
            file_type="pdf",
            file_size=16,
            storage_path=str(referenced_tmp),
            storage_provider="local",
            storage_bucket="resumes",
            is_primary=False,
        )
    )
    db.add(
        StorageDeletionJob(
            storage_provider="local",
            storage_path=str(job_tmp),
            storage_bucket="resumes",
            resource_type="resume",
            job_status="pending",
            retry_count=0,
            max_retries=5,
            next_retry_at=datetime.now(timezone.utc),
        )
    )
    db.commit()

    stale_ts = time.time() - 7200
    for f in (abandoned_tmp, referenced_tmp, job_tmp):
        os.utime(f, (stale_ts, stale_ts))

    removed = cleanup_abandoned_staged_files(max_age_seconds=1800, db=db)
    assert removed == 1
    assert not abandoned_tmp.exists()
    assert referenced_tmp.exists()
    assert job_tmp.exists()


@pytest.mark.parametrize("endpoint", ["/api/resumes/upload", "/api/candidate/resume"])
def test_primary_resume_replacement_during_production_outage_preserves_existing_primary(
    client: TestClient, db: Session, monkeypatch, isolated_resumes_dir: Path, endpoint: str
):
    """Replacing an existing primary resume during a production Supabase outage fails closed without affecting the primary resume."""
    user, hdrs = _make_candidate(db, f"replace_outage_{uuid.uuid4().hex[:6]}@test.com")
    _configure_prod_supabase(monkeypatch, bucket="resumes-prod")

    initial_calls: list[dict] = []
    initial_outcomes = {"POST": [httpx.Response(200, json={"Key": "resumes-prod/initial.pdf"})]}
    monkeypatch.setattr(httpx, "Client", lambda *a, **kw: _ScriptedHttpxClient(initial_outcomes, initial_calls))

    res_initial = client.post(
        endpoint,
        headers=hdrs,
        files={"file": ("initial_cv.pdf", io.BytesIO(_make_pdf("Initial Primary Python Resume")), "application/pdf")},
    )
    assert res_initial.status_code in (200, 201), res_initial.text

    existing = db.query(Resume).filter(Resume.candidate_id == user.id).one()
    original_id = existing.id
    original_storage_path = existing.storage_path
    original_sha256 = existing.sha256_hash
    jobs_before = db.query(StorageDeletionJob).count()

    # Simulate production Supabase outage on replacement upload
    outage_calls: list[dict] = []
    outage_outcomes = {"POST": [httpx.ReadTimeout("Production Supabase outage")]}
    monkeypatch.setattr(httpx, "Client", lambda *a, **kw: _ScriptedHttpxClient(outage_outcomes, outage_calls))

    res_replace = client.post(
        endpoint,
        headers=hdrs,
        files={"file": ("replacement_cv.pdf", io.BytesIO(_make_pdf("Replacement Resume")), "application/pdf")},
    )
    assert res_replace.status_code == 503, res_replace.text

    # Only POST attempted; never deleted existing remote object or queued deletion
    assert [c["method"] for c in outage_calls] == ["POST"]
    assert db.query(StorageDeletionJob).count() == jobs_before

    # Existing primary Resume remains intact and active
    db.expire_all()
    resumes = db.query(Resume).filter(Resume.candidate_id == user.id).all()
    assert len(resumes) == 1
    surviving = resumes[0]
    assert surviving.id == original_id
    assert surviving.is_primary is True
    assert surviving.storage_provider == "supabase"
    assert surviving.storage_bucket == "resumes-prod"
    assert surviving.storage_path == original_storage_path
    assert surviving.sha256_hash == original_sha256

    resumes_dir = isolated_resumes_dir / "resumes"
    assert not resumes_dir.exists() or list(resumes_dir.iterdir()) == []


def test_cleanup_abandoned_staged_files_fails_closed_when_db_is_none(
    monkeypatch, tmp_path: Path, caplog
):
    """cleanup_abandoned_staged_files must fail closed and delete nothing when db is None."""
    monkeypatch.setattr(storage_service.settings, "storage_dir", str(tmp_path))
    resumes_dir = tmp_path / "resumes"
    avatars_dir = tmp_path / "avatars" / str(uuid.uuid4())
    resumes_dir.mkdir(parents=True, exist_ok=True)
    avatars_dir.mkdir(parents=True, exist_ok=True)

    stale_tmp = resumes_dir / ".tmp_no_db_keep.pdf"
    stale_del = avatars_dir / "avatar.webp.deleting_deadbeef"
    for p in (stale_tmp, stale_del):
        p.write_bytes(b"staged")
    stale_ts = time.time() - 7200
    os.utime(stale_tmp, (stale_ts, stale_ts))
    os.utime(stale_del, (stale_ts, stale_ts))

    with caplog.at_level(logging.WARNING, logger="hiringwala.deletion_worker"):
        removed = cleanup_abandoned_staged_files(max_age_seconds=1800, db=None)

    assert removed == 0
    assert stale_tmp.exists()
    assert stale_del.exists()
    assert "database session is required" in caplog.text


def test_cleanup_abandoned_staged_files_preserves_young_and_all_referenced_types(
    db: Session, monkeypatch, tmp_path: Path
):
    """Protects young staged files plus Resume, User, Organization, and active/retryable job references; deletes old unreferenced files."""
    monkeypatch.setattr(storage_service.settings, "storage_dir", str(tmp_path))
    resumes_dir = tmp_path / "resumes"
    avatars_dir = tmp_path / "avatars" / str(uuid.uuid4())
    org_logos_dir = tmp_path / "organization-logos" / str(uuid.uuid4())
    for d in (resumes_dir, avatars_dir, org_logos_dir):
        d.mkdir(parents=True, exist_ok=True)

    user, _ = _make_candidate(db, f"ref_guard_{uuid.uuid4().hex[:6]}@test.com")
    org = Organization(name="Ref Guard Org", slug=f"ref-guard-{uuid.uuid4().hex[:8]}")
    db.add(org)
    db.flush()

    ref_resume_tmp = resumes_dir / ".tmp_resume_ref.pdf"
    ref_avatar_tmp = avatars_dir / ".tmp_avatar_ref.webp"
    ref_org_tmp = org_logos_dir / ".tmp_org_ref.webp"
    ref_failed_job_del = resumes_dir / "retry.pdf.deleting_retry1"
    young_tmp = resumes_dir / ".tmp_young_active.pdf"
    young_del = avatars_dir / "young.webp.deleting_young1"
    stale_unreferenced_tmp = resumes_dir / ".tmp_abandoned_old.pdf"
    stale_unreferenced_del = org_logos_dir / "old.webp.deleting_old1"

    all_files = (
        ref_resume_tmp,
        ref_avatar_tmp,
        ref_org_tmp,
        ref_failed_job_del,
        young_tmp,
        young_del,
        stale_unreferenced_tmp,
        stale_unreferenced_del,
    )
    for f in all_files:
        f.write_bytes(b"data")

    db.add(
        Resume(
            candidate_id=user.id,
            filename="ref.pdf",
            file_type="pdf",
            file_size=4,
            storage_path=str(ref_resume_tmp),
            storage_provider="local",
            storage_bucket="resumes",
            is_primary=False,
        )
    )
    user.avatar_storage_path = str(ref_avatar_tmp)
    user.avatar_storage_provider = "local"
    org.logo_storage_path = str(ref_org_tmp)
    org.logo_storage_provider = "local"
    db.add(
        StorageDeletionJob(
            storage_provider="local",
            storage_path=str(ref_failed_job_del),
            storage_bucket="resumes",
            resource_type="resume",
            job_status="failed",
            retry_count=1,
            max_retries=5,
            next_retry_at=datetime.now(timezone.utc),
        )
    )
    db.commit()

    stale_ts = time.time() - 7200
    fresh_ts = time.time() - 60
    for f in (ref_resume_tmp, ref_avatar_tmp, ref_org_tmp, ref_failed_job_del, stale_unreferenced_tmp, stale_unreferenced_del):
        os.utime(f, (stale_ts, stale_ts))
    for f in (young_tmp, young_del):
        os.utime(f, (fresh_ts, fresh_ts))

    removed = cleanup_abandoned_staged_files(max_age_seconds=1800, db=db)
    assert removed == 2
    assert not stale_unreferenced_tmp.exists()
    assert not stale_unreferenced_del.exists()
    for protected in (ref_resume_tmp, ref_avatar_tmp, ref_org_tmp, ref_failed_job_del, young_tmp, young_del):
        assert protected.exists()


@pytest.mark.parametrize("cli_flag", ["--cleanup-staged", "--once"])
def test_worker_cli_passes_db_session_and_always_closes_on_success_and_error(
    db: Session, monkeypatch, tmp_path: Path, cli_flag: str
):
    """run_deletion_worker CLI passes an active DB session to cleanup_abandoned_staged_files and closes it even on exceptions."""
    import sys
    from scripts import run_deletion_worker

    monkeypatch.setattr(storage_service.settings, "storage_dir", str(tmp_path))
    resumes_dir = tmp_path / "resumes"
    resumes_dir.mkdir(parents=True, exist_ok=True)
    stale_tmp = resumes_dir / ".tmp_cli_abandoned.pdf"
    stale_tmp.write_bytes(b"stale")
    stale_ts = time.time() - 7200
    os.utime(stale_tmp, (stale_ts, stale_ts))

    session_events: list[str] = []

    class _TrackedSessionProxy:
        def __getattr__(self, item):
            return getattr(db, item)

        def close(self):
            session_events.append("closed")

    tracked_db = _TrackedSessionProxy()
    monkeypatch.setattr(run_deletion_worker, "SessionLocal", lambda: tracked_db)
    monkeypatch.setattr(run_deletion_worker, "recover_crashed_jobs", lambda session: 0)
    monkeypatch.setattr(
        run_deletion_worker,
        "claim_and_process_jobs",
        lambda session, batch_size=20: {"processed": 0, "succeeded": 0, "failed": 0},
    )

    observed_calls: list[dict] = []
    orig_cleanup = cleanup_abandoned_staged_files

    def _spy_cleanup(*args, **kwargs):
        observed_calls.append({"args": args, "kwargs": dict(kwargs)})
        return orig_cleanup(*args, **kwargs)

    monkeypatch.setattr(run_deletion_worker, "cleanup_abandoned_staged_files", _spy_cleanup)
    monkeypatch.setattr(sys, "argv", ["run_deletion_worker.py", cli_flag, "--max-age", "900"])

    run_deletion_worker.main()

    assert len(observed_calls) == 1
    assert observed_calls[0]["kwargs"].get("max_age_seconds") == 900
    assert observed_calls[0]["kwargs"].get("db") is tracked_db
    assert session_events == ["closed"]
    assert not stale_tmp.exists()

    # Exception path must still close DB reliably
    session_events.clear()

    def _failing_cleanup(*args, **kwargs):
        raise RuntimeError("Simulated cleanup failure")

    monkeypatch.setattr(run_deletion_worker, "cleanup_abandoned_staged_files", _failing_cleanup)
    with pytest.raises(RuntimeError, match="Simulated cleanup failure"):
        run_deletion_worker.main()
    assert session_events == ["closed"]

"""
Focused regression tests for Supabase Storage Audit Findings 1–4.

Verifies (using mocked httpx transports; never hitting real Supabase):
- Finding 1: Candidate & HR Supabase avatar streaming (`read_private_storage_bytes` timeout fix, auth, timeouts, HTTP errors).
- Finding 2: Production fail-closed image uploads (`allow_bucket_creation=False`, service-role required, HTTP 503).
- Finding 3: Safe resume download & retry-extraction error mapping (`404` preserved, upstream/network/auth mapped to `503` without secret/detail leakage).
- Finding 4: Privileged storage operations require `SUPABASE_SERVICE_ROLE_KEY` (no anon-key fallback).
"""

from __future__ import annotations

import io
import uuid
from pathlib import Path

from fastapi.testclient import TestClient
import httpx
from PIL import Image
import pytest
from sqlalchemy.orm import Session

from app.core.security import create_access_token, hash_password
from app.db.models.application import Application
from app.db.models.job import Job
from app.db.models.organization import Organization, OrganizationMembership
from app.db.models.resume import Resume
from app.db.models.user import User
from app.services.storage import storage_service
from app.services.storage.storage_service import (
    StorageDeleteError,
    create_supabase_signed_url,
    create_supabase_signed_urls_batch,
    delete_from_storage,
    download_from_supabase_storage,
    get_supabase_auth_headers,
    is_supabase_configured,
    read_private_storage_bytes,
    upload_to_supabase_storage,
)


def _img_bytes(fmt: str = "PNG", size: tuple[int, int] = (128, 128)) -> bytes:
    img = Image.new("RGBA" if fmt == "PNG" else "RGB", size, (40, 120, 210))
    buf = io.BytesIO()
    img.save(buf, format=fmt)
    return buf.getvalue()


def _pdf_bytes() -> bytes:
    return b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\n%%EOF\n"


def _make_user(db: Session, *, email: str, role: str = "candidate") -> tuple[User, dict[str, str]]:
    u = User(
        email=email,
        full_name="Test User",
        role=role,
        password_hash=hash_password("StrongPass@2026!"),
        is_verified=True,
        is_active=True,
    )
    db.add(u)
    db.commit()
    db.refresh(u)
    token = create_access_token(user_id=u.id, role=u.role, email=u.email)
    return u, {"Authorization": f"Bearer {token}"}


def _make_org_member(
    db: Session, *, org: Organization, email: str, org_role: str = "owner"
) -> tuple[User, dict[str, str]]:
    u, hdrs = _make_user(db, email=email, role="recruiter")
    db.add(OrganizationMembership(organization_id=org.id, user_id=u.id, role=org_role))
    db.commit()
    return u, hdrs


def _set_supabase(
    monkeypatch,
    *,
    app_env: str = "production",
    url: str | None = "https://mock-project.supabase.co",
    service_role_key: str | None = "sb_service_role_secret",
    anon_key: str | None = None,
    legacy_key: str | None = None,
) -> None:
    monkeypatch.setattr(storage_service.settings, "app_env", app_env)
    monkeypatch.setattr(storage_service.settings, "supabase_url", url)
    monkeypatch.setattr(storage_service.settings, "supabase_service_role_key", service_role_key)
    monkeypatch.setattr(storage_service.settings, "supabase_anon_key", anon_key)
    monkeypatch.setattr(storage_service.settings, "supabase_key", legacy_key)
    monkeypatch.setattr(storage_service.settings, "supabase_resumes_bucket", "resumes")
    monkeypatch.setattr(storage_service.settings, "supabase_avatars_bucket", "avatars")
    monkeypatch.setattr(storage_service.settings, "supabase_org_logos_bucket", "organization-logos")


class _MockClient:
    def __init__(self, outcomes: dict[str, list[object]], calls: list[dict], *, timeout: object = None):
        self._outcomes = outcomes
        self._calls = calls
        self._timeout = timeout

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def _run(self, method: str, url: str, headers=None, json=None):
        self._calls.append(
            {
                "method": method,
                "url": url,
                "headers": dict(headers or {}),
                "json": json,
                "timeout": self._timeout,
            }
        )
        queue = self._outcomes.get(method, [])
        if not queue:
            raise AssertionError(f"Unexpected HTTP {method} {url}")
        nxt = queue.pop(0)
        if isinstance(nxt, Exception):
            raise nxt
        return nxt

    def get(self, url: str, headers=None, **kwargs):
        return self._run("GET", url, headers=headers)

    def post(self, url: str, content=None, json=None, headers=None, **kwargs):
        return self._run("POST", url, headers=headers, json=json)

    def delete(self, url: str, headers=None, **kwargs):
        return self._run("DELETE", url, headers=headers)


# ── Finding 1: Candidate & HR Avatar Supabase Streaming ───────────────────────


def test_finding1_supabase_candidate_and_hr_avatar_streaming_and_auth(
    client: TestClient, db: Session, monkeypatch
):
    _set_supabase(monkeypatch, app_env="production")
    cand, cand_hdrs = _make_user(db, email=f"av_cand_{uuid.uuid4().hex[:6]}@example.com")
    avatar_key = f"avatars/{cand.id}/{uuid.uuid4()}.webp"
    cand.avatar_storage_provider = "supabase"
    cand.avatar_storage_path = avatar_key
    cand.avatar_storage_bucket = "avatars"
    cand.avatar_mime_type = "image/webp"

    org = Organization(name="Acme Labs", slug=f"acme-{uuid.uuid4().hex[:6]}")
    db.add(org)
    db.flush()
    job = Job(organization_id=org.id, title="Engineer", raw_description="Python APIs", status="Active")
    db.add(job)
    db.flush()
    db.add(Application(job_id=job.id, candidate_id=cand.id, status="applied"))

    other_org = Organization(name="Other Labs", slug=f"other-{uuid.uuid4().hex[:6]}")
    db.add(other_org)
    db.flush()
    _, hr_hdrs = _make_org_member(db, org=org, email=f"hr_{uuid.uuid4().hex[:6]}@example.com", org_role="recruiter")
    _, cross_org_hdrs = _make_org_member(
        db, org=other_org, email=f"other_hr_{uuid.uuid4().hex[:6]}@example.com", org_role="recruiter"
    )
    db.commit()

    expected_bytes = _img_bytes("WEBP", (64, 64))
    calls: list[dict] = []
    outcomes = {
        "GET": [
            httpx.Response(200, content=expected_bytes),
            httpx.Response(200, content=expected_bytes),
        ]
    }
    monkeypatch.setattr(httpx, "Client", lambda *a, **kw: _MockClient(outcomes, calls, timeout=kw.get("timeout")))

    # Candidate self-retrieval from Supabase succeeds with bounded timeout & strict headers
    cand_resp = client.get("/api/candidate/avatar", headers=cand_hdrs)
    assert cand_resp.status_code == 200
    assert cand_resp.content == expected_bytes
    assert cand_resp.headers["x-content-type-options"] == "nosniff"
    assert "no-store" in cand_resp.headers["cache-control"]
    assert calls[0]["timeout"] == 10.0

    # Authorized HR retrieval succeeds
    hr_resp = client.get(f"/api/recruiter/candidates/{cand.id}/avatar", headers=hr_hdrs)
    assert hr_resp.status_code == 200
    assert hr_resp.content == expected_bytes
    assert calls[1]["timeout"] == 10.0

    # Unauthenticated & cross-organization requests are rejected without touching Supabase
    assert client.get("/api/candidate/avatar").status_code == 401
    assert client.get(f"/api/recruiter/candidates/{cand.id}/avatar").status_code == 401
    assert client.get(f"/api/recruiter/candidates/{cand.id}/avatar", headers=cross_org_hdrs).status_code == 403
    assert len(calls) == 2


def test_finding1_supabase_avatar_streaming_timeout_and_upstream_errors(
    client: TestClient, db: Session, monkeypatch
):
    _set_supabase(monkeypatch, app_env="production")
    cand, cand_hdrs = _make_user(db, email=f"av_err_{uuid.uuid4().hex[:6]}@example.com")
    cand.avatar_storage_provider = "supabase"
    cand.avatar_storage_path = f"avatars/{cand.id}/{uuid.uuid4()}.webp"
    cand.avatar_storage_bucket = "avatars"
    db.commit()

    calls: list[dict] = []
    outcomes = {
        "GET": [
            httpx.ReadTimeout("timed out connecting to https://mock-project.supabase.co sb_service_role_secret"),
            httpx.Response(502, text="bad gateway sb_service_role_secret"),
            httpx.Response(404, text="not found"),
        ]
    }
    monkeypatch.setattr(httpx, "Client", lambda *a, **kw: _MockClient(outcomes, calls, timeout=kw.get("timeout")))

    timeout_resp = client.get("/api/candidate/avatar", headers=cand_hdrs)
    assert timeout_resp.status_code == 503
    assert "sb_service_role_secret" not in timeout_resp.text
    assert "mock-project.supabase.co" not in timeout_resp.text

    upstream_resp = client.get("/api/candidate/avatar", headers=cand_hdrs)
    assert upstream_resp.status_code == 503
    assert "sb_service_role_secret" not in upstream_resp.text

    missing_resp = client.get("/api/candidate/avatar", headers=cand_hdrs)
    assert missing_resp.status_code == 404


# ── Finding 2: Production Image Uploads Fail Closed & No Bucket Auto-Creation ─


def test_finding2_production_avatar_and_logo_fail_closed_without_auto_bucket_or_anon_key(
    client: TestClient, db: Session, monkeypatch, tmp_path: Path
):
    monkeypatch.setattr(storage_service.settings, "storage_dir", str(tmp_path))
    cand, cand_hdrs = _make_user(db, email=f"f2_cand_{uuid.uuid4().hex[:6]}@example.com")
    org = Organization(name="Brand Co", slug=f"brand-{uuid.uuid4().hex[:6]}")
    db.add(org)
    db.flush()
    _, owner_hdrs = _make_org_member(
        db, org=org, email=f"f2_owner_{uuid.uuid4().hex[:6]}@example.com", org_role="owner"
    )
    db.commit()

    # 1. Production with ANON KEY only -> must fail closed 503, no HTTP call, no local write
    _set_supabase(monkeypatch, app_env="production", service_role_key="", anon_key="sb_anon_only")
    calls: list[dict] = []
    monkeypatch.setattr(httpx, "Client", lambda *a, **kw: _MockClient({}, calls))

    r1 = client.post(
        "/api/candidate/avatar",
        headers=cand_hdrs,
        files={"file": ("avatar.png", io.BytesIO(_img_bytes()), "image/png")},
    )
    r2 = client.post(
        "/api/recruiter/company/logo",
        headers={**owner_hdrs, "X-Organization-Id": str(org.id)},
        files={"file": ("logo.png", io.BytesIO(_img_bytes()), "image/png")},
    )
    assert r1.status_code == 503
    assert r2.status_code == 503
    assert len(calls) == 0
    assert not (tmp_path / "avatars").exists()
    assert not (tmp_path / "organization-logos").exists()

    # 2. Production with valid service role but missing bucket (404) -> 503, NO bucket-creation POST
    _set_supabase(monkeypatch, app_env="production", service_role_key="sb_service_role_secret")
    outcomes = {
        "POST": [
            httpx.Response(404, json={"message": "Bucket not found"}),
            httpx.Response(404, json={"message": "Bucket not found"}),
        ]
    }
    monkeypatch.setattr(httpx, "Client", lambda *a, **kw: _MockClient(outcomes, calls))

    r3 = client.post(
        "/api/candidate/avatar",
        headers=cand_hdrs,
        files={"file": ("avatar.png", io.BytesIO(_img_bytes()), "image/png")},
    )
    r4 = client.post(
        "/api/recruiter/company/logo",
        headers={**owner_hdrs, "X-Organization-Id": str(org.id)},
        files={"file": ("logo.png", io.BytesIO(_img_bytes()), "image/png")},
    )
    assert r3.status_code == 503
    assert r4.status_code == 503
    assert len(calls) == 2
    assert all("/storage/v1/bucket" not in c["url"] for c in calls)
    assert not (tmp_path / "avatars").exists()
    assert not (tmp_path / "organization-logos").exists()


# ── Finding 3: Safe Resume Download & Retry-Extraction Error Mapping ──────────


@pytest.mark.parametrize(
    "outcome,expected_status",
    [
        (httpx.Response(404, text="Object not found"), 404),
        (httpx.Response(401, text="Invalid JWT sb_service_role_secret"), 503),
        (httpx.Response(403, text="Forbidden https://mock-project.supabase.co"), 503),
        (httpx.Response(500, text="Internal error sb_service_role_secret"), 503),
        (httpx.TimeoutException("timeout on https://mock-project.supabase.co"), 503),
    ],
)
def test_finding3_resume_download_maps_errors_safely(
    client: TestClient, db: Session, monkeypatch, outcome, expected_status
):
    _set_supabase(monkeypatch, app_env="production")
    cand, cand_hdrs = _make_user(db, email=f"res_dl_{uuid.uuid4().hex[:6]}@example.com")
    resume = Resume(
        candidate_id=cand.id,
        filename="cv.pdf",
        file_type="pdf",
        file_size=64,
        storage_provider="supabase",
        storage_path=f"resumes/{cand.id}/cv.pdf",
        storage_bucket="resumes",
        sha256_hash="a" * 64,
        extraction_status="completed",
        is_primary=True,
    )
    db.add(resume)
    db.commit()

    calls: list[dict] = []
    monkeypatch.setattr(httpx, "Client", lambda *a, **kw: _MockClient({"GET": [outcome]}, calls))

    res = client.get(f"/api/resumes/{resume.id}/download", headers=cand_hdrs)
    assert res.status_code == expected_status
    assert "sb_service_role_secret" not in res.text
    assert "mock-project.supabase.co" not in res.text
    assert "Invalid JWT" not in res.text


def test_finding3_resume_download_unconfigured_and_retry_extraction_safe_errors(
    client: TestClient, db: Session, monkeypatch, tmp_path: Path
):
    monkeypatch.setattr(storage_service.settings, "storage_dir", str(tmp_path))
    _set_supabase(monkeypatch, app_env="production", url=None, service_role_key=None)

    cand, cand_hdrs = _make_user(db, email=f"res_unconf_{uuid.uuid4().hex[:6]}@example.com")
    resume = Resume(
        candidate_id=cand.id,
        filename="cv.pdf",
        file_type="pdf",
        file_size=64,
        storage_provider="supabase",
        storage_path=f"resumes/{cand.id}/cv.pdf",
        storage_bucket="resumes",
        sha256_hash="b" * 64,
        extraction_status="failed",
        is_primary=True,
    )
    db.add(resume)
    db.commit()

    dl_res = client.get(f"/api/resumes/{resume.id}/download", headers=cand_hdrs)
    assert dl_res.status_code == 503

    retry_res = client.post("/api/candidate/resume/retry-extraction", headers=cand_hdrs)
    assert retry_res.status_code == 503

    # Also verify non-HTTP exceptions inside download_from_supabase_storage don't leak raw details
    _set_supabase(monkeypatch, app_env="production")
    monkeypatch.setattr(
        storage_service,
        "download_from_supabase_storage",
        lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("secret_internal_exception_token")),
    )
    monkeypatch.setattr(
        "app.api.resumes.download_from_supabase_storage",
        lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("secret_internal_exception_token")),
    )
    dl_err_res = client.get(f"/api/resumes/{resume.id}/download", headers=cand_hdrs)
    assert dl_err_res.status_code == 503
    assert "secret_internal_exception_token" not in dl_err_res.text


# ── Finding 4: Privileged Storage Operations Require Service Role Key ─────────


def test_finding4_anon_or_legacy_key_never_used_for_private_storage_operations(monkeypatch):
    _set_supabase(
        monkeypatch,
        app_env="development",
        service_role_key=None,
        anon_key="sb_anon_key_should_not_power_storage",
        legacy_key="sb_legacy_key_should_not_power_storage",
    )

    calls: list[dict] = []
    monkeypatch.setattr(httpx, "Client", lambda *a, **kw: _MockClient({}, calls))

    assert is_supabase_configured() is False
    assert get_supabase_auth_headers() == {}

    sb_path, provider = upload_to_supabase_storage(
        content=_pdf_bytes(),
        object_key=f"{uuid.uuid4()}/cv.pdf",
        content_type="application/pdf",
        bucket="resumes",
    )
    assert (sb_path, provider) == ("", "local")
    assert create_supabase_signed_url("resumes/a/cv.pdf", bucket="resumes") == ""
    assert create_supabase_signed_urls_batch(["avatars/a/b.webp"], bucket="avatars") == {}

    with pytest.raises(Exception) as dl_err:
        download_from_supabase_storage("resumes/a/cv.pdf", bucket="resumes")
    assert getattr(dl_err.value, "status_code", None) == 503

    with pytest.raises(Exception) as read_err:
        read_private_storage_bytes("supabase", "avatars/a/b.webp", bucket="avatars")
    assert getattr(read_err.value, "status_code", None) == 503

    # In production, deletion also refuses to operate without service-role key
    monkeypatch.setattr(storage_service.settings, "app_env", "production")
    with pytest.raises(StorageDeleteError):
        delete_from_storage("supabase", "resumes/a/cv.pdf", bucket="resumes", raise_on_error=True)

    assert len(calls) == 0

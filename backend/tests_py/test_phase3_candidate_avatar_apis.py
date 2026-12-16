"""
Phase 3 Step 2 Tests — Candidate Avatar HTTP APIs & Scoped HR Delivery.

Covers all 15 audit/security/performance requirements:
1. Self-service upload (`POST`/`PUT /api/candidate/avatar`) & retrieval (`GET /api/candidate/avatar*`).
2. Ownership isolation (ignores client user_id/path, rejects cross-user/HR writes, rejects ?token= JWT).
3. Rejection of unsupported, oversized (>5MB), malformed, and animated images.
4. Replacement queues/executes deletion of old avatar without deleting active avatar; rollback safety.
5. Idempotent removal (`DELETE /api/candidate/avatar`).
6. Concurrent replacement vs deletion race safety.
7. Account-deletion vs avatar-upload race safety & orphan cleanup.
8. HR with `view_candidates` accesses applicant avatar in active org.
9. HR without `view_candidates` receives 403.
10. HR denied 403 for non-applicant user.
11. HR denied 403 across organizations.
12. Platform admin follows existing header validation & bypass conventions.
13. Signed URLs never persisted in `User.avatar_url` or Redis caches.
14. Batch signing deduplicates paths, degrades safely on failure, and eager loads without N+1 queries.
"""

from __future__ import annotations

import asyncio
import io
import json
import uuid
from datetime import datetime, timezone
from pathlib import Path

from fastapi.testclient import TestClient
import httpx
from PIL import Image
import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from app.core.database import Base
from app.core.rate_limit import reset_rate_limits
from app.core.security import ORG_ROLE_PERMISSIONS, create_access_token, hash_password
from app.db.models.application import Application
from app.db.models.candidate_profile import CandidateProfile
from app.db.models.job import Job
from app.db.models.organization import Organization, OrganizationMembership
from app.db.models.skill import CandidateSkill, Skill
from app.db.models.storage_deletion_job import StorageDeletionJob
from app.db.models.user import User
from app.services.cache_service import cache_service
from app.services.consent import ConsentService
from app.services.storage import storage_service


def _img_bytes(fmt: str = "PNG", size: tuple[int, int] = (200, 200)) -> bytes:
    img = Image.new("RGBA" if fmt == "PNG" else "RGB", size, (30, 110, 220))
    buf = io.BytesIO()
    img.save(buf, format=fmt)
    return buf.getvalue()


def _animated_webp() -> bytes:
    f1 = Image.new("RGBA", (64, 64), (255, 0, 0, 255))
    f2 = Image.new("RGBA", (64, 64), (0, 255, 0, 255))
    buf = io.BytesIO()
    f1.save(buf, format="WEBP", save_all=True, append_images=[f2], duration=100, loop=0)
    return buf.getvalue()


def _create_user(
    db: Session,
    *,
    email: str,
    role: str = "candidate",
    name: str = "Test User",
) -> tuple[User, str]:
    u = User(
        email=email,
        full_name=name,
        role=role,
        password_hash=hash_password("StrongPass@2026!"),
        is_verified=True,
        is_active=True,
    )
    db.add(u)
    db.commit()
    db.refresh(u)
    tok = create_access_token(user_id=u.id, role=u.role, email=u.email)
    return u, tok


def _create_org_member(
    db: Session,
    *,
    org: Organization,
    email: str,
    org_role: str = "recruiter",
    platform_role: str = "recruiter",
) -> tuple[User, str]:
    u, _ = _create_user(db, email=email, role=platform_role, name=email)
    db.add(OrganizationMembership(organization_id=org.id, user_id=u.id, role=org_role))
    db.commit()
    tok = create_access_token(user_id=u.id, role=u.role, email=u.email)
    return u, tok


def _create_org_job_and_application(
    db: Session,
    *,
    org: Organization,
    candidate: User,
    title: str = "Backend Engineer",
) -> tuple[Job, Application]:
    job = Job(
        organization_id=org.id,
        title=title,
        raw_description="Build Python APIs.",
        status="Active",
    )
    db.add(job)
    db.flush()
    app_row = Application(job_id=job.id, candidate_id=candidate.id, status="applied")
    db.add(app_row)
    db.commit()
    return job, app_row


def _configure_supabase(monkeypatch, bucket: str = "avatars") -> None:
    monkeypatch.setattr(storage_service.settings, "supabase_url", "https://example.supabase.co")
    monkeypatch.setattr(storage_service.settings, "supabase_service_role_key", "sb_service_role_secret")
    monkeypatch.setattr(storage_service.settings, "supabase_key", None)
    monkeypatch.setattr(storage_service.settings, "supabase_anon_key", None)
    monkeypatch.setattr(storage_service.settings, "supabase_avatars_bucket", bucket)


class _StubSyncClient:
    def __init__(self, handler, calls: list[dict]):
        self._handler = handler
        self._calls = calls

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def post(self, url: str, content=None, json=None, headers=None):
        self._calls.append({"method": "POST", "url": url, "json": json, "headers": headers})
        return self._handler("POST", url, json=json, content=content, headers=headers)

    def get(self, url: str, headers=None):
        self._calls.append({"method": "GET", "url": url, "headers": headers})
        return self._handler("GET", url, headers=headers)

    def delete(self, url: str, headers=None):
        self._calls.append({"method": "DELETE", "url": url, "headers": headers})
        return self._handler("DELETE", url, headers=headers)


@pytest.fixture(autouse=True)
def reset_limits_and_local_storage(monkeypatch, tmp_path):
    reset_rate_limits()
    monkeypatch.setattr(storage_service.settings, "storage_dir", str(tmp_path))
    monkeypatch.setattr(storage_service.settings, "app_env", "testing")
    monkeypatch.setattr(storage_service.settings, "supabase_url", None)
    monkeypatch.setattr(storage_service.settings, "supabase_service_role_key", None)
    monkeypatch.setattr(storage_service.settings, "supabase_key", None)
    monkeypatch.setattr(storage_service.settings, "supabase_anon_key", None)
    monkeypatch.setattr(storage_service.settings, "supabase_avatars_bucket", "avatars")
    yield tmp_path
    reset_rate_limits()


# ── 1–7: Candidate Self-Service APIs, Validation, Lifecycle & Concurrency ─────


def test_candidate_upload_retrieve_and_ownership_isolation(client: TestClient, db: Session):
    cand_a, tok_a = _create_user(db, email="cand_a_p3@test.com", role="candidate", name="Cand A")
    cand_b, tok_b = _create_user(db, email="cand_b_p3@test.com", role="candidate", name="Cand B")
    hr_org = Organization(name="HR Co", slug=f"hrco-{uuid.uuid4().hex[:6]}")
    db.add(hr_org)
    db.commit()
    _, hr_tok = _create_org_member(db, org=hr_org, email="hr_p3@test.com")

    # Even if attacker sends user_id / storage_path form fields, server strictly updates current_user.id
    up_res = client.post(
        "/api/candidate/avatar",
        headers={"Authorization": f"Bearer {tok_a}"},
        data={"user_id": str(cand_b.id), "storage_path": "../../etc/passwd"},
        files={"file": ("photo.png", io.BytesIO(_img_bytes("PNG", (300, 300))), "image/png")},
    )
    assert up_res.status_code == 200, up_res.text
    assert up_res.headers.get("cache-control") == "private, no-store"
    assert up_res.headers.get("referrer-policy") == "no-referrer"
    body = up_res.json()["data"]
    assert body["hasAvatar"] is True
    assert body["avatarUrl"].startswith("/api/candidate/avatar?v=")
    assert body["mimeType"] == "image/webp"
    assert "storage_path" not in body and "avatar_storage_path" not in body
    assert "storage_bucket" not in body and "avatar_storage_bucket" not in body

    db.refresh(cand_a)
    db.refresh(cand_b)
    assert cand_a.avatar_url is None  # Signed/stream URL never persisted in avatar_url
    assert cand_a.avatar_storage_provider == "local"
    assert Path(cand_a.avatar_storage_path).is_file()
    assert cand_b.avatar_storage_path is None

    # Candidate A can fetch avatar-url and stream image bytes
    url_res = client.get("/api/candidate/avatar-url", headers={"Authorization": f"Bearer {tok_a}"})
    assert url_res.status_code == 200
    assert url_res.json()["data"]["avatarUrl"] == body["avatarUrl"]

    img_res = client.get("/api/candidate/avatar", headers={"Authorization": f"Bearer {tok_a}"})
    assert img_res.status_code == 200
    assert img_res.headers["content-type"] == "image/webp"
    assert img_res.headers["x-content-type-options"] == "nosniff"
    assert img_res.headers["referrer-policy"] == "no-referrer"
    assert img_res.content[:4] == b"RIFF"

    # Candidate B has no avatar and cannot delete or see Candidate A's
    assert client.get("/api/candidate/avatar-url", headers={"Authorization": f"Bearer {tok_b}"}).status_code == 404
    assert client.get("/api/candidate/avatar", headers={"Authorization": f"Bearer {tok_b}"}).status_code == 404
    assert client.delete("/api/candidate/avatar", headers={"Authorization": f"Bearer {tok_b}"}).status_code == 200
    db.refresh(cand_a)
    assert Path(cand_a.avatar_storage_path).is_file()

    # Query-param JWT rejected; HR rejected from candidate avatar endpoints
    assert client.get(f"/api/candidate/avatar?token={tok_a}").status_code == 401
    assert client.post(
        "/api/candidate/avatar",
        headers={"Authorization": f"Bearer {hr_tok}"},
        files={"file": ("photo.png", io.BytesIO(_img_bytes("PNG")), "image/png")},
    ).status_code == 403
    assert client.delete("/api/candidate/avatar", headers={"Authorization": f"Bearer {hr_tok}"}).status_code == 403


def test_candidate_avatar_rejects_invalid_oversized_malformed_and_animated(client: TestClient, db: Session):
    _, tok = _create_user(db, email="cand_bad_imgs@test.com")
    headers = {"Authorization": f"Bearer {tok}"}

    svg = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'
    gif = _img_bytes("GIF", (64, 64))
    anim = _animated_webp()
    png = _img_bytes("PNG", (200, 200))
    malformed = png[: len(png) // 2]

    for name, payload, mime in (
        ("x.svg", svg, "image/svg+xml"),
        ("x.gif", gif, "image/gif"),
        ("x.webp", anim, "image/webp"),
        ("broken.png", malformed, "image/png"),
        ("fake.jpg", b"plain text", "image/jpeg"),
    ):
        res = client.post(
            "/api/candidate/avatar",
            headers=headers,
            files={"file": (name, io.BytesIO(payload), mime)},
        )
        assert res.status_code == 400, f"Expected 400 for {name}, got {res.status_code}"

    oversized = b"\xff\xd8\xff" + b"0" * (5 * 1024 * 1024 + 1)
    res_big = client.post(
        "/api/candidate/avatar",
        headers=headers,
        files={"file": ("huge.jpg", io.BytesIO(oversized), "image/jpeg")},
    )
    assert res_big.status_code == 413


def test_candidate_avatar_replacement_idempotent_delete_and_rollback(
    client: TestClient, db: Session, monkeypatch
):
    db.query(StorageDeletionJob).delete()
    db.commit()

    cand, tok = _create_user(db, email="cand_replace_del@test.com")
    headers = {"Authorization": f"Bearer {tok}"}

    # 1. Initial upload
    r1 = client.post(
        "/api/candidate/avatar",
        headers=headers,
        files={"file": ("v1.png", io.BytesIO(_img_bytes("PNG", (100, 100))), "image/png")},
    )
    assert r1.status_code == 200
    db.refresh(cand)
    path_v1 = Path(cand.avatar_storage_path)
    assert path_v1.is_file()

    # 2. Replace via PUT -> old file deleted via StorageDeletionJob, active file kept
    r2 = client.put(
        "/api/candidate/avatar",
        headers=headers,
        files={"file": ("v2.jpg", io.BytesIO(_img_bytes("JPEG", (200, 200))), "image/jpeg")},
    )
    assert r2.status_code == 200
    db.refresh(cand)
    path_v2 = Path(cand.avatar_storage_path)
    assert path_v2 != path_v1
    assert path_v2.is_file()
    assert not path_v1.exists()
    jobs = db.query(StorageDeletionJob).all()
    assert len(jobs) == 1
    assert jobs[0].resource_type == "avatar"
    assert jobs[0].job_status == "completed"

    # 3. DB failure on replace restores old v2 file and removes orphaned v3 file
    orig_commit = db.commit

    def _fail_replace_commit():
        if any(
            isinstance(obj, StorageDeletionJob) and obj.job_status == "pending"
            for obj in list(db.new) + list(db.identity_map.values())
        ):
            raise RuntimeError("Simulated DB commit failure on replace")
        return orig_commit()

    monkeypatch.setattr(db, "commit", _fail_replace_commit)
    with pytest.raises(RuntimeError, match="Simulated DB commit failure"):
        client.post(
            "/api/candidate/avatar",
            headers=headers,
            files={"file": ("v3.png", io.BytesIO(_img_bytes("PNG", (120, 120))), "image/png")},
        )
    monkeypatch.setattr(db, "commit", orig_commit)

    db.refresh(cand)
    assert Path(cand.avatar_storage_path) == path_v2
    assert path_v2.is_file()
    # Only v2 remains on disk (v3 orphan was cleaned up and staged v2 was restored)
    user_files = list(path_v2.parent.iterdir())
    assert user_files == [path_v2]

    # 4. Delete & idempotent second delete
    d1 = client.delete("/api/candidate/avatar", headers=headers)
    assert d1.status_code == 200
    assert d1.json()["data"]["hasAvatar"] is False
    assert not path_v2.exists()

    d2 = client.delete("/api/candidate/avatar", headers=headers)
    assert d2.status_code == 200
    assert d2.json()["data"]["hasAvatar"] is False


def test_concurrent_replace_delete_and_account_deletion_race_safety(
    monkeypatch, tmp_path
):
    from fastapi.testclient import TestClient as RawTestClient
    from app.core.database import get_db
    from app.main import app

    db_file = tmp_path / "avatar_races.db"
    engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    SessionMaker = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    def _override_db():
        s = SessionMaker()
        try:
            yield s
        except Exception:
            s.rollback()
            raise
        finally:
            s.close()

    orig_override = app.dependency_overrides.get(get_db)
    app.dependency_overrides[get_db] = _override_db
    try:
        setup_s = SessionMaker()
        c1, tok1 = _create_user(setup_s, email="race_replace_del@test.com")
        c2, tok2 = _create_user(setup_s, email="race_acct_del@test.com")
        c1_id, c2_id = c1.id, c2.id
        setup_s.close()

        race_client = RawTestClient(app)

        # Scenario A: Upload v1 -> Replace with v2 -> Delete; active metadata & files stay consistent
        assert race_client.post(
            "/api/candidate/avatar",
            headers={"Authorization": f"Bearer {tok1}"},
            files={"file": ("v1.png", io.BytesIO(_img_bytes("PNG")), "image/png")},
        ).status_code == 200

        # Simulate concurrent replacement committing before a subsequent delete runs
        assert race_client.post(
            "/api/candidate/avatar",
            headers={"Authorization": f"Bearer {tok1}"},
            files={"file": ("v2.png", io.BytesIO(_img_bytes("PNG")), "image/png")},
        ).status_code == 200
        chk_s = SessionMaker()
        u1 = chk_s.query(User).filter(User.id == c1_id).first()
        active_p = Path(u1.avatar_storage_path)
        assert active_p.is_file()
        chk_s.close()

        assert race_client.delete(
            "/api/candidate/avatar",
            headers={"Authorization": f"Bearer {tok1}"},
        ).status_code == 200
        assert not active_p.exists()

        # Scenario B: Account deletion commits BEFORE avatar upload lock acquisition -> upload rejects & cleans up orphan
        orig_lock_active = ConsentService.lock_active_user_for_persistence

        def _delete_account_before_lock(db_arg, uid_arg):
            if uid_arg == c2_id:
                assert race_client.delete(
                    "/api/candidate/delete-account",
                    headers={"Authorization": f"Bearer {tok2}"},
                ).status_code == 200
            return orig_lock_active(db_arg, uid_arg)

        monkeypatch.setattr(ConsentService, "lock_active_user_for_persistence", _delete_account_before_lock)
        race_res = race_client.post(
            "/api/candidate/avatar",
            headers={"Authorization": f"Bearer {tok2}"},
            files={"file": ("race.png", io.BytesIO(_img_bytes("PNG")), "image/png")},
        )
        assert race_res.status_code == 401
        avatars_c2_dir = tmp_path / "avatars" / str(c2_id)
        if avatars_c2_dir.exists():
            assert list(avatars_c2_dir.iterdir()) == []
    finally:
        if orig_override is not None:
            app.dependency_overrides[get_db] = orig_override
        else:
            app.dependency_overrides.pop(get_db, None)
        engine.dispose()


# ── 8–14: HR Access, Tenant Isolation, Admin, Cache Safety, Batch Signing & N+1 ─


def test_hr_candidate_avatar_access_scoping_rbac_and_admin_conventions(
    client: TestClient, db: Session, monkeypatch
):
    org_a = Organization(name="OrgA", slug=f"orga-{uuid.uuid4().hex[:6]}")
    org_b = Organization(name="OrgB", slug=f"orgb-{uuid.uuid4().hex[:6]}")
    db.add_all([org_a, org_b])
    db.commit()

    _, hr_a_tok = _create_org_member(db, org=org_a, email="hr_a_av@test.com", org_role="recruiter")
    _, hr_b_tok = _create_org_member(db, org=org_b, email="hr_b_av@test.com", org_role="recruiter")
    _, hm_a_tok = _create_org_member(db, org=org_a, email="hm_a_av@test.com", org_role="hiring_manager")
    _, admin_tok = _create_user(db, email="sysadmin_av@test.com", role="admin")

    applicant_a, app_a_tok = _create_user(db, email="cand_app_a@test.com", name="Applicant A")
    non_applicant, _ = _create_user(db, email="cand_nonapp@test.com", name="Non Applicant")

    # Upload avatars for both candidates (local storage fallback)
    assert client.post(
        "/api/candidate/avatar",
        headers={"Authorization": f"Bearer {app_a_tok}"},
        files={"file": ("a.png", io.BytesIO(_img_bytes("PNG")), "image/png")},
    ).status_code == 200
    non_app_tok = create_access_token(user_id=non_applicant.id, role="candidate", email=non_applicant.email)
    assert client.post(
        "/api/candidate/avatar",
        headers={"Authorization": f"Bearer {non_app_tok}"},
        files={"file": ("b.png", io.BytesIO(_img_bytes("PNG")), "image/png")},
    ).status_code == 200

    _create_org_job_and_application(db, org=org_a, candidate=applicant_a, title="OrgA Engineer")

    # 8. HR with view_candidates accesses OrgA applicant avatar via list, url endpoint, and stream
    list_res = client.get("/api/recruiter/candidates", headers={"Authorization": f"Bearer {hr_a_tok}"})
    assert list_res.status_code == 200
    cards = list_res.json()["data"]
    assert len(cards) == 1
    assert cards[0]["hasAvatar"] is True
    assert cards[0]["avatarUrl"].startswith(f"/api/recruiter/candidates/{applicant_a.id}/avatar?v=")

    hr_url = client.get(
        f"/api/recruiter/candidates/{applicant_a.id}/avatar-url",
        headers={"Authorization": f"Bearer {hr_a_tok}"},
    )
    assert hr_url.status_code == 200
    assert hr_url.json()["data"]["avatarUrl"] == cards[0]["avatarUrl"]

    hr_img = client.get(
        f"/api/recruiter/candidates/{applicant_a.id}/avatar",
        headers={"Authorization": f"Bearer {hr_a_tok}"},
    )
    assert hr_img.status_code == 200
    assert hr_img.headers["content-type"] == "image/webp"

    # 10. HR in OrgA denied 403 for non-applicant candidate (even though candidate has an avatar!)
    assert client.get(
        f"/api/recruiter/candidates/{non_applicant.id}/avatar-url",
        headers={"Authorization": f"Bearer {hr_a_tok}"},
    ).status_code == 403
    assert client.get(
        f"/api/recruiter/candidates/{non_applicant.id}/avatar",
        headers={"Authorization": f"Bearer {hr_a_tok}"},
    ).status_code == 403

    # 11. HR in OrgB denied 403 for OrgA's applicant
    assert client.get(
        f"/api/recruiter/candidates/{applicant_a.id}/avatar-url",
        headers={"Authorization": f"Bearer {hr_b_tok}"},
    ).status_code == 403
    assert client.get(
        f"/api/recruiter/candidates/{applicant_a.id}/avatar",
        headers={"Authorization": f"Bearer {hr_b_tok}"},
    ).status_code == 403

    # 9. HR without `view_candidates` permission is denied 403
    orig_hm_perms = ORG_ROLE_PERMISSIONS["hiring_manager"]
    monkeypatch.setitem(ORG_ROLE_PERMISSIONS, "hiring_manager", orig_hm_perms - {"view_candidates"})
    assert client.get("/api/recruiter/candidates", headers={"Authorization": f"Bearer {hm_a_tok}"}).status_code == 403
    assert client.get(
        f"/api/recruiter/candidates/{applicant_a.id}/avatar-url",
        headers={"Authorization": f"Bearer {hm_a_tok}"},
    ).status_code == 403
    assert client.get(
        f"/api/recruiter/candidates/{applicant_a.id}/avatar",
        headers={"Authorization": f"Bearer {hm_a_tok}"},
    ).status_code == 403

    # 12. Platform admin follows existing org header validation & bypass conventions
    assert client.get(
        f"/api/recruiter/candidates/{applicant_a.id}/avatar",
        headers={"Authorization": f"Bearer {admin_tok}", "X-Organization-Id": "not-a-uuid"},
    ).status_code == 400
    assert client.get(
        f"/api/recruiter/candidates/{applicant_a.id}/avatar",
        headers={"Authorization": f"Bearer {admin_tok}", "X-Organization-Id": str(uuid.uuid4())},
    ).status_code == 404
    assert client.get(
        f"/api/recruiter/candidates/{applicant_a.id}/avatar",
        headers={"Authorization": f"Bearer {admin_tok}", "X-Organization-Id": str(org_a.id)},
    ).status_code == 200
    assert client.get(
        "/api/recruiter/candidates",
        headers={"Authorization": f"Bearer {admin_tok}", "X-Organization-Id": str(org_a.id)},
    ).status_code == 200


def test_batch_signing_deduplication_cache_isolation_and_eager_loading(
    client: TestClient, db: Session, monkeypatch, caplog
):
    _configure_supabase(monkeypatch, bucket="avatars")

    org = Organization(name="BatchOrg", slug=f"batch-{uuid.uuid4().hex[:6]}")
    db.add(org)
    db.commit()
    _, hr_tok = _create_org_member(db, org=org, email="hr_batch@test.com", org_role="recruiter")

    skill = Skill(name="FastAPI", normalized_name="fastapi")
    db.add(skill)
    db.flush()

    c1, _ = _create_user(db, email="batch_c1@test.com", name="Batch C1")
    c2, _ = _create_user(db, email="batch_c2@test.com", name="Batch C2")
    c3, _ = _create_user(db, email="batch_c3@test.com", name="Batch C3 No Avatar")

    for c in (c1, c2):
        prof = CandidateProfile(user_id=c.id, college="NIT", degree="B.Tech", summary="Backend dev")
        db.add(prof)
        db.flush()
        db.add(CandidateSkill(candidate_id=prof.id, skill_id=skill.id))

    p1 = f"avatars/{c1.id}/one.webp"
    p2 = f"avatars/{c2.id}/two.webp"
    c1.avatar_storage_provider = "supabase"
    c1.avatar_storage_bucket = "avatars"
    c1.avatar_storage_path = p1
    c1.avatar_updated_at = datetime.now(timezone.utc)
    c2.avatar_storage_provider = "supabase"
    c2.avatar_storage_bucket = "avatars"
    c2.avatar_storage_path = p2
    c2.avatar_updated_at = datetime.now(timezone.utc)
    db.commit()

    # C1 applies to TWO jobs in the same org (tests deduplication in batch signing)
    _create_org_job_and_application(db, org=org, candidate=c1, title="Role 1")
    _create_org_job_and_application(db, org=org, candidate=c1, title="Role 2")
    _create_org_job_and_application(db, org=org, candidate=c2, title="Role 3")
    _create_org_job_and_application(db, org=org, candidate=c3, title="Role 4")

    calls: list[dict] = []

    def _handler(method: str, url: str, json=None, content=None, headers=None):
        if method == "POST" and url == "https://example.supabase.co/storage/v1/object/sign/avatars":
            return httpx.Response(
                200,
                json=[
                    {
                        "error": None,
                        "path": path_key,
                        "signedURL": f"/object/sign/avatars/{path_key}?token=secret_signed_jwt_{idx}",
                    }
                    for idx, path_key in enumerate(json["paths"])
                ],
            )
        return httpx.Response(404)

    monkeypatch.setattr(httpx, "Client", lambda *a, **kw: _StubSyncClient(_handler, calls))

    # Count SQL statements executed during GET /api/recruiter/candidates (eager loading check)
    sql_count = 0
    bind = db.get_bind()

    def _count_sql(conn, cursor, statement, parameters, context, executemany):
        nonlocal sql_count
        if statement.lstrip().upper().startswith("SELECT"):
            sql_count += 1

    event.listen(bind, "before_cursor_execute", _count_sql)
    try:
        res = client.get("/api/recruiter/candidates", headers={"Authorization": f"Bearer {hr_tok}"})
    finally:
        event.remove(bind, "before_cursor_execute", _count_sql)

    assert res.status_code == 200
    assert res.headers.get("cache-control") == "private, no-store"
    assert res.headers.get("referrer-policy") == "no-referrer"

    # Exactly ONE batch sign request, deduplicated to 2 unique keys (even though c1 applied twice!)
    batch_calls = [c for c in calls if c["url"].endswith("/object/sign/avatars")]
    assert len(batch_calls) == 1
    assert sorted(batch_calls[0]["json"]["paths"]) == sorted([f"{c1.id}/one.webp", f"{c2.id}/two.webp"])

    cards = res.json()["data"]
    assert len(cards) == 4
    by_email = [card for card in cards if card["email"] == "batch_c1@test.com"]
    assert len(by_email) == 2
    assert all(
        card["avatarUrl"].startswith(f"https://example.supabase.co/storage/v1/object/sign/avatars/{c1.id}/one.webp?token=")
        for card in by_email
    )
    c3_card = next(card for card in cards if card["email"] == "batch_c3@test.com")
    assert c3_card["hasAvatar"] is False
    assert c3_card["avatarUrl"] is None

    # Eager loading keeps SELECT query count bounded & constant (auth/membership + jobs + eager apps + selectins)
    assert sql_count <= 10

    # Signed URLs never persisted in User.avatar_url, logged, or placed in recruiter dashboard cache
    db.refresh(c1)
    db.refresh(c2)
    assert c1.avatar_url is None
    assert c2.avatar_url is None
    assert "secret_signed_jwt" not in caplog.text

    dash_res = client.get("/api/recruiter/dashboard", headers={"Authorization": f"Bearer {hr_tok}"})
    assert dash_res.status_code == 200
    cached_dash = asyncio.run(
        cache_service.get(cache_service.make_key("dashboard", "stats", "org", str(org.id)))
    )
    assert cached_dash is not None
    assert "secret_signed_jwt" not in json.dumps(cached_dash)
    assert "object/sign" not in json.dumps(cached_dash)

    # Batch signing outage degrades gracefully (candidate list still returns 200 with avatarUrl=None)
    calls.clear()

    def _failing_sign(method: str, url: str, **kwargs):
        raise httpx.ReadTimeout("Supabase sign timeout")

    monkeypatch.setattr(httpx, "Client", lambda *a, **kw: _StubSyncClient(_failing_sign, calls))
    degraded = client.get("/api/recruiter/candidates", headers={"Authorization": f"Bearer {hr_tok}"})
    assert degraded.status_code == 200
    degraded_c1 = next(c for c in degraded.json()["data"] if c["email"] == "batch_c1@test.com")
    assert degraded_c1["hasAvatar"] is True
    assert degraded_c1["avatarUrl"] is None

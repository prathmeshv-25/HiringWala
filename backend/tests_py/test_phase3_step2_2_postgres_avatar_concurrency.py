"""
Phase 3, Step 2.2.2 — Hardened Live PostgreSQL Avatar Concurrency & Deletion-Worker Tests.

PostgreSQL concurrency tests use `HIRINGWALA_TEST_POSTGRES_URL` via
`require_safe_test_postgres_url(...)`, independent PostgreSQL sessions/connections,
per-thread `TestClient(app)` instances, and explicit pre-lock/pre-commit
synchronization to prove:
- Transaction 1 holds `SELECT ... FROM users WHERE id = :id FOR UPDATE`.
- Transaction 2 actually entered its PostgreSQL lock attempt while Transaction 1 held the lock.
- Transaction 2 remained blocked inside PostgreSQL until Transaction 1 committed.
- Transaction 2 observed Transaction 1's committed state after unblocking.

Covered PostgreSQL scenarios:
1. Avatar upload vs avatar upload (concurrent replacements).
2. Avatar upload vs avatar deletion (both transaction orders).
3. Avatar upload vs candidate account deletion (both transaction orders).
4. Deletion worker vs concurrent avatar upload (both orders, local & mocked Supabase).

Worker safety & recovery tests (always executed):
- Staged `.deleting_*` filename reconstruction protects active `User.avatar_storage_path`.
- Active-reference conflicts use bounded retry/backoff (`ActiveAvatarReferenceError`) instead
  of critical path-traversal exhaustion, complete once cleared, stay blocked if still active,
  and still allow subsequent replacement/account deletion to schedule cleanup.
- Strict directory containment against `resumes/` and `organization-logos/`.
"""

from __future__ import annotations

import io
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from fastapi import Request
from fastapi.testclient import TestClient
import httpx
from PIL import Image
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from app.core.database import Base, get_db
from app.core.rate_limit import reset_rate_limits
from app.core.redis import redis_manager
from app.core.security import create_access_token, hash_password
from app.db.models.organization import Organization
from app.db.models.storage_deletion_job import StorageDeletionJob
from app.db.models.user import User
from app.main import app
from app.services.consent import ConsentService
from app.services.storage import deletion_worker, storage_service
from tests_py.pg_test_utils import require_safe_test_postgres_url


def _img_bytes(color: tuple[int, int, int] = (40, 120, 210), size: tuple[int, int] = (140, 140)) -> bytes:
    img = Image.new("RGB", size, color)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _create_pg_candidate(PgSession, email_prefix: str) -> tuple[uuid.UUID, str]:
    sess = PgSession()
    try:
        u = User(
            email=f"{email_prefix}_{uuid.uuid4().hex[:8]}@test.com",
            full_name="PG Concurrency Candidate",
            role="candidate",
            password_hash=hash_password("StrongPass@2026!"),
            is_verified=True,
            is_active=True,
        )
        sess.add(u)
        sess.commit()
        sess.refresh(u)
        tok = create_access_token(user_id=u.id, role=u.role, email=u.email)
        return u.id, tok
    finally:
        sess.close()


def _cleanup_pg_user(PgSession, user_id: uuid.UUID) -> None:
    sess = PgSession()
    try:
        sess.execute(
            text("DELETE FROM storage_deletion_jobs WHERE storage_path LIKE :pat"),
            {"pat": f"%{user_id}%"},
        )
        sess.execute(
            text("DELETE FROM audit_logs WHERE entity_id = :eid OR user_id = :uid"),
            {"eid": str(user_id), "uid": user_id},
        )
        sess.execute(text("DELETE FROM users WHERE id = :id"), {"id": user_id})
        sess.commit()
    finally:
        sess.close()


@contextmanager
def _hold_pg_row_lock_until_waiter_blocks(
    PgSession,
    *,
    holder_thread_name: str,
    waiter_thread_name: str,
    monkeypatch,
    lock_via_candidate_row: bool = False,
):
    """Forces Transaction 1 (`holder_thread_name`) to hold an uncommitted PostgreSQL
    `FOR UPDATE` lock until Transaction 2 (`waiter_thread_name`) has entered its own
    PostgreSQL `FOR UPDATE` call and is proven blocked until Transaction 1 commits.
    """
    orig_active_lock = ConsentService.lock_active_user_for_persistence
    orig_cand_lock = ConsentService.lock_candidate_row

    holder_locked = threading.Event()
    waiter_entering_lock = threading.Event()
    waiter_acquired = threading.Event()
    holder_committing = threading.Event()
    holder_committed = threading.Event()
    lock_observations: dict[str, object] = {
        "waiter_blocked_while_holder_uncommitted": False,
        "waiter_acquired_after_holder_commit": False,
    }

    orig_session_commit = Session.commit

    def _tag_for(sess_obj) -> str:
        role = getattr(sess_obj, "info", {}).get("pg_lock_role") if sess_obj is not None else None
        return str(role or threading.current_thread().name)

    def _observe_waiter_after_holder_commit() -> bool:
        return holder_committing.is_set() and holder_committed.wait(timeout=2.0)

    def _tracked_commit(self_sess):
        is_holder_commit = (
            _tag_for(self_sess) == holder_thread_name
            and holder_locked.is_set()
            and waiter_entering_lock.is_set()
        )
        if is_holder_commit:
            holder_committing.set()
        res = orig_session_commit(self_sess)
        if is_holder_commit:
            holder_committed.set()
        return res

    def _sync_active_lock(db_arg, uid_arg):
        tag = _tag_for(db_arg)
        if tag == holder_thread_name:
            row = orig_active_lock(db_arg, uid_arg)
            holder_locked.set()
            assert waiter_entering_lock.wait(timeout=10), "Waiter never attempted lock"
            # Yield briefly so waiter enters PostgreSQL C-level row lock wait; if PostgreSQL did not
            # block on FOR UPDATE, waiter would acquire immediately and flip waiter_acquired.
            time.sleep(0.1)
            lock_observations["waiter_blocked_while_holder_uncommitted"] = not waiter_acquired.is_set()
            assert not waiter_acquired.is_set(), "Waiter acquired lock before holder committed!"
            return row
        if tag == waiter_thread_name:
            assert holder_locked.wait(timeout=10), "Holder never acquired lock"
            waiter_entering_lock.set()
            row = orig_active_lock(db_arg, uid_arg)
            waiter_acquired.set()
            lock_observations["waiter_acquired_after_holder_commit"] = _observe_waiter_after_holder_commit()
            return row
        return orig_active_lock(db_arg, uid_arg)

    def _sync_cand_lock(cls_or_db, db_arg=None, uid_arg=None):
        target_db = db_arg if uid_arg is not None else cls_or_db
        target_uid = uid_arg if uid_arg is not None else db_arg
        tag = _tag_for(target_db)
        if tag == holder_thread_name:
            row = orig_cand_lock(target_db, target_uid)
            holder_locked.set()
            assert waiter_entering_lock.wait(timeout=10), "Waiter never attempted lock"
            time.sleep(0.1)
            lock_observations["waiter_blocked_while_holder_uncommitted"] = not waiter_acquired.is_set()
            assert not waiter_acquired.is_set(), "Waiter acquired lock before holder committed!"
            return row
        if tag == waiter_thread_name:
            assert holder_locked.wait(timeout=10), "Holder never acquired lock"
            waiter_entering_lock.set()
            row = orig_cand_lock(target_db, target_uid)
            waiter_acquired.set()
            lock_observations["waiter_acquired_after_holder_commit"] = _observe_waiter_after_holder_commit()
            return row
        return orig_cand_lock(target_db, target_uid)

    monkeypatch.setattr(Session, "commit", _tracked_commit)
    if lock_via_candidate_row:
        monkeypatch.setattr(ConsentService, "lock_candidate_row", classmethod(_sync_cand_lock))
    else:
        monkeypatch.setattr(ConsentService, "lock_active_user_for_persistence", _sync_active_lock)

    try:
        yield lock_observations
    finally:
        monkeypatch.setattr(Session, "commit", orig_session_commit)
        monkeypatch.setattr(ConsentService, "lock_active_user_for_persistence", orig_active_lock)
        monkeypatch.setattr(ConsentService, "lock_candidate_row", orig_cand_lock)


@pytest.fixture
def pg_test_env(monkeypatch, tmp_path):
    """Configures an isolated temporary storage directory and live PostgreSQL sessionmaker."""
    pg_url = require_safe_test_postgres_url(
        "Set HIRINGWALA_TEST_POSTGRES_URL to execute live PostgreSQL avatar concurrency verification."
    )
    reset_rate_limits()
    monkeypatch.setattr(storage_service.settings, "storage_dir", str(tmp_path))
    monkeypatch.setattr(deletion_worker.settings, "storage_dir", str(tmp_path))
    monkeypatch.setattr(storage_service.settings, "app_env", "testing")
    monkeypatch.setattr(storage_service.settings, "supabase_url", None)
    monkeypatch.setattr(storage_service.settings, "supabase_service_role_key", None)
    monkeypatch.setattr(storage_service.settings, "supabase_key", None)
    monkeypatch.setattr(storage_service.settings, "supabase_anon_key", None)

    pg_engine = create_engine(pg_url, pool_pre_ping=True)
    with pg_engine.begin() as conn:
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
    Base.metadata.create_all(bind=pg_engine)
    PgSession = sessionmaker(autocommit=False, autoflush=False, bind=pg_engine)

    # Keep conftest's MockRedisClient active across concurrent TestClient lifespans so closing one
    # TestClient never tears down Redis and races cross-loop aioredis connections in sibling threads.
    async def _keep_mock_redis_connect(force: bool = False):
        return redis_manager.get_client()

    async def _keep_mock_redis_close():
        return None

    monkeypatch.setattr(redis_manager, "connect", _keep_mock_redis_connect)
    monkeypatch.setattr(redis_manager, "close", _keep_mock_redis_close)

    def _override_get_db(request: Request):
        s = PgSession()
        role_tag = request.headers.get("X-Pg-Test-Role")
        if role_tag:
            s.info["pg_lock_role"] = role_tag
        try:
            yield s
        except Exception:
            s.rollback()
            raise
        finally:
            s.close()

    orig_override = app.dependency_overrides.get(get_db)
    app.dependency_overrides[get_db] = _override_get_db
    try:
        yield pg_engine, PgSession, tmp_path
    finally:
        if orig_override is not None:
            app.dependency_overrides[get_db] = orig_override
        else:
            app.dependency_overrides.pop(get_db, None)
        pg_engine.dispose()
        reset_rate_limits()


# ── Step 2/4: Real PostgreSQL FOR UPDATE concurrency scenarios ────────────────


def test_pg_avatar_upload_vs_avatar_upload_concurrent_serialization(pg_test_env, monkeypatch):
    """Two concurrent avatar uploads use per-thread TestClients and serialize on PostgreSQL FOR UPDATE."""
    _, PgSession, tmp_path = pg_test_env
    cand_id, tok = _create_pg_candidate(PgSession, "pg_up_up")
    headers = {"Authorization": f"Bearer {tok}"}

    try:
        with TestClient(app, base_url="https://testserver", raise_server_exceptions=True) as seed_client:
            r0 = seed_client.post(
                "/api/candidate/avatar",
                headers=headers,
                files={"file": ("v0.png", io.BytesIO(_img_bytes((10, 10, 10))), "image/png")},
            )
            assert r0.status_code == 200
        s0 = PgSession()
        v0_path = Path(s0.query(User).filter(User.id == cand_id).first().avatar_storage_path)
        s0.close()
        assert v0_path.is_file()

        with _hold_pg_row_lock_until_waiter_blocks(
            PgSession,
            holder_thread_name="upload-1",
            waiter_thread_name="upload-2",
            monkeypatch=monkeypatch,
        ) as obs:
            results: dict[str, int] = {}
            errors: list[Exception] = []

            def _worker(name: str, color: tuple[int, int, int]):
                try:
                    with TestClient(app, base_url="https://testserver", raise_server_exceptions=True) as t_client:
                        res = t_client.post(
                            "/api/candidate/avatar",
                            headers={**headers, "X-Pg-Test-Role": name},
                            files={"file": (f"{name}.png", io.BytesIO(_img_bytes(color)), "image/png")},
                        )
                        results[name] = res.status_code
                except Exception as exc:
                    errors.append(exc)

            t1 = threading.Thread(target=_worker, args=("upload-1", (220, 30, 30)), name="upload-1")
            t2 = threading.Thread(target=_worker, args=("upload-2", (30, 220, 60)), name="upload-2")
            t1.start()
            t2.start()
            t1.join(timeout=15)
            t2.join(timeout=15)

            assert not errors
            assert results == {"upload-1": 200, "upload-2": 200}
            assert obs["waiter_blocked_while_holder_uncommitted"] is True
            assert obs["waiter_acquired_after_holder_commit"] is True

        chk = PgSession()
        try:
            user_row = chk.query(User).filter(User.id == cand_id).first()
            assert user_row is not None and user_row.avatar_url is None
            final_path = Path(user_row.avatar_storage_path)
            assert final_path.is_file()
            assert final_path != v0_path and not v0_path.exists()
            assert list((tmp_path / "avatars" / str(cand_id)).iterdir()) == [final_path]
            jobs = chk.query(StorageDeletionJob).filter(StorageDeletionJob.storage_path.like(f"%{cand_id}%")).all()
            assert len(jobs) == 2 and all(j.job_status == "completed" for j in jobs)
        finally:
            chk.close()
    finally:
        _cleanup_pg_user(PgSession, cand_id)


def test_pg_avatar_upload_vs_avatar_delete_concurrent_both_orders(pg_test_env, monkeypatch):
    """Concurrent upload vs deletion serialize on PostgreSQL FOR UPDATE in both orders."""
    _, PgSession, tmp_path = pg_test_env
    cand_a, tok_a = _create_pg_candidate(PgSession, "pg_up_del_a")
    cand_b, tok_b = _create_pg_candidate(PgSession, "pg_up_del_b")

    try:
        # Order A: Upload acquires FOR UPDATE first -> Delete blocks until commit -> Delete clears avatar
        with _hold_pg_row_lock_until_waiter_blocks(
            PgSession,
            holder_thread_name="a-upload",
            waiter_thread_name="a-delete",
            monkeypatch=monkeypatch,
        ) as obs_a:
            res_a: dict[str, int] = {}
            errs_a: list[Exception] = []

            def _a_up():
                try:
                    with TestClient(app, base_url="https://testserver", raise_server_exceptions=True) as c:
                        res_a["up"] = c.post(
                            "/api/candidate/avatar",
                            headers={"Authorization": f"Bearer {tok_a}", "X-Pg-Test-Role": "a-upload"},
                            files={"file": ("a.png", io.BytesIO(_img_bytes((180, 90, 10))), "image/png")},
                        ).status_code
                except Exception as exc:
                    errs_a.append(exc)

            def _a_del():
                try:
                    with TestClient(app, base_url="https://testserver", raise_server_exceptions=True) as c:
                        res_a["del"] = c.delete(
                            "/api/candidate/avatar",
                            headers={"Authorization": f"Bearer {tok_a}", "X-Pg-Test-Role": "a-delete"},
                        ).status_code
                except Exception as exc:
                    errs_a.append(exc)

            ta1 = threading.Thread(target=_a_up, name="a-upload")
            ta2 = threading.Thread(target=_a_del, name="a-delete")
            ta1.start()
            ta2.start()
            ta1.join(timeout=15)
            ta2.join(timeout=15)

            assert not errs_a and res_a == {"up": 200, "del": 200}
            assert obs_a["waiter_blocked_while_holder_uncommitted"] is True
            assert obs_a["waiter_acquired_after_holder_commit"] is True

        chk_a = PgSession()
        try:
            assert chk_a.query(User).filter(User.id == cand_a).first().avatar_storage_path is None
            dir_a = tmp_path / "avatars" / str(cand_a)
            if dir_a.exists():
                assert list(dir_a.iterdir()) == []
        finally:
            chk_a.close()

        # Order B: Delete acquires FOR UPDATE first -> Upload blocks until commit -> Upload saves active avatar
        with TestClient(app, base_url="https://testserver", raise_server_exceptions=True) as seed_b:
            assert seed_b.post(
                "/api/candidate/avatar",
                headers={"Authorization": f"Bearer {tok_b}"},
                files={"file": ("seed.png", io.BytesIO(_img_bytes((10, 50, 90))), "image/png")},
            ).status_code == 200
        sb0 = PgSession()
        seed_b_path = Path(sb0.query(User).filter(User.id == cand_b).first().avatar_storage_path)
        sb0.close()

        with _hold_pg_row_lock_until_waiter_blocks(
            PgSession,
            holder_thread_name="b-delete",
            waiter_thread_name="b-upload",
            monkeypatch=monkeypatch,
        ) as obs_b:
            res_b: dict[str, int] = {}
            errs_b: list[Exception] = []

            def _b_del():
                try:
                    with TestClient(app, base_url="https://testserver", raise_server_exceptions=True) as c:
                        res_b["del"] = c.delete(
                            "/api/candidate/avatar",
                            headers={"Authorization": f"Bearer {tok_b}", "X-Pg-Test-Role": "b-delete"},
                        ).status_code
                except Exception as exc:
                    errs_b.append(exc)

            def _b_up():
                try:
                    with TestClient(app, base_url="https://testserver", raise_server_exceptions=True) as c:
                        res_b["up"] = c.post(
                            "/api/candidate/avatar",
                            headers={"Authorization": f"Bearer {tok_b}", "X-Pg-Test-Role": "b-upload"},
                            files={"file": ("b_new.png", io.BytesIO(_img_bytes((90, 200, 90))), "image/png")},
                        ).status_code
                except Exception as exc:
                    errs_b.append(exc)

            tb1 = threading.Thread(target=_b_del, name="b-delete")
            tb2 = threading.Thread(target=_b_up, name="b-upload")
            tb1.start()
            tb2.start()
            tb1.join(timeout=15)
            tb2.join(timeout=15)

            assert not errs_b and res_b == {"del": 200, "up": 200}
            assert obs_b["waiter_blocked_while_holder_uncommitted"] is True
            assert obs_b["waiter_acquired_after_holder_commit"] is True

        chk_b = PgSession()
        try:
            ub = chk_b.query(User).filter(User.id == cand_b).first()
            final_b = Path(ub.avatar_storage_path)
            assert final_b.is_file() and final_b != seed_b_path and not seed_b_path.exists()
            assert list((tmp_path / "avatars" / str(cand_b)).iterdir()) == [final_b]
        finally:
            chk_b.close()
    finally:
        _cleanup_pg_user(PgSession, cand_a)
        _cleanup_pg_user(PgSession, cand_b)


def test_pg_avatar_upload_vs_account_deletion_concurrent_both_orders(pg_test_env, monkeypatch):
    """Concurrent avatar upload vs account deletion serialize on PostgreSQL FOR UPDATE in both orders."""
    _, PgSession, tmp_path = pg_test_env
    cand_a, tok_a = _create_pg_candidate(PgSession, "pg_up_acct_a")
    cand_b, tok_b = _create_pg_candidate(PgSession, "pg_up_acct_b")

    try:
        # Order A: Upload locks FOR UPDATE first -> Account deletion blocks until commit, then deletes everything
        with _hold_pg_row_lock_until_waiter_blocks(
            PgSession,
            holder_thread_name="a-upload",
            waiter_thread_name="a-acct-del",
            monkeypatch=monkeypatch,
            lock_via_candidate_row=True,
        ) as obs_a:
            res_a: dict[str, int] = {}
            errs_a: list[Exception] = []

            def _a_up():
                try:
                    with TestClient(app, base_url="https://testserver", raise_server_exceptions=True) as c:
                        res_a["up"] = c.post(
                            "/api/candidate/avatar",
                            headers={"Authorization": f"Bearer {tok_a}", "X-Pg-Test-Role": "a-upload"},
                            files={"file": ("race_a.png", io.BytesIO(_img_bytes()), "image/png")},
                        ).status_code
                except Exception as exc:
                    errs_a.append(exc)

            def _a_acct():
                try:
                    with TestClient(app, base_url="https://testserver", raise_server_exceptions=True) as c:
                        res_a["acct_del"] = c.delete(
                            "/api/candidate/delete-account",
                            headers={"Authorization": f"Bearer {tok_a}", "X-Pg-Test-Role": "a-acct-del"},
                        ).status_code
                except Exception as exc:
                    errs_a.append(exc)

            ta1 = threading.Thread(target=_a_up, name="a-upload")
            ta2 = threading.Thread(target=_a_acct, name="a-acct-del")
            ta1.start()
            ta2.start()
            ta1.join(timeout=15)
            ta2.join(timeout=15)

            assert not errs_a and res_a == {"up": 200, "acct_del": 200}
            assert obs_a["waiter_blocked_while_holder_uncommitted"] is True
            assert obs_a["waiter_acquired_after_holder_commit"] is True

        chk_a = PgSession()
        try:
            assert chk_a.query(User).filter(User.id == cand_a).first() is None
            dir_a = tmp_path / "avatars" / str(cand_a)
            if dir_a.exists():
                assert list(dir_a.iterdir()) == []
        finally:
            chk_a.close()

        # Order B: Account deletion locks FOR UPDATE first -> Blocked upload fails 401 and cleans orphan
        with TestClient(app, base_url="https://testserver", raise_server_exceptions=True) as seed_b:
            assert seed_b.post(
                "/api/candidate/avatar",
                headers={"Authorization": f"Bearer {tok_b}"},
                files={"file": ("v0_b.png", io.BytesIO(_img_bytes()), "image/png")},
            ).status_code == 200

        with _hold_pg_row_lock_until_waiter_blocks(
            PgSession,
            holder_thread_name="b-acct-del",
            waiter_thread_name="b-upload",
            monkeypatch=monkeypatch,
            lock_via_candidate_row=True,
        ) as obs_b:
            res_b: dict[str, int] = {}
            errs_b: list[Exception] = []

            def _b_acct():
                try:
                    with TestClient(app, base_url="https://testserver", raise_server_exceptions=True) as c:
                        res_b["acct_del"] = c.delete(
                            "/api/candidate/delete-account",
                            headers={"Authorization": f"Bearer {tok_b}", "X-Pg-Test-Role": "b-acct-del"},
                        ).status_code
                except Exception as exc:
                    errs_b.append(exc)

            def _b_up():
                try:
                    with TestClient(app, base_url="https://testserver", raise_server_exceptions=True) as c:
                        res_b["up"] = c.post(
                            "/api/candidate/avatar",
                            headers={"Authorization": f"Bearer {tok_b}", "X-Pg-Test-Role": "b-upload"},
                            files={"file": ("orphan_b.png", io.BytesIO(_img_bytes((250, 0, 250))), "image/png")},
                        ).status_code
                except Exception as exc:
                    errs_b.append(exc)

            tb1 = threading.Thread(target=_b_acct, name="b-acct-del")
            tb2 = threading.Thread(target=_b_up, name="b-upload")
            tb1.start()
            tb2.start()
            tb1.join(timeout=15)
            tb2.join(timeout=15)

            assert not errs_b and res_b == {"acct_del": 200, "up": 401}
            assert obs_b["waiter_blocked_while_holder_uncommitted"] is True
            assert obs_b["waiter_acquired_after_holder_commit"] is True

        chk_b = PgSession()
        try:
            assert chk_b.query(User).filter(User.id == cand_b).first() is None
            dir_b = tmp_path / "avatars" / str(cand_b)
            if dir_b.exists():
                assert list(dir_b.iterdir()) == []
        finally:
            chk_b.close()
    finally:
        _cleanup_pg_user(PgSession, cand_a)
        _cleanup_pg_user(PgSession, cand_b)


def test_pg_deletion_worker_vs_concurrent_avatar_upload(pg_test_env, monkeypatch):
    """Proves deletion_worker.claim_and_process_jobs() synchronizes with concurrent uploads on PostgreSQL
    FOR UPDATE for both local storage and mocked Supabase remote objects.
    """
    _, PgSession, tmp_path = pg_test_env
    cand_local, tok_local = _create_pg_candidate(PgSession, "pg_worker_local")
    cand_sb, tok_sb = _create_pg_candidate(PgSession, "pg_worker_sb")

    try:
        # Part 1: Local storage — Worker locks User row while deleting old staged avatar -> concurrent upload blocks until worker commits
        user_dir = tmp_path / "avatars" / str(cand_local)
        user_dir.mkdir(parents=True, exist_ok=True)
        stale_staged = user_dir / f"{uuid.uuid4()}.webp.deleting_deadbeef"
        stale_staged.write_bytes(b"OLD_STAGED_LOCAL")

        w_sess = PgSession()
        w_job = StorageDeletionJob(
            storage_provider="local",
            storage_path=str(stale_staged),
            storage_bucket="avatars",
            resource_type="avatar",
            job_status="pending",
            next_retry_at=datetime.now(timezone.utc),
        )
        w_sess.add(w_job)
        w_sess.commit()
        w_job_id = w_job.id
        w_sess.close()

        with _hold_pg_row_lock_until_waiter_blocks(
            PgSession,
            holder_thread_name="worker-local",
            waiter_thread_name="upload-local",
            monkeypatch=monkeypatch,
            lock_via_candidate_row=True,
        ) as obs_local:
            stats_out: dict[str, dict[str, int]] = {}
            up_status: dict[str, int] = {}
            errs: list[Exception] = []

            def _worker_run():
                s = PgSession()
                s.info["pg_lock_role"] = "worker-local"
                try:
                    stats_out["local"] = deletion_worker.claim_and_process_jobs(s, batch_size=5)
                except Exception as exc:
                    errs.append(exc)
                finally:
                    s.close()

            def _upload_run():
                try:
                    with TestClient(app, base_url="https://testserver", raise_server_exceptions=True) as c:
                        up_status["local"] = c.post(
                            "/api/candidate/avatar",
                            headers={"Authorization": f"Bearer {tok_local}", "X-Pg-Test-Role": "upload-local"},
                            files={"file": ("new.png", io.BytesIO(_img_bytes((15, 190, 210))), "image/png")},
                        ).status_code
                except Exception as exc:
                    errs.append(exc)

            tw = threading.Thread(target=_worker_run, name="worker-local")
            tu = threading.Thread(target=_upload_run, name="upload-local")
            tw.start()
            tu.start()
            tw.join(timeout=15)
            tu.join(timeout=15)

            assert not errs
            assert stats_out["local"]["succeeded"] == 1
            assert up_status["local"] == 200
            assert obs_local["waiter_blocked_while_holder_uncommitted"] is True
            assert obs_local["waiter_acquired_after_holder_commit"] is True

        chk_l = PgSession()
        try:
            ul = chk_l.query(User).filter(User.id == cand_local).first()
            active_l = Path(ul.avatar_storage_path)
            assert active_l.is_file() and not stale_staged.exists()
            assert list(user_dir.iterdir()) == [active_l]
            assert chk_l.query(StorageDeletionJob).filter(StorageDeletionJob.id == w_job_id).first().job_status == "completed"
        finally:
            chk_l.close()

        # Part 2: Mocked Supabase — Worker locks User row with bounded HTTP timeout while Upload blocks until worker commits
        monkeypatch.setattr(storage_service.settings, "supabase_url", "https://example.supabase.co")
        monkeypatch.setattr(storage_service.settings, "supabase_service_role_key", "sb_secret")
        monkeypatch.setattr(storage_service.settings, "supabase_avatars_bucket", "avatars")

        old_sb_key = f"{cand_sb}/{uuid.uuid4()}.webp"
        sb_calls: list[tuple[str, str, float | None]] = []

        class _SbClient:
            def __init__(self, *args, timeout=None, **kwargs):
                self._timeout = timeout

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return False

            def post(self, url: str, content=None, json=None, headers=None):
                sb_calls.append(("POST", url, self._timeout))
                if "/object/sign/" in url:
                    return httpx.Response(200, json={"signedURL": f"/object/sign/avatars/{cand_sb}/new.webp?token=s"})
                return httpx.Response(200, json={"Key": url})

            def delete(self, url: str, headers=None):
                sb_calls.append(("DELETE", url, self._timeout))
                return httpx.Response(200)

        monkeypatch.setattr(httpx, "Client", _SbClient)

        sb_sess = PgSession()
        sb_job = StorageDeletionJob(
            storage_provider="supabase",
            storage_path=f"avatars/{old_sb_key}",
            storage_bucket="avatars",
            resource_type="avatar",
            job_status="pending",
            next_retry_at=datetime.now(timezone.utc),
        )
        sb_sess.add(sb_job)
        sb_sess.commit()
        sb_job_id = sb_job.id
        sb_sess.close()

        with _hold_pg_row_lock_until_waiter_blocks(
            PgSession,
            holder_thread_name="worker-sb",
            waiter_thread_name="upload-sb",
            monkeypatch=monkeypatch,
            lock_via_candidate_row=True,
        ) as obs_sb:
            sb_stats: dict[str, dict[str, int]] = {}
            sb_up: dict[str, int] = {}
            sb_errs: list[Exception] = []

            def _sb_worker():
                s = PgSession()
                s.info["pg_lock_role"] = "worker-sb"
                try:
                    sb_stats["sb"] = deletion_worker.claim_and_process_jobs(s, batch_size=5)
                except Exception as exc:
                    sb_errs.append(exc)
                finally:
                    s.close()

            def _sb_upload():
                try:
                    with TestClient(app, base_url="https://testserver", raise_server_exceptions=True) as c:
                        sb_up["sb"] = c.post(
                            "/api/candidate/avatar",
                            headers={"Authorization": f"Bearer {tok_sb}", "X-Pg-Test-Role": "upload-sb"},
                            files={"file": ("sb_new.png", io.BytesIO(_img_bytes((200, 120, 40))), "image/png")},
                        ).status_code
                except Exception as exc:
                    sb_errs.append(exc)

            tw2 = threading.Thread(target=_sb_worker, name="worker-sb")
            tu2 = threading.Thread(target=_sb_upload, name="upload-sb")
            tw2.start()
            tu2.start()
            tw2.join(timeout=15)
            tu2.join(timeout=15)

            assert not sb_errs
            assert sb_stats["sb"]["succeeded"] == 1
            assert sb_up["sb"] == 200
            assert obs_sb["waiter_blocked_while_holder_uncommitted"] is True
            assert obs_sb["waiter_acquired_after_holder_commit"] is True

        del_calls = [c for c in sb_calls if c[0] == "DELETE"]
        assert len(del_calls) == 1
        assert old_sb_key in del_calls[0][1]
        assert del_calls[0][2] == 3.0  # bounded HTTP timeout while holding row lock
        chk_sb = PgSession()
        try:
            usb = chk_sb.query(User).filter(User.id == cand_sb).first()
            assert usb.avatar_storage_provider == "supabase" and old_sb_key not in (usb.avatar_storage_path or "")
            assert chk_sb.query(StorageDeletionJob).filter(StorageDeletionJob.id == sb_job_id).first().job_status == "completed"
        finally:
            chk_sb.close()
    finally:
        _cleanup_pg_user(PgSession, cand_local)
        _cleanup_pg_user(PgSession, cand_sb)


# ── Step 2 & 3: Staged-path, conflict retries & containment regression tests ─


def test_deletion_worker_staged_path_mismatch_active_retry_and_recovery(
    client: TestClient, db: Session, monkeypatch, tmp_path
):
    """Always-executed regression suite covering:
    1. Staged `.deleting_*` job still matches original `User.avatar_storage_path` and refuses deletion.
    2. Active-reference conflict uses retry/backoff (`Active reference conflict`, `failed`, not `Security violation`),
       exhausts safely if still referenced at `max_retries`, or deletes cleanly once reference is cleared.
    3. Later legitimate replacement/account deletion still schedules fresh cleanup even if an earlier job exhausted.
    4. Traversal / sibling-directory jobs still fail closed as Security violation -> exhausted.
    """
    monkeypatch.setattr(storage_service.settings, "storage_dir", str(tmp_path))
    monkeypatch.setattr(deletion_worker.settings, "storage_dir", str(tmp_path))
    monkeypatch.setattr(storage_service.settings, "supabase_url", None)
    monkeypatch.setattr(storage_service.settings, "supabase_service_role_key", None)

    avatars_dir = tmp_path / "avatars"
    resumes_dir = tmp_path / "resumes"
    logos_dir = tmp_path / "organization-logos"
    avatars_dir.mkdir(parents=True, exist_ok=True)
    resumes_dir.mkdir(parents=True, exist_ok=True)
    logos_dir.mkdir(parents=True, exist_ok=True)

    user = User(
        email="staged_conflict@test.com",
        full_name="Staged User",
        role="candidate",
        password_hash=hash_password("StrongPass@2026!"),
        is_verified=True,
        is_active=True,
    )
    db.add(user)
    db.flush()

    orig_file = avatars_dir / str(user.id) / f"{uuid.uuid4()}.webp"
    orig_file.parent.mkdir(parents=True, exist_ok=True)
    staged_file = Path(f"{orig_file}.deleting_abcd1234")
    staged_file.write_bytes(b"STAGED_ACTIVE_BYTES")
    user.avatar_storage_provider = "local"
    user.avatar_storage_bucket = "avatars"
    user.avatar_storage_path = str(orig_file)

    resume_file = resumes_dir / "keep_resume.pdf"
    resume_file.write_bytes(b"%PDF")
    logo_file = logos_dir / "keep_logo.webp"
    logo_file.write_bytes(b"LOGO")

    now = datetime.now(timezone.utc)
    # Job targets staged `.deleting_*` path while User still references original path (`orig_file`)
    conflict_job = StorageDeletionJob(
        storage_provider="local",
        storage_path=str(staged_file),
        storage_bucket="avatars",
        resource_type="avatar",
        job_status="pending",
        max_retries=2,
        next_retry_at=now,
    )
    bad_resume_job = StorageDeletionJob(
        storage_provider="local",
        storage_path=str(resume_file),
        storage_bucket="avatars",
        resource_type="avatar",
        job_status="pending",
        next_retry_at=now,
    )
    bad_logo_job = StorageDeletionJob(
        storage_provider="local",
        storage_path=str(logo_file),
        storage_bucket="avatars",
        resource_type="avatar",
        job_status="pending",
        next_retry_at=now,
    )
    db.add_all([conflict_job, bad_resume_job, bad_logo_job])
    db.commit()

    # Attempt 1: Active-reference conflict enters retryable `failed` (with backoff), whereas cross-dir jobs exhaust as Security violation
    stats1 = deletion_worker.claim_and_process_jobs(db, batch_size=10)
    assert stats1 == {"processed": 3, "succeeded": 0, "failed": 3}

    db.expire_all()
    c_job = db.query(StorageDeletionJob).filter(StorageDeletionJob.id == conflict_job.id).first()
    assert c_job.job_status == "failed"
    assert c_job.retry_count == 1
    assert c_job.next_retry_at is not None
    assert "Active reference conflict" in (c_job.last_error or "")
    assert "Security violation" not in (c_job.last_error or "")
    assert staged_file.is_file()  # never deleted

    for bad_id in (bad_resume_job.id, bad_logo_job.id):
        bj = db.query(StorageDeletionJob).filter(StorageDeletionJob.id == bad_id).first()
        assert bj.job_status == "exhausted"
        assert "Security violation" in (bj.last_error or "")
    assert resume_file.is_file() and logo_file.is_file()

    # Attempt 2 (at max_retries=2 while User still references orig_file) -> blocked permanently (`exhausted`), still not deleted
    c_job.next_retry_at = c_job.next_retry_at.replace(year=2020)
    db.commit()
    deletion_worker.claim_and_process_jobs(db, batch_size=10)
    db.refresh(c_job)
    assert c_job.job_status == "exhausted"
    assert c_job.retry_count == 2
    assert "Active reference conflict" in (c_job.last_error or "")
    assert staged_file.is_file()

    # Case B: When reference clears BEFORE max_retries, retry deletes cleanly
    recovered_file = avatars_dir / str(user.id) / f"{uuid.uuid4()}.webp"
    recovered_file.write_bytes(b"RECOVERABLE_OLD")
    user.avatar_storage_path = str(recovered_file)
    rec_job = StorageDeletionJob(
        storage_provider="local",
        storage_path=str(recovered_file),
        storage_bucket="avatars",
        resource_type="avatar",
        job_status="pending",
        max_retries=3,
        next_retry_at=now,
    )
    db.add(rec_job)
    db.commit()

    deletion_worker.claim_and_process_jobs(db, batch_size=10)
    db.refresh(rec_job)
    assert rec_job.job_status == "failed" and recovered_file.is_file()

    # Legitimate replacement updates `User.avatar_storage_path`; existing retryable `rec_job` deduplicates
    # and then deletes `recovered_file` cleanly once its backoff window arrives.
    tok = create_access_token(user_id=user.id, role="candidate", email=user.email)
    rep_res = client.put(
        "/api/candidate/avatar",
        headers={"Authorization": f"Bearer {tok}"},
        files={"file": ("replace.png", io.BytesIO(_img_bytes()), "image/png")},
    )
    assert rep_res.status_code == 200
    assert db.query(StorageDeletionJob).filter(StorageDeletionJob.storage_path == str(recovered_file)).count() == 1

    rec_job.next_retry_at = rec_job.next_retry_at.replace(year=2020)
    db.commit()
    deletion_worker.claim_and_process_jobs(db, batch_size=10)
    db.refresh(rec_job)
    assert rec_job.job_status == "completed"
    assert not recovered_file.exists()


def test_deletion_worker_supabase_active_conflict_timeout_and_account_delete_recovery(
    client: TestClient, db: Session, monkeypatch
):
    """Verifies Supabase avatar deletion worker behavior under active-reference conflicts,
    bounded HTTP timeout + network failure retries, and subsequent account deletion recovery.
    """
    monkeypatch.setattr(storage_service.settings, "supabase_url", "https://example.supabase.co")
    monkeypatch.setattr(storage_service.settings, "supabase_service_role_key", "sb_secret")
    monkeypatch.setattr(storage_service.settings, "supabase_avatars_bucket", "avatars")

    cand = User(
        email="sb_worker_conflict@test.com",
        full_name="SB Worker Conflict",
        role="candidate",
        password_hash=hash_password("StrongPass@2026!"),
        is_verified=True,
        is_active=True,
    )
    db.add(cand)
    db.flush()

    sb_key = f"{cand.id}/{uuid.uuid4()}.webp"
    sb_path = f"avatars/{sb_key}"
    cand.avatar_storage_provider = "supabase"
    cand.avatar_storage_bucket = "avatars"
    cand.avatar_storage_path = sb_path

    # Stale job targets `sb_key` (unprefixed) while User references `avatars/{sb_key}` (prefixed)
    # and max_retries=1 so it exhausts safely as Active reference conflict
    stale_job = StorageDeletionJob(
        storage_provider="supabase",
        storage_path=sb_key,
        storage_bucket="avatars",
        resource_type="avatar",
        job_status="pending",
        max_retries=1,
        next_retry_at=datetime.now(timezone.utc),
    )
    db.add(stale_job)
    db.commit()

    recorded: list[tuple[str, str, float | None]] = []
    delete_responses: list[object] = [
        httpx.ReadTimeout("Simulated Supabase timeout"),
        httpx.Response(200),
    ]

    class _MockSbClient:
        def __init__(self, *args, timeout=None, **kwargs):
            self._timeout = timeout

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def delete(self, url: str, headers=None):
            recorded.append(("DELETE", url, self._timeout))
            nxt = delete_responses.pop(0) if delete_responses else httpx.Response(200)
            if isinstance(nxt, Exception):
                raise nxt
            return nxt

    monkeypatch.setattr(httpx, "Client", _MockSbClient)

    # 1. Worker detects normalized active reference without calling Supabase DELETE
    deletion_worker.claim_and_process_jobs(db, batch_size=10)
    db.refresh(stale_job)
    assert stale_job.job_status == "exhausted"
    assert "Active reference conflict" in (stale_job.last_error or "")
    assert recorded == []

    # 2. Subsequent legitimate account deletion still creates a fresh job despite prior exhausted job
    tok = create_access_token(user_id=cand.id, role="candidate", email=cand.email)
    del_res = client.delete(
        "/api/candidate/delete-account",
        headers={"Authorization": f"Bearer {tok}"},
    )
    assert del_res.status_code == 200
    assert db.query(User).filter(User.id == cand.id).first() is None

    # Immediate post-commit delete hit our ReadTimeout -> job deferred cleanly as failed retry=1
    new_job = (
        db.query(StorageDeletionJob)
        .filter(StorageDeletionJob.id != stale_job.id, StorageDeletionJob.storage_path == sb_path)
        .first()
    )
    assert new_job is not None
    assert new_job.job_status == "failed"
    assert new_job.retry_count == 1
    assert new_job.next_retry_at is not None

    # 3. Worker retries with bounded 3.0s HTTP timeout and completes cleanly
    new_job.next_retry_at = new_job.next_retry_at.replace(year=2020)
    db.commit()
    stats = deletion_worker.claim_and_process_jobs(db, batch_size=10)
    assert stats["succeeded"] == 1
    db.refresh(new_job)
    assert new_job.job_status == "completed"
    worker_del_calls = [c for c in recorded if c[2] == 3.0]
    assert len(worker_del_calls) == 1
    assert sb_key in worker_del_calls[0][1]


def test_deletion_worker_fail_closed_when_avatar_owner_uuid_unresolvable(
    db: Session, monkeypatch, tmp_path, caplog
):
    """Step 2.2.3: Any avatar deletion job whose storage path lacks a valid candidate UUID
    must fail closed (exhausted, zero local unlinks, zero Supabase HTTP DELETEs, no unlocked fallback),
    while valid UUID-scoped avatar jobs still lock the candidate row and complete normally.
    """
    monkeypatch.setattr(storage_service.settings, "storage_dir", str(tmp_path))
    monkeypatch.setattr(deletion_worker.settings, "storage_dir", str(tmp_path))
    monkeypatch.setattr(storage_service.settings, "supabase_url", "https://example.supabase.co")
    monkeypatch.setattr(storage_service.settings, "supabase_service_role_key", "sb_secret")
    monkeypatch.setattr(storage_service.settings, "supabase_avatars_bucket", "avatars")

    avatars_dir = tmp_path / "avatars"
    avatars_dir.mkdir(parents=True, exist_ok=True)

    flat_local = avatars_dir / "legacy_flat.webp"
    flat_local.write_bytes(b"FLAT_LOCAL")
    malformed_dir = avatars_dir / "not-a-valid-uuid"
    malformed_dir.mkdir(parents=True, exist_ok=True)
    malformed_local = malformed_dir / "photo.webp"
    malformed_local.write_bytes(b"MALFORMED_OWNER")

    valid_uid = uuid.uuid4()
    valid_dir = avatars_dir / str(valid_uid)
    valid_dir.mkdir(parents=True, exist_ok=True)
    valid_local = valid_dir / f"{uuid.uuid4()}.webp"
    valid_local.write_bytes(b"VALID_ORPHAN")

    now = datetime.now(timezone.utc)
    jobs = [
        StorageDeletionJob(
            storage_provider="local",
            storage_path=str(flat_local),
            storage_bucket="avatars",
            resource_type="avatar",
            job_status="pending",
            next_retry_at=now,
        ),
        StorageDeletionJob(
            storage_provider="local",
            storage_path=str(malformed_local),
            storage_bucket="avatars",
            resource_type="avatar",
            job_status="pending",
            next_retry_at=now,
        ),
        StorageDeletionJob(
            storage_provider="local",
            storage_path=str(flat_local),
            storage_bucket="avatars",
            resource_type=None,
            job_status="pending",
            next_retry_at=now,
        ),
        StorageDeletionJob(
            storage_provider="supabase",
            storage_path="avatars/legacy_flat.webp",
            storage_bucket="avatars",
            resource_type="avatar",
            job_status="pending",
            next_retry_at=now,
        ),
        StorageDeletionJob(
            storage_provider="supabase",
            storage_path="avatars/not-a-uuid/photo.webp",
            storage_bucket="avatars",
            resource_type="avatar",
            job_status="pending",
            next_retry_at=now,
        ),
        StorageDeletionJob(
            storage_provider="local",
            storage_path=str(valid_local),
            storage_bucket="avatars",
            resource_type="avatar",
            job_status="pending",
            next_retry_at=now,
        ),
        StorageDeletionJob(
            storage_provider="supabase",
            storage_path=f"avatars/{valid_uid}/{uuid.uuid4()}.webp",
            storage_bucket="avatars",
            resource_type="avatar",
            job_status="pending",
            next_retry_at=now,
        ),
    ]
    db.add_all(jobs)
    db.commit()

    sb_delete_urls: list[str] = []

    class _MockSbClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def delete(self, url: str, headers=None):
            sb_delete_urls.append(url)
            return httpx.Response(200)

    monkeypatch.setattr(httpx, "Client", _MockSbClient)

    locked_ids: list[uuid.UUID] = []
    orig_lock = ConsentService.lock_candidate_row

    def _spy_lock(cls_or_db, db_arg=None, uid_arg=None):
        target_db = db_arg if uid_arg is not None else cls_or_db
        target_uid = uid_arg if uid_arg is not None else db_arg
        locked_ids.append(target_uid)
        return orig_lock(target_db, target_uid)

    monkeypatch.setattr(ConsentService, "lock_candidate_row", classmethod(_spy_lock))

    stats = deletion_worker.claim_and_process_jobs(db, batch_size=20)
    assert stats == {"processed": 7, "succeeded": 2, "failed": 5}

    db.expire_all()
    for unresolvable_job in jobs[:5]:
        row = db.query(StorageDeletionJob).filter(StorageDeletionJob.id == unresolvable_job.id).first()
        assert row.job_status == "exhausted"
        assert "unable to parse valid candidate owner UUID" in (row.last_error or "")

    for valid_job in jobs[5:]:
        row = db.query(StorageDeletionJob).filter(StorageDeletionJob.id == valid_job.id).first()
        assert row.job_status == "completed"

    # Flat and malformed local files remain untouched; only valid UUID local & Supabase deletions ran
    assert flat_local.is_file()
    assert malformed_local.is_file()
    assert not valid_local.exists()
    assert len(sb_delete_urls) == 1
    assert str(valid_uid) in sb_delete_urls[0]
    assert locked_ids == [valid_uid, valid_uid]
    assert "sb_secret" not in caplog.text


def test_legacy_and_typed_supabase_job_classification_and_locking(
    db: Session, monkeypatch
):
    """Step 2.2.4: Verifies all 10 typed and legacy (resource_type=None) Supabase job
    classification cases, candidate row locking, active-reference protection, and
    immunity to environment bucket drift without any time.sleep().
    """
    monkeypatch.setattr(storage_service.settings, "supabase_url", "https://example.supabase.co")
    monkeypatch.setattr(storage_service.settings, "supabase_service_role_key", "sb_secret")
    # Simulate bucket config drift in env (must NOT affect legacy/typed job classification)
    monkeypatch.setattr(storage_service.settings, "supabase_avatars_bucket", "drifted-avatars-env")
    monkeypatch.setattr(storage_service.settings, "supabase_resumes_bucket", "drifted-resumes-env")

    uid_legacy_bucket = uuid.uuid4()
    uid_legacy_prefix = uuid.uuid4()
    uid_active_legacy = uuid.uuid4()
    uid_typed_av = uuid.uuid4()
    uid_typed_res = uuid.uuid4()
    uid_legacy_res = uuid.uuid4()
    uid_org = uuid.uuid4()

    active_cand = User(
        id=uid_active_legacy,
        email="active_legacy_sb@test.com",
        full_name="Active Legacy SB",
        role="candidate",
        password_hash="x",
        is_active=True,
        avatar_storage_provider="supabase",
        avatar_storage_bucket="avatars",
        avatar_storage_path=f"avatars/{uid_active_legacy}/keep.webp",
    )
    db.add(active_cand)
    db.add(Organization(id=uid_org, name="LegacyLogoOrg", slug=f"legacy-logo-{uid_org.hex[:8]}"))
    db.flush()

    now = datetime.now(timezone.utc)
    # 1. Legacy avatar: resource_type=None, bucket="avatars", valid UUID -> row locked & deleted
    j_legacy_av_bucket = StorageDeletionJob(
        storage_provider="supabase",
        storage_path=f"avatars/{uid_legacy_bucket}/av1.webp",
        storage_bucket="avatars",
        resource_type=None,
        job_status="pending",
        next_retry_at=now,
    )
    # 2. Legacy avatar: missing/blank bucket with avatars/{uuid}/... prefix -> row locked & deleted
    j_legacy_av_prefix = StorageDeletionJob(
        storage_provider="supabase",
        storage_path=f"avatars/{uid_legacy_prefix}/av2.webp",
        storage_bucket="",
        resource_type=None,
        job_status="pending",
        next_retry_at=now,
    )
    # 2b. Legacy avatar still actively referenced -> blocked cleanly (not deleted!)
    j_legacy_av_active = StorageDeletionJob(
        storage_provider="supabase",
        storage_path=f"avatars/{uid_active_legacy}/keep.webp",
        storage_bucket="avatars",
        resource_type=None,
        job_status="pending",
        max_retries=1,
        next_retry_at=now,
    )
    # 3. Legacy flat avatar path -> blocked, zero DELETE calls
    j_legacy_flat = StorageDeletionJob(
        storage_provider="supabase",
        storage_path="avatars/flat_legacy.webp",
        storage_bucket="avatars",
        resource_type=None,
        job_status="pending",
        next_retry_at=now,
    )
    # 4. Legacy malformed UUID -> blocked, zero DELETE calls
    j_legacy_bad_uuid = StorageDeletionJob(
        storage_provider="supabase",
        storage_path="avatars/not-a-uuid/av.webp",
        storage_bucket="",
        resource_type=None,
        job_status="pending",
        next_retry_at=now,
    )
    # 5. Legacy resume with bucket="resumes" -> preserved
    j_legacy_res_bucket = StorageDeletionJob(
        storage_provider="supabase",
        storage_path=f"resumes/{uid_legacy_res}/cv1.pdf",
        storage_bucket="resumes",
        resource_type=None,
        job_status="pending",
        next_retry_at=now,
    )
    # 6. Legacy resume with NULL bucket and resumes/... prefix -> preserved
    j_legacy_res_prefix = StorageDeletionJob(
        storage_provider="supabase",
        storage_path=f"resumes/{uid_legacy_res}/cv2.pdf",
        storage_bucket=None,
        resource_type=None,
        job_status="pending",
        next_retry_at=now,
    )
    # 7. Legacy & typed organization-logo jobs -> preserved
    j_legacy_logo = StorageDeletionJob(
        storage_provider="supabase",
        storage_path=f"organization-logos/{uid_org}/logo1.webp",
        storage_bucket="organization-logos",
        resource_type=None,
        job_status="pending",
        next_retry_at=now,
    )
    j_typed_logo = StorageDeletionJob(
        storage_provider="supabase",
        storage_path=f"org-logos-custom/{uid_org}/logo2.webp",
        storage_bucket="org-logos-custom",
        resource_type="organization_logo",
        job_status="pending",
        next_retry_at=now,
    )
    # 8. Unknown/custom legacy bucket with resource_type=None -> fails closed, zero DELETE calls
    j_unknown_bucket = StorageDeletionJob(
        storage_provider="supabase",
        storage_path=f"{uid_legacy_res}/secret.webp",
        storage_bucket="drifted-avatars-env",
        resource_type=None,
        job_status="pending",
        next_retry_at=now,
    )
    # 9. Missing/NULL bucket with ambiguous path -> fails closed, zero DELETE calls
    j_ambiguous_path = StorageDeletionJob(
        storage_provider="supabase",
        storage_path=f"{uid_legacy_res}/ambiguous_key.webp",
        storage_bucket=None,
        resource_type=None,
        job_status="pending",
        next_retry_at=now,
    )
    # 10. Explicit typed avatar & resume jobs -> preserved
    j_typed_av = StorageDeletionJob(
        storage_provider="supabase",
        storage_path=f"custom-av/{uid_typed_av}/av_typed.webp",
        storage_bucket="custom-av",
        resource_type="avatar",
        job_status="pending",
        next_retry_at=now,
    )
    j_typed_res = StorageDeletionJob(
        storage_provider="supabase",
        storage_path=f"resumes/{uid_typed_res}/cv_typed.pdf",
        storage_bucket="resumes",
        resource_type="resume",
        job_status="pending",
        next_retry_at=now,
    )

    all_jobs = [
        j_legacy_av_bucket,
        j_legacy_av_prefix,
        j_legacy_av_active,
        j_legacy_flat,
        j_legacy_bad_uuid,
        j_legacy_res_bucket,
        j_legacy_res_prefix,
        j_legacy_logo,
        j_typed_logo,
        j_unknown_bucket,
        j_ambiguous_path,
        j_typed_av,
        j_typed_res,
    ]
    db.add_all(all_jobs)
    db.commit()

    # Force SQL NULL for null-bucket tests (since ORM default is "resumes")
    db.query(StorageDeletionJob).filter(
        StorageDeletionJob.id.in_([j_legacy_res_prefix.id, j_ambiguous_path.id])
    ).update({StorageDeletionJob.storage_bucket: None}, synchronize_session=False)
    db.commit()

    sb_delete_urls: list[str] = []

    class _MockSbClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def delete(self, url: str, headers=None):
            sb_delete_urls.append(url)
            return httpx.Response(200)

    monkeypatch.setattr(httpx, "Client", _MockSbClient)

    locked_ids: list[uuid.UUID] = []
    orig_lock = ConsentService.lock_candidate_row

    def _spy_lock(cls_or_db, db_arg=None, uid_arg=None):
        target_db = db_arg if uid_arg is not None else cls_or_db
        target_uid = uid_arg if uid_arg is not None else db_arg
        locked_ids.append(target_uid)
        return orig_lock(target_db, target_uid)

    monkeypatch.setattr(ConsentService, "lock_candidate_row", classmethod(_spy_lock))

    stats = deletion_worker.claim_and_process_jobs(db, batch_size=30)
    assert stats == {"processed": 13, "succeeded": 8, "failed": 5}

    db.expire_all()
    for ok_job in (
        j_legacy_av_bucket,
        j_legacy_av_prefix,
        j_legacy_res_bucket,
        j_legacy_res_prefix,
        j_legacy_logo,
        j_typed_logo,
        j_typed_av,
        j_typed_res,
    ):
        assert db.query(StorageDeletionJob).filter(StorageDeletionJob.id == ok_job.id).first().job_status == "completed"

    for blocked_job in (
        j_legacy_av_active,
        j_legacy_flat,
        j_legacy_bad_uuid,
        j_unknown_bucket,
        j_ambiguous_path,
    ):
        assert db.query(StorageDeletionJob).filter(StorageDeletionJob.id == blocked_job.id).first().job_status == "exhausted"

    # Candidate row lock was strictly acquired for every identifiable avatar job (including legacy + active conflict check)
    assert set(locked_ids) == {uid_legacy_bucket, uid_legacy_prefix, uid_active_legacy, uid_typed_av}
    assert len(locked_ids) == 4

    # Remote DELETE executed ONLY for the 8 permitted deletions; zero calls for blocked jobs
    assert len(sb_delete_urls) == 8
    joined_urls = "\n".join(sb_delete_urls)
    assert str(uid_active_legacy) not in joined_urls
    assert "flat_legacy.webp" not in joined_urls
    assert "not-a-uuid" not in joined_urls
    assert "secret.webp" not in joined_urls
    assert "ambiguous_key.webp" not in joined_urls


def test_hardened_supabase_classification_typed_bucket_and_prefix_isolation(
    db: Session, monkeypatch
):
    """Step 2.2.5: Exhaustively verifies typed bucket requirement, unknown resource_type
    immediate exhaustion, cross-type reserved-bucket & reserved-prefix blocking,
    pre-prefix syntax/traversal rejection, and zero unauthorized Supabase DELETE calls.
    """
    monkeypatch.setattr(storage_service.settings, "supabase_url", "https://example.supabase.co")
    monkeypatch.setattr(storage_service.settings, "supabase_service_role_key", "sb_secret")
    monkeypatch.setattr(storage_service.settings, "supabase_avatars_bucket", "avatars")
    monkeypatch.setattr(storage_service.settings, "supabase_resumes_bucket", "resumes")
    monkeypatch.setattr(storage_service.settings, "supabase_org_logos_bucket", "organization-logos")

    uid = uuid.uuid4()
    org_id = uuid.uuid4()
    db.add(Organization(id=org_id, name="ControlLogoOrg", slug=f"ctrl-logo-{org_id.hex[:8]}"))
    db.flush()
    now = datetime.now(timezone.utc)

    # All invalid/cross-type jobs below MUST fail closed as `exhausted` on first attempt (zero retries, zero DELETE calls)
    rejected_specs = [
        # 1. Typed avatar with missing (None) or blank bucket
        ("avatar", None, f"avatars/{uid}/a1.webp"),
        ("avatar", "", f"avatars/{uid}/a2.webp"),
        # 2. Typed organization_logo with missing or blank bucket
        ("organization_logo", None, f"organization-logos/{org_id}/l1.webp"),
        ("organization_logo", "   ", f"organization-logos/{org_id}/l2.webp"),
        # 3. Typed resume with missing or blank bucket
        ("resume", None, f"resumes/{uid}/r1.pdf"),
        ("resume", "", f"resumes/{uid}/r2.pdf"),
        # 4. Unknown non-null resource_type (including empty string)
        ("unknown_type", "avatars", f"avatars/{uid}/x.webp"),
        ("", "resumes", f"resumes/{uid}/x.pdf"),
        # 5. Resume type targeting avatars bucket
        ("resume", "avatars", f"avatars/{uid}/av.webp"),
        # 6. Resume type targeting organization-logos bucket
        ("resume", "organization-logos", f"organization-logos/{org_id}/logo.webp"),
        # 7. Avatar type targeting resumes bucket
        ("avatar", "resumes", f"resumes/{uid}/cv.pdf"),
        # 8. Avatar type targeting organization-logos bucket
        ("avatar", "organization-logos", f"organization-logos/{org_id}/logo.webp"),
        # 9. Organization-logo type targeting avatars bucket
        ("organization_logo", "avatars", f"avatars/{uid}/av.webp"),
        # 10. Organization-logo type targeting resumes bucket
        ("organization_logo", "resumes", f"resumes/{uid}/cv.pdf"),
        # 11. Cross-type path-prefix mismatches on non-reserved/custom buckets
        ("avatar", "custom-av", f"resumes/{uid}/cv.pdf"),
        ("avatar", "custom-av", f"organization-logos/{org_id}/logo.webp"),
        ("resume", "custom-res", f"avatars/{uid}/av.webp"),
        ("resume", "custom-res", f"organization-logos/{org_id}/logo.webp"),
        ("organization_logo", "custom-logos", f"avatars/{uid}/av.webp"),
        ("organization_logo", "custom-logos", f"resumes/{uid}/cv.pdf"),
        # 12. Legacy resumes bucket with avatars/ path
        (None, "resumes", f"avatars/{uid}/legacy_cross.webp"),
        (None, "resumes", f"resumes/avatars/{uid}/legacy_nested.webp"),
        # 13. Legacy avatars bucket with malformed owner UUID
        (None, "avatars", "avatars/not-a-uuid/legacy_bad.webp"),
        # 15. Unknown custom legacy buckets fail closed
        (None, "custom-legacy-bucket", f"{uid}/item.webp"),
        # Malformed paths (whitespace, leading slash, trailing slash, encoded traversal) must not match prefixes
        (None, None, f" avatars/{uid}/ws.webp"),
        (None, None, f"/avatars/{uid}/leading.webp"),
        (None, None, f"resumes/{uid}/trailing/"),
        (None, None, f"avatars/{uid}/%2e%2e/escape.webp"),
        ("avatar", "avatars/../../resumes", f"{uid}/bucket_escape.webp"),
    ]

    rejected_jobs: list[StorageDeletionJob] = []
    null_bucket_ids: list[uuid.UUID] = []
    for rtype, bkt, path in rejected_specs:
        j = StorageDeletionJob(
            storage_provider="supabase",
            storage_path=path,
            storage_bucket=bkt,
            resource_type=rtype,
            job_status="pending",
            max_retries=5,
            next_retry_at=now,
        )
        db.add(j)
        db.flush()
        if bkt is None:
            null_bucket_ids.append(j.id)
        rejected_jobs.append(j)

    # 14. Valid control jobs that MUST still succeed
    valid_jobs = [
        StorageDeletionJob(
            storage_provider="supabase",
            storage_path=f"avatars/{uid}/ok.webp",
            storage_bucket="avatars",
            resource_type="avatar",
            job_status="pending",
            next_retry_at=now,
        ),
        StorageDeletionJob(
            storage_provider="supabase",
            storage_path=f"resumes/{uid}/ok.pdf",
            storage_bucket="resumes",
            resource_type="resume",
            job_status="pending",
            next_retry_at=now,
        ),
        StorageDeletionJob(
            storage_provider="supabase",
            storage_path=f"organization-logos/{org_id}/ok.webp",
            storage_bucket="organization-logos",
            resource_type="organization_logo",
            job_status="pending",
            next_retry_at=now,
        ),
        StorageDeletionJob(
            storage_provider="supabase",
            storage_path=f"avatars/{uid}/ok_legacy.webp",
            storage_bucket="avatars",
            resource_type=None,
            job_status="pending",
            next_retry_at=now,
        ),
        StorageDeletionJob(
            storage_provider="supabase",
            storage_path=f"resumes/{uid}/ok_legacy.pdf",
            storage_bucket=None,
            resource_type=None,
            job_status="pending",
            next_retry_at=now,
        ),
    ]
    db.add_all(valid_jobs)
    db.flush()
    null_bucket_ids.append(valid_jobs[-1].id)
    db.commit()

    # Preserve true SQL NULL for jobs configured with bkt=None (bypassing column default "resumes")
    db.query(StorageDeletionJob).filter(StorageDeletionJob.id.in_(null_bucket_ids)).update(
        {StorageDeletionJob.storage_bucket: None}, synchronize_session=False
    )
    db.commit()

    # Also verify direct standalone _classify_supabase_job() rejects unknown non-null resource_type
    with pytest.raises(storage_service.StorageDeleteError, match="Security violation"):
        deletion_worker._classify_supabase_job(rejected_jobs[6])

    sb_delete_urls: list[str] = []

    class _MockSbClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def delete(self, url: str, headers=None):
            sb_delete_urls.append(url)
            return httpx.Response(200)

    monkeypatch.setattr(httpx, "Client", _MockSbClient)

    stats = deletion_worker.claim_and_process_jobs(db, batch_size=50)
    assert stats == {
        "processed": len(rejected_jobs) + len(valid_jobs),
        "succeeded": len(valid_jobs),
        "failed": len(rejected_jobs),
    }

    db.expire_all()
    for rj in rejected_jobs:
        reloaded = db.query(StorageDeletionJob).filter(StorageDeletionJob.id == rj.id).first()
        assert reloaded.job_status == "exhausted", f"Expected exhausted for {rj.resource_type}/{rj.storage_bucket}/{rj.storage_path}"
        assert reloaded.retry_count == 1  # exhausted immediately, never retried 5 times

    for vj in valid_jobs:
        reloaded = db.query(StorageDeletionJob).filter(StorageDeletionJob.id == vj.id).first()
        assert reloaded.job_status == "completed"

    # 16. Only the 5 valid controls invoked Supabase DELETE; zero calls for all rejected cases
    assert len(sb_delete_urls) == 5
    expected_urls = {
        f"https://example.supabase.co/storage/v1/object/avatars/{uid}/ok.webp",
        f"https://example.supabase.co/storage/v1/object/resumes/{uid}/ok.pdf",
        f"https://example.supabase.co/storage/v1/object/organization-logos/{org_id}/ok.webp",
        f"https://example.supabase.co/storage/v1/object/avatars/{uid}/ok_legacy.webp",
        f"https://example.supabase.co/storage/v1/object/resumes/{uid}/ok_legacy.pdf",
    }
    assert set(sb_delete_urls) == expected_urls

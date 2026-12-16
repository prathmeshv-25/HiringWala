"""
B6.1 Regression Tests — Candidate AI Consent Model, Service, Migration & APIs.

Verifies:
- Default absence of implicit consent on new candidate accounts.
- Strict explicit opt-in validation (policy version, agreed=true, provider_scope, no user_id spoofing).
- Strict candidate exclusivity (HR, recruiter, hiring_manager, and platform admin blocked with 403).
- Cross-candidate isolation.
- Withdrawal revokes active consent, deletes ResumeSectionEmbedding vectors, stops pending resume
  EmbeddingJobs, invalidates Redis semantic match caches, writes AuditLog, and retains historical
  Application/Screening records.
- Legacy v1.0 consent rows are treated as expired/outdated (fail closed).
- Database lookup failures and inactive users fail closed cleanly.
- Alembic migration upgrade/downgrade lifecycle for 0011_b6_consent_hardening.
"""

import asyncio
import json
from pathlib import Path
import tempfile
import uuid
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, inspect
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.redis import redis_manager
from app.core.security import create_access_token, hash_password
from app.db.models.application import Application
from app.db.models.audit_log import AuditLog
from app.db.models.consent import Consent
from app.db.models.embedding import EmbeddingJob, JobSectionEmbedding, ResumeSectionEmbedding
from app.db.models.job import Job
from app.db.models.organization import Organization, OrganizationMembership
from app.db.models.resume import Resume
from app.db.models.screening import Screening
from app.db.models.user import User
from app.services.consent import (
    CURRENT_AI_CONSENT_POLICY_VERSION,
    ConsentRequiredError,
    ConsentService,
    ConsentVerificationError,
)


def _make_user(
    db: Session,
    *,
    email: str,
    role: str = "candidate",
    full_name: str = "Test User",
    is_active: bool = True,
) -> tuple[User, str]:
    user = User(
        email=email,
        full_name=full_name,
        role=role,
        password_hash=hash_password("StrongPass@2026!"),
        is_verified=True,
        is_active=is_active,
    )
    db.add(user)
    db.flush()
    token = create_access_token(user_id=user.id, role=user.role, email=user.email)
    return user, token


def test_b6_1_candidate_consent_lifecycle_withdrawal_cleanup_and_audit(client: TestClient, db: Session):
    """Candidate can inspect, grant (current policy version), and withdraw consent;
    withdrawal removes ResumeSectionEmbedding rows, cancels pending resume EmbeddingJobs,
    invalidates Redis sem_match caches, records audit logs, and preserves historical scores.
    """
    cand, tok_cand = _make_user(db, email="cand_b6_life@test.com", role="candidate", full_name="Cand Life")
    rec, _ = _make_user(db, email="rec_b6_life@test.com", role="recruiter", full_name="Rec Life")
    org = Organization(name="ConsentOrg", slug=f"consent-org-{uuid.uuid4().hex[:6]}")
    db.add(org)
    db.flush()
    db.add(OrganizationMembership(organization_id=org.id, user_id=rec.id, role="recruiter"))

    job = Job(
        organization_id=org.id,
        created_by_user_id=rec.id,
        title="Backend Engineer",
        raw_description="Build FastAPI backends.",
        required_skills="Python, FastAPI",
        status="Active",
    )
    resume = Resume(
        candidate_id=cand.id,
        filename="life_cv.pdf",
        file_type="pdf",
        file_size=512,
        storage_path="local://storage/resumes/life_cv.pdf",
        storage_provider="local",
    )
    db.add_all([job, resume])
    db.flush()

    app_row = Application(
        job_id=job.id,
        candidate_id=cand.id,
        resume_id=resume.id,
        status="applied",
        ai_score=84.0,
    )
    db.add(app_row)
    db.flush()

    screening = Screening(
        application_id=app_row.id,
        job_id=job.id,
        candidate_id=cand.id,
        overall_score=84.0,
        skills_score=88.0,
        experience_score=80.0,
        education_score=85.0,
        semantic_score=78.0,
        eligibility_passed=True,
        explanation="Deterministic screening baseline.",
    )
    res_emb = ResumeSectionEmbedding(
        resume_id=resume.id,
        section_type="skills",
        chunk_index=0,
        content_hash="hash_r1",
        embedding=[0.1] * 768,
        model_name="gemini-embedding-2",
        dimensions=768,
    )
    job_emb = JobSectionEmbedding(
        job_id=job.id,
        section_type="required_skills",
        chunk_index=0,
        content_hash="hash_j1",
        embedding=[0.2] * 768,
        model_name="gemini-embedding-2",
        dimensions=768,
    )
    pending_emb_job = EmbeddingJob(
        target_type="resume",
        target_id=resume.id,
        job_status="pending",
    )
    db.add_all([screening, res_emb, job_emb, pending_emb_job])
    db.commit()

    redis_client = redis_manager.get_client()
    cache_key = f"sem_match:{resume.id}:{job.id}:abc:def:gemini-embedding-2:768"
    asyncio.run(redis_client.set(cache_key, json.dumps({"semantic_score": 78.0}), ex=3600))
    headers = {"Authorization": f"Bearer {tok_cand}"}

    # 1. Unauthenticated requests -> 401
    assert client.get("/api/candidate/consent").status_code == 401
    assert client.post("/api/candidate/consent", json={"agreed": True, "policyVersion": CURRENT_AI_CONSENT_POLICY_VERSION}).status_code == 401
    assert client.post("/api/candidate/consent/withdraw").status_code == 401

    # 2. Initial state: no implicit consent
    init_res = client.get("/api/candidate/consent", headers=headers)
    assert init_res.status_code == 200, init_res.text
    init_data = init_res.json()["data"]
    assert init_data["status"] == "not_granted"
    assert init_data["agreed"] is False
    assert init_data["is_active"] is False
    assert init_data["current_policy_version"] == CURRENT_AI_CONSENT_POLICY_VERSION
    assert ConsentService.has_valid_consent(db, cand.id) is False

    # 3. Validation guards: empty body, agreed=false, outdated policyVersion, invalid provider_scope, extra user_id
    assert client.post("/api/candidate/consent", headers=headers, json={}).status_code == 422
    assert client.post("/api/candidate/consent", headers=headers, json={
        "consentType": "third_party_ai_processing",
        "agreed": False,
        "policyVersion": CURRENT_AI_CONSENT_POLICY_VERSION,
    }).status_code == 422
    assert client.post("/api/candidate/consent", headers=headers, json={
        "consentType": "third_party_ai_processing",
        "agreed": True,
        "policyVersion": CURRENT_AI_CONSENT_POLICY_VERSION,
        "user_id": str(rec.id),
    }).status_code == 422
    outdated_grant = client.post("/api/candidate/consent", headers=headers, json={
        "consentType": "third_party_ai_processing",
        "agreed": True,
        "policyVersion": "1.0",
    })
    assert outdated_grant.status_code == 400
    outdated_v2_grant = client.post("/api/candidate/consent", headers=headers, json={
        "consentType": "third_party_ai_processing",
        "agreed": True,
        "policyVersion": "2.0",
    })
    assert outdated_v2_grant.status_code == 400
    for disallowed_scope in ("anthropic", "openai", "gemini,openai", "all", "unknown"):
        bad_scope = client.post("/api/candidate/consent", headers=headers, json={
            "consentType": "third_party_ai_processing",
            "agreed": True,
            "policyVersion": CURRENT_AI_CONSENT_POLICY_VERSION,
            "providerScope": disallowed_scope,
        })
        assert bad_scope.status_code == 400, f"Expected 400 for providerScope={disallowed_scope}"

    # 4. Candidate explicitly grants consent (Gemini-only v2.1)
    grant_res = client.post("/api/candidate/consent", headers=headers, json={
        "consentType": "third_party_ai_processing",
        "agreed": True,
        "policyVersion": CURRENT_AI_CONSENT_POLICY_VERSION,
    })
    assert grant_res.status_code == 200, grant_res.text
    g_data = grant_res.json()["data"]
    assert g_data["status"] == "granted"
    assert g_data["agreed"] is True
    assert g_data["is_active"] is True
    assert g_data["outdated"] is False
    assert g_data["policy_version"] == CURRENT_AI_CONSENT_POLICY_VERSION
    assert g_data["provider_scope"] == "gemini"
    assert g_data["disclosure"]["providers"] == ["Google Gemini"]
    assert "OpenAI" not in g_data["disclosure"]["summary"]
    assert g_data["granted_at"] is not None
    assert g_data["revoked_at"] is None

    db.expire_all()
    assert ConsentService.has_valid_consent(db, cand.id) is True
    assert ConsentService.has_valid_consent(db, cand.id, provider="gemini") is True
    assert ConsentService.has_valid_consent(db, cand.id, provider="openai") is False
    assert ConsentService.has_valid_consent(db, cand.id, provider="unknown") is False
    ConsentService.require_valid_consent(db, cand.id, provider="gemini")
    with pytest.raises(ConsentRequiredError):
        ConsentService.require_valid_consent(db, cand.id, provider="openai")
    assert db.query(AuditLog).filter(AuditLog.user_id == cand.id, AuditLog.action == "consent_granted").count() == 1

    # 5. Candidate withdraws consent -> revokes rows, cleans resume embeddings & caches, keeps Job vectors + Screening
    withdraw_res = client.post(
        "/api/candidate/consent/withdraw",
        headers=headers,
        json={"consentType": "third_party_ai_processing", "reason": "Switching to local mode"},
    )
    assert withdraw_res.status_code == 200, withdraw_res.text
    w_data = withdraw_res.json()["data"]
    assert w_data["status"] == "withdrawn"
    assert w_data["agreed"] is False
    assert w_data["is_active"] is False
    assert w_data["revoked_at"] is not None
    assert w_data["deleted_embeddings_count"] == 1

    db.expire_all()
    assert ConsentService.has_valid_consent(db, cand.id) is False
    with pytest.raises(ConsentRequiredError):
        ConsentService.require_valid_consent(db, cand.id, provider="gemini")

    assert db.query(ResumeSectionEmbedding).filter(ResumeSectionEmbedding.resume_id == resume.id).count() == 0
    assert db.query(JobSectionEmbedding).filter(JobSectionEmbedding.job_id == job.id).count() == 1
    assert db.query(EmbeddingJob).filter(EmbeddingJob.id == pending_emb_job.id).first().job_status == "failed"
    assert db.query(Application).filter(Application.id == app_row.id).first() is not None
    assert db.query(Screening).filter(Screening.id == screening.id).first() is not None
    assert db.query(AuditLog).filter(AuditLog.user_id == cand.id, AuditLog.action == "consent_withdrawn").count() == 1
    assert asyncio.run(redis_client.get(cache_key)) is None

    # 6. Re-grant with Gemini-only scope and revoke via DELETE alias
    regrant = client.post("/api/candidate/consent", headers=headers, json={
        "consent_type": "third_party_ai_processing",
        "agreed": True,
        "policy_version": CURRENT_AI_CONSENT_POLICY_VERSION,
        "provider_scope": "gemini",
    })
    assert regrant.status_code == 200
    assert ConsentService.has_valid_consent(db, cand.id, provider="gemini") is True
    assert ConsentService.has_valid_consent(db, cand.id, provider="openai") is False

    del_res = client.delete("/api/candidate/consent/third_party_ai_processing", headers=headers)
    assert del_res.status_code == 200
    assert del_res.json()["data"]["agreed"] is False
    assert ConsentService.has_valid_consent(db, cand.id, provider="gemini") is False


def test_b6_1_non_candidates_and_admins_cannot_manage_or_cross_access_consent(client: TestClient, db: Session):
    """HR, recruiter, hiring_manager, and platform admin receive 403 on all candidate consent endpoints,
    and candidates remain strictly isolated to their own records.
    """
    cand_a, tok_cand_a = _make_user(db, email="cand_a_b6@test.com", role="candidate")
    cand_b, tok_cand_b = _make_user(db, email="cand_b_b6@test.com", role="candidate")
    hr_user, tok_hr = _make_user(db, email="hr_b6@test.com", role="hr")
    rec_user, tok_rec = _make_user(db, email="rec_b6@test.com", role="recruiter")
    hm_user, tok_hm = _make_user(db, email="hm_b6@test.com", role="hiring_manager")
    admin_user, tok_admin = _make_user(db, email="admin_b6@test.com", role="admin")
    db.commit()

    valid_grant = {
        "consentType": "third_party_ai_processing",
        "agreed": True,
        "policyVersion": CURRENT_AI_CONSENT_POLICY_VERSION,
    }

    for actor_label, tok in (
        ("hr", tok_hr),
        ("recruiter", tok_rec),
        ("hiring_manager", tok_hm),
        ("admin", tok_admin),
    ):
        hdrs = {"Authorization": f"Bearer {tok}"}
        assert client.get("/api/candidate/consent", headers=hdrs).status_code == 403, f"{actor_label} GET failed"
        assert client.post("/api/candidate/consent", headers=hdrs, json=valid_grant).status_code == 403, f"{actor_label} POST failed"
        assert client.post("/api/candidate/consent/withdraw", headers=hdrs).status_code == 403, f"{actor_label} withdraw failed"
        assert client.delete("/api/candidate/consent/third_party_ai_processing", headers=hdrs).status_code == 403, f"{actor_label} DELETE failed"

    # Even if a Consent row were injected directly for a non-candidate role, verification fails closed
    db.add(Consent(
        user_id=admin_user.id,
        consent_type="third_party_ai_processing",
        agreed=True,
        policy_version=CURRENT_AI_CONSENT_POLICY_VERSION,
    ))
    db.commit()
    assert ConsentService.has_valid_consent(db, admin_user.id) is False
    assert ConsentService.has_valid_consent(db, hr_user.id) is False
    assert ConsentService.has_valid_consent(db, rec_user.id) is False
    assert ConsentService.has_valid_consent(db, hm_user.id) is False

    # Candidate A granting consent does not affect Candidate B
    assert client.post("/api/candidate/consent", headers={"Authorization": f"Bearer {tok_cand_a}"}, json=valid_grant).status_code == 200
    assert ConsentService.has_valid_consent(db, cand_a.id) is True
    assert ConsentService.has_valid_consent(db, cand_b.id) is False
    assert client.get("/api/candidate/consent", headers={"Authorization": f"Bearer {tok_cand_b}"}).json()["data"]["agreed"] is False


def test_b6_1_legacy_v1_outdated_and_fail_closed_db_lookup_errors(client: TestClient, db: Session):
    """Legacy policy_version='1.0' rows never authorize v2 processing, inactive accounts fail closed,
    and database verification errors fail closed cleanly.
    """
    cand_legacy, tok_legacy = _make_user(db, email="legacy_b6@test.com", role="candidate")
    cand_inactive, _ = _make_user(db, email="inactive_b6@test.com", role="candidate", is_active=False)

    db.add(Consent(
        user_id=cand_legacy.id,
        consent_type="ai_screening",
        agreed=True,
        policy_version="1.0",
    ))
    db.add(Consent(
        user_id=cand_inactive.id,
        consent_type="third_party_ai_processing",
        agreed=True,
        policy_version=CURRENT_AI_CONSENT_POLICY_VERSION,
    ))
    db.commit()

    # Legacy v1.0 must fail closed and report outdated
    assert ConsentService.has_valid_consent(db, cand_legacy.id) is False
    with pytest.raises(ConsentRequiredError):
        ConsentService.require_valid_consent(db, cand_legacy.id)

    legacy_status = client.get("/api/candidate/consent", headers={"Authorization": f"Bearer {tok_legacy}"})
    assert legacy_status.status_code == 200
    assert legacy_status.json()["data"]["status"] == "outdated"
    assert legacy_status.json()["data"]["outdated"] is True
    assert legacy_status.json()["data"]["agreed"] is False

    # Inactive candidate, None session, invalid UUID -> fail closed
    assert ConsentService.has_valid_consent(db, cand_inactive.id) is False
    assert ConsentService.has_valid_consent(None, cand_legacy.id) is False
    assert ConsentService.has_valid_consent(db, "not-a-uuid") is False

    # Simulated DB lookup failure -> fail closed & ConsentVerificationError
    orig_query = db.query

    def _broken_query(*args, **kwargs):
        raise SQLAlchemyError("Simulated consent DB outage")

    db.query = _broken_query
    try:
        assert ConsentService.has_valid_consent(db, cand_legacy.id) is False
        with pytest.raises(ConsentVerificationError):
            ConsentService.require_valid_consent(db, cand_legacy.id)
    finally:
        db.query = orig_query


def test_b6_1_alembic_migration_upgrade_and_downgrade(monkeypatch: pytest.MonkeyPatch):
    """Verifies migrations 0011 and 0012 cleanly upgrade consents columns/default/index and downgrade."""
    from alembic import command
    from alembic.config import Config

    # Isolate Alembic from ambient DATABASE_URL (e.g. CI SQLite file) so it uses the temp DB below.
    monkeypatch.delenv("DATABASE_URL", raising=False)

    backend_dir = Path(__file__).resolve().parent.parent
    with tempfile.TemporaryDirectory() as tmpdir:
        db_file = Path(tmpdir) / "b6_1_mig_test.db"
        db_url = f"sqlite:///{db_file}"

        cfg = Config(str(backend_dir / "alembic.ini"))
        cfg.set_main_option("sqlalchemy.url", db_url)
        cfg.set_main_option("script_location", str(backend_dir / "alembic"))

        command.upgrade(cfg, "head")
        engine = create_engine(db_url)
        try:
            insp = inspect(engine)
            cols_info = {c["name"]: c for c in insp.get_columns("consents")}
            idxs = {idx["name"] for idx in insp.get_indexes("consents")}
            assert {"provider_scope", "granted_at"}.issubset(cols_info.keys())
            assert "gemini" in str(cols_info["provider_scope"].get("default") or "")
            assert "openai" not in str(cols_info["provider_scope"].get("default") or "")
            assert "ix_consents_user_type_created" in idxs

            engine.dispose()
            command.downgrade(cfg, "b2c3d4e5f6a7")
            engine = create_engine(db_url)
            insp_0011 = inspect(engine)
            cols_0011 = {c["name"]: c for c in insp_0011.get_columns("consents")}
            assert "gemini,openai" in str(cols_0011["provider_scope"].get("default") or "")

            engine.dispose()
            command.downgrade(cfg, "a1b2c3d4e5f6")
            engine = create_engine(db_url)
            insp_down = inspect(engine)
            cols_down = {c["name"] for c in insp_down.get_columns("consents")}
            idxs_down = {idx["name"] for idx in insp_down.get_indexes("consents")}
            assert "provider_scope" not in cols_down
            assert "granted_at" not in cols_down
            assert "ix_consents_user_type_created" not in idxs_down

            engine.dispose()
            command.upgrade(cfg, "head")
            engine = create_engine(db_url)
            insp_re = inspect(engine)
            cols_re = {c["name"]: c for c in insp_re.get_columns("consents")}
            assert {"provider_scope", "granted_at"}.issubset(cols_re.keys())
            assert "gemini" in str(cols_re["provider_scope"].get("default") or "")
        finally:
            engine.dispose()


def test_b6_1_1_deterministic_same_timestamp_grant_withdraw_regrant_and_reverse(db: Session):
    """Fix A regression: grant -> withdraw -> re-grant remains deterministically granted
    even under a frozen clock, forced identical created_at/updated_at timestamps, and
    adversarial UUID ordering; grant -> withdraw remains deterministically revoked.
    """
    from datetime import datetime, timezone
    from unittest.mock import patch

    frozen_ts = datetime(2026, 12, 8, 8, 0, 0, tzinfo=timezone.utc)
    cand_regrant, _ = _make_user(db, email="regrant_tie@test.com", role="candidate")
    cand_revoked, _ = _make_user(db, email="revoke_tie@test.com", role="candidate")
    db.commit()

    class _FrozenDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return frozen_ts if tz is None else frozen_ts.astimezone(tz)

    with patch("app.services.consent.consent_service.datetime", _FrozenDateTime):
        # Sequence 1: grant -> withdraw -> immediate re-grant within frozen clock
        ConsentService.grant_consent(db, cand_regrant, policy_version=CURRENT_AI_CONSENT_POLICY_VERSION)
        ConsentService.withdraw_consent(db, cand_regrant)
        ConsentService.grant_consent(db, cand_regrant, policy_version=CURRENT_AI_CONSENT_POLICY_VERSION)

        # Force identical created_at and updated_at + worst-case UUID ordering (revocation ID > grant ID)
        rows = (
            db.query(Consent)
            .filter(Consent.user_id == cand_regrant.id)
            .order_by(Consent.created_at.asc())
            .all()
        )
        assert len(rows) == 3
        row_updates = []
        superseded_idx = 0
        for r in rows:
            if r.agreed:
                new_id = uuid.UUID("10000000-0000-4000-8000-000000000001")
            elif r.revoked_at is not None and r.granted_at is None:
                new_id = uuid.UUID("20000000-0000-4000-8000-000000000002")
            else:
                superseded_idx += 1
                new_id = uuid.UUID(f"20000000-0000-4000-8000-00000000001{superseded_idx}")
            row_updates.append((r.id, new_id))
        for old_id, new_id in row_updates:
            db.query(Consent).filter(Consent.id == old_id).update(
                {"id": new_id, "created_at": frozen_ts, "updated_at": frozen_ts},
                synchronize_session=False,
            )
        db.commit()

        db.expire_all()
        assert ConsentService.has_valid_consent(db, cand_regrant.id) is True
        latest_status = ConsentService.get_consent_status(db, cand_regrant)
        assert latest_status["status"] == "granted"
        assert latest_status["agreed"] is True

        # Sequence 2 (reverse): grant -> immediate withdraw remains deterministically revoked
        ConsentService.grant_consent(db, cand_revoked, policy_version=CURRENT_AI_CONSENT_POLICY_VERSION)
        ConsentService.withdraw_consent(db, cand_revoked)

        rev_rows = db.query(Consent).filter(Consent.user_id == cand_revoked.id).all()
        for r in rev_rows:
            r.created_at = frozen_ts
            r.updated_at = frozen_ts
        db.commit()

        db.expire_all()
        assert ConsentService.has_valid_consent(db, cand_revoked.id) is False
        with pytest.raises(ConsentRequiredError):
            ConsentService.require_valid_consent(db, cand_revoked.id)

        # Direct conflicting equal-timestamp ORM rows (no service mediation) fail closed cleanly
        cand_conflict, _ = _make_user(db, email="raw_conflict@test.com", role="candidate")
        db.add_all([
            Consent(
                id=uuid.UUID("e0000000-0000-4000-8000-000000000002"),
                user_id=cand_conflict.id,
                consent_type="third_party_ai_processing",
                agreed=True,
                policy_version=CURRENT_AI_CONSENT_POLICY_VERSION,
                granted_at=frozen_ts,
                revoked_at=None,
                created_at=frozen_ts,
                updated_at=frozen_ts,
            ),
            Consent(
                id=uuid.UUID("a0000000-0000-4000-8000-000000000001"),
                user_id=cand_conflict.id,
                consent_type="third_party_ai_processing",
                agreed=False,
                policy_version=CURRENT_AI_CONSENT_POLICY_VERSION,
                granted_at=None,
                revoked_at=frozen_ts,
                created_at=frozen_ts,
                updated_at=frozen_ts,
            ),
        ])
        db.commit()
        assert ConsentService.has_valid_consent(db, cand_conflict.id) is False


def test_b6_1_1_two_independent_sessions_observe_committed_withdrawal():
    """Fix B regression: A long-lived Session B with populated ORM identity_map
    (expire_on_commit=False, without expire_all()) immediately observes an independent
    Session A's committed consent withdrawal at the next transaction/read boundary.
    """
    from sqlalchemy.orm import sessionmaker
    from app.core.database import Base

    with tempfile.TemporaryDirectory() as tmpdir:
        db_url = f"sqlite:///{Path(tmpdir) / 'two_sessions_consent.db'}"
        engine = create_engine(db_url, connect_args={"check_same_thread": False})
        Base.metadata.create_all(bind=engine)
        SessionMaker = sessionmaker(autocommit=False, autoflush=False, expire_on_commit=False, bind=engine)

        sess_a = SessionMaker()
        sess_b = SessionMaker()
        try:
            cand = User(
                email="two_sess_cand@test.com",
                full_name="Two Session Cand",
                role="candidate",
                password_hash=hash_password("StrongPass@2026!"),
                is_verified=True,
                is_active=True,
            )
            sess_a.add(cand)
            sess_a.commit()
            ConsentService.grant_consent(sess_a, cand, policy_version=CURRENT_AI_CONSENT_POLICY_VERSION)

            # Session B loads candidate & consent into identity_map and closes its read tx
            # without calling expire_all() (simulating a reused worker session with expire_on_commit=False).
            cached_user = sess_b.query(User).filter(User.id == cand.id).first()
            cached_consent = ConsentService.get_latest_consent(sess_b, cand.id)
            assert cached_user is not None and cached_consent is not None
            assert cached_consent.agreed is True
            assert ConsentService.has_valid_consent(sess_b, cand.id) is True
            assert len(sess_b.identity_map) >= 2
            sess_b.commit()

            # Session A withdraws and commits in an independent connection
            cand_a = sess_a.query(User).filter(User.id == cand.id).first()
            ConsentService.withdraw_consent(sess_a, cand_a)
            assert cached_consent.agreed is True

            # Session B checks again WITHOUT calling expire_all() -> .populate_existing() refreshes identity_map
            # and observes the newly committed withdrawal row rather than stale cached_consent.
            assert ConsentService.has_valid_consent(sess_b, cand.id) is False
            latest_b = ConsentService.get_latest_consent(sess_b, cand.id)
            assert latest_b is not None and latest_b.agreed is False and latest_b.revoked_at is not None
            assert ConsentService.get_consent_status(sess_b, cached_user)["status"] == "withdrawn"
            with pytest.raises(ConsentRequiredError):
                ConsentService.require_valid_consent(sess_b, cand.id)
        finally:
            sess_a.close()
            sess_b.close()
            engine.dispose()


def test_b6_1_1_withdrawal_cleanup_job_states_redis_observability_and_isolation(
    client: TestClient, db: Session, caplog
):
    """Fixes C & D regression:
    - Cancels pending, processing, and retryable failed EmbeddingJobs (clearing next_retry_at & maxing retry_count).
    - Leaves other candidates' resumes/embeddings/jobs, JobSectionEmbeddings, Application, and Screening untouched.
    - Succeeds durably when Redis is offline or raises errors, reporting observable failed/partial status without PII.
    - Verifies repeated withdrawal is idempotent.
    """
    from datetime import datetime, timedelta, timezone
    import logging

    cand_a, tok_a = _make_user(db, email="cand_a_b611@test.com", role="candidate", full_name="Secret Candidate Name")
    cand_b, _ = _make_user(db, email="cand_b_b611@test.com", role="candidate", full_name="Other Candidate")
    rec, _ = _make_user(db, email="rec_b611@test.com", role="recruiter")
    org = Organization(name="CleanupOrg", slug=f"cleanup-org-{uuid.uuid4().hex[:6]}")
    db.add(org)
    db.flush()
    db.add(OrganizationMembership(organization_id=org.id, user_id=rec.id, role="recruiter"))

    job = Job(organization_id=org.id, created_by_user_id=rec.id, title="AI Systems", raw_description="Python", status="Active")
    db.add(job)
    db.flush()

    res_a1 = Resume(candidate_id=cand_a.id, filename="a1.pdf", file_type="pdf", file_size=100, storage_path="/tmp/a1.pdf")
    res_a2 = Resume(candidate_id=cand_a.id, filename="a2.pdf", file_type="pdf", file_size=100, storage_path="/tmp/a2.pdf", is_primary=False)
    res_b = Resume(candidate_id=cand_b.id, filename="b1.pdf", file_type="pdf", file_size=100, storage_path="/tmp/b1.pdf")
    db.add_all([res_a1, res_a2, res_b])
    db.flush()

    app_a = Application(job_id=job.id, candidate_id=cand_a.id, resume_id=res_a1.id, status="applied", ai_score=91.0)
    db.add(app_a)
    db.flush()
    screening_a = Screening(
        application_id=app_a.id, job_id=job.id, candidate_id=cand_a.id,
        overall_score=91.0, skills_score=90.0, experience_score=92.0, education_score=90.0,
        explanation="Preserved historical evaluation.",
    )
    db.add(screening_a)

    db.add_all([
        ResumeSectionEmbedding(resume_id=res_a1.id, section_type="skills", chunk_index=0, content_hash="ha1", embedding=[0.1] * 768),
        ResumeSectionEmbedding(resume_id=res_a2.id, section_type="skills", chunk_index=0, content_hash="ha2", embedding=[0.1] * 768),
        ResumeSectionEmbedding(resume_id=res_b.id, section_type="skills", chunk_index=0, content_hash="hb1", embedding=[0.2] * 768),
        JobSectionEmbedding(job_id=job.id, section_type="required_skills", chunk_index=0, content_hash="hj1", embedding=[0.3] * 768),
    ])

    future_retry = datetime.now(timezone.utc) + timedelta(minutes=10)
    job_pending = EmbeddingJob(target_type="resume", target_id=res_a1.id, job_status="pending", next_retry_at=future_retry)
    job_processing = EmbeddingJob(target_type="resume", target_id=res_a2.id, job_status="processing", next_retry_at=future_retry)
    job_retry_failed = EmbeddingJob(
        target_type="resume", target_id=res_a1.id, job_status="failed",
        retry_count=1, max_retries=3, next_retry_at=future_retry, last_error="Transient timeout",
    )
    job_other_cand = EmbeddingJob(
        target_type="resume", target_id=res_b.id, job_status="pending", next_retry_at=future_retry,
    )
    job_employer = EmbeddingJob(
        target_type="job", target_id=job.id, job_status="pending", next_retry_at=future_retry,
    )
    db.add_all([job_pending, job_processing, job_retry_failed, job_other_cand, job_employer])
    db.commit()

    hdrs = {"Authorization": f"Bearer {tok_a}"}
    assert client.post("/api/candidate/consent", headers=hdrs, json={
        "consentType": "third_party_ai_processing",
        "agreed": True,
        "policyVersion": CURRENT_AI_CONSENT_POLICY_VERSION,
    }).status_code == 200

    # 1. Withdraw while Redis cache scan fails (outage) -> DB cleanup succeeds & status == "failed"
    saved_redis = redis_manager.get_client()
    orig_scan_iter = saved_redis.scan_iter

    async def _full_fail_scan(match: str = "*", count: int = 100):
        raise ConnectionError("Simulated full Redis cache outage")
        yield  # pragma: no cover

    saved_redis.scan_iter = _full_fail_scan
    try:
        with caplog.at_level(logging.WARNING, logger="hiringwala"):
            w1 = client.post("/api/candidate/consent/withdraw", headers=hdrs)
    finally:
        saved_redis.scan_iter = orig_scan_iter

    assert w1.status_code == 200, w1.text
    w1_data = w1.json()["data"]
    assert w1_data["agreed"] is False
    assert w1_data["status"] == "withdrawn"
    assert w1_data["deleted_embeddings_count"] == 2
    assert w1_data["cancelled_jobs_count"] == 3
    assert w1_data["cache_invalidation"]["status"] == "failed"
    assert w1_data["cache_invalidation"]["succeeded"] is False
    assert w1_data["cache_invalidation"]["resumes_targeted"] == 2
    assert w1_data["cache_invalidation"]["resumes_failed"] == 2
    assert "Secret Candidate Name" not in caplog.text
    assert cand_a.email not in caplog.text

    # Also verify offline Redis client (_get_client() -> None) reports failed cleanly without raising
    orig_connect = redis_manager.connect

    async def _offline_connect(force: bool = False):
        return None

    redis_manager.set_client(None)
    redis_manager.connect = _offline_connect
    try:
        with caplog.at_level(logging.WARNING, logger="hiringwala"):
            offline_res = asyncio.run(ConsentService.invalidate_withdrawn_caches([res_a1.id, res_a2.id]))
    finally:
        redis_manager.connect = orig_connect
        redis_manager.set_client(saved_redis)
    assert offline_res["status"] == "failed"
    assert offline_res["succeeded"] is False
    assert offline_res["resumes_targeted"] == 2
    assert offline_res["resumes_failed"] == 2
    assert "Secret Candidate Name" not in caplog.text
    assert cand_a.email not in caplog.text

    db.expire_all()
    assert ConsentService.has_valid_consent(db, cand_a.id) is False
    for job_id_check in (job_pending.id, job_processing.id, job_retry_failed.id):
        row = db.query(EmbeddingJob).filter(EmbeddingJob.id == job_id_check).first()
        assert row.job_status == "failed"
        assert row.next_retry_at is None
        assert row.retry_count == row.max_retries
        assert "withdrawn" in row.last_error.lower()

    # Other candidate's resume/embeddings/jobs, job embeddings, Application, and Screening untouched
    assert db.query(ResumeSectionEmbedding).filter(ResumeSectionEmbedding.resume_id.in_([res_a1.id, res_a2.id])).count() == 0
    assert db.query(ResumeSectionEmbedding).filter(ResumeSectionEmbedding.resume_id == res_b.id).count() == 1
    assert db.query(JobSectionEmbedding).filter(JobSectionEmbedding.job_id == job.id).count() == 1
    assert db.query(EmbeddingJob).filter(EmbeddingJob.id == job_other_cand.id).first().job_status == "pending"
    assert db.query(EmbeddingJob).filter(EmbeddingJob.id == job_employer.id).first().job_status == "pending"
    assert db.query(Application).filter(Application.id == app_a.id).first().ai_score == 91.0
    assert db.query(Screening).filter(Screening.id == screening_a.id).first().overall_score == 91.0

    # 2. Repeated withdrawal with healthy Redis + real cached keys -> idempotent and reports partial/succeeded accurately
    asyncio.run(saved_redis.set(f"sem_match:{res_a1.id}:{job.id}:1", json.dumps({"semantic_score": 80}), ex=300))
    asyncio.run(saved_redis.set(f"sem_match:{res_a2.id}:{job.id}:1", json.dumps({"semantic_score": 82}), ex=300))

    # Simulate partial Redis failure on second resume key scan
    orig_scan_iter = saved_redis.scan_iter

    async def _partial_fail_scan(match: str = "*", count: int = 100):
        if str(res_a2.id) in match:
            raise ConnectionError("Simulated partial Redis outage")
        async for k in orig_scan_iter(match=match, count=count):
            yield k

    saved_redis.scan_iter = _partial_fail_scan
    try:
        w2 = client.post("/api/candidate/consent/withdraw", headers=hdrs)
    finally:
        saved_redis.scan_iter = orig_scan_iter

    assert w2.status_code == 200
    w2_data = w2.json()["data"]
    assert w2_data["agreed"] is False
    assert w2_data["deleted_embeddings_count"] == 0
    assert w2_data["cancelled_jobs_count"] == 0
    assert w2_data["cache_invalidation"]["status"] == "partial"
    assert w2_data["cache_invalidation"]["succeeded"] is False
    assert w2_data["cache_invalidation"]["resumes_invalidated"] == 1
    assert w2_data["cache_invalidation"]["resumes_failed"] == 1
    assert w2_data["cache_invalidation"]["keys_deleted"] == 1

    # Third withdrawal with healthy Redis cleans up the remaining cached key -> succeeded
    w3 = client.post("/api/candidate/consent/withdraw", headers=hdrs)
    assert w3.status_code == 200
    w3_data = w3.json()["data"]
    assert w3_data["cache_invalidation"]["status"] == "succeeded"
    assert w3_data["cache_invalidation"]["succeeded"] is True
    assert w3_data["cache_invalidation"]["keys_deleted"] == 1
    assert asyncio.run(saved_redis.get(f"sem_match:{res_a1.id}:{job.id}:1")) is None
    assert asyncio.run(saved_redis.get(f"sem_match:{res_a2.id}:{job.id}:1")) is None

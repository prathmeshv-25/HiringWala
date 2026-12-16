"""
B6.2 Regression Tests — Gemini-Only LLM Consent Enforcement, OpenAI Removal & Withdrawal Races.

Covers:
- OpenAI HTTP integration & configuration removal (and rejection if configured/requested).
- Policy v2.1 migration & invalidation of un-reconsented v2.0/v1.0 rows without deleting or rewriting history.
- Gemini consent gating across upload routes, retry/re-extraction routes, and lower-level llm_service.
- Local heuristic fallback when unconsented or when Gemini key/request is unavailable.
- Fail-closed behavior on DB outages, ambiguous/outdated consent, or owner vs requester mismatch.
- Race protections: withdrawal between retries, withdrawal before persistence, no open write tx during Gemini I/O.
- Job-only extraction (extract_job_from_text) preserved without candidate consent checks.
- Log sanitization (no raw resume text, PII, or API keys leaked on Gemini failures).
"""

import asyncio
import io
import json
import logging
import uuid
from fastapi.testclient import TestClient
import httpx
import pytest
from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.security import create_access_token, hash_password
from app.db.models.consent import Consent
from app.db.models.resume import Resume
from app.db.models.user import User
from app.services.consent import (
    AI_CONSENT_DISCLOSURE,
    CURRENT_AI_CONSENT_POLICY_VERSION,
    DEFAULT_AI_PROVIDER_SCOPE,
    ConsentRequiredError,
    ConsentService,
    ConsentVerificationError,
)
from app.services.llm import llm_service
from app.services.llm.extraction_schemas import ParsedCandidate, ParsedJob
from app.services.llm.llm_service import (
    UnsupportedLLMProviderError,
    extract_candidate_from_text,
    extract_job_from_text,
)


def _make_user(
    db: Session,
    *,
    email: str,
    role: str = "candidate",
    full_name: str = "B6.2 User",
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


def _make_pdf(text: str) -> bytes:
    return (
        f"%PDF-1.4\n1 0 obj\n<<>>\nendobj\n{text}\ntrailer\n<<>>\nstartxref\n0\n%%EOF\n"
    ).encode("utf-8")


class _RecordingAsyncClient:
    """Test double for httpx.AsyncClient recording all outbound URLs and returning scripted responses."""

    def __init__(self, responses: list[httpx.Response | Exception], calls: list[dict], hook=None):
        self._responses = responses
        self._calls = calls
        self._hook = hook

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def post(self, url: str, json=None, headers=None):
        idx = len(self._calls)
        self._calls.append({"url": url, "json": json, "headers": headers})
        if self._hook is not None:
            self._hook(idx, url, json)
        outcome = self._responses[idx] if idx < len(self._responses) else self._responses[-1]
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def _gemini_candidate_ok_response(skills: list[str], name: str = "Gemini Parsed Cand") -> httpx.Response:
    body = {
        "candidates": [
            {
                "content": {
                    "parts": [
                        {
                            "text": ParsedCandidate(
                                name=name,
                                skills=skills,
                                summary="Structured resume summary generated strictly by Google Gemini.",
                            ).model_dump_json()
                        }
                    ]
                }
            }
        ]
    }
    return httpx.Response(200, json=body)


def _gemini_job_ok_response(title: str = "Senior Platform Engineer") -> httpx.Response:
    body = {
        "candidates": [
            {
                "content": {
                    "parts": [
                        {
                            "text": ParsedJob(
                                title=title,
                                required_skills=["Python", "PostgreSQL"],
                                preferred_skills=["FastAPI"],
                                minimum_experience_years=4.0,
                            ).model_dump_json()
                        }
                    ]
                }
            }
        ]
    }
    return httpx.Response(200, json=body)


def test_b6_2_openai_removed_from_config_and_rejected_at_runtime(monkeypatch):
    """Verify OpenAI config is removed, unsupported providers fail validation,
    and no OpenAI HTTP request can ever be initiated.
    """
    assert not hasattr(Settings, "openai_api_key")
    assert "openai_api_key" not in Settings.model_fields
    assert DEFAULT_AI_PROVIDER_SCOPE == "gemini"
    assert CURRENT_AI_CONSENT_POLICY_VERSION == "2.1"
    assert AI_CONSENT_DISCLOSURE["providers"] == ["Google Gemini"]
    assert "OpenAI" not in AI_CONSENT_DISCLOSURE["summary"]

    default_settings = Settings(_env_file=None)
    assert default_settings.llm_model == "gemini-2.5-flash"

    for bad_provider in ("openai", "anthropic", "groq", "auto", "unknown_llm"):
        with pytest.raises(ValidationError):
            Settings(_env_file=None, llm_provider=bad_provider)

    calls: list[dict] = []
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda *a, **kw: _RecordingAsyncClient([], calls),
    )

    sample_text = "Jane Doe\njane@example.com\nSkills: Python, FastAPI, PostgreSQL over 5 years experience."
    for bad_provider in ("openai", "anthropic", "auto", "unknown"):
        monkeypatch.setattr(llm_service.settings, "llm_provider", bad_provider)
        with pytest.raises(UnsupportedLLMProviderError):
            asyncio.run(extract_candidate_from_text(sample_text))
        with pytest.raises(UnsupportedLLMProviderError):
            asyncio.run(extract_job_from_text("Backend Eng", "Build distributed Python APIs."))
        with pytest.raises(UnsupportedLLMProviderError):
            asyncio.run(extract_candidate_from_text(sample_text, provider=bad_provider))

    assert calls == []


def test_b6_2_historical_v20_and_v10_retained_and_require_explicit_v21_reconsent(db: Session):
    """Existing v1.0 and v2.0 consents (including provider_scope='gemini,openai') must fail closed under v2.1,
    must not be silently converted, and must remain intact when the candidate re-consents under v2.1.
    """
    cand_v20, _ = _make_user(db, email="v20_cand@test.com", role="candidate")
    cand_v10, _ = _make_user(db, email="v10_cand@test.com", role="candidate")

    row_v20 = Consent(
        user_id=cand_v20.id,
        consent_type="third_party_ai_processing",
        agreed=True,
        policy_version="2.0",
        provider_scope="gemini,openai",
    )
    row_v10 = Consent(
        user_id=cand_v10.id,
        consent_type="ai_screening",
        agreed=True,
        policy_version="1.0",
        provider_scope="gemini,openai",
    )
    db.add_all([row_v20, row_v10])
    db.commit()
    v20_id = row_v20.id
    v10_id = row_v10.id

    # Both v2.0 and v1.0 are insufficient under v2.1
    assert ConsentService.has_valid_consent(db, cand_v20.id, provider="gemini") is False
    assert ConsentService.has_valid_consent(db, cand_v10.id, provider="gemini") is False
    assert ConsentService.get_consent_status(db, cand_v20)["status"] == "outdated"
    assert ConsentService.get_consent_status(db, cand_v20)["outdated"] is True
    assert ConsentService.get_consent_status(db, cand_v20)["agreed"] is False
    assert ConsentService.get_consent_status(db, cand_v10)["status"] == "outdated"

    with pytest.raises(ConsentRequiredError):
        ConsentService.require_valid_consent(db, cand_v20.id, provider="gemini")

    # Explicit v2.1 grant authorizes Gemini ONLY, without deleting or rewriting historical v2.0 record
    status_v21 = ConsentService.grant_consent(
        db,
        cand_v20,
        policy_version=CURRENT_AI_CONSENT_POLICY_VERSION,
        provider_scope="gemini",
    )
    assert status_v21["status"] == "granted"
    assert status_v21["agreed"] is True
    assert status_v21["policy_version"] == "2.1"
    assert status_v21["provider_scope"] == "gemini"
    assert ConsentService.has_valid_consent(db, cand_v20.id, provider="gemini") is True
    assert ConsentService.has_valid_consent(db, cand_v20.id, provider="openai") is False

    db.expire_all()
    retained_v20 = db.query(Consent).filter(Consent.id == v20_id).first()
    retained_v10 = db.query(Consent).filter(Consent.id == v10_id).first()
    assert retained_v20 is not None
    assert retained_v20.policy_version == "2.0"
    assert retained_v20.agreed is True
    assert retained_v20.revoked_at is None
    assert retained_v20.provider_scope == "gemini,openai"
    assert retained_v10 is not None
    assert retained_v10.policy_version == "1.0"
    assert retained_v10.agreed is True

    # Malformed v2.1 record scoped only to 'openai' or 'all' must fail closed under Gemini-only policy
    cand_bad, _ = _make_user(db, email="bad_scope_v21@test.com", role="candidate")
    db.add(Consent(
        user_id=cand_bad.id,
        consent_type="third_party_ai_processing",
        agreed=True,
        policy_version="2.1",
        provider_scope="openai",
    ))
    db.commit()
    assert ConsentService.has_valid_consent(db, cand_bad.id, provider="gemini") is False
    assert ConsentService.has_valid_consent(db, cand_bad.id, provider="openai") is False


def test_b6_2_upload_without_consent_uses_local_heuristics_without_gemini_call(
    client: TestClient, db: Session, monkeypatch
):
    """Resume uploads without third-party AI consent succeed via local heuristic extraction,
    never invoke Gemini, never imply consent, and do not label output as Gemini-generated.
    """
    cand, tok = _make_user(db, email="no_consent_up@test.com", role="candidate")
    db.commit()

    calls: list[dict] = []
    monkeypatch.setattr(llm_service.settings, "llm_provider", "gemini")
    monkeypatch.setattr(llm_service.settings, "gemini_api_key", "fake-gemini-key")
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda *a, **kw: _RecordingAsyncClient([_gemini_candidate_ok_response(["GeminiSentinel"])], calls),
    )

    hdrs = {"Authorization": f"Bearer {tok}"}
    pdf_bytes = _make_pdf(
        "Alice Developer\nalice.dev@example.com\nPhone: +91 98765 43210\n"
        "Skills: Python, FastAPI, PostgreSQL, Docker\n4 years of experience."
    )

    # 1. Primary upload route (/api/resumes/upload)
    r1 = client.post(
        "/api/resumes/upload",
        headers=hdrs,
        files={"file": ("cv_primary.pdf", io.BytesIO(pdf_bytes), "application/pdf")},
    )
    assert r1.status_code == 201, r1.text
    d1 = r1.json()["data"]
    assert d1["ai_provider_used"] == "local_heuristic"
    assert d1["used_gemini"] is False
    assert "Python" in d1["skills"]
    assert "GeminiSentinel" not in d1["skills"]
    assert calls == []
    assert db.query(Consent).filter(Consent.user_id == cand.id).count() == 0

    # 2. Candidate upload route (/api/candidate/resume) + re-extract route
    r2 = client.post(
        "/api/candidate/resume",
        headers=hdrs,
        files={"file": ("cv_cand.pdf", io.BytesIO(pdf_bytes), "application/pdf")},
    )
    assert r2.status_code == 200, r2.text
    d2 = r2.json()["data"]
    assert d2["ai_provider_used"] == "local_heuristic"
    assert d2["used_gemini"] is False
    assert calls == []

    r3 = client.post(
        f"/api/candidate/resume/{d2['resume_id']}/re-extract",
        headers=hdrs,
    )
    assert r3.status_code == 200, r3.text
    d3 = r3.json()["data"]
    assert d3["ai_provider_used"] == "local_heuristic"
    assert d3["used_gemini"] is False
    assert calls == []


def test_b6_2_valid_v21_consent_enables_gemini_and_withdrawal_blocks_and_handles_failures(
    client: TestClient, db: Session, monkeypatch, caplog
):
    """Valid v2.1 consent enables Gemini extraction; missing key or Gemini failure falls back locally
    without leaking OpenAI, PII, or API keys; withdrawal immediately stops subsequent Gemini calls.
    """
    cand, tok = _make_user(db, email="consented_cand@test.com", role="candidate", full_name="PII Secret Person")
    rec, tok_rec = _make_user(db, email="rec_no_grant@test.com", role="recruiter")
    admin, tok_admin = _make_user(db, email="admin_self@test.com", role="admin")
    db.commit()

    # Non-candidate roles remain strictly blocked from consent endpoints
    assert client.post(
        "/api/candidate/consent",
        headers={"Authorization": f"Bearer {tok_rec}"},
        json={"consentType": "third_party_ai_processing", "agreed": True, "policyVersion": "2.1"},
    ).status_code == 403
    assert client.post(
        "/api/candidate/consent",
        headers={"Authorization": f"Bearer {tok_admin}"},
        json={"consentType": "third_party_ai_processing", "agreed": True, "policyVersion": "2.1"},
    ).status_code == 403

    hdrs = {"Authorization": f"Bearer {tok}"}
    assert client.post(
        "/api/candidate/consent",
        headers=hdrs,
        json={"consentType": "third_party_ai_processing", "agreed": True, "policyVersion": "2.1"},
    ).status_code == 200

    calls: list[dict] = []
    monkeypatch.setattr(llm_service.settings, "llm_provider", "gemini")
    monkeypatch.setattr(llm_service.settings, "gemini_api_key", "AIzaFakeSecretKey98765")
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda *a, **kw: _RecordingAsyncClient(
            [_gemini_candidate_ok_response(["Kubernetes", "GeminiVerifiedSkill"])],
            calls,
        ),
    )

    secret_pii = "SuperSecretResumePII_JohnDoe_999"
    pdf_bytes = _make_pdf(f"{secret_pii}\nSkills: Python\n5 years of experience in distributed backend services.")

    # 1. Consented upload calls Gemini once (zero OpenAI endpoints)
    up_ok = client.post(
        "/api/resumes/upload",
        headers=hdrs,
        files={"file": ("gemini_ok.pdf", io.BytesIO(pdf_bytes), "application/pdf")},
    )
    assert up_ok.status_code == 201, up_ok.text
    up_data = up_ok.json()["data"]
    assert up_data["ai_provider_used"] == "gemini"
    assert up_data["used_gemini"] is True
    assert "GeminiVerifiedSkill" in up_data["skills"]
    assert len(calls) == 1
    assert "generativelanguage.googleapis.com" in calls[0]["url"]
    assert "openai.com" not in calls[0]["url"]

    # 2. Gemini HTTP failure falls back locally (no OpenAI switch) and never logs PII or API key
    calls.clear()
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda *a, **kw: _RecordingAsyncClient(
            [
                httpx.Response(503, text=f"Upstream error key=AIzaFakeSecretKey98765 {secret_pii}"),
                httpx.Response(503, text="Retry failed"),
            ],
            calls,
        ),
    )
    with caplog.at_level(logging.WARNING, logger="hiringwala"):
        up_fail = client.post(
            "/api/resumes/upload",
            headers=hdrs,
            files={"file": ("gemini_fail.pdf", io.BytesIO(pdf_bytes), "application/pdf")},
        )
    assert up_fail.status_code == 201, up_fail.text
    fail_data = up_fail.json()["data"]
    assert fail_data["ai_provider_used"] == "local_heuristic"
    assert fail_data["used_gemini"] is False
    assert all("openai" not in c["url"] for c in calls)
    assert "AIzaFakeSecretKey98765" not in caplog.text
    assert secret_pii not in caplog.text

    # 3. Missing Gemini API key falls back locally even with consent
    calls.clear()
    monkeypatch.setattr(llm_service.settings, "gemini_api_key", None)
    up_nokey = client.post(
        "/api/candidate/resume",
        headers=hdrs,
        files={"file": ("no_key.pdf", io.BytesIO(pdf_bytes), "application/pdf")},
    )
    assert up_nokey.status_code == 200, up_nokey.text
    assert up_nokey.json()["data"]["used_gemini"] is False
    assert up_nokey.json()["data"]["ai_provider_used"] == "local_heuristic"
    assert calls == []

    # 4. Withdrawal blocks subsequent Gemini calls on retry/re-extract
    monkeypatch.setattr(llm_service.settings, "gemini_api_key", "AIzaFakeSecretKey98765")
    assert client.post("/api/candidate/consent/withdraw", headers=hdrs).status_code == 200
    re_after_wd = client.post(
        f"/api/candidate/resume/{up_nokey.json()['data']['resume_id']}/re-extract",
        headers=hdrs,
    )
    assert re_after_wd.status_code == 200
    assert re_after_wd.json()["data"]["used_gemini"] is False
    assert calls == []


def test_b6_2_lower_level_llm_bypass_db_outage_and_owner_check(db: Session, monkeypatch):
    """Lower-level extract_candidate_from_text cannot bypass consent; DB failures fail closed;
    candidate owner consent (not admin/requester) governs extraction.
    """
    cand_owner, _ = _make_user(db, email="owner_low@test.com", role="candidate")
    admin_actor, _ = _make_user(db, email="admin_actor@test.com", role="admin")
    # Inject a direct Consent row for admin_actor to verify requester/non-candidate consent is never accepted
    db.add(Consent(
        user_id=admin_actor.id,
        consent_type="third_party_ai_processing",
        agreed=True,
        policy_version="2.1",
        provider_scope="gemini",
    ))
    db.commit()

    calls: list[dict] = []
    monkeypatch.setattr(llm_service.settings, "llm_provider", "gemini")
    monkeypatch.setattr(llm_service.settings, "gemini_api_key", "fake-gemini-key")
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda *a, **kw: _RecordingAsyncClient([_gemini_candidate_ok_response(["BypassSkill"])], calls),
    )

    sample = "Resume text with enough characters for extraction verification and Python skills."

    # 1. Missing candidate consent with allow_local_fallback=False raises ConsentRequiredError (CANDIDATE_CONSENT_REQUIRED)
    with pytest.raises(ConsentRequiredError) as err_info:
        asyncio.run(
            extract_candidate_from_text(
                sample,
                db=db,
                candidate_id=cand_owner.id,
                allow_local_fallback=False,
            )
        )
    assert err_info.value.error_code == "CANDIDATE_CONSENT_REQUIRED"
    assert calls == []

    # 2. Admin requester ID never authorizes external processing
    with pytest.raises(ConsentRequiredError):
        asyncio.run(
            extract_candidate_from_text(
                sample,
                db=db,
                candidate_id=admin_actor.id,
                allow_local_fallback=False,
            )
        )
    assert calls == []

    # 3. Missing db session in Gemini mode fails closed with ConsentVerificationError
    with pytest.raises(ConsentVerificationError):
        asyncio.run(extract_candidate_from_text(sample))
    assert calls == []

    # 4. Database exception during consent verification fails closed (never falls back or calls Gemini)
    orig_query = db.query

    def _broken_query(*args, **kwargs):
        raise SQLAlchemyError("Simulated consent DB outage")

    db.query = _broken_query
    try:
        with pytest.raises(ConsentVerificationError):
            asyncio.run(
                extract_candidate_from_text(
                    sample,
                    db=db,
                    candidate_id=cand_owner.id,
                    allow_local_fallback=True,
                )
            )
        assert calls == []
    finally:
        db.query = orig_query


def test_b6_2_withdrawal_during_retries_and_before_persistence_and_write_tx_order(
    client: TestClient, db: Session, monkeypatch
):
    """Verifies:
    - Withdrawal after failed Gemini attempt 1 prevents retry attempt 2.
    - Withdrawal while Gemini request is in flight discards Gemini-derived output before DB persistence.
    - Existing resume is_primary flag is not mutated before Gemini external call completes.
    """
    cand, tok = _make_user(db, email="race_cand@test.com", role="candidate")
    ConsentService.grant_consent(db, cand, policy_version="2.1", provider_scope="gemini")
    hdrs = {"Authorization": f"Bearer {tok}"}

    sample_text = "Developer Resume\ndev.race@example.com\nSkills: Python\n6 years experience."

    # 1. Withdrawal between retry attempts stops second Gemini call
    retry_calls: list[dict] = []

    def _withdraw_after_first_attempt(idx, url, payload):
        if idx == 0:
            ConsentService.withdraw_consent(db, cand)

    monkeypatch.setattr(llm_service.settings, "llm_provider", "gemini")
    monkeypatch.setattr(llm_service.settings, "gemini_api_key", "fake-gemini-key")
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda *a, **kw: _RecordingAsyncClient(
            [httpx.Response(503, text="Temporary"), _gemini_candidate_ok_response(["ShouldNeverRetry"])],
            retry_calls,
            hook=_withdraw_after_first_attempt,
        ),
    )

    meta_retry: dict = {}
    res_retry = asyncio.run(
        extract_candidate_from_text(
            sample_text,
            db=db,
            candidate_id=cand.id,
            allow_local_fallback=True,
            extraction_meta=meta_retry,
        )
    )
    assert len(retry_calls) == 1  # Attempt 2 aborted after withdrawal!
    assert meta_retry["used_gemini"] is False
    assert meta_retry["discarded_due_to_withdrawal"] is True
    assert "ShouldNeverRetry" not in res_retry.skills

    # 2. Re-grant, seed existing primary resume, and withdraw DURING in-flight Gemini upload call
    ConsentService.grant_consent(db, cand, policy_version="2.1", provider_scope="gemini")
    old_res = Resume(
        candidate_id=cand.id,
        filename="old_primary.pdf",
        file_type="pdf",
        file_size=128,
        storage_path="local://storage/resumes/old_primary.pdf",
        storage_provider="local",
        is_primary=True,
    )
    db.add(old_res)
    db.commit()
    old_res_id = old_res.id

    observed_primary_during_call: list[bool] = []
    race_calls: list[dict] = []

    def _withdraw_in_flight(idx, url, payload):
        # Verify prior primary resume row was NOT prematurely updated while Gemini is in-flight
        current_old = db.query(Resume).filter(Resume.id == old_res_id).first()
        observed_primary_during_call.append(bool(current_old.is_primary))
        ConsentService.withdraw_consent(db, cand)

    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda *a, **kw: _RecordingAsyncClient(
            [_gemini_candidate_ok_response(["UnauthorizedGeminiSkill"], name="Unauthorized Gemini Name")],
            race_calls,
            hook=_withdraw_in_flight,
        ),
    )

    up_race = client.post(
        "/api/candidate/resume",
        headers=hdrs,
        files={"file": ("race_cv.pdf", io.BytesIO(_make_pdf(sample_text)), "application/pdf")},
    )
    assert up_race.status_code == 200, up_race.text
    race_data = up_race.json()["data"]
    assert observed_primary_during_call == [True]
    assert race_data["used_gemini"] is False
    assert race_data["ai_provider_used"] == "local_heuristic"
    assert "UnauthorizedGeminiSkill" not in race_data["skills"]

    saved_resume = db.query(Resume).filter(Resume.id == uuid.UUID(race_data["resume_id"])).first()
    parsed_saved = json.loads(saved_resume.parsed_data)
    assert "UnauthorizedGeminiSkill" not in parsed_saved.get("skills", [])
    assert parsed_saved.get("name") != "Unauthorized Gemini Name"

    # 3. With allow_local_fallback=False, withdrawal during in-flight Gemini raises ConsentRequiredError before returning
    ConsentService.grant_consent(db, cand, policy_version="2.1", provider_scope="gemini")
    strict_calls: list[dict] = []
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda *a, **kw: _RecordingAsyncClient(
            [_gemini_candidate_ok_response(["StrictBlocked"])],
            strict_calls,
            hook=lambda idx, url, payload: ConsentService.withdraw_consent(db, cand),
        ),
    )
    with pytest.raises(ConsentRequiredError):
        asyncio.run(
            extract_candidate_from_text(
                sample_text,
                db=db,
                candidate_id=cand.id,
                allow_local_fallback=False,
            )
        )


def test_b6_2_job_extraction_unaffected_by_candidate_consent(monkeypatch):
    """Job-only extraction works without candidate consent (both Gemini and heuristic fallback)."""
    calls: list[dict] = []
    monkeypatch.setattr(llm_service.settings, "llm_provider", "gemini")
    monkeypatch.setattr(llm_service.settings, "gemini_api_key", "fake-gemini-key")
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda *a, **kw: _RecordingAsyncClient([_gemini_job_ok_response()], calls),
    )

    job_parsed = asyncio.run(
        extract_job_from_text(
            title="Senior Platform Engineer",
            description="Design distributed systems with Python, FastAPI, and PostgreSQL.",
            skills_required="Python, PostgreSQL",
        )
    )
    assert len(calls) == 1
    assert "generativelanguage.googleapis.com" in calls[0]["url"]
    assert job_parsed.title == "Senior Platform Engineer"
    assert "Python" in job_parsed.required_skills

    # Heuristic fallback still works when Gemini key is absent
    monkeypatch.setattr(llm_service.settings, "gemini_api_key", None)
    monkeypatch.setattr(llm_service.settings, "llm_provider", "heuristic")
    job_heur = asyncio.run(
        extract_job_from_text(
            title="Backend Developer",
            description="Requires 3+ years Python and Docker.",
            skills_required="Python, Docker",
        )
    )
    assert job_heur.title == "Backend Developer"
    assert "Python" in job_heur.required_skills


def test_b6_2_http_upload_rejects_openai_provider_and_fails_closed_on_consent_db_outage(
    client: TestClient, db: Session, monkeypatch
):
    """HTTP upload endpoints return safe 400 UNSUPPORTED_LLM_PROVIDER for openai config
    and safe 503 CONSENT_VERIFICATION_FAILED when consent DB lookup fails (never calling external AI).
    """
    cand, tok = _make_user(db, email="http_guard_b62@test.com", role="candidate")
    db.commit()
    hdrs = {"Authorization": f"Bearer {tok}"}
    pdf_bytes = _make_pdf("Alex Engineer\nSkills: Python, FastAPI, PostgreSQL\n5 years experience.")

    calls: list[dict] = []
    monkeypatch.setattr(llm_service.settings, "gemini_api_key", "fake-gemini-key")
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda *a, **kw: _RecordingAsyncClient([_gemini_candidate_ok_response(["ShouldNeverCall"])], calls),
    )

    # 1. OpenAI provider configured at runtime -> HTTP 400 UNSUPPORTED_LLM_PROVIDER
    monkeypatch.setattr(llm_service.settings, "llm_provider", "openai")
    r_openai = client.post(
        "/api/resumes/upload",
        headers=hdrs,
        files={"file": ("openai_reject.pdf", io.BytesIO(pdf_bytes), "application/pdf")},
    )
    assert r_openai.status_code == 400, r_openai.text
    assert r_openai.json()["error_code"] == "UNSUPPORTED_LLM_PROVIDER"
    assert calls == []

    # 2. Consent DB lookup error during Gemini-mode upload -> HTTP 503 CONSENT_VERIFICATION_FAILED
    monkeypatch.setattr(llm_service.settings, "llm_provider", "gemini")

    def _db_down(*args, **kwargs):
        return False, "verification_failed"

    monkeypatch.setattr(ConsentService, "check_consent_with_reason", classmethod(lambda cls, *a, **kw: _db_down()))
    r_db_down = client.post(
        "/api/candidate/resume",
        headers=hdrs,
        files={"file": ("db_down.pdf", io.BytesIO(pdf_bytes), "application/pdf")},
    )
    assert r_db_down.status_code == 503, r_db_down.text
    assert r_db_down.json()["error_code"] == "CONSENT_VERIFICATION_FAILED"
    assert calls == []

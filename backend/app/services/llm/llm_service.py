from contextvars import ContextVar
import json
import logging
from typing import Any
import uuid
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.services.consent import (
    ConsentRequiredError,
    ConsentService,
    ConsentVerificationError,
)
from app.services.llm.extraction_schemas import ParsedCandidate, ParsedJob
from app.services.llm.heuristics import extract_candidate_heuristics, extract_job_heuristics

logger = logging.getLogger("hiringwala.llm")
settings = get_settings()

SUPPORTED_LLM_PROVIDERS = frozenset({"gemini", "heuristic", "mock"})
_RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})
_gemini_retryable_failure: ContextVar[bool] = ContextVar("_gemini_retryable_failure", default=False)


class UnsupportedLLMProviderError(ValueError):
    """Raised when an unapproved external LLM provider (e.g. OpenAI) is configured or requested."""


def resolve_llm_provider(provider: str | None = None) -> str:
    """Validates and resolves the active LLM provider under Gemini-only policy."""
    raw = provider if provider is not None else getattr(settings, "llm_provider", "heuristic")
    normalized = str(raw or "").strip().lower()
    if normalized not in SUPPORTED_LLM_PROVIDERS:
        raise UnsupportedLLMProviderError(
            f"Unsupported LLM provider '{raw}'. Only 'gemini', 'heuristic', or 'mock' are permitted."
        )
    return normalized


def _set_extraction_meta(
    extraction_meta: dict[str, Any] | None,
    *,
    ai_provider_used: str,
    used_gemini: bool,
    consent_checked: bool,
    consent_reason: str | None = None,
    discarded_due_to_withdrawal: bool = False,
) -> None:
    if extraction_meta is None:
        return
    extraction_meta.update({
        "ai_provider_used": ai_provider_used,
        "used_gemini": used_gemini,
        "consent_checked": consent_checked,
        "consent_reason": consent_reason,
        "discarded_due_to_withdrawal": discarded_due_to_withdrawal,
    })


async def _extract_candidate_gemini(raw_text: str, api_key: str, model: str) -> ParsedCandidate | None:
    """Extract candidate profile fields using Google Gemini generateContent API."""
    prompt = (
        "You are an expert HR resume parser and technical recruiter.\n"
        "Extract structured candidate information from the resume text into valid JSON matching these keys:\n"
        "- name: full name (string)\n"
        "- email: email address (string or null)\n"
        "- phone: phone number (string or null)\n"
        "- total_experience_years: total professional experience in years as float (float or null)\n"
        "- education_summary: highest degree / education summary (string or null)\n"
        "- skills: list of technical and professional skills (list of strings)\n"
        "- summary: brief 1-2 sentence professional summary (string or null)\n"
        "- location: candidate city/state/country (string or null)\n"
        "- work_authorization: work authorization status if stated (string or null)\n"
        "- college: university or college name (string or null)\n"
        "- degree: degree name e.g. B.Tech, BS, MS (string or null)\n"
        "- graduation_year: graduation year as integer (int or null)\n"
        "- experience_entries: list of objects with title, company, location, startDate, endDate, description\n"
        "- project_entries: list of objects with title, description, techStack, repoUrl\n"
        "- certifications: list of certificate titles/names (list of strings)\n"
        "- linkedin_url: LinkedIn URL if present (string or null)\n"
        "- github_url: GitHub URL if present (string or null)\n"
        "- portfolio_url: Portfolio or website URL if present (string or null)\n\n"
        f"Resume Text:\n{raw_text[:8000]}"
    )
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "responseMimeType": "application/json",
        },
    }

    try:
        import httpx
        async with httpx.AsyncClient(timeout=45.0) as client:
            res = await client.post(url, json=payload)
            if res.status_code == 200:
                _gemini_retryable_failure.set(False)
                data = res.json()["candidates"][0]["content"]["parts"][0]["text"]
                return ParsedCandidate.model_validate_json(data)
            _gemini_retryable_failure.set(res.status_code in _RETRYABLE_STATUS_CODES)
            logger.warning("Gemini candidate extraction failed with status %s.", res.status_code)
    except ImportError:
        import asyncio
        import urllib.request

        def _call_urllib():
            req = urllib.request.Request(
                url,
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(req, timeout=45) as resp:
                result = json.loads(resp.read().decode("utf-8"))
                text = result["candidates"][0]["content"]["parts"][0]["text"]
                return ParsedCandidate.model_validate_json(text)

        try:
            _gemini_retryable_failure.set(False)
            return await asyncio.to_thread(_call_urllib)
        except Exception as exc:
            _gemini_retryable_failure.set(True)
            logger.warning("Gemini candidate urllib fallback failed: %s", type(exc).__name__)
    except Exception as exc:
        _gemini_retryable_failure.set(True)
        logger.warning("Gemini candidate extraction exception: %s", type(exc).__name__)

    return None


async def _extract_job_gemini(title: str, description: str, skills_required: str | None, api_key: str, model: str) -> ParsedJob | None:
    """Extract structured job requirements using Google Gemini generateContent API."""
    prompt = (
        "You are an expert technical recruiter.\n"
        "Extract structured job requirements into valid JSON matching these keys:\n"
        "- title: job title (string)\n"
        "- required_skills: mandatory skills (list of strings)\n"
        "- preferred_skills: nice-to-have skills (list of strings)\n"
        "- minimum_experience_years: minimum required experience in years as float (float or null)\n"
        "- education_requirement: required education level (string or null)\n"
        "- responsibilities: key responsibilities summary (string or null)\n"
        "- qualifications: key qualifications summary (string or null)\n\n"
        f"Job Title: {title}\n"
        f"Additional Required Skills: {skills_required or 'N/A'}\n"
        f"Job Description:\n{description[:6000]}"
    )
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "responseMimeType": "application/json",
        },
    }

    try:
        import httpx
        async with httpx.AsyncClient(timeout=45.0) as client:
            res = await client.post(url, json=payload)
            if res.status_code == 200:
                data = res.json()["candidates"][0]["content"]["parts"][0]["text"]
                return ParsedJob.model_validate_json(data)
            logger.warning("Gemini job extraction failed with status %s.", res.status_code)
    except ImportError:
        import asyncio
        import urllib.request

        def _call_urllib():
            req = urllib.request.Request(
                url,
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(req, timeout=45) as resp:
                result = json.loads(resp.read().decode("utf-8"))
                text = result["candidates"][0]["content"]["parts"][0]["text"]
                return ParsedJob.model_validate_json(text)

        try:
            return await asyncio.to_thread(_call_urllib)
        except Exception as exc:
            logger.warning("Gemini job urllib fallback failed: %s", type(exc).__name__)
    except Exception as exc:
        logger.warning("Gemini job extraction exception: %s", type(exc).__name__)

    return None


async def extract_candidate_from_text(
    raw_text: str,
    *,
    db: Session | None = None,
    candidate_id: uuid.UUID | str | None = None,
    provider: str | None = None,
    allow_local_fallback: bool = True,
    max_gemini_attempts: int = 2,
    extraction_meta: dict[str, Any] | None = None,
) -> ParsedCandidate:
    """Extracts candidate profile fields using consent-gated Google Gemini or local heuristics.

    Never calls OpenAI or other unapproved external providers and never switches providers automatically.
    """
    resolved_provider = resolve_llm_provider(provider)

    if not raw_text or len(raw_text.strip()) < 20:
        _set_extraction_meta(
            extraction_meta,
            ai_provider_used="local_heuristic",
            used_gemini=False,
            consent_checked=False,
        )
        return ParsedCandidate()

    if resolved_provider in ("heuristic", "mock"):
        if not allow_local_fallback:
            raise ConsentRequiredError(
                "External Gemini processing is not active for local-only extraction.",
                provider="gemini",
            )
        _set_extraction_meta(
            extraction_meta,
            ai_provider_used="local_heuristic",
            used_gemini=False,
            consent_checked=False,
        )
        return extract_candidate_heuristics(raw_text)

    # External LLM path (Google Gemini only): enforce fail-closed consent before any outbound call.
    def _end_clean_read_tx_or_fail() -> None:
        if not ConsentService.end_clean_read_transaction(db, fail_on_error=True, fail_on_dirty=True):
            raise ConsentVerificationError()

    _end_clean_read_tx_or_fail()
    allowed_pre, reason_pre = ConsentService.check_consent_with_reason(
        db,
        candidate_id,
        provider="gemini",
    )
    if reason_pre == "verification_failed":
        raise ConsentVerificationError()
    _end_clean_read_tx_or_fail()
    if not allowed_pre:
        if not allow_local_fallback:
            raise ConsentRequiredError(
                f"Candidate consent 'third_party_ai_processing' is not active ({reason_pre}).",
                provider="gemini",
            )
        _set_extraction_meta(
            extraction_meta,
            ai_provider_used="local_heuristic",
            used_gemini=False,
            consent_checked=True,
            consent_reason=reason_pre,
        )
        return extract_candidate_heuristics(raw_text)

    if not settings.gemini_api_key:
        _set_extraction_meta(
            extraction_meta,
            ai_provider_used="local_heuristic",
            used_gemini=False,
            consent_checked=True,
            consent_reason="granted",
        )
        return extract_candidate_heuristics(raw_text)

    model = settings.llm_model or "gemini-2.5-flash"
    attempts = max(1, min(max_gemini_attempts, 3))
    parsed: ParsedCandidate | None = None

    for attempt_idx in range(attempts):
        if attempt_idx > 0:
            _end_clean_read_tx_or_fail()
            allowed_retry, reason_retry = ConsentService.check_consent_with_reason(
                db,
                candidate_id,
                provider="gemini",
            )
            if reason_retry == "verification_failed":
                raise ConsentVerificationError()
            _end_clean_read_tx_or_fail()
            if not allowed_retry:
                if not allow_local_fallback:
                    raise ConsentRequiredError(
                        f"Candidate consent 'third_party_ai_processing' is not active ({reason_retry}).",
                        provider="gemini",
                    )
                _set_extraction_meta(
                    extraction_meta,
                    ai_provider_used="local_heuristic",
                    used_gemini=False,
                    consent_checked=True,
                    consent_reason=reason_retry,
                    discarded_due_to_withdrawal=True,
                )
                return extract_candidate_heuristics(raw_text)

        token = _gemini_retryable_failure.set(False)
        try:
            parsed = await _extract_candidate_gemini(
                raw_text=raw_text,
                api_key=settings.gemini_api_key,
                model=model,
            )
            should_retry = _gemini_retryable_failure.get()
        finally:
            _gemini_retryable_failure.reset(token)

        if parsed is not None or not should_retry:
            break

    if parsed is not None:
        # Recheck consent after external Gemini response before allowing AI-derived persistence
        _end_clean_read_tx_or_fail()
        allowed_post, reason_post = ConsentService.check_consent_with_reason(
            db,
            candidate_id,
            provider="gemini",
        )
        if reason_post == "verification_failed":
            raise ConsentVerificationError()
        _end_clean_read_tx_or_fail()
        if not allowed_post:
            if not allow_local_fallback:
                raise ConsentRequiredError(
                    f"Candidate consent 'third_party_ai_processing' is not active ({reason_post}).",
                    provider="gemini",
                )
            _set_extraction_meta(
                extraction_meta,
                ai_provider_used="local_heuristic",
                used_gemini=False,
                consent_checked=True,
                consent_reason=reason_post,
                discarded_due_to_withdrawal=True,
            )
            return extract_candidate_heuristics(raw_text)

        _set_extraction_meta(
            extraction_meta,
            ai_provider_used="gemini",
            used_gemini=True,
            consent_checked=True,
            consent_reason="granted",
        )
        return parsed

    _set_extraction_meta(
        extraction_meta,
        ai_provider_used="local_heuristic",
        used_gemini=False,
        consent_checked=True,
        consent_reason="granted",
    )
    return extract_candidate_heuristics(raw_text)


async def extract_job_from_text(
    title: str,
    description: str,
    skills_required: str | None = None,
    *,
    provider: str | None = None,
) -> ParsedJob:
    """Extracts job requirement fields using configured Gemini provider or local heuristics."""
    resolved_provider = resolve_llm_provider(provider)
    if resolved_provider == "gemini" and settings.gemini_api_key:
        parsed = await _extract_job_gemini(
            title=title,
            description=description,
            skills_required=skills_required,
            api_key=settings.gemini_api_key,
            model=settings.llm_model or "gemini-2.5-flash",
        )
        if parsed:
            return parsed

    return extract_job_heuristics(title, description, skills_required)


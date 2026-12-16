from dataclasses import dataclass, field
from app.core.config import get_settings
from app.services.scoring.eligibility_checker import EligibilityResult, check_eligibility
from app.services.scoring.skill_matcher import SkillMatch, calculate_skills_score, match_skills
from app.services.scoring.experience_matcher import calculate_experience_score
from app.services.scoring.education_matcher import calculate_education_score
from app.services.scoring.semantic_matcher import compute_semantic_score


@dataclass
class ThreeLayerScreeningOutcome:
    overall_score: float
    skills_score: float
    experience_score: float
    education_score: float
    semantic_score: float
    raw_cosine_similarity: float
    eligibility_passed: bool
    eligibility_reasons: list[str]
    extraction_confidence: float
    needs_human_review: bool
    human_review_reasons: list[str]
    skill_matches: list[SkillMatch]
    strengths: list[str]
    gaps: list[str]
    explanation: str
    ai_recommendation: str
    recommendation_badge: str
    requires_hr_approval: bool = True  # Always requires human approval!
    embedding_semantic_score: float | None = None
    embedding_cosine_similarity: float | None = None
    embedding_section_scores: dict[str, float] = field(default_factory=dict)
    embedding_evidence_sections: list[dict] = field(default_factory=list)
    embedding_status: str = "disabled"
    semantic_mode: str = "shadow"


def screen_candidate_three_layer(
    candidate_skills: list[str],
    required_skills: list[str],
    candidate_experience_years: float | None,
    required_experience_years: float | None,
    candidate_education: str | None,
    required_education: str | None,
    candidate_work_auth: str | None = None,
    required_work_auth: str | None = None,
    candidate_location: str | None = None,
    job_location: str | None = None,
    resume_raw_text: str | None = None,
    job_description: str | None = None,
    extraction_confidence: float = 1.0,
    mandatory_skills: list[str] | None = None,
    embedding_match: dict | None = None,
) -> ThreeLayerScreeningOutcome:
    settings = get_settings()

    if getattr(settings, "semantic_matching_enabled", False):
        semantic_mode = "active"
    elif getattr(settings, "semantic_matching_shadow_mode", True):
        semantic_mode = "shadow"
    else:
        semantic_mode = "legacy"

    emb_score: float | None = None
    emb_cosine: float | None = None
    emb_sections: dict[str, float] = {}
    emb_evidence: list[dict] = []
    emb_status = "unavailable"

    if embedding_match:
        emb_score = embedding_match.get("semantic_score")
        emb_cosine = embedding_match.get("raw_cosine_similarity")
        emb_sections = embedding_match.get("section_scores", {})
        emb_evidence = embedding_match.get("evidence_sections", [])
        emb_status = embedding_match.get("embedding_status", "completed")
    elif not getattr(settings, "embedding_enabled", True):
        emb_status = "disabled"

    # ── Missing Job Requirements Safe Fallback ────────────────────────────
    # A job with missing requirements must NOT automatically receive an artificially high score.
    has_requirements = bool(
        required_skills
        or (required_experience_years is not None and required_experience_years > 0)
        or required_education
        or (job_description and len(job_description.strip()) > 20)
    )

    if not has_requirements:
        return ThreeLayerScreeningOutcome(
            overall_score=0.0,
            skills_score=0.0,
            experience_score=0.0,
            education_score=0.0,
            semantic_score=0.0,
            raw_cosine_similarity=0.0,
            eligibility_passed=True,
            eligibility_reasons=["Job posting has insufficient requirements defined for automated scoring."],
            extraction_confidence=extraction_confidence,
            needs_human_review=True,
            human_review_reasons=["Job posting lacks defined requirements (skills, experience, or description). Candidate must be manually evaluated."],
            skill_matches=[],
            strengths=["Candidate profile recorded."],
            gaps=["Job requirements not specified."],
            explanation="Automated scoring unavailable: Job posting lacks required skills, experience thresholds, or description.",
            ai_recommendation="Insufficient Job Data — Manual Review Required",
            recommendation_badge="warning",
            requires_hr_approval=True,
            embedding_semantic_score=None,
            embedding_cosine_similarity=None,
            embedding_section_scores={},
            embedding_evidence_sections=[],
            embedding_status=emb_status,
            semantic_mode=semantic_mode,
        )

    # ── Layer 2: Skills, Experience, Education Match ──────────────────────
    skill_matches = match_skills(candidate_skills, required_skills, resume_raw_text)
    skills_score = calculate_skills_score(skill_matches)

    experience_score, exp_explanation = calculate_experience_score(
        candidate_experience_years, required_experience_years
    )
    education_score, edu_explanation = calculate_education_score(
        candidate_education, required_education
    )

    other_score = 90.0

    # ── Layer 3: Textual & Semantic Similarity ────────────────────────────
    # Compute legacy TF-IDF cosine similarity as textual similarity signal
    legacy_semantic_score, legacy_raw_cosine, _ = compute_semantic_score(
        resume_raw_text, f"{job_description or ''} {' '.join(required_skills)}"
    )

    # ── Layer 1: Deterministic Eligibility Checks ─────────────────────────
    matched_skill_names = {m.skill.lower() for m in skill_matches if m.match_type == "matched"}
    eligibility: EligibilityResult = check_eligibility(
        candidate_work_auth=candidate_work_auth,
        job_required_work_auth=required_work_auth,
        candidate_location=candidate_location,
        job_location=job_location,
        candidate_experience_years=candidate_experience_years,
        job_minimum_experience_years=required_experience_years,
        matched_skills=matched_skill_names,
        mandatory_skills=mandatory_skills,  # Evaluates ALL explicitly mandatory requirements
    )

    # ── Weighted Overall Score ───────────────────────────────────────────
    # Weights: skills (40%), experience (30%), education (20%), other (10%)
    base_match = (
        skills_score * settings.skills_weight
        + experience_score * settings.experience_weight
        + education_score * settings.education_weight
        + other_score * settings.other_weight
    )

    if semantic_mode == "active" and emb_score is not None and emb_status == "completed":
        max_adj = getattr(settings, "semantic_score_adjustment_max", 5.0)
        semantic_calibration = max(-max_adj, min(max_adj, (emb_score - 70.0) * 0.08))
        overall_score = round(max(10.0, min(100.0, base_match + semantic_calibration)), 1)
        chosen_semantic_score = emb_score
        chosen_cosine = emb_cosine if emb_cosine is not None else 0.0
    else:
        # Shadow or legacy mode: strictly preserve existing scoring behavior
        semantic_calibration = (legacy_semantic_score - 70.0) * 0.08
        overall_score = round(max(10.0, min(100.0, base_match + semantic_calibration)), 1)
        chosen_semantic_score = legacy_semantic_score
        chosen_cosine = legacy_raw_cosine

    # If candidate failed an explicit mandatory requirement, prevent compensation via unrelated points
    if not eligibility.passed:
        overall_score = min(overall_score, 35.0)

    # ── Human Review Signals ──────────────────────────────────────────────
    needs_review = eligibility.flagged_for_review or (not eligibility.passed) or extraction_confidence < 0.65
    human_review_reasons: list[str] = []

    if extraction_confidence < 0.65:
        human_review_reasons.append(
            f"Low OCR/extraction confidence ({int(extraction_confidence * 100)}%): Document contains formatting or scanning noise that merits human eyes."
        )

    if eligibility.flagged_for_review or not eligibility.passed:
        human_review_reasons.extend(eligibility.reasons)

    if skills_score < 50.0 and required_skills:
        human_review_reasons.append("Significant skills gap identified against stated requirements.")

    # ── Strengths & Gaps Summaries ───────────────────────────────────────
    strengths: list[str] = []
    gaps: list[str] = []

    matched_list = [m.skill for m in skill_matches if m.match_type == "matched"]
    partial_list = [m.skill for m in skill_matches if m.match_type == "partial"]
    missing_list = [m.skill for m in skill_matches if m.match_type == "missing"]

    if matched_list:
        strengths.append(f"Strong verified alignment on core skills: {', '.join(matched_list[:5])}.")
    if partial_list:
        strengths.append(f"Related competencies identified: {', '.join(partial_list[:3])}.")
    if experience_score >= 100.0:
        strengths.append(exp_explanation)
    if education_score >= 100.0:
        strengths.append(edu_explanation)
    if emb_score is not None and emb_score >= 75.0:
        strengths.append("High semantic contextual alignment between candidate background and job requirements.")
    elif legacy_semantic_score >= 75.0:
        strengths.append("High textual domain overlap between candidate background and job responsibilities.")

    if missing_list:
        gaps.append(f"No direct evidence found for: {', '.join(missing_list[:4])}.")
    if experience_score < 100.0:
        gaps.append(exp_explanation)
    if education_score < 100.0:
        gaps.append(edu_explanation)

    if not strengths:
        strengths.append("Candidate background aligns with introductory level for role.")
    if not gaps:
        gaps.append("Candidate satisfies all primary criteria without material gaps.")

    # ── AI Recommendation Badge (Always requires human confirmation) ─────
    if not eligibility.passed:
        ai_recommendation = "Ineligible — Failed Mandatory Requirements"
        recommendation_badge = "danger"
    elif overall_score >= 82.0 and not needs_review:
        ai_recommendation = "Top Candidate — Priority Shortlist for Interview"
        recommendation_badge = "success"
    elif overall_score >= 70.0:
        ai_recommendation = "Good Fit — Recommended for Human Review & Interview"
        recommendation_badge = "teal"
    elif overall_score >= 50.0:
        ai_recommendation = "Moderate Fit — Consider for Secondary Round"
        recommendation_badge = "warning"
    else:
        ai_recommendation = "Low Match Score — Optional Review"
        recommendation_badge = "danger"

    semantic_desc = f"Semantic fit ({chosen_semantic_score}%)" if semantic_mode == "active" else f"Textual similarity ({legacy_semantic_score}%)"
    explanation = (
        f"Three-layer score composite: Skills match ({skills_score}%), Experience ({experience_score}%), "
        f"Education ({education_score}%), {semantic_desc}. "
        f"{'Eligible' if eligibility.passed else 'Flagged for eligibility review'}. "
        "AI output is advisory; human hiring manager retains full decision sovereignty."
    )
    if semantic_mode == "shadow" and emb_score is not None:
        explanation += f" [Shadow semantic embedding score: {emb_score}%, cosine: {emb_cosine}]"

    return ThreeLayerScreeningOutcome(
        overall_score=overall_score,
        skills_score=skills_score,
        experience_score=experience_score,
        education_score=education_score,
        semantic_score=chosen_semantic_score,
        raw_cosine_similarity=chosen_cosine,
        eligibility_passed=eligibility.passed,
        eligibility_reasons=eligibility.reasons,
        extraction_confidence=extraction_confidence,
        needs_human_review=needs_review,
        human_review_reasons=human_review_reasons,
        skill_matches=skill_matches,
        strengths=strengths,
        gaps=gaps,
        explanation=explanation,
        ai_recommendation=ai_recommendation,
        recommendation_badge=recommendation_badge,
        requires_hr_approval=True,
        embedding_semantic_score=emb_score,
        embedding_cosine_similarity=emb_cosine,
        embedding_section_scores=emb_sections,
        embedding_evidence_sections=emb_evidence,
        embedding_status=emb_status,
        semantic_mode=semantic_mode,
    )

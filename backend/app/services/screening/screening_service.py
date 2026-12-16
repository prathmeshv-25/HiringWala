import asyncio
import concurrent.futures
import json
import logging
import uuid
from sqlalchemy.orm import Session

from app.db.models.application import Application
from app.db.models.screening import Screening, ScreeningSkillResult
from app.db.models.skill import Skill
from app.services.scoring.scorer import screen_candidate_three_layer, ThreeLayerScreeningOutcome
from app.services.audit.audit_service import record_audit_log

logger = logging.getLogger("hiringwala.screening")


def _safe_get_semantic_match(
    db: Session, resume_id: uuid.UUID | None, job_id: uuid.UUID | None
) -> dict | None:
    if not resume_id or not job_id:
        return None
    try:
        from app.services.semantic_matching_service import semantic_matching_service

        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None

        if loop and loop.is_running():
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
                return executor.submit(
                    asyncio.run,
                    semantic_matching_service.match_resume_to_job(db, resume_id, job_id),
                ).result()
        else:
            return asyncio.run(semantic_matching_service.match_resume_to_job(db, resume_id, job_id))
    except Exception as exc:
        logger.debug("Safe semantic match evaluation skipped or failed: %s", exc)
        return None


def parse_job_skills(skills_text: str | None) -> list[str]:
    if not skills_text:
        return []
    return [s.strip() for s in skills_text.split(",") if s.strip()]


def execute_application_screening(
    db: Session,
    application_id: uuid.UUID,
    auto_commit: bool = True
) -> tuple[Screening, ThreeLayerScreeningOutcome]:
    application = db.query(Application).filter(Application.id == application_id).first()
    if not application:
        raise ValueError(f"Application {application_id} not found")

    job = application.job
    candidate = application.candidate
    profile = candidate.candidate_profile
    resume = application.resume

    # Gather candidate skills
    candidate_skills: list[str] = []
    if profile and profile.skills:
        candidate_skills = [cs.skill.name for cs in profile.skills if cs.skill]

    # If candidate skills empty, check parsed resume JSON
    if not candidate_skills and resume and resume.parsed_data:
        try:
            parsed = json.loads(resume.parsed_data)
            candidate_skills = parsed.get("skills", [])
        except Exception:
            pass

    # Gather job required skills
    required_skills = parse_job_skills(job.required_skills)
    if not required_skills and job.job_skills:
        required_skills = [js.skill.name for js in job.job_skills if js.skill]

    raw_resume_text = resume.raw_text if resume else ""
    confidence = resume.extraction_confidence if resume else 0.8

    embedding_match = None
    if resume and job:
        embedding_match = _safe_get_semantic_match(db, resume.id, job.id)

    outcome = screen_candidate_three_layer(
        candidate_skills=candidate_skills,
        required_skills=required_skills,
        candidate_experience_years=profile.total_experience_years if profile else None,
        required_experience_years=job.minimum_experience_years,
        candidate_education=profile.education_summary if profile else None,
        required_education=job.education_requirement,
        candidate_work_auth=profile.work_authorization if profile else None,
        required_work_auth=job.required_work_authorization,
        candidate_location=profile.location if profile else None,
        job_location=job.location,
        resume_raw_text=raw_resume_text,
        job_description=f"{job.title} {job.raw_description or ''}",
        extraction_confidence=confidence,
        embedding_match=embedding_match,
    )

    # Check for existing screening
    screening = db.query(Screening).filter(Screening.application_id == application.id).first()
    if not screening:
        screening = Screening(
            application_id=application.id,
            job_id=job.id,
            candidate_id=candidate.id,
            overall_score=outcome.overall_score,
            skills_score=outcome.skills_score,
            experience_score=outcome.experience_score,
            education_score=outcome.education_score,
            semantic_score=outcome.semantic_score,
            eligibility_passed=outcome.eligibility_passed,
            eligibility_reasons=json.dumps(outcome.eligibility_reasons),
            extraction_confidence=outcome.extraction_confidence,
            needs_human_review=outcome.needs_human_review,
            human_review_reasons=json.dumps(outcome.human_review_reasons),
            strengths=json.dumps(outcome.strengths),
            gaps=json.dumps(outcome.gaps),
            explanation=outcome.explanation,
        )
        db.add(screening)
        db.flush()
    else:
        # Update existing
        screening.overall_score = outcome.overall_score
        screening.skills_score = outcome.skills_score
        screening.experience_score = outcome.experience_score
        screening.education_score = outcome.education_score
        screening.semantic_score = outcome.semantic_score
        screening.eligibility_passed = outcome.eligibility_passed
        screening.eligibility_reasons = json.dumps(outcome.eligibility_reasons)
        screening.extraction_confidence = outcome.extraction_confidence
        screening.needs_human_review = outcome.needs_human_review
        screening.human_review_reasons = json.dumps(outcome.human_review_reasons)
        screening.strengths = json.dumps(outcome.strengths)
        screening.gaps = json.dumps(outcome.gaps)
        screening.explanation = outcome.explanation

        # Clear previous skill results
        db.query(ScreeningSkillResult).filter(ScreeningSkillResult.screening_id == screening.id).delete()

    # Insert individual skill result rows
    for sm in outcome.skill_matches:
        db.add(
            ScreeningSkillResult(
                screening_id=screening.id,
                skill_name=sm.skill,
                match_type=sm.match_type,
                match_score=sm.match_score,
                explanation=sm.explanation,
                evidence=sm.evidence,
            )
        )

    # Update application cached values
    analysis_dict = {
        "overallScore": outcome.overall_score,
        "skillMatch": {
            "score": outcome.skills_score,
            "matched": [m.skill for m in outcome.skill_matches if m.match_type == "matched"],
            "missing": [m.skill for m in outcome.skill_matches if m.match_type == "missing"],
            "partial": [m.skill for m in outcome.skill_matches if m.match_type == "partial"],
        },
        "experience": {
            "score": outcome.experience_score,
            "years": profile.total_experience_years if profile else None,
            "required": job.minimum_experience_years,
        },
        "education": {
            "score": outcome.education_score,
            "level": profile.education_summary if profile else None,
        },
        "semanticMatch": {
            "score": outcome.semantic_score,
            "cosineSimilarity": outcome.raw_cosine_similarity,
            "mode": outcome.semantic_mode,
            "embeddingScore": outcome.embedding_semantic_score,
            "embeddingCosine": outcome.embedding_cosine_similarity,
            "sectionScores": outcome.embedding_section_scores,
            "evidenceSections": outcome.embedding_evidence_sections,
            "embeddingStatus": outcome.embedding_status,
        },
        "eligibility": {
            "passed": outcome.eligibility_passed,
            "reasons": outcome.eligibility_reasons,
        },
        "humanReview": {
            "needsReview": outcome.needs_human_review,
            "reasons": outcome.human_review_reasons,
        },
        "strengths": outcome.strengths,
        "gaps": outcome.gaps,
        "aiRecommendation": outcome.ai_recommendation,
    }

    application.ai_score = outcome.overall_score
    application.skill_match_score = outcome.skills_score
    application.resume_score = outcome.semantic_score
    application.final_score = outcome.overall_score
    application.ai_notes = outcome.explanation
    application.analysis_data = json.dumps(analysis_dict)

    record_audit_log(
        db=db,
        action="screening_executed",
        entity_type="application",
        entity_id=application.id,
        organization_id=job.organization_id,
        details={
            "job_id": str(job.id),
            "overall_score": outcome.overall_score,
            "needs_human_review": outcome.needs_human_review,
        },
    )

    if auto_commit:
        db.commit()
        db.refresh(screening)
    else:
        db.flush()
    return screening, outcome

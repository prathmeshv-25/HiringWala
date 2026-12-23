import json
import uuid
from typing import Annotated
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import (
    get_current_recruiter_membership,
    get_current_user,
    is_authorized_org_user,
)
from app.db.models.application import Application
from app.db.models.job import Job
from app.db.models.organization import OrganizationMembership
from app.db.models.screening import Screening
from app.db.models.user import User
from app.schemas.screening import AdHocScoreRequest
from app.services.audit.audit_service import record_audit_log
from app.services.llm.heuristics import extract_candidate_heuristics
from app.services.notifications.notification_service import (
    flush_notification_outbox,
    notify_org_recruiters,
)
from app.services.scoring.scorer import screen_candidate_three_layer
from app.services.screening.screening_service import execute_application_screening, parse_job_skills

router = APIRouter(prefix="/analysis", tags=["Analysis & Screening"])


@router.post("/score", response_model=dict)
def ad_hoc_score(
    req: AdHocScoreRequest,
    request: Request,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    """Ad-hoc scoring: pass resumeText + jobId or job details, get 3-layer AI match breakdown.
    Active jobs are readable for scoring; non-Active jobs (Draft/Paused/Closed) are restricted
    to active admins and authorized owning-org members with manage_jobs/view_jobs permission.
    """
    job_title = req.jobTitle or "Software Engineer"
    job_desc = req.jobDescription or ""
    req_skills = parse_job_skills(req.requiredSkills)
    min_exp = 2.0
    edu_req = "Bachelor's Degree"
    work_auth = None
    job_loc = "Remote"

    if req.jobId is not None and req.jobId != "":
        try:
            j_uuid = uuid.UUID(req.jobId)
        except (ValueError, TypeError):
            raise HTTPException(status_code=400, detail="Invalid job ID format.")

        job = db.query(Job).filter(Job.id == j_uuid).first()
        if not job:
            raise HTTPException(status_code=404, detail="Job not found.")

        if job.status != "Active" and not is_authorized_org_user(
            user=current_user,
            target_org_id=job.organization_id,
            db=db,
            request=request,
            required_permissions=("manage_jobs", "view_jobs"),
        ):
            raise HTTPException(status_code=404, detail="Job not found.")

        job_title = job.title
        job_desc = f"{job.title} {job.raw_description or ''}"
        req_skills = parse_job_skills(job.required_skills)
        min_exp = job.minimum_experience_years
        edu_req = job.education_requirement
        work_auth = job.required_work_authorization
        job_loc = job.location

    parsed_cand = extract_candidate_heuristics(req.resumeText)

    outcome = screen_candidate_three_layer(
        candidate_skills=parsed_cand.skills,
        required_skills=req_skills,
        candidate_experience_years=parsed_cand.total_experience_years,
        required_experience_years=min_exp,
        candidate_education=parsed_cand.education_summary,
        required_education=edu_req,
        candidate_work_auth=parsed_cand.work_authorization,
        required_work_auth=work_auth,
        candidate_location=parsed_cand.location,
        job_location=job_loc,
        resume_raw_text=req.resumeText,
        job_description=job_desc,
        extraction_confidence=0.9,
    )

    breakdown = {
        "overallScore": outcome.overall_score,
        "ruleScore": outcome.skills_score,
        "semanticScore": outcome.semantic_score,
        "rawCosineSimilarity": outcome.raw_cosine_similarity,
        "summary": outcome.explanation,
        "extractedSkills": parsed_cand.skills,
        "breakdown": {
            "skillMatch": {
                "score": outcome.skills_score,
                "matched": [m.skill for m in outcome.skill_matches if m.match_type == "matched"],
                "missing": [m.skill for m in outcome.skill_matches if m.match_type == "missing"],
                "partial": [m.skill for m in outcome.skill_matches if m.match_type == "partial"],
            },
            "experience": {
                "score": outcome.experience_score,
                "years": parsed_cand.total_experience_years,
                "required": min_exp,
            },
            "education": {
                "score": outcome.education_score,
                "level": parsed_cand.education_summary,
            },
            "semanticMatch": {
                "score": outcome.semantic_score,
                "cosineSimilarity": outcome.raw_cosine_similarity,
                "model": "tfidf-ngram-cosine",
            },
            "eligibility": {
                "passed": outcome.eligibility_passed,
                "reasons": outcome.eligibility_reasons,
            },
            "composite": {
                "ruleScore": outcome.skills_score,
                "semanticScore": outcome.semantic_score,
                "finalScore": outcome.overall_score,
            },
        },
    }

    return {"success": True, "data": breakdown}


@router.post("/application/{app_id}", response_model=dict)
def screen_application_endpoint(
    app_id: str,
    current_recruiter: Annotated[tuple[User, OrganizationMembership], Depends(get_current_recruiter_membership)],
    request: Request,
    db: Annotated[Session, Depends(get_db)],
):
    user, membership = current_recruiter

    try:
        a_uuid = uuid.UUID(app_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid application ID.")

    app = db.query(Application).filter(Application.id == a_uuid).first()
    if not app:
        raise HTTPException(status_code=404, detail="Application not found.")

    if user.role != "admin" and (
        not app.job or not membership or app.job.organization_id != membership.organization_id
    ):
        raise HTTPException(status_code=403, detail="Unauthorized to trigger screening on this application.")

    screening, outcome = execute_application_screening(db, app.id)
    outbox: list[dict] = []
    if app.job and app.job.organization_id:
        cand_name = app.candidate.full_name if app.candidate else "Candidate"
        notify_org_recruiters(
            db=db,
            org_id=app.job.organization_id,
            title=f"AI Screening Complete: {cand_name}",
            message=f"3-layer screening scored {cand_name} at {round(float(outcome.overall_score), 1)}% for {app.job.title}.",
            notif_type="screening_complete",
            category="ai_screening_complete",
            link=f"/hr/candidates/{app.id}",
            outbox=outbox,
        )
        db.commit()
        flush_notification_outbox(outbox)

    skill_matches_list = [
        {
            "skill": sm.skill,
            "matchType": sm.match_type,
            "matchScore": sm.match_score,
            "explanation": sm.explanation,
            "evidence": sm.evidence,
        }
        for sm in outcome.skill_matches
    ]

    return {
        "success": True,
        "data": {
            "screeningId": str(screening.id),
            "applicationId": str(app.id),
            "overallScore": outcome.overall_score,
            "skillsScore": outcome.skills_score,
            "experienceScore": outcome.experience_score,
            "educationScore": outcome.education_score,
            "semanticScore": outcome.semantic_score,
            "eligibilityPassed": outcome.eligibility_passed,
            "needsHumanReview": outcome.needs_human_review,
            "strengths": outcome.strengths,
            "gaps": outcome.gaps,
            "aiRecommendation": outcome.ai_recommendation,
            "explanation": outcome.explanation,
            "skillResults": skill_matches_list,
        },
        "message": "Screening successfully computed.",
    }


@router.get("/application/{app_id}", response_model=dict)
def get_application_screening(
    app_id: str,
    request: Request,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    """Retrieves explainable 3-layer AI screening analysis for an application.
    Internal HR/recruiter evaluation fields (recruiter override & human-review flags)
    are withheld from candidates and exposed only to authorized organization recruiters or admins.
    """
    try:
        a_uuid = uuid.UUID(app_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid application ID.")

    app = db.query(Application).filter(Application.id == a_uuid).first()
    if not app:
        raise HTTPException(status_code=404, detail="Application not found.")

    # Authorization verification
    is_candidate_owner = app.candidate_id == current_user.id
    is_authorized_recruiter = is_authorized_org_user(
        user=current_user,
        target_org_id=app.job.organization_id if app.job else None,
        db=db,
        request=request,
        required_permissions=("view_candidates",),
    )

    if not is_candidate_owner and not is_authorized_recruiter:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden: You do not have authorization to view screening results for this application.",
        )

    # If screening record does not exist yet, compute it automatically
    screening = db.query(Screening).filter(Screening.application_id == app.id).first()
    if not screening:
        screening, _ = execute_application_screening(db, app.id)

    skill_results = [
        {
            "skill": sr.skill_name,
            "matchType": sr.match_type,
            "matchScore": sr.match_score,
            "explanation": sr.explanation,
            "evidence": sr.evidence,
        }
        for sr in (screening.skill_results or [])
    ]

    try:
        eligibility_reasons = json.loads(screening.eligibility_reasons) if screening.eligibility_reasons else []
    except Exception:
        eligibility_reasons = []

    try:
        human_review_reasons = json.loads(screening.human_review_reasons) if screening.human_review_reasons else []
    except Exception:
        human_review_reasons = []

    try:
        strengths = json.loads(screening.strengths) if screening.strengths else []
    except Exception:
        strengths = []

    try:
        gaps = json.loads(screening.gaps) if screening.gaps else []
    except Exception:
        gaps = []

    response_data = {
        "screeningId": str(screening.id),
        "applicationId": str(app.id),
        "candidateName": app.candidate.full_name if app.candidate else "",
        "jobTitle": app.job.title if app.job else "",
        "overallScore": screening.overall_score,
        "skillsScore": screening.skills_score,
        "experienceScore": screening.experience_score,
        "educationScore": screening.education_score,
        "semanticScore": screening.semantic_score,
        "eligibilityPassed": screening.eligibility_passed,
        "eligibilityReasons": eligibility_reasons,
        "strengths": strengths,
        "gaps": gaps,
        "explanation": screening.explanation,
        "skillResults": skill_results,
        "createdAt": screening.created_at.isoformat() if screening.created_at else "",
    }

    if is_authorized_recruiter:
        response_data.update(
            {
                "needsHumanReview": screening.needs_human_review,
                "humanReviewReasons": human_review_reasons,
                "recruiterOverride": screening.recruiter_override,
                "recruiterOverrideScore": screening.recruiter_override_score,
                "recruiterOverrideNotes": screening.recruiter_override_notes,
            }
        )

    return {"success": True, "data": response_data}


@router.post("/batch", response_model=dict)
def batch_screen_applications(
    body: dict,
    current_recruiter: Annotated[tuple[User, OrganizationMembership], Depends(get_current_recruiter_membership)],
    request: Request,
    db: Annotated[Session, Depends(get_db)],
):
    user, membership = current_recruiter
    job_id = body.get("jobId")

    try:
        j_uuid = uuid.UUID(job_id)
    except (ValueError, TypeError):
        raise HTTPException(status_code=400, detail="Valid jobId required.")

    job = db.query(Job).filter(Job.id == j_uuid).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")

    if user.role != "admin" and (not membership or job.organization_id != membership.organization_id):
        raise HTTPException(status_code=403, detail="Unauthorized to trigger batch analysis for this job.")

    apps = db.query(Application).filter(Application.job_id == job.id).all()
    count = 0
    for app in apps:
        try:
            with db.begin_nested():
                execute_application_screening(db, app.id, auto_commit=False)
            count += 1
        except Exception:
            pass

    outbox: list[dict] = []
    try:
        if count > 0:
            notify_org_recruiters(
                db=db,
                org_id=job.organization_id,
                title=f"Batch AI Screening Complete: {job.title}",
                message=f"Screened {count} application(s) for {job.title}.",
                notif_type="screening_complete",
                category="ai_screening_complete",
                link="/hr/rankings",
                outbox=outbox,
            )
        record_audit_log(
            db=db,
            action="batch_screening_run",
            entity_type="job",
            entity_id=job.id,
            user_id=user.id,
            organization_id=job.organization_id,
            details={"applications_screened": count},
            request=request,
        )
        db.commit()
    except Exception:
        db.rollback()
        raise
    flush_notification_outbox(outbox)

    return {"success": True, "message": f"Successfully screened {count} applications for {job.title}."}

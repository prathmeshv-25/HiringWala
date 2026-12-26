import json
import uuid
from typing import Annotated
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from datetime import datetime, timezone

from app.core.database import get_db
from app.core.rate_limit import rate_limit
from app.core.security import get_current_recruiter_membership
from app.db.models.application import Application
from app.db.models.interview import Interview, InterviewEvaluation
from app.db.models.job import Job
from app.db.models.organization import OrganizationMembership
from app.db.models.screening import Screening
from app.db.models.user import User
from app.schemas.screening import RecruiterOverrideRequest
from app.services.application_lifecycle_service import (
    apply_application_transition,
    lock_application_row,
)
from app.services.audit.audit_service import record_audit_log
from app.services.notifications.notification_service import (
    create_notification,
    flush_notification_outbox,
    notify_org_recruiters,
)

router = APIRouter(prefix="/rankings", tags=["Candidate Rankings & Leaderboard"])


@router.get("/job/{job_id}", response_model=dict)
def get_job_rankings(
    job_id: str,
    current_recruiter: Annotated[tuple[User, OrganizationMembership], Depends(get_current_recruiter_membership)],
    db: Annotated[Session, Depends(get_db)],
    stage: str | None = None,
):
    user, membership = current_recruiter

    try:
        j_uuid = uuid.UUID(job_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid job ID format.")

    job = db.query(Job).filter(Job.id == j_uuid).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")

    if job.organization_id != membership.organization_id and user.role != "admin":
        raise HTTPException(status_code=403, detail="Unauthorized to view rankings for this job.")

    apps = db.query(Application).filter(Application.job_id == job.id).all()

    # Pre/Post-Interview Composite Score Calculation
    scored_candidates = []
    for a in apps:
        cand = a.candidate
        prof = cand.candidate_profile if cand else None
        screening = a.screening

        skill_score = (
            a.skill_match_score
            if a.skill_match_score is not None
            else (screening.skills_score if screening and screening.skills_score is not None else a.ai_score)
        )
        resume_score = (
            a.resume_score
            if a.resume_score is not None
            else (screening.semantic_score if screening and screening.semantic_score is not None else a.ai_score)
        )
        interview_score = a.interview_score
        if interview_score is None and a.interviews:
            completed_iv = next((iv for iv in a.interviews if iv.status == "completed"), None)
            if completed_iv and completed_iv.evaluations:
                interview_score = completed_iv.evaluations[0].overall_score

        has_interview = interview_score is not None
        candidate_stage = "post_interview" if has_interview else "pre_interview"

        has_screening_scores = skill_score is not None or resume_score is not None or (
            screening is not None and screening.recruiter_override and screening.recruiter_override_score is not None
        )

        if screening and screening.recruiter_override and screening.recruiter_override_score is not None:
            raw_score = float(screening.recruiter_override_score)
        elif has_interview and skill_score is not None and resume_score is not None:
            raw_score = 0.40 * skill_score + 0.30 * resume_score + 0.30 * interview_score
        elif has_interview:
            raw_score = float(interview_score)
        elif skill_score is not None and resume_score is not None:
            raw_score = (0.40 * skill_score + 0.30 * resume_score) / 0.70
        elif skill_score is not None:
            raw_score = float(skill_score)
        elif resume_score is not None:
            raw_score = float(resume_score)
        else:
            raw_score = None

        calculated_score = round(raw_score, 1) if raw_score is not None else None

        # AI Recommendation badge (never fabricate scores when unscored)
        if not has_screening_scores or calculated_score is None:
            rec_text = "Pending Screening"
            badge = "default"
        elif calculated_score >= 85:
            rec_text = "Strongly Recommended for Hire" if has_interview else "Top Candidate — Priority Shortlist"
            badge = "success"
        elif calculated_score >= 70:
            rec_text = "Recommended for Hire" if has_interview else "Good Fit — Recommended for Interview"
            badge = "teal"
        elif calculated_score >= 50:
            rec_text = "Moderate Fit — Consider for Secondary Round"
            badge = "warning"
        else:
            rec_text = "Low Match Score — Optional Review"
            badge = "danger"

        # Parse strengths and gaps if present
        strengths = []
        gaps = []
        if screening and screening.strengths:
            try: strengths = json.loads(screening.strengths)
            except Exception: pass
        if screening and screening.gaps:
            try: gaps = json.loads(screening.gaps)
            except Exception: pass

        cand_college = (
            (prof.college or prof.education_summary)
            if (prof and (prof.college or prof.education_summary))
            else "University Graduate"
        )
        cand_exp = prof.total_experience_years if (prof and prof.total_experience_years is not None) else 0
        cand_edu = (prof.education_summary or "Bachelor's") if prof else "Bachelor's"

        # Skills from CandidateProfile
        prof_skills = []
        if prof and prof.skills:
            prof_skills = [cs.skill.name for cs in prof.skills if cs.skill and cs.skill.name]

        # Experience, projects, certifications from CandidateProfile or metadata
        experience_history = []
        if prof and prof.experience_data:
            try:
                experience_history = json.loads(prof.experience_data) if isinstance(prof.experience_data, str) else prof.experience_data
            except Exception:
                pass

        projects_list = []
        if prof and prof.projects_data:
            try:
                projects_list = json.loads(prof.projects_data) if isinstance(prof.projects_data, str) else prof.projects_data
            except Exception:
                pass

        certifications_list = []
        if prof and prof.certifications_data:
            try:
                certifications_list = json.loads(prof.certifications_data) if isinstance(prof.certifications_data, str) else prof.certifications_data
            except Exception:
                pass

        # Screening detailed skill matches
        skill_results = []
        if screening and screening.skill_results:
            for sr in screening.skill_results:
                skill_results.append({
                    "skill": sr.skill_name,
                    "matchType": sr.match_type,
                    "matchScore": sr.match_score,
                    "explanation": sr.explanation,
                    "evidence": sr.evidence,
                })

        scored_candidates.append({
            "id": str(a.id),
            "applicationId": str(a.id),
            "candidateId": str(cand.id) if cand else "",
            "candidateName": cand.full_name if cand else "Candidate",
            "candidate_name": cand.full_name if cand else "Candidate",
            "candidateEmail": cand.email if cand else "",
            "candidate_email": cand.email if cand else "",
            "candidatePhone": cand.phone if cand else None,
            "candidateCollege": cand_college,
            "candidate_college": cand_college,
            "candidateExp": cand_exp,
            "candidate_exp": cand_exp,
            "status": a.status,
            "jobTitle": job.title,
            "job_title": job.title,
            "coverLetter": a.cover_letter,
            "cover_letter": a.cover_letter,
            "expectedCtc": getattr(a, "expected_ctc", None),
            "expected_ctc": getattr(a, "expected_ctc", None),
            "noticePeriod": getattr(a, "notice_period", None),
            "notice_period": getattr(a, "notice_period", None),
            "experienceYears": cand_exp,
            "educationSummary": cand_edu,
            "degree": prof.degree if prof and prof.degree else "",
            "college": prof.college if prof and prof.college else "",
            "graduationYear": prof.graduation_year if prof and prof.graduation_year else None,
            "skills": prof_skills,
            "summary": prof.summary if prof and prof.summary else "",
            "headline": prof.headline if prof and prof.headline else "",
            "experienceHistory": experience_history if isinstance(experience_history, list) else [],
            "projects": projects_list if isinstance(projects_list, list) else [],
            "certifications": certifications_list if isinstance(certifications_list, list) else [],
            "links": {
                "linkedin": prof.linkedin_url if prof and prof.linkedin_url else "",
                "github": prof.github_url if prof and prof.github_url else "",
                "portfolio": prof.portfolio_url if prof and prof.portfolio_url else "",
            },
            "skillMatchScore": skill_score,
            "skill_match_score": skill_score,
            "resumeScore": resume_score,
            "resume_score": resume_score,
            "interviewScore": interview_score,
            "interview_score": interview_score,
            "rawScore": raw_score,
            "raw_score": raw_score,
            "calculatedScore": calculated_score,
            "calculated_score": calculated_score,
            "displayScore": f"{calculated_score:.1f}%" if calculated_score is not None else "Pending",
            "rankingStage": candidate_stage,
            "ranking_stage": candidate_stage,
            "aiRecommendation": rec_text,
            "ai_recommendation": rec_text,
            "recommendationBadge": badge,
            "recommendation_badge": badge,
            "hrDecision": a.status if a.status in ("shortlisted", "hired", "rejected") else "pending",
            "hr_decision": a.status if a.status in ("shortlisted", "hired", "rejected") else "pending",
            "requiresHrApproval": True,
            "recruiterOverride": screening.recruiter_override if screening else False,
            "recruiterOverrideScore": screening.recruiter_override_score if screening else None,
            "recruiterOverrideNotes": screening.recruiter_override_notes if screening else None,
            "eligibilityPassed": screening.eligibility_passed if screening else True,
            "needsHumanReview": screening.needs_human_review if screening else False,
            "strengths": strengths,
            "gaps": gaps,
            "screeningExplanation": screening.explanation if screening else "",
            "skillResults": skill_results,
            "scoreBreakdown": {
                "skillMatch": {"weight": "40%", "score": skill_score},
                "resumeScore": {"weight": "30%", "score": resume_score},
                "interviewScore": {"weight": "30%", "score": interview_score},
            },
        })

    # Optional stage filter
    if stage and stage != "all":
        scored_candidates = [c for c in scored_candidates if c["rankingStage"] == stage]

    # Sort descending by full-precision raw_score with deterministic secondary sort (name, id)
    scored_candidates.sort(
        key=lambda x: (
            -float(x["raw_score"] if x["raw_score"] is not None else -1.0),
            (x.get("candidate_name") or "").lower(),
            str(x.get("id") or ""),
        )
    )

    # Assign dense rank (1, 1, 2, 3, 3, 4)
    EPSILON = 1e-9
    current_dense_rank = 1
    for idx, c in enumerate(scored_candidates):
        if c["raw_score"] is None:
            c["rank"] = None
            c["rankPosition"] = None
            continue

        if idx == 0:
            c["rank"] = 1
            c["rankPosition"] = 1
            current_dense_rank = 1
        else:
            prev = scored_candidates[idx - 1]
            if prev["raw_score"] is not None and abs(c["raw_score"] - prev["raw_score"]) < EPSILON:
                # Tied score gets the identical rank
                c["rank"] = prev["rank"]
                c["rankPosition"] = prev["rank"]
            else:
                # Next distinct score gets consecutive rank without gaps
                current_dense_rank += 1
                c["rank"] = current_dense_rank
                c["rankPosition"] = current_dense_rank

    return {
        "success": True,
        "data": scored_candidates,
        "leaderboard": scored_candidates,
    }


@router.get("/job/{job_id}/leaderboard", response_model=dict)
def get_job_leaderboard_alias(
    job_id: str,
    current_recruiter: Annotated[tuple[User, OrganizationMembership], Depends(get_current_recruiter_membership)],
    db: Annotated[Session, Depends(get_db)],
):
    return get_job_rankings(job_id=job_id, current_recruiter=current_recruiter, db=db)


@router.post("/evaluate", response_model=dict, dependencies=[Depends(rate_limit(times=30, seconds=60, prefix="rank_eval"))])
def evaluate_ranking_interview(
    body: dict,
    current_recruiter: Annotated[tuple[User, OrganizationMembership], Depends(get_current_recruiter_membership)],
    request: Request,
    db: Annotated[Session, Depends(get_db)],
):
    """HR submits interview ratings (0-100), computes 30% interview weight,
    and updates the application's final composite score and post-interview rank!
    """
    user, membership = current_recruiter
    app_id = body.get("applicationId") or body.get("application_id")
    if not app_id:
        raise HTTPException(status_code=400, detail="applicationId is required.")

    try:
        a_uuid = uuid.UUID(str(app_id))
    except (ValueError, TypeError):
        raise HTTPException(status_code=400, detail="Invalid application ID format.")

    app = lock_application_row(db, a_uuid)
    if not app:
        raise HTTPException(status_code=404, detail="Application not found.")

    if app.job.organization_id != membership.organization_id and user.role != "admin":
        raise HTTPException(status_code=403, detail="Unauthorized to evaluate this application.")

    tech = max(0.0, min(100.0, float(body.get("technicalRating") or body.get("technical_score") or 0.0)))
    comm = max(0.0, min(100.0, float(body.get("communicationRating") or body.get("communication_score") or 0.0)))
    prob = max(0.0, min(100.0, float(body.get("problemSolvingRating") or body.get("problem_solving_score") or 0.0)))
    notes = (body.get("notes") or "").strip()

    overall = round((tech + comm + prob) / 3.0, 1)

    apply_application_transition(
        db,
        app,
        "interview_done",
        actor_user=user,
        membership=membership,
        source="ranking_interview_evaluation",
        notes=notes or None,
        allow_same_status=True,
        allow_system_stage_sync=True,
        request=request,
    )
    app.interview_score = overall

    skill = app.skill_match_score if app.skill_match_score is not None else 70.0
    resume = app.resume_score if app.resume_score is not None else 70.0
    final_score = round(0.40 * skill + 0.30 * resume + 0.30 * overall, 1)
    app.final_score = final_score

    # Look for existing interview or create a completed record
    iv = db.query(Interview).filter(Interview.application_id == app.id).order_by(Interview.created_at.desc()).first()
    if not iv:
        iv = Interview(
            application_id=app.id,
            scheduled_by_user_id=user.id,
            round_name="Technical & Cultural Evaluation",
            round_type="technical",
            scheduled_at=datetime.now(timezone.utc),
            duration_minutes=45,
            status="completed",
            notes=notes or "Interview evaluated via Candidate Rankings leaderboard.",
        )
        db.add(iv)
        db.flush()
    else:
        iv.status = "completed"
        if notes:
            iv.notes = f"{iv.notes or ''}\n[Evaluation Notes]: {notes}".strip()

    evaluation = InterviewEvaluation(
        interview_id=iv.id,
        evaluator_user_id=user.id,
        technical_score=tech,
        communication_score=comm,
        problem_solving_score=prob,
        overall_score=overall,
        recommendation="strong_hire" if overall >= 85 else ("hire" if overall >= 70 else ("hold" if overall >= 50 else "reject")),
        feedback=notes,
    )
    db.add(evaluation)

    record_audit_log(
        db=db,
        action="ranking_interview_evaluated",
        entity_type="application",
        entity_id=app.id,
        user_id=user.id,
        organization_id=membership.organization_id,
        details={
            "application_id": str(app.id),
            "interview_score": overall,
            "final_score": final_score,
            "technical": tech,
            "communication": comm,
            "problem_solving": prob,
        },
        request=request,
    )

    db.commit()
    db.refresh(app)

    return {
        "success": True,
        "message": f"Interview evaluation recorded. Composite score updated to {final_score}%.",
        "data": {
            "applicationId": str(app.id),
            "interviewScore": overall,
            "finalScore": final_score,
            "status": app.status,
        },
    }


@router.post("/override", response_model=dict, dependencies=[Depends(rate_limit(times=30, seconds=60, prefix="rank_override"))])
def override_ranking_score(
    body: dict,
    current_recruiter: Annotated[tuple[User, OrganizationMembership], Depends(get_current_recruiter_membership)],
    request: Request,
    db: Annotated[Session, Depends(get_db)],
):
    """Audited human recruiter override of an AI screening score."""
    user, membership = current_recruiter
    application_id = body.get("applicationId")
    override_score = float(body.get("overrideScore", 80.0))
    override_notes = body.get("overrideNotes", "").strip()
    stage_transition = body.get("stageTransition")

    if not override_notes or len(override_notes) < 5:
        raise HTTPException(
            status_code=400,
            detail="Mandatory justification note required to override AI score (minimum 5 characters).",
        )

    try:
        a_uuid = uuid.UUID(application_id)
    except (ValueError, TypeError):
        raise HTTPException(status_code=400, detail="Invalid application ID format.")

    app = lock_application_row(db, a_uuid)
    if not app:
        raise HTTPException(status_code=404, detail="Application not found.")

    if app.job.organization_id != membership.organization_id and user.role != "admin":
        raise HTTPException(status_code=403, detail="Unauthorized to override scores for this organization.")

    try:
        screening = app.screening
        if not screening:
            screening = Screening(
                application_id=app.id,
                job_id=app.job_id,
                candidate_id=app.candidate_id,
                overall_score=override_score,
                skills_score=override_score,
                experience_score=override_score,
                education_score=override_score,
                semantic_score=override_score,
            )
            db.add(screening)
            db.flush()

        if stage_transition:
            apply_application_transition(
                db,
                app,
                str(stage_transition),
                actor_user=user,
                membership=membership,
                source="ranking_score_override",
                reason=body.get("reason") or override_notes,
                notes=override_notes,
                confirm_reversal=bool(body.get("confirmReversal") or body.get("confirm_reversal")),
                allow_same_status=True,
                request=request,
            )

        screening.recruiter_override = True
        screening.recruiter_override_score = override_score
        screening.recruiter_override_notes = override_notes
        screening.reviewed_by_user_id = user.id

        app.final_score = override_score

        record_audit_log(
            db=db,
            action="recruiter_score_override",
            entity_type="screening",
            entity_id=screening.id,
            user_id=user.id,
            organization_id=membership.organization_id,
            details={
                "application_id": str(app.id),
                "new_score": override_score,
                "justification": override_notes,
                "stage_transition": stage_transition,
            },
            request=request,
        )

        db.commit()
    except Exception:
        db.rollback()
        raise
    return {
        "success": True,
        "message": f"Score successfully overridden to {override_score} with auditable rationale.",
    }


@router.patch("/decision/{application_id}", response_model=dict)
def set_ranking_decision(
    application_id: str,
    body: dict,
    current_recruiter: Annotated[tuple[User, OrganizationMembership], Depends(get_current_recruiter_membership)],
    request: Request,
    db: Annotated[Session, Depends(get_db)],
):
    user, membership = current_recruiter
    try:
        a_uuid = uuid.UUID(application_id)
    except (ValueError, TypeError):
        raise HTTPException(status_code=400, detail="Invalid application ID format.")

    app = lock_application_row(db, a_uuid)
    if not app:
        raise HTTPException(status_code=404, detail="Application not found.")

    if app.job.organization_id != membership.organization_id and user.role != "admin":
        raise HTTPException(status_code=403, detail="Unauthorized to make decisions for this organization.")

    decision = (body.get("decision") or body.get("status") or "").lower().strip()
    notes = (body.get("notes") or "").strip()
    reason = (body.get("reason") or "").strip() or None
    confirm_reversal = bool(body.get("confirmReversal") or body.get("confirm_reversal"))

    allowed = {"shortlisted", "hired", "rejected", "under_review", "interview_scheduled"}
    if decision not in allowed:
        raise HTTPException(status_code=400, detail=f"Decision must be one of: {', '.join(sorted(allowed))}")

    old_status = app.status
    title_map = {
        "shortlisted": "Shortlisted for Next Round! 🌟",
        "hired": "Hired! Congratulations 🎉",
        "rejected": "Application Status Update",
        "under_review": "Application Under Review",
        "interview_scheduled": "Interview Scheduled",
    }
    cand_category = "shortlist_rejection" if decision in {"shortlisted", "rejected", "hired"} else "application_status"
    outbox: list[dict] = []
    try:
        transition = apply_application_transition(
            db,
            app,
            decision,
            actor_user=user,
            membership=membership,
            source="ranking_decision",
            reason=reason,
            notes=notes or None,
            confirm_reversal=confirm_reversal,
            allow_same_status=True,
            request=request,
        )
        old_status = transition.old_status
        if notes:
            app.notes = f"{app.notes or ''}\n[Recruiter Decision]: {notes}".strip()

        if transition.changed:
            # Stage candidate notification in transaction
            create_notification(
                db=db,
                user_id=app.candidate_id,
                title=title_map.get(decision, "Application Status Updated"),
                message=f"Your application status for {app.job.title} at {app.job.organization.name if app.job.organization else 'our team'} was updated to '{decision.replace('_', ' ').title()}'.",
                notif_type="shortlist" if decision == "shortlisted" else "application_status",
                category=cand_category,
                link="/candidate/applications",
                broadcast=False,
                outbox=outbox,
            )

            if membership and membership.organization_id:
                cand_name = app.candidate.full_name if app.candidate else "Candidate"
                notify_org_recruiters(
                    db=db,
                    org_id=membership.organization_id,
                    title=f"HR Decision Recorded: {cand_name}",
                    message=f"{user.full_name} set {cand_name} ({app.job.title}) to '{decision.replace('_', ' ').title()}'.",
                    notif_type="shortlist_update",
                    category="shortlist_updates",
                    link=f"/hr/candidates/{app.id}",
                    outbox=outbox,
                    actor_user_id=user.id,
                )

        record_audit_log(
            db=db,
            action="recruiter_decision_recorded",
            entity_type="application",
            entity_id=app.id,
            user_id=user.id,
            organization_id=membership.organization_id,
            details={"old_status": old_status, "new_decision": decision, "notes": notes},
            request=request,
        )

        db.commit()
        db.refresh(app)
    except Exception:
        db.rollback()
        raise

    flush_notification_outbox(outbox)
    return {
        "success": True,
        "message": f"Candidate status successfully set to {decision}.",
        "data": {
            "id": str(app.id),
            "status": app.status,
            "decision": decision,
        },
    }


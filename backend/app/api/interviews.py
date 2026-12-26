import uuid
from typing import Annotated
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.datetime_utils import ensure_utc, to_utc_iso
from app.core.security import get_current_recruiter_membership, get_current_user
from app.db.models.application import Application
from app.db.models.interview import Interview, InterviewEvaluation
from app.db.models.job import Job
from app.db.models.organization import OrganizationMembership
from app.db.models.user import User
from app.schemas.interview import InterviewCreateRequest, InterviewEvaluationRequest
from app.services.application_lifecycle_service import (
    apply_application_transition,
    lock_application_row,
)
from app.services.audit.audit_service import record_audit_log
from app.services.cache_service import cache_service
from app.services.notifications.notification_service import (
    broadcast_interview_event,
    create_notification,
    flush_notification_outbox,
    notify_org_recruiters,
)

router = APIRouter(prefix="/interviews", tags=["Interviews"])


def interview_to_dict(iv: Interview) -> dict:
    app = iv.application
    cand = app.candidate if app else None
    job = app.job if app else None
    org = job.organization if job else None

    return {
        "id": str(iv.id),
        "interview_id": str(iv.id),
        "application_id": str(iv.application_id),
        "applicationId": str(iv.application_id),
        "candidate_id": str(cand.id) if cand else "",
        "candidateId": str(cand.id) if cand else "",
        "candidate_name": cand.full_name if cand else "Candidate",
        "candidateName": cand.full_name if cand else "Candidate",
        "candidate_email": cand.email if cand else "",
        "candidateEmail": cand.email if cand else "",
        "candidate_phone": cand.phone if cand else None,
        "job_title": job.title if job else "Role",
        "jobTitle": job.title if job else "Role",
        "company_name": org.name if org else "Company",
        "company": org.name if org else "Company",
        "round_name": iv.round_name,
        "roundName": iv.round_name,
        "round_type": iv.round_type,
        "roundType": iv.round_type,
        "scheduled_at": to_utc_iso(iv.scheduled_at),
        "scheduledAt": to_utc_iso(iv.scheduled_at),
        "duration_minutes": iv.duration_minutes,
        "durationMinutes": iv.duration_minutes,
        "meeting_link": iv.meeting_link,
        "meetingLink": iv.meeting_link,
        "interviewer_name": iv.interviewer_name,
        "interviewerName": iv.interviewer_name,
        "status": iv.status,
        "interview_status": iv.status,
        "notes": iv.notes,
        "created_at": to_utc_iso(iv.created_at),
    }


@router.get("", response_model=dict)
def get_interviews(
    current_recruiter: Annotated[tuple[User, OrganizationMembership], Depends(get_current_recruiter_membership)],
    db: Annotated[Session, Depends(get_db)],
):
    user, membership = current_recruiter

    # Scoped to organization
    interviews = (
        db.query(Interview)
        .join(Application)
        .join(Application.job)
        .filter(Application.job.has(organization_id=membership.organization_id))
        .order_by(Interview.scheduled_at.asc())
        .all()
    )

    return {"success": True, "data": [interview_to_dict(iv) for iv in interviews]}


@router.get("/job/{job_id}", response_model=dict)
def get_interviews_by_job(
    job_id: str,
    current_recruiter: Annotated[tuple[User, OrganizationMembership], Depends(get_current_recruiter_membership)],
    db: Annotated[Session, Depends(get_db)],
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
        raise HTTPException(status_code=403, detail="Unauthorized to view interviews for this job.")

    interviews = (
        db.query(Interview)
        .join(Application)
        .filter(Application.job_id == j_uuid)
        .order_by(Interview.scheduled_at.asc())
        .all()
    )
    return {"success": True, "data": [interview_to_dict(iv) for iv in interviews]}


@router.get("/my", response_model=dict)
@router.get("/candidate", response_model=dict)
def get_my_interviews(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    interviews = (
        db.query(Interview)
        .join(Application)
        .filter(Application.candidate_id == current_user.id)
        .order_by(Interview.scheduled_at.asc())
        .all()
    )
    return {"success": True, "data": [interview_to_dict(iv) for iv in interviews]}


@router.post("", response_model=dict, status_code=status.HTTP_201_CREATED)
@router.post("/schedule", response_model=dict, status_code=status.HTTP_201_CREATED)
async def schedule_interview(
    req: InterviewCreateRequest,
    current_recruiter: Annotated[tuple[User, OrganizationMembership], Depends(get_current_recruiter_membership)],
    request: Request,
    db: Annotated[Session, Depends(get_db)],
):
    user, membership = current_recruiter

    try:
        a_uuid = uuid.UUID(req.applicationId)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid application ID format.")

    app = lock_application_row(db, a_uuid)
    if not app:
        raise HTTPException(status_code=404, detail="Application not found.")

    if app.job.organization_id != membership.organization_id and user.role != "admin":
        raise HTTPException(status_code=403, detail="Unauthorized to schedule interviews for this application.")

    job_title = app.job.title if app.job else ""
    outbox: list[dict] = []
    try:
        apply_application_transition(
            db,
            app,
            "interview_scheduled",
            actor_user=user,
            membership=membership,
            source="interview_scheduled",
            notes=req.roundName,
            allow_same_status=True,
            request=request,
        )

        iv = Interview(
            application_id=app.id,
            scheduled_by_user_id=user.id,
            round_name=req.roundName,
            round_type=req.roundType,
            scheduled_at=ensure_utc(req.scheduledAt),
            duration_minutes=req.durationMinutes,
            meeting_link=req.meetingLink or None,
            interviewer_name=req.interviewerName or user.full_name,
            status="scheduled",
            notes=req.notes,
        )
        db.add(iv)
        db.flush()

        # Stage candidate & org notifications within atomic transaction
        create_notification(
            db=db,
            user_id=app.candidate_id,
            title="Interview Scheduled! 📅",
            message=f"You have been invited to a {req.roundName} for {job_title} on {ensure_utc(req.scheduledAt).strftime('%b %d at %I:%M %p UTC')}.",
            notif_type="interview_invite",
            category="interview_invites",
            link="/candidate/interviews",
            broadcast=False,
            outbox=outbox,
        )

        if membership and membership.organization_id:
            cand_name = app.candidate.full_name if app.candidate else "Candidate"
            notify_org_recruiters(
                db=db,
                org_id=membership.organization_id,
                title=f"Interview Scheduled: {cand_name}",
                message=f"{user.full_name} scheduled {req.roundName} for {cand_name} ({job_title}).",
                notif_type="interview_activity",
                category="interview_activity",
                link="/hr/interviews",
                outbox=outbox,
                actor_user_id=user.id,
            )

        record_audit_log(
            db=db,
            action="interview_scheduled",
            entity_type="interview",
            entity_id=iv.id,
            user_id=user.id,
            organization_id=membership.organization_id,
            details={"application_id": str(app.id), "round": req.roundName},
            request=request,
        )

        db.commit()
        db.refresh(iv)
    except Exception:
        db.rollback()
        raise

    await cache_service.invalidate_dashboard_caches(membership.organization_id)

    # Real-time broadcasts run only after DB transaction commits
    flush_notification_outbox(outbox)
    broadcast_interview_event(
        event_type="interview_scheduled",
        interview_id=str(iv.id),
        application_id=str(app.id),
        job_title=job_title,
        org_id=str(membership.organization_id),
        candidate_id=str(app.candidate_id),
        data={
            "round_name": req.roundName,
            "round_type": req.roundType,
            "scheduled_at": to_utc_iso(ensure_utc(req.scheduledAt)),
            "meeting_link": iv.meeting_link,
        },
    )
    return {"success": True, "data": interview_to_dict(iv), "message": "Interview scheduled successfully."}


@router.patch("/{interview_id}", response_model=dict)
def update_interview(
    interview_id: str,
    body: dict,
    current_recruiter: Annotated[tuple[User, OrganizationMembership], Depends(get_current_recruiter_membership)],
    request: Request,
    db: Annotated[Session, Depends(get_db)],
):
    user, membership = current_recruiter

    try:
        iv_uuid = uuid.UUID(interview_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid interview ID format.")

    iv = db.query(Interview).filter(Interview.id == iv_uuid).first()
    if not iv:
        raise HTTPException(status_code=404, detail="Interview not found.")

    if iv.application.job.organization_id != membership.organization_id and user.role != "admin":
        raise HTTPException(status_code=403, detail="Unauthorized to modify this interview.")

    try:
        if "status" in body:
            iv.status = body["status"]
        if "meetingLink" in body:
            iv.meeting_link = body["meetingLink"]
        if "notes" in body:
            iv.notes = body["notes"]

        record_audit_log(
            db=db,
            action="interview_updated",
            entity_type="interview",
            entity_id=iv.id,
            user_id=user.id,
            organization_id=membership.organization_id,
            details={"status": iv.status},
            request=request,
        )
        db.commit()
    except Exception:
        db.rollback()
        raise
    return {"success": True, "data": interview_to_dict(iv), "message": "Interview updated successfully."}


@router.post("/{interview_id}/evaluate", response_model=dict)
def evaluate_interview(
    interview_id: str,
    req: InterviewEvaluationRequest,
    current_recruiter: Annotated[tuple[User, OrganizationMembership], Depends(get_current_recruiter_membership)],
    request: Request,
    db: Annotated[Session, Depends(get_db)],
):
    user, membership = current_recruiter

    try:
        iv_uuid = uuid.UUID(interview_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid interview ID format.")

    iv = db.query(Interview).filter(Interview.id == iv_uuid).first()
    if not iv:
        raise HTTPException(status_code=404, detail="Interview not found.")

    if iv.application.job.organization_id != membership.organization_id and user.role != "admin":
        raise HTTPException(status_code=403, detail="Unauthorized to submit evaluations for this interview.")

    app = lock_application_row(db, iv.application_id) or iv.application
    job_title = app.job.title if app.job else ""
    outbox: list[dict] = []
    try:
        apply_application_transition(
            db,
            app,
            "interview_done",
            actor_user=user,
            membership=membership,
            source="interview_evaluation",
            notes=req.feedback,
            allow_same_status=True,
            allow_system_stage_sync=True,
            request=request,
        )

        evaluation = InterviewEvaluation(
            interview_id=iv.id,
            evaluator_user_id=user.id,
            technical_score=req.technicalScore,
            communication_score=req.communicationScore,
            problem_solving_score=req.problemSolvingScore,
            overall_score=req.overallScore,
            recommendation=req.recommendation,
            strengths=req.strengths,
            weaknesses=req.weaknesses,
            feedback=req.feedback,
        )
        db.add(evaluation)
        db.flush()

        # Mark interview completed
        iv.status = "completed"

        # Update application cached interview score
        app.interview_score = req.overallScore

        # Recalculate post-interview final score: 40% skill + 30% resume + 30% interview
        skill = app.skill_match_score or 70.0
        resume = app.resume_score or 70.0
        app.final_score = round(0.40 * skill + 0.30 * resume + 0.30 * req.overallScore, 1)

        if membership and membership.organization_id:
            cand_name = app.candidate.full_name if app.candidate else "Candidate"
            notify_org_recruiters(
                db=db,
                org_id=membership.organization_id,
                title=f"Interview Evaluated: {cand_name}",
                message=f"{user.full_name} submitted evaluation score {round(float(req.overallScore), 1)}% for {cand_name} ({job_title}).",
                notif_type="interview_activity",
                category="interview_activity",
                link="/hr/rankings",
                outbox=outbox,
                actor_user_id=user.id,
            )

        record_audit_log(
            db=db,
            action="interview_evaluated",
            entity_type="interview_evaluation",
            entity_id=evaluation.id,
            user_id=user.id,
            organization_id=membership.organization_id,
            details={
                "interview_id": str(iv.id),
                "score": req.overallScore,
                "recommendation": req.recommendation,
            },
            request=request,
        )

        db.commit()
    except Exception:
        db.rollback()
        raise

    flush_notification_outbox(outbox)
    # Real-time broadcast strictly post-commit
    broadcast_interview_event(
        event_type="interview_evaluated",
        interview_id=str(iv.id),
        application_id=str(app.id),
        job_title=job_title,
        org_id=str(membership.organization_id),
        candidate_id=str(app.candidate_id),
        data={
            "overall_score": req.overallScore,
            "recommendation": req.recommendation,
            "status": iv.status,
            "final_score": app.final_score,
        },
    )
    return {"success": True, "message": "Interview evaluation submitted and application score updated."}

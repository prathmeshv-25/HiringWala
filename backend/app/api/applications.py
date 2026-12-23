import json
import uuid
from typing import Annotated
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.services.cache_service import cache_service
from app.core.security import (
    ORG_ROLE_PERMISSIONS,
    get_current_recruiter_membership,
    get_current_user,
    is_authorized_org_user,
    parse_requested_organization_id,
    resolve_active_recruiter_membership,
)
from app.db.models.application import Application
from app.db.models.job import Job
from app.db.models.organization import OrganizationMembership
from app.db.models.resume import Resume
from app.db.models.user import User
from app.schemas.application import ApplicationCreateRequest, ApplicationStatusUpdateRequest
from app.services.audit.audit_service import record_audit_log
from app.services.notifications.notification_service import (
    broadcast_application_update,
    broadcast_new_application,
    broadcast_notification,
    create_notification,
    flush_notification_outbox,
    notif_to_dict,
    notify_org_recruiters,
)
from app.services.profile.profile_completeness_service import calculate_profile_completeness
from app.services.screening.screening_service import execute_application_screening

router = APIRouter(prefix="/applications", tags=["Applications"])


_INTERNAL_REVIEW_ANALYSIS_KEYS = frozenset(
    {
        "humanreview",
        "human_review",
        "needshumanreview",
        "needs_human_review",
        "humanreviewreasons",
        "human_review_reasons",
        "recruiteroverride",
        "recruiter_override",
        "recruiteroverridescore",
        "recruiter_override_score",
        "recruiteroverridenotes",
        "recruiter_override_notes",
    }
)


def _is_internal_review_key(key: object) -> bool:
    return isinstance(key, str) and key.strip().lower() in _INTERNAL_REVIEW_ANALYSIS_KEYS


def _strip_internal_review_keys(value):
    if isinstance(value, dict):
        return {
            k: _strip_internal_review_keys(v)
            for k, v in value.items()
            if not _is_internal_review_key(k)
        }
    if isinstance(value, list):
        return [_strip_internal_review_keys(item) for item in value]
    if isinstance(value, str):
        stripped = value.strip()
        if stripped.startswith(("{", "[")):
            try:
                parsed = json.loads(stripped)
            except Exception:
                return None
            if isinstance(parsed, (dict, list)):
                return json.dumps(_strip_internal_review_keys(parsed))
            return None
    return value


def _serialize_analysis_data(raw_analysis_data: str | dict | list | None, include_internal_review: bool) -> str | dict | list | None:
    """Returns a candidate-safe copy of analysis_data unless `include_internal_review` is True.
    Matches internal review keys case-insensitively across nested dicts, lists, and JSON strings,
    and fails closed on unparseable candidate-facing strings without mutating the ORM object.
    """
    if raw_analysis_data is None:
        return None
    if include_internal_review:
        if isinstance(raw_analysis_data, (dict, list)):
            return json.loads(json.dumps(raw_analysis_data))
        return raw_analysis_data

    if isinstance(raw_analysis_data, (dict, list)):
        return _strip_internal_review_keys(raw_analysis_data)

    if isinstance(raw_analysis_data, str):
        stripped = raw_analysis_data.strip()
        if not stripped:
            return None
        try:
            parsed = json.loads(stripped)
        except Exception:
            return None
        if isinstance(parsed, (dict, list)):
            return json.dumps(_strip_internal_review_keys(parsed))
        return None

    return None


def application_to_dict(app: Application, include_internal_review: bool = False) -> dict:
    cand = app.candidate
    prof = cand.candidate_profile if cand else None
    job = app.job
    org = job.organization if job else None
    skills = [cs.skill.name for cs in prof.skills if cs.skill] if prof else []

    return {
        "id": str(app.id),
        "application_id": str(app.id),
        "job_id": str(app.job_id),
        "jobId": str(app.job_id),
        "candidate_id": str(app.candidate_id),
        "candidateId": str(app.candidate_id),
        "job_title": job.title if job else "Role",
        "jobTitle": job.title if job else "Role",
        "company_name": org.name if org else "Company",
        "company": org.name if org else "Company",
        "candidate_name": cand.full_name if cand else "Candidate",
        "candidateName": cand.full_name if cand else "Candidate",
        "candidate_email": cand.email if cand else "",
        "candidateEmail": cand.email if cand else "",
        "candidate_phone": cand.phone if cand else None,
        "college": prof.college if prof and prof.college else "",
        "degree": prof.degree if prof and prof.degree else "",
        "education": (prof.education_summary or prof.degree or "Bachelor's") if prof else "Bachelor's",
        "experience": prof.total_experience_years if prof and prof.total_experience_years is not None else 0,
        "skills": skills,
        "about": prof.summary if prof else "",
        "location": (prof.location if prof and prof.location else (job.location if job else "Remote")),
        "workplaceType": job.workplace_type if job else "Remote",
        "status": app.status,
        "cover_letter": app.cover_letter,
        "coverLetter": app.cover_letter,
        "expected_ctc": getattr(app, "expected_ctc", None),
        "expectedCtc": getattr(app, "expected_ctc", None),
        "notice_period": getattr(app, "notice_period", None),
        "noticePeriod": getattr(app, "notice_period", None),
        "resume_url": app.resume_url,
        "resumeUrl": app.resume_url,
        "resume_filename": app.resume_filename,
        "resumeFilename": app.resume_filename,
        "resumeUploaded": bool(app.resume_url or app.resume_id),
        "ai_score": app.ai_score,
        "matchScore": app.ai_score,
        "skill_match_score": app.skill_match_score,
        "skillMatchScore": app.skill_match_score,
        "resume_score": app.resume_score,
        "resumeScore": app.resume_score,
        "interview_score": app.interview_score,
        "interviewScore": app.interview_score,
        "final_score": app.final_score,
        "finalScore": app.final_score,
        "ranking_position": app.ranking_position,
        "ai_notes": app.ai_notes,
        "analysis_data": _serialize_analysis_data(
            app.analysis_data,
            include_internal_review=include_internal_review,
        ),
        "skills_required": job.required_skills if job else "",
        "created_at": app.created_at.isoformat() if app.created_at else "",
        "appliedDate": app.created_at.strftime("%Y-%m-%d") if app.created_at else "",
        "applied_at": app.created_at.isoformat() if app.created_at else "",
        "updated_at": app.updated_at.isoformat() if hasattr(app, "updated_at") and app.updated_at else (app.created_at.isoformat() if app.created_at else ""),
    }


@router.post("", response_model=dict, status_code=status.HTTP_201_CREATED)
async def submit_application(
    req: ApplicationCreateRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    request: Request,
    db: Annotated[Session, Depends(get_db)],
):
    if current_user.role != "candidate" and current_user.role != "admin":
        raise HTTPException(status_code=403, detail="Only candidates can submit job applications.")

    target_job_id = req.jobId or req.job_id
    if not target_job_id:
        raise HTTPException(status_code=400, detail="Job ID is required.")

    job = None
    try:
        j_uuid = uuid.UUID(target_job_id)
        job = db.query(Job).filter(Job.id == j_uuid).first()
    except (ValueError, TypeError):
        job = None

    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")
    if job.status != "Active":
        raise HTTPException(status_code=400, detail="This job is not currently accepting applications.")

    # Check for duplicate application
    existing = (
        db.query(Application)
        .filter(Application.candidate_id == current_user.id, Application.job_id == job.id)
        .first()
    )
    if existing:
        raise HTTPException(status_code=409, detail="You have already submitted an application for this role.")

    # Server-side profile completeness and mandatory application eligibility verification
    completeness = calculate_profile_completeness(current_user, db)

    if not completeness.get("has_resume"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "message": "A valid uploaded resume is mandatory before applying for jobs. Please upload your resume in PDF or DOCX format.",
                "error_code": "RESUME_REQUIRED",
                "target_section": "Resume Onboarding",
                "missing_fields": ["resume"],
                "missing_mandatory_fields": ["resume"],
                "incomplete_sections": ["Uploaded Resume (PDF/DOCX)"],
                "completion_percentage": completeness["percentage"],
                "eligibility_threshold": 85.0,
                "is_eligible": False,
                "checklist": completeness["checklist"],
            },
        )

    if not completeness.get("is_eligible") or completeness.get("percentage", 0) < 85.0:
        missing_keys = completeness.get("missing_mandatory_fields", [])
        missing_details = completeness.get("missing_mandatory_details", [])
        incomplete_sections = completeness.get("incomplete_sections", [])
        missing_names = ", ".join(missing_keys) if missing_keys else "85% completion threshold unmet"
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "message": f"Candidate profile does not meet mandatory application eligibility. All mandatory requirements and an 85% profile completion score are required ({missing_names}).",
                "error_code": "ELIGIBILITY_REQUIREMENTS_UNMET",
                "missing_fields": completeness.get("missing_required_fields", []),
                "missing_mandatory_fields": missing_keys,
                "missing_mandatory_details": missing_details,
                "incomplete_sections": incomplete_sections,
                "completion_percentage": completeness["percentage"],
                "eligibility_threshold": 85.0,
                "is_eligible": False,
                "checklist": completeness["checklist"],
                "optional_suggestions": completeness.get("optional_suggestions", []),
            },
        )

    # Find latest or primary resume that is valid
    resume = (
        db.query(Resume)
        .filter(Resume.candidate_id == current_user.id, Resume.extraction_status != "failed")
        .order_by(Resume.is_primary.desc(), Resume.created_at.desc())
        .first()
    )
    if not resume:
        # Fallback to any latest resume
        resume = (
            db.query(Resume)
            .filter(Resume.candidate_id == current_user.id)
            .order_by(Resume.created_at.desc())
            .first()
        )

    resume_url = req.resumeUrl or req.resume_url or (f"/api/resumes/{resume.id}/download" if resume else None)
    resume_filename = req.resumeFilename or req.resume_filename or (resume.filename if resume else "resume.pdf")

    outbox: list[dict] = []
    cand_notif_payload: dict | None = None
    try:
        app = Application(
            job_id=job.id,
            candidate_id=current_user.id,
            resume_id=resume.id if resume else None,
            cover_letter=req.coverLetter or req.cover_letter,
            expected_ctc=req.expectedCtc or req.expected_ctc,
            notice_period=req.noticePeriod or req.notice_period,
            resume_url=resume_url,
            resume_filename=resume_filename,
            status="applied",
        )
        db.add(app)
        db.flush()

        # Automatically execute 3-layer screening within savepoint for transactional safety
        screening_done = False
        try:
            with db.begin_nested():
                execute_application_screening(db, app.id, auto_commit=False)
                screening_done = True
        except Exception as screen_err:
            print(f"Warning: automatic screening notice: {screen_err}")

        # Stage candidate confirmation & org recruiter alerts atomically
        cand_notif = create_notification(
            db=db,
            user_id=current_user.id,
            title="Application Submitted",
            message=f"Your application for {job.title} at {job.organization.name if job.organization else 'our team'} was successfully received.",
            notif_type="application_status",
            category="application_status",
            link="/candidate/applications",
            broadcast=False,
            broadcast_ws=False,
            outbox=outbox,
        )
        if cand_notif is not None:
            cand_notif_payload = notif_to_dict(cand_notif)

        notify_org_recruiters(
            db=db,
            org_id=job.organization_id,
            title=f"New Application: {job.title}",
            message=f"{current_user.full_name} applied for {job.title}.",
            notif_type="new_application",
            category="new_applications",
            link=f"/hr/candidates/{app.id}",
            outbox=outbox,
            actor_user_id=current_user.id,
            broadcast_ws=False,
        )

        if screening_done and app.ai_score is not None:
            notify_org_recruiters(
                db=db,
                org_id=job.organization_id,
                title=f"AI Screening Complete: {current_user.full_name}",
                message=f"Automated 3-layer screening scored {current_user.full_name} at {round(float(app.ai_score), 1)}% for {job.title}.",
                notif_type="screening_complete",
                category="ai_screening_complete",
                link=f"/hr/candidates/{app.id}",
                outbox=outbox,
                actor_user_id=current_user.id,
                broadcast_ws=False,
            )

        record_audit_log(
            db=db,
            action="application_submitted",
            entity_type="application",
            entity_id=app.id,
            user_id=current_user.id,
            organization_id=job.organization_id,
            request=request,
        )

        db.commit()
        db.refresh(app)
    except Exception:
        db.rollback()
        raise

    await cache_service.invalidate_application_caches(org_id=job.organization_id, job_id=job.id)

    # Real-time broadcasts & optional emails fire only AFTER DB commit succeeds
    if cand_notif_payload is not None:
        broadcast_notification(cand_notif_payload)
    flush_notification_outbox(outbox)
    broadcast_new_application(
        application_id=str(app.id),
        job_id=str(job.id),
        job_title=job.title,
        org_id=str(job.organization_id),
        candidate_id=str(current_user.id),
        candidate_name=current_user.full_name,
        status=app.status,
    )
    return {"success": True, "data": application_to_dict(app, include_internal_review=False), "message": "Application submitted successfully."}


@router.get("", response_model=dict)
@router.get("/organization", response_model=dict)
def get_applications(
    request: Request,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    job_id: str | None = None,
    status: str | None = None,
    search: str | None = None,
):
    if current_user.role == "candidate":
        return get_my_applications(current_user=current_user, db=db)

    if current_user.role not in ("hr", "recruiter", "hiring_manager", "admin"):
        raise HTTPException(status_code=403, detail="Unauthorized to access applications.")

    # Validate explicit org header even for platform admins so malformed UUIDs consistently return 400.
    parse_requested_organization_id(request)

    membership = None
    if current_user.role != "admin":
        membership = resolve_active_recruiter_membership(user=current_user, db=db, request=request)
        if not membership:
            raise HTTPException(status_code=403, detail="No organization membership found.")
        org_perms = ORG_ROLE_PERMISSIONS.get((membership.role or "").lower(), set())
        if "view_candidates" not in org_perms:
            raise HTTPException(status_code=403, detail="Insufficient permissions to view candidate applications.")

    query = db.query(Application).join(Job)
    if membership and current_user.role != "admin":
        query = query.filter(Job.organization_id == membership.organization_id)

    if job_id:
        try:
            j_uuid = uuid.UUID(job_id)
            query = query.filter(Application.job_id == j_uuid)
        except ValueError:
            pass

    if status and status.lower() != "all":
        query = query.filter(Application.status == status)

    if search:
        s = f"%{search.lower()}%"
        query = query.join(Application.candidate).filter(
            (User.full_name.ilike(s)) | (User.email.ilike(s)) | (Job.title.ilike(s))
        )

    apps = query.order_by(Application.created_at.desc()).all()
    return {"success": True, "data": [application_to_dict(a, include_internal_review=True) for a in apps]}


@router.get("/mine", response_model=dict)
@router.get("/my", response_model=dict)
def get_my_applications(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    apps = (
        db.query(Application)
        .filter(Application.candidate_id == current_user.id)
        .order_by(Application.created_at.desc())
        .all()
    )
    return {"success": True, "data": [application_to_dict(a, include_internal_review=False) for a in apps]}


@router.get("/candidate", response_model=dict)
def get_candidate_applications_alias(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    return get_my_applications(current_user=current_user, db=db)


@router.get("/job/{job_id}", response_model=dict)
def get_job_applications(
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

    if user.role != "admin" and (not membership or job.organization_id != membership.organization_id):
        raise HTTPException(status_code=403, detail="Unauthorized to access applications for this job.")
    if user.role != "admin" and membership:
        org_perms = ORG_ROLE_PERMISSIONS.get((membership.role or "").lower(), set())
        if "view_candidates" not in org_perms:
            raise HTTPException(status_code=403, detail="Insufficient permissions to view candidate applications.")

    apps = (
        db.query(Application)
        .filter(Application.job_id == job.id)
        .order_by(Application.created_at.desc())
        .all()
    )
    return {"success": True, "data": [application_to_dict(a, include_internal_review=True) for a in apps]}


@router.get("/{app_id}", response_model=dict)
def get_application_details(
    app_id: str,
    request: Request,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    try:
        a_uuid = uuid.UUID(app_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid application ID format.")

    app = db.query(Application).filter(Application.id == a_uuid).first()
    if not app:
        raise HTTPException(status_code=404, detail="Application not found.")

    # Determine response audience strictly from authorized access path and active organization context.
    is_owner = app.candidate_id == current_user.id
    is_authorized_recruiter = is_authorized_org_user(
        user=current_user,
        target_org_id=app.job.organization_id if app.job else None,
        db=db,
        request=request,
        required_permissions=("view_candidates",),
    )

    if not is_owner and not is_authorized_recruiter:
        raise HTTPException(status_code=403, detail="Access denied to this application.")

    return {
        "success": True,
        "data": application_to_dict(app, include_internal_review=is_authorized_recruiter),
    }


@router.patch("/{app_id}/status", response_model=dict)
async def update_application_status(
    app_id: str,
    req: ApplicationStatusUpdateRequest,
    current_recruiter: Annotated[tuple[User, OrganizationMembership], Depends(get_current_recruiter_membership)],
    request: Request,
    db: Annotated[Session, Depends(get_db)],
):
    user, membership = current_recruiter

    try:
        a_uuid = uuid.UUID(app_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid application ID format.")

    app = db.query(Application).filter(Application.id == a_uuid).first()
    if not app:
        raise HTTPException(status_code=404, detail="Application not found.")

    # Enforce tenant isolation!
    if user.role != "admin" and (not app.job or not membership or app.job.organization_id != membership.organization_id):
        raise HTTPException(status_code=403, detail="Unauthorized to modify this application.")

    old_status = app.status
    status_label = req.status.replace("_", " ").title()
    job_title = app.job.title if app.job else ""
    cand_category = "shortlist_rejection" if req.status in {"shortlisted", "rejected", "hired"} else "application_status"
    outbox: list[dict] = []
    try:
        app.status = req.status
        if req.notes:
            app.notes = f"{app.notes or ''}\n[Status Change Note by {user.full_name}]: {req.notes}".strip()

        # In-app & optional email notification for candidate
        create_notification(
            db=db,
            user_id=app.candidate_id,
            title=f"Application Status Updated: {status_label}",
            message=f"Your application status for {job_title} was moved to '{status_label}'.",
            notif_type="shortlist" if req.status == "shortlisted" else "application_status",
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
                title=f"Candidate Stage Updated: {cand_name}",
                message=f"{cand_name} ({job_title}) was moved to '{status_label}' by {user.full_name}.",
                notif_type="shortlist_update",
                category="shortlist_updates",
                link=f"/hr/candidates/{app.id}",
                outbox=outbox,
                actor_user_id=user.id,
                broadcast_ws=False,
            )

        record_audit_log(
            db=db,
            action="application_status_updated",
            entity_type="application",
            entity_id=app.id,
            user_id=user.id,
            organization_id=membership.organization_id,
            details={"old_status": old_status, "new_status": req.status},
            request=request,
        )

        db.commit()
        db.refresh(app)
    except Exception:
        db.rollback()
        raise

    await cache_service.invalidate_application_caches(org_id=membership.organization_id, job_id=app.job_id)

    # Real-time scoped broadcasts execute strictly after commit
    flush_notification_outbox(outbox)
    broadcast_application_update(
        application_id=str(app.id),
        job_id=str(app.job_id),
        job_title=job_title,
        org_id=str(membership.organization_id),
        candidate_id=str(app.candidate_id),
        old_status=old_status,
        new_status=req.status,
        extra_data={"notes": req.notes},
    )
    return {"success": True, "data": application_to_dict(app, include_internal_review=True), "message": f"Status updated to '{req.status}'."}


@router.delete("/{app_id}", response_model=dict)
def withdraw_application(
    app_id: str,
    current_user: Annotated[User, Depends(get_current_user)],
    request: Request,
    db: Annotated[Session, Depends(get_db)],
):
    try:
        a_uuid = uuid.UUID(app_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid application ID format.")

    app = db.query(Application).filter(Application.id == a_uuid).first()
    if not app:
        raise HTTPException(status_code=404, detail="Application not found.")

    if app.candidate_id != current_user.id and current_user.role != "admin":
        raise HTTPException(status_code=403, detail="You can only withdraw your own applications.")

    outbox: list[dict] = []
    job_org_id = app.job.organization_id if app.job else None
    job_title = app.job.title if app.job else "Position"
    try:
        if job_org_id:
            notify_org_recruiters(
                db=db,
                org_id=job_org_id,
                title=f"Application Withdrawn: {job_title}",
                message=f"{current_user.full_name} withdrew their application for {job_title}.",
                notif_type="shortlist_update",
                category="shortlist_updates",
                link="/hr/candidates",
                outbox=outbox,
                actor_user_id=current_user.id,
            )

        record_audit_log(
            db=db,
            action="application_withdrawn",
            entity_type="application",
            entity_id=app.id,
            user_id=current_user.id,
            organization_id=job_org_id,
            request=request,
        )

        db.delete(app)
        db.commit()
    except Exception:
        db.rollback()
        raise
    flush_notification_outbox(outbox)
    return {"success": True, "message": "Application withdrawn successfully."}

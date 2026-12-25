import logging
import uuid
from typing import Annotated
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.services.cache_service import cache_service
from app.core.security import (
    ORG_ROLE_PERMISSIONS,
    authenticate_access_token,
    get_current_recruiter_membership,
    get_current_user,
    is_authorized_org_user,
    require_org_role,
)
from app.db.models.job import Job
from app.db.models.organization import OrganizationMembership
from app.db.models.user import User
from app.schemas.job import JobCreateRequest, JobResponse, JobUpdateRequest, normalize_job_status
from app.services.audit.audit_service import record_audit_log
from app.services.notifications.notification_service import (
    flush_notification_outbox,
    notify_matching_candidates_for_published_job,
)

logger = logging.getLogger("hiringwala.jobs")
router = APIRouter(prefix="/jobs", tags=["Jobs"])
settings = get_settings()


def job_to_dict(job: Job) -> dict:
    return {
        "id": str(job.id),
        "organization_id": str(job.organization_id),
        "company_name": job.organization.name if job.organization else "Company",
        "company": job.organization.name if job.organization else "Company",
        "title": job.title,
        "department": job.department,
        "location": job.location,
        "workplace_type": job.workplace_type,
        "employment_type": job.employment_type,
        "experience_level": job.experience_level,
        "experience_min": job.minimum_experience_years,
        "education_requirement": job.education_requirement,
        "description": job.raw_description,
        "responsibilities": job.responsibilities,
        "qualifications": job.qualifications,
        "skills_required": job.required_skills,
        "preferred_skills": job.preferred_skills,
        "salary_min": job.salary_min,
        "salary_max": job.salary_max,
        "salary_currency": job.salary_currency,
        "salaryMin": job.salary_min,
        "salaryMax": job.salary_max,
        "salaryCurrency": job.salary_currency,
        "status": job.status,
        "applicants_count": len(job.applications) if job.applications else 0,
        "applicantsCount": len(job.applications) if job.applications else 0,
        "created_at": job.created_at.isoformat() if job.created_at else "",
        "updated_at": job.updated_at.isoformat() if job.updated_at else (job.created_at.isoformat() if job.created_at else ""),
    }


def _validate_job_ready_to_publish(title: str | None, description: str | None, location: str | None) -> None:
    """Enforces minimum completeness before transitioning or saving a job as Active."""
    missing: list[str] = []
    if len((title or "").strip()) < 2:
        missing.append("title (minimum 2 characters)")
    if len((description or "").strip()) < 10:
        missing.append("description (minimum 10 characters)")
    if not (location or "").strip():
        missing.append("location")
    if missing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Complete required fields before publishing job: {', '.join(missing)}.",
        )


@router.get("", response_model=dict)
async def list_jobs(
    db: Annotated[Session, Depends(get_db)],
    search: str | None = None,
    location: str | None = None,
    department: str | None = None,
    status_filter: str | None = "Active",
):
    # Public listing strictly discloses Active jobs only regardless of status_filter.
    normalized_filter = (status_filter or "Active").strip().lower()
    if normalized_filter not in ("active", "all"):
        return {"success": True, "data": []}

    cache_key = cache_service.make_key(
        "jobs", "list", "public",
        search or "any",
        location or "any",
        department or "any",
        "Active",
    )
    cached = await cache_service.get(cache_key)
    if cached is not None:
        return cached

    query = db.query(Job).filter(Job.status == "Active")

    if search:
        s = f"%{search.lower()}%"
        query = query.filter(
            (Job.title.ilike(s)) | (Job.raw_description.ilike(s)) | (Job.required_skills.ilike(s))
        )

    if location:
        query = query.filter(Job.location.ilike(f"%{location}%"))

    if department:
        query = query.filter(Job.department.ilike(f"%{department}%"))

    jobs = query.order_by(Job.created_at.desc()).all()
    result = {"success": True, "data": [job_to_dict(j) for j in jobs]}
    await cache_service.set(cache_key, result, ttl=settings.redis_cache_ttl_jobs)
    return result


@router.get("/my", response_model=dict)
@router.get("/organization/mine", response_model=dict)
async def get_my_organization_jobs(
    current_recruiter: Annotated[tuple[User, OrganizationMembership], Depends(get_current_recruiter_membership)],
    db: Annotated[Session, Depends(get_db)],
    status_filter: str | None = Query(default=None, alias="status"),
):
    user, membership = current_recruiter
    norm_status = (status_filter or "").strip().lower()
    use_filter = norm_status and norm_status != "all"
    cache_key = (
        cache_service.make_key("jobs", "list", "org", str(membership.organization_id), norm_status)
        if use_filter
        else cache_service.make_key("jobs", "list", "org", str(membership.organization_id))
    )
    cached = await cache_service.get(cache_key)
    if cached is not None:
        return cached
    query = db.query(Job).filter(Job.organization_id == membership.organization_id)
    if use_filter:
        try:
            exact_status = normalize_job_status(norm_status)
            query = query.filter(Job.status == exact_status)
        except ValueError as err:
            raise HTTPException(status_code=400, detail=str(err)) from err
    jobs = query.order_by(Job.created_at.desc()).all()
    result = {"success": True, "data": [job_to_dict(j) for j in jobs]}
    await cache_service.set(cache_key, result, ttl=settings.redis_cache_ttl_jobs)
    return result


async def _can_view_non_active_job(request: Request, job: Job, db: Session) -> bool:
    """Checks if caller holds authenticated platform admin or active owning-org recruiter access."""
    auth_header = request.headers.get("Authorization")
    if not auth_header:
        return False

    scheme, _, param = auth_header.strip().partition(" ")
    if scheme.lower() != "bearer" or not param.strip():
        return False

    user = await authenticate_access_token(param.strip(), db)
    return is_authorized_org_user(
        user=user,
        target_org_id=job.organization_id,
        db=db,
        request=request,
        required_permissions=("manage_jobs", "view_jobs"),
    )


@router.get("/{job_id}", response_model=dict)
async def get_job(job_id: str, request: Request, db: Annotated[Session, Depends(get_db)]):
    try:
        j_uuid = uuid.UUID(job_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid job ID format.")

    # Public detail cache only ever stores/serves Active jobs to avoid exposing Draft/Paused/Closed roles.
    cache_key = cache_service.make_key("jobs", "detail", str(j_uuid))
    cached = await cache_service.get(cache_key)
    if cached is not None and cached.get("data", {}).get("status") == "Active":
        return cached

    job = db.query(Job).filter(Job.id == j_uuid).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")

    if job.status != "Active":
        if not await _can_view_non_active_job(request, job, db):
            raise HTTPException(status_code=404, detail="Job not found.")
        return {"success": True, "data": job_to_dict(job)}

    result = {"success": True, "data": job_to_dict(job)}
    await cache_service.set(cache_key, result, ttl=settings.redis_cache_ttl_jobs)
    return result


@router.post("", response_model=dict, status_code=status.HTTP_201_CREATED)
async def create_job(
    req: JobCreateRequest,
    current_recruiter: Annotated[tuple[User, OrganizationMembership], Depends(require_org_role("owner", "admin", "recruiter"))],
    request: Request,
    db: Annotated[Session, Depends(get_db)],
):
    user, membership = current_recruiter
    target_status = req.status or "Active"
    if target_status == "Active":
        _validate_job_ready_to_publish(req.title, req.description, req.location or "Remote")

    outbox: list[dict] = []
    try:
        job = Job(
            organization_id=membership.organization_id,
            created_by_user_id=user.id,
            title=req.title.strip(),
            department=req.department,
            location=(req.location.strip() if req.location and req.location.strip() else ("Remote" if target_status != "Draft" else None)),
            workplace_type=req.workplaceType or "Remote",
            employment_type=req.employmentType or "Full-time",
            experience_level=req.experienceLevel or "Mid",
            minimum_experience_years=req.experienceMin,
            education_requirement=req.educationRequirement,
            required_work_authorization=req.requiredWorkAuthorization,
            raw_description=req.description or "",
            responsibilities=req.responsibilities,
            qualifications=req.qualifications,
            required_skills=req.skillsRequired,
            preferred_skills=req.preferredSkills,
            salary_min=req.salaryMin,
            salary_max=req.salaryMax,
            salary_currency=req.salaryCurrency or "INR",
            status=target_status,
        )
        db.add(job)
        db.flush()

        if target_status == "Active":
            notify_matching_candidates_for_published_job(db, job=job, outbox=outbox)

        record_audit_log(
            db=db,
            action="job_draft_created" if target_status == "Draft" else "job_created",
            entity_type="job",
            entity_id=job.id,
            user_id=user.id,
            organization_id=membership.organization_id,
            details={"title": job.title, "status": job.status},
            request=request,
        )

        db.commit()
        db.refresh(job)
    except Exception:
        db.rollback()
        raise
    await cache_service.invalidate_job_caches(org_id=membership.organization_id)
    flush_notification_outbox(outbox)
    msg = "Job draft saved successfully." if job.status == "Draft" else "Job created successfully."
    return {"success": True, "data": job_to_dict(job), "message": msg}


@router.put("/{job_id}", response_model=dict)
async def update_job(
    job_id: str,
    req: JobUpdateRequest,
    current_recruiter: Annotated[tuple[User, OrganizationMembership], Depends(require_org_role("owner", "admin", "recruiter"))],
    request: Request,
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

    # Enforce tenant isolation! Recruiter must belong to the job's organization
    if job.organization_id != membership.organization_id and user.role != "admin":
        raise HTTPException(status_code=403, detail="You do not have authorization to edit this job.")

    old_status = job.status
    target_status = req.status if req.status is not None else job.status
    candidate_title = req.title.strip() if req.title is not None else job.title
    candidate_desc = req.description if req.description is not None else job.raw_description
    candidate_loc = req.location if req.location is not None else job.location
    if target_status == "Active":
        _validate_job_ready_to_publish(candidate_title, candidate_desc, candidate_loc or ("Remote" if old_status != "Draft" else ""))

    outbox: list[dict] = []
    try:
        if req.title is not None:
            if len(req.title.strip()) < 2:
                raise HTTPException(status_code=400, detail="Job title must be at least 2 characters.")
            job.title = req.title.strip()
        if req.department is not None: job.department = req.department
        if req.location is not None: job.location = req.location.strip() or None
        if req.workplaceType is not None: job.workplace_type = req.workplaceType
        if req.employmentType is not None: job.employment_type = req.employmentType
        if req.experienceLevel is not None: job.experience_level = req.experienceLevel
        if req.experienceMin is not None: job.minimum_experience_years = req.experienceMin
        if req.educationRequirement is not None: job.education_requirement = req.educationRequirement
        if req.description is not None: job.raw_description = req.description
        if req.responsibilities is not None: job.responsibilities = req.responsibilities
        if req.qualifications is not None: job.qualifications = req.qualifications
        if req.skillsRequired is not None: job.required_skills = req.skillsRequired
        if req.preferredSkills is not None: job.preferred_skills = req.preferredSkills
        if req.salaryMin is not None: job.salary_min = req.salaryMin
        if req.salaryMax is not None: job.salary_max = req.salaryMax
        if req.salaryCurrency is not None: job.salary_currency = req.salaryCurrency
        if req.status is not None: job.status = req.status

        if old_status != "Active" and job.status == "Active":
            notify_matching_candidates_for_published_job(db, job=job, outbox=outbox)

        record_audit_log(
            db=db,
            action="job_published" if (old_status == "Draft" and job.status == "Active") else "job_updated",
            entity_type="job",
            entity_id=job.id,
            user_id=user.id,
            organization_id=membership.organization_id,
            details={"updated_fields": list(req.model_dump(exclude_unset=True).keys()), "status": job.status},
            request=request,
        )

        db.commit()
        db.refresh(job)
    except Exception:
        db.rollback()
        raise
    await cache_service.invalidate_job_caches(job_id=job.id, org_id=job.organization_id)
    flush_notification_outbox(outbox)
    return {"success": True, "data": job_to_dict(job), "message": "Job updated successfully."}


async def _transition_job_status(
    *,
    job_id: str,
    new_status_raw: str | None,
    current_recruiter: tuple[User, OrganizationMembership],
    request: Request,
    db: Session,
) -> dict:
    user, membership = current_recruiter

    try:
        j_uuid = uuid.UUID(job_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid job ID format.")

    try:
        new_status = normalize_job_status(new_status_raw, default="Active")
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err

    job = db.query(Job).filter(Job.id == j_uuid).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")

    if job.organization_id != membership.organization_id and user.role != "admin":
        raise HTTPException(status_code=403, detail="Unauthorized to change status of this job.")

    old_status = job.status
    if new_status == "Active":
        _validate_job_ready_to_publish(job.title, job.raw_description, job.location)

    outbox: list[dict] = []
    try:
        job.status = new_status
        if old_status != "Active" and new_status == "Active":
            notify_matching_candidates_for_published_job(db, job=job, outbox=outbox)

        record_audit_log(
            db=db,
            action="job_published" if (old_status == "Draft" and new_status == "Active") else "job_status_changed",
            entity_type="job",
            entity_id=job.id,
            user_id=user.id,
            organization_id=membership.organization_id,
            details={"old_status": old_status, "new_status": new_status},
            request=request,
        )

        db.commit()
        db.refresh(job)
    except Exception:
        db.rollback()
        raise
    await cache_service.invalidate_job_caches(job_id=job.id, org_id=job.organization_id)
    flush_notification_outbox(outbox)
    return {"success": True, "data": job_to_dict(job), "message": f"Job status updated to {new_status}."}


@router.patch("/{job_id}/status", response_model=dict)
async def update_job_status(
    job_id: str,
    status_update: dict,
    current_recruiter: Annotated[tuple[User, OrganizationMembership], Depends(require_org_role("owner", "admin", "recruiter"))],
    request: Request,
    db: Annotated[Session, Depends(get_db)],
):
    return await _transition_job_status(
        job_id=job_id,
        new_status_raw=status_update.get("status", "Active"),
        current_recruiter=current_recruiter,
        request=request,
        db=db,
    )


@router.post("/{job_id}/publish", response_model=dict)
async def publish_draft_job(
    job_id: str,
    current_recruiter: Annotated[tuple[User, OrganizationMembership], Depends(require_org_role("owner", "admin", "recruiter"))],
    request: Request,
    db: Annotated[Session, Depends(get_db)],
):
    """Publishes an existing Draft job after verifying publication requirements."""
    return await _transition_job_status(
        job_id=job_id,
        new_status_raw="Active",
        current_recruiter=current_recruiter,
        request=request,
        db=db,
    )


@router.delete("/{job_id}", response_model=dict)
async def delete_job(
    job_id: str,
    current_recruiter: Annotated[tuple[User, OrganizationMembership], Depends(require_org_role("owner", "admin", "recruiter"))],
    request: Request,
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
        raise HTTPException(status_code=403, detail="Unauthorized to delete this job.")

    org_role = (membership.role or "").lower()
    if user.role != "admin":
        if job.status == "Draft":
            if "manage_jobs" not in ORG_ROLE_PERMISSIONS.get(org_role, set()):
                raise HTTPException(status_code=403, detail="Insufficient permissions to delete this draft job.")
        elif "delete_jobs" not in ORG_ROLE_PERMISSIONS.get(org_role, set()):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Action requires organization role in ['owner', 'admin']. Your organization role is '{org_role}'.",
            )

    job_org_id = job.organization_id
    try:
        record_audit_log(
            db=db,
            action="job_deleted",
            entity_type="job",
            entity_id=job.id,
            user_id=user.id,
            organization_id=membership.organization_id,
            details={"title": job.title},
            request=request,
        )

        db.delete(job)
        db.commit()
    except Exception:
        db.rollback()
        raise
    await cache_service.invalidate_job_caches(job_id=job_id, org_id=job_org_id)
    try:
        from app.services.semantic_matching_service import semantic_matching_service
        await semantic_matching_service.invalidate_job_cache(j_uuid)
    except Exception:
        pass
    return {"success": True, "message": "Job deleted successfully."}


@router.post("/{job_id}/embeddings/regenerate", response_model=dict)
async def regenerate_job_embeddings(
    job_id: str,
    current_recruiter: Annotated[tuple[User, OrganizationMembership], Depends(require_org_role("owner", "admin", "recruiter", "hiring_manager"))],
    db: Annotated[Session, Depends(get_db)],
    provider: str | None = Query(None, description="External AI provider (must be 'gemini')."),
):
    """Regenerates vector section embeddings for a job.
    Enforces RBAC: organization recruiter/member or admin and Gemini-only provider policy.
    Never exposes raw vector embeddings in response.
    """
    from app.services.embedding_service import resolve_embedding_provider

    resolved_provider = resolve_embedding_provider(provider)
    user, membership = current_recruiter

    try:
        j_uuid = uuid.UUID(job_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid job ID format.")

    job = db.query(Job).filter(Job.id == j_uuid).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")

    if job.organization_id != membership.organization_id and user.role != "admin":
        raise HTTPException(status_code=403, detail="Unauthorized to modify embeddings for this job.")

    from app.services import embedding_pipeline
    from app.services.semantic_matching_service import semantic_matching_service

    result = await embedding_pipeline.process_job_embeddings(
        db, j_uuid, force_regenerate=True, provider=resolved_provider
    )
    if result.get("status") == "completed":
        await semantic_matching_service.invalidate_job_cache(j_uuid)

    return {
        "success": result.get("status") == "completed",
        "job_id": str(j_uuid),
        "status": result.get("status", "failed"),
        "sections_count": result.get("total_sections", 0),
        "sections_generated": result.get("sections_generated", 0),
        "sections_reused": result.get("sections_reused", 0),
        "model_name": result.get("model_name", settings.embedding_model),
        "dimensions": result.get("dimensions", settings.embedding_dimensions),
    }


@router.get("/{job_id}/embeddings/status", response_model=dict)
async def get_job_embeddings_status(
    job_id: str,
    current_recruiter: Annotated[tuple[User, OrganizationMembership], Depends(require_org_role("owner", "admin", "recruiter", "hiring_manager"))],
    db: Annotated[Session, Depends(get_db)],
):
    """Retrieves durable status of job vector section embeddings without exposing raw vectors."""
    user, membership = current_recruiter

    try:
        j_uuid = uuid.UUID(job_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid job ID format.")

    job = db.query(Job).filter(Job.id == j_uuid).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")

    if job.organization_id != membership.organization_id and user.role != "admin":
        raise HTTPException(status_code=403, detail="Unauthorized to view embeddings for this job.")

    from app.services.embedding_pipeline import get_target_embedding_status

    status_info = get_target_embedding_status(db, "job", j_uuid)

    return {
        "success": True,
        "job_id": str(j_uuid),
        **status_info,
    }


@router.get("/{job_id}/semantic-matches", response_model=dict)
async def get_job_semantic_matches(
    job_id: str,
    current_recruiter: Annotated[tuple[User, OrganizationMembership], Depends(require_org_role("owner", "admin", "recruiter", "hiring_manager"))],
    db: Annotated[Session, Depends(get_db)],
    page: int = Query(1, ge=1, description="Page number"),
    page_size: int = Query(20, ge=1, le=100, description="Items per page"),
    min_score: float | None = Query(None, ge=0.0, le=100.0, description="Filter candidates by minimum semantic match score"),
):
    """Retrieves paginated semantic matches for all candidates who applied to this job.
    Includes section-level breakdown and alignment evidence.
    Strictly forbids and strips raw vector embeddings.
    """
    user, membership = current_recruiter

    try:
        j_uuid = uuid.UUID(job_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid job ID format.")

    job = db.query(Job).filter(Job.id == j_uuid).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")

    if job.organization_id != membership.organization_id and user.role != "admin":
        raise HTTPException(status_code=403, detail="Unauthorized to view matches for this job.")

    from app.db.models.application import Application
    from app.db.models.candidate_profile import CandidateProfile
    from app.services.semantic_matching_service import semantic_matching_service

    applications = (
        db.query(Application)
        .filter(Application.job_id == j_uuid)
        .order_by(Application.created_at.desc())
        .all()
    )

    matches = []
    for app in applications:
        match_data = None
        if app.resume_id:
            try:
                match_data = await semantic_matching_service.match_resume_to_job(
                    db=db,
                    resume_id=app.resume_id,
                    job_id=j_uuid,
                )
            except Exception as match_err:
                logger.debug("Failed semantic match computation for app %s: %s", app.id, match_err)

        cand_name = "Candidate"
        if app.candidate:
            if getattr(app.candidate, "full_name", None):
                cand_name = app.candidate.full_name
            elif getattr(app.candidate, "email", None):
                cand_name = app.candidate.email.split("@")[0]

        sem_score = match_data.get("semantic_score", 0.0) if match_data else 0.0
        if min_score is not None and sem_score < min_score:
            continue

        item = {
            "application_id": str(app.id),
            "candidate_id": str(app.candidate_id),
            "candidate_name": cand_name,
            "overall_score": app.ai_score,
            "status": app.status,
            "applied_at": app.created_at.isoformat() if app.created_at else None,
            "semantic_match": {
                "score": sem_score,
                "raw_cosine_similarity": match_data.get("raw_cosine_similarity", 0.0) if match_data else 0.0,
                "embedding_status": match_data.get("embedding_status", "unavailable") if match_data else "unavailable",
                "section_scores": match_data.get("section_scores", {}) if match_data else {},
                "evidence_sections": match_data.get("evidence_sections", []) if match_data else [],
                "explanation": match_data.get("explanation", "") if match_data else "Semantic match not available.",
            },
        }
        matches.append(item)

    matches.sort(key=lambda x: x["semantic_match"]["score"], reverse=True)

    total = len(matches)
    start_idx = (page - 1) * page_size
    end_idx = start_idx + page_size
    paged_items = matches[start_idx:end_idx]

    return {
        "success": True,
        "job_id": str(j_uuid),
        "job_title": job.title,
        "page": page,
        "page_size": page_size,
        "total_candidates": total,
        "matches": paged_items,
    }

from datetime import datetime, timedelta, timezone
import logging
import os
import secrets
import time
import uuid
from pathlib import Path
from typing import Annotated
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, UploadFile, status
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.core.rate_limit import rate_limit
from app.core.security import (
    ORG_ROLE_PERMISSIONS,
    _decode_and_validate_jwt_claims,
    authenticate_access_token,
    get_current_user,
    parse_requested_organization_id,
    require_role,
)
from app.core.tickets import TicketService
from app.db.models.application import Application
from app.db.models.candidate_profile import CandidateProfile
from app.db.models.job import Job
from app.db.models.organization import OrganizationMembership
from app.db.models.resume import Resume
from app.db.models.skill import CandidateSkill, Skill
from app.db.models.storage_deletion_job import StorageDeletionJob
from app.db.models.user import User
from app.services.audit.audit_service import record_audit_log
from app.services.consent import (
    ConsentRequiredError,
    ConsentService,
    ConsentVerificationError,
)
from app.services.embedding_service import resolve_embedding_provider
from app.services.embedding_worker import enqueue_resume_embedding_job_if_consented

logger = logging.getLogger("hiringwala.resumes")
settings = get_settings()
from app.services.llm.llm_service import extract_candidate_from_text
from app.services.parsing.resume_extractor import extract_resume_text
from app.services.profile.profile_completeness_service import (
    calculate_profile_completeness,
    prefill_profile_from_parsed_candidate,
)
from app.services.scoring.skill_matcher import normalize_skill
from app.services.storage.storage_service import (
    StorageDeleteError,
    cleanup_temporary_resume_file,
    cleanup_uncommitted_upload,
    create_supabase_signed_url,
    delete_from_storage,
    download_from_supabase_storage,
    save_uploaded_resume,
)

router = APIRouter(prefix="/resumes", tags=["Resumes & Private Storage"])


# Distributed single-use download tickets backed by Redis with thread-safe in-memory fallback
async def _resolve_user_from_request_or_ticket(
    request: Request,
    ticket: str | None,
    resume_id: str,
    db: Session,
) -> tuple[User, dict | None]:
    """Authenticates user either from Authorization Bearer header or single-use download ticket.
    Strictly forbids raw JWTs in URL query parameters.
    Returns (user, ticket_payload) where ticket_payload is set only for ticket auth.
    """
    if "token" in request.query_params:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Authentication tokens in URL query parameters are prohibited for security.",
        )

    # 1. Single-use download ticket check (atomic Redis GETDEL / fallback)
    if ticket:
        payload = await TicketService.consume_ticket("rdt", ticket)
        if not payload:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid, expired, or already consumed download ticket.",
                headers={"WWW-Authenticate": "Bearer"},
            )
        ticket_resume_id = payload.get("resume_id")
        ticket_user_id = payload.get("user_id")

        if ticket_resume_id != resume_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Download ticket does not match the requested resume resource.",
            )
        try:
            user_uuid = uuid.UUID(ticket_user_id)
        except (ValueError, TypeError):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid ticket user ID.")
        user = db.query(User).filter(User.id == user_uuid).first()
        if not user or not user.is_active:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="User account is inactive or not found.")
        return user, payload

    # 2. Authorization Bearer header
    auth_header = request.headers.get("Authorization")
    raw_token = None
    if auth_header:
        scheme, _, param = auth_header.strip().partition(" ")
        if scheme.lower() == "bearer" and param.strip():
            raw_token = param.strip()

    if not raw_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required. Please provide a Bearer token or download ticket.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user = await authenticate_access_token(raw_token, db)
    return user, None


def _resolve_active_recruiter_org_id(
    user: User,
    db: Session,
    request: Request | None = None,
    ticket_payload: dict | None = None,
) -> uuid.UUID | None:
    """Resolves the recruiter's single active organization ID for resume access.
    Precedence:
    1. Bound 'organization_id' in single-use download ticket (must match any explicit org header).
    2. Explicit 'X-Organization-Id' header or 'organization_id' query param.
    3. Verified JWT 'org_id' claim.
    4. User's deterministic primary OrganizationMembership.
    Requires active membership whose org role includes 'view_candidates'.
    """
    requested_org_uuid = parse_requested_organization_id(request)

    membership: OrganizationMembership | None = None

    if ticket_payload is not None:
        ticket_org_id = ticket_payload.get("organization_id")
        if not ticket_org_id:
            return None
        try:
            ticket_org_uuid = uuid.UUID(str(ticket_org_id).strip())
        except (ValueError, TypeError):
            return None
        if requested_org_uuid is not None and requested_org_uuid != ticket_org_uuid:
            return None
        membership = (
            db.query(OrganizationMembership)
            .filter(
                OrganizationMembership.user_id == user.id,
                OrganizationMembership.organization_id == ticket_org_uuid,
            )
            .first()
        )
    elif requested_org_uuid is not None:
        membership = (
            db.query(OrganizationMembership)
            .filter(
                OrganizationMembership.user_id == user.id,
                OrganizationMembership.organization_id == requested_org_uuid,
            )
            .first()
        )
    else:
        token_org_uuid: uuid.UUID | None = None
        if request is not None:
            auth_header = request.headers.get("Authorization")
            if auth_header:
                scheme, _, param = auth_header.strip().partition(" ")
                if scheme.lower() == "bearer" and param.strip():
                    try:
                        jwt_payload = _decode_and_validate_jwt_claims(
                            param.strip(), expected_type="access"
                        )
                    except HTTPException:
                        jwt_payload = None
                    if jwt_payload and jwt_payload.get("org_id"):
                        try:
                            token_org_uuid = uuid.UUID(str(jwt_payload["org_id"]).strip())
                        except (ValueError, TypeError):
                            return None

        if token_org_uuid is not None:
            membership = (
                db.query(OrganizationMembership)
                .filter(
                    OrganizationMembership.user_id == user.id,
                    OrganizationMembership.organization_id == token_org_uuid,
                )
                .first()
            )
        else:
            membership = (
                db.query(OrganizationMembership)
                .filter(OrganizationMembership.user_id == user.id)
                .order_by(OrganizationMembership.created_at.asc(), OrganizationMembership.id.asc())
                .first()
            )

    if not membership:
        return None

    org_perms = ORG_ROLE_PERMISSIONS.get((membership.role or "").lower(), set())
    if "view_candidates" not in org_perms:
        return None

    return membership.organization_id


def _authorize_resume_access(
    resume: Resume,
    user: User,
    db: Session,
    request: Request | None = None,
    ticket_payload: dict | None = None,
) -> tuple[bool, uuid.UUID | None]:
    """Strict tenant-isolated authorization check for reading/downloading/indexing a resume:
    - Candidate owner can access their own resume.
    - System admin can access any resume.
    - HR/Recruiter/Hiring Manager can ONLY access the exact resume (`Application.resume_id`)
      submitted to a job owned by their active organization.
    """
    if user.role in ("hr", "recruiter", "hiring_manager", "admin"):
        # Validate explicit org header even for platform admins so malformed UUIDs consistently return 400.
        parse_requested_organization_id(request)

    if resume.candidate_id == user.id:
        return True, None

    if user.role == "admin":
        return True, None

    if user.role in ("hr", "recruiter", "hiring_manager"):
        active_org_id = _resolve_active_recruiter_org_id(
            user=user,
            db=db,
            request=request,
            ticket_payload=ticket_payload,
        )
        if not active_org_id:
            return False, None

        has_app = (
            db.query(Application.id)
            .join(Application.job)
            .filter(
                Application.resume_id == resume.id,
                Job.organization_id == active_org_id,
            )
            .first()
        )
        if has_app:
            return True, active_org_id

    return False, None


def _check_resume_access(
    resume: Resume,
    user: User,
    db: Session,
    request: Request | None = None,
    ticket_payload: dict | None = None,
) -> bool:
    """Boolean wrapper over _authorize_resume_access enforcing strict resume & org isolation."""
    allowed, _ = _authorize_resume_access(
        resume=resume,
        user=user,
        db=db,
        request=request,
        ticket_payload=ticket_payload,
    )
    return allowed


@router.post("/upload", response_model=dict, status_code=status.HTTP_201_CREATED, dependencies=[Depends(rate_limit(times=20, seconds=60, prefix="resume_upload"))])
async def upload_resume(
    current_user: Annotated[User, Depends(require_role("candidate", "admin"))],
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    file: UploadFile | None = None,
    resume: UploadFile | None = None,
):
    """Uploads, validates magic bytes, extracts text with confidence,
    and stores resume in private Supabase Storage (with secure local fallback).
    """
    target_file = file or resume
    if not target_file:
        raise HTTPException(status_code=400, detail="No resume file was uploaded.")

    # Only candidates or admins can upload resumes
    target_candidate_id = current_user.id

    (
        dest_path,
        sanitized_filename,
        file_type,
        file_size,
        sha256_hash,
        storage_provider,
        storage_path,
        storage_bucket,
    ) = await save_uploaded_resume(target_file, candidate_id=target_candidate_id)

    persisted_to_db = False
    try:
        # Perform structured text extraction (PDF / DOCX / OCR fallback) without open DB write locks
        extraction = extract_resume_text(dest_path, file_type)
        ConsentService.end_clean_read_transaction(db)
        llm_meta: dict = {}
        parsed_cand = await extract_candidate_from_text(
            extraction.text,
            db=db,
            candidate_id=target_candidate_id,
            allow_local_fallback=True,
            extraction_meta=llm_meta,
        )

        # Start fresh persistence transaction and serialize on candidate row lock before saving resume data
        ConsentService.end_clean_read_transaction(db)
        if llm_meta.get("used_gemini"):
            owner_user = ConsentService.verify_consent_for_locked_persistence(
                db,
                target_candidate_id,
                provider="gemini",
            )
        else:
            owner_user = ConsentService.lock_active_user_for_persistence(
                db,
                target_candidate_id,
            )

        # Unmark previous primary resumes for this candidate
        db.query(Resume).filter(
            Resume.candidate_id == target_candidate_id,
            Resume.is_primary == True,
        ).update({"is_primary": False})

        db_resume = Resume(
            candidate_id=target_candidate_id,
            filename=sanitized_filename,
            file_type=file_type,
            file_size=file_size,
            storage_path=storage_path,
            storage_provider=storage_provider,
            storage_bucket=storage_bucket,
            sha256_hash=sha256_hash,
            extraction_status=extraction.status,
            extraction_method=extraction.method,
            extraction_confidence=extraction.confidence,
            raw_text=extraction.text,
            parsed_data=parsed_cand.model_dump_json(),
            error_message=extraction.error_message,
            is_primary=True,
        )
        db.add(db_resume)
        db.flush()

        # Sync candidate profile using safe prefill without overwriting manual edits
        prefill_result = {}
        profile = (
            db.query(CandidateProfile)
            .filter(CandidateProfile.user_id == target_candidate_id)
            .populate_existing()
            .first()
        )
        if not profile:
            profile = CandidateProfile(user_id=target_candidate_id)
            db.add(profile)
            db.flush()

        if parsed_cand and extraction.status != "failed":
            prefill_result = prefill_profile_from_parsed_candidate(
                user=owner_user,
                profile=profile,
                parsed_cand=parsed_cand,
                db=db,
            )

        record_audit_log(
            db=db,
            action="resume_uploaded",
            entity_type="resume",
            entity_id=db_resume.id,
            user_id=target_candidate_id,
            details={
                "filename": sanitized_filename,
                "size": file_size,
                "provider": storage_provider,
                "confidence": extraction.confidence,
                "ai_provider_used": llm_meta.get("ai_provider_used", "local_heuristic"),
            },
            request=request,
        )

        enqueue_resume_embedding_job_if_consented(
            db,
            db_resume,
            commit=False,
            assume_locked=True,
            consent_already_verified=bool(llm_meta.get("used_gemini")),
        )

        db.commit()
        persisted_to_db = True
        db.refresh(db_resume)
        db.refresh(profile)
        completeness = calculate_profile_completeness(owner_user, db)
    except Exception:
        db.rollback()
        if not persisted_to_db:
            cleanup_uncommitted_upload(
                dest_path=dest_path,
                storage_provider=storage_provider,
                storage_path=storage_path,
                storage_bucket=storage_bucket,
            )
        raise
    finally:
        if persisted_to_db and storage_provider == "supabase":
            cleanup_temporary_resume_file(dest_path, active_storage_path=storage_path)
    word_count = len(extraction.text.split()) if extraction.text else 0
    download_url = f"/api/resumes/{db_resume.id}/download"

    return {
        "success": True,
        "data": {
            "id": str(db_resume.id),
            "resume_id": str(db_resume.id),
            "filename": sanitized_filename,
            "resumeFilename": sanitized_filename,
            "file_type": file_type,
            "fileType": file_type,
            "file_size": file_size,
            "fileSize": file_size,
            "storage_provider": storage_provider,
            "extraction_status": extraction.status,
            "extraction_confidence": extraction.confidence,
            "ai_provider_used": llm_meta.get("ai_provider_used", "local_heuristic"),
            "used_gemini": bool(llm_meta.get("used_gemini", False)),
            "skills": parsed_cand.skills,
            "skills_extracted": parsed_cand.skills,
            "raw_text": extraction.text,
            "rawText": extraction.text,
            "download_url": download_url,
            "resume_url": download_url,
            "resumeUrl": download_url,
            "wordCount": word_count,
            "textLength": len(extraction.text) if extraction.text else 0,
            "numPages": 1,
            "prefilled_fields": prefill_result.get("prefilled_fields", []),
            "completeness": completeness,
            "is_eligible": completeness["is_eligible"],
            "completion_percentage": completeness["percentage"],
        },
        "message": "Resume uploaded, verified, and parsed successfully.",
    }


@router.get("/{resume_id}")
def get_resume_metadata(
    resume_id: str,
    request: Request,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    """Retrieves metadata of an uploaded resume with authorization verification."""
    try:
        r_uuid = uuid.UUID(resume_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid resume ID format.")

    resume = db.query(Resume).filter(Resume.id == r_uuid).first()
    if not resume:
        raise HTTPException(status_code=404, detail="Resume record not found.")

    if not _check_resume_access(resume, current_user, db, request=request):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden: You do not have authorization to access this resume.",
        )

    return {
        "success": True,
        "data": {
            "id": str(resume.id),
            "candidate_id": str(resume.candidate_id),
            "filename": resume.filename,
            "file_type": resume.file_type,
            "file_size": resume.file_size,
            "storage_provider": resume.storage_provider,
            "extraction_status": resume.extraction_status,
            "extraction_confidence": resume.extraction_confidence,
            "extraction_method": resume.extraction_method,
            "download_url": f"/api/resumes/{resume.id}/download",
            "created_at": resume.created_at.isoformat() if resume.created_at else "",
        },
    }


@router.get("/{resume_id}/signed-url")
def get_signed_download_url(
    resume_id: str,
    request: Request,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    """Generates a secure, expiring signed URL for authorized direct download."""
    try:
        r_uuid = uuid.UUID(resume_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid resume ID format.")

    resume = db.query(Resume).filter(Resume.id == r_uuid).first()
    if not resume:
        raise HTTPException(status_code=404, detail="Resume record not found.")

    if not _check_resume_access(resume, current_user, db, request=request):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden: You do not have authorization to access this resume.",
        )

    signed_url = ""
    if resume.storage_provider == "supabase":
        signed_url = create_supabase_signed_url(
            storage_path=resume.storage_path,
            expires_in=60,
            bucket=resume.storage_bucket or "resumes",
        )

    if not signed_url:
        signed_url = f"/api/resumes/{resume.id}/download"

    return {
        "success": True,
        "data": {
            "signedUrl": signed_url,
            "downloadUrl": f"/api/resumes/{resume.id}/download",
            "expiresIn": 60,
        },
    }


@router.post("/{resume_id}/ticket", response_model=dict)
async def create_download_ticket(
    resume_id: str,
    request: Request,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    """Issues a short-lived (60s), single-use download ticket for authorized file retrieval
    backed by Redis (with memory fallback) without exposing bearer JWT tokens in URL query strings.
    """
    try:
        r_uuid = uuid.UUID(resume_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid resume ID format.")

    resume = db.query(Resume).filter(Resume.id == r_uuid).first()
    if not resume:
        raise HTTPException(status_code=404, detail="Resume record not found.")

    allowed, active_org_id = _authorize_resume_access(
        resume, current_user, db, request=request
    )
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden: You do not have authorization to access this resume.",
        )

    ticket_payload = {
        "resume_id": str(resume.id),
        "user_id": str(current_user.id),
    }
    if active_org_id is not None:
        ticket_payload["organization_id"] = str(active_org_id)

    ticket = await TicketService.create_ticket(
        prefix="rdt",
        payload=ticket_payload,
        ttl_seconds=60,
    )

    return {
        "success": True,
        "ticket": ticket,
        "expires_in": 60,
        "download_url": f"/api/resumes/{resume.id}/download?ticket={ticket}",
    }


@router.get("/{resume_id}/download")
async def download_resume(
    resume_id: str,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    ticket: str | None = Query(None, description="Optional single-use download ticket"),
):
    """Private, authorized streaming download.
    Never exposed statically!
    Verifies that the requester is either the candidate owner, an authorized recruiter, or admin.
    Raw tokens in query strings are rejected for security.
    """
    user, ticket_payload = await _resolve_user_from_request_or_ticket(request, ticket, resume_id, db)

    try:
        r_uuid = uuid.UUID(resume_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid resume ID format.")

    resume = db.query(Resume).filter(Resume.id == r_uuid).first()
    if not resume:
        raise HTTPException(status_code=404, detail="Resume record not found.")

    if not _check_resume_access(resume, user, db, request=request, ticket_payload=ticket_payload):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden: You do not have authorization to download this resume.",
        )

    media_type = (
        "application/pdf"
        if resume.file_type == "pdf"
        else "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    )

    def _audit_download() -> None:
        try:
            record_audit_log(
                db=db,
                action="resume_downloaded",
                entity_type="resume",
                entity_id=resume.id,
                user_id=user.id,
                details={"provider": resume.storage_provider, "filename": resume.filename},
                request=request,
            )
            db.commit()
        except Exception:
            db.rollback()
            raise

    # 1. Supabase Storage download
    if resume.storage_provider == "supabase":
        try:
            content = download_from_supabase_storage(
                storage_path=resume.storage_path,
                bucket=resume.storage_bucket or "resumes",
            )
            _audit_download()
            return Response(
                content=content,
                media_type=media_type,
                headers={"Content-Disposition": f'attachment; filename="{resume.filename}"'},
            )
        except HTTPException:
            raise
        except Exception as e:
            # Fallback to local copy if available
            local_path = Path(resume.storage_path)
            if local_path.exists():
                _audit_download()
                return FileResponse(path=str(local_path), filename=resume.filename, media_type=media_type)
            raise HTTPException(status_code=404, detail=f"Failed to fetch resume: {e}")

    # 2. Local filesystem storage download
    file_path = Path(resume.storage_path)
    if not file_path.exists():
        raise HTTPException(status_code=404, detail="Resume file not found on private storage.")

    _audit_download()
    return FileResponse(
        path=str(file_path),
        filename=resume.filename,
        media_type=media_type,
    )


def delete_resume_atomic(
    resume: Resume,
    db: Session,
    raise_on_storage_error: bool = False,
) -> bool:
    """Safely and atomically coordinates database record deletion and storage deletion.
    - Creates a durable StorageDeletionJob record and deletes the Resume record in a single DB transaction.
    - If DB commit fails, staged local files are restored and the deletion job is rolled back.
    - Storage deletion occurs post-commit; if immediate deletion fails, the durable job remains
      in 'failed' status with exponential backoff for background worker retry.
    - Idempotent and handles re-entrant calls gracefully.
    """
    if not resume:
        return True

    cid = resume.candidate_id
    res_id = resume.id

    # Maintain uniform lock order: candidate/user row first, then resume/application/job rows.
    if cid is not None:
        ConsentService.lock_candidate_row(db, cid)
    fresh_resume = (
        db.query(Resume)
        .filter(Resume.id == res_id)
        .populate_existing()
        .first()
    )
    if not fresh_resume:
        return True

    resume = fresh_resume
    provider = resume.storage_provider or "local"
    path = resume.storage_path
    bucket = resume.storage_bucket or "resumes"
    cid = resume.candidate_id
    was_primary = bool(resume.is_primary)

    # 1. Detach Application FK references (preserving application rows) and promote fallback primary resume
    db.query(Application).filter(Application.resume_id == res_id).update(
        {"resume_id": None}, synchronize_session="fetch"
    )
    if was_primary and cid:
        next_primary = (
            db.query(Resume)
            .filter(Resume.candidate_id == cid, Resume.id != res_id)
            .order_by(Resume.created_at.desc())
            .populate_existing()
            .first()
        )
        if next_primary:
            next_primary.is_primary = True
            db.add(next_primary)

    # Cancel any queued/processing/retryable embedding jobs for this deleted resume atomically
    ConsentService.cancel_resume_embedding_jobs(
        db,
        [res_id],
        reason="Resume deleted.",
        failure_kind="target_unavailable",
    )

    # 2. Stage local file if local provider
    staged_path: Path | None = None
    if provider == "local" and path:
        local_p = Path(path)
        if local_p.is_file():
            staged_path = Path(f"{path}.deleting_{uuid.uuid4().hex[:8]}")
            try:
                os.replace(local_p, staged_path)
            except Exception as stage_err:
                if raise_on_storage_error:
                    raise StorageDeleteError(f"Failed to stage file for deletion: {stage_err}") from stage_err

    # 3. Create durable StorageDeletionJob record transactionally with Resume deletion
    job_target_path = str(staged_path) if staged_path else (path or "")
    now = datetime.now(timezone.utc)
    deletion_job = StorageDeletionJob(
        storage_provider=provider,
        storage_path=job_target_path,
        storage_bucket=bucket,
        resource_type="resume",
        job_status="pending",
        retry_count=0,
        max_retries=5,
        next_retry_at=now,
    )
    db.add(deletion_job)
    db.delete(resume)
    db.flush()

    try:
        db.commit()
    except Exception as db_err:
        db.rollback()
        # Compensate: restore local staged file if DB commit failed
        if staged_path and staged_path.is_file():
            try:
                os.replace(staged_path, Path(path))
            except Exception as restore_err:
                logger.critical("Failed to restore staged file %s to %s on DB rollback: %s", staged_path, path, restore_err)
        raise db_err

    # 4. Finalize file deletion post-commit (Immediate attempt, background worker handles failures)
    if staged_path and staged_path.is_file():
        try:
            staged_path.unlink()
            deletion_job.job_status = "completed"
            deletion_job.last_error = None
            deletion_job.updated_at = datetime.now(timezone.utc)
            db.commit()
        except Exception as unlink_err:
            deletion_job.job_status = "failed"
            deletion_job.retry_count = 1
            deletion_job.last_error = str(unlink_err)
            deletion_job.next_retry_at = datetime.now(timezone.utc) + timedelta(seconds=15)
            deletion_job.updated_at = datetime.now(timezone.utc)
            db.commit()
            if raise_on_storage_error:
                raise StorageDeleteError(f"Failed to delete staged file: {unlink_err}") from unlink_err
    elif provider == "local":
        # Staged path absent or already deleted
        deletion_job.job_status = "completed"
        deletion_job.updated_at = datetime.now(timezone.utc)
        db.commit()

    if provider == "supabase" and path:
        try:
            delete_from_storage(
                storage_provider=provider,
                storage_path=path,
                bucket=bucket,
                raise_on_error=True,
            )
            deletion_job.job_status = "completed"
            deletion_job.last_error = None
            deletion_job.updated_at = datetime.now(timezone.utc)
            db.commit()
        except Exception as sup_err:
            deletion_job.job_status = "failed"
            deletion_job.retry_count = 1
            deletion_job.last_error = str(sup_err)
            deletion_job.next_retry_at = datetime.now(timezone.utc) + timedelta(seconds=15)
            deletion_job.updated_at = datetime.now(timezone.utc)
            db.commit()
            if raise_on_storage_error:
                raise sup_err

    # Invalidate cached semantic matches for this deleted resume post-commit
    ConsentService.invalidate_withdrawn_caches_sync([res_id])

    return True


@router.delete("/{resume_id}", response_model=dict)
def delete_resume_endpoint(
    resume_id: str,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    request: Request,
):
    """Securely and atomically deletes a resume record and its storage file.
    Enforces strict Role-Based Access Control (RBAC):
    - Candidate: Can only delete their own resume.
    - Admin: Can delete any resume (authorized global administrative access).
    - HR / Recruiter / Hiring Manager & all other roles: Strictly forbidden (403);
      resumes are globally owned candidate assets shared across organizations.
    """
    if current_user.role not in ("candidate", "admin"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden: Only the candidate owner or an administrator has authorization to delete resumes.",
        )

    try:
        r_uuid = uuid.UUID(resume_id)
    except (ValueError, TypeError):
        raise HTTPException(status_code=400, detail="Invalid resume ID format.")

    resume = db.query(Resume).filter(Resume.id == r_uuid).first()
    if not resume:
        raise HTTPException(status_code=404, detail="Resume record not found.")

    if current_user.role == "candidate" and resume.candidate_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden: Candidates can only delete their own resume.",
        )

    cand_id_str = str(resume.candidate_id) if resume.candidate_id else None
    deleted_filename = resume.filename

    delete_resume_atomic(resume=resume, db=db, raise_on_storage_error=False)

    try:
        actor_exists = (
            db.query(User.id)
            .filter(User.id == current_user.id)
            .populate_existing()
            .first()
            is not None
        )
        record_audit_log(
            db=db,
            action="resume_deleted",
            entity_type="resume",
            entity_id=r_uuid,
            user_id=current_user.id if actor_exists else None,
            details={
                "candidate_id": cand_id_str,
                "deleted_by_role": current_user.role,
                "filename": deleted_filename,
            },
            request=request,
        )
        db.commit()
    except Exception:
        db.rollback()
        raise

    return {"success": True, "message": "Resume successfully deleted."}


@router.post("/{resume_id}/embeddings/regenerate", response_model=dict)
async def regenerate_resume_embeddings(
    resume_id: str,
    request: Request,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    provider: str | None = Query(None, description="External AI provider (must be 'gemini')."),
    force: bool = Query(True, description="Force fresh regeneration instead of reusing up-to-date embeddings."),
    background: bool = Query(False, description="Enqueue regeneration for background worker instead of running inline."),
):
    """Regenerates vector section embeddings for a resume.
    Enforces RBAC (candidate owner, organization recruiter, or admin) and explicit
    candidate v2.1 Gemini AI consent before generating or persisting embeddings.
    Never exposes raw vector embeddings in response.
    """
    resolved_provider = resolve_embedding_provider(provider)

    try:
        r_uuid = uuid.UUID(resume_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid resume ID format.")

    resume = db.query(Resume).filter(Resume.id == r_uuid).populate_existing().first()
    if not resume:
        raise HTTPException(status_code=404, detail="Resume record not found.")

    if not _check_resume_access(resume, current_user, db, request=request):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden: You do not have authorization to access this resume.",
        )

    if not ConsentService.end_clean_read_transaction(db, fail_on_error=True, fail_on_dirty=True):
        raise ConsentVerificationError()
    ConsentService.require_valid_consent(db, resume.candidate_id, provider=resolved_provider)
    if not ConsentService.end_clean_read_transaction(db, fail_on_error=True, fail_on_dirty=True):
        raise ConsentVerificationError()

    from app.db.models.embedding import EmbeddingJob
    from app.services import embedding_pipeline
    from app.services.embedding_pipeline import _ensure_utc
    from app.services.embedding_worker import _resume_embeddings_up_to_date, enqueue_resume_embedding_job
    from app.services.semantic_matching_service import semantic_matching_service

    if background:
        ConsentService.verify_consent_for_locked_persistence(
            db, resume.candidate_id, provider=resolved_provider
        )
        fresh_resume = (
            db.query(Resume)
            .filter(Resume.id == r_uuid, Resume.candidate_id == resume.candidate_id)
            .populate_existing()
            .first()
        )
        if not fresh_resume:
            db.rollback()
            raise HTTPException(status_code=404, detail="Resume record not found.")
        latest_job = (
            db.query(EmbeddingJob)
            .filter(EmbeddingJob.target_type == "resume", EmbeddingJob.target_id == r_uuid)
            .order_by(EmbeddingJob.updated_at.desc(), EmbeddingJob.created_at.desc())
            .populate_existing()
            .first()
        )
        now_utc = datetime.now(timezone.utc)
        lease_exp = _ensure_utc(getattr(latest_job, "lease_expires_at", None)) if latest_job else None
        if (
            latest_job
            and latest_job.job_status == "processing"
            and getattr(latest_job, "claim_token", None) is not None
            and (lease_exp is None or lease_exp > now_utc)
        ):
            db.rollback()
            return {
                "success": True,
                "resume_id": str(r_uuid),
                "job_id": str(latest_job.id),
                "status": "processing",
                "job_action": "existing_active_job_reused",
                "reused_existing_job": True,
                "model_name": settings.embedding_model,
                "dimensions": settings.embedding_dimensions,
            }
        if (
            not force
            and latest_job
            and latest_job.job_status == "completed"
            and _resume_embeddings_up_to_date(
                db,
                fresh_resume,
                model_name=settings.embedding_model,
                dimensions=settings.embedding_dimensions,
            )
        ):
            db.rollback()
            return {
                "success": True,
                "resume_id": str(r_uuid),
                "job_id": str(latest_job.id),
                "status": "completed",
                "job_action": "already_completed",
                "model_name": settings.embedding_model,
                "dimensions": settings.embedding_dimensions,
            }
        had_existing_job = latest_job is not None
        queued_job = enqueue_resume_embedding_job(
            db,
            r_uuid,
            provider=resolved_provider,
            commit=True,
            assume_locked=True,
            skip_if_up_to_date=not force,
            consent_already_verified=True,
        )
        action_name = (
            "existing_active_job_reused"
            if (queued_job and queued_job.job_status == "processing")
            else ("regeneration_accepted" if had_existing_job else "new_job_created")
        )
        return JSONResponse(
            status_code=status.HTTP_202_ACCEPTED,
            content={
                "success": True,
                "resume_id": str(r_uuid),
                "job_id": str(queued_job.id) if queued_job else None,
                "status": queued_job.job_status if queued_job else "pending",
                "job_action": action_name,
                "model_name": settings.embedding_model,
                "dimensions": settings.embedding_dimensions,
            },
        )

    result = await embedding_pipeline.process_resume_embeddings(
        db,
        r_uuid,
        force_regenerate=force,
        provider=resolved_provider,
        raise_on_consent_error=True,
    )
    res_status = result.get("status", "failed")
    if result.get("failure_kind") == "target_unavailable":
        raise HTTPException(status_code=404, detail="Resume record not found.")

    if res_status in ("cancelled", "superseded"):
        cancel_reason = result.get("cancel_reason")
        ConsentService.end_clean_read_transaction(db)
        consent_ok, consent_reason = ConsentService.check_consent_with_reason(
            db, resume.candidate_id, provider=resolved_provider
        )
        if not consent_ok:
            if consent_reason == "verification_failed":
                raise ConsentVerificationError()
            raise ConsentRequiredError(
                result.get("error") or "Candidate third-party AI consent is required.",
                user_id=resume.candidate_id,
                provider=resolved_provider,
            )
        if cancel_reason == "consent_denied":
            raise ConsentRequiredError(
                result.get("error") or "Candidate third-party AI consent is required.",
                user_id=resume.candidate_id,
                provider=resolved_provider,
            )
        conflict_code = "EMBEDDING_JOB_SUPERSEDED" if res_status == "superseded" or cancel_reason == "superseded" else "EMBEDDING_JOB_CANCELLED"
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content={
                "success": False,
                "error_code": conflict_code,
                "resume_id": str(r_uuid),
                "job_id": result.get("job_id"),
                "status": result.get("concurrent_status", res_status),
                "job_action": "superseded" if conflict_code == "EMBEDDING_JOB_SUPERSEDED" else "cancelled",
                "detail": result.get("error") or "Embedding regeneration was superseded by a newer worker state.",
                "error": result.get("error") or "Embedding regeneration was superseded by a newer worker state.",
                "status_code": status.HTTP_409_CONFLICT,
            },
        )

    if res_status == "processing":
        return {
            "success": True,
            "resume_id": str(r_uuid),
            "job_id": result.get("job_id"),
            "status": "processing",
            "job_action": result.get("job_action", "existing_active_job_reused"),
            "reused_existing_job": True,
            "sections_count": 0,
            "sections_generated": 0,
            "sections_reused": 0,
            "model_name": result.get("model_name", settings.embedding_model),
            "dimensions": result.get("dimensions", settings.embedding_dimensions),
        }

    if res_status == "completed" and (
        result.get("sections_generated", 0) > 0 or result.get("job_action") != "already_completed"
    ):
        await semantic_matching_service.invalidate_resume_cache(r_uuid)

    default_action = (
        "already_completed"
        if (res_status == "completed" and not force and result.get("sections_generated", 0) == 0)
        else ("regeneration_completed" if res_status == "completed" else "failed")
    )
    return {
        "success": res_status == "completed",
        "resume_id": str(r_uuid),
        "job_id": result.get("job_id"),
        "status": res_status,
        "job_action": result.get("job_action", default_action),
        "failure_kind": result.get("failure_kind"),
        "sections_count": result.get("total_sections", 0),
        "sections_generated": result.get("sections_generated", 0),
        "sections_reused": result.get("sections_reused", 0),
        "model_name": result.get("model_name", settings.embedding_model),
        "dimensions": result.get("dimensions", settings.embedding_dimensions),
    }


@router.get("/{resume_id}/embeddings/status", response_model=dict)
async def get_resume_embeddings_status(
    resume_id: str,
    request: Request,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    """Retrieves durable status of resume vector section embeddings without exposing raw vectors."""
    try:
        r_uuid = uuid.UUID(resume_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid resume ID format.")

    resume = db.query(Resume).filter(Resume.id == r_uuid).first()
    if not resume:
        raise HTTPException(status_code=404, detail="Resume record not found.")

    if not _check_resume_access(resume, current_user, db, request=request):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden: You do not have authorization to access this resume.",
        )

    from app.services.embedding_pipeline import get_target_embedding_status

    status_info = get_target_embedding_status(db, "resume", r_uuid)

    return {
        "success": True,
        "resume_id": str(r_uuid),
        **status_info,
    }

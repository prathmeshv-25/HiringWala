import uuid
from typing import Annotated
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import get_current_recruiter_membership, get_current_user
from app.db.models.application import Application
from app.db.models.job import Job
from app.db.models.offer import Offer
from app.db.models.organization import OrganizationMembership
from app.db.models.user import User
from app.schemas.offer import OfferDraftRequest, OfferStatusUpdateRequest
from app.services.application_lifecycle_service import (
    apply_application_transition,
    lock_application_row,
)
from app.services.audit.audit_service import record_audit_log
from app.services.cache_service import cache_service
from app.services.notifications.notification_service import (
    create_notification,
    flush_notification_outbox,
    notify_org_recruiters,
)

router = APIRouter(prefix="/offers", tags=["Job Offers"])


def offer_to_dict(offer: Offer) -> dict:
    app = offer.application
    cand = app.candidate if app else None
    job = app.job if app else None
    org = job.organization if job else None

    return {
        "id": str(offer.id),
        "offer_id": str(offer.id),
        "application_id": str(offer.application_id),
        "applicationId": str(offer.application_id),
        "candidate_id": str(cand.id) if cand else "",
        "candidateId": str(cand.id) if cand else "",
        "candidate_name": cand.full_name if cand else "Candidate",
        "candidateName": cand.full_name if cand else "Candidate",
        "candidate_email": cand.email if cand else "",
        "candidateEmail": cand.email if cand else "",
        "job_title": job.title if job else "Role",
        "jobTitle": job.title if job else "Role",
        "company_name": org.name if org else "Company",
        "company": org.name if org else "Company",
        "designation": offer.designation,
        "offered_salary": offer.offered_salary,
        "offeredSalary": offer.offered_salary,
        "salary": offer.offered_salary,
        "joining_date": offer.joining_date,
        "joiningDate": offer.joining_date,
        "expiry_date": offer.expiry_date,
        "offer_letter_text": offer.offer_letter_text,
        "offerLetterText": offer.offer_letter_text,
        "status": offer.status,
        "offer_status": offer.status,
        "candidate_notes": offer.candidate_notes,
        "created_at": offer.created_at.isoformat() if offer.created_at else "",
    }


@router.get("", response_model=dict)
def get_recruiter_offers(
    current_recruiter: Annotated[tuple[User, OrganizationMembership], Depends(get_current_recruiter_membership)],
    db: Annotated[Session, Depends(get_db)],
):
    user, membership = current_recruiter

    offers = (
        db.query(Offer)
        .join(Application)
        .join(Application.job)
        .filter(Application.job.has(organization_id=membership.organization_id))
        .order_by(Offer.created_at.desc())
        .all()
    )

    return {"success": True, "data": [offer_to_dict(o) for o in offers]}


@router.get("/job/{job_id}", response_model=dict)
def get_offers_by_job(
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
        raise HTTPException(status_code=403, detail="Unauthorized to view offers for this job.")

    offers = (
        db.query(Offer)
        .join(Application)
        .filter(Application.job_id == j_uuid)
        .order_by(Offer.created_at.desc())
        .all()
    )
    return {"success": True, "data": [offer_to_dict(o) for o in offers]}


@router.get("/my", response_model=dict)
@router.get("/candidate", response_model=dict)
def get_candidate_offers(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    offers = (
        db.query(Offer)
        .join(Application)
        .filter(Application.candidate_id == current_user.id)
        .order_by(Offer.created_at.desc())
        .all()
    )

    return {"success": True, "data": [offer_to_dict(o) for o in offers]}


@router.post("", response_model=dict, status_code=status.HTTP_201_CREATED)
@router.post("/draft", response_model=dict, status_code=status.HTTP_201_CREATED)
async def draft_or_create_offer(
    req: OfferDraftRequest,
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
        raise HTTPException(status_code=403, detail="Unauthorized to issue offers for this organization.")

    outbox: list[dict] = []
    try:
        apply_application_transition(
            db,
            app,
            "offered",
            actor_user=user,
            membership=membership,
            source="offer_created",
            allow_same_status=True,
            request=request,
        )

        offer = Offer(
            application_id=app.id,
            created_by_user_id=user.id,
            designation=req.designation or app.job.title,
            offered_salary=req.offeredSalary,
            joining_date=req.joiningDate,
            expiry_date=req.expiryDate,
            offer_letter_text=req.offerText or (
                f"OFFICIAL OFFER OF EMPLOYMENT\n\n"
                f"Dear {app.candidate.full_name},\n\n"
                f"We are delighted to extend an offer for the position of {req.designation or app.job.title} "
                f"at {app.job.organization.name}. Your annual compensation will be {req.offeredSalary}, "
                f"starting on {req.joiningDate}."
            ),
            status="sent",
        )
        db.add(offer)
        db.flush()

        # Stage candidate notification within atomic transaction
        create_notification(
            db=db,
            user_id=app.candidate_id,
            title="Official Job Offer Received! 🎉",
            message=f"Congratulations! {app.job.organization.name} has extended an offer for {app.job.title} at {req.offeredSalary}.",
            notif_type="offer_issued",
            category="offer_updates",
            link="/candidate/offers",
            broadcast=False,
            outbox=outbox,
        )

        record_audit_log(
            db=db,
            action="offer_created",
            entity_type="offer",
            entity_id=offer.id,
            user_id=user.id,
            organization_id=membership.organization_id,
            details={"salary": req.offeredSalary, "candidate_id": str(app.candidate_id)},
            request=request,
        )

        db.commit()
        db.refresh(offer)
    except Exception:
        db.rollback()
        raise

    await cache_service.invalidate_dashboard_caches(app.job.organization_id)
    flush_notification_outbox(outbox)
    return {"success": True, "data": offer_to_dict(offer), "message": "Offer drafted and sent successfully."}


@router.patch("/{offer_id}/status", response_model=dict)
def update_offer_status(
    offer_id: str,
    req: OfferStatusUpdateRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    request: Request,
    db: Annotated[Session, Depends(get_db)],
):
    try:
        o_uuid = uuid.UUID(offer_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid offer ID format.")

    offer = db.query(Offer).filter(Offer.id == o_uuid).first()
    if not offer:
        raise HTTPException(status_code=404, detail="Offer not found.")

    app = lock_application_row(db, offer.application_id) or offer.application

    # Enforce strict ownership / tenant isolation
    if req.status in ("accepted", "rejected"):
        if app.candidate_id != current_user.id and current_user.role != "admin":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only the candidate who received this offer may accept or reject it."
            )
    else:
        # Recruiter updating offer status (e.g. expired, sent, revoked)
        has_membership = (
            db.query(OrganizationMembership)
            .filter(
                OrganizationMembership.user_id == current_user.id,
                OrganizationMembership.organization_id == app.job.organization_id,
            )
            .first()
        )
        if not has_membership and current_user.role != "admin":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Unauthorized to update offer for this organization."
            )

    old_status = offer.status
    try:
        offer.status = req.status
        if req.candidateNotes:
            offer.candidate_notes = req.candidateNotes

        # If candidate accepts, update application status to 'hired'
        if req.status == "accepted":
            apply_application_transition(
                db,
                app,
                "hired",
                actor_user=current_user,
                source="offer_accepted",
                allow_system_stage_sync=True,
                bypass_closed_job_check=True,
                allow_same_status=True,
                request=request,
            )
        elif req.status == "rejected":
            apply_application_transition(
                db,
                app,
                "rejected",
                actor_user=current_user,
                source="offer_declined",
                bypass_closed_job_check=True,
                allow_same_status=True,
                request=request,
            )

        record_audit_log(
            db=db,
            action="offer_status_updated",
            entity_type="offer",
            entity_id=offer.id,
            user_id=current_user.id,
            organization_id=app.job.organization_id,
            details={"old_status": old_status, "new_status": req.status},
            request=request,
        )

        db.commit()
    except Exception:
        db.rollback()
        raise
    return {"success": True, "data": offer_to_dict(offer), "message": f"Offer marked as '{req.status}'."}


@router.post("/{offer_id}/release", response_model=dict)
async def release_offer(
    offer_id: str,
    current_recruiter: Annotated[tuple[User, OrganizationMembership], Depends(get_current_recruiter_membership)],
    request: Request,
    db: Annotated[Session, Depends(get_db)],
):
    """Transitions a drafted offer to sent status, recording audit log and notifying the candidate."""
    user, membership = current_recruiter

    try:
        o_uuid = uuid.UUID(offer_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid offer ID format.")

    offer = db.query(Offer).filter(Offer.id == o_uuid).first()
    if not offer:
        raise HTTPException(status_code=404, detail="Offer not found.")

    app = lock_application_row(db, offer.application_id) or offer.application
    if app.job.organization_id != membership.organization_id and user.role != "admin":
        raise HTTPException(status_code=403, detail="Unauthorized to release offers for this organization.")

    outbox: list[dict] = []
    try:
        offer.status = "sent"
        apply_application_transition(
            db,
            app,
            "offered",
            actor_user=user,
            membership=membership,
            source="offer_released",
            allow_same_status=True,
            request=request,
        )

        create_notification(
            db=db,
            user_id=app.candidate_id,
            title="Official Job Offer Released! 🎉",
            message=f"Congratulations! {app.job.organization.name} has released your offer for {app.job.title} ({offer.offered_salary}).",
            notif_type="offer_issued",
            category="offer_updates",
            link="/candidate/offers",
            broadcast=False,
            outbox=outbox,
        )

        record_audit_log(
            db=db,
            action="offer_released",
            entity_type="offer",
            entity_id=offer.id,
            user_id=user.id,
            organization_id=membership.organization_id,
            details={"offered_salary": offer.offered_salary},
            request=request,
        )

        db.commit()
        db.refresh(offer)
    except Exception:
        db.rollback()
        raise

    await cache_service.invalidate_dashboard_caches(app.job.organization_id)
    flush_notification_outbox(outbox)
    return {"success": True, "data": offer_to_dict(offer), "message": "Offer released and dispatched to candidate."}


@router.post("/{offer_id}/respond", response_model=dict)
async def respond_to_offer(
    offer_id: str,
    body: dict,
    current_user: Annotated[User, Depends(get_current_user)],
    request: Request,
    db: Annotated[Session, Depends(get_db)],
):
    try:
        o_uuid = uuid.UUID(offer_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid offer ID format.")

    offer = db.query(Offer).filter(Offer.id == o_uuid).first()
    if not offer:
        raise HTTPException(status_code=404, detail="Offer not found.")

    app = lock_application_row(db, offer.application_id) or offer.application
    if not app:
        raise HTTPException(status_code=404, detail="Application associated with offer not found.")

    # Only candidate or admin can respond
    if app.candidate_id != current_user.id and current_user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the candidate who received this offer may accept or decline it.",
        )

    response_val = (body.get("response") or body.get("status") or "").lower().strip()
    if response_val not in ("accepted", "declined", "rejected"):
        raise HTTPException(
            status_code=400,
            detail="Response must be either 'accepted' or 'declined'.",
        )

    canonical_status = "accepted" if response_val == "accepted" else "declined"
    raw_notes = body.get("reason") or body.get("candidateNotes") or body.get("candidate_notes")
    cleaned_notes = str(raw_notes).strip()[:2000] if raw_notes and str(raw_notes).strip() else None

    cand_msg = (
        f"Congratulations! You accepted the offer for {app.job.title} at {app.job.organization.name if app.job.organization else 'our team'}."
        if canonical_status == "accepted"
        else f"You have declined the offer for {app.job.title}."
    )

    outbox: list[dict] = []
    try:
        offer.status = canonical_status
        if cleaned_notes is not None:
            offer.candidate_notes = cleaned_notes
        apply_application_transition(
            db,
            app,
            "hired" if canonical_status == "accepted" else "rejected",
            actor_user=current_user,
            source="offer_accepted" if canonical_status == "accepted" else "offer_declined",
            notes=cleaned_notes,
            allow_system_stage_sync=(canonical_status == "accepted"),
            bypass_closed_job_check=True,
            allow_same_status=True,
            request=request,
        )

        # Notification for candidate (staged in transaction)
        create_notification(
            db=db,
            user_id=app.candidate_id,
            title=f"Offer {canonical_status.title()}",
            message=cand_msg,
            notif_type="offer_status",
            category="offer_updates",
            link="/candidate/offers",
            broadcast=False,
            outbox=outbox,
        )

        # Notifications for organization recruiters respecting individual offer_responses preferences
        notify_org_recruiters(
            db=db,
            org_id=app.job.organization_id,
            title=f"Candidate {canonical_status.title()} Offer",
            message=f"{app.candidate.full_name} has {canonical_status} the employment offer for {app.job.title}.",
            notif_type="offer_status",
            category="offer_responses",
            link="/hr/offers",
            outbox=outbox,
            actor_user_id=current_user.id,
        )

        record_audit_log(
            db=db,
            action="offer_responded",
            entity_type="offer",
            entity_id=offer.id,
            user_id=current_user.id,
            organization_id=app.job.organization_id,
            details={"response": canonical_status, "has_reason": cleaned_notes is not None},
            request=request,
        )

        db.commit()
        db.refresh(offer)
        db.refresh(app)
    except Exception:
        db.rollback()
        raise

    await cache_service.invalidate_dashboard_caches(app.job.organization_id)
    flush_notification_outbox(outbox)
    return {
        "success": True,
        "data": offer_to_dict(offer),
        "message": f"Offer successfully {canonical_status}.",
    }


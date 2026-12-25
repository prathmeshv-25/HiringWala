from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import secrets
from typing import Annotated
import logging
import uuid
from fastapi import APIRouter, Depends, HTTPException, Request, Response, UploadFile, status
from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload, selectinload

from app.core.database import get_db
from app.core.datetime_utils import ensure_utc, to_utc_iso
from app.core.rate_limit import rate_limit
from app.core.security import (
    create_access_token,
    get_current_recruiter_membership,
    require_org_permission,
    require_org_role,
)
from app.db.models.application import Application
from app.db.models.audit_log import AuditLog
from app.db.models.candidate_profile import CandidateProfile
from app.db.models.interview import Interview
from app.db.models.job import Job
from app.db.models.offer import Offer
from app.db.models.organization import (
    Organization,
    OrganizationMembership,
    OrganizationInvitation,
)
from app.db.models.screening import Screening
from app.db.models.skill import CandidateSkill
from app.db.models.storage_deletion_job import StorageDeletionJob
from app.db.models.user import User
from app.core.config import get_settings
from app.services.audit.audit_service import record_audit_log
from app.services.cache_service import cache_service
from app.services.consent import ConsentService
from app.services.notifications.notification_service import (
    flush_notification_outbox,
    notify_org_recruiters,
)
from app.services.storage.avatar_image_service import MAX_ORG_LOGO_UPLOAD_BYTES
from app.services.storage.storage_service import (
    append_avatar_version,
    build_organization_logo_public_url,
    cleanup_uncommitted_upload,
    create_supabase_signed_url,
    get_avatars_bucket,
    get_org_logos_bucket,
    read_private_storage_bytes,
    resolve_batch_candidate_avatars,
    save_organization_logo,
    StorageDeleteError,
    validate_organization_logo_storage_reference,
)

settings = get_settings()
logger = logging.getLogger("hiringwala.recruiter")

router = APIRouter(prefix="/recruiter", tags=["Recruiter"])

# ── Database-Backed Workspace & Recruiter Settings Helpers ───────────────
def _get_recruiter_metadata(user: User, membership: OrganizationMembership) -> dict:
    """Reads recruiter-scoped personal profile metadata from PostgreSQL models."""
    user_meta = user.settings if isinstance(user.settings, dict) else {}
    membership_meta = membership.settings if isinstance(membership.settings, dict) else {}
    return {**user_meta, **membership_meta}


def _get_organization_settings(org: Organization | None) -> dict:
    """Reads organization-level workspace settings and metadata from PostgreSQL."""
    if not org or not isinstance(org.settings, dict):
        return {}
    return org.settings


def _load_application_viewed_map(db: Session, application_ids: list[uuid.UUID]) -> dict[str, str]:
    """Batch-loads first employer view timestamps keyed by stringified application UUID."""
    if not application_ids:
        return {}
    viewed_rows = (
        db.query(AuditLog.entity_id, func.min(AuditLog.created_at))
        .filter(
            AuditLog.action == "application_viewed",
            AuditLog.entity_type == "application",
            AuditLog.entity_id.in_([str(aid) for aid in application_ids]),
        )
        .group_by(AuditLog.entity_id)
        .all()
    )
    return {
        str(eid): to_utc_iso(ts)
        for eid, ts in viewed_rows
        if eid and ts is not None
    }


@router.get("/profile", response_model=dict)
def get_recruiter_profile(
    current_recruiter: Annotated[tuple[User, OrganizationMembership], Depends(get_current_recruiter_membership)],
):
    user, membership = current_recruiter
    org = membership.organization
    meta = _get_recruiter_metadata(user, membership)
    org_meta = _get_organization_settings(org)

    return {
        "success": True,
        "data": {
            "id": str(user.id),
            "email": user.email,
            "name": user.full_name,
            "full_name": user.full_name,
            "phone": user.phone or meta.get("phone", ""),
            "role": user.role,
            "job_title": membership.job_title or meta.get("jobTitle", "Technical Recruiter"),
            "jobTitle": membership.job_title or meta.get("jobTitle", "Technical Recruiter"),
            "department": meta.get("department", "Talent Acquisition"),
            "bio": meta.get("bio", f"Technical Recruiter at {org.name if org else 'Company'}."),
            "linkedinUrl": meta.get("linkedinUrl", ""),
            "company_name": org.name if org else None,
            "company_id": str(org.id) if org else None,
            "company": (
                lambda has_logo, logo_url: {
                    "id": str(org.id),
                    "name": org.name,
                    "email": org_meta.get("companyEmail", user.email),
                    "website": org.website or org_meta.get("companyWebsite", ""),
                    "industry": org.industry or org_meta.get("companyIndustry", "Software & Technology"),
                    "plan": org.plan,
                    "hasLogo": has_logo,
                    "logoUrl": logo_url,
                    "logo_url": logo_url,
                    "headquarters": org_meta.get("companyHeadquarters") or org_meta.get("headquarters", "Bengaluru, India"),
                    "description": org_meta.get("companyDescription") or org_meta.get("description", f"Enterprise recruitment workspace for {org.name}."),
                    "foundedYear": org_meta.get("companyFoundedYear") or org_meta.get("foundedYear", "2018"),
                    "sizeRange": org_meta.get("companySizeRange") or org_meta.get("sizeRange", "51–200"),
                }
            )(*build_organization_logo_public_url(org)) if org else None,
        },
    }


@router.patch("/profile", response_model=dict)
@router.put("/profile", response_model=dict)
async def update_recruiter_profile(
    body: dict,
    current_recruiter: Annotated[tuple[User, OrganizationMembership], Depends(get_current_recruiter_membership)],
    db: Annotated[Session, Depends(get_db)],
):
    user, membership = current_recruiter
    org = membership.organization

    # Update User model
    name_val = body.get("name") or body.get("fullName") or body.get("full_name")
    if name_val and str(name_val).strip():
        user.full_name = str(name_val).strip()
    if "phone" in body:
        user.phone = body["phone"].strip() if body["phone"] else None

    # Update OrganizationMembership model
    if "jobTitle" in body and body["jobTitle"]:
        membership.job_title = body["jobTitle"].strip()
    elif "job_title" in body and body["job_title"]:
        membership.job_title = body["job_title"].strip()

    # Recruiter-specific profile metadata stored in PostgreSQL
    recruiter_meta = dict(membership.settings or {})
    for key in ("department", "bio", "linkedinUrl", "phone", "jobTitle"):
        if key in body:
            recruiter_meta[key] = body[key]
    membership.settings = recruiter_meta
    user.settings = dict(recruiter_meta)

    # Organization-specific company metadata stored in PostgreSQL
    if org:
        if "companyName" in body and body["companyName"]:
            org.name = body["companyName"].strip()
        if "companyWebsite" in body:
            org.website = body["companyWebsite"].strip() if body["companyWebsite"] else None
        if "companyIndustry" in body:
            org.industry = body["companyIndustry"].strip() if body["companyIndustry"] else None

        org_meta = dict(org.settings or {})
        for key in (
            "companyEmail",
            "companyHeadquarters",
            "companyDescription",
            "companyFoundedYear",
            "companySizeRange",
            "headquarters",
            "description",
            "foundedYear",
            "sizeRange",
        ):
            if key in body:
                org_meta[key] = body[key]
        org.settings = org_meta

    db.commit()
    db.refresh(user)
    db.refresh(membership)
    if org:
        db.refresh(org)
        await cache_service.invalidate_organization_caches(org.id)

    return get_recruiter_profile(current_recruiter=(user, membership))


@router.get("/settings", response_model=dict)
async def get_recruiter_settings(
    current_recruiter: Annotated[tuple[User, OrganizationMembership], Depends(get_current_recruiter_membership)],
):
    user, membership = current_recruiter
    org = membership.organization
    org_id = str(org.id) if org else str(user.id)
    cache_key = cache_service.make_key("organization", "settings", str(org_id))
    cached = await cache_service.get(cache_key)
    if cached is not None:
        return cached

    defaults = {
        "workspaceName": (org.name or "Default Workspace") if org else "Default Workspace",
        "companyWebsite": (org.website or "") if org else "",
        "industry": (org.industry or "Software & Technology") if org else "Software & Technology",
        "plan": (org.plan or "enterprise") if org else "enterprise",
        "timezone": "Asia/Kolkata (IST)",
        "currency": "INR (₹)",
        "skillWeight": 40,
        "resumeWeight": 30,
        "interviewWeight": 30,
        "shortlistCutoff": 70,
        "autoAcknowledge": True,
        "emailNotifications": True,
        "offerAlerts": True,
        "weeklyDigest": False,
        "twoFactorRequired": False,
        "dataRetentionDays": "180",
        "aiEngineStatus": "Active — Google Gemini 1.5 Pro & Sentence-BERT NLP",
        "databaseStatus": "Operational — PostgreSQL Multi-Tenant Architecture",
    }
    if org and org.settings and isinstance(org.settings, dict):
        for key, val in org.settings.items():
            if val is not None:
                defaults[key] = val
            elif isinstance(defaults.get(key), str):
                defaults[key] = ""

    result = {"success": True, "data": defaults}
    await cache_service.set(cache_key, result, ttl=settings.redis_cache_ttl_organization)
    return result


@router.patch("/settings", response_model=dict)
@router.put("/settings", response_model=dict)
async def update_recruiter_settings(
    body: dict,
    current_recruiter: Annotated[tuple[User, OrganizationMembership], Depends(require_org_role("owner", "admin"))],
    db: Annotated[Session, Depends(get_db)],
):
    user, membership = current_recruiter
    org = membership.organization
    org_id = str(org.id) if org else str(user.id)

    if org:
        if "workspaceName" in body and body["workspaceName"]:
            org.name = body["workspaceName"].strip()
        if "companyWebsite" in body:
            org.website = body["companyWebsite"].strip() if body["companyWebsite"] else None
        if "industry" in body and body["industry"]:
            org.industry = body["industry"].strip()

        org_settings = dict(org.settings or {})
        org_settings.update(body)
        org.settings = org_settings

        db.commit()
        db.refresh(org)

    await cache_service.invalidate_organization_caches(org_id)
    return await get_recruiter_settings(current_recruiter=(user, membership))


@router.get("/company", response_model=dict)
async def get_company_details(
    current_recruiter: Annotated[tuple[User, OrganizationMembership], Depends(get_current_recruiter_membership)],
    db: Annotated[Session, Depends(get_db)],
):
    user, membership = current_recruiter
    org = membership.organization
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found.")

    cache_key = cache_service.make_key("organization", "details", str(org.id))
    cached = await cache_service.get(cache_key)
    if cached is not None:
        return cached

    team_members = [
        {
            "id": str(m.user.id),
            "membership_id": str(m.id),
            "name": m.user.full_name,
            "email": m.user.email,
            "role": m.role,
            "job_title": m.job_title,
        }
        for m in org.memberships if m.user
    ]

    has_logo, logo_url = build_organization_logo_public_url(org)
    result = {
        "success": True,
        "data": {
            "id": str(org.id),
            "name": org.name,
            "website": org.website,
            "industry": org.industry,
            "plan": org.plan,
            "hasLogo": has_logo,
            "logoUrl": logo_url,
            "logo_url": logo_url,
            "team_members": team_members,
        },
    }
    await cache_service.set(cache_key, result, ttl=settings.redis_cache_ttl_organization)
    return result


@router.get("/organizations", response_model=dict)
def get_recruiter_organizations(
    current_recruiter: Annotated[tuple[User, OrganizationMembership], Depends(get_current_recruiter_membership)],
    db: Annotated[Session, Depends(get_db)],
):
    """Lists all organizations the current authenticated user belongs to."""
    user, active_membership = current_recruiter
    memberships = (
        db.query(OrganizationMembership)
        .filter(OrganizationMembership.user_id == user.id)
        .all()
    )
    results = []
    for m in memberships:
        if m.organization:
            results.append({
                "id": str(m.organization.id),
                "name": m.organization.name,
                "slug": m.organization.slug,
                "role": m.role,
                "job_title": m.job_title,
                "website": m.organization.website,
                "plan": m.organization.plan,
                "is_active": m.organization_id == active_membership.organization_id,
            })
    return {"success": True, "data": results}


@router.post("/switch-organization", response_model=dict)
def switch_recruiter_organization(
    body: dict,
    current_recruiter: Annotated[tuple[User, OrganizationMembership], Depends(get_current_recruiter_membership)],
    request: Request,
    db: Annotated[Session, Depends(get_db)],
):
    """Switches active organization context and generates a freshly scoped JWT token."""
    from app.api.auth import build_profile_response, _extract_current_payload_from_request, _min_iat_us_for_user
    from app.db.models.auth_security import UserSession
    user, _ = current_recruiter
    org_id_str = body.get("organization_id") or body.get("organizationId")
    if not org_id_str:
        raise HTTPException(status_code=400, detail="organization_id is required.")

    try:
        target_org_uuid = uuid.UUID(org_id_str)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid organization ID format.")

    target_membership = (
        db.query(OrganizationMembership)
        .filter(
            OrganizationMembership.user_id == user.id,
            OrganizationMembership.organization_id == target_org_uuid,
        )
        .first()
    )

    if not target_membership:
        raise HTTPException(status_code=403, detail="You do not have membership in the requested organization.")

    target_org = target_membership.organization
    caller_payload = _extract_current_payload_from_request(request) or {}
    session_id_str = caller_payload.get("sid")
    new_access_jti = str(uuid.uuid4())
    new_token = create_access_token(
        user_id=user.id,
        role=user.role,
        email=user.email,
        organization_id=target_org.id,
        jti=new_access_jti,
        session_id=session_id_str,
        min_iat_us=_min_iat_us_for_user(user),
    )

    try:
        if session_id_str:
            try:
                sess = db.query(UserSession).filter(UserSession.id == uuid.UUID(str(session_id_str)), UserSession.user_id == user.id).first()
                if sess:
                    sess.current_access_jti = new_access_jti
                    sess.last_active_at = datetime.now(timezone.utc)
            except (ValueError, TypeError):
                pass
        record_audit_log(
            db=db,
            action="organization_switched",
            entity_type="organization",
            entity_id=target_org.id,
            organization_id=target_org.id,
            details={"user_id": str(user.id), "switched_to": target_org.name, "role": target_membership.role},
            request=request,
        )
        db.commit()
    except Exception:
        db.rollback()
        raise

    return {
        "success": True,
        "token": new_token,
        "organization": {
            "id": str(target_org.id),
            "name": target_org.name,
            "slug": target_org.slug,
            "role": target_membership.role,
        },
        "user": build_profile_response(user, db, active_org_id=str(target_org.id)).model_dump(),
    }


def _create_organization_invitation(
    *,
    body: dict,
    user: User,
    membership: OrganizationMembership,
    request: Request,
    db: Session,
) -> dict:
    """Shared helper to validate and issue a single-use, expiring organization invitation."""
    org = membership.organization
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found.")

    email = str(body.get("email") or "").strip().lower()
    if not email or "@" not in email or "." not in email.split("@")[-1]:
        raise HTTPException(status_code=400, detail="A valid email address is required.")

    role = str(body.get("role") or "recruiter").strip().lower()
    allowed_roles = {"admin", "recruiter", "hiring_manager"}
    if role not in allowed_roles:
        raise HTTPException(status_code=400, detail=f"Role must be one of: {', '.join(sorted(allowed_roles))}.")

    # Role checking: Only an owner can invite an administrator
    if role == "admin" and membership.role != "owner":
        raise HTTPException(status_code=403, detail="Only organization owners can invite new administrators.")

    # Check if target user is already a member of this organization
    target_user = db.query(User).filter(func.lower(User.email) == email).first()
    if target_user:
        already_member = (
            db.query(OrganizationMembership)
            .filter(
                OrganizationMembership.organization_id == org.id,
                OrganizationMembership.user_id == target_user.id,
            )
            .first()
        )
        if already_member:
            raise HTTPException(status_code=400, detail="This user is already an active member of this organization.")

    raw_days = body.get("expires_in_days", 7)
    try:
        expires_in_days = int(raw_days if raw_days is not None else 7)
    except (ValueError, TypeError):
        raise HTTPException(status_code=400, detail="expires_in_days must be a valid integer.")
    if expires_in_days < 1 or expires_in_days > 30:
        raise HTTPException(status_code=400, detail="expires_in_days must be between 1 and 30 days.")

    now = datetime.now(timezone.utc)
    try:
        # Revoke any prior pending invitations for this email in this org
        existing_invites = (
            db.query(OrganizationInvitation)
            .filter(
                OrganizationInvitation.organization_id == org.id,
                func.lower(OrganizationInvitation.email) == email,
                OrganizationInvitation.status == "pending",
            )
            .all()
        )
        for inv in existing_invites:
            inv.status = "revoked"
            inv.revoked_at = now

        expires_at = now + timedelta(days=expires_in_days)
        token = secrets.token_urlsafe(32)

        invitation = OrganizationInvitation(
            organization_id=org.id,
            inviter_user_id=user.id,
            email=email,
            role=role,
            token=token,
            expires_at=expires_at,
            status="pending",
        )
        db.add(invitation)
        db.flush()

        outbox: list[dict] = []
        notify_org_recruiters(
            db=db,
            org_id=org.id,
            title="Team Invitation Sent",
            message=f"{user.full_name} invited {email} to join {org.name} as {role.replace('_', ' ').title()}.",
            notif_type="team_activity",
            category="team_invitations",
            link="/hr/settings",
            outbox=outbox,
            actor_user_id=user.id,
            roles=("owner", "admin"),
        )

        record_audit_log(
            db=db,
            action="invitation_created",
            entity_type="organization_invitation",
            entity_id=invitation.id,
            organization_id=org.id,
            details={"invited_email": email, "role": role, "expires_at": expires_at.isoformat()},
            request=request,
        )
        db.commit()
    except Exception:
        db.rollback()
        raise

    flush_notification_outbox(outbox)

    return {
        "id": str(invitation.id),
        "email": invitation.email,
        "role": invitation.role,
        "status": invitation.status,
        "token": invitation.token,
        "expires_at": invitation.expires_at.isoformat(),
        "invite_link": f"/invite/{invitation.token}",
    }


@router.post("/invitations", response_model=dict)
def create_organization_invitation(
    body: dict,
    current_recruiter: Annotated[tuple[User, OrganizationMembership], Depends(require_org_role("owner", "admin"))],
    request: Request,
    db: Annotated[Session, Depends(get_db)],
):
    """Allows owners/admins to invite HR members through expiring, single-use invitations."""
    user, membership = current_recruiter
    inv_data = _create_organization_invitation(
        body=body,
        user=user,
        membership=membership,
        request=request,
        db=db,
    )

    return {
        "success": True,
        "message": f"Invitation successfully sent to {inv_data['email']}.",
        "invitation": inv_data,
    }


@router.get("/invitations", response_model=dict)
def list_organization_invitations(
    current_recruiter: Annotated[tuple[User, OrganizationMembership], Depends(require_org_role("owner", "admin"))],
    db: Annotated[Session, Depends(get_db)],
):
    """Lists all pending and past invitations for the current organization."""
    user, membership = current_recruiter
    org = membership.organization
    now = datetime.now(timezone.utc)

    invitations = (
        db.query(OrganizationInvitation)
        .filter(OrganizationInvitation.organization_id == org.id)
        .order_by(OrganizationInvitation.created_at.desc())
        .all()
    )

    results = []
    has_expired_updates = False
    for inv in invitations:
        exp = inv.expires_at
        if exp.tzinfo is None:
            exp = exp.replace(tzinfo=timezone.utc)
        if inv.status == "pending" and exp < now:
            inv.status = "expired"
            has_expired_updates = True

        results.append({
            "id": str(inv.id),
            "email": inv.email,
            "role": inv.role,
            "status": inv.status,
            "token": inv.token,
            "expires_at": exp.isoformat(),
            "created_at": inv.created_at.isoformat() if inv.created_at else None,
            "accepted_at": inv.accepted_at.isoformat() if inv.accepted_at else None,
            "inviter_name": inv.inviter.full_name if inv.inviter else "Administrator",
            "invite_link": f"/invite/{inv.token}",
        })

    if has_expired_updates:
        db.commit()

    return {"success": True, "data": results}


@router.delete("/invitations/{invitation_id}", response_model=dict)
def revoke_organization_invitation(
    invitation_id: str,
    current_recruiter: Annotated[tuple[User, OrganizationMembership], Depends(require_org_role("owner", "admin"))],
    request: Request,
    db: Annotated[Session, Depends(get_db)],
):
    """Revokes a pending organization invitation."""
    user, membership = current_recruiter
    org = membership.organization

    try:
        inv_uuid = uuid.UUID(invitation_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid invitation ID format.")

    invitation = (
        db.query(OrganizationInvitation)
        .filter(
            OrganizationInvitation.id == inv_uuid,
            OrganizationInvitation.organization_id == org.id,
        )
        .first()
    )

    if not invitation:
        raise HTTPException(status_code=404, detail="Invitation not found in this organization.")

    if invitation.status == "accepted":
        raise HTTPException(status_code=400, detail="Cannot revoke an invitation that has already been accepted.")

    try:
        invitation.status = "revoked"
        invitation.revoked_at = datetime.now(timezone.utc)

        record_audit_log(
            db=db,
            action="invitation_revoked",
            entity_type="organization_invitation",
            entity_id=invitation.id,
            organization_id=org.id,
            details={"email": invitation.email, "role": invitation.role},
            request=request,
        )
        db.commit()
    except Exception:
        db.rollback()
        raise

    return {"success": True, "message": "Invitation successfully revoked."}


@router.post("/company/members", response_model=dict)
@router.post("/team/members", response_model=dict)
async def add_team_member(
    body: dict,
    current_recruiter: Annotated[tuple[User, OrganizationMembership], Depends(require_org_role("owner", "admin"))],
    request: Request,
    db: Annotated[Session, Depends(get_db)],
):
    """Onboards new team members via secure single-use, expiring organization invitations.
    Never creates accounts with shared or static passwords.
    """
    user, membership = current_recruiter
    org = membership.organization
    inv_data = _create_organization_invitation(
        body=body,
        user=user,
        membership=membership,
        request=request,
        db=db,
    )
    if org:
        await cache_service.invalidate_organization_caches(org.id)
    company_details = await get_company_details(current_recruiter=current_recruiter, db=db)

    return {
        "success": True,
        "message": f"Invitation issued to {inv_data['email']}. Account activation via invitation link is required.",
        "invitation_required": True,
        "invitation": inv_data,
        "data": company_details["data"],
    }


@router.patch("/company/members/{member_user_id}", response_model=dict)
@router.patch("/team/members/{member_user_id}", response_model=dict)
async def update_team_member_role(
    member_user_id: str,
    body: dict,
    current_recruiter: Annotated[tuple[User, OrganizationMembership], Depends(require_org_role("owner", "admin"))],
    request: Request,
    db: Annotated[Session, Depends(get_db)],
):
    """Allows organization owners/admins to update roles and titles with permission hierarchy checks."""
    user, membership = current_recruiter
    org = membership.organization
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found.")

    try:
        m_uuid = uuid.UUID(member_user_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid member user ID format.")

    target_membership = (
        db.query(OrganizationMembership)
        .filter(
            OrganizationMembership.organization_id == org.id,
            OrganizationMembership.user_id == m_uuid,
        )
        .first()
    )

    if not target_membership:
        raise HTTPException(status_code=404, detail="Team member not found in this organization.")

    new_role = (body.get("role") or "").strip().lower()
    allowed_roles = {"owner", "admin", "recruiter", "hiring_manager"}
    if new_role and new_role not in allowed_roles:
        raise HTTPException(status_code=400, detail=f"Role must be one of: {', '.join(sorted(allowed_roles))}.")

    # Permission checks:
    if target_membership.role == "owner" and new_role != "owner":
        if membership.role != "owner":
            raise HTTPException(status_code=403, detail="Only organization owners can change an owner's role.")
        owner_count = (
            db.query(OrganizationMembership)
            .filter(
                OrganizationMembership.organization_id == org.id,
                OrganizationMembership.role == "owner",
            )
            .count()
        )
        if owner_count <= 1:
            raise HTTPException(
                status_code=400,
                detail="Cannot demote the only organization owner. Transfer ownership or assign another owner first.",
            )

    if new_role == "owner" and membership.role != "owner":
        raise HTTPException(status_code=403, detail="Only organization owners can promote members to owner.")

    if membership.role == "admin":
        if target_membership.role in ("owner", "admin") and target_membership.user_id != user.id:
            raise HTTPException(status_code=403, detail="Admins cannot modify other administrators or owners.")

    old_role = target_membership.role
    outbox: list[dict] = []
    try:
        if new_role:
            target_membership.role = new_role
        if "jobTitle" in body or "job_title" in body:
            target_membership.job_title = (body.get("jobTitle") or body.get("job_title") or "").strip()

        notify_org_recruiters(
            db=db,
            org_id=org.id,
            title="Team Role Updated",
            message=f"{user.full_name} updated {target_membership.user.full_name}'s role to {target_membership.role.replace('_', ' ').title()}.",
            notif_type="team_activity",
            category="team_invitations",
            link="/hr/settings",
            outbox=outbox,
            actor_user_id=user.id,
            roles=("owner", "admin"),
        )

        record_audit_log(
            db=db,
            action="member_role_updated",
            entity_type="organization_membership",
            entity_id=target_membership.id,
            organization_id=org.id,
            details={
                "target_user_id": str(target_membership.user_id),
                "old_role": old_role,
                "new_role": target_membership.role,
            },
            request=request,
        )
        db.commit()
    except Exception:
        db.rollback()
        raise
    await cache_service.invalidate_organization_caches(org.id)
    flush_notification_outbox(outbox)

    return {
        "success": True,
        "message": f"Team member role updated to {target_membership.role}.",
        "member": {
            "id": str(target_membership.user.id),
            "name": target_membership.user.full_name,
            "email": target_membership.user.email,
            "role": target_membership.role,
            "job_title": target_membership.job_title,
        },
    }


@router.delete("/company/members/{member_user_id}", response_model=dict)
@router.delete("/team/members/{member_user_id}", response_model=dict)
async def remove_team_member(
    member_user_id: str,
    current_recruiter: Annotated[tuple[User, OrganizationMembership], Depends(require_org_role("owner", "admin"))],
    request: Request,
    db: Annotated[Session, Depends(get_db)],
):
    """Allows organization owners/admins to remove members. Cannot remove owner or self."""
    user, membership = current_recruiter
    org = membership.organization
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found.")

    try:
        m_uuid = uuid.UUID(member_user_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid member user ID format.")

    target_membership = (
        db.query(OrganizationMembership)
        .filter(
            OrganizationMembership.organization_id == org.id,
            OrganizationMembership.user_id == m_uuid,
        )
        .first()
    )

    if not target_membership:
        raise HTTPException(status_code=404, detail="Team member not found in this organization.")

    if target_membership.role == "owner":
        raise HTTPException(status_code=403, detail="The organization owner cannot be removed.")

    if membership.role == "admin" and target_membership.role in ("owner", "admin"):
        raise HTTPException(status_code=403, detail="Admins cannot remove other administrators or owners.")

    if target_membership.user_id == user.id:
        raise HTTPException(status_code=400, detail="Cannot remove your own membership with this endpoint.")

    try:
        record_audit_log(
            db=db,
            action="member_removed",
            entity_type="organization_membership",
            entity_id=target_membership.id,
            organization_id=org.id,
            details={
                "removed_user_id": str(target_membership.user_id),
                "role": target_membership.role,
            },
            request=request,
        )

        db.delete(target_membership)
        db.commit()
    except Exception:
        db.rollback()
        raise
    await cache_service.invalidate_organization_caches(org.id)
    return {"success": True, "message": "Team member successfully removed from organization."}


@router.get("/dashboard", response_model=dict)
async def get_recruiter_dashboard(
    current_recruiter: Annotated[tuple[User, OrganizationMembership], Depends(get_current_recruiter_membership)],
    db: Annotated[Session, Depends(get_db)],
):
    user, membership = current_recruiter
    org_id = membership.organization_id

    cache_key = cache_service.make_key("dashboard", "stats", "org", str(org_id))
    cached = await cache_service.get(cache_key)
    if cached is not None:
        return cached

    # Tenant-scoped jobs
    jobs = db.query(Job).filter(Job.organization_id == org_id).order_by(Job.created_at.desc()).all()
    job_ids = [j.id for j in jobs]

    # Tenant-scoped applications
    apps = (
        db.query(Application)
        .filter(Application.job_id.in_(job_ids))
        .order_by(Application.created_at.desc())
        .all()
        if job_ids else []
    )
    app_ids = [a.id for a in apps]

    # Tenant-scoped interviews
    interviews = (
        db.query(Interview)
        .filter(Interview.application_id.in_(app_ids))
        .order_by(Interview.scheduled_at.asc())
        .all()
        if app_ids else []
    )

    # Tenant-scoped offers
    offers = (
        db.query(Offer)
        .filter(Offer.application_id.in_(app_ids))
        .order_by(Offer.created_at.desc())
        .all()
        if app_ids else []
    )

    # Aggregations
    total_jobs = len(jobs)
    active_jobs = sum(1 for j in jobs if j.status == "Active")
    total_applicants = len(apps)
    shortlisted_count = sum(1 for a in apps if a.status in ("shortlisted", "interview_scheduled", "interview_done"))
    interviews_count = len(interviews)
    offers_count = len(offers)

    # Average score
    scored_apps = [a.ai_score for a in apps if a.ai_score is not None]
    avg_score = round(sum(scored_apps) / len(scored_apps), 1) if scored_apps else None

    # Pipeline stats for funnel chart
    pipeline = {
        "applied": sum(1 for a in apps if a.status == "applied"),
        "screening": sum(1 for a in apps if a.status in ("screening", "under_review")),
        "shortlisted": sum(1 for a in apps if a.status == "shortlisted"),
        "interview": sum(1 for a in apps if "interview" in a.status),
        "offered": sum(1 for a in apps if a.status == "offered"),
        "hired": sum(1 for a in apps if a.status == "hired"),
    }

    # Batch-load first employer view timestamps so top_candidates and app_cards never reference undefined vars
    viewed_map = _load_application_viewed_map(db, [a.id for a in apps])

    # Top candidates across active jobs
    top_apps = sorted(
        [a for a in apps if a.ai_score is not None],
        key=lambda x: x.final_score if x.final_score is not None else (x.ai_score or 0),
        reverse=True
    )[:5]

    top_candidates = [
        {
            "id": str(a.id),
            "applicationId": str(a.id),
            "rankPosition": idx + 1,
            "candidateName": a.candidate.full_name if a.candidate else "Candidate",
            "candidateEmail": a.candidate.email if a.candidate else "",
            "jobId": str(a.job_id),
            "jobTitle": a.job.title if a.job else "",
            "matchScore": a.ai_score,
            "skillScore": a.skill_match_score,
            "resumeScore": a.resume_score,
            "finalScore": a.final_score if a.final_score is not None else a.ai_score,
            "status": a.status,
            "appliedDate": a.created_at.strftime("%b %d, %Y") if a.created_at else "",
            "viewedAt": (viewed_at_val := viewed_map.get(str(a.id))),
            "viewed_at": viewed_at_val,
            "isViewed": bool(viewed_at_val or a.status != "applied"),
        }
        for idx, a in enumerate(top_apps)
    ]

    job_cards = [
        {
            "id": str(j.id),
            "title": j.title,
            "department": j.department or "Engineering",
            "location": j.location or "Remote",
            "workplaceType": j.workplace_type or "Remote",
            "employmentType": j.employment_type or "Full-time",
            "experienceLevel": j.experience_level or "Mid Level (2-4 yrs)",
            "salaryMin": j.salary_min,
            "salaryMax": j.salary_max,
            "salaryCurrency": j.salary_currency or "INR",
            "status": j.status,
            "applicants": len(j.applications) if j.applications else 0,
            "applicantsCount": len(j.applications) if j.applications else 0,
            "postedDate": j.created_at.strftime("%Y-%m-%d") if j.created_at else "",
        }
        for j in jobs
    ]

    app_cards = [
        {
            "id": str(a.id),
            "candidateName": a.candidate.full_name if a.candidate else "Candidate",
            "candidateEmail": a.candidate.email if a.candidate else "",
            "candidate_name": a.candidate.full_name if a.candidate else "Candidate",
            "jobId": str(a.job_id),
            "jobTitle": a.job.title if a.job else "",
            "job_title": a.job.title if a.job else "",
            "matchScore": a.ai_score,
            "skillScore": a.skill_match_score,
            "resumeScore": a.resume_score,
            "finalScore": a.final_score if a.final_score is not None else a.ai_score,
            "status": a.status,
            "appliedDate": a.created_at.strftime("%Y-%m-%d") if a.created_at else "",
            "viewedAt": (card_viewed_at := viewed_map.get(str(a.id))),
            "viewed_at": card_viewed_at,
            "isViewed": bool(card_viewed_at or a.status != "applied"),
        }
        for a in apps
    ]

    interview_cards = [
        {
            "id": str(iv.id),
            "applicationId": str(iv.application_id),
            "candidateName": iv.application.candidate.full_name if iv.application and iv.application.candidate else "Candidate",
            "jobTitle": iv.application.job.title if iv.application and iv.application.job else "",
            "roundName": iv.round_name,
            "roundType": iv.round_type,
            "scheduledAt": to_utc_iso(iv.scheduled_at),
            "date": to_utc_iso(iv.scheduled_at),
            "time": ensure_utc(iv.scheduled_at).strftime("%I:%M %p UTC") if iv.scheduled_at else "",
            "meetingLink": iv.meeting_link,
            "status": iv.status,
            "interviewer": iv.interviewer_name,
            "interviewerName": iv.interviewer_name,
        }
        for iv in interviews
    ]

    offer_cards = [
        {
            "id": str(o.id),
            "applicationId": str(o.application_id),
            "candidateName": o.application.candidate.full_name if o.application and o.application.candidate else "Candidate",
            "jobTitle": o.application.job.title if o.application and o.application.job else "",
            "salary": o.offered_salary,
            "offeredSalary": o.offered_salary,
            "salaryCurrency": o.currency or "INR",
            "salary_currency": o.currency or "INR",
            "joiningDate": o.joining_date,
            "status": o.status,
        }
        for o in offers
    ]

    result = {
        "success": True,
        "data": {
            "activeJobs": active_jobs,
            "totalJobs": total_jobs,
            "totalApplicants": total_applicants,
            "shortlistedCount": shortlisted_count,
            "interviewsCount": interviews_count,
            "offersCount": offers_count,
            "pipeline": pipeline,
            "topCandidates": top_candidates,
            "candidateScores": {
                "avgAiMatch": avg_score,
            },
            "shortlistedCandidates": {
                "total": shortlisted_count,
            },
            "postedJobs": {
                "total": total_jobs,
                "active": active_jobs,
                "list": job_cards,
            },
            "applications": {
                "total": total_applicants,
                "list": app_cards,
            },
            "interviews": {
                "total": interviews_count,
                "list": interview_cards,
            },
            "offers": {
                "total": offers_count,
                "list": offer_cards,
            },
            "rankings": {
                "list": top_candidates,
            },
        },
    }
    await cache_service.set(cache_key, result, ttl=settings.redis_cache_ttl_dashboard)
    return result


@router.get("/candidates", response_model=dict)
def get_recruiter_candidates(
    current_recruiter: Annotated[tuple[User, OrganizationMembership | None], Depends(require_org_permission("view_candidates"))],
    response: Response,
    db: Annotated[Session, Depends(get_db)],
    job_id: str | None = None,
):
    user, membership = current_recruiter
    if not membership:
        raise HTTPException(
            status_code=400,
            detail="Organization context is required via X-Organization-Id.",
        )
    org_id = membership.organization_id

    job_ids = [row[0] for row in db.query(Job.id).filter(Job.organization_id == org_id).all()]
    if job_id:
        try:
            j_uuid = uuid.UUID(job_id)
            job_ids = [jid for jid in job_ids if jid == j_uuid]
        except ValueError as err:
            raise HTTPException(
                status_code=400,
                detail="Invalid job_id format. Must be a valid UUID.",
            ) from err

    apps = (
        db.query(Application)
        .options(
            joinedload(Application.job),
            joinedload(Application.resume),
            joinedload(Application.candidate)
            .joinedload(User.candidate_profile)
            .selectinload(CandidateProfile.skills)
            .joinedload(CandidateSkill.skill),
            joinedload(Application.screening).selectinload(Screening.skill_results),
        )
        .filter(Application.job_id.in_(job_ids))
        .order_by(Application.created_at.desc())
        .all()
        if job_ids
        else []
    )

    avatar_map = resolve_batch_candidate_avatars(
        [a.candidate for a in apps if a.candidate is not None],
        local_url_template="/api/recruiter/candidates/{candidate_id}/avatar",
        expires_in=300,
    )

    viewed_map = _load_application_viewed_map(db, [a.id for a in apps])

    def _parse_json_safe(raw_val, default):
        if raw_val is None:
            return default
        if isinstance(raw_val, (list, dict)):
            return raw_val
        if isinstance(raw_val, str) and raw_val.strip():
            try:
                return json.loads(raw_val)
            except Exception:
                return default
        return default

    has_signed_supabase_avatar = False
    candidate_cards = []
    for a in apps:
        cand = a.candidate
        prof = cand.candidate_profile if cand else None
        resume_obj = getattr(a, "resume", None)
        skills = [cs.skill.name for cs in prof.skills if cs.skill] if prof else []
        cand_meta = cand.settings if cand and isinstance(cand.settings, dict) else {}
        exp_history = _parse_json_safe(prof.experience_data if prof else None, None)
        if not exp_history:
            exp_history = cand_meta.get("experience", [])
        projects_list = _parse_json_safe(prof.projects_data if prof else None, [])
        certs_list = _parse_json_safe(prof.certifications_data if prof else None, [])
        manually_edited = _parse_json_safe(prof.manually_edited_fields if prof else None, [])
        about_text = prof.summary if prof and prof.summary else (cand_meta.get("about") or "")
        viewed_at_val = viewed_map.get(str(a.id))

        has_avatar, avatar_url = avatar_map.get(cand.id, (False, None)) if cand else (False, None)
        if cand and (cand.avatar_storage_provider or "").lower() == "supabase" and avatar_url:
            has_signed_supabase_avatar = True

        candidate_cards.append({
            "id": str(a.id),
            "applicationId": str(a.id),
            "candidateId": str(cand.id) if cand else "",
            "name": cand.full_name if cand else "Candidate",
            "candidate_name": cand.full_name if cand else "Candidate",
            "candidateName": cand.full_name if cand else "Candidate",
            "email": cand.email if cand else "",
            "phone": cand.phone if cand else None,
            "hasAvatar": has_avatar,
            "avatarUrl": avatar_url,
            "avatar_url": avatar_url,
            "avatarUpdatedAt": (
                cand.avatar_updated_at.isoformat() if cand and cand.avatar_updated_at else None
            ),
            "jobTitle": a.job.title if a.job else "",
            "jobId": str(a.job_id),
            "status": a.status,
            "viewedAt": viewed_at_val,
            "viewed_at": viewed_at_val,
            "isViewed": bool(viewed_at_val or a.status != "applied"),
            "experience": prof.total_experience_years if prof and prof.total_experience_years is not None else 0,
            "education": (prof.education_summary or prof.degree or "Bachelor's") if prof else "Bachelor's",
            "college": prof.college if prof and prof.college else "",
            "degree": prof.degree if prof and prof.degree else "",
            "location": prof.location if prof and prof.location else "India",
            "skills": skills,
            "about": about_text,
            "matchScore": a.ai_score,
            "appliedDate": a.created_at.strftime("%Y-%m-%d") if a.created_at else "",
            "resumeUploaded": bool(a.resume_url or a.resume_id),
            "resumeUrl": a.resume_url or (f"/api/resumes/{a.resume_id}/download" if a.resume_id else None),
            "resumeId": str(a.resume_id) if a.resume_id else None,
            "resumeFilename": resume_obj.filename if resume_obj else a.resume_filename,
            "storageProvider": resume_obj.storage_provider if resume_obj else None,
            "experienceHistory": exp_history,
            "projects": projects_list,
            "certifications": certs_list,
            "manuallyEditedFields": manually_edited,
            "links": {
                "linkedin": prof.linkedin_url if prof else None,
                "github": prof.github_url if prof else None,
                "portfolio": prof.portfolio_url if prof else None,
            },
            "screening": {
                "screeningId": str(a.screening.id),
                "overallScore": a.screening.overall_score,
                "skillsScore": a.screening.skills_score,
                "experienceScore": a.screening.experience_score,
                "educationScore": a.screening.education_score,
                "semanticScore": a.screening.semantic_score,
                "eligibilityPassed": a.screening.eligibility_passed,
                "needsHumanReview": a.screening.needs_human_review,
                "strengths": json.loads(a.screening.strengths) if a.screening.strengths else [],
                "gaps": json.loads(a.screening.gaps) if a.screening.gaps else [],
                "explanation": a.screening.explanation,
                "skillResults": [
                    {
                        "skill": sr.skill_name,
                        "matchType": sr.match_type,
                        "matchScore": sr.match_score,
                        "explanation": sr.explanation,
                        "evidence": sr.evidence,
                    }
                    for sr in (a.screening.skill_results or [])
                ],
            } if a.screening else (json.loads(a.analysis_data) if a.analysis_data else None),
        })

    if has_signed_supabase_avatar:
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["Referrer-Policy"] = "no-referrer"

    return {"success": True, "data": candidate_cards}


def _authorize_hr_candidate_avatar(
    candidate_id: str,
    recruiter_ctx: tuple[User, OrganizationMembership | None],
    db: Session,
) -> User:
    """Authorizes HR/Admin access to a candidate's profile photo within active org boundaries."""
    user, membership = recruiter_ctx
    try:
        cand_uuid = uuid.UUID(candidate_id)
    except (ValueError, TypeError) as err:
        raise HTTPException(status_code=400, detail="Invalid candidate ID format.") from err

    if not membership:
        if user.role == "admin":
            raise HTTPException(
                status_code=400,
                detail="Organization context is required via X-Organization-Id.",
            )
        raise HTTPException(
            status_code=403,
            detail="Forbidden: Active organization membership required.",
        )

    has_org_app = (
        db.query(Application.id)
        .join(Application.job)
        .filter(
            Application.candidate_id == cand_uuid,
            Job.organization_id == membership.organization_id,
        )
        .first()
    )
    if not has_org_app:
        raise HTTPException(
            status_code=403,
            detail="Forbidden: Candidate has not applied to a job in your active organization.",
        )

    cand = db.query(User).filter(User.id == cand_uuid).first()
    if not cand or not (cand.avatar_storage_path or "").strip():
        raise HTTPException(status_code=404, detail="Candidate profile photo not found.")
    return cand


@router.get("/candidates/{candidate_id}/avatar-url", response_model=dict)
def get_hr_candidate_avatar_url(
    candidate_id: str,
    current_recruiter: Annotated[tuple[User, OrganizationMembership | None], Depends(require_org_permission("view_candidates"))],
    response: Response,
    db: Annotated[Session, Depends(get_db)],
):
    """Issues a short-lived signed URL (or local stream URL) for an authorized organization applicant."""
    cand = _authorize_hr_candidate_avatar(candidate_id, current_recruiter, db)
    provider = (cand.avatar_storage_provider or "local").strip().lower()
    if provider == "supabase":
        bucket = (cand.avatar_storage_bucket or get_avatars_bucket()).strip() or get_avatars_bucket()
        signed_url = create_supabase_signed_url(
            storage_path=cand.avatar_storage_path,
            expires_in=300,
            bucket=bucket,
        )
        if not signed_url:
            raise HTTPException(
                status_code=503,
                detail="Unable to generate candidate profile photo URL right now.",
            )
        delivery_url = signed_url
    else:
        delivery_url = append_avatar_version(f"/api/recruiter/candidates/{cand.id}/avatar", cand)

    response.headers["Cache-Control"] = "private, no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    return {
        "success": True,
        "data": {
            "candidateId": str(cand.id),
            "hasAvatar": True,
            "avatarUrl": delivery_url,
            "expiresIn": 300,
            "updatedAt": cand.avatar_updated_at.isoformat() if cand.avatar_updated_at else None,
        },
    }


@router.get("/candidates/{candidate_id}/avatar")
def get_hr_candidate_avatar_image(
    candidate_id: str,
    current_recruiter: Annotated[tuple[User, OrganizationMembership | None], Depends(require_org_permission("view_candidates"))],
    db: Annotated[Session, Depends(get_db)],
):
    """Authenticated binary response for an authorized organization applicant's profile photo."""
    cand = _authorize_hr_candidate_avatar(candidate_id, current_recruiter, db)
    bucket = (cand.avatar_storage_bucket or get_avatars_bucket()).strip() or get_avatars_bucket()
    img_bytes = read_private_storage_bytes(
        cand.avatar_storage_provider,
        cand.avatar_storage_path,
        bucket=bucket,
        require_avatars_dir=True,
    )
    return Response(
        content=img_bytes,
        media_type=cand.avatar_mime_type or "image/webp",
        headers={
            "Cache-Control": "private, no-store, no-cache, must-revalidate",
            "Pragma": "no-cache",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'",
            "Referrer-Policy": "no-referrer",
        },
    )


async def _read_bounded_org_logo_upload(upload_file: UploadFile) -> bytes:
    """Reads an uploaded company logo in bounded chunks up to MAX_ORG_LOGO_UPLOAD_BYTES."""
    chunk_size = 64 * 1024
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await upload_file.read(chunk_size)
        if not chunk:
            break
        total += len(chunk)
        if total > MAX_ORG_LOGO_UPLOAD_BYTES:
            max_mb = MAX_ORG_LOGO_UPLOAD_BYTES // (1024 * 1024)
            raise HTTPException(
                status_code=getattr(status, "HTTP_413_CONTENT_TOO_LARGE", 413),
                detail=f"Organization logo exceeds maximum allowed size of {max_mb} MB.",
            )
        chunks.append(chunk)
    payload = b"".join(chunks)
    if len(payload) == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded organization logo is empty.",
        )
    return payload


def _queue_previous_org_logo_deletion(
    db: Session,
    *,
    expected_org_id: uuid.UUID,
    old_path: str,
    old_provider: str,
    old_bucket: str,
    now: datetime,
) -> StorageDeletionJob | None:
    """Validates org ownership and enqueues durable deletion for a replaced/removed company logo."""
    try:
        normalized_provider, normalized_bucket, safe_old, _ = validate_organization_logo_storage_reference(
            org_id=expected_org_id,
            storage_path=old_path,
            storage_provider=old_provider,
            storage_bucket=old_bucket,
            check_local_exists=False,
        )
    except StorageDeleteError as err:
        logger.warning(
            "Refusing to enqueue previous organization logo deletion for org %s: %s",
            expected_org_id,
            err,
        )
        return None

    if normalized_provider == "local" and safe_old is not None:
        target_path = str(safe_old)
        path_candidates = [old_path, target_path]
    else:
        target_path = old_path
        path_candidates = [old_path]

    effective_bucket = normalized_bucket or old_bucket

    existing = (
        db.query(StorageDeletionJob)
        .filter(
            StorageDeletionJob.storage_provider == normalized_provider,
            StorageDeletionJob.storage_path.in_(path_candidates),
            StorageDeletionJob.storage_bucket == effective_bucket,
            StorageDeletionJob.resource_type == "organization_logo",
            StorageDeletionJob.job_status.in_(["pending", "failed", "processing"]),
        )
        .first()
    )
    if existing is not None:
        return None

    job = StorageDeletionJob(
        storage_provider=normalized_provider,
        storage_path=target_path,
        storage_bucket=effective_bucket,
        resource_type="organization_logo",
        job_status="pending",
        retry_count=0,
        max_retries=5,
        next_retry_at=now,
    )
    db.add(job)
    return job


@router.post(
    "/company/logo",
    response_model=dict,
    dependencies=[Depends(rate_limit(times=10, seconds=60, prefix="org_logo_write"))],
)
async def upload_or_replace_company_logo(
    current_recruiter: Annotated[
        tuple[User, OrganizationMembership | None],
        Depends(require_org_permission("manage_organization_branding")),
    ],
    request: Request,
    response: Response,
    db: Annotated[Session, Depends(get_db)],
    file: UploadFile | None = None,
    logo: UploadFile | None = None,
):
    """Upload or replace the active organization's company logo (OWNER, ADMIN, or scoped Platform Admin)."""
    user, membership = current_recruiter
    if not membership or not membership.organization_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Organization context is required via X-Organization-Id.",
        )

    target_file = file or logo
    if not target_file:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No organization logo image file was uploaded.",
        )

    org_uuid = membership.organization_id
    raw_bytes = await _read_bounded_org_logo_upload(target_file)
    stored = save_organization_logo(raw_bytes, org_uuid)

    persisted = False
    now = datetime.now(timezone.utc)

    try:
        locked_org = ConsentService.lock_organization_for_persistence(db, org_uuid)

        old_path = (locked_org.logo_storage_path or "").strip()
        old_provider = (locked_org.logo_storage_provider or "local").strip().lower()
        old_bucket = (locked_org.logo_storage_bucket or get_org_logos_bucket()).strip() or get_org_logos_bucket()

        if old_path and old_path != stored.storage_path:
            _queue_previous_org_logo_deletion(
                db,
                expected_org_id=locked_org.id,
                old_path=old_path,
                old_provider=old_provider,
                old_bucket=old_bucket,
                now=now,
            )

        prev_updated = locked_org.logo_updated_at
        if prev_updated is not None:
            if prev_updated.tzinfo is None:
                prev_updated = prev_updated.replace(tzinfo=timezone.utc)
            if now <= prev_updated:
                now = prev_updated + timedelta(milliseconds=1)

        locked_org.logo_url = None
        locked_org.logo_storage_path = stored.storage_path
        locked_org.logo_storage_provider = stored.storage_provider
        locked_org.logo_storage_bucket = stored.storage_bucket
        locked_org.logo_mime_type = stored.mime_type
        locked_org.logo_file_size = stored.file_size
        locked_org.logo_updated_at = now

        record_audit_log(
            db=db,
            action="organization_logo_replaced" if old_path else "organization_logo_uploaded",
            entity_type="organization",
            entity_id=locked_org.id,
            user_id=user.id,
            organization_id=locked_org.id,
            details={
                "provider": stored.storage_provider,
                "mime_type": stored.mime_type,
                "file_size": stored.file_size,
                "width": stored.width,
                "height": stored.height,
                "has_transparency": stored.has_transparency,
            },
            request=request,
        )

        db.commit()
        persisted = True
        db.refresh(locked_org)
    except Exception:
        db.rollback()
        if not persisted:
            cleanup_uncommitted_upload(
                dest_path=Path(stored.storage_path) if stored.storage_provider == "local" else None,
                storage_provider=stored.storage_provider,
                storage_path=stored.storage_path,
                storage_bucket=stored.storage_bucket,
            )
        raise

    await cache_service.invalidate_organization_caches(locked_org.id)
    await cache_service.invalidate_job_caches(org_id=locked_org.id)

    _, public_logo_url = build_organization_logo_public_url(locked_org)
    response.headers["Cache-Control"] = "private, no-store"

    return {
        "success": True,
        "data": {
            "organizationId": str(locked_org.id),
            "hasLogo": True,
            "logoUrl": public_logo_url,
            "mimeType": locked_org.logo_mime_type,
            "fileSize": locked_org.logo_file_size,
            "width": stored.width,
            "height": stored.height,
            "hasTransparency": stored.has_transparency,
            "updatedAt": locked_org.logo_updated_at.isoformat() if locked_org.logo_updated_at else None,
        },
    }


@router.delete(
    "/company/logo",
    response_model=dict,
    dependencies=[Depends(rate_limit(times=10, seconds=60, prefix="org_logo_write"))],
)
async def delete_company_logo(
    current_recruiter: Annotated[
        tuple[User, OrganizationMembership | None],
        Depends(require_org_permission("manage_organization_branding")),
    ],
    request: Request,
    response: Response,
    db: Annotated[Session, Depends(get_db)],
):
    """Idempotently removes the active organization's company logo and enqueues worker deletion."""
    user, membership = current_recruiter
    if not membership or not membership.organization_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Organization context is required via X-Organization-Id.",
        )

    org_uuid = membership.organization_id
    now = datetime.now(timezone.utc)

    try:
        locked_org = ConsentService.lock_organization_for_persistence(db, org_uuid)

        old_path = (locked_org.logo_storage_path or "").strip()
        old_provider = (locked_org.logo_storage_provider or "local").strip().lower()
        old_bucket = (locked_org.logo_storage_bucket or get_org_logos_bucket()).strip() or get_org_logos_bucket()

        if old_path:
            _queue_previous_org_logo_deletion(
                db,
                expected_org_id=locked_org.id,
                old_path=old_path,
                old_provider=old_provider,
                old_bucket=old_bucket,
                now=now,
            )

        locked_org.logo_url = None
        locked_org.logo_storage_path = None
        locked_org.logo_storage_provider = None
        locked_org.logo_storage_bucket = None
        locked_org.logo_mime_type = None
        locked_org.logo_file_size = None
        locked_org.logo_updated_at = None

        if old_path:
            record_audit_log(
                db=db,
                action="organization_logo_deleted",
                entity_type="organization",
                entity_id=locked_org.id,
                user_id=user.id,
                organization_id=locked_org.id,
                details={"provider": old_provider},
                request=request,
            )

        db.commit()
    except Exception:
        db.rollback()
        raise

    await cache_service.invalidate_organization_caches(locked_org.id)
    await cache_service.invalidate_job_caches(org_id=locked_org.id)

    response.headers["Cache-Control"] = "private, no-store"
    return {
        "success": True,
        "data": {
            "organizationId": str(locked_org.id),
            "hasLogo": False,
            "logoUrl": None,
            "updatedAt": None,
        },
    }

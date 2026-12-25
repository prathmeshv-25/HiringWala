from datetime import datetime, timezone
from typing import Annotated
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.rate_limit import rate_limit
from app.core.security import create_access_token, get_current_user
from app.db.models.user import User
from app.db.models.organization import Organization, OrganizationMembership, OrganizationInvitation
from app.services.audit.audit_service import record_audit_log
from app.services.notifications.notification_service import (
    flush_notification_outbox,
    notify_org_recruiters,
)

router = APIRouter(prefix="/invitations", tags=["Invitations"])


@router.get("/{token}", response_model=dict)
def inspect_invitation(
    token: str,
    db: Annotated[Session, Depends(get_db)],
):
    """Public endpoint to inspect and validate an invitation token before accepting or registering."""
    token_str = token.strip()
    invitation = (
        db.query(OrganizationInvitation)
        .filter(OrganizationInvitation.token == token_str)
        .first()
    )

    if not invitation:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Invitation not found. Please check your link or contact the organization administrator.",
        )

    now = datetime.now(timezone.utc)
    expires_at = invitation.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)

    if invitation.status == "revoked" or invitation.revoked_at is not None:
        return {
            "valid": False,
            "status": "revoked",
            "detail": "This invitation has been revoked by the organization administrator.",
            "email": invitation.email,
        }

    if invitation.status == "accepted" or invitation.accepted_at is not None:
        return {
            "valid": False,
            "status": "accepted",
            "detail": "This invitation has already been accepted and cannot be reused.",
            "email": invitation.email,
        }

    if expires_at < now:
        if invitation.status != "expired":
            invitation.status = "expired"
            db.commit()
        return {
            "valid": False,
            "status": "expired",
            "detail": "This invitation link has expired.",
            "email": invitation.email,
        }

    org = invitation.organization
    inviter = invitation.inviter

    return {
        "valid": True,
        "status": "pending",
        "email": invitation.email,
        "role": invitation.role,
        "expires_at": expires_at.isoformat(),
        "organization": {
            "id": str(org.id) if org else None,
            "name": org.name if org else "Unknown Organization",
            "slug": org.slug if org else None,
            "website": org.website if org else None,
            "logo_url": org.logo_url if org else None,
        },
        "inviter": {
            "name": inviter.full_name if inviter else "Team Administrator",
            "email": inviter.email if inviter else None,
        },
    }


@router.post("/{token}/accept", response_model=dict, dependencies=[Depends(rate_limit(times=10, seconds=60, prefix="invite_accept"))])
def accept_invitation(
    token: str,
    request: Request,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    """Allows an authenticated user to accept an organization invitation."""
    token_str = token.strip()
    now = datetime.now(timezone.utc)

    invitation = (
        db.query(OrganizationInvitation)
        .filter(OrganizationInvitation.token == token_str)
        .first()
    )

    if not invitation:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Invitation not found.",
        )

    if invitation.status == "revoked" or invitation.revoked_at is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This invitation has been revoked by the organization administrator.",
        )

    if invitation.status == "accepted" or invitation.accepted_at is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This invitation has already been accepted and cannot be reused.",
        )

    expires_at = invitation.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)

    if expires_at < now:
        invitation.status = "expired"
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This invitation has expired. Please request a new invite from your organization administrator.",
        )

    # Normalize emails before comparison (trim whitespace and case-normalize)
    user_email = (current_user.email or "").strip().lower()
    invite_email = (invitation.email or "").strip().lower()

    if user_email != invite_email:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden: This invitation was issued for a different email address. Please sign in with the invited email account.",
        )

    # Enforce verified email check
    is_verified = getattr(current_user, "is_verified", True) and getattr(current_user, "email_verified", True)
    if not is_verified:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden: Your email address must be verified before accepting an organization invitation.",
        )

    org = invitation.organization
    if not org:
        raise HTTPException(status_code=404, detail="Organization associated with this invite no longer exists.")

    # Check if membership already exists and accept invitation atomically
    try:
        existing_membership = (
            db.query(OrganizationMembership)
            .filter(
                OrganizationMembership.organization_id == org.id,
                OrganizationMembership.user_id == current_user.id,
            )
            .first()
        )

        if existing_membership:
            existing_membership.role = invitation.role
            membership = existing_membership
        else:
            membership = OrganizationMembership(
                organization_id=org.id,
                user_id=current_user.id,
                role=invitation.role,
                job_title=invitation.role.replace("_", " ").title(),
            )
            db.add(membership)

        # If the user was registered as a pure candidate, grant recruiter portal access
        if current_user.role == "candidate":
            current_user.role = "recruiter"

        # Mark invitation as accepted (single-use enforcement)
        invitation.status = "accepted"
        invitation.accepted_at = now

        outbox: list[dict] = []
        notify_org_recruiters(
            db=db,
            org_id=org.id,
            title="Team Invitation Accepted",
            message=f"{current_user.full_name} joined {org.name} as {invitation.role.replace('_', ' ').title()}.",
            notif_type="team_activity",
            category="team_invitations",
            link="/hr/settings",
            outbox=outbox,
            actor_user_id=current_user.id,
            roles=("owner", "admin"),
        )

        record_audit_log(
            db=db,
            action="invitation_accepted",
            entity_type="organization_invitation",
            entity_id=invitation.id,
            organization_id=org.id,
            details={
                "user_id": str(current_user.id),
                "email": current_user.email,
                "role": invitation.role,
                "organization_name": org.name,
            },
            request=request,
        )

        db.commit()
    except Exception:
        db.rollback()
        raise

    flush_notification_outbox(outbox)

    # Issue a fresh JWT token scoped to the newly joined organization
    new_token = create_access_token(
        user_id=current_user.id,
        role=current_user.role,
        email=current_user.email,
        organization_id=org.id,
    )

    return {
        "success": True,
        "message": f"Successfully joined {org.name} as {invitation.role.replace('_', ' ').title()}.",
        "token": new_token,
        "organization": {
            "id": str(org.id),
            "name": org.name,
            "slug": org.slug,
            "role": invitation.role,
        },
    }

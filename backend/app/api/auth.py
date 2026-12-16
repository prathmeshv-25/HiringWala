from datetime import datetime, timezone
import re
import uuid
from typing import Annotated
from fastapi import APIRouter, Depends, HTTPException, Request, Response, Security, status
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import BaseModel, field_validator
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.core.rate_limit import rate_limit
from app.core.security import (
    create_access_token,
    create_refresh_token,
    get_current_user,
    hash_password,
    is_token_revoked_async,
    revoke_token,
    revoke_token_async,
    security_scheme,
    verify_password,
    verify_token_payload_async,
)
from app.db.models.user import User
from app.db.models.organization import Organization, OrganizationMembership, OrganizationInvitation
from app.db.models.candidate_profile import CandidateProfile
from app.schemas.auth import (
    AuthResponse,
    LoginRequest,
    RefreshTokenRequest,
    UserProfileResponse,
    OrganizationSummary,
)
from app.services.audit.audit_service import record_audit_log
from app.services.storage.storage_service import resolve_user_avatar_delivery

settings = get_settings()
router = APIRouter(tags=["Authentication"])

# ── Password strength regex (min 8 chars, 1 uppercase, 1 digit, 1 special char)
_PASSWORD_RE = re.compile(r"^(?=.*[A-Z])(?=.*\d)(?=.*[!@#$%^&*()_+\-=\[\]{}|;:,.<>?]).{8,}$")


class RegisterRequest(BaseModel):
    """Unified registration body for candidates, HR owners, and invited members."""

    name: str
    email: str
    password: str
    role: str = "candidate"
    phone: str | None = None
    # Candidate-specific
    college: str | None = None
    # HR-specific
    companyName: str | None = None
    jobTitle: str | None = None
    # Expiring Single-Use Invitation Token
    inviteToken: str | None = None
    invite_token: str | None = None

    @field_validator("email")
    @classmethod
    def email_must_be_valid(cls, v: str) -> str:
        v = v.strip().lower()
        if "@" not in v or "." not in v.split("@")[-1]:
            raise ValueError("Invalid email address.")
        return v

    @field_validator("name")
    @classmethod
    def name_not_empty(cls, v: str) -> str:
        v = v.strip()
        if not v or len(v) < 2:
            raise ValueError("Name must be at least 2 characters.")
        return v

    @field_validator("password")
    @classmethod
    def password_must_be_strong(cls, v: str) -> str:
        if not v or len(v) < 8:
            raise ValueError("Password must be at least 8 characters.")
        if not _PASSWORD_RE.match(v):
            raise ValueError(
                "Password must contain at least one uppercase letter, one digit, and one special character."
            )
        return v

    @field_validator("role")
    @classmethod
    def role_must_be_valid(cls, v: str) -> str:
        allowed = {"candidate", "hr", "recruiter"}
        v = v.lower()
        if v not in allowed:
            raise ValueError(f"Role must be one of: {', '.join(sorted(allowed))}.")
        return v


def _apply_avatar_delivery_security_headers(
    response: Response | None,
    user: User,
    avatar_url: str | None,
) -> None:
    """Applies strict cache/referrer headers whenever a response includes a Supabase signed avatar URL."""
    if (
        response is not None
        and avatar_url
        and (user.avatar_storage_provider or "").lower() == "supabase"
        and (user.avatar_storage_path or "").strip()
    ):
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["Referrer-Policy"] = "no-referrer"


def build_profile_response(user: User, db: Session, active_org_id: str | None = None) -> UserProfileResponse:
    company_name = None
    company_email = None
    job_title = None
    organization_id = None
    org_role = None
    college = None
    organizations: list[OrganizationSummary] = []

    memberships = (
        db.query(OrganizationMembership)
        .filter(OrganizationMembership.user_id == user.id)
        .all()
    )

    for m in memberships:
        if m.organization:
            organizations.append(
                OrganizationSummary(
                    id=str(m.organization.id),
                    name=m.organization.name,
                    slug=m.organization.slug,
                    role=m.role,
                    job_title=m.job_title,
                    is_active=False,
                )
            )

    if memberships:
        active_m = None
        if active_org_id:
            for m in memberships:
                if str(m.organization_id) == str(active_org_id):
                    active_m = m
                    break
        if not active_m:
            active_m = memberships[0]

        organization_id = str(active_m.organization_id)
        org_role = active_m.role
        job_title = active_m.job_title
        if active_m.organization:
            company_name = active_m.organization.name
            company_email = user.email

        for o in organizations:
            if o.id == organization_id:
                o.is_active = True

    if user.candidate_profile:
        college = user.candidate_profile.college

    _, resolved_avatar_url = resolve_user_avatar_delivery(
        user,
        local_stream_url="/api/candidate/avatar",
        expires_in=300,
    )

    return UserProfileResponse(
        id=str(user.id),
        email=user.email,
        full_name=user.full_name,
        role=user.role,
        phone=user.phone,
        avatar_url=resolved_avatar_url,
        company_name=company_name,
        company_email=company_email,
        job_title=job_title,
        college=college,
        organization_id=organization_id,
        org_role=org_role,
        organizations=organizations,
    )


@router.post("/auth/register", response_model=AuthResponse, status_code=status.HTTP_201_CREATED, dependencies=[Depends(rate_limit(times=10, seconds=60, prefix="auth_register"))])
async def register(req: RegisterRequest, request: Request, response: Response, db: Annotated[Session, Depends(get_db)]):
    """Register a new candidate, HR owner, or invited team member.

    - HR owner registration creates an organization and its first owner membership.
    - If inviteToken is passed, validates single-use & expiration, and joins that organization.
    - Returns 409 if the email is already registered.
    - Requires a strong password (>=8 chars, 1 uppercase, 1 digit, 1 special char).
    """
    existing_user = db.query(User).filter(func.lower(User.email) == req.email).first()
    if existing_user:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists. Please use /api/auth/login to sign in.",
        )

    # Validate invitation token if provided
    invitation = None
    token_str = req.inviteToken or req.invite_token
    if token_str:
        now = datetime.now(timezone.utc)
        invitation = (
            db.query(OrganizationInvitation)
            .filter(OrganizationInvitation.token == token_str.strip())
            .first()
        )
        if not invitation:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid invitation token.",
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
                detail="This invitation link has expired. Please ask your administrator to send a new invite.",
            )

        # Normalize email addresses before comparison (trim whitespace and case-normalize)
        req_email = req.email.strip().lower()
        invite_email = invitation.email.strip().lower()
        if req_email != invite_email:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Forbidden: Registration email does not match the invitation email address.",
            )

    normalized_role = "hr" if (req.role in ("hr", "recruiter") or invitation is not None) else "candidate"

    # Create user, organization/membership/profile, and audit log atomically
    try:
        user = User(
            email=req.email,
            full_name=req.name,
            role=normalized_role,
            phone=req.phone,
            password_hash=hash_password(req.password),
            is_verified=True,
        )
        db.add(user)
        db.flush()

        org_id = None
        if invitation is not None:
            # Enforce server-side authority: role and organization come strictly from invitation record
            org = invitation.organization
            org_id = org.id
            membership = OrganizationMembership(
                organization_id=org.id,
                user_id=user.id,
                role=invitation.role,
                job_title=invitation.role.replace("_", " ").title(),
            )
            db.add(membership)
            invitation.status = "accepted"
            invitation.accepted_at = datetime.now(timezone.utc)
        elif normalized_role == "hr":
            # HR Owner registration creates an organization and its first owner membership
            company_name = req.companyName or f"{req.name}'s Company"
            slug = f"{company_name.lower().replace(' ', '-')}-{uuid.uuid4().hex[:6]}"
            org = Organization(name=company_name, slug=slug)
            db.add(org)
            db.flush()

            org_id = org.id
            membership = OrganizationMembership(
                organization_id=org.id,
                user_id=user.id,
                role="owner",
                job_title=req.jobTitle or "Founder & Talent Lead",
            )
            db.add(membership)
        else:
            # Candidate profile
            profile = CandidateProfile(
                user_id=user.id,
                college=req.college,
                headline=f"Aspiring {req.college or 'Software'} Engineer",
            )
            db.add(profile)

        record_audit_log(
            db=db,
            action="user_registered",
            entity_type="user",
            entity_id=user.id,
            organization_id=org_id,
            details={"role": user.role, "email": user.email, "invited": invitation is not None},
            request=request,
        )

        db.commit()
        db.refresh(user)
    except Exception:
        db.rollback()
        raise

    access_token = create_access_token(
        user_id=user.id,
        role=user.role,
        email=user.email,
        organization_id=org_id,
    )
    refresh_token = create_refresh_token(
        user_id=user.id,
        role=user.role,
        email=user.email,
        organization_id=org_id,
    )
    profile_data = build_profile_response(user, db, active_org_id=str(org_id) if org_id else None)
    _apply_avatar_delivery_security_headers(response, user, profile_data.avatar_url)

    return AuthResponse(
        token=access_token,
        access_token=access_token,
        refresh_token=refresh_token,
        token_type="bearer",
        expires_in=settings.access_token_expire_minutes * 60,
        user=profile_data,
    )


@router.post("/auth/login", response_model=AuthResponse, dependencies=[Depends(rate_limit(times=10, seconds=60, prefix="auth_login"))])
async def login(req: LoginRequest, request: Request, response: Response, db: Annotated[Session, Depends(get_db)]):
    """Authenticate with email + password."""
    normalized_email = req.email.strip().lower()
    user = db.query(User).filter(func.lower(User.email) == normalized_email).first()

    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )

    if not user.password_hash:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="This account was created via a third-party provider. Please use the original sign-in method.",
        )

    if not verify_password(req.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your account has been deactivated. Contact support.",
        )

    req_org_id = request.headers.get("X-Organization-Id") or request.headers.get("x-organization-id")
    org_id = None
    if req_org_id:
        try:
            target_org_uuid = uuid.UUID(req_org_id)
            m = db.query(OrganizationMembership).filter(
                OrganizationMembership.user_id == user.id,
                OrganizationMembership.organization_id == target_org_uuid,
            ).first()
            if m:
                org_id = m.organization_id
        except ValueError:
            pass

    if not org_id:
        membership = db.query(OrganizationMembership).filter(OrganizationMembership.user_id == user.id).first()
        if membership:
            org_id = membership.organization_id

    access_token = create_access_token(
        user_id=user.id,
        role=user.role,
        email=user.email,
        organization_id=org_id,
    )
    refresh_token = create_refresh_token(
        user_id=user.id,
        role=user.role,
        email=user.email,
        organization_id=org_id,
    )

    try:
        record_audit_log(
            db=db,
            action="user_login",
            entity_type="user",
            entity_id=user.id,
            organization_id=org_id,
            request=request,
        )
        db.commit()
    except Exception:
        db.rollback()
        raise

    profile_data = build_profile_response(user, db, active_org_id=str(org_id) if org_id else None)
    _apply_avatar_delivery_security_headers(response, user, profile_data.avatar_url)

    return AuthResponse(
        token=access_token,
        access_token=access_token,
        refresh_token=refresh_token,
        token_type="bearer",
        expires_in=settings.access_token_expire_minutes * 60,
        user=profile_data,
    )


@router.post(
    "/auth/refresh",
    response_model=AuthResponse,
    dependencies=[Depends(rate_limit(times=20, seconds=60, prefix="auth_refresh"))],
)
async def refresh_token_endpoint(
    request: Request,
    response: Response,
    body: RefreshTokenRequest | None = None,
    db: Annotated[Session, Depends(get_db)] = None,
):
    """Refreshes an access token using a valid refresh token.
    Implements Refresh Token Rotation: revokes the consumed refresh token and issues a new pair.
    """
    raw_token = None
    if body and body.refresh_token:
        raw_token = body.refresh_token.strip()
    if not raw_token:
        auth_header = request.headers.get("Authorization")
        if auth_header and auth_header.startswith("Bearer "):
            raw_token = auth_header.split(" ", 1)[1].strip()
    if not raw_token:
        raw_token = request.headers.get("X-Refresh-Token")

    if not raw_token:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Refresh token is required.",
        )

    # Validate signature, expiration, token type, and distributed revocation asynchronously
    payload = await verify_token_payload_async(raw_token, expected_type="refresh")

    user_id_str = payload.get("sub")
    try:
        user_uuid = uuid.UUID(user_id_str)
    except (ValueError, TypeError):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token payload subject.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user = db.query(User).filter(User.id == user_uuid).first()
    if not user or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User account is inactive or not found.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    org_id_str = payload.get("org_id")
    org_uuid = None
    if org_id_str:
        try:
            org_uuid = uuid.UUID(org_id_str)
        except (ValueError, TypeError):
            pass

    # Refresh Token Rotation: Revoke previous refresh token
    await revoke_token_async(raw_token, payload)

    new_access_token = create_access_token(
        user_id=user.id,
        role=user.role,
        email=user.email,
        organization_id=org_uuid,
    )
    new_refresh_token = create_refresh_token(
        user_id=user.id,
        role=user.role,
        email=user.email,
        organization_id=org_uuid,
    )

    try:
        record_audit_log(
            db=db,
            action="token_refreshed",
            entity_type="user",
            entity_id=user.id,
            organization_id=org_uuid,
            details={"email": user.email, "role": user.role},
            request=request,
        )
        db.commit()
    except Exception:
        db.rollback()
        raise

    profile_data = build_profile_response(user, db, active_org_id=str(org_uuid) if org_uuid else None)
    _apply_avatar_delivery_security_headers(response, user, profile_data.avatar_url)

    return AuthResponse(
        token=new_access_token,
        access_token=new_access_token,
        refresh_token=new_refresh_token,
        token_type="bearer",
        expires_in=settings.access_token_expire_minutes * 60,
        user=profile_data,
    )


@router.get("/users/me", response_model=dict)
@router.get("/auth/me", response_model=dict)
async def get_current_user_profile(
    current_user: Annotated[User, Depends(get_current_user)],
    request: Request,
    response: Response,
    db: Annotated[Session, Depends(get_db)],
):
    active_org_id = request.headers.get("X-Organization-Id") or request.headers.get("x-organization-id")
    profile_data = build_profile_response(current_user, db, active_org_id=active_org_id)
    _apply_avatar_delivery_security_headers(response, current_user, profile_data.avatar_url)
    return {"success": True, "user": profile_data.model_dump()}


@router.get("/auth/organizations", response_model=dict)
async def get_user_organizations_auth(
    current_user: Annotated[User, Depends(get_current_user)],
    request: Request,
    db: Annotated[Session, Depends(get_db)],
):
    """Returns all organization memberships for the current authenticated user."""
    active_org_id = request.headers.get("X-Organization-Id") or request.headers.get("x-organization-id")
    memberships = (
        db.query(OrganizationMembership)
        .filter(OrganizationMembership.user_id == current_user.id)
        .all()
    )
    results = []
    for m in memberships:
        if m.organization:
            is_active = (str(m.organization.id) == active_org_id) if active_org_id else (len(results) == 0)
            results.append({
                "id": str(m.organization.id),
                "name": m.organization.name,
                "slug": m.organization.slug,
                "role": m.role,
                "job_title": m.job_title,
                "website": m.organization.website,
                "plan": m.organization.plan,
                "is_active": is_active,
            })
    return {"success": True, "data": results}


@router.post("/auth/logout", response_model=dict)
async def logout(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Security(security_scheme)],
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    body: RefreshTokenRequest | None = None,
):
    """Logs out the current session and revokes the active JWT access token and refresh token."""
    if credentials and credentials.credentials:
        token = credentials.credentials.strip()
        try:
            payload = await verify_token_payload_async(token, expected_type=None)
            await revoke_token_async(token, payload)
            user_id = uuid.UUID(payload.get("sub")) if payload.get("sub") else None
            if user_id:
                try:
                    record_audit_log(
                        db=db,
                        action="user_logout",
                        entity_type="user",
                        entity_id=user_id,
                        request=request,
                    )
                    db.commit()
                except Exception:
                    db.rollback()
                    raise
        except HTTPException as exc:
            if exc.status_code == status.HTTP_503_SERVICE_UNAVAILABLE:
                raise
            # Even if verification fails (e.g. malformed or already invalid), ensure token is blacklisted
            await revoke_token_async(token)

    # Also revoke refresh token if provided
    if body and body.refresh_token:
        ref_token = body.refresh_token.strip()
        try:
            ref_payload = await verify_token_payload_async(ref_token, expected_type=None)
            await revoke_token_async(ref_token, ref_payload)
        except HTTPException as exc:
            if exc.status_code == status.HTTP_503_SERVICE_UNAVAILABLE:
                raise
            await revoke_token_async(ref_token)
        except Exception:
            await revoke_token_async(ref_token)

    return {"success": True, "message": "Successfully logged out."}

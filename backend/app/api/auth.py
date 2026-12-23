from datetime import datetime, timedelta, timezone
import hashlib
import re
import secrets
import uuid
from typing import Annotated
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, Security, status
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.core.rate_limit import get_client_ip, rate_limit
from app.core.redis import redis_manager
from app.core.security import (
    create_access_token,
    create_refresh_token,
    get_current_user,
    hash_password,
    is_token_revoked_async,
    parse_device_label,
    revoke_jti_async,
    revoke_token,
    revoke_token_async,
    security_scheme,
    validate_token_session_and_floor,
    verify_password,
    verify_token_payload_async,
)
from app.db.models.auth_security import PasswordResetToken, UserSession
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
from app.services.email.email_service import send_password_reset_email
from app.services.notifications.notification_service import (
    broadcast_notification,
    create_notification,
    notif_to_dict,
)
from app.services.storage.storage_service import resolve_user_avatar_delivery

settings = get_settings()
router = APIRouter(tags=["Authentication"])

# ── Password strength regex (min 8 chars, 1 uppercase, 1 digit, 1 special char)
_PASSWORD_RE = re.compile(r"^(?=.*[A-Z])(?=.*\d)(?=.*[!@#$%^&*()_+\-=\[\]{}|;:,.<>?]).{8,}$")


def validate_password_strength(password: str) -> str:
    """Validates HiringWala password complexity rules across auth flows."""
    if not password or len(password) < 8:
        raise ValueError("Password must be at least 8 characters.")
    if not _PASSWORD_RE.match(password):
        raise ValueError(
            "Password must contain at least one uppercase letter, one digit, and one special character."
        )
    return password


def _hash_reset_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.strip().encode("utf-8")).hexdigest()


def _min_iat_us_for_user(user: User) -> int | None:
    valid_after = getattr(user, "tokens_valid_after", None)
    if valid_after is None:
        return None
    if valid_after.tzinfo is None:
        valid_after = valid_after.replace(tzinfo=timezone.utc)
    return int(valid_after.timestamp() * 1_000_000)


def _lock_user_row(db: Session, user_id: uuid.UUID) -> User | None:
    query = db.query(User).filter(User.id == user_id).populate_existing()
    bind = db.get_bind()
    if bind is not None and bind.dialect.name == "postgresql":
        query = query.with_for_update()
    return query.first()


def _lock_reset_token_by_hash(db: Session, token_hash: str) -> PasswordResetToken | None:
    query = (
        db.query(PasswordResetToken)
        .filter(PasswordResetToken.token_hash == token_hash)
        .populate_existing()
    )
    bind = db.get_bind()
    if bind is not None and bind.dialect.name == "postgresql":
        query = query.with_for_update()
    return query.first()


def _create_user_session_and_tokens(
    db: Session,
    *,
    user: User,
    org_id: uuid.UUID | None,
    request: Request | None,
    now: datetime,
) -> tuple[UserSession, str, str]:
    """Creates a persisted device session record and issues bound access/refresh JWTs."""
    session_id = uuid.uuid4()
    access_jti = str(uuid.uuid4())
    refresh_jti = str(uuid.uuid4())
    min_iat_us = _min_iat_us_for_user(user)

    ip_address = get_client_ip(request)[:100] if request else None
    user_agent = (request.headers.get("User-Agent") or "").strip()[:500] if request else None
    device_label = parse_device_label(user_agent)

    user.last_login_at = now
    user.last_login_ip = ip_address
    user.last_login_user_agent = user_agent

    session_row = UserSession(
        id=session_id,
        user_id=user.id,
        current_access_jti=access_jti,
        current_refresh_jti=refresh_jti,
        ip_address=ip_address,
        user_agent=user_agent,
        device_label=device_label,
        last_active_at=now,
        expires_at=now + timedelta(days=settings.refresh_token_expire_days),
    )
    db.add(session_row)

    access_token = create_access_token(
        user_id=user.id,
        role=user.role,
        email=user.email,
        organization_id=org_id,
        jti=access_jti,
        session_id=session_id,
        min_iat_us=min_iat_us,
    )
    refresh_token = create_refresh_token(
        user_id=user.id,
        role=user.role,
        email=user.email,
        organization_id=org_id,
        jti=refresh_jti,
        session_id=session_id,
        min_iat_us=min_iat_us,
    )
    return session_row, access_token, refresh_token


def _user_matches_portal(user: User, portal: str | None) -> bool:
    if not portal:
        return True
    p = portal.strip().lower()
    role = (user.role or "").lower()
    if p == "candidate":
        return role == "candidate"
    if p == "hr":
        return role in {"hr", "recruiter", "hiring_manager", "admin"}
    return False


class ForgotPasswordRequest(BaseModel):
    email: str
    portal: str = "candidate"

    @field_validator("email")
    @classmethod
    def validate_email_addr(cls, v: str) -> str:
        cleaned = (v or "").strip().lower()
        if "@" not in cleaned or "." not in cleaned.split("@")[-1]:
            raise ValueError("Please enter a valid email address.")
        return cleaned

    @field_validator("portal")
    @classmethod
    def validate_portal(cls, v: str) -> str:
        cleaned = (v or "candidate").strip().lower()
        if cleaned not in {"candidate", "hr"}:
            raise ValueError("Portal must be either 'candidate' or 'hr'.")
        return cleaned


class ResetPasswordRequest(BaseModel):
    token: str = Field(..., min_length=16, max_length=512)
    new_password: str
    confirm_password: str
    portal: str | None = None

    @field_validator("new_password")
    @classmethod
    def check_password_strength(cls, v: str) -> str:
        return validate_password_strength(v)

    @field_validator("portal")
    @classmethod
    def check_portal(cls, v: str | None) -> str | None:
        if v is None:
            return None
        cleaned = v.strip().lower()
        if cleaned not in {"candidate", "hr"}:
            raise ValueError("Portal must be either 'candidate' or 'hr'.")
        return cleaned


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(..., min_length=1)
    new_password: str
    confirm_password: str
    revoke_other_sessions: bool = True

    @field_validator("new_password")
    @classmethod
    def check_new_password(cls, v: str) -> str:
        return validate_password_strength(v)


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
        return validate_password_strength(v)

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
        last_login_at=user.last_login_at.isoformat() if getattr(user, "last_login_at", None) else None,
        password_updated_at=user.password_updated_at.isoformat() if getattr(user, "password_updated_at", None) else None,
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
    now_dt = datetime.now(timezone.utc)

    # Create user, organization/membership/profile, session, and audit log atomically
    try:
        user = User(
            email=req.email,
            full_name=req.name,
            role=normalized_role,
            phone=req.phone,
            password_hash=hash_password(req.password),
            password_updated_at=now_dt,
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

        _, access_token, refresh_token = _create_user_session_and_tokens(
            db,
            user=user,
            org_id=org_id,
            request=request,
            now=now_dt,
        )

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

    now_dt = datetime.now(timezone.utc)
    try:
        _, access_token, refresh_token = _create_user_session_and_tokens(
            db,
            user=user,
            org_id=org_id,
            request=request,
            now=now_dt,
        )
        record_audit_log(
            db=db,
            action="user_login",
            entity_type="user",
            entity_id=user.id,
            organization_id=org_id,
            request=request,
        )
        db.commit()
        db.refresh(user)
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

    session_row = validate_token_session_and_floor(db, user, payload)

    org_id_str = payload.get("org_id")
    org_uuid = None
    if org_id_str:
        try:
            org_uuid = uuid.UUID(org_id_str)
        except (ValueError, TypeError):
            pass

    # Refresh Token Rotation: Revoke previous refresh token
    await revoke_token_async(raw_token, payload)

    new_access_jti = str(uuid.uuid4())
    new_refresh_jti = str(uuid.uuid4())
    min_iat_us = _min_iat_us_for_user(user)
    now_dt = datetime.now(timezone.utc)

    new_access_token = create_access_token(
        user_id=user.id,
        role=user.role,
        email=user.email,
        organization_id=org_uuid,
        jti=new_access_jti,
        session_id=session_row.id if session_row else None,
        min_iat_us=min_iat_us,
    )
    new_refresh_token = create_refresh_token(
        user_id=user.id,
        role=user.role,
        email=user.email,
        organization_id=org_uuid,
        jti=new_refresh_jti,
        session_id=session_row.id if session_row else None,
        min_iat_us=min_iat_us,
    )

    try:
        if session_row is not None:
            session_row.current_access_jti = new_access_jti
            session_row.current_refresh_jti = new_refresh_jti
            session_row.last_active_at = now_dt
            session_row.expires_at = now_dt + timedelta(days=settings.refresh_token_expire_days)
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
    """Logs out the current session and revokes the active JWT access token, refresh token, and server session."""
    now_dt = datetime.now(timezone.utc)
    revoked_sids: set[uuid.UUID] = set()
    actor_user_id: uuid.UUID | None = None

    if credentials and credentials.credentials:
        token = credentials.credentials.strip()
        try:
            payload = await verify_token_payload_async(token, expected_type=None)
            await revoke_token_async(token, payload)
            actor_user_id = uuid.UUID(payload.get("sub")) if payload.get("sub") else None
            if payload.get("sid"):
                try:
                    revoked_sids.add(uuid.UUID(str(payload["sid"])))
                except (ValueError, TypeError):
                    pass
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
            if not actor_user_id and ref_payload.get("sub"):
                actor_user_id = uuid.UUID(ref_payload.get("sub"))
            if ref_payload.get("sid"):
                try:
                    revoked_sids.add(uuid.UUID(str(ref_payload["sid"])))
                except (ValueError, TypeError):
                    pass
        except HTTPException as exc:
            if exc.status_code == status.HTTP_503_SERVICE_UNAVAILABLE:
                raise
            await revoke_token_async(ref_token)
        except Exception:
            await revoke_token_async(ref_token)

    if revoked_sids or actor_user_id:
        try:
            if revoked_sids:
                db.query(UserSession).filter(
                    UserSession.id.in_(list(revoked_sids)),
                    UserSession.revoked_at.is_(None),
                ).update(
                    {"revoked_at": now_dt, "revoked_reason": "logout"},
                    synchronize_session=False,
                )
            if actor_user_id:
                record_audit_log(
                    db=db,
                    action="user_logout",
                    entity_type="user",
                    entity_id=actor_user_id,
                    request=request,
                )
            db.commit()
        except Exception:
            db.rollback()
            raise

    return {"success": True, "message": "Successfully logged out."}


# ── Password Recovery & Reset Endpoints ─────────────────────────────────────
@router.post(
    "/auth/forgot-password",
    response_model=dict,
    dependencies=[Depends(rate_limit(times=5, seconds=60, prefix="auth_forgot_password"))],
)
async def forgot_password(
    req: ForgotPasswordRequest,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
):
    """Issues a cryptographically random, hashed, single-use reset link without account enumeration."""
    neutral_message = (
        "If an account with that email address exists, password reset instructions have been sent."
    )
    user = db.query(User).filter(func.lower(User.email) == req.email).first()
    if not user or not user.is_active or not _user_matches_portal(user, req.portal):
        return {"success": True, "message": neutral_message}

    now_dt = datetime.now(timezone.utc)
    raw_token = secrets.token_urlsafe(32)
    token_hash = _hash_reset_token(raw_token)
    expires_minutes = int(getattr(settings, "password_reset_token_expire_minutes", 30) or 30)
    expires_at = now_dt + timedelta(minutes=expires_minutes)
    client_ip = get_client_ip(request)[:100] if request else None

    try:
        locked_user = _lock_user_row(db, user.id)
        if not locked_user or not locked_user.is_active:
            db.commit()
            return {"success": True, "message": neutral_message}

        # Supersede prior unused tokens for the same user/portal
        db.query(PasswordResetToken).filter(
            PasswordResetToken.user_id == locked_user.id,
            PasswordResetToken.portal == req.portal,
            PasswordResetToken.used_at.is_(None),
            PasswordResetToken.revoked_at.is_(None),
        ).update({"revoked_at": now_dt}, synchronize_session=False)

        reset_row = PasswordResetToken(
            user_id=locked_user.id,
            token_hash=token_hash,
            portal=req.portal,
            expires_at=expires_at,
            requested_ip=client_ip,
        )
        db.add(reset_row)
        db.flush()

        record_audit_log(
            db=db,
            action="password_reset_requested",
            entity_type="user",
            entity_id=locked_user.id,
            details={"portal": req.portal},
            request=request,
        )
        db.commit()
    except Exception:
        db.rollback()
        raise

    frontend_base = (getattr(settings, "frontend_url", None) or "http://localhost:5173").rstrip("/")
    reset_url = f"{frontend_base}/{req.portal}/reset-password?token={raw_token}"
    try:
        send_password_reset_email(
            to_email=locked_user.email,
            full_name=locked_user.full_name,
            reset_url=reset_url,
            portal=req.portal,
            expires_minutes=expires_minutes,
        )
    except Exception:
        # Never leak delivery issues or account presence to unauthenticated callers
        pass

    return {"success": True, "message": neutral_message}


def _get_valid_reset_token_row(
    db: Session,
    raw_token: str,
    portal: str | None = None,
    *,
    lock: bool = False,
) -> PasswordResetToken:
    token_hash = _hash_reset_token(raw_token)
    row = (
        _lock_reset_token_by_hash(db, token_hash)
        if lock
        else db.query(PasswordResetToken)
        .filter(PasswordResetToken.token_hash == token_hash)
        .populate_existing()
        .first()
    )
    if not row:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired password reset link.",
        )
    if row.used_at is not None or row.revoked_at is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This password reset link has already been used or invalidated.",
        )
    expires_at = row.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at <= datetime.now(timezone.utc):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This password reset link has expired. Please request a new reset email.",
        )
    if portal and row.portal != portal:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This password reset link is not valid for the selected portal.",
        )
    return row


@router.get(
    "/auth/reset-password/validate",
    response_model=dict,
    dependencies=[Depends(rate_limit(times=20, seconds=60, prefix="auth_reset_validate"))],
)
def validate_password_reset_token(
    db: Annotated[Session, Depends(get_db)],
    token: str = Query(..., min_length=16, max_length=512),
    portal: str | None = Query(default=None),
):
    """Validates a password reset link before displaying the reset form."""
    norm_portal = portal.strip().lower() if portal else None
    if norm_portal and norm_portal not in {"candidate", "hr"}:
        raise HTTPException(status_code=400, detail="Invalid portal value.")
    row = _get_valid_reset_token_row(db, token, portal=norm_portal, lock=False)
    user = db.query(User).filter(User.id == row.user_id).first()
    if not user or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired password reset link.",
        )
    return {"success": True, "valid": True, "portal": row.portal}


@router.post(
    "/auth/reset-password",
    response_model=dict,
    dependencies=[Depends(rate_limit(times=10, seconds=60, prefix="auth_reset_password"))],
)
async def reset_password(
    req: ResetPasswordRequest,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
):
    """Resets password via single-use cryptographic token and revokes active user sessions."""
    if req.new_password != req.confirm_password:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="New password and confirmation password do not match.",
        )

    now_dt = datetime.now(timezone.utc)
    token_row = _get_valid_reset_token_row(db, req.token, portal=req.portal, lock=True)
    locked_user = _lock_user_row(db, token_row.user_id)
    if not locked_user or not locked_user.is_active or not _user_matches_portal(locked_user, token_row.portal):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired password reset link.",
        )

    # Collect active session JTIs to blacklist immediately after DB commit
    active_sessions = (
        db.query(UserSession)
        .filter(UserSession.user_id == locked_user.id, UserSession.revoked_at.is_(None))
        .populate_existing()
        .all()
    )
    jtis_to_revoke: list[str] = []
    notif_payload = None
    redirect_portal = token_row.portal

    try:
        token_row.used_at = now_dt

        # Invalidate all remaining unrevoked/unused reset tokens for this user
        db.query(PasswordResetToken).filter(
            PasswordResetToken.user_id == locked_user.id,
            PasswordResetToken.id != token_row.id,
            PasswordResetToken.used_at.is_(None),
            PasswordResetToken.revoked_at.is_(None),
        ).update({"revoked_at": now_dt}, synchronize_session=False)

        locked_user.password_hash = hash_password(req.new_password)
        locked_user.password_updated_at = now_dt
        locked_user.tokens_valid_after = now_dt

        for sess in active_sessions:
            sess.revoked_at = now_dt
            sess.revoked_reason = "password_reset"
            if sess.current_access_jti:
                jtis_to_revoke.append(sess.current_access_jti)
            if sess.current_refresh_jti:
                jtis_to_revoke.append(sess.current_refresh_jti)

        sec_notif = create_notification(
            db=db,
            user_id=locked_user.id,
            title="Password Reset Completed",
            message="Your account password was reset and all previous active sessions were signed out.",
            notif_type="account_security",
            link="/hr/settings" if redirect_portal == "hr" else "/candidate/settings",
            broadcast=False,
        )
        if sec_notif is not None:
            notif_payload = notif_to_dict(sec_notif)

        record_audit_log(
            db=db,
            action="password_reset_completed",
            entity_type="user",
            entity_id=locked_user.id,
            details={"portal": redirect_portal, "revoked_sessions": len(active_sessions)},
            request=request,
        )

        db.commit()
    except Exception:
        db.rollback()
        raise

    for jti in jtis_to_revoke:
        try:
            await revoke_jti_async(jti)
        except Exception:
            pass

    if notif_payload is not None:
        broadcast_notification(notif_payload)

    return {
        "success": True,
        "portal": redirect_portal,
        "message": "Your password has been reset successfully. Please sign in with your new password.",
    }


# ── Account Security & Session Management Endpoints ─────────────────────────
def _extract_current_payload_from_request(request: Request) -> dict | None:
    auth_header = request.headers.get("Authorization") or ""
    scheme, _, param = auth_header.strip().partition(" ")
    if scheme.lower() != "bearer" or not param.strip():
        return None
    try:
        from app.core.security import _decode_and_validate_jwt_claims
        return _decode_and_validate_jwt_claims(param.strip(), expected_type="access")
    except HTTPException:
        return None


@router.post(
    "/auth/change-password",
    response_model=dict,
    dependencies=[Depends(rate_limit(times=10, seconds=60, prefix="auth_change_password"))],
)
async def change_password(
    req: ChangePasswordRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    request: Request,
    db: Annotated[Session, Depends(get_db)],
):
    """Changes authenticated user's password after verifying current password."""
    if not current_user.password_hash or not verify_password(req.current_password, current_user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Current password is incorrect.",
        )

    if req.new_password != req.confirm_password:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="New password and confirmation password do not match.",
        )

    if req.current_password == req.new_password:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="New password must be different from your current password.",
        )

    caller_payload = _extract_current_payload_from_request(request) or {}
    current_sid_str = caller_payload.get("sid")
    current_sid_uuid: uuid.UUID | None = None
    if current_sid_str:
        try:
            current_sid_uuid = uuid.UUID(str(current_sid_str))
        except (ValueError, TypeError):
            current_sid_uuid = None

    now_dt = datetime.now(timezone.utc)
    locked_user = _lock_user_row(db, current_user.id)
    if not locked_user or not locked_user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Account unavailable.")

    jtis_to_revoke: list[str] = []
    revoked_count = 0
    notif_payload = None
    settings_link = "/candidate/settings" if (locked_user.role or "").lower() == "candidate" else "/hr/settings"

    try:
        locked_user.password_hash = hash_password(req.new_password)
        locked_user.password_updated_at = now_dt

        if req.revoke_other_sessions:
            other_query = db.query(UserSession).filter(
                UserSession.user_id == locked_user.id,
                UserSession.revoked_at.is_(None),
            )
            if current_sid_uuid is not None:
                other_query = other_query.filter(UserSession.id != current_sid_uuid)
            other_sessions = other_query.populate_existing().all()
            for sess in other_sessions:
                sess.revoked_at = now_dt
                sess.revoked_reason = "password_changed"
                revoked_count += 1
                if sess.current_access_jti:
                    jtis_to_revoke.append(sess.current_access_jti)
                if sess.current_refresh_jti:
                    jtis_to_revoke.append(sess.current_refresh_jti)

            # Invalidate legacy sessionless tokens issued strictly before current token
            iat_us = caller_payload.get("iat_us")
            if iat_us is not None:
                locked_user.tokens_valid_after = datetime.fromtimestamp(int(iat_us) / 1_000_000, tz=timezone.utc)
            else:
                locked_user.tokens_valid_after = now_dt

        sec_notif = create_notification(
            db=db,
            user_id=locked_user.id,
            title="Password Updated",
            message="Your account password was changed successfully.",
            notif_type="account_security",
            link=settings_link,
            broadcast=False,
        )
        if sec_notif is not None:
            notif_payload = notif_to_dict(sec_notif)

        record_audit_log(
            db=db,
            action="password_changed",
            entity_type="user",
            entity_id=locked_user.id,
            details={"revoked_other_sessions": req.revoke_other_sessions, "revoked_count": revoked_count},
            request=request,
        )
        db.commit()
    except Exception:
        db.rollback()
        raise

    for jti in jtis_to_revoke:
        try:
            await revoke_jti_async(jti)
        except Exception:
            pass

    if notif_payload is not None:
        broadcast_notification(notif_payload)

    return {
        "success": True,
        "message": "Password changed successfully.",
        "revoked_other_sessions_count": revoked_count,
        "password_updated_at": now_dt.isoformat(),
    }


@router.get("/auth/sessions", response_model=dict)
async def list_user_sessions(
    current_user: Annotated[User, Depends(get_current_user)],
    request: Request,
    db: Annotated[Session, Depends(get_db)],
):
    """Lists active tracked sessions and last login metadata for the authenticated user."""
    caller_payload = _extract_current_payload_from_request(request) or {}
    current_sid = str(caller_payload.get("sid") or "")
    now_dt = datetime.now(timezone.utc)

    rows = (
        db.query(UserSession)
        .filter(
            UserSession.user_id == current_user.id,
            UserSession.revoked_at.is_(None),
        )
        .order_by(UserSession.last_active_at.desc(), UserSession.created_at.desc())
        .all()
    )

    client = redis_manager.get_client()
    sessions_out = []
    for sess in rows:
        exp_dt = sess.expires_at
        if exp_dt is not None:
            if exp_dt.tzinfo is None:
                exp_dt = exp_dt.replace(tzinfo=timezone.utc)
            if exp_dt < now_dt:
                continue

        last_active_iso = sess.last_active_at.isoformat() if sess.last_active_at else (sess.created_at.isoformat() if sess.created_at else None)
        if client is not None:
            try:
                cached_ts = await client.get(f"auth:session:last_active:{sess.id}")
                if cached_ts:
                    last_active_iso = cached_ts
            except Exception:
                pass

        sessions_out.append({
            "id": str(sess.id),
            "device_label": sess.device_label or parse_device_label(sess.user_agent),
            "ip_address": sess.ip_address or "Unknown",
            "created_at": sess.created_at.isoformat() if sess.created_at else None,
            "last_active_at": last_active_iso,
            "expires_at": exp_dt.isoformat() if exp_dt else None,
            "is_current": bool(current_sid and str(sess.id) == current_sid),
        })

    return {
        "success": True,
        "data": {
            "current_session_id": current_sid or None,
            "last_login_at": current_user.last_login_at.isoformat() if current_user.last_login_at else None,
            "last_login_ip": current_user.last_login_ip,
            "last_login_device": parse_device_label(current_user.last_login_user_agent) if current_user.last_login_user_agent else None,
            "password_updated_at": current_user.password_updated_at.isoformat() if current_user.password_updated_at else None,
            "sessions": sessions_out,
        },
    }


@router.delete("/auth/sessions/{session_id}", response_model=dict)
async def revoke_user_session(
    session_id: str,
    current_user: Annotated[User, Depends(get_current_user)],
    request: Request,
    db: Annotated[Session, Depends(get_db)],
):
    """Revokes a specific session belonging to the authenticated user."""
    try:
        s_uuid = uuid.UUID(session_id)
    except (ValueError, TypeError):
        raise HTTPException(status_code=400, detail="Invalid session ID format.")

    sess = (
        db.query(UserSession)
        .filter(UserSession.id == s_uuid, UserSession.user_id == current_user.id)
        .populate_existing()
        .first()
    )
    if not sess:
        raise HTTPException(status_code=404, detail="Session not found.")

    caller_payload = _extract_current_payload_from_request(request) or {}
    current_sid = str(caller_payload.get("sid") or "")
    revoked_current = bool(current_sid and str(s_uuid) == current_sid)
    now_dt = datetime.now(timezone.utc)
    jtis = [j for j in (sess.current_access_jti, sess.current_refresh_jti) if j]

    if sess.revoked_at is None:
        try:
            sess.revoked_at = now_dt
            sess.revoked_reason = "user_revoked"
            record_audit_log(
                db=db,
                action="session_revoked",
                entity_type="user_session",
                entity_id=sess.id,
                user_id=current_user.id,
                details={"revoked_current": revoked_current},
                request=request,
            )
            db.commit()
        except Exception:
            db.rollback()
            raise

    for jti in jtis:
        await revoke_jti_async(jti)

    return {
        "success": True,
        "revoked_current": revoked_current,
        "message": "Session revoked successfully.",
    }


@router.post("/auth/sessions/revoke-others", response_model=dict)
async def revoke_all_other_sessions(
    current_user: Annotated[User, Depends(get_current_user)],
    request: Request,
    db: Annotated[Session, Depends(get_db)],
):
    """Signs out all active sessions for the current user except the active caller session."""
    caller_payload = _extract_current_payload_from_request(request) or {}
    current_sid_str = caller_payload.get("sid")
    current_sid_uuid: uuid.UUID | None = None
    if current_sid_str:
        try:
            current_sid_uuid = uuid.UUID(str(current_sid_str))
        except (ValueError, TypeError):
            current_sid_uuid = None

    now_dt = datetime.now(timezone.utc)
    query = db.query(UserSession).filter(
        UserSession.user_id == current_user.id,
        UserSession.revoked_at.is_(None),
    )
    if current_sid_uuid is not None:
        query = query.filter(UserSession.id != current_sid_uuid)

    other_sessions = query.populate_existing().all()
    jtis_to_revoke: list[str] = []

    try:
        locked_user = _lock_user_row(db, current_user.id)
        for sess in other_sessions:
            sess.revoked_at = now_dt
            sess.revoked_reason = "revoke_other_sessions"
            if sess.current_access_jti:
                jtis_to_revoke.append(sess.current_access_jti)
            if sess.current_refresh_jti:
                jtis_to_revoke.append(sess.current_refresh_jti)

        # Invalidate any legacy sessionless tokens older than caller token
        if locked_user is not None:
            iat_us = caller_payload.get("iat_us")
            if iat_us is not None:
                locked_user.tokens_valid_after = datetime.fromtimestamp(int(iat_us) / 1_000_000, tz=timezone.utc)
            elif current_sid_uuid is None:
                locked_user.tokens_valid_after = now_dt

        record_audit_log(
            db=db,
            action="other_sessions_revoked",
            entity_type="user",
            entity_id=current_user.id,
            details={"revoked_count": len(other_sessions)},
            request=request,
        )
        db.commit()
    except Exception:
        db.rollback()
        raise

    for jti in jtis_to_revoke:
        await revoke_jti_async(jti)

    return {
        "success": True,
        "revoked_count": len(other_sessions),
        "message": f"Signed out from {len(other_sessions)} other session(s).",
    }

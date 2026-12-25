from datetime import timedelta
import hashlib
from typing import Any, Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import get_settings
from app.core.rate_limit import rate_limit
from app.core.rbac import (
    AuthContext,
    get_current_auth,
    get_onboarding_auth,
    require_any_permission,
    resolve_user_rbac,
)
from app.core.security import (
    generate_csrf_token,
    generate_opaque_token,
    generate_totp_secret,
    get_totp_provisioning_uri,
    hash_password,
    hash_token,
    needs_rehash,
    session_expiry,
    utc_now,
    verify_password,
    verify_totp_code,
)
from app.db.session import get_db, get_redis
from app.models.identity import (
    Department,
    EmployeeInvitation,
    EmployeeProfile,
    Role,
    User,
    UserDevice,
    UserRole,
    UserSession,
)
from app.models.messaging import Channel, ChannelMember, ConversationMember
from app.schemas.identity import (
    AuthMeResponse,
    EmployeeProfileOut,
    ForgotPasswordRequest,
    InvitationCreateRequest,
    LoginRequest,
    MfaVerifyRequest,
    OnboardingRequest,
    RegisterRequest,
    ResetPasswordRequest,
    VerifyEmailRequest,
)
from app.services.audit import record_audit_log

router = APIRouter(prefix="/api/auth", tags=["Authentication & Onboarding"])


def _set_auth_cookies(response: Response, raw_session_token: str, csrf_token: str) -> None:
    settings = get_settings()
    max_age = settings.session_ttl_hours * 3600
    response.set_cookie(
        key=settings.session_cookie_name,
        value=raw_session_token,
        max_age=max_age,
        httponly=True,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
        path="/",
    )
    response.set_cookie(
        key=settings.csrf_cookie_name,
        value=csrf_token,
        max_age=max_age,
        httponly=False,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
        path="/",
    )


def _clear_auth_cookies(response: Response) -> None:
    settings = get_settings()
    response.delete_cookie(settings.session_cookie_name, path="/")
    response.delete_cookie(settings.csrf_cookie_name, path="/")


async def serialize_employee_profile(
    db: AsyncSession,
    user: User,
    viewer_id: Optional[uuid.UUID] = None,
    is_admin_viewer: bool = False,
) -> Optional[EmployeeProfileOut]:
    if user.profile is None:
        return None
    prof = user.profile
    dept_name = prof.department.name if prof.department else None
    team_name = prof.team.name if prof.team else None
    manager_name: Optional[str] = None
    if prof.manager_id:
        mgr_prof = (
            await db.execute(
                select(EmployeeProfile).where(EmployeeProfile.user_id == prof.manager_id)
            )
        ).scalar_one_or_none()
        if mgr_prof:
            manager_name = mgr_prof.full_name

    roles, _, _ = await resolve_user_rbac(db, user.id)
    show_phone = (
        viewer_id == user.id
        or is_admin_viewer
        or bool((user.privacy_settings or {}).get("show_contact_number", False))
    )

    is_online = False
    try:
        redis = get_redis()
        if (user.privacy_settings or {}).get("show_online_status", True) or viewer_id == user.id:
            online_val = await redis.sismember("presence:online_users", str(user.id))
            is_online = bool(online_val)
    except Exception:
        is_online = False

    return EmployeeProfileOut(
        id=prof.id,
        user_id=user.id,
        email=user.email,
        user_status=user.status,
        employee_code=prof.employee_code,
        full_name=prof.full_name,
        department_id=prof.department_id,
        department_name=dept_name,
        team_id=prof.team_id,
        team_name=team_name,
        manager_id=prof.manager_id,
        manager_name=manager_name,
        designation=prof.designation,
        contact_number=prof.contact_number if show_phone else None,
        avatar_url=prof.avatar_url,
        bio=prof.bio,
        status_text=prof.status_text,
        availability_status=prof.availability_status,
        is_online=is_online,
        joining_date=prof.joining_date,
        location_office=prof.location_office,
        roles=sorted(roles),
    )


async def auto_join_default_channels(db: AsyncSession, user_id: uuid.UUID) -> None:
    public_channels = (
        await db.execute(
            select(Channel).where(
                Channel.is_private.is_(False), Channel.deleted_at.is_(None)
            )
        )
    ).scalars().all()
    for ch in public_channels:
        exists_ch = (
            await db.execute(
                select(ChannelMember).where(
                    ChannelMember.channel_id == ch.id,
                    ChannelMember.user_id == user_id,
                )
            )
        ).scalar_one_or_none()
        if not exists_ch:
            db.add(
                ChannelMember(
                    channel_id=ch.id,
                    user_id=user_id,
                    channel_role="subscriber",
                )
            )
        exists_conv = (
            await db.execute(
                select(ConversationMember).where(
                    ConversationMember.conversation_id == ch.conversation_id,
                    ConversationMember.user_id == user_id,
                )
            )
        ).scalar_one_or_none()
        if not exists_conv:
            db.add(
                ConversationMember(
                    conversation_id=ch.conversation_id,
                    user_id=user_id,
                )
            )


@router.post(
    "/invitations",
    status_code=status.HTTP_201_CREATED,
)
async def create_employee_invitation(
    payload: InvitationCreateRequest,
    request: Request,
    ctx: AuthContext = Depends(require_any_permission("employees:create", "platform:manage")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    settings = get_settings()
    email_lower = payload.email.lower().strip()
    domain = email_lower.split("@")[-1]
    if domain not in settings.allowed_email_domains:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invitations must use an authorized company domain ({', '.join(settings.allowed_email_domains)}).",
        )

    existing_user = (
        await db.execute(select(User).where(User.email == email_lower))
    ).scalar_one_or_none()
    if existing_user:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An employee account with this email already exists.",
        )

    role_obj = (
        await db.execute(select(Role).where(Role.slug == payload.role_slug))
    ).scalar_one_or_none()
    if role_obj is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unknown role '{payload.role_slug}'.",
        )
    if payload.role_slug == "super_admin" and "super_admin" not in ctx.roles:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only Super Admins can invite another Super Admin.",
        )

    raw_token = generate_opaque_token(24)
    invitation = EmployeeInvitation(
        email=email_lower,
        employee_code=payload.employee_code.strip().upper(),
        full_name=payload.full_name,
        department_id=payload.department_id,
        designation=payload.designation,
        role_slug=payload.role_slug,
        token_hash=hash_token(raw_token),
        invited_by_id=ctx.user.id,
        expires_at=utc_now() + timedelta(days=payload.expires_in_days),
    )
    db.add(invitation)
    await record_audit_log(
        db,
        actor_id=ctx.user.id,
        action="auth.invitation_created",
        target_type="employee_invitation",
        target_id=str(invitation.id),
        metadata={"email": email_lower, "role": payload.role_slug},
        request=request,
    )
    await db.commit()
    return {
        "id": str(invitation.id),
        "email": invitation.email,
        "employee_code": invitation.employee_code,
        "role_slug": invitation.role_slug,
        "expires_at": invitation.expires_at.isoformat(),
        "invite_token": raw_token,
        "invite_url": f"{settings.frontend_origin}/register?invite={raw_token}",
    }


@router.get("/invitations/{token}")
async def inspect_invitation(
    token: str,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    inv = (
        await db.execute(
            select(EmployeeInvitation).where(
                EmployeeInvitation.token_hash == hash_token(token),
                EmployeeInvitation.accepted_at.is_(None),
                EmployeeInvitation.revoked_at.is_(None),
                EmployeeInvitation.expires_at > utc_now(),
            )
        )
    ).scalar_one_or_none()
    if inv is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Invitation token is invalid or expired.",
        )
    return {
        "email": inv.email,
        "employee_code": inv.employee_code,
        "full_name": inv.full_name,
        "department_id": str(inv.department_id) if inv.department_id else None,
        "designation": inv.designation,
        "role_slug": inv.role_slug,
    }


@router.post(
    "/register",
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(rate_limit("auth_register", max_requests=10, window_seconds=60))],
)
async def register_employee(
    payload: RegisterRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    settings = get_settings()
    email_lower = payload.email.lower().strip()
    domain = email_lower.split("@")[-1]
    if domain not in settings.allowed_email_domains:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Registration is restricted to authorized {settings.organization_name} company email domains.",
        )

    existing_email = (
        await db.execute(select(User).where(User.email == email_lower))
    ).scalar_one_or_none()
    if existing_email:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this company email already exists.",
        )

    emp_code = payload.employee_code.strip().upper()
    existing_code = (
        await db.execute(
            select(EmployeeProfile).where(EmployeeProfile.employee_code == emp_code)
        )
    ).scalar_one_or_none()
    if existing_code:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Employee ID is already registered.",
        )

    invitation: Optional[EmployeeInvitation] = None
    initial_status = "pending_approval"
    assigned_role_slug = "employee"
    email_verified = False

    if payload.invite_token:
        invitation = (
            await db.execute(
                select(EmployeeInvitation).where(
                    EmployeeInvitation.token_hash == hash_token(payload.invite_token),
                    EmployeeInvitation.accepted_at.is_(None),
                    EmployeeInvitation.revoked_at.is_(None),
                    EmployeeInvitation.expires_at > utc_now(),
                )
            )
        ).scalar_one_or_none()
        if invitation is None or invitation.email.lower() != email_lower:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid or mismatched employee invitation token.",
            )
        initial_status = "active"
        assigned_role_slug = invitation.role_slug
        email_verified = True
        invitation.accepted_at = utc_now()

    raw_verify_token = generate_opaque_token(24)
    user = User(
        email=email_lower,
        password_hash=hash_password(payload.password),
        status=initial_status,
        email_verified=email_verified,
        email_verification_token_hash=None if email_verified else hash_token(raw_verify_token),
        onboarding_completed=True,
    )
    db.add(user)
    await db.flush()

    dept_id = payload.department_id or (invitation.department_id if invitation else None)
    profile = EmployeeProfile(
        user_id=user.id,
        employee_code=emp_code,
        full_name=payload.full_name.strip(),
        department_id=dept_id,
        designation=payload.designation.strip(),
        manager_id=payload.manager_id,
        contact_number=payload.contact_number,
        joining_date=payload.joining_date,
        avatar_url=payload.avatar_url,
    )
    db.add(profile)

    role_obj = (
        await db.execute(select(Role).where(Role.slug == assigned_role_slug))
    ).scalar_one_or_none()
    if role_obj:
        db.add(UserRole(user_id=user.id, role_id=role_obj.id))

    if initial_status == "active":
        await auto_join_default_channels(db, user.id)

    await record_audit_log(
        db,
        actor_id=user.id,
        action="auth.registered",
        target_type="user",
        target_id=str(user.id),
        metadata={"status": initial_status, "invited": invitation is not None},
        request=request,
    )

    result: dict[str, Any] = {
        "user_id": str(user.id),
        "email": user.email,
        "status": user.status,
        "requires_admin_approval": initial_status == "pending_approval",
    }
    if settings.app_env in ("development", "test") and not email_verified:
        result["verification_token_dev"] = raw_verify_token

    if initial_status == "active":
        raw_session = generate_opaque_token(32)
        sess_hash = hash_token(raw_session)
        now = utc_now()
        ua = request.headers.get("User-Agent", "Web Browser")[:512]
        device = UserDevice(
            user_id=user.id,
            device_name="Web Browser",
            device_fingerprint=hashlib.sha256(ua.encode()).hexdigest()[:32],
            user_agent=ua,
            ip_address=request.client.host if request.client else None,
            last_seen_at=now,
        )
        db.add(device)
        await db.flush()
        sess = UserSession(
            user_id=user.id,
            device_id=device.id,
            token_hash=sess_hash,
            ip_address=request.client.host if request.client else None,
            user_agent=ua,
            expires_at=session_expiry(),
            last_active_at=now,
        )
        db.add(sess)
        csrf_token = generate_csrf_token(sess_hash)
        _set_auth_cookies(response, raw_session, csrf_token)
        result["csrf_token"] = csrf_token

    await db.commit()
    return result


@router.post(
    "/login",
    dependencies=[Depends(rate_limit("auth_login", max_requests=15, window_seconds=60))],
)
async def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    email_lower = payload.email.lower().strip()
    stmt = (
        select(User)
        .where(User.email == email_lower, User.deleted_at.is_(None))
        .options(
            selectinload(User.profile).selectinload(EmployeeProfile.department),
            selectinload(User.profile).selectinload(EmployeeProfile.team),
        )
    )
    user = (await db.execute(stmt)).scalar_one_or_none()
    if user is None or not verify_password(payload.password, user.password_hash):
        await record_audit_log(
            db,
            actor_id=user.id if user else None,
            action="auth.login_failed",
            target_type="user",
            target_id=str(user.id) if user else email_lower,
            severity="warning",
            metadata={"email": email_lower},
            request=request,
        )
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid company email or password.",
        )

    if user.status == "deactivated":
        await record_audit_log(
            db,
            actor_id=user.id,
            action="auth.login_blocked_deactivated",
            target_type="user",
            target_id=str(user.id),
            severity="warning",
            request=request,
        )
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This employee account has been deactivated.",
        )

    if user.status == "suspended":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This employee account is currently suspended.",
        )

    if user.status == "pending_approval":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your account is pending approval by an administrator.",
        )

    if user.mfa_enabled and user.mfa_secret:
        if not payload.mfa_code:
            return {
                "mfa_required": True,
                "message": "Enter your 6-digit authenticator code to continue.",
            }
        if not verify_totp_code(user.mfa_secret, payload.mfa_code):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid multi-factor authentication code.",
            )

    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(payload.password)

    now = utc_now()
    user.last_login_at = now
    ua = request.headers.get("User-Agent", "Web Browser")[:512]
    ip_addr = (
        request.headers.get("X-Forwarded-For", "").split(",")[0].strip()
        or (request.client.host if request.client else None)
    )
    fp = payload.device_fingerprint or hashlib.sha256(
        f"{ua}:{ip_addr}".encode("utf-8")
    ).hexdigest()[:32]

    device = (
        await db.execute(
            select(UserDevice).where(
                UserDevice.user_id == user.id,
                UserDevice.device_fingerprint == fp,
                UserDevice.revoked_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if device is None:
        device = UserDevice(
            user_id=user.id,
            device_name=payload.device_name or "Web Browser",
            device_fingerprint=fp,
            user_agent=ua,
            ip_address=ip_addr,
            last_seen_at=now,
        )
        db.add(device)
        await db.flush()
    else:
        device.last_seen_at = now
        device.ip_address = ip_addr

    raw_session = generate_opaque_token(32)
    sess_hash = hash_token(raw_session)
    user_session = UserSession(
        user_id=user.id,
        device_id=device.id,
        token_hash=sess_hash,
        ip_address=ip_addr,
        user_agent=ua,
        expires_at=session_expiry(),
        last_active_at=now,
    )
    db.add(user_session)

    await record_audit_log(
        db,
        actor_id=user.id,
        action="auth.login_succeeded",
        target_type="user_session",
        target_id=str(user_session.id),
        request=request,
    )
    await db.commit()

    csrf_token = generate_csrf_token(sess_hash)
    _set_auth_cookies(response, raw_session, csrf_token)

    roles, perms, _ = await resolve_user_rbac(db, user.id)
    prof_out = await serialize_employee_profile(db, user, viewer_id=user.id)
    return {
        "mfa_required": False,
        "csrf_token": csrf_token,
        "user": AuthMeResponse(
            id=user.id,
            email=user.email,
            status=user.status,
            email_verified=user.email_verified,
            mfa_enabled=user.mfa_enabled,
            onboarding_completed=user.onboarding_completed,
            dnd_enabled=user.dnd_enabled,
            dnd_until=user.dnd_until,
            roles=sorted(roles),
            permissions=sorted(perms),
            csrf_token=csrf_token,
            profile=prof_out,
            privacy_settings=user.privacy_settings or {},
            notification_preferences=user.notification_preferences or {},
        ).model_dump(mode="json"),
    }


@router.post("/logout")
async def logout(
    request: Request,
    response: Response,
    ctx: AuthContext = Depends(get_onboarding_auth),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    ctx.session.revoked_at = utc_now()
    await record_audit_log(
        db,
        actor_id=ctx.user.id,
        action="auth.logout",
        target_type="user_session",
        target_id=str(ctx.session.id),
        request=request,
    )
    await db.commit()
    _clear_auth_cookies(response)
    return {"status": "logged_out"}


@router.get("/me", response_model=AuthMeResponse)
async def get_me(
    response: Response,
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> AuthMeResponse:
    settings = get_settings()
    csrf_token = generate_csrf_token(ctx.session.token_hash)
    response.set_cookie(
        key=settings.csrf_cookie_name,
        value=csrf_token,
        max_age=settings.session_ttl_hours * 3600,
        httponly=False,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )
    prof_out = await serialize_employee_profile(db, ctx.user, viewer_id=ctx.user.id)
    return AuthMeResponse(
        id=ctx.user.id,
        email=ctx.user.email,
        status=ctx.user.status,
        email_verified=ctx.user.email_verified,
        mfa_enabled=ctx.user.mfa_enabled,
        onboarding_completed=ctx.user.onboarding_completed,
        dnd_enabled=ctx.user.dnd_enabled,
        dnd_until=ctx.user.dnd_until,
        roles=sorted(ctx.roles),
        permissions=sorted(ctx.permissions),
        csrf_token=csrf_token,
        profile=prof_out,
        privacy_settings=ctx.user.privacy_settings or {},
        notification_preferences=ctx.user.notification_preferences or {},
    )


@router.post("/onboarding")
async def complete_onboarding(
    payload: OnboardingRequest,
    request: Request,
    ctx: AuthContext = Depends(get_onboarding_auth),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    emp_code = payload.employee_code.strip().upper()
    clash = (
        await db.execute(
            select(EmployeeProfile).where(
                EmployeeProfile.employee_code == emp_code,
                EmployeeProfile.user_id != ctx.user.id,
            )
        )
    ).scalar_one_or_none()
    if clash:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Employee ID is already assigned to another employee.",
        )

    if payload.department_id:
        dept = await db.get(Department, payload.department_id)
        if not dept:
            raise HTTPException(status_code=404, detail="Department not found.")

    prof = ctx.user.profile
    if prof is None:
        prof = EmployeeProfile(
            user_id=ctx.user.id,
            employee_code=emp_code,
            full_name=payload.full_name.strip(),
            department_id=payload.department_id,
            designation=payload.designation.strip(),
            manager_id=payload.manager_id,
            contact_number=payload.contact_number,
            joining_date=payload.joining_date,
            avatar_url=payload.avatar_url,
            location_office=payload.location_office,
        )
        db.add(prof)
    else:
        prof.employee_code = emp_code
        prof.full_name = payload.full_name.strip()
        prof.department_id = payload.department_id
        prof.designation = payload.designation.strip()
        prof.manager_id = payload.manager_id
        prof.contact_number = payload.contact_number
        prof.joining_date = payload.joining_date
        if payload.avatar_url is not None:
            prof.avatar_url = payload.avatar_url
        if payload.location_office is not None:
            prof.location_office = payload.location_office

    ctx.user.onboarding_completed = True
    await record_audit_log(
        db,
        actor_id=ctx.user.id,
        action="auth.onboarding_completed",
        target_type="user",
        target_id=str(ctx.user.id),
        request=request,
    )
    await db.commit()
    await db.refresh(ctx.user)
    return {"status": "completed", "onboarding_completed": True}


@router.post("/verify-email")
async def verify_email(
    payload: VerifyEmailRequest,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    token_digest = hash_token(payload.token)
    user = (
        await db.execute(
            select(User).where(User.email_verification_token_hash == token_digest)
        )
    ).scalar_one_or_none()
    if user is None:
        raise HTTPException(status_code=400, detail="Invalid verification token.")
    user.email_verified = True
    user.email_verification_token_hash = None
    await db.commit()
    return {"status": "verified", "email": user.email}


@router.post(
    "/forgot-password",
    dependencies=[Depends(rate_limit("auth_forgot", max_requests=8, window_seconds=60))],
)
async def forgot_password(
    payload: ForgotPasswordRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    settings = get_settings()
    email_lower = payload.email.lower().strip()
    user = (
        await db.execute(
            select(User).where(User.email == email_lower, User.deleted_at.is_(None))
        )
    ).scalar_one_or_none()

    res: dict[str, Any] = {
        "message": "If an active company account matches this email, password reset instructions have been issued."
    }
    if user and user.status == "active":
        raw_reset = generate_opaque_token(24)
        user.password_reset_token_hash = hash_token(raw_reset)
        user.password_reset_expires_at = utc_now() + timedelta(hours=1)
        await record_audit_log(
            db,
            actor_id=user.id,
            action="auth.password_reset_requested",
            target_type="user",
            target_id=str(user.id),
            request=request,
        )
        await db.commit()
        if settings.app_env in ("development", "test"):
            res["reset_token_dev"] = raw_reset
    return res


@router.post("/reset-password")
async def reset_password(
    payload: ResetPasswordRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    digest = hash_token(payload.token)
    now = utc_now()
    user = (
        await db.execute(
            select(User).where(
                User.password_reset_token_hash == digest,
                User.password_reset_expires_at > now,
            )
        )
    ).scalar_one_or_none()
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Password reset token is invalid or expired.",
        )

    user.password_hash = hash_password(payload.new_password)
    user.password_reset_token_hash = None
    user.password_reset_expires_at = None

    # Revoke all active sessions on password reset
    await db.execute(
        update(UserSession)
        .where(UserSession.user_id == user.id, UserSession.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    await record_audit_log(
        db,
        actor_id=user.id,
        action="auth.password_reset_completed",
        target_type="user",
        target_id=str(user.id),
        request=request,
    )
    await db.commit()
    return {"status": "password_reset"}


@router.post("/mfa/setup")
async def setup_mfa(
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    secret = generate_totp_secret()
    ctx.user.mfa_secret = secret
    await db.commit()
    uri = get_totp_provisioning_uri(ctx.user.email, secret)
    return {"secret": secret, "otpauth_uri": uri}


@router.post("/mfa/enable")
async def enable_mfa(
    payload: MfaVerifyRequest,
    request: Request,
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    if not ctx.user.mfa_secret or not verify_totp_code(ctx.user.mfa_secret, payload.code):
        raise HTTPException(status_code=400, detail="Invalid authenticator code.")
    ctx.user.mfa_enabled = True
    await record_audit_log(
        db,
        actor_id=ctx.user.id,
        action="auth.mfa_enabled",
        target_type="user",
        target_id=str(ctx.user.id),
        request=request,
    )
    await db.commit()
    return {"mfa_enabled": True}


@router.post("/mfa/disable")
async def disable_mfa(
    payload: MfaVerifyRequest,
    request: Request,
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    if ctx.user.mfa_secret and not verify_totp_code(ctx.user.mfa_secret, payload.code):
        raise HTTPException(status_code=400, detail="Invalid authenticator code.")
    ctx.user.mfa_enabled = False
    ctx.user.mfa_secret = None
    await record_audit_log(
        db,
        actor_id=ctx.user.id,
        action="auth.mfa_disabled",
        target_type="user",
        target_id=str(ctx.user.id),
        severity="warning",
        request=request,
    )
    await db.commit()
    return {"mfa_enabled": False}


@router.get("/sessions")
async def list_sessions(
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    rows = (
        await db.execute(
            select(UserSession)
            .where(
                UserSession.user_id == ctx.user.id,
                UserSession.revoked_at.is_(None),
                UserSession.expires_at > utc_now(),
            )
            .order_by(UserSession.last_active_at.desc())
        )
    ).scalars().all()
    return [
        {
            "id": str(s.id),
            "device_id": str(s.device_id) if s.device_id else None,
            "ip_address": s.ip_address,
            "user_agent": s.user_agent,
            "last_active_at": s.last_active_at.isoformat(),
            "expires_at": s.expires_at.isoformat(),
            "is_current": s.id == ctx.session.id,
        }
        for s in rows
    ]


@router.delete("/sessions/{session_id}")
async def revoke_session(
    session_id: uuid.UUID,
    request: Request,
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    target = await db.get(UserSession, session_id)
    if target is None or target.user_id != ctx.user.id:
        raise HTTPException(status_code=404, detail="Session not found.")
    target.revoked_at = utc_now()
    await record_audit_log(
        db,
        actor_id=ctx.user.id,
        action="auth.session_revoked",
        target_type="user_session",
        target_id=str(session_id),
        request=request,
    )
    await db.commit()
    return {"status": "revoked"}


@router.post("/sessions/revoke-others")
async def revoke_other_sessions(
    request: Request,
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    now = utc_now()
    await db.execute(
        update(UserSession)
        .where(
            UserSession.user_id == ctx.user.id,
            UserSession.id != ctx.session.id,
            UserSession.revoked_at.is_(None),
        )
        .values(revoked_at=now)
    )
    await record_audit_log(
        db,
        actor_id=ctx.user.id,
        action="auth.other_sessions_revoked",
        target_type="user",
        target_id=str(ctx.user.id),
        request=request,
    )
    await db.commit()
    return {"status": "revoked_others"}


@router.get("/devices")
async def list_devices(
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    rows = (
        await db.execute(
            select(UserDevice)
            .where(
                UserDevice.user_id == ctx.user.id,
                UserDevice.revoked_at.is_(None),
            )
            .order_by(UserDevice.last_seen_at.desc())
        )
    ).scalars().all()
    return [
        {
            "id": str(d.id),
            "device_name": d.device_name,
            "user_agent": d.user_agent,
            "ip_address": d.ip_address,
            "last_seen_at": d.last_seen_at.isoformat(),
            "is_current": d.id == ctx.session.device_id,
            "has_push_subscription": d.push_subscription is not None,
        }
        for d in rows
    ]


@router.delete("/devices/{device_id}")
async def logout_device(
    device_id: uuid.UUID,
    request: Request,
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    device = await db.get(UserDevice, device_id)
    if device is None or device.user_id != ctx.user.id:
        raise HTTPException(status_code=404, detail="Device not found.")
    now = utc_now()
    device.revoked_at = now
    await db.execute(
        update(UserSession)
        .where(
            UserSession.device_id == device_id,
            UserSession.revoked_at.is_(None),
        )
        .values(revoked_at=now)
    )
    await record_audit_log(
        db,
        actor_id=ctx.user.id,
        action="auth.device_logged_out",
        target_type="user_device",
        target_id=str(device_id),
        request=request,
    )
    await db.commit()
    return {"status": "device_revoked"}


@router.get("/ws-ticket")
async def issue_websocket_ticket(
    ctx: AuthContext = Depends(get_current_auth),
) -> dict[str, str]:
    settings = get_settings()
    ticket = generate_opaque_token(24)
    redis = get_redis()
    await redis.set(f"ws:ticket:{ticket}", ctx.session.token_hash, ex=60)
    return {
        "ws_url": settings.resolved_public_ws_url,
        "ticket": ticket,
    }

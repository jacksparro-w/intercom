from dataclasses import dataclass
from typing import Callable, Optional
import uuid

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import get_settings
from app.core.security import hash_token, utc_now, verify_csrf_token
from app.db.session import get_db
from app.models.identity import (
    EmployeeProfile,
    Permission,
    Role,
    RolePermission,
    User,
    UserDevice,
    UserRole,
    UserSession,
)

# Canonical permission catalog
PERMISSIONS_CATALOG: list[tuple[str, str, str]] = [
    # Platform & Security (Super Admin)
    ("platform:manage", "platform", "Full platform configuration and analytics"),
    ("security:manage", "security", "Configure security settings, sessions, and retention"),
    ("audit:read", "security", "View security and compliance audit logs"),
    ("roles:manage", "rbac", "Assign roles and configure role permissions"),
    # Employee & HR
    ("employees:create", "employees", "Invite, approve, and create employee accounts"),
    ("employees:update", "employees", "Edit employee profiles and organizational assignments"),
    ("employees:deactivate", "employees", "Suspend or deactivate employee accounts"),
    ("hr:announcements", "channels", "Publish HR announcements and onboarding policies"),
    # Organization & Departments
    ("departments:manage", "departments", "Create and manage departments and teams"),
    ("department:moderate", "departments", "Manage department members, groups, and announcements"),
    # Announcements & Channels
    ("channels:company_announce", "channels", "Create and publish in company-wide announcement channels"),
    ("channels:create_public", "channels", "Create public channels"),
    ("channels:create_private", "channels", "Create private channels"),
    ("channels:moderate", "channels", "Moderate channel posts and reported messages"),
    # Groups & Projects
    ("groups:create", "groups", "Create project and discussion groups"),
    ("groups:pin", "groups", "Pin important messages in managed groups"),
    # Communication & Collaboration (All active employees by default)
    ("messages:send", "messaging", "Send and receive direct and group messages"),
    ("calls:participate", "calls", "Start and join audio and video calls"),
    ("meetings:schedule", "meetings", "Schedule and host meetings"),
    ("meetings:join", "meetings", "Join scheduled and instant meetings"),
    ("meetings:record", "meetings", "Record meetings with participant notice"),
    ("files:upload", "files", "Upload and share files and media"),
    ("stories:publish", "stories", "Publish colleague stories"),
    ("stories:company_update", "stories", "Publish official company update stories"),
    ("polls:create", "polls", "Create polls in groups and channels"),
    ("polls:vote", "polls", "Vote in active polls"),
    ("pocket:use", "pocket", "Use personal private Pocket storage"),
    ("location:share", "location", "Share opt-in current or live location"),
]

ROLE_DEFAULT_PERMISSIONS: dict[str, list[str]] = {
    "super_admin": [code for code, _, _ in PERMISSIONS_CATALOG],
    "hr_admin": [
        "employees:create",
        "employees:update",
        "hr:announcements",
        "channels:create_public",
        "channels:create_private",
        "stories:company_update",
        "groups:create",
        "groups:pin",
        "messages:send",
        "calls:participate",
        "meetings:schedule",
        "meetings:join",
        "meetings:record",
        "files:upload",
        "stories:publish",
        "polls:create",
        "polls:vote",
        "pocket:use",
        "location:share",
    ],
    "department_admin": [
        "department:moderate",
        "channels:create_public",
        "channels:create_private",
        "channels:moderate",
        "groups:create",
        "groups:pin",
        "messages:send",
        "calls:participate",
        "meetings:schedule",
        "meetings:join",
        "meetings:record",
        "files:upload",
        "stories:publish",
        "polls:create",
        "polls:vote",
        "pocket:use",
        "location:share",
    ],
    "team_leader": [
        "channels:create_public",
        "groups:create",
        "groups:pin",
        "messages:send",
        "calls:participate",
        "meetings:schedule",
        "meetings:join",
        "meetings:record",
        "files:upload",
        "stories:publish",
        "polls:create",
        "polls:vote",
        "pocket:use",
        "location:share",
    ],
    "employee": [
        "messages:send",
        "groups:create",
        "calls:participate",
        "meetings:schedule",
        "meetings:join",
        "files:upload",
        "stories:publish",
        "polls:create",
        "polls:vote",
        "pocket:use",
        "location:share",
    ],
}

SAFE_HTTP_METHODS = {"GET", "HEAD", "OPTIONS", "TRACE"}


@dataclass
class AuthContext:
    user: User
    session: UserSession
    roles: set[str]
    permissions: set[str]
    managed_department_ids: set[uuid.UUID]

    def has_permission(self, code: str) -> bool:
        return "super_admin" in self.roles or code in self.permissions

    def has_any_permission(self, *codes: str) -> bool:
        if "super_admin" in self.roles:
            return True
        return any(code in self.permissions for code in codes)

    def has_any_role(self, *slugs: str) -> bool:
        return any(slug in self.roles for slug in slugs)


async def resolve_user_rbac(
    db: AsyncSession, user_id: uuid.UUID
) -> tuple[set[str], set[str], set[uuid.UUID]]:
    stmt = (
        select(UserRole)
        .where(UserRole.user_id == user_id)
        .options(
            selectinload(UserRole.role)
            .selectinload(Role.role_permissions)
            .selectinload(RolePermission.permission)
        )
    )
    rows = (await db.execute(stmt)).scalars().all()
    role_slugs: set[str] = set()
    perm_codes: set[str] = set()
    dept_scopes: set[uuid.UUID] = set()
    for ur in rows:
        if ur.role:
            role_slugs.add(ur.role.slug)
            for rp in ur.role.role_permissions:
                if rp.permission:
                    perm_codes.add(rp.permission.code)
        if ur.scope_department_id:
            dept_scopes.add(ur.scope_department_id)
    return role_slugs, perm_codes, dept_scopes


async def authenticate_raw_session_token(
    db: AsyncSession,
    raw_token: Optional[str],
    allow_unboarded: bool = False,
    prehashed: bool = False,
) -> AuthContext:
    if not raw_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
        )

    token_digest = raw_token if prehashed else hash_token(raw_token)
    now = utc_now()

    stmt = (
        select(UserSession)
        .where(
            UserSession.token_hash == token_digest,
            UserSession.revoked_at.is_(None),
            UserSession.expires_at > now,
        )
    )
    user_session = (await db.execute(stmt)).scalar_one_or_none()
    if user_session is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired session.",
        )

    if user_session.device_id:
        device = await db.get(UserDevice, user_session.device_id)
        if device is not None and device.revoked_at is not None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="This device has been signed out.",
            )

    user_stmt = (
        select(User)
        .where(User.id == user_session.user_id, User.deleted_at.is_(None))
        .options(
            selectinload(User.profile).selectinload(EmployeeProfile.department),
            selectinload(User.profile).selectinload(EmployeeProfile.team),
        )
    )
    user = (await db.execute(user_stmt)).scalar_one_or_none()
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Account not found.",
        )

    if user.status == "deactivated":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This employee account has been deactivated.",
        )
    if user.status == "suspended":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This employee account is suspended.",
        )
    if user.status == "pending_approval" and not allow_unboarded:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your account is awaiting administrator approval.",
        )

    roles, permissions, dept_scopes = await resolve_user_rbac(db, user.id)
    if user.profile and user.profile.department_id and "department_admin" in roles:
        dept_scopes.add(user.profile.department_id)

    return AuthContext(
        user=user,
        session=user_session,
        roles=roles,
        permissions=permissions,
        managed_department_ids=dept_scopes,
    )


async def get_current_auth(
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> AuthContext:
    settings = get_settings()
    raw_token = request.cookies.get(settings.session_cookie_name)
    used_cookie = raw_token is not None

    if not raw_token:
        auth_header = request.headers.get("Authorization", "")
        if auth_header.startswith("Bearer "):
            raw_token = auth_header.removeprefix("Bearer ").strip()

    ctx = await authenticate_raw_session_token(db, raw_token, allow_unboarded=False)

    # Enforce double-submit HMAC CSRF token on state-changing cookie-authenticated requests
    if used_cookie and request.method.upper() not in SAFE_HTTP_METHODS:
        csrf_header = request.headers.get("X-CSRF-Token")
        if not verify_csrf_token(csrf_header, ctx.session.token_hash):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="CSRF token missing or invalid.",
            )

    return ctx


async def get_onboarding_auth(
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> AuthContext:
    settings = get_settings()
    raw_token = request.cookies.get(settings.session_cookie_name)
    used_cookie = raw_token is not None
    if not raw_token:
        auth_header = request.headers.get("Authorization", "")
        if auth_header.startswith("Bearer "):
            raw_token = auth_header.removeprefix("Bearer ").strip()

    ctx = await authenticate_raw_session_token(db, raw_token, allow_unboarded=True)
    if used_cookie and request.method.upper() not in SAFE_HTTP_METHODS:
        csrf_header = request.headers.get("X-CSRF-Token")
        if not verify_csrf_token(csrf_header, ctx.session.token_hash):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="CSRF token missing or invalid.",
            )
    return ctx


def require_permissions(*required_codes: str) -> Callable[..., AuthContext]:
    async def dependency(ctx: AuthContext = Depends(get_current_auth)) -> AuthContext:
        if "super_admin" in ctx.roles:
            return ctx
        missing = [c for c in required_codes if c not in ctx.permissions]
        if missing:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Insufficient permissions. Required: {', '.join(missing)}",
            )
        return ctx

    return dependency


def require_any_permission(*codes: str) -> Callable[..., AuthContext]:
    async def dependency(ctx: AuthContext = Depends(get_current_auth)) -> AuthContext:
        if ctx.has_any_permission(*codes):
            return ctx
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Requires at least one permission of: {', '.join(codes)}",
        )

    return dependency

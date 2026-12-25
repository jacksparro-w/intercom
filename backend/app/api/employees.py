from typing import Any, Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.auth import auto_join_default_channels, serialize_employee_profile
from app.core.rbac import (
    AuthContext,
    get_current_auth,
    require_any_permission,
)
from app.core.security import utc_now
from app.db.session import get_db
from app.models.identity import (
    EmployeeProfile,
    Role,
    User,
    UserRole,
    UserSession,
)
from app.schemas.identity import EmployeeAdminUpdateRequest, EmployeeProfileOut
from app.services.audit import record_audit_log

router = APIRouter(prefix="/api/employees", tags=["Employee Directory & Management"])


@router.get("")
async def list_employees(
    q: Optional[str] = Query(default=None, max_length=120),
    department_id: Optional[uuid.UUID] = Query(default=None),
    designation: Optional[str] = Query(default=None, max_length=140),
    availability: Optional[str] = Query(default=None, max_length=32),
    include_inactive: bool = Query(default=False),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    is_admin = ctx.has_any_permission("employees:update", "employees:create", "platform:manage")
    stmt = (
        select(User)
        .join(EmployeeProfile, EmployeeProfile.user_id == User.id)
        .where(User.deleted_at.is_(None))
        .options(
            selectinload(User.profile).selectinload(EmployeeProfile.department),
            selectinload(User.profile).selectinload(EmployeeProfile.team),
        )
    )

    if not (include_inactive and is_admin):
        stmt = stmt.where(User.status == "active")

    if q:
        pattern = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                EmployeeProfile.full_name.ilike(pattern),
                EmployeeProfile.employee_code.ilike(pattern),
                EmployeeProfile.designation.ilike(pattern),
                User.email.ilike(pattern),
            )
        )
    if department_id:
        stmt = stmt.where(EmployeeProfile.department_id == department_id)
    if designation:
        stmt = stmt.where(EmployeeProfile.designation.ilike(f"%{designation.strip()}%"))
    if availability:
        stmt = stmt.where(EmployeeProfile.availability_status == availability)

    count_stmt = select(func.count()).select_from(stmt.subquery())
    total = (await db.execute(count_stmt)).scalar_one()

    rows = (
        await db.execute(
            stmt.order_by(EmployeeProfile.full_name.asc()).limit(limit).offset(offset)
        )
    ).scalars().all()

    items: list[dict[str, Any]] = []
    for u in rows:
        prof_out = await serialize_employee_profile(
            db, u, viewer_id=ctx.user.id, is_admin_viewer=is_admin
        )
        if prof_out:
            items.append(prof_out.model_dump(mode="json"))

    return {"items": items, "total": total, "limit": limit, "offset": offset}


@router.get("/hierarchy")
async def get_org_hierarchy(
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    users = (
        await db.execute(
            select(User)
            .join(EmployeeProfile, EmployeeProfile.user_id == User.id)
            .where(User.status == "active", User.deleted_at.is_(None))
            .options(
                selectinload(User.profile).selectinload(EmployeeProfile.department),
                selectinload(User.profile).selectinload(EmployeeProfile.team),
            )
            .order_by(EmployeeProfile.full_name.asc())
        )
    ).scalars().all()

    nodes: dict[str, dict[str, Any]] = {}
    for u in users:
        p = u.profile
        if not p:
            continue
        nodes[str(u.id)] = {
            "user_id": str(u.id),
            "full_name": p.full_name,
            "employee_code": p.employee_code,
            "designation": p.designation,
            "department_name": p.department.name if p.department else "Unassigned",
            "avatar_url": p.avatar_url,
            "availability_status": p.availability_status,
            "manager_id": str(p.manager_id) if p.manager_id else None,
            "direct_reports": [],
        }

    roots: list[dict[str, Any]] = []
    for node in nodes.values():
        mgr_id = node["manager_id"]
        if mgr_id and mgr_id in nodes and mgr_id != node["user_id"]:
            nodes[mgr_id]["direct_reports"].append(node)
        else:
            roots.append(node)
    return roots


@router.get("/{user_id}", response_model=EmployeeProfileOut)
async def get_employee_profile(
    user_id: uuid.UUID,
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> EmployeeProfileOut:
    is_admin = ctx.has_any_permission("employees:update", "platform:manage")
    user = (
        await db.execute(
            select(User)
            .where(User.id == user_id, User.deleted_at.is_(None))
            .options(
                selectinload(User.profile).selectinload(EmployeeProfile.department),
                selectinload(User.profile).selectinload(EmployeeProfile.team),
            )
        )
    ).scalar_one_or_none()
    if user is None or user.profile is None:
        raise HTTPException(status_code=404, detail="Employee not found.")
    if user.status != "active" and not is_admin:
        raise HTTPException(status_code=404, detail="Employee not found.")

    prof_out = await serialize_employee_profile(
        db, user, viewer_id=ctx.user.id, is_admin_viewer=is_admin
    )
    assert prof_out is not None
    return prof_out


@router.post("/{user_id}/approve")
async def approve_employee_account(
    user_id: uuid.UUID,
    request: Request,
    role_slug: str = Query(default="employee"),
    department_id: Optional[uuid.UUID] = Query(default=None),
    ctx: AuthContext = Depends(
        require_any_permission("employees:create", "employees:update", "platform:manage")
    ),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    if role_slug == "super_admin" and "super_admin" not in ctx.roles:
        raise HTTPException(
            status_code=403, detail="Only Super Admins can grant the Super Admin role."
        )

    user = (
        await db.execute(
            select(User)
            .where(User.id == user_id, User.deleted_at.is_(None))
            .options(selectinload(User.profile))
        )
    ).scalar_one_or_none()
    if user is None:
        raise HTTPException(status_code=404, detail="Employee account not found.")

    user.status = "active"
    user.suspended_at = None
    if department_id and user.profile:
        user.profile.department_id = department_id

    role_obj = (
        await db.execute(select(Role).where(Role.slug == role_slug))
    ).scalar_one_or_none()
    if role_obj is None:
        raise HTTPException(status_code=400, detail=f"Unknown role '{role_slug}'.")

    await db.execute(delete(UserRole).where(UserRole.user_id == user.id))
    db.add(
        UserRole(
            user_id=user.id,
            role_id=role_obj.id,
            assigned_by_id=ctx.user.id,
        )
    )
    await auto_join_default_channels(db, user.id)

    await record_audit_log(
        db,
        actor_id=ctx.user.id,
        action="employee.approved",
        target_type="user",
        target_id=str(user.id),
        metadata={"role": role_slug},
        request=request,
    )
    await db.commit()
    return {"status": "active", "user_id": str(user.id), "role": role_slug}


@router.patch("/{user_id}")
async def admin_update_employee(
    user_id: uuid.UUID,
    payload: EmployeeAdminUpdateRequest,
    request: Request,
    ctx: AuthContext = Depends(
        require_any_permission(
            "employees:update", "employees:deactivate", "roles:manage", "platform:manage"
        )
    ),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    user = (
        await db.execute(
            select(User)
            .where(User.id == user_id, User.deleted_at.is_(None))
            .options(
                selectinload(User.profile).selectinload(EmployeeProfile.department),
                selectinload(User.profile).selectinload(EmployeeProfile.team),
            )
        )
    ).scalar_one_or_none()
    if user is None or user.profile is None:
        raise HTTPException(status_code=404, detail="Employee not found.")

    if payload.full_name is not None:
        user.profile.full_name = payload.full_name.strip()
    if payload.designation is not None:
        user.profile.designation = payload.designation.strip()
    if payload.department_id is not None:
        user.profile.department_id = payload.department_id
    if payload.team_id is not None:
        user.profile.team_id = payload.team_id
    if payload.manager_id is not None:
        if payload.manager_id == user.id:
            raise HTTPException(status_code=400, detail="Employee cannot report to self.")
        user.profile.manager_id = payload.manager_id

    if payload.status is not None:
        if payload.status not in {"active", "suspended", "deactivated"}:
            raise HTTPException(status_code=400, detail="Invalid account status.")
        if payload.status in {"suspended", "deactivated"}:
            if not ctx.has_any_permission("employees:deactivate", "platform:manage"):
                raise HTTPException(
                    status_code=403,
                    detail="Permission 'employees:deactivate' required to deactivate or suspend accounts.",
                )
            if user.id == ctx.user.id:
                raise HTTPException(
                    status_code=400,
                    detail="You cannot deactivate your own active administrator account.",
                )
            now = utc_now()
            user.suspended_at = now
            # Immediately revoke all sessions while preserving messages, files, and audit logs
            await db.execute(
                update(UserSession)
                .where(UserSession.user_id == user.id, UserSession.revoked_at.is_(None))
                .values(revoked_at=now)
            )
        else:
            user.suspended_at = None
        user.status = payload.status

    if payload.role_slugs is not None:
        if not ctx.has_any_permission("roles:manage", "platform:manage"):
            raise HTTPException(
                status_code=403, detail="Permission 'roles:manage' required to change roles."
            )
        if "super_admin" in payload.role_slugs and "super_admin" not in ctx.roles:
            raise HTTPException(
                status_code=403, detail="Only Super Admins can assign Super Admin."
            )
        roles = (
            await db.execute(select(Role).where(Role.slug.in_(payload.role_slugs)))
        ).scalars().all()
        if not roles:
            raise HTTPException(status_code=400, detail="At least one valid role required.")
        await db.execute(delete(UserRole).where(UserRole.user_id == user.id))
        for r in roles:
            db.add(UserRole(user_id=user.id, role_id=r.id, assigned_by_id=ctx.user.id))

    await record_audit_log(
        db,
        actor_id=ctx.user.id,
        action="employee.admin_updated",
        target_type="user",
        target_id=str(user.id),
        metadata=payload.model_dump(mode="json", exclude_none=True),
        request=request,
    )
    await db.commit()
    prof_out = await serialize_employee_profile(
        db, user, viewer_id=ctx.user.id, is_admin_viewer=True
    )
    return {"status": "updated", "employee": prof_out.model_dump(mode="json") if prof_out else None}

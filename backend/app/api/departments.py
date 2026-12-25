from typing import Any
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.rbac import (
    AuthContext,
    get_current_auth,
    require_any_permission,
    require_permissions,
)
from app.core.security import utc_now
from app.db.session import get_db
from app.models.identity import (
    Department,
    EmployeeProfile,
    Permission,
    Role,
    RolePermission,
    Team,
)
from app.schemas.identity import (
    DepartmentCreate,
    DepartmentOut,
    DepartmentUpdate,
    PermissionOut,
    RoleOut,
    RolePermissionsUpdateRequest,
    TeamCreate,
    TeamOut,
)
from app.services.audit import record_audit_log

router = APIRouter(prefix="/api/departments", tags=["Departments, Teams & RBAC"])


@router.get("", response_model=list[DepartmentOut])
async def list_departments(
    db: AsyncSession = Depends(get_db),
) -> list[DepartmentOut]:
    depts = (
        await db.execute(
            select(Department)
            .where(Department.deleted_at.is_(None))
            .order_by(Department.name.asc())
        )
    ).scalars().all()

    counts_rows = (
        await db.execute(
            select(EmployeeProfile.department_id, func.count(EmployeeProfile.id))
            .group_by(EmployeeProfile.department_id)
        )
    ).all()
    counts = {row[0]: int(row[1]) for row in counts_rows if row[0] is not None}

    mgr_ids = [d.manager_id for d in depts if d.manager_id]
    mgr_names: dict[uuid.UUID, str] = {}
    if mgr_ids:
        mgr_rows = (
            await db.execute(
                select(EmployeeProfile).where(EmployeeProfile.user_id.in_(mgr_ids))
            )
        ).scalars().all()
        mgr_names = {m.user_id: m.full_name for m in mgr_rows}

    return [
        DepartmentOut(
            id=d.id,
            name=d.name,
            code=d.code,
            description=d.description,
            manager_id=d.manager_id,
            manager_name=mgr_names.get(d.manager_id) if d.manager_id else None,
            employee_count=counts.get(d.id, 0),
        )
        for d in depts
    ]


@router.post("", response_model=DepartmentOut, status_code=status.HTTP_201_CREATED)
async def create_department(
    payload: DepartmentCreate,
    request: Request,
    ctx: AuthContext = Depends(
        require_any_permission("departments:manage", "platform:manage")
    ),
    db: AsyncSession = Depends(get_db),
) -> DepartmentOut:
    clash = (
        await db.execute(
            select(Department).where(
                (Department.name == payload.name.strip())
                | (Department.code == payload.code.strip().upper())
            )
        )
    ).scalar_one_or_none()
    if clash:
        raise HTTPException(
            status_code=409, detail="Department name or code already exists."
        )

    dept = Department(
        name=payload.name.strip(),
        code=payload.code.strip().upper(),
        description=payload.description,
        manager_id=payload.manager_id,
    )
    db.add(dept)
    await db.flush()
    await record_audit_log(
        db,
        actor_id=ctx.user.id,
        action="department.created",
        target_type="department",
        target_id=str(dept.id),
        metadata={"name": dept.name, "code": dept.code},
        request=request,
    )
    await db.commit()
    return DepartmentOut(
        id=dept.id,
        name=dept.name,
        code=dept.code,
        description=dept.description,
        manager_id=dept.manager_id,
        employee_count=0,
    )


@router.patch("/{dept_id}", response_model=DepartmentOut)
async def update_department(
    dept_id: uuid.UUID,
    payload: DepartmentUpdate,
    request: Request,
    ctx: AuthContext = Depends(
        require_any_permission("departments:manage", "platform:manage")
    ),
    db: AsyncSession = Depends(get_db),
) -> DepartmentOut:
    dept = await db.get(Department, dept_id)
    if dept is None or dept.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Department not found.")

    if payload.name is not None:
        dept.name = payload.name.strip()
    if payload.description is not None:
        dept.description = payload.description
    if payload.manager_id is not None:
        dept.manager_id = payload.manager_id

    await record_audit_log(
        db,
        actor_id=ctx.user.id,
        action="department.updated",
        target_type="department",
        target_id=str(dept.id),
        request=request,
    )
    await db.commit()
    return DepartmentOut(
        id=dept.id,
        name=dept.name,
        code=dept.code,
        description=dept.description,
        manager_id=dept.manager_id,
    )


@router.delete("/{dept_id}")
async def delete_department(
    dept_id: uuid.UUID,
    request: Request,
    ctx: AuthContext = Depends(
        require_any_permission("departments:manage", "platform:manage")
    ),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    dept = await db.get(Department, dept_id)
    if dept is None or dept.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Department not found.")
    dept.deleted_at = utc_now()
    await record_audit_log(
        db,
        actor_id=ctx.user.id,
        action="department.deleted",
        target_type="department",
        target_id=str(dept.id),
        severity="warning",
        request=request,
    )
    await db.commit()
    return {"status": "deleted"}


@router.get("/{dept_id}/teams", response_model=list[TeamOut])
async def list_department_teams(
    dept_id: uuid.UUID,
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> list[TeamOut]:
    rows = (
        await db.execute(
            select(Team)
            .where(Team.department_id == dept_id, Team.deleted_at.is_(None))
            .order_by(Team.name.asc())
        )
    ).scalars().all()
    return [TeamOut.model_validate(t) for t in rows]


@router.post("/teams", response_model=TeamOut, status_code=status.HTTP_201_CREATED)
async def create_team(
    payload: TeamCreate,
    request: Request,
    ctx: AuthContext = Depends(
        require_any_permission("departments:manage", "department:moderate", "platform:manage")
    ),
    db: AsyncSession = Depends(get_db),
) -> TeamOut:
    dept = await db.get(Department, payload.department_id)
    if dept is None or dept.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Department not found.")

    team = Team(
        department_id=payload.department_id,
        name=payload.name.strip(),
        description=payload.description,
        leader_id=payload.leader_id,
    )
    db.add(team)
    await db.flush()
    await record_audit_log(
        db,
        actor_id=ctx.user.id,
        action="team.created",
        target_type="team",
        target_id=str(team.id),
        metadata={"name": team.name, "department_id": str(dept.id)},
        request=request,
    )
    await db.commit()
    return TeamOut.model_validate(team)


@router.get("/roles", response_model=list[RoleOut])
async def list_roles_and_permissions(
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> list[RoleOut]:
    roles = (
        await db.execute(
            select(Role)
            .options(
                selectinload(Role.role_permissions).selectinload(
                    RolePermission.permission
                )
            )
            .order_by(Role.name.asc())
        )
    ).scalars().all()
    return [
        RoleOut(
            id=r.id,
            slug=r.slug,
            name=r.name,
            description=r.description,
            is_system=r.is_system,
            permissions=sorted(
                rp.permission.code for rp in r.role_permissions if rp.permission
            ),
        )
        for r in roles
    ]


@router.get("/permissions", response_model=list[PermissionOut])
async def list_all_permissions(
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> list[PermissionOut]:
    perms = (
        await db.execute(
            select(Permission).order_by(Permission.module.asc(), Permission.code.asc())
        )
    ).scalars().all()
    return [PermissionOut.model_validate(p) for p in perms]


@router.put("/roles/{role_slug}/permissions", response_model=RoleOut)
async def configure_role_permissions(
    role_slug: str,
    payload: RolePermissionsUpdateRequest,
    request: Request,
    ctx: AuthContext = Depends(require_permissions("roles:manage")),
    db: AsyncSession = Depends(get_db),
) -> RoleOut:
    role_obj = (
        await db.execute(select(Role).where(Role.slug == role_slug))
    ).scalar_one_or_none()
    if role_obj is None:
        raise HTTPException(status_code=404, detail="Role not found.")
    if role_slug == "super_admin":
        raise HTTPException(
            status_code=400,
            detail="Super Admin retains all platform permissions by policy.",
        )

    perms = (
        await db.execute(
            select(Permission).where(Permission.code.in_(payload.permission_codes))
        )
    ).scalars().all()

    await db.execute(delete(RolePermission).where(RolePermission.role_id == role_obj.id))
    for p in perms:
        db.add(RolePermission(role_id=role_obj.id, permission_id=p.id))

    await record_audit_log(
        db,
        actor_id=ctx.user.id,
        action="rbac.role_permissions_updated",
        target_type="role",
        target_id=role_slug,
        metadata={"permissions": sorted(p.code for p in perms)},
        request=request,
    )
    await db.commit()
    return RoleOut(
        id=role_obj.id,
        slug=role_obj.slug,
        name=role_obj.name,
        description=role_obj.description,
        is_system=role_obj.is_system,
        permissions=sorted(p.code for p in perms),
    )

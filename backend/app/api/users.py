from typing import Any
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.auth import serialize_employee_profile
from app.core.rbac import AuthContext, get_current_auth, resolve_user_rbac
from app.db.session import get_db
from app.models.identity import EmployeeProfile, User, UserBlock
from app.schemas.identity import (
    EmployeeProfileOut,
    NotificationPrefsUpdateRequest,
    PrivacyUpdateRequest,
    ProfileUpdateRequest,
)
from app.services.audit import record_audit_log

router = APIRouter(prefix="/api/users", tags=["User Profile & Preferences"])

VALID_AVAILABILITY = {"available", "busy", "in_meeting", "away", "offline"}


@router.patch("/me/profile", response_model=EmployeeProfileOut)
async def update_my_profile(
    payload: ProfileUpdateRequest,
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> EmployeeProfileOut:
    prof = ctx.user.profile
    if prof is None:
        raise HTTPException(status_code=404, detail="Employee profile not initialized.")

    if payload.full_name is not None:
        prof.full_name = payload.full_name.strip()
    if payload.designation is not None:
        prof.designation = payload.designation.strip()
    if payload.contact_number is not None:
        prof.contact_number = payload.contact_number.strip()
    if payload.bio is not None:
        prof.bio = payload.bio.strip()
    if payload.status_text is not None:
        prof.status_text = payload.status_text.strip()
    if payload.availability_status is not None:
        if payload.availability_status not in VALID_AVAILABILITY:
            raise HTTPException(status_code=400, detail="Invalid availability status.")
        prof.availability_status = payload.availability_status
    if payload.avatar_url is not None:
        prof.avatar_url = payload.avatar_url
    if payload.location_office is not None:
        prof.location_office = payload.location_office.strip()

    await db.commit()
    out = await serialize_employee_profile(db, ctx.user, viewer_id=ctx.user.id)
    assert out is not None
    return out


@router.patch("/me/privacy")
async def update_my_privacy(
    payload: PrivacyUpdateRequest,
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    current = dict(ctx.user.privacy_settings or {})
    updates = payload.model_dump(exclude_none=True)
    if "story_visibility" in updates and updates["story_visibility"] not in {
        "all_employees",
        "department_only",
        "custom",
    }:
        raise HTTPException(status_code=400, detail="Invalid story_visibility setting.")
    current.update(updates)
    ctx.user.privacy_settings = current
    await db.commit()
    return {"privacy_settings": current}


@router.patch("/me/notifications")
async def update_my_notification_preferences(
    payload: NotificationPrefsUpdateRequest,
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    current = dict(ctx.user.notification_preferences or {})
    data = payload.model_dump(exclude_none=True)
    if "dnd_enabled" in data:
        ctx.user.dnd_enabled = bool(data.pop("dnd_enabled"))
    if "dnd_until" in data:
        ctx.user.dnd_until = data.pop("dnd_until")
    current.update(data)
    ctx.user.notification_preferences = current
    await db.commit()
    return {
        "dnd_enabled": ctx.user.dnd_enabled,
        "dnd_until": ctx.user.dnd_until.isoformat() if ctx.user.dnd_until else None,
        "notification_preferences": current,
    }


@router.get("/me/blocks")
async def list_blocked_users(
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    rows = (
        await db.execute(
            select(UserBlock, EmployeeProfile)
            .outerjoin(
                EmployeeProfile, EmployeeProfile.user_id == UserBlock.blocked_id
            )
            .where(UserBlock.blocker_id == ctx.user.id)
        )
    ).all()
    return [
        {
            "blocked_user_id": str(block.blocked_id),
            "full_name": prof.full_name if prof else "Employee",
            "designation": prof.designation if prof else "",
            "reason": block.reason,
            "created_at": block.created_at.isoformat(),
        }
        for block, prof in rows
    ]


@router.post("/me/blocks/{target_user_id}", status_code=status.HTTP_201_CREATED)
async def block_user(
    target_user_id: uuid.UUID,
    request: Request,
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    if target_user_id == ctx.user.id:
        raise HTTPException(status_code=400, detail="You cannot block yourself.")

    target = await db.get(User, target_user_id)
    if target is None:
        raise HTTPException(status_code=404, detail="Employee not found.")

    target_roles, _, _ = await resolve_user_rbac(db, target_user_id)
    if target_roles & {"super_admin", "hr_admin"}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Company policy prohibits blocking Super Admin or HR Admin accounts.",
        )

    existing = (
        await db.execute(
            select(UserBlock).where(
                UserBlock.blocker_id == ctx.user.id,
                UserBlock.blocked_id == target_user_id,
            )
        )
    ).scalar_one_or_none()
    if not existing:
        db.add(UserBlock(blocker_id=ctx.user.id, blocked_id=target_user_id))
        await record_audit_log(
            db,
            actor_id=ctx.user.id,
            action="user.blocked_colleague",
            target_type="user",
            target_id=str(target_user_id),
            request=request,
        )
        await db.commit()
    return {"status": "blocked"}


@router.delete("/me/blocks/{target_user_id}")
async def unblock_user(
    target_user_id: uuid.UUID,
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    await db.execute(
        delete(UserBlock).where(
            UserBlock.blocker_id == ctx.user.id,
            UserBlock.blocked_id == target_user_id,
        )
    )
    await db.commit()
    return {"status": "unblocked"}

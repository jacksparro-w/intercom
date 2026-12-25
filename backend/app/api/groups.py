from typing import Any, Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.files import serialize_file_record
from app.core.rbac import AuthContext, get_current_auth, require_permissions
from app.core.security import utc_now
from app.db.session import get_db
from app.models.collaboration import FileRecord
from app.models.identity import EmployeeProfile, User
from app.models.messaging import Conversation, ConversationMember, Group, GroupMember
from app.services.audit import record_audit_log
from app.services.notification_service import dispatch_notification
from app.ws.manager import ws_manager

router = APIRouter(prefix="/api/groups", tags=["Group Messaging"])


class CreateGroupRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=140)
    description: Optional[str] = Field(default=None, max_length=600)
    avatar_url: Optional[str] = Field(default=None, max_length=512)
    department_id: Optional[uuid.UUID] = None
    member_ids: list[uuid.UUID] = Field(default_factory=list)
    permission_policy: Optional[dict[str, str]] = None


class UpdateGroupRequest(BaseModel):
    name: Optional[str] = Field(default=None, min_length=2, max_length=140)
    description: Optional[str] = Field(default=None, max_length=600)
    avatar_url: Optional[str] = Field(default=None, max_length=512)
    permission_policy: Optional[dict[str, str]] = None


class AddGroupMembersRequest(BaseModel):
    user_ids: list[uuid.UUID]
    member_role: str = Field(default="member")  # member | admin


class UpdateMemberRoleRequest(BaseModel):
    member_role: str  # admin | member


class TransferOwnershipRequest(BaseModel):
    new_owner_id: uuid.UUID


async def _serialize_group(
    db: AsyncSession, grp: Group, viewer_id: uuid.UUID
) -> dict[str, Any]:
    gms = (
        await db.execute(
            select(GroupMember).where(GroupMember.group_id == grp.id)
        )
    ).scalars().all()
    uids = [gm.user_id for gm in gms]
    profs = (
        await db.execute(
            select(EmployeeProfile).where(EmployeeProfile.user_id.in_(uids))
        )
    ).scalars().all()
    prof_map = {p.user_id: p for p in profs}
    online_set = set(await ws_manager.get_online_user_ids())

    my_role = "member"
    members_out: list[dict[str, Any]] = []
    for gm in gms:
        if gm.user_id == viewer_id:
            my_role = gm.member_role
        p = prof_map.get(gm.user_id)
        members_out.append(
            {
                "user_id": str(gm.user_id),
                "full_name": p.full_name if p else "Employee",
                "designation": p.designation if p else "",
                "avatar_url": p.avatar_url if p else None,
                "member_role": gm.member_role,
                "is_online": str(gm.user_id) in online_set,
            }
        )

    return {
        "id": str(grp.id),
        "conversation_id": str(grp.conversation_id),
        "owner_id": str(grp.owner_id),
        "department_id": str(grp.department_id) if grp.department_id else None,
        "name": grp.name,
        "description": grp.description,
        "avatar_url": grp.avatar_url,
        "permission_policy": grp.permission_policy or {},
        "my_role": my_role,
        "members": sorted(
            members_out,
            key=lambda x: (
                0 if x["member_role"] == "owner" else (1 if x["member_role"] == "admin" else 2),
                x["full_name"],
            ),
        ),
    }


@router.get("")
async def list_my_groups(
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    rows = (
        await db.execute(
            select(Group)
            .join(GroupMember, GroupMember.group_id == Group.id)
            .where(
                GroupMember.user_id == ctx.user.id,
                Group.deleted_at.is_(None),
            )
            .order_by(Group.name.asc())
        )
    ).scalars().all()
    return [await _serialize_group(db, g, ctx.user.id) for g in rows]


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_group(
    payload: CreateGroupRequest,
    request: Request,
    ctx: AuthContext = Depends(require_permissions("groups:create")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    now = utc_now()
    creator_name = (
        ctx.user.profile.full_name if ctx.user.profile else ctx.user.email
    )
    conv = Conversation(
        type="group",
        created_by_id=ctx.user.id,
        last_message_at=now,
        last_message_preview=f"{creator_name} created group '{payload.name.strip()}'",
    )
    db.add(conv)
    await db.flush()

    default_policy = {
        "who_can_send_messages": "all_members",
        "who_can_add_members": "admins_only",
        "who_can_edit_details": "admins_only",
        "who_can_pin_messages": "admins_only",
        "who_can_create_polls": "all_members",
        "who_can_invite_members": "all_members",
    }
    if payload.permission_policy:
        default_policy.update(payload.permission_policy)

    grp = Group(
        conversation_id=conv.id,
        owner_id=ctx.user.id,
        department_id=payload.department_id,
        name=payload.name.strip(),
        description=payload.description,
        avatar_url=payload.avatar_url,
        permission_policy=default_policy,
    )
    db.add(grp)
    await db.flush()

    unique_member_ids = {ctx.user.id} | set(payload.member_ids)
    valid_users = (
        await db.execute(
            select(User.id).where(
                User.id.in_(unique_member_ids),
                User.status == "active",
                User.deleted_at.is_(None),
            )
        )
    ).scalars().all()

    for uid in valid_users:
        db.add(
            GroupMember(
                group_id=grp.id,
                user_id=uid,
                member_role="owner" if uid == ctx.user.id else "member",
                added_by_id=ctx.user.id,
            )
        )
        db.add(ConversationMember(conversation_id=conv.id, user_id=uid))
        if uid != ctx.user.id:
            await dispatch_notification(
                db,
                recipient_id=uid,
                actor_id=ctx.user.id,
                notif_type="group_message",
                title=f"Added to group '{grp.name}'",
                body=f"{creator_name} added you to {grp.name}.",
                dedupe_key=f"grp_add:{grp.id}:{uid}",
                payload={"conversation_id": str(conv.id), "group_id": str(grp.id)},
            )

    await record_audit_log(
        db,
        actor_id=ctx.user.id,
        action="group.created",
        target_type="group",
        target_id=str(grp.id),
        metadata={"name": grp.name, "member_count": len(valid_users)},
        request=request,
    )
    await db.commit()
    return await _serialize_group(db, grp, ctx.user.id)


@router.get("/{group_id}")
async def get_group_detail(
    group_id: uuid.UUID,
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    grp = await db.get(Group, group_id)
    if grp is None or grp.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Group not found.")
    gm = (
        await db.execute(
            select(GroupMember).where(
                GroupMember.group_id == group_id,
                GroupMember.user_id == ctx.user.id,
            )
        )
    ).scalar_one_or_none()
    if gm is None and "super_admin" not in ctx.roles:
        raise HTTPException(status_code=403, detail="You are not a member of this group.")
    return await _serialize_group(db, grp, ctx.user.id)


@router.patch("/{group_id}")
async def update_group(
    group_id: uuid.UUID,
    payload: UpdateGroupRequest,
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    grp = await db.get(Group, group_id)
    if grp is None or grp.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Group not found.")
    gm = (
        await db.execute(
            select(GroupMember).where(
                GroupMember.group_id == group_id,
                GroupMember.user_id == ctx.user.id,
            )
        )
    ).scalar_one_or_none()
    if gm is None and "super_admin" not in ctx.roles:
        raise HTTPException(status_code=403, detail="Not a group member.")

    policy = dict(grp.permission_policy or {})
    is_admin = (gm is not None and gm.member_role in ("owner", "admin")) or (
        "super_admin" in ctx.roles
    )
    if policy.get("who_can_edit_details") == "admins_only" and not is_admin:
        raise HTTPException(
            status_code=403, detail="Only group administrators can edit group details."
        )

    if payload.name is not None:
        grp.name = payload.name.strip()
    if payload.description is not None:
        grp.description = payload.description
    if payload.avatar_url is not None:
        grp.avatar_url = payload.avatar_url
    if payload.permission_policy is not None:
        if not is_admin:
            raise HTTPException(
                status_code=403,
                detail="Only group administrators can modify group permissions.",
            )
        policy.update(payload.permission_policy)
        grp.permission_policy = policy

    await db.commit()
    return await _serialize_group(db, grp, ctx.user.id)


@router.post("/{group_id}/members")
async def add_group_members(
    group_id: uuid.UUID,
    payload: AddGroupMembersRequest,
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    grp = await db.get(Group, group_id)
    if grp is None or grp.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Group not found.")

    my_gm = (
        await db.execute(
            select(GroupMember).where(
                GroupMember.group_id == group_id,
                GroupMember.user_id == ctx.user.id,
            )
        )
    ).scalar_one_or_none()
    is_admin = (my_gm is not None and my_gm.member_role in ("owner", "admin")) or (
        "super_admin" in ctx.roles
    )
    policy = grp.permission_policy or {}
    if policy.get("who_can_add_members") == "admins_only" and not is_admin:
        raise HTTPException(
            status_code=403,
            detail="Only group administrators can add members to this group.",
        )

    valid_users = (
        await db.execute(
            select(User.id).where(
                User.id.in_(payload.user_ids),
                User.status == "active",
                User.deleted_at.is_(None),
            )
        )
    ).scalars().all()

    actor_name = ctx.user.profile.full_name if ctx.user.profile else ctx.user.email
    role_to_assign = (
        "admin"
        if (payload.member_role == "admin" and is_admin)
        else "member"
    )

    for uid in valid_users:
        exists_gm = (
            await db.execute(
                select(GroupMember).where(
                    GroupMember.group_id == group_id,
                    GroupMember.user_id == uid,
                )
            )
        ).scalar_one_or_none()
        if not exists_gm:
            db.add(
                GroupMember(
                    group_id=group_id,
                    user_id=uid,
                    member_role=role_to_assign,
                    added_by_id=ctx.user.id,
                )
            )
        exists_cm = (
            await db.execute(
                select(ConversationMember).where(
                    ConversationMember.conversation_id == grp.conversation_id,
                    ConversationMember.user_id == uid,
                )
            )
        ).scalar_one_or_none()
        if not exists_cm:
            db.add(
                ConversationMember(
                    conversation_id=grp.conversation_id,
                    user_id=uid,
                )
            )
            await dispatch_notification(
                db,
                recipient_id=uid,
                actor_id=ctx.user.id,
                notif_type="group_message",
                title=f"Added to group '{grp.name}'",
                body=f"{actor_name} added you to {grp.name}.",
                payload={
                    "conversation_id": str(grp.conversation_id),
                    "group_id": str(grp.id),
                },
            )

    await db.commit()
    return await _serialize_group(db, grp, ctx.user.id)


@router.patch("/{group_id}/members/{member_user_id}")
async def update_group_member_role(
    group_id: uuid.UUID,
    member_user_id: uuid.UUID,
    payload: UpdateMemberRoleRequest,
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    if payload.member_role not in ("admin", "member"):
        raise HTTPException(status_code=400, detail="Role must be 'admin' or 'member'.")
    grp = await db.get(Group, group_id)
    if grp is None or grp.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Group not found.")
    if grp.owner_id != ctx.user.id and "super_admin" not in ctx.roles:
        raise HTTPException(
            status_code=403, detail="Only the group owner can promote or demote admins."
        )
    target = (
        await db.execute(
            select(GroupMember).where(
                GroupMember.group_id == group_id,
                GroupMember.user_id == member_user_id,
            )
        )
    ).scalar_one_or_none()
    if target is None:
        raise HTTPException(status_code=404, detail="Member not found in group.")
    if target.user_id == grp.owner_id:
        raise HTTPException(status_code=400, detail="Transfer ownership before changing owner role.")
    target.member_role = payload.member_role
    await db.commit()
    return await _serialize_group(db, grp, ctx.user.id)


@router.delete("/{group_id}/members/{member_user_id}")
async def remove_group_member(
    group_id: uuid.UUID,
    member_user_id: uuid.UUID,
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    grp = await db.get(Group, group_id)
    if grp is None or grp.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Group not found.")
    if member_user_id == grp.owner_id:
        raise HTTPException(
            status_code=400,
            detail="Group owner cannot be removed; transfer group ownership first.",
        )

    my_gm = (
        await db.execute(
            select(GroupMember).where(
                GroupMember.group_id == group_id,
                GroupMember.user_id == ctx.user.id,
            )
        )
    ).scalar_one_or_none()
    is_admin = (my_gm is not None and my_gm.member_role in ("owner", "admin")) or (
        "super_admin" in ctx.roles
    ) or ctx.has_permission("department:moderate")
    if member_user_id != ctx.user.id and not is_admin:
        raise HTTPException(
            status_code=403, detail="Only group administrators can remove members."
        )

    await db.execute(
        delete(GroupMember).where(
            GroupMember.group_id == group_id,
            GroupMember.user_id == member_user_id,
        )
    )
    await db.execute(
        delete(ConversationMember).where(
            ConversationMember.conversation_id == grp.conversation_id,
            ConversationMember.user_id == member_user_id,
        )
    )
    await db.commit()
    return {"status": "removed"}


@router.post("/{group_id}/leave")
async def leave_group(
    group_id: uuid.UUID,
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    grp = await db.get(Group, group_id)
    if grp is None:
        raise HTTPException(status_code=404, detail="Group not found.")
    if grp.owner_id == ctx.user.id:
        raise HTTPException(
            status_code=400,
            detail="Transfer group ownership to another member before leaving.",
        )
    await db.execute(
        delete(GroupMember).where(
            GroupMember.group_id == group_id,
            GroupMember.user_id == ctx.user.id,
        )
    )
    await db.execute(
        delete(ConversationMember).where(
            ConversationMember.conversation_id == grp.conversation_id,
            ConversationMember.user_id == ctx.user.id,
        )
    )
    await db.commit()
    return {"status": "left"}


@router.post("/{group_id}/transfer-ownership")
async def transfer_group_ownership(
    group_id: uuid.UUID,
    payload: TransferOwnershipRequest,
    request: Request,
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    grp = await db.get(Group, group_id)
    if grp is None or grp.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Group not found.")
    if grp.owner_id != ctx.user.id and "super_admin" not in ctx.roles:
        raise HTTPException(
            status_code=403, detail="Only the current group owner can transfer ownership."
        )

    new_owner_gm = (
        await db.execute(
            select(GroupMember).where(
                GroupMember.group_id == group_id,
                GroupMember.user_id == payload.new_owner_id,
            )
        )
    ).scalar_one_or_none()
    if new_owner_gm is None:
        raise HTTPException(
            status_code=400, detail="New owner must already be a member of the group."
        )

    old_owner_gm = (
        await db.execute(
            select(GroupMember).where(
                GroupMember.group_id == group_id,
                GroupMember.user_id == grp.owner_id,
            )
        )
    ).scalar_one_or_none()
    if old_owner_gm:
        old_owner_gm.member_role = "admin"
    new_owner_gm.member_role = "owner"
    grp.owner_id = payload.new_owner_id

    await record_audit_log(
        db,
        actor_id=ctx.user.id,
        action="group.ownership_transferred",
        target_type="group",
        target_id=str(grp.id),
        metadata={"new_owner_id": str(payload.new_owner_id)},
        request=request,
    )
    await db.commit()
    return await _serialize_group(db, grp, ctx.user.id)


@router.get("/{group_id}/media")
async def list_group_media(
    group_id: uuid.UUID,
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    grp = await db.get(Group, group_id)
    if grp is None:
        raise HTTPException(status_code=404, detail="Group not found.")
    gm = (
        await db.execute(
            select(GroupMember).where(
                GroupMember.group_id == group_id,
                GroupMember.user_id == ctx.user.id,
            )
        )
    ).scalar_one_or_none()
    if gm is None:
        raise HTTPException(status_code=403, detail="Not a group member.")

    files = (
        await db.execute(
            select(FileRecord)
            .where(
                FileRecord.conversation_id == grp.conversation_id,
                FileRecord.deleted_at.is_(None),
                FileRecord.scan_status == "clean",
            )
            .order_by(FileRecord.created_at.desc())
            .limit(100)
        )
    ).scalars().all()
    uids = {f.uploader_id for f in files}
    profs = (
        await db.execute(
            select(EmployeeProfile).where(EmployeeProfile.user_id.in_(uids))
        )
    ).scalars().all()
    names = {p.user_id: p.full_name for p in profs}
    return [
        serialize_file_record(
            f, uploader_name=names.get(f.uploader_id, "Employee"), conversation_title=grp.name
        )
        for f in files
    ]

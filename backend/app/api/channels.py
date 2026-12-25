import re
from typing import Any, Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.rbac import AuthContext, get_current_auth
from app.core.security import utc_now
from app.db.session import get_db
from app.models.messaging import Channel, ChannelMember, Conversation, ConversationMember
from app.services.audit import record_audit_log

router = APIRouter(prefix="/api/channels", tags=["Channels & Announcements"])

VALID_CATEGORIES = {
    "company_announcements",
    "hr_announcements",
    "engineering",
    "marketing",
    "sales",
    "projects",
    "general",
    "events",
}


class CreateChannelRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=120)
    category: str = Field(default="general")
    description: Optional[str] = Field(default=None, max_length=600)
    department_id: Optional[uuid.UUID] = None
    is_private: bool = False
    is_announcement_only: bool = False
    is_company_wide: bool = False
    comments_enabled: bool = True
    member_ids: list[uuid.UUID] = Field(default_factory=list)


class UpdateChannelNotificationRequest(BaseModel):
    notification_level: str  # all | mentions | muted


class AddChannelPublisherRequest(BaseModel):
    user_id: uuid.UUID
    channel_role: str = Field(default="publisher")  # admin | publisher | subscriber


def _slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")
    return slug or f"channel-{uuid.uuid4().hex[:6]}"


async def _serialize_channel(
    db: AsyncSession, ch: Channel, viewer_id: uuid.UUID
) -> dict[str, Any]:
    my_cm = (
        await db.execute(
            select(ChannelMember).where(
                ChannelMember.channel_id == ch.id,
                ChannelMember.user_id == viewer_id,
            )
        )
    ).scalar_one_or_none()
    count = (
        await db.execute(
            select(func.count(ChannelMember.id)).where(
                ChannelMember.channel_id == ch.id
            )
        )
    ).scalar_one()

    return {
        "id": str(ch.id),
        "conversation_id": str(ch.conversation_id),
        "name": ch.name,
        "slug": ch.slug,
        "category": ch.category,
        "description": ch.description,
        "is_private": ch.is_private,
        "is_announcement_only": ch.is_announcement_only,
        "is_company_wide": ch.is_company_wide,
        "comments_enabled": ch.comments_enabled,
        "is_joined": my_cm is not None,
        "my_role": my_cm.channel_role if my_cm else None,
        "notification_level": my_cm.notification_level if my_cm else "all",
        "member_count": int(count),
    }


@router.get("")
async def list_channels(
    category: Optional[str] = Query(default=None),
    q: Optional[str] = Query(default=None, max_length=120),
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    my_ch_subq = select(ChannelMember.channel_id).where(
        ChannelMember.user_id == ctx.user.id
    )
    stmt = select(Channel).where(
        Channel.deleted_at.is_(None),
        or_(
            Channel.is_private.is_(False),
            Channel.id.in_(my_ch_subq),
        ),
    )
    if category:
        stmt = stmt.where(Channel.category == category)
    if q:
        pattern = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                Channel.name.ilike(pattern),
                Channel.slug.ilike(pattern),
                Channel.description.ilike(pattern),
            )
        )

    rows = (await db.execute(stmt.order_by(Channel.name.asc()))).scalars().all()
    return [await _serialize_channel(db, ch, ctx.user.id) for ch in rows]


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_channel(
    payload: CreateChannelRequest,
    request: Request,
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    if payload.category not in VALID_CATEGORIES:
        raise HTTPException(status_code=400, detail="Invalid channel category.")

    is_company = (
        payload.is_company_wide or payload.category == "company_announcements"
    )
    if is_company and not ctx.has_permission("channels:company_announce"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only Super Admins or authorized publishers can create company-wide announcement channels.",
        )
    if payload.category == "hr_announcements" and not ctx.has_any_permission(
        "hr:announcements", "platform:manage"
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only HR Admins or Super Admins can create HR announcement channels.",
        )
    if payload.is_private and not ctx.has_permission("channels:create_private"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Permission 'channels:create_private' required to create private channels.",
        )
    if not payload.is_private and not ctx.has_permission("channels:create_public"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Permission 'channels:create_public' required to create public channels.",
        )

    base_slug = _slugify(payload.name)
    slug = base_slug
    clash = (
        await db.execute(select(Channel).where(Channel.slug == slug))
    ).scalar_one_or_none()
    if clash:
        slug = f"{base_slug}-{uuid.uuid4().hex[:4]}"

    now = utc_now()
    conv = Conversation(
        type="channel",
        created_by_id=ctx.user.id,
        last_message_at=now,
        last_message_preview=f"Channel #{slug} created",
    )
    db.add(conv)
    await db.flush()

    ch = Channel(
        conversation_id=conv.id,
        created_by_id=ctx.user.id,
        department_id=payload.department_id,
        name=payload.name.strip(),
        slug=slug,
        category=payload.category,
        description=payload.description,
        is_private=payload.is_private,
        is_announcement_only=payload.is_announcement_only or is_company,
        is_company_wide=is_company,
        comments_enabled=payload.comments_enabled,
    )
    db.add(ch)
    await db.flush()

    member_set = {ctx.user.id} | set(payload.member_ids)
    for uid in member_set:
        db.add(
            ChannelMember(
                channel_id=ch.id,
                user_id=uid,
                channel_role="admin" if uid == ctx.user.id else "subscriber",
            )
        )
        db.add(ConversationMember(conversation_id=conv.id, user_id=uid))

    await record_audit_log(
        db,
        actor_id=ctx.user.id,
        action="channel.created",
        target_type="channel",
        target_id=str(ch.id),
        metadata={"slug": slug, "category": ch.category, "private": ch.is_private},
        request=request,
    )
    await db.commit()
    return await _serialize_channel(db, ch, ctx.user.id)


@router.post("/{channel_id}/join")
async def join_channel(
    channel_id: uuid.UUID,
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    ch = await db.get(Channel, channel_id)
    if ch is None or ch.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Channel not found.")
    if ch.is_private and "super_admin" not in ctx.roles:
        raise HTTPException(
            status_code=403,
            detail="Private channels require an invitation from a channel administrator.",
        )

    exists_cm = (
        await db.execute(
            select(ChannelMember).where(
                ChannelMember.channel_id == ch.id,
                ChannelMember.user_id == ctx.user.id,
            )
        )
    ).scalar_one_or_none()
    if not exists_cm:
        db.add(
            ChannelMember(
                channel_id=ch.id,
                user_id=ctx.user.id,
                channel_role="subscriber",
            )
        )
    exists_conv = (
        await db.execute(
            select(ConversationMember).where(
                ConversationMember.conversation_id == ch.conversation_id,
                ConversationMember.user_id == ctx.user.id,
            )
        )
    ).scalar_one_or_none()
    if not exists_conv:
        db.add(
            ConversationMember(
                conversation_id=ch.conversation_id,
                user_id=ctx.user.id,
            )
        )
    await db.commit()
    return await _serialize_channel(db, ch, ctx.user.id)


@router.post("/{channel_id}/leave")
async def leave_channel(
    channel_id: uuid.UUID,
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    ch = await db.get(Channel, channel_id)
    if ch is None or ch.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Channel not found.")
    if ch.is_company_wide:
        raise HTTPException(
            status_code=400,
            detail="Mandatory company-wide announcement channels cannot be left.",
        )

    await db.execute(
        delete(ChannelMember).where(
            ChannelMember.channel_id == ch.id,
            ChannelMember.user_id == ctx.user.id,
        )
    )
    await db.execute(
        delete(ConversationMember).where(
            ConversationMember.conversation_id == ch.conversation_id,
            ConversationMember.user_id == ctx.user.id,
        )
    )
    await db.commit()
    return {"status": "left"}


@router.patch("/{channel_id}/notifications")
async def update_channel_notifications(
    channel_id: uuid.UUID,
    payload: UpdateChannelNotificationRequest,
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    if payload.notification_level not in {"all", "mentions", "muted"}:
        raise HTTPException(status_code=400, detail="Invalid notification_level.")
    cm = (
        await db.execute(
            select(ChannelMember).where(
                ChannelMember.channel_id == channel_id,
                ChannelMember.user_id == ctx.user.id,
            )
        )
    ).scalar_one_or_none()
    if cm is None:
        raise HTTPException(status_code=403, detail="Join the channel first.")
    cm.notification_level = payload.notification_level
    await db.commit()
    return {"notification_level": cm.notification_level}


@router.post("/{channel_id}/members")
async def add_or_update_channel_member(
    channel_id: uuid.UUID,
    payload: AddChannelPublisherRequest,
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    if payload.channel_role not in {"admin", "publisher", "subscriber"}:
        raise HTTPException(status_code=400, detail="Invalid channel_role.")
    ch = await db.get(Channel, channel_id)
    if ch is None or ch.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Channel not found.")

    my_cm = (
        await db.execute(
            select(ChannelMember).where(
                ChannelMember.channel_id == channel_id,
                ChannelMember.user_id == ctx.user.id,
            )
        )
    ).scalar_one_or_none()
    if (not my_cm or my_cm.channel_role != "admin") and "super_admin" not in ctx.roles:
        raise HTTPException(
            status_code=403, detail="Only channel administrators can manage members."
        )

    target_cm = (
        await db.execute(
            select(ChannelMember).where(
                ChannelMember.channel_id == channel_id,
                ChannelMember.user_id == payload.user_id,
            )
        )
    ).scalar_one_or_none()
    if target_cm is None:
        db.add(
            ChannelMember(
                channel_id=channel_id,
                user_id=payload.user_id,
                channel_role=payload.channel_role,
            )
        )
    else:
        target_cm.channel_role = payload.channel_role

    conv_m = (
        await db.execute(
            select(ConversationMember).where(
                ConversationMember.conversation_id == ch.conversation_id,
                ConversationMember.user_id == payload.user_id,
            )
        )
    ).scalar_one_or_none()
    if not conv_m:
        db.add(
            ConversationMember(
                conversation_id=ch.conversation_id,
                user_id=payload.user_id,
            )
        )
    await db.commit()
    return await _serialize_channel(db, ch, ctx.user.id)

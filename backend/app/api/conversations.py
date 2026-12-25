from typing import Any, Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.rbac import AuthContext, get_current_auth
from app.core.security import utc_now
from app.db.session import get_db
from app.models.collaboration import RetentionPolicy
from app.models.identity import EmployeeProfile, User, UserBlock
from app.models.messaging import (
    Channel,
    Conversation,
    ConversationMember,
    Group,
    Message,
    MessageReceipt,
)
from app.ws.manager import ws_manager

router = APIRouter(prefix="/api/conversations", tags=["Conversations"])


class CreateDirectConversationRequest(BaseModel):
    peer_user_id: uuid.UUID


class ConversationPreferencesUpdate(BaseModel):
    is_pinned: Optional[bool] = None
    is_archived: Optional[bool] = None
    is_muted: Optional[bool] = None


async def serialize_conversation_for_user(
    db: AsyncSession,
    conv: Conversation,
    cm: ConversationMember,
    online_ids: set[str],
) -> dict[str, Any]:
    title = "Conversation"
    subtitle: Optional[str] = None
    avatar_url: Optional[str] = None
    peer_user_id: Optional[str] = None
    peer_online = False
    peer_availability: Optional[str] = None
    group_id: Optional[str] = None
    channel_id: Optional[str] = None
    channel_category: Optional[str] = None
    is_announcement_only = False

    member_count = (
        await db.execute(
            select(func.count(ConversationMember.id)).where(
                ConversationMember.conversation_id == conv.id
            )
        )
    ).scalar_one()

    if conv.type == "direct":
        other_cm = (
            await db.execute(
                select(ConversationMember).where(
                    ConversationMember.conversation_id == conv.id,
                    ConversationMember.user_id != cm.user_id,
                )
            )
        ).scalars().first()
        target_uid = other_cm.user_id if other_cm else cm.user_id
        peer_user_id = str(target_uid)
        peer_user = await db.get(User, target_uid)
        peer_prof = (
            await db.execute(
                select(EmployeeProfile).where(EmployeeProfile.user_id == target_uid)
            )
        ).scalar_one_or_none()
        if peer_prof:
            title = peer_prof.full_name
            subtitle = peer_prof.designation
            avatar_url = peer_prof.avatar_url
            peer_availability = peer_prof.availability_status
        if peer_user and (peer_user.privacy_settings or {}).get(
            "show_online_status", True
        ):
            peer_online = str(target_uid) in online_ids
    elif conv.type == "group":
        grp = (
            await db.execute(
                select(Group).where(Group.conversation_id == conv.id)
            )
        ).scalar_one_or_none()
        if grp:
            group_id = str(grp.id)
            title = grp.name
            subtitle = grp.description or f"{member_count} members"
            avatar_url = grp.avatar_url
    elif conv.type == "channel":
        ch = (
            await db.execute(
                select(Channel).where(Channel.conversation_id == conv.id)
            )
        ).scalar_one_or_none()
        if ch:
            channel_id = str(ch.id)
            title = f"#{ch.slug}"
            subtitle = ch.name
            channel_category = ch.category
            is_announcement_only = ch.is_announcement_only

    return {
        "id": str(conv.id),
        "type": conv.type,
        "title": title,
        "subtitle": subtitle,
        "avatar_url": avatar_url,
        "peer_user_id": peer_user_id,
        "peer_online": peer_online,
        "peer_availability": peer_availability,
        "group_id": group_id,
        "channel_id": channel_id,
        "channel_category": channel_category,
        "is_announcement_only": is_announcement_only,
        "is_pinned": cm.is_pinned,
        "is_archived": cm.is_archived,
        "is_muted": cm.is_muted,
        "unread_count": cm.unread_count,
        "last_message_preview": conv.last_message_preview,
        "last_message_at": (
            conv.last_message_at.isoformat()
            if conv.last_message_at
            else conv.created_at.isoformat()
        ),
        "member_count": int(member_count),
    }


@router.get("")
async def list_my_conversations(
    type: Optional[str] = Query(default=None),  # direct | group | channel
    unread_only: bool = Query(default=False),
    archived: bool = Query(default=False),
    pinned_only: bool = Query(default=False),
    q: Optional[str] = Query(default=None, max_length=100),
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    stmt = (
        select(Conversation, ConversationMember)
        .join(
            ConversationMember,
            ConversationMember.conversation_id == Conversation.id,
        )
        .where(
            ConversationMember.user_id == ctx.user.id,
            Conversation.deleted_at.is_(None),
            ConversationMember.is_archived.is_(archived),
        )
    )
    if type:
        stmt = stmt.where(Conversation.type == type)
    if unread_only:
        stmt = stmt.where(ConversationMember.unread_count > 0)
    if pinned_only:
        stmt = stmt.where(ConversationMember.is_pinned.is_(True))

    stmt = stmt.order_by(
        ConversationMember.is_pinned.desc(),
        Conversation.last_message_at.desc().nullslast(),
        Conversation.created_at.desc(),
    )

    rows = (await db.execute(stmt)).all()
    online_ids = set(await ws_manager.get_online_user_ids())

    results: list[dict[str, Any]] = []
    q_lower = q.strip().lower() if q else None
    for conv, cm in rows:
        item = await serialize_conversation_for_user(db, conv, cm, online_ids)
        if q_lower:
            haystack = f"{item['title']} {item['subtitle'] or ''} {item['last_message_preview'] or ''}".lower()
            if q_lower not in haystack:
                continue
        results.append(item)
    return results


@router.post("/direct", status_code=status.HTTP_201_CREATED)
async def create_or_get_direct_conversation(
    payload: CreateDirectConversationRequest,
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    peer = await db.get(User, payload.peer_user_id)
    if peer is None or peer.deleted_at is not None or peer.status != "active":
        raise HTTPException(status_code=404, detail="Colleague not found or inactive.")

    block = (
        await db.execute(
            select(UserBlock).where(
                or_(
                    (UserBlock.blocker_id == ctx.user.id)
                    & (UserBlock.blocked_id == peer.id),
                    (UserBlock.blocker_id == peer.id)
                    & (UserBlock.blocked_id == ctx.user.id),
                )
            )
        )
    ).scalar_one_or_none()
    if block:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Direct messaging between these accounts is blocked.",
        )

    pair = sorted([str(ctx.user.id), str(peer.id)])
    pair_key = f"{pair[0]}:{pair[1]}"

    conv = (
        await db.execute(
            select(Conversation).where(Conversation.direct_pair_key == pair_key)
        )
    ).scalar_one_or_none()

    if conv is None:
        conv = Conversation(
            type="direct",
            direct_pair_key=pair_key,
            created_by_id=ctx.user.id,
            last_message_at=utc_now(),
        )
        db.add(conv)
        await db.flush()
        my_cm = ConversationMember(conversation_id=conv.id, user_id=ctx.user.id)
        db.add(my_cm)
        if peer.id != ctx.user.id:
            db.add(ConversationMember(conversation_id=conv.id, user_id=peer.id))
        await db.commit()
    else:
        my_cm = (
            await db.execute(
                select(ConversationMember).where(
                    ConversationMember.conversation_id == conv.id,
                    ConversationMember.user_id == ctx.user.id,
                )
            )
        ).scalar_one()
        if my_cm.is_archived:
            my_cm.is_archived = False
            await db.commit()

    online_ids = set(await ws_manager.get_online_user_ids())
    return await serialize_conversation_for_user(db, conv, my_cm, online_ids)


@router.patch("/{conversation_id}/preferences")
async def update_conversation_preferences(
    conversation_id: uuid.UUID,
    payload: ConversationPreferencesUpdate,
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    cm = (
        await db.execute(
            select(ConversationMember).where(
                ConversationMember.conversation_id == conversation_id,
                ConversationMember.user_id == ctx.user.id,
            )
        )
    ).scalar_one_or_none()
    if cm is None:
        raise HTTPException(status_code=403, detail="Not a conversation member.")

    if payload.is_pinned is not None:
        cm.is_pinned = payload.is_pinned
    if payload.is_archived is not None:
        cm.is_archived = payload.is_archived
    if payload.is_muted is not None:
        cm.is_muted = payload.is_muted

    await db.commit()
    return {
        "conversation_id": str(conversation_id),
        "is_pinned": cm.is_pinned,
        "is_archived": cm.is_archived,
        "is_muted": cm.is_muted,
    }


@router.post("/{conversation_id}/read")
async def mark_conversation_read(
    conversation_id: uuid.UUID,
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    cm = (
        await db.execute(
            select(ConversationMember).where(
                ConversationMember.conversation_id == conversation_id,
                ConversationMember.user_id == ctx.user.id,
            )
        )
    ).scalar_one_or_none()
    if cm is None:
        raise HTTPException(status_code=403, detail="Not a conversation member.")

    latest_msg = (
        await db.execute(
            select(Message)
            .where(
                Message.conversation_id == conversation_id,
                Message.deleted_at.is_(None),
            )
            .order_by(Message.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()

    now = utc_now()
    cm.unread_count = 0
    cm.last_read_at = now
    if latest_msg:
        cm.last_read_message_id = latest_msg.id
        receipt = (
            await db.execute(
                select(MessageReceipt).where(
                    MessageReceipt.message_id == latest_msg.id,
                    MessageReceipt.user_id == ctx.user.id,
                )
            )
        ).scalar_one_or_none()
        if receipt is None:
            db.add(
                MessageReceipt(
                    message_id=latest_msg.id,
                    user_id=ctx.user.id,
                    delivered_at=now,
                    read_at=now,
                )
            )
        else:
            receipt.read_at = receipt.read_at or now

    await db.commit()

    if latest_msg and (ctx.user.privacy_settings or {}).get("show_read_receipts", True):
        member_ids = (
            await db.execute(
                select(ConversationMember.user_id).where(
                    ConversationMember.conversation_id == conversation_id
                )
            )
        ).scalars().all()
        await ws_manager.send_to_users(
            list(member_ids),
            "message:read",
            {
                "conversation_id": str(conversation_id),
                "message_id": str(latest_msg.id),
                "reader_id": str(ctx.user.id),
                "read_at": now.isoformat(),
            },
        )
    return {"status": "read", "unread_count": 0}


@router.post("/{conversation_id}/clear")
async def clear_conversation_history(
    conversation_id: uuid.UUID,
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    conv = await db.get(Conversation, conversation_id)
    cm = (
        await db.execute(
            select(ConversationMember).where(
                ConversationMember.conversation_id == conversation_id,
                ConversationMember.user_id == ctx.user.id,
            )
        )
    ).scalar_one_or_none()
    if conv is None or cm is None:
        raise HTTPException(status_code=403, detail="Not a conversation member.")

    scope_map = {
        "direct": "direct_messages",
        "group": "group_messages",
        "channel": "channels",
    }
    policy = (
        await db.execute(
            select(RetentionPolicy).where(
                RetentionPolicy.scope == scope_map.get(conv.type, "direct_messages")
            )
        )
    ).scalar_one_or_none()
    if policy and (policy.legal_hold_enabled or not policy.allow_user_clear_history):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Clearing chat history is currently restricted by organization retention policy.",
        )

    cm.cleared_before_at = utc_now()
    cm.unread_count = 0
    await db.commit()
    return {"status": "cleared", "cleared_before_at": cm.cleared_before_at.isoformat()}

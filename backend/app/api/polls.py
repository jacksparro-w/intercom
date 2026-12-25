from datetime import datetime
from typing import Any, Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.messages import serialize_messages_batch, serialize_poll_for_viewer
from app.core.rbac import AuthContext, get_current_auth, require_permissions
from app.core.security import utc_now
from app.db.session import get_db
from app.models.collaboration import Poll, PollOption, PollVote
from app.models.messaging import (
    Conversation,
    ConversationMember,
    Group,
    GroupMember,
    Message,
)
from app.services.notification_service import dispatch_notification
from app.ws.manager import ws_manager
from sqlalchemy.orm import selectinload

router = APIRouter(prefix="/api/polls", tags=["Polls & Voting"])


class CreatePollRequest(BaseModel):
    conversation_id: uuid.UUID
    question: str = Field(..., min_length=3, max_length=400)
    options: list[str] = Field(..., min_length=2, max_length=12)
    is_multiple_choice: bool = False
    is_anonymous: bool = False
    closes_at: Optional[datetime] = None


class CastVoteRequest(BaseModel):
    option_ids: list[uuid.UUID] = Field(..., min_length=1)


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_poll(
    payload: CreatePollRequest,
    ctx: AuthContext = Depends(require_permissions("polls:create")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    conv = await db.get(Conversation, payload.conversation_id)
    if conv is None or conv.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    if conv.type not in ("group", "channel"):
        raise HTTPException(
            status_code=400, detail="Polls are supported inside groups and channels."
        )

    cm = (
        await db.execute(
            select(ConversationMember).where(
                ConversationMember.conversation_id == conv.id,
                ConversationMember.user_id == ctx.user.id,
            )
        )
    ).scalar_one_or_none()
    if cm is None:
        raise HTTPException(status_code=403, detail="Not a conversation member.")

    if conv.type == "group":
        grp = (
            await db.execute(select(Group).where(Group.conversation_id == conv.id))
        ).scalar_one_or_none()
        if grp and (grp.permission_policy or {}).get("who_can_create_polls") == "admins_only":
            gm = (
                await db.execute(
                    select(GroupMember).where(
                        GroupMember.group_id == grp.id,
                        GroupMember.user_id == ctx.user.id,
                    )
                )
            ).scalar_one_or_none()
            if (not gm or gm.member_role not in ("owner", "admin")) and "super_admin" not in ctx.roles:
                raise HTTPException(
                    status_code=403,
                    detail="Only group administrators can create polls in this group.",
                )

    clean_opts = [o.strip() for o in payload.options if o.strip()]
    if len(clean_opts) < 2:
        raise HTTPException(
            status_code=400, detail="A poll requires at least two non-empty options."
        )

    msg = Message(
        conversation_id=conv.id,
        sender_id=ctx.user.id,
        message_type="poll",
        content=payload.question.strip(),
    )
    db.add(msg)
    await db.flush()

    poll = Poll(
        conversation_id=conv.id,
        message_id=msg.id,
        creator_id=ctx.user.id,
        question=payload.question.strip(),
        is_multiple_choice=payload.is_multiple_choice,
        is_anonymous=payload.is_anonymous,
        closes_at=payload.closes_at,
    )
    db.add(poll)
    await db.flush()

    for idx, opt_text in enumerate(clean_opts):
        db.add(
            PollOption(poll_id=poll.id, option_text=opt_text[:240], position=idx)
        )

    sender_name = ctx.user.profile.full_name if ctx.user.profile else ctx.user.email
    conv.last_message_at = utc_now()
    conv.last_message_preview = f"{sender_name} created a poll: {poll.question[:120]}"[:280]
    await db.commit()

    member_uids = (
        await db.execute(
            select(ConversationMember.user_id).where(
                ConversationMember.conversation_id == conv.id
            )
        )
    ).scalars().all()

    reloaded_msg = (
        await db.execute(
            select(Message)
            .where(Message.id == msg.id)
            .options(
                selectinload(Message.attachments),
                selectinload(Message.reactions),
                selectinload(Message.receipts),
            )
        )
    ).scalar_one()
    serialized_msg = (
        await serialize_messages_batch(db, [reloaded_msg], ctx.user.id)
    )[0]
    await ws_manager.send_to_users(list(member_uids), "message:new", serialized_msg)

    return await serialize_poll_for_viewer(db, poll, ctx.user.id)


@router.get("/{poll_id}")
async def get_poll(
    poll_id: uuid.UUID,
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    poll = await db.get(Poll, poll_id)
    if poll is None:
        raise HTTPException(status_code=404, detail="Poll not found.")
    cm = (
        await db.execute(
            select(ConversationMember).where(
                ConversationMember.conversation_id == poll.conversation_id,
                ConversationMember.user_id == ctx.user.id,
            )
        )
    ).scalar_one_or_none()
    if cm is None:
        raise HTTPException(status_code=403, detail="Not authorized to view poll.")
    return await serialize_poll_for_viewer(db, poll, ctx.user.id)


@router.post("/{poll_id}/vote")
async def vote_in_poll(
    poll_id: uuid.UUID,
    payload: CastVoteRequest,
    ctx: AuthContext = Depends(require_permissions("polls:vote")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    poll = await db.get(Poll, poll_id)
    if poll is None:
        raise HTTPException(status_code=404, detail="Poll not found.")
    if poll.is_closed or (poll.closes_at and poll.closes_at <= utc_now()):
        raise HTTPException(status_code=400, detail="This poll has closed.")

    cm = (
        await db.execute(
            select(ConversationMember).where(
                ConversationMember.conversation_id == poll.conversation_id,
                ConversationMember.user_id == ctx.user.id,
            )
        )
    ).scalar_one_or_none()
    if cm is None:
        raise HTTPException(status_code=403, detail="Not a conversation member.")

    unique_opt_ids = list(dict.fromkeys(payload.option_ids))
    if not poll.is_multiple_choice and len(unique_opt_ids) > 1:
        raise HTTPException(
            status_code=400, detail="This poll allows only a single choice."
        )

    valid_opts = (
        await db.execute(
            select(PollOption.id).where(
                PollOption.poll_id == poll.id,
                PollOption.id.in_(unique_opt_ids),
            )
        )
    ).scalars().all()
    if len(valid_opts) != len(unique_opt_ids):
        raise HTTPException(status_code=400, detail="Invalid poll option.")

    if not poll.is_multiple_choice:
        await db.execute(
            delete(PollVote).where(
                PollVote.poll_id == poll.id,
                PollVote.voter_id == ctx.user.id,
            )
        )
        db.add(
            PollVote(
                poll_id=poll.id,
                option_id=unique_opt_ids[0],
                voter_id=ctx.user.id,
            )
        )
    else:
        for oid in unique_opt_ids:
            existing = (
                await db.execute(
                    select(PollVote).where(
                        PollVote.poll_id == poll.id,
                        PollVote.option_id == oid,
                        PollVote.voter_id == ctx.user.id,
                    )
                )
            ).scalar_one_or_none()
            if existing:
                await db.delete(existing)
            else:
                db.add(
                    PollVote(
                        poll_id=poll.id,
                        option_id=oid,
                        voter_id=ctx.user.id,
                    )
                )

    await db.commit()

    poll_summary = await serialize_poll_for_viewer(db, poll, ctx.user.id)
    member_uids = (
        await db.execute(
            select(ConversationMember.user_id).where(
                ConversationMember.conversation_id == poll.conversation_id
            )
        )
    ).scalars().all()
    await ws_manager.send_to_users(
        list(member_uids),
        "poll:updated",
        {
            "poll_id": str(poll.id),
            "conversation_id": str(poll.conversation_id),
            "total_votes": poll_summary["total_votes"],
        },
    )
    return poll_summary


@router.post("/{poll_id}/close")
async def close_poll(
    poll_id: uuid.UUID,
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    poll = await db.get(Poll, poll_id)
    if poll is None:
        raise HTTPException(status_code=404, detail="Poll not found.")
    if poll.creator_id != ctx.user.id and "super_admin" not in ctx.roles:
        raise HTTPException(
            status_code=403, detail="Only the poll creator can close this poll."
        )
    poll.is_closed = True
    member_uids = (
        await db.execute(
            select(ConversationMember.user_id).where(
                ConversationMember.conversation_id == poll.conversation_id
            )
        )
    ).scalars().all()
    for uid in member_uids:
        if uid != ctx.user.id:
            await dispatch_notification(
                db,
                recipient_id=uid,
                actor_id=ctx.user.id,
                notif_type="poll",
                title="Poll closed — Final results available",
                body=poll.question,
                dedupe_key=f"poll_close:{poll.id}:{uid}",
                payload={
                    "poll_id": str(poll.id),
                    "conversation_id": str(poll.conversation_id),
                },
            )
    await db.commit()
    await ws_manager.send_to_users(
        list(member_uids),
        "poll:updated",
        {"poll_id": str(poll.id), "conversation_id": str(poll.conversation_id)},
    )
    return await serialize_poll_for_viewer(db, poll, ctx.user.id)

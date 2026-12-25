from datetime import datetime
import re
from typing import Any, Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.rbac import AuthContext, get_current_auth, require_permissions
from app.core.security import utc_now
from app.db.session import get_db
from app.models.collaboration import (
    FileRecord,
    LocationShare,
    Poll,
    PollOption,
    PollVote,
)
from app.models.identity import EmployeeProfile, User, UserBlock
from app.models.messaging import (
    Channel,
    ChannelMember,
    Conversation,
    ConversationMember,
    Group,
    GroupMember,
    Message,
    MessageAttachment,
    MessageReaction,
    MessageReceipt,
    MessageReport,
    PinnedMessage,
    SavedMessage,
)
from app.services.audit import record_audit_log
from app.services.notification_service import dispatch_notification
from app.services.storage import storage_service
from app.ws.manager import ws_manager

router = APIRouter(prefix="/api/messages", tags=["Messages"])

MENTION_REGEX = re.compile(r"@([a-zA-Z0-9._-]+)")


class SendMessageRequest(BaseModel):
    conversation_id: uuid.UUID
    content: str = Field(default="", max_length=10000)
    message_type: str = Field(default="text", max_length=32)
    client_msg_id: Optional[str] = Field(default=None, max_length=80)
    reply_to_id: Optional[uuid.UUID] = None
    thread_parent_id: Optional[uuid.UUID] = None
    attachment_file_ids: list[uuid.UUID] = Field(default_factory=list)
    voice_duration_seconds: Optional[int] = Field(default=None, ge=0, le=3600)
    is_announcement: bool = False


class EditMessageRequest(BaseModel):
    content: str = Field(..., min_length=1, max_length=10000)


class ForwardMessageRequest(BaseModel):
    target_conversation_id: uuid.UUID


class ReactionToggleRequest(BaseModel):
    emoji: str = Field(..., min_length=1, max_length=32)


class ReportMessageRequest(BaseModel):
    reason: str = Field(..., min_length=3, max_length=255)
    details: Optional[str] = Field(default=None, max_length=1000)


def _infer_attachment_kind(ext: str, mime: str, msg_type: str) -> str:
    if msg_type == "voice":
        return "voice"
    if mime.startswith("image/"):
        return "image"
    if mime.startswith("video/"):
        return "video"
    if mime.startswith("audio/"):
        return "audio"
    if ext == "pdf":
        return "pdf"
    return "document"


async def serialize_poll_for_viewer(
    db: AsyncSession, poll: Poll, viewer_id: uuid.UUID
) -> dict[str, Any]:
    creator_prof = (
        await db.execute(
            select(EmployeeProfile).where(EmployeeProfile.user_id == poll.creator_id)
        )
    ).scalar_one_or_none()
    options = (
        await db.execute(
            select(PollOption)
            .where(PollOption.poll_id == poll.id)
            .order_by(PollOption.position.asc())
        )
    ).scalars().all()
    votes = (
        await db.execute(select(PollVote).where(PollVote.poll_id == poll.id))
    ).scalars().all()

    voter_ids = {v.voter_id for v in votes}
    voter_names_map: dict[uuid.UUID, str] = {}
    if voter_ids and not poll.is_anonymous:
        profs = (
            await db.execute(
                select(EmployeeProfile).where(EmployeeProfile.user_id.in_(voter_ids))
            )
        ).scalars().all()
        voter_names_map = {p.user_id: p.full_name for p in profs}

    total_votes = len(votes)
    is_closed = poll.is_closed or bool(
        poll.closes_at and poll.closes_at <= utc_now()
    )

    opt_items: list[dict[str, Any]] = []
    for opt in options:
        opt_votes = [v for v in votes if v.option_id == opt.id]
        count = len(opt_votes)
        pct = round((count / total_votes) * 100, 1) if total_votes > 0 else 0.0
        opt_items.append(
            {
                "id": str(opt.id),
                "option_text": opt.option_text,
                "position": opt.position,
                "vote_count": count,
                "percentage": pct,
                "voted_by_me": any(v.voter_id == viewer_id for v in opt_votes),
                "voter_names": (
                    []
                    if poll.is_anonymous
                    else [
                        voter_names_map.get(v.voter_id, "Employee")
                        for v in opt_votes
                    ]
                ),
            }
        )

    return {
        "id": str(poll.id),
        "conversation_id": str(poll.conversation_id),
        "creator_id": str(poll.creator_id),
        "creator_name": creator_prof.full_name if creator_prof else "Employee",
        "question": poll.question,
        "is_multiple_choice": poll.is_multiple_choice,
        "is_anonymous": poll.is_anonymous,
        "is_closed": is_closed,
        "closes_at": poll.closes_at.isoformat() if poll.closes_at else None,
        "total_votes": total_votes,
        "options": opt_items,
    }


async def serialize_messages_batch(
    db: AsyncSession, messages: list[Message], viewer_id: uuid.UUID
) -> list[dict[str, Any]]:
    if not messages:
        return []

    msg_ids = [m.id for m in messages]
    conv_ids = {m.conversation_id for m in messages}
    sender_ids = {m.sender_id for m in messages}
    reply_ids = {m.reply_to_id for m in messages if m.reply_to_id}

    profs = (
        await db.execute(
            select(EmployeeProfile).where(EmployeeProfile.user_id.in_(sender_ids))
        )
    ).scalars().all()
    prof_by_uid = {p.user_id: p for p in profs}

    reply_map: dict[uuid.UUID, dict[str, str]] = {}
    if reply_ids:
        reply_msgs = (
            await db.execute(select(Message).where(Message.id.in_(reply_ids)))
        ).scalars().all()
        r_uids = {rm.sender_id for rm in reply_msgs}
        r_profs = (
            await db.execute(
                select(EmployeeProfile).where(EmployeeProfile.user_id.in_(r_uids))
            )
        ).scalars().all()
        r_names = {p.user_id: p.full_name for p in r_profs}
        for rm in reply_msgs:
            reply_map[rm.id] = {
                "id": str(rm.id),
                "sender_name": r_names.get(rm.sender_id, "Employee"),
                "content": (
                    "Message deleted"
                    if rm.deleted_at
                    else (rm.content[:140] or f"[{rm.message_type}]")
                ),
            }

    pinned_rows = (
        await db.execute(
            select(PinnedMessage.message_id).where(
                PinnedMessage.conversation_id.in_(conv_ids),
                PinnedMessage.message_id.in_(msg_ids),
            )
        )
    ).scalars().all()
    pinned_set = set(pinned_rows)

    starred_rows = (
        await db.execute(
            select(SavedMessage.message_id).where(
                SavedMessage.user_id == viewer_id,
                SavedMessage.message_id.in_(msg_ids),
            )
        )
    ).scalars().all()
    starred_set = set(starred_rows)

    thread_counts_rows = (
        await db.execute(
            select(Message.thread_parent_id, func.count(Message.id))
            .where(
                Message.thread_parent_id.in_(msg_ids),
                Message.deleted_at.is_(None),
            )
            .group_by(Message.thread_parent_id)
        )
    ).all()
    thread_counts = {row[0]: int(row[1]) for row in thread_counts_rows if row[0]}

    # Load file records for attachments
    file_ids = {
        att.file_id for m in messages for att in m.attachments
    }
    file_map: dict[uuid.UUID, FileRecord] = {}
    if file_ids:
        f_rows = (
            await db.execute(select(FileRecord).where(FileRecord.id.in_(file_ids)))
        ).scalars().all()
        file_map = {f.id: f for f in f_rows}

    # Load polls & locations linked to messages
    polls_rows = (
        await db.execute(select(Poll).where(Poll.message_id.in_(msg_ids)))
    ).scalars().all()
    poll_by_mid = {p.message_id: p for p in polls_rows if p.message_id}

    loc_rows = (
        await db.execute(
            select(LocationShare).where(LocationShare.message_id.in_(msg_ids))
        )
    ).scalars().all()
    loc_by_mid = {ls.message_id: ls for ls in loc_rows if ls.message_id}

    out: list[dict[str, Any]] = []
    now = utc_now()
    for m in messages:
        sp = prof_by_uid.get(m.sender_id)
        is_deleted = m.deleted_at is not None

        # Reactions aggregation
        emoji_groups: dict[str, list[str]] = {}
        for rx in m.reactions:
            emoji_groups.setdefault(rx.emoji, []).append(str(rx.user_id))
        reactions_list = [
            {
                "emoji": emoji,
                "count": len(uids),
                "user_ids": uids,
                "reacted_by_me": str(viewer_id) in uids,
            }
            for emoji, uids in emoji_groups.items()
        ]

        # Delivery status
        other_receipts = [r for r in m.receipts if r.user_id != m.sender_id]
        if any(r.read_at is not None for r in other_receipts):
            delivery_status = "read"
        elif any(r.delivered_at is not None for r in other_receipts):
            delivery_status = "delivered"
        else:
            delivery_status = "sent"

        att_items: list[dict[str, Any]] = []
        if not is_deleted:
            for att in m.attachments:
                f_rec = file_map.get(att.file_id)
                if not f_rec or f_rec.deleted_at is not None:
                    continue
                att_items.append(
                    {
                        "id": str(att.id),
                        "file_id": str(f_rec.id),
                        "original_name": f_rec.original_name,
                        "mime_type": f_rec.mime_type,
                        "extension": f_rec.extension,
                        "size_bytes": f_rec.size_bytes,
                        "attachment_kind": att.attachment_kind,
                        "duration_seconds": att.duration_seconds,
                        "download_url": storage_service.generate_signed_url(
                            bucket=f_rec.bucket_name,
                            key=f_rec.storage_key,
                            original_name=f_rec.original_name,
                            inline=False,
                        ),
                        "preview_url": storage_service.generate_signed_url(
                            bucket=f_rec.bucket_name,
                            key=f_rec.storage_key,
                            original_name=f_rec.original_name,
                            inline=True,
                        ),
                    }
                )

        poll_obj = poll_by_mid.get(m.id)
        poll_data = (
            await serialize_poll_for_viewer(db, poll_obj, viewer_id)
            if (poll_obj and not is_deleted)
            else None
        )

        loc_obj = loc_by_mid.get(m.id)
        loc_data = None
        if loc_obj and not is_deleted:
            active_now = loc_obj.is_active and loc_obj.expires_at > now
            loc_data = {
                "id": str(loc_obj.id),
                "user_id": str(loc_obj.user_id),
                "user_name": sp.full_name if sp else "Employee",
                "conversation_id": str(loc_obj.conversation_id),
                "latitude": loc_obj.latitude,
                "longitude": loc_obj.longitude,
                "accuracy_meters": loc_obj.accuracy_meters,
                "label": loc_obj.label,
                "is_live": loc_obj.is_live,
                "is_active": active_now,
                "expires_at": loc_obj.expires_at.isoformat(),
            }

        out.append(
            {
                "id": str(m.id),
                "conversation_id": str(m.conversation_id),
                "sender_id": str(m.sender_id),
                "sender_name": sp.full_name if sp else "Employee",
                "sender_avatar": sp.avatar_url if sp else None,
                "sender_designation": sp.designation if sp else None,
                "reply_to_id": str(m.reply_to_id) if m.reply_to_id else None,
                "reply_preview": (
                    reply_map.get(m.reply_to_id) if m.reply_to_id else None
                ),
                "thread_parent_id": (
                    str(m.thread_parent_id) if m.thread_parent_id else None
                ),
                "thread_reply_count": thread_counts.get(m.id, 0),
                "forwarded_from_id": (
                    str(m.forwarded_from_id) if m.forwarded_from_id else None
                ),
                "client_msg_id": m.client_msg_id,
                "message_type": "deleted" if is_deleted else m.message_type,
                "content": "This message was deleted." if is_deleted else m.content,
                "metadata_json": {} if is_deleted else (m.metadata_json or {}),
                "is_announcement": m.is_announcement,
                "is_pinned": m.id in pinned_set,
                "is_starred": m.id in starred_set,
                "delivery_status": delivery_status,
                "attachments": att_items,
                "reactions": [] if is_deleted else reactions_list,
                "poll": poll_data,
                "location": loc_data,
                "edited_at": m.edited_at.isoformat() if m.edited_at else None,
                "deleted_at": m.deleted_at.isoformat() if m.deleted_at else None,
                "created_at": m.created_at.isoformat(),
            }
        )
    return out


async def _assert_member_and_can_post(
    db: AsyncSession,
    ctx: AuthContext,
    conv: Conversation,
    is_thread_comment: bool = False,
) -> ConversationMember:
    cm = (
        await db.execute(
            select(ConversationMember).where(
                ConversationMember.conversation_id == conv.id,
                ConversationMember.user_id == ctx.user.id,
            )
        )
    ).scalar_one_or_none()
    if cm is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You are not authorized to access this conversation.",
        )

    if conv.type == "direct":
        other_cm = (
            await db.execute(
                select(ConversationMember).where(
                    ConversationMember.conversation_id == conv.id,
                    ConversationMember.user_id != ctx.user.id,
                )
            )
        ).scalars().first()
        if other_cm:
            blocked = (
                await db.execute(
                    select(UserBlock).where(
                        or_(
                            (UserBlock.blocker_id == ctx.user.id)
                            & (UserBlock.blocked_id == other_cm.user_id),
                            (UserBlock.blocker_id == other_cm.user_id)
                            & (UserBlock.blocked_id == ctx.user.id),
                        )
                    )
                )
            ).scalar_one_or_none()
            if blocked:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Cannot send messages in a blocked direct conversation.",
                )

    elif conv.type == "group":
        grp = (
            await db.execute(
                select(Group).where(Group.conversation_id == conv.id)
            )
        ).scalar_one_or_none()
        if grp:
            gm = (
                await db.execute(
                    select(GroupMember).where(
                        GroupMember.group_id == grp.id,
                        GroupMember.user_id == ctx.user.id,
                    )
                )
            ).scalar_one_or_none()
            policy = grp.permission_policy or {}
            if (
                policy.get("who_can_send_messages") == "admins_only"
                and (not gm or gm.member_role not in ("owner", "admin"))
                and "super_admin" not in ctx.roles
            ):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Only group administrators can send messages in this group.",
                )

    elif conv.type == "channel":
        ch = (
            await db.execute(
                select(Channel).where(Channel.conversation_id == conv.id)
            )
        ).scalar_one_or_none()
        if ch:
            ch_m = (
                await db.execute(
                    select(ChannelMember).where(
                        ChannelMember.channel_id == ch.id,
                        ChannelMember.user_id == ctx.user.id,
                    )
                )
            ).scalar_one_or_none()
            if is_thread_comment:
                if not ch.comments_enabled:
                    raise HTTPException(
                        status_code=403,
                        detail="Comments are disabled on this channel.",
                    )
            elif ch.is_company_wide or ch.is_announcement_only:
                is_authorized_publisher = (
                    "super_admin" in ctx.roles
                    or (ch.is_company_wide and ctx.has_permission("channels:company_announce"))
                    or (
                        ch.category == "hr_announcements"
                        and ctx.has_permission("hr:announcements")
                    )
                    or (ch_m is not None and ch_m.channel_role in ("admin", "publisher"))
                )
                if ch.is_company_wide and not (
                    "super_admin" in ctx.roles
                    or ctx.has_permission("channels:company_announce")
                    or (ch_m is not None and ch_m.channel_role in ("admin", "publisher"))
                ):
                    is_authorized_publisher = False
                if not is_authorized_publisher:
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail="Only authorized publishers can post in this announcement channel.",
                    )
    return cm


@router.get("")
async def list_messages(
    conversation_id: uuid.UUID = Query(...),
    q: Optional[str] = Query(default=None, max_length=120),
    sender_id: Optional[uuid.UUID] = Query(default=None),
    date_from: Optional[datetime] = Query(default=None),
    date_to: Optional[datetime] = Query(default=None),
    attachment_kind: Optional[str] = Query(default=None),
    pinned_only: bool = Query(default=False),
    starred_only: bool = Query(default=False),
    thread_parent_id: Optional[uuid.UUID] = Query(default=None),
    before: Optional[datetime] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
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
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Unauthorized access to private conversation.",
        )

    stmt = (
        select(Message)
        .where(Message.conversation_id == conversation_id)
        .options(
            selectinload(Message.attachments),
            selectinload(Message.reactions),
            selectinload(Message.receipts),
        )
    )

    if cm.cleared_before_at:
        stmt = stmt.where(Message.created_at > cm.cleared_before_at)
    if thread_parent_id:
        stmt = stmt.where(Message.thread_parent_id == thread_parent_id)
    else:
        stmt = stmt.where(Message.thread_parent_id.is_(None))

    if q:
        stmt = stmt.where(
            Message.deleted_at.is_(None),
            Message.content.ilike(f"%{q.strip()}%"),
        )
    if sender_id:
        stmt = stmt.where(Message.sender_id == sender_id)
    if date_from:
        stmt = stmt.where(Message.created_at >= date_from)
    if date_to:
        stmt = stmt.where(Message.created_at <= date_to)
    if before:
        stmt = stmt.where(Message.created_at < before)
    if attachment_kind:
        stmt = stmt.join(
            MessageAttachment, MessageAttachment.message_id == Message.id
        ).where(MessageAttachment.attachment_kind == attachment_kind)
    if pinned_only:
        stmt = stmt.join(
            PinnedMessage, PinnedMessage.message_id == Message.id
        ).where(PinnedMessage.conversation_id == conversation_id)
    if starred_only:
        stmt = stmt.join(
            SavedMessage, SavedMessage.message_id == Message.id
        ).where(SavedMessage.user_id == ctx.user.id)

    rows = (
        await db.execute(stmt.order_by(Message.created_at.desc()).limit(limit))
    ).scalars().unique().all()

    ordered = list(reversed(rows))
    serialized = await serialize_messages_batch(db, ordered, ctx.user.id)
    return {
        "items": serialized,
        "has_more": len(rows) == limit,
        "next_before": ordered[0].created_at.isoformat() if ordered else None,
    }


@router.get("/starred")
async def list_my_starred_messages(
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    rows = (
        await db.execute(
            select(Message)
            .join(SavedMessage, SavedMessage.message_id == Message.id)
            .where(
                SavedMessage.user_id == ctx.user.id,
                Message.deleted_at.is_(None),
            )
            .options(
                selectinload(Message.attachments),
                selectinload(Message.reactions),
                selectinload(Message.receipts),
            )
            .order_by(SavedMessage.created_at.desc())
            .limit(100)
        )
    ).scalars().unique().all()
    return await serialize_messages_batch(db, list(rows), ctx.user.id)


@router.post("", status_code=status.HTTP_201_CREATED)
async def send_message(
    payload: SendMessageRequest,
    ctx: AuthContext = Depends(require_permissions("messages:send")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    conv = await db.get(Conversation, payload.conversation_id)
    if conv is None or conv.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Conversation not found.")

    await _assert_member_and_can_post(
        db,
        ctx,
        conv,
        is_thread_comment=payload.thread_parent_id is not None,
    )

    if not payload.content.strip() and not payload.attachment_file_ids:
        raise HTTPException(
            status_code=400, detail="Message content or attachment is required."
        )

    # Idempotency check via client_msg_id
    if payload.client_msg_id:
        existing_msg = (
            await db.execute(
                select(Message)
                .where(
                    Message.conversation_id == conv.id,
                    Message.sender_id == ctx.user.id,
                    Message.client_msg_id == payload.client_msg_id,
                )
                .options(
                    selectinload(Message.attachments),
                    selectinload(Message.reactions),
                    selectinload(Message.receipts),
                )
            )
        ).scalar_one_or_none()
        if existing_msg is not None:
            batch = await serialize_messages_batch(db, [existing_msg], ctx.user.id)
            return batch[0]

    is_ann = payload.is_announcement or (
        conv.type == "channel" and payload.message_type == "announcement"
    )
    msg = Message(
        conversation_id=conv.id,
        sender_id=ctx.user.id,
        reply_to_id=payload.reply_to_id,
        thread_parent_id=payload.thread_parent_id,
        client_msg_id=payload.client_msg_id,
        message_type=payload.message_type,
        content=payload.content.strip(),
        is_announcement=is_ann,
    )
    db.add(msg)
    await db.flush()

    for fid in payload.attachment_file_ids:
        f_rec = await db.get(FileRecord, fid)
        if f_rec is None or f_rec.deleted_at is not None:
            raise HTTPException(status_code=404, detail=f"Attachment {fid} not found.")
        if f_rec.uploader_id != ctx.user.id:
            raise HTTPException(
                status_code=403, detail="Cannot attach another user's private upload."
            )
        if f_rec.conversation_id is None:
            f_rec.conversation_id = conv.id
        kind = _infer_attachment_kind(
            f_rec.extension, f_rec.mime_type, payload.message_type
        )
        db.add(
            MessageAttachment(
                message_id=msg.id,
                file_id=f_rec.id,
                attachment_kind=kind,
                duration_seconds=(
                    payload.voice_duration_seconds if kind == "voice" else None
                ),
            )
        )

    now = utc_now()
    sender_name = (
        ctx.user.profile.full_name if ctx.user.profile else ctx.user.email
    )
    preview_body = (
        msg.content[:140]
        if msg.content
        else f"Shared a {payload.message_type} attachment"
    )
    conv.last_message_at = now
    conv.last_message_preview = f"{sender_name}: {preview_body}"[:280]

    members = (
        await db.execute(
            select(ConversationMember).where(
                ConversationMember.conversation_id == conv.id
            )
        )
    ).scalars().all()
    online_set = set(await ws_manager.get_online_user_ids())

    for m in members:
        if m.user_id == ctx.user.id:
            m.last_read_message_id = msg.id
            m.last_read_at = now
            continue
        m.unread_count = (m.unread_count or 0) + 1
        if str(m.user_id) in online_set:
            db.add(
                MessageReceipt(
                    message_id=msg.id,
                    user_id=m.user_id,
                    delivered_at=now,
                )
            )

    await db.flush()

    # Dispatch real-time notifications (mentions, replies, announcements, DMs/groups)
    mentioned_handles = {h.lower() for h in MENTION_REGEX.findall(msg.content)}
    member_uids = [m.user_id for m in members]
    member_users = (
        await db.execute(select(User).where(User.id.in_(member_uids)))
    ).scalars().all()
    email_prefix_by_uid = {
        u.id: u.email.split("@")[0].lower() for u in member_users
    }

    reply_target_sender: Optional[uuid.UUID] = None
    if payload.reply_to_id:
        parent_msg = await db.get(Message, payload.reply_to_id)
        if parent_msg:
            reply_target_sender = parent_msg.sender_id

    for m in members:
        if m.user_id == ctx.user.id or m.is_muted:
            continue
        handle = email_prefix_by_uid.get(m.user_id, "")
        if is_ann or conv.type == "channel":
            if is_ann:
                await dispatch_notification(
                    db,
                    recipient_id=m.user_id,
                    actor_id=ctx.user.id,
                    notif_type="announcement",
                    title=f"Official Announcement from {sender_name}",
                    body=preview_body,
                    dedupe_key=f"msg:{msg.id}:u:{m.user_id}",
                    payload={"conversation_id": str(conv.id), "message_id": str(msg.id)},
                )
            elif handle and handle in mentioned_handles:
                await dispatch_notification(
                    db,
                    recipient_id=m.user_id,
                    actor_id=ctx.user.id,
                    notif_type="mention",
                    title=f"{sender_name} mentioned you",
                    body=preview_body,
                    dedupe_key=f"msg:{msg.id}:u:{m.user_id}",
                    payload={"conversation_id": str(conv.id), "message_id": str(msg.id)},
                )
        elif handle and handle in mentioned_handles:
            await dispatch_notification(
                db,
                recipient_id=m.user_id,
                actor_id=ctx.user.id,
                notif_type="mention",
                title=f"{sender_name} mentioned you",
                body=preview_body,
                dedupe_key=f"msg:{msg.id}:u:{m.user_id}",
                payload={"conversation_id": str(conv.id), "message_id": str(msg.id)},
            )
        elif reply_target_sender == m.user_id:
            await dispatch_notification(
                db,
                recipient_id=m.user_id,
                actor_id=ctx.user.id,
                notif_type="reply",
                title=f"{sender_name} replied to your message",
                body=preview_body,
                dedupe_key=f"msg:{msg.id}:u:{m.user_id}",
                payload={"conversation_id": str(conv.id), "message_id": str(msg.id)},
            )
        else:
            await dispatch_notification(
                db,
                recipient_id=m.user_id,
                actor_id=ctx.user.id,
                notif_type="group_message" if conv.type == "group" else "message",
                title=f"New message from {sender_name}",
                body=preview_body,
                dedupe_key=f"msg:{msg.id}:u:{m.user_id}",
                payload={"conversation_id": str(conv.id), "message_id": str(msg.id)},
            )

    await db.commit()

    reloaded = (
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
    serialized = (await serialize_messages_batch(db, [reloaded], ctx.user.id))[0]

    await ws_manager.send_to_users(
        member_uids,
        "message:new",
        serialized,
    )
    return serialized


@router.patch("/{message_id}")
async def edit_message(
    message_id: uuid.UUID,
    payload: EditMessageRequest,
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    msg = (
        await db.execute(
            select(Message)
            .where(Message.id == message_id, Message.deleted_at.is_(None))
            .options(
                selectinload(Message.attachments),
                selectinload(Message.reactions),
                selectinload(Message.receipts),
            )
        )
    ).scalar_one_or_none()
    if msg is None:
        raise HTTPException(status_code=404, detail="Message not found.")
    if msg.sender_id != ctx.user.id:
        raise HTTPException(
            status_code=403, detail="You can only edit messages you sent."
        )

    msg.content = payload.content.strip()
    msg.edited_at = utc_now()
    await db.commit()

    serialized = (await serialize_messages_batch(db, [msg], ctx.user.id))[0]
    member_uids = (
        await db.execute(
            select(ConversationMember.user_id).where(
                ConversationMember.conversation_id == msg.conversation_id
            )
        )
    ).scalars().all()
    await ws_manager.send_to_users(list(member_uids), "message:updated", serialized)
    return serialized


@router.delete("/{message_id}")
async def delete_message(
    message_id: uuid.UUID,
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    msg = await db.get(Message, message_id)
    if msg is None or msg.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Message not found.")

    can_moderate = ctx.has_any_permission(
        "channels:moderate", "department:moderate", "platform:manage"
    )
    if msg.sender_id != ctx.user.id and not can_moderate:
        # Check if user is group owner/admin
        grp = (
            await db.execute(
                select(Group).where(Group.conversation_id == msg.conversation_id)
            )
        ).scalar_one_or_none()
        is_grp_admin = False
        if grp:
            gm = (
                await db.execute(
                    select(GroupMember).where(
                        GroupMember.group_id == grp.id,
                        GroupMember.user_id == ctx.user.id,
                    )
                )
            ).scalar_one_or_none()
            is_grp_admin = gm is not None and gm.member_role in ("owner", "admin")
        if not is_grp_admin:
            raise HTTPException(
                status_code=403, detail="Not permitted to delete this message."
            )

    msg.deleted_at = utc_now()
    await db.commit()

    member_uids = (
        await db.execute(
            select(ConversationMember.user_id).where(
                ConversationMember.conversation_id == msg.conversation_id
            )
        )
    ).scalars().all()
    event_data = {
        "id": str(msg.id),
        "conversation_id": str(msg.conversation_id),
        "deleted_at": msg.deleted_at.isoformat(),
    }
    await ws_manager.send_to_users(list(member_uids), "message:deleted", event_data)
    return event_data


@router.post("/{message_id}/forward", status_code=status.HTTP_201_CREATED)
async def forward_message(
    message_id: uuid.UUID,
    payload: ForwardMessageRequest,
    ctx: AuthContext = Depends(require_permissions("messages:send")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    src = (
        await db.execute(
            select(Message)
            .where(Message.id == message_id, Message.deleted_at.is_(None))
            .options(selectinload(Message.attachments))
        )
    ).scalar_one_or_none()
    if src is None:
        raise HTTPException(status_code=404, detail="Source message not found.")

    src_cm = (
        await db.execute(
            select(ConversationMember).where(
                ConversationMember.conversation_id == src.conversation_id,
                ConversationMember.user_id == ctx.user.id,
            )
        )
    ).scalar_one_or_none()
    if src_cm is None:
        raise HTTPException(status_code=403, detail="Cannot forward inaccessible message.")

    target_conv = await db.get(Conversation, payload.target_conversation_id)
    if target_conv is None:
        raise HTTPException(status_code=404, detail="Target conversation not found.")
    await _assert_member_and_can_post(db, ctx, target_conv)

    fwd = Message(
        conversation_id=target_conv.id,
        sender_id=ctx.user.id,
        forwarded_from_id=src.id,
        message_type=src.message_type if src.message_type != "poll" else "text",
        content=src.content,
    )
    db.add(fwd)
    await db.flush()

    for att in src.attachments:
        db.add(
            MessageAttachment(
                message_id=fwd.id,
                file_id=att.file_id,
                attachment_kind=att.attachment_kind,
                duration_seconds=att.duration_seconds,
            )
        )

    target_conv.last_message_at = utc_now()
    sender_name = ctx.user.profile.full_name if ctx.user.profile else ctx.user.email
    target_conv.last_message_preview = f"{sender_name} forwarded: {src.content[:120]}"[:280]
    await db.commit()

    reloaded = (
        await db.execute(
            select(Message)
            .where(Message.id == fwd.id)
            .options(
                selectinload(Message.attachments),
                selectinload(Message.reactions),
                selectinload(Message.receipts),
            )
        )
    ).scalar_one()
    serialized = (await serialize_messages_batch(db, [reloaded], ctx.user.id))[0]
    target_members = (
        await db.execute(
            select(ConversationMember.user_id).where(
                ConversationMember.conversation_id == target_conv.id
            )
        )
    ).scalars().all()
    await ws_manager.send_to_users(list(target_members), "message:new", serialized)
    return serialized


@router.post("/{message_id}/reactions")
async def toggle_reaction(
    message_id: uuid.UUID,
    payload: ReactionToggleRequest,
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    msg = await db.get(Message, message_id)
    if msg is None or msg.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Message not found.")

    cm = (
        await db.execute(
            select(ConversationMember).where(
                ConversationMember.conversation_id == msg.conversation_id,
                ConversationMember.user_id == ctx.user.id,
            )
        )
    ).scalar_one_or_none()
    if cm is None:
        raise HTTPException(status_code=403, detail="Not a conversation member.")

    existing = (
        await db.execute(
            select(MessageReaction).where(
                MessageReaction.message_id == message_id,
                MessageReaction.user_id == ctx.user.id,
                MessageReaction.emoji == payload.emoji,
            )
        )
    ).scalar_one_or_none()

    if existing:
        await db.delete(existing)
    else:
        db.add(
            MessageReaction(
                message_id=message_id,
                user_id=ctx.user.id,
                emoji=payload.emoji,
            )
        )
    await db.commit()

    reloaded = (
        await db.execute(
            select(Message)
            .where(Message.id == message_id)
            .options(
                selectinload(Message.attachments),
                selectinload(Message.reactions),
                selectinload(Message.receipts),
            )
        )
    ).scalar_one()
    serialized = (await serialize_messages_batch(db, [reloaded], ctx.user.id))[0]
    member_uids = (
        await db.execute(
            select(ConversationMember.user_id).where(
                ConversationMember.conversation_id == msg.conversation_id
            )
        )
    ).scalars().all()
    await ws_manager.send_to_users(list(member_uids), "message:updated", serialized)
    return serialized


@router.post("/{message_id}/pin")
async def pin_message(
    message_id: uuid.UUID,
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    msg = await db.get(Message, message_id)
    if msg is None or msg.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Message not found.")
    conv = await db.get(Conversation, msg.conversation_id)
    if conv is None:
        raise HTTPException(status_code=404, detail="Conversation not found.")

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
        if grp and (grp.permission_policy or {}).get("who_can_pin_messages") == "admins_only":
            gm = (
                await db.execute(
                    select(GroupMember).where(
                        GroupMember.group_id == grp.id,
                        GroupMember.user_id == ctx.user.id,
                    )
                )
            ).scalar_one_or_none()
            if (not gm or gm.member_role not in ("owner", "admin")) and not ctx.has_permission(
                "department:moderate"
            ):
                raise HTTPException(
                    status_code=403,
                    detail="Only group administrators can pin messages in this group.",
                )

    existing = (
        await db.execute(
            select(PinnedMessage).where(
                PinnedMessage.conversation_id == conv.id,
                PinnedMessage.message_id == msg.id,
            )
        )
    ).scalar_one_or_none()
    if not existing:
        db.add(
            PinnedMessage(
                conversation_id=conv.id,
                message_id=msg.id,
                pinned_by_id=ctx.user.id,
            )
        )
        await db.commit()
    return {"status": "pinned", "message_id": str(msg.id)}


@router.delete("/{message_id}/pin")
async def unpin_message(
    message_id: uuid.UUID,
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    msg = await db.get(Message, message_id)
    if msg is None:
        raise HTTPException(status_code=404, detail="Message not found.")
    await db.execute(
        delete(PinnedMessage).where(
            PinnedMessage.conversation_id == msg.conversation_id,
            PinnedMessage.message_id == message_id,
        )
    )
    await db.commit()
    return {"status": "unpinned", "message_id": str(message_id)}


@router.post("/{message_id}/star")
async def star_message(
    message_id: uuid.UUID,
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    msg = await db.get(Message, message_id)
    if msg is None or msg.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Message not found.")
    cm = (
        await db.execute(
            select(ConversationMember).where(
                ConversationMember.conversation_id == msg.conversation_id,
                ConversationMember.user_id == ctx.user.id,
            )
        )
    ).scalar_one_or_none()
    if cm is None:
        raise HTTPException(status_code=403, detail="Not a conversation member.")

    existing = (
        await db.execute(
            select(SavedMessage).where(
                SavedMessage.user_id == ctx.user.id,
                SavedMessage.message_id == message_id,
            )
        )
    ).scalar_one_or_none()
    if not existing:
        db.add(SavedMessage(user_id=ctx.user.id, message_id=message_id))
        await db.commit()
    return {"status": "starred"}


@router.delete("/{message_id}/star")
async def unstar_message(
    message_id: uuid.UUID,
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    await db.execute(
        delete(SavedMessage).where(
            SavedMessage.user_id == ctx.user.id,
            SavedMessage.message_id == message_id,
        )
    )
    await db.commit()
    return {"status": "unstarred"}


@router.post("/{message_id}/report", status_code=status.HTTP_201_CREATED)
async def report_message(
    message_id: uuid.UUID,
    payload: ReportMessageRequest,
    request: Request,
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    msg = await db.get(Message, message_id)
    if msg is None:
        raise HTTPException(status_code=404, detail="Message not found.")
    cm = (
        await db.execute(
            select(ConversationMember).where(
                ConversationMember.conversation_id == msg.conversation_id,
                ConversationMember.user_id == ctx.user.id,
            )
        )
    ).scalar_one_or_none()
    if cm is None:
        raise HTTPException(status_code=403, detail="Not a conversation member.")

    rep = MessageReport(
        message_id=message_id,
        reporter_id=ctx.user.id,
        reason=payload.reason.strip(),
        details=payload.details,
    )
    db.add(rep)
    await db.flush()
    await record_audit_log(
        db,
        actor_id=ctx.user.id,
        action="message.reported",
        target_type="message",
        target_id=str(message_id),
        severity="warning",
        metadata={"reason": payload.reason},
        request=request,
    )
    await db.commit()
    return {"id": str(rep.id), "status": rep.status}

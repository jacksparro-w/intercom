from datetime import datetime
from typing import Any, Optional
import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.files import serialize_file_record
from app.core.rbac import AuthContext, get_current_auth
from app.db.session import get_db
from app.models.collaboration import FileRecord, Meeting, MeetingParticipant
from app.models.identity import EmployeeProfile, User
from app.models.messaging import (
    Channel,
    ChannelMember,
    Conversation,
    ConversationMember,
    Message,
)

router = APIRouter(prefix="/api/search", tags=["Global Search"])


@router.get("")
async def global_search(
    q: str = Query(..., min_length=1, max_length=140),
    sender_id: Optional[uuid.UUID] = Query(default=None),
    department_id: Optional[uuid.UUID] = Query(default=None),
    file_type: Optional[str] = Query(default=None, max_length=24),
    conversation_id: Optional[uuid.UUID] = Query(default=None),
    date_from: Optional[datetime] = Query(default=None),
    date_to: Optional[datetime] = Query(default=None),
    limit: int = Query(default=15, ge=1, le=50),
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Permission-enforced global search across all 8 workspace entity types."""
    pattern = f"%{q.strip()}%"

    # Conversations strictly accessible by ctx.user.id
    my_conv_ids = set(
        (
            await db.execute(
                select(ConversationMember.conversation_id).where(
                    ConversationMember.user_id == ctx.user.id
                )
            )
        ).scalars().all()
    )

    if conversation_id:
        my_conv_ids = my_conv_ids & {conversation_id}

    # 1. Employees
    emp_stmt = (
        select(User)
        .join(EmployeeProfile, EmployeeProfile.user_id == User.id)
        .where(
            User.status == "active",
            User.deleted_at.is_(None),
            or_(
                EmployeeProfile.full_name.ilike(pattern),
                EmployeeProfile.employee_code.ilike(pattern),
                EmployeeProfile.designation.ilike(pattern),
                User.email.ilike(pattern),
            ),
        )
        .options(
            selectinload(User.profile).selectinload(EmployeeProfile.department)
        )
        .limit(limit)
    )
    if department_id:
        emp_stmt = emp_stmt.where(EmployeeProfile.department_id == department_id)
    emp_rows = (await db.execute(emp_stmt)).scalars().all()
    employees = [
        {
            "user_id": str(u.id),
            "full_name": u.profile.full_name,
            "employee_code": u.profile.employee_code,
            "designation": u.profile.designation,
            "department_name": (
                u.profile.department.name if u.profile.department else None
            ),
            "email": u.email,
        }
        for u in emp_rows
        if u.profile
    ]

    # 2, 3, 6. Direct Messages, Group Messages, and Announcements (strictly ACL-scoped!)
    direct_messages: list[dict[str, Any]] = []
    group_messages: list[dict[str, Any]] = []
    announcements: list[dict[str, Any]] = []

    if my_conv_ids:
        msg_stmt = (
            select(Message, Conversation.type)
            .join(Conversation, Conversation.id == Message.conversation_id)
            .where(
                Message.conversation_id.in_(my_conv_ids),
                Message.deleted_at.is_(None),
                Message.content.ilike(pattern),
            )
            .order_by(Message.created_at.desc())
            .limit(limit * 3)
        )
        if sender_id:
            msg_stmt = msg_stmt.where(Message.sender_id == sender_id)
        if date_from:
            msg_stmt = msg_stmt.where(Message.created_at >= date_from)
        if date_to:
            msg_stmt = msg_stmt.where(Message.created_at <= date_to)

        msg_rows = (await db.execute(msg_stmt)).all()
        s_uids = {m.sender_id for m, _ in msg_rows}
        s_profs = (
            await db.execute(
                select(EmployeeProfile).where(EmployeeProfile.user_id.in_(s_uids))
            )
        ).scalars().all()
        s_names = {p.user_id: p.full_name for p in s_profs}

        for m, c_type in msg_rows:
            entry = {
                "id": str(m.id),
                "conversation_id": str(m.conversation_id),
                "conversation_type": c_type,
                "sender_id": str(m.sender_id),
                "sender_name": s_names.get(m.sender_id, "Employee"),
                "content": m.content,
                "created_at": m.created_at.isoformat(),
            }
            if m.is_announcement or c_type == "channel":
                if len(announcements) < limit:
                    announcements.append(entry)
            elif c_type == "direct":
                if len(direct_messages) < limit:
                    direct_messages.append(entry)
            elif c_type == "group":
                if len(group_messages) < limit:
                    group_messages.append(entry)

    # 4. Channels (public + joined private only)
    my_ch_subq = select(ChannelMember.channel_id).where(
        ChannelMember.user_id == ctx.user.id
    )
    ch_stmt = (
        select(Channel)
        .where(
            Channel.deleted_at.is_(None),
            or_(Channel.is_private.is_(False), Channel.id.in_(my_ch_subq)),
            or_(
                Channel.name.ilike(pattern),
                Channel.slug.ilike(pattern),
                Channel.description.ilike(pattern),
            ),
        )
        .limit(limit)
    )
    if department_id:
        ch_stmt = ch_stmt.where(Channel.department_id == department_id)
    ch_rows = (await db.execute(ch_stmt)).scalars().all()
    channels = [
        {
            "id": str(ch.id),
            "conversation_id": str(ch.conversation_id),
            "name": ch.name,
            "slug": ch.slug,
            "category": ch.category,
            "description": ch.description,
        }
        for ch in ch_rows
    ]

    # 5. Documents & Shared Files (strictly ACL-scoped, never exposes private Pocket or outsider files)
    file_clauses = [
        FileRecord.uploader_id == ctx.user.id,
        FileRecord.visibility_scope == "company",
    ]
    if my_conv_ids:
        file_clauses.append(FileRecord.conversation_id.in_(my_conv_ids))

    f_stmt = (
        select(FileRecord)
        .where(
            FileRecord.deleted_at.is_(None),
            FileRecord.scan_status == "clean",
            FileRecord.visibility_scope != "pocket",
            FileRecord.original_name.ilike(pattern),
            or_(*file_clauses),
        )
        .order_by(FileRecord.created_at.desc())
        .limit(limit)
    )
    if file_type:
        f_stmt = f_stmt.where(
            FileRecord.extension == file_type.lower().lstrip(".")
        )
    if sender_id:
        f_stmt = f_stmt.where(FileRecord.uploader_id == sender_id)
    if date_from:
        f_stmt = f_stmt.where(FileRecord.created_at >= date_from)
    if date_to:
        f_stmt = f_stmt.where(FileRecord.created_at <= date_to)

    f_rows = (await db.execute(f_stmt)).scalars().all()
    files = [serialize_file_record(f) for f in f_rows]

    # 7. Meetings (invited, hosted, or organization-wide)
    my_mtg_subq = select(MeetingParticipant.meeting_id).where(
        MeetingParticipant.user_id == ctx.user.id
    )
    mtg_stmt = (
        select(Meeting)
        .where(
            Meeting.deleted_at.is_(None),
            or_(
                Meeting.host_id == ctx.user.id,
                Meeting.id.in_(my_mtg_subq),
                Meeting.access_level == "organization",
            ),
            or_(
                Meeting.title.ilike(pattern),
                Meeting.description.ilike(pattern),
                Meeting.meeting_code.ilike(pattern),
            ),
        )
        .order_by(Meeting.scheduled_start.desc())
        .limit(limit)
    )
    mtg_rows = (await db.execute(mtg_stmt)).scalars().all()
    meetings = [
        {
            "id": str(mt.id),
            "title": mt.title,
            "meeting_code": mt.meeting_code,
            "status": mt.status,
            "scheduled_start": mt.scheduled_start.isoformat(),
        }
        for mt in mtg_rows
    ]

    return {
        "query": q,
        "employees": employees,
        "direct_messages": direct_messages,
        "group_messages": group_messages,
        "channels": channels,
        "files": files,
        "announcements": announcements,
        "meetings": meetings,
    }

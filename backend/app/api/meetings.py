from datetime import datetime, timedelta
import secrets
from typing import Any, Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import get_settings
from app.core.rbac import AuthContext, get_current_auth, require_permissions
from app.core.security import utc_now
from app.db.session import get_db
from app.models.collaboration import Meeting, MeetingParticipant
from app.models.identity import EmployeeProfile
from app.models.messaging import Conversation, ConversationMember, Message
from app.services.audit import record_audit_log
from app.services.livekit_service import mint_livekit_token
from app.services.notification_service import dispatch_notification
from app.ws.manager import ws_manager

router = APIRouter(prefix="/api/meetings", tags=["Meetings"])


class CreateMeetingRequest(BaseModel):
    title: str = Field(..., min_length=2, max_length=200)
    description: Optional[str] = Field(default=None, max_length=1000)
    is_instant: bool = False
    scheduled_start: Optional[datetime] = None
    scheduled_end: Optional[datetime] = None
    invitee_ids: list[uuid.UUID] = Field(default_factory=list)
    waiting_room_enabled: bool = False
    allow_screen_share: bool = True
    access_level: str = Field(default="organization")  # invited_only | organization


class HostControlRequest(BaseModel):
    action: str  # mute_participant | remove_participant | start_recording | stop_recording | end_meeting
    target_user_id: Optional[uuid.UUID] = None


async def _serialize_meeting(
    db: AsyncSession, mtg: Meeting, viewer_id: uuid.UUID
) -> dict[str, Any]:
    settings = get_settings()
    uids = {mtg.host_id} | {p.user_id for p in mtg.participants}
    profs = (
        await db.execute(
            select(EmployeeProfile).where(EmployeeProfile.user_id.in_(uids))
        )
    ).scalars().all()
    prof_map = {p.user_id: p for p in profs}

    my_p = next((p for p in mtg.participants if p.user_id == viewer_id), None)

    return {
        "id": str(mtg.id),
        "host_id": str(mtg.host_id),
        "host_name": (
            prof_map[mtg.host_id].full_name
            if mtg.host_id in prof_map
            else "Host"
        ),
        "conversation_id": str(mtg.conversation_id)
        if mtg.conversation_id
        else None,
        "title": mtg.title,
        "description": mtg.description,
        "meeting_code": mtg.meeting_code,
        "join_url": f"{settings.frontend_origin}/?meeting={mtg.meeting_code}",
        "livekit_room": mtg.livekit_room,
        "status": mtg.status,
        "is_instant": mtg.is_instant,
        "waiting_room_enabled": mtg.waiting_room_enabled,
        "allow_screen_share": mtg.allow_screen_share,
        "recording_enabled": mtg.recording_enabled,
        "access_level": mtg.access_level,
        "scheduled_start": mtg.scheduled_start.isoformat(),
        "scheduled_end": mtg.scheduled_end.isoformat(),
        "my_role": my_p.role if my_p else None,
        "my_admission_status": my_p.admission_status if my_p else None,
        "participants": [
            {
                "user_id": str(mp.user_id),
                "full_name": (
                    prof_map[mp.user_id].full_name
                    if mp.user_id in prof_map
                    else "Employee"
                ),
                "designation": (
                    prof_map[mp.user_id].designation
                    if mp.user_id in prof_map
                    else ""
                ),
                "role": mp.role,
                "rsvp_status": mp.rsvp_status,
                "admission_status": mp.admission_status,
                "is_muted_by_host": mp.is_muted_by_host,
            }
            for mp in mtg.participants
        ],
    }


@router.get("")
async def list_meetings(
    include_ended: bool = True,
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    my_mtg_subq = select(MeetingParticipant.meeting_id).where(
        MeetingParticipant.user_id == ctx.user.id
    )
    stmt = (
        select(Meeting)
        .where(
            Meeting.deleted_at.is_(None),
            or_(
                Meeting.host_id == ctx.user.id,
                Meeting.id.in_(my_mtg_subq),
                Meeting.access_level == "organization",
            ),
        )
        .options(selectinload(Meeting.participants))
        .order_by(Meeting.scheduled_start.desc())
        .limit(60)
    )
    if not include_ended:
        stmt = stmt.where(Meeting.status.in_(["scheduled", "live"]))

    rows = (await db.execute(stmt)).scalars().all()
    return [await _serialize_meeting(db, m, ctx.user.id) for m in rows]


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_meeting(
    payload: CreateMeetingRequest,
    request: Request,
    ctx: AuthContext = Depends(require_permissions("meetings:schedule")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    if payload.access_level not in {"invited_only", "organization"}:
        raise HTTPException(status_code=400, detail="Invalid access_level.")

    now = utc_now()
    start_dt = payload.scheduled_start or now
    end_dt = payload.scheduled_end or (start_dt + timedelta(hours=1))
    if end_dt <= start_dt:
        raise HTTPException(
            status_code=400, detail="Meeting end time must be after start time."
        )

    code = f"SGZ-{secrets.token_hex(2).upper()}-{secrets.token_hex(2).upper()}"
    room = f"mtg-{code.lower()}-{uuid.uuid4().hex[:6]}"

    conv = Conversation(
        type="meeting",
        created_by_id=ctx.user.id,
        last_message_at=now,
        last_message_preview=f"In-meeting chat for {payload.title.strip()}",
    )
    db.add(conv)
    await db.flush()

    mtg = Meeting(
        host_id=ctx.user.id,
        conversation_id=conv.id,
        title=payload.title.strip(),
        description=payload.description,
        meeting_code=code,
        livekit_room=room,
        status="live" if payload.is_instant else "scheduled",
        is_instant=payload.is_instant,
        waiting_room_enabled=payload.waiting_room_enabled,
        allow_screen_share=payload.allow_screen_share,
        access_level=payload.access_level,
        scheduled_start=start_dt,
        scheduled_end=end_dt,
    )
    db.add(mtg)
    await db.flush()

    all_participants = {ctx.user.id} | set(payload.invitee_ids)
    host_name = ctx.user.profile.full_name if ctx.user.profile else ctx.user.email

    for uid in all_participants:
        is_host = uid == ctx.user.id
        db.add(
            MeetingParticipant(
                meeting_id=mtg.id,
                user_id=uid,
                role="host" if is_host else "attendee",
                rsvp_status="accepted" if is_host else "invited",
                admission_status=(
                    "admitted"
                    if (is_host or not payload.waiting_room_enabled)
                    else "waiting"
                ),
            )
        )
        db.add(ConversationMember(conversation_id=conv.id, user_id=uid))
        if not is_host:
            await dispatch_notification(
                db,
                recipient_id=uid,
                actor_id=ctx.user.id,
                notif_type="meeting_invite",
                title=f"Meeting invitation: {mtg.title}",
                body=f"Hosted by {host_name} · Code {code}",
                dedupe_key=f"mtg_inv:{mtg.id}:{uid}",
                payload={
                    "meeting_id": str(mtg.id),
                    "meeting_code": code,
                },
            )

    await record_audit_log(
        db,
        actor_id=ctx.user.id,
        action="meeting.created",
        target_type="meeting",
        target_id=str(mtg.id),
        metadata={"code": code, "instant": payload.is_instant},
        request=request,
    )
    await db.commit()

    reloaded = (
        await db.execute(
            select(Meeting)
            .where(Meeting.id == mtg.id)
            .options(selectinload(Meeting.participants))
        )
    ).scalar_one()
    return await _serialize_meeting(db, reloaded, ctx.user.id)


@router.get("/code/{meeting_code}")
async def get_meeting_by_code(
    meeting_code: str,
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    mtg = (
        await db.execute(
            select(Meeting)
            .where(
                Meeting.meeting_code == meeting_code.strip().upper(),
                Meeting.deleted_at.is_(None),
            )
            .options(selectinload(Meeting.participants))
        )
    ).scalar_one_or_none()
    if mtg is None:
        raise HTTPException(status_code=404, detail="Meeting link not found.")
    return await _serialize_meeting(db, mtg, ctx.user.id)


@router.post("/{meeting_id}/join")
async def join_meeting(
    meeting_id: uuid.UUID,
    ctx: AuthContext = Depends(require_permissions("meetings:join")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    mtg = (
        await db.execute(
            select(Meeting)
            .where(Meeting.id == meeting_id, Meeting.deleted_at.is_(None))
            .options(selectinload(Meeting.participants))
        )
    ).scalar_one_or_none()
    if mtg is None:
        raise HTTPException(status_code=404, detail="Meeting not found.")
    if mtg.status in ("ended", "cancelled"):
        raise HTTPException(status_code=400, detail="This meeting has ended.")

    my_mp = next((p for p in mtg.participants if p.user_id == ctx.user.id), None)
    if my_mp is None:
        if mtg.access_level == "invited_only" and "super_admin" not in ctx.roles:
            raise HTTPException(
                status_code=403,
                detail="This meeting is restricted to invited participants.",
            )
        my_mp = MeetingParticipant(
            meeting_id=mtg.id,
            user_id=ctx.user.id,
            role="attendee",
            rsvp_status="accepted",
            admission_status=(
                "waiting" if mtg.waiting_room_enabled else "admitted"
            ),
        )
        db.add(my_mp)
        if mtg.conversation_id:
            exists_cm = (
                await db.execute(
                    select(ConversationMember).where(
                        ConversationMember.conversation_id == mtg.conversation_id,
                        ConversationMember.user_id == ctx.user.id,
                    )
                )
            ).scalar_one_or_none()
            if not exists_cm:
                db.add(
                    ConversationMember(
                        conversation_id=mtg.conversation_id,
                        user_id=ctx.user.id,
                    )
                )
        await db.commit()
        await db.refresh(mtg)

    if my_mp.admission_status == "removed" or my_mp.admission_status == "denied":
        raise HTTPException(
            status_code=403, detail="Host denied or removed access to this meeting."
        )

    display_name = (
        ctx.user.profile.full_name if ctx.user.profile else ctx.user.email
    )
    if (
        mtg.waiting_room_enabled
        and my_mp.role == "attendee"
        and my_mp.admission_status == "waiting"
    ):
        await dispatch_notification(
            db,
            recipient_id=mtg.host_id,
            actor_id=ctx.user.id,
            notif_type="meeting_reminder",
            title=f"{display_name} is in the waiting room",
            body=f"Admit or deny in {mtg.title}",
            payload={"meeting_id": str(mtg.id), "user_id": str(ctx.user.id)},
        )
        await db.commit()
        return {
            "status": "waiting_room",
            "meeting": await _serialize_meeting(db, mtg, ctx.user.id),
            "token": None,
        }

    now = utc_now()
    my_mp.joined_at = now
    if mtg.status == "scheduled":
        mtg.status = "live"
    await db.commit()

    is_host = my_mp.role in ("host", "cohost")
    token = mint_livekit_token(
        user_id=ctx.user.id,
        display_name=display_name,
        room_name=mtg.livekit_room,
        is_admin=is_host,
        can_publish=not my_mp.is_muted_by_host or is_host,
        ttl_minutes=120,
    )
    settings = get_settings()
    return {
        "status": "joined",
        "meeting": await _serialize_meeting(db, mtg, ctx.user.id),
        "token": token,
        "livekit_ws_url": settings.livekit_ws_url,
    }


@router.post("/{meeting_id}/admit/{target_user_id}")
async def admit_from_waiting_room(
    meeting_id: uuid.UUID,
    target_user_id: uuid.UUID,
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    mtg = (
        await db.execute(
            select(Meeting)
            .where(Meeting.id == meeting_id)
            .options(selectinload(Meeting.participants))
        )
    ).scalar_one_or_none()
    if mtg is None:
        raise HTTPException(status_code=404, detail="Meeting not found.")
    if mtg.host_id != ctx.user.id and "super_admin" not in ctx.roles:
        raise HTTPException(status_code=403, detail="Only the meeting host can admit attendees.")

    mp = next((p for p in mtg.participants if p.user_id == target_user_id), None)
    if mp is None:
        raise HTTPException(status_code=404, detail="Participant not found.")
    mp.admission_status = "admitted"
    await dispatch_notification(
        db,
        recipient_id=target_user_id,
        actor_id=ctx.user.id,
        notif_type="meeting_invite",
        title=f"Admitted to {mtg.title}",
        body="You can now enter the meeting room.",
        payload={"meeting_id": str(mtg.id)},
    )
    await db.commit()
    return await _serialize_meeting(db, mtg, ctx.user.id)


@router.post("/{meeting_id}/host-control")
async def meeting_host_control(
    meeting_id: uuid.UUID,
    payload: HostControlRequest,
    request: Request,
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    mtg = (
        await db.execute(
            select(Meeting)
            .where(Meeting.id == meeting_id)
            .options(selectinload(Meeting.participants))
        )
    ).scalar_one_or_none()
    if mtg is None:
        raise HTTPException(status_code=404, detail="Meeting not found.")

    my_mp = next((p for p in mtg.participants if p.user_id == ctx.user.id), None)
    if (not my_mp or my_mp.role not in ("host", "cohost")) and "super_admin" not in ctx.roles:
        raise HTTPException(status_code=403, detail="Host privileges required.")

    if payload.action == "mute_participant" and payload.target_user_id:
        tp = next(
            (p for p in mtg.participants if p.user_id == payload.target_user_id),
            None,
        )
        if tp:
            tp.is_muted_by_host = True

    elif payload.action == "remove_participant" and payload.target_user_id:
        tp = next(
            (p for p in mtg.participants if p.user_id == payload.target_user_id),
            None,
        )
        if tp and tp.user_id != mtg.host_id:
            tp.admission_status = "removed"

    elif payload.action == "start_recording":
        if not ctx.has_permission("meetings:record"):
            raise HTTPException(
                status_code=403,
                detail="Permission 'meetings:record' is required to record meetings.",
            )
        mtg.recording_enabled = True
        mtg.recording_notified = True
        # Notify all participants transparently in meeting chat + notifications
        if mtg.conversation_id:
            db.add(
                Message(
                    conversation_id=mtg.conversation_id,
                    sender_id=ctx.user.id,
                    message_type="system",
                    content="⚠️ Recording started by host. All participants have been notified.",
                )
            )
        for p in mtg.participants:
            if p.user_id != ctx.user.id:
                await dispatch_notification(
                    db,
                    recipient_id=p.user_id,
                    actor_id=ctx.user.id,
                    notif_type="meeting_reminder",
                    title=f"Recording started in {mtg.title}",
                    body="This meeting is now being recorded.",
                    payload={"meeting_id": str(mtg.id)},
                )
        await record_audit_log(
            db,
            actor_id=ctx.user.id,
            action="meeting.recording_started",
            target_type="meeting",
            target_id=str(mtg.id),
            severity="warning",
            request=request,
        )

    elif payload.action == "stop_recording":
        mtg.recording_enabled = False

    elif payload.action == "end_meeting":
        mtg.status = "ended"
        await ws_manager.send_to_users(
            [p.user_id for p in mtg.participants],
            "call:ended",
            {"meeting_id": str(mtg.id)},
        )
    else:
        raise HTTPException(status_code=400, detail="Unsupported host action.")

    await db.commit()
    return await _serialize_meeting(db, mtg, ctx.user.id)

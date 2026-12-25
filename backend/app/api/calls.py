from typing import Any
import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import get_settings
from app.core.rbac import AuthContext, get_current_auth, require_permissions
from app.core.security import utc_now
from app.db.session import get_db
from app.models.collaboration import Call, CallParticipant
from app.models.identity import EmployeeProfile, User, UserBlock
from app.models.messaging import Conversation, ConversationMember
from app.services.livekit_service import mint_livekit_token
from app.services.notification_service import dispatch_notification
from app.ws.manager import ws_manager

router = APIRouter(prefix="/api/calls", tags=["Voice & Video Calling"])


class StartCallRequest(BaseModel):
    conversation_id: uuid.UUID
    call_type: str = "audio"  # audio | video


async def _serialize_call(db: AsyncSession, call: Call) -> dict[str, Any]:
    uids = {call.initiator_id} | {p.user_id for p in call.participants}
    profs = (
        await db.execute(
            select(EmployeeProfile).where(EmployeeProfile.user_id.in_(uids))
        )
    ).scalars().all()
    names = {p.user_id: p.full_name for p in profs}

    return {
        "id": str(call.id),
        "conversation_id": str(call.conversation_id),
        "initiator_id": str(call.initiator_id),
        "initiator_name": names.get(call.initiator_id, "Employee"),
        "call_type": call.call_type,
        "is_group_call": call.is_group_call,
        "livekit_room": call.livekit_room,
        "status": call.status,
        "started_at": call.started_at.isoformat() if call.started_at else None,
        "ended_at": call.ended_at.isoformat() if call.ended_at else None,
        "duration_seconds": call.duration_seconds,
        "created_at": call.created_at.isoformat(),
        "participants": [
            {
                "user_id": str(cp.user_id),
                "full_name": names.get(cp.user_id, "Employee"),
                "state": cp.state,
            }
            for cp in call.participants
        ],
    }


@router.get("")
async def list_call_history(
    missed_only: bool = False,
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    my_calls_subq = select(CallParticipant.call_id).where(
        CallParticipant.user_id == ctx.user.id
    )
    stmt = (
        select(Call)
        .where(Call.id.in_(my_calls_subq))
        .options(selectinload(Call.participants))
        .order_by(Call.created_at.desc())
        .limit(80)
    )
    if missed_only:
        stmt = stmt.where(Call.status == "missed")

    calls = (await db.execute(stmt)).scalars().all()
    return [await _serialize_call(db, c) for c in calls]


@router.post("/start", status_code=status.HTTP_201_CREATED)
async def start_call(
    payload: StartCallRequest,
    ctx: AuthContext = Depends(require_permissions("calls:participate")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    if payload.call_type not in {"audio", "video"}:
        raise HTTPException(status_code=400, detail="call_type must be 'audio' or 'video'.")

    conv = await db.get(Conversation, payload.conversation_id)
    if conv is None or conv.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    if conv.type not in ("direct", "group"):
        raise HTTPException(
            status_code=400, detail="Direct calls are supported in direct and group chats."
        )

    members = (
        await db.execute(
            select(ConversationMember).where(
                ConversationMember.conversation_id == conv.id
            )
        )
    ).scalars().all()
    member_uids = [m.user_id for m in members]
    if ctx.user.id not in member_uids:
        raise HTTPException(status_code=403, detail="Not a conversation member.")

    if conv.type == "direct":
        peers = [uid for uid in member_uids if uid != ctx.user.id]
        if peers:
            peer = await db.get(User, peers[0])
            if peer and not (peer.privacy_settings or {}).get(
                "allow_direct_calls", True
            ):
                raise HTTPException(
                    status_code=403,
                    detail="This colleague has disabled direct incoming calls in privacy settings.",
                )
            blocked = (
                await db.execute(
                    select(UserBlock).where(
                        or_(
                            (UserBlock.blocker_id == ctx.user.id)
                            & (UserBlock.blocked_id == peers[0]),
                            (UserBlock.blocker_id == peers[0])
                            & (UserBlock.blocked_id == ctx.user.id),
                        )
                    )
                )
            ).scalar_one_or_none()
            if blocked:
                raise HTTPException(status_code=403, detail="Cannot call a blocked account.")

    now = utc_now()
    room_name = f"call-{uuid.uuid4().hex[:14]}"
    call = Call(
        conversation_id=conv.id,
        initiator_id=ctx.user.id,
        call_type=payload.call_type,
        is_group_call=(conv.type == "group" or len(member_uids) > 2),
        livekit_room=room_name,
        status="active" if conv.type == "group" else "ringing",
        started_at=now if conv.type == "group" else None,
    )
    db.add(call)
    await db.flush()

    for uid in member_uids:
        is_init = uid == ctx.user.id
        db.add(
            CallParticipant(
                call_id=call.id,
                user_id=uid,
                state="joined" if is_init else "invited",
                joined_at=now if is_init else None,
                is_camera_on=(payload.call_type == "video" and is_init),
            )
        )

    initiator_name = (
        ctx.user.profile.full_name if ctx.user.profile else ctx.user.email
    )
    targets = [uid for uid in member_uids if uid != ctx.user.id]
    for target_uid in targets:
        await dispatch_notification(
            db,
            recipient_id=target_uid,
            actor_id=ctx.user.id,
            notif_type="incoming_call",
            title=f"Incoming {payload.call_type} call from {initiator_name}",
            body="Accept or decline in Sagittariuz Connect.",
            dedupe_key=f"call_in:{call.id}:{target_uid}",
            payload={
                "call_id": str(call.id),
                "conversation_id": str(conv.id),
                "call_type": payload.call_type,
            },
        )

    await db.commit()

    await ws_manager.send_to_users(
        targets,
        "call:incoming",
        {
            "call_id": str(call.id),
            "conversation_id": str(conv.id),
            "initiator_id": str(ctx.user.id),
            "initiator_name": initiator_name,
            "call_type": payload.call_type,
            "is_group_call": call.is_group_call,
        },
    )

    reloaded = (
        await db.execute(
            select(Call)
            .where(Call.id == call.id)
            .options(selectinload(Call.participants))
        )
    ).scalar_one()
    token = mint_livekit_token(
        user_id=ctx.user.id,
        display_name=initiator_name,
        room_name=room_name,
        is_admin=True,
        ttl_minutes=20,
    )
    settings = get_settings()
    return {
        "call": await _serialize_call(db, reloaded),
        "token": token,
        "livekit_ws_url": settings.livekit_ws_url,
    }


@router.post("/{call_id}/accept")
async def accept_call(
    call_id: uuid.UUID,
    ctx: AuthContext = Depends(require_permissions("calls:participate")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    call = (
        await db.execute(
            select(Call)
            .where(Call.id == call_id)
            .options(selectinload(Call.participants))
        )
    ).scalar_one_or_none()
    if call is None:
        raise HTTPException(status_code=404, detail="Call not found.")
    if call.status in ("ended", "missed", "rejected"):
        raise HTTPException(status_code=400, detail="This call has already ended.")

    my_cp = next((p for p in call.participants if p.user_id == ctx.user.id), None)
    if my_cp is None:
        raise HTTPException(status_code=403, detail="You were not invited to this call.")

    now = utc_now()
    my_cp.state = "joined"
    my_cp.joined_at = now
    if call.status == "ringing":
        call.status = "active"
        call.started_at = now

    await db.commit()

    display_name = (
        ctx.user.profile.full_name if ctx.user.profile else ctx.user.email
    )
    token = mint_livekit_token(
        user_id=ctx.user.id,
        display_name=display_name,
        room_name=call.livekit_room,
        is_admin=(call.initiator_id == ctx.user.id),
        ttl_minutes=20,
    )
    settings = get_settings()
    return {
        "call": await _serialize_call(db, call),
        "token": token,
        "livekit_ws_url": settings.livekit_ws_url,
    }


@router.post("/{call_id}/reject")
async def reject_call(
    call_id: uuid.UUID,
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    call = (
        await db.execute(
            select(Call)
            .where(Call.id == call_id)
            .options(selectinload(Call.participants))
        )
    ).scalar_one_or_none()
    if call is None:
        raise HTTPException(status_code=404, detail="Call not found.")

    my_cp = next((p for p in call.participants if p.user_id == ctx.user.id), None)
    if my_cp is None:
        raise HTTPException(status_code=403, detail="Not a call participant.")

    now = utc_now()
    my_cp.state = "rejected"
    my_cp.left_at = now

    if not call.is_group_call:
        call.status = "rejected"
        call.ended_at = now
        await ws_manager.send_to_users(
            [p.user_id for p in call.participants],
            "call:ended",
            {"call_id": str(call.id), "reason": "rejected"},
        )

    await db.commit()
    return await _serialize_call(db, call)


@router.post("/{call_id}/end")
async def end_call(
    call_id: uuid.UUID,
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    call = (
        await db.execute(
            select(Call)
            .where(Call.id == call_id)
            .options(selectinload(Call.participants))
        )
    ).scalar_one_or_none()
    if call is None:
        raise HTTPException(status_code=404, detail="Call not found.")

    my_cp = next((p for p in call.participants if p.user_id == ctx.user.id), None)
    if my_cp is None:
        raise HTTPException(status_code=403, detail="Not a call participant.")

    now = utc_now()
    my_cp.left_at = now

    was_unanswered = call.status == "ringing"
    call.status = "missed" if was_unanswered else "ended"
    call.ended_at = now
    if call.started_at:
        call.duration_seconds = max(
            int((now - call.started_at).total_seconds()), 0
        )

    initiator_name = (
        ctx.user.profile.full_name if ctx.user.profile else ctx.user.email
    )
    if was_unanswered:
        for cp in call.participants:
            if cp.user_id != call.initiator_id and cp.state == "invited":
                cp.state = "missed"
                await dispatch_notification(
                    db,
                    recipient_id=cp.user_id,
                    actor_id=call.initiator_id,
                    notif_type="missed_call",
                    title=f"Missed {call.call_type} call",
                    body=f"You missed a call from {initiator_name}.",
                    dedupe_key=f"missed:{call.id}:{cp.user_id}",
                    payload={"call_id": str(call.id)},
                )

    await db.commit()

    await ws_manager.send_to_users(
        [p.user_id for p in call.participants],
        "call:ended",
        {
            "call_id": str(call.id),
            "status": call.status,
            "duration_seconds": call.duration_seconds,
        },
    )
    return await _serialize_call(db, call)

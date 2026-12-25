from datetime import timedelta
from typing import Any, Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.messages import serialize_messages_batch
from app.core.rbac import AuthContext, get_current_auth, require_permissions
from app.core.security import utc_now
from app.db.session import get_db
from app.models.collaboration import LocationShare
from app.models.identity import EmployeeProfile
from app.models.messaging import Conversation, ConversationMember, Message
from app.ws.manager import ws_manager

router = APIRouter(prefix="/api/location", tags=["Live Location Sharing"])


class ShareLocationRequest(BaseModel):
    conversation_id: uuid.UUID
    latitude: float = Field(..., ge=-90.0, le=90.0)
    longitude: float = Field(..., ge=-180.0, le=180.0)
    accuracy_meters: Optional[float] = Field(default=None, ge=0.0)
    label: Optional[str] = Field(default=None, max_length=160)
    is_live: bool = False
    duration_minutes: int = Field(default=30, ge=5, le=480)


class UpdateLiveCoordinatesRequest(BaseModel):
    latitude: float = Field(..., ge=-90.0, le=90.0)
    longitude: float = Field(..., ge=-180.0, le=180.0)
    accuracy_meters: Optional[float] = Field(default=None, ge=0.0)


@router.post("/share", status_code=status.HTTP_201_CREATED)
async def share_location(
    payload: ShareLocationRequest,
    ctx: AuthContext = Depends(require_permissions("location:share")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    conv = await db.get(Conversation, payload.conversation_id)
    if conv is None or conv.deleted_at is not None:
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

    now = utc_now()
    ttl_mins = payload.duration_minutes if payload.is_live else 1440
    expires_at = now + timedelta(minutes=ttl_mins)

    label_str = payload.label or (
        f"Live location ({payload.duration_minutes}m)"
        if payload.is_live
        else "Current location"
    )
    msg = Message(
        conversation_id=conv.id,
        sender_id=ctx.user.id,
        message_type="location",
        content=f"📍 {label_str}",
    )
    db.add(msg)
    await db.flush()

    loc = LocationShare(
        user_id=ctx.user.id,
        conversation_id=conv.id,
        message_id=msg.id,
        latitude=payload.latitude,
        longitude=payload.longitude,
        accuracy_meters=payload.accuracy_meters,
        label=label_str,
        is_live=payload.is_live,
        is_active=True,
        expires_at=expires_at,
    )
    db.add(loc)

    sender_name = ctx.user.profile.full_name if ctx.user.profile else ctx.user.email
    conv.last_message_at = now
    conv.last_message_preview = f"{sender_name} shared location: {label_str}"[:280]
    await db.commit()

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
    serialized = (
        await serialize_messages_batch(db, [reloaded_msg], ctx.user.id)
    )[0]
    member_uids = (
        await db.execute(
            select(ConversationMember.user_id).where(
                ConversationMember.conversation_id == conv.id
            )
        )
    ).scalars().all()
    await ws_manager.send_to_users(list(member_uids), "message:new", serialized)

    return {
        "id": str(loc.id),
        "message_id": str(msg.id),
        "latitude": loc.latitude,
        "longitude": loc.longitude,
        "label": loc.label,
        "is_live": loc.is_live,
        "is_active": loc.is_active,
        "expires_at": loc.expires_at.isoformat(),
    }


@router.patch("/{share_id}")
async def update_live_location(
    share_id: uuid.UUID,
    payload: UpdateLiveCoordinatesRequest,
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    loc = await db.get(LocationShare, share_id)
    if loc is None:
        raise HTTPException(status_code=404, detail="Location session not found.")
    if loc.user_id != ctx.user.id:
        raise HTTPException(status_code=403, detail="Only the sharer can update coordinates.")
    if not loc.is_active or loc.expires_at <= utc_now():
        loc.is_active = False
        await db.commit()
        raise HTTPException(status_code=400, detail="Location sharing session has expired.")

    loc.latitude = payload.latitude
    loc.longitude = payload.longitude
    loc.accuracy_meters = payload.accuracy_meters
    await db.commit()
    return {
        "id": str(loc.id),
        "latitude": loc.latitude,
        "longitude": loc.longitude,
        "is_active": loc.is_active,
    }


@router.post("/{share_id}/stop")
async def stop_location_sharing(
    share_id: uuid.UUID,
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    loc = await db.get(LocationShare, share_id)
    if loc is None:
        raise HTTPException(status_code=404, detail="Location session not found.")
    if loc.user_id != ctx.user.id:
        raise HTTPException(status_code=403, detail="Only the sharer can stop location sharing.")

    loc.is_active = False
    loc.stopped_at = utc_now()
    await db.commit()

    member_uids = (
        await db.execute(
            select(ConversationMember.user_id).where(
                ConversationMember.conversation_id == loc.conversation_id
            )
        )
    ).scalars().all()
    if loc.message_id:
        msg = (
            await db.execute(
                select(Message)
                .where(Message.id == loc.message_id)
                .options(
                    selectinload(Message.attachments),
                    selectinload(Message.reactions),
                    selectinload(Message.receipts),
                )
            )
        ).scalar_one_or_none()
        if msg:
            serialized = (await serialize_messages_batch(db, [msg], ctx.user.id))[0]
            await ws_manager.send_to_users(
                list(member_uids), "message:updated", serialized
            )

    return {"id": str(loc.id), "is_active": False}


@router.get("/conversation/{conversation_id}")
async def list_active_conversation_locations(
    conversation_id: uuid.UUID,
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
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

    now = utc_now()
    rows = (
        await db.execute(
            select(LocationShare).where(
                LocationShare.conversation_id == conversation_id,
                LocationShare.is_active.is_(True),
                LocationShare.expires_at > now,
            )
        )
    ).scalars().all()
    uids = {r.user_id for r in rows}
    profs = (
        await db.execute(
            select(EmployeeProfile).where(EmployeeProfile.user_id.in_(uids))
        )
    ).scalars().all()
    names = {p.user_id: p.full_name for p in profs}

    return [
        {
            "id": str(r.id),
            "user_id": str(r.user_id),
            "user_name": names.get(r.user_id, "Employee"),
            "latitude": r.latitude,
            "longitude": r.longitude,
            "label": r.label,
            "is_live": r.is_live,
            "is_active": True,
            "expires_at": r.expires_at.isoformat(),
        }
        for r in rows
    ]

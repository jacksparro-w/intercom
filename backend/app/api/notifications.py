from typing import Any
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.rbac import AuthContext, get_current_auth
from app.core.security import utc_now
from app.db.session import get_db
from app.models.collaboration import Notification
from app.models.identity import UserDevice

router = APIRouter(prefix="/api/notifications", tags=["Notifications"])


class PushSubscriptionRequest(BaseModel):
    subscription: dict[str, Any]


@router.get("")
async def list_notifications(
    unread_only: bool = Query(default=False),
    limit: int = Query(default=50, ge=1, le=150),
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(Notification).where(Notification.recipient_id == ctx.user.id)
    if unread_only:
        stmt = stmt.where(Notification.read_at.is_(None))

    unread_count = (
        await db.execute(
            select(func.count(Notification.id)).where(
                Notification.recipient_id == ctx.user.id,
                Notification.read_at.is_(None),
            )
        )
    ).scalar_one()

    rows = (
        await db.execute(
            stmt.order_by(Notification.created_at.desc()).limit(limit)
        )
    ).scalars().all()

    return {
        "unread_count": int(unread_count),
        "items": [
            {
                "id": str(n.id),
                "type": n.type,
                "title": n.title,
                "body": n.body,
                "action_url": n.action_url,
                "payload": n.payload or {},
                "read_at": n.read_at.isoformat() if n.read_at else None,
                "created_at": n.created_at.isoformat(),
            }
            for n in rows
        ],
    }


@router.post("/{notification_id}/read")
async def mark_notification_read(
    notification_id: uuid.UUID,
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    notif = await db.get(Notification, notification_id)
    if notif is None or notif.recipient_id != ctx.user.id:
        raise HTTPException(status_code=404, detail="Notification not found.")
    if notif.read_at is None:
        notif.read_at = utc_now()
        await db.commit()
    return {"status": "read"}


@router.post("/read-all")
async def mark_all_notifications_read(
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    await db.execute(
        update(Notification)
        .where(
            Notification.recipient_id == ctx.user.id,
            Notification.read_at.is_(None),
        )
        .values(read_at=utc_now())
    )
    await db.commit()
    return {"status": "all_read"}


@router.post("/push-subscription")
async def save_push_subscription(
    payload: PushSubscriptionRequest,
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    if ctx.session.device_id:
        device = await db.get(UserDevice, ctx.session.device_id)
        if device and device.user_id == ctx.user.id:
            device.push_subscription = payload.subscription
            await db.commit()
    return {"status": "subscribed"}

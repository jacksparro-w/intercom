from typing import Any, Optional
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import utc_now
from app.models.collaboration import Notification
from app.models.identity import User
from app.ws.manager import ws_manager

PREF_KEY_BY_TYPE: dict[str, str] = {
    "message": "direct_messages",
    "reply": "direct_messages",
    "group_message": "group_messages",
    "mention": "mentions",
    "incoming_call": "calls",
    "missed_call": "calls",
    "meeting_invite": "meetings",
    "meeting_reminder": "meetings",
    "announcement": "announcements",
    "poll": "polls",
    "story": "stories",
}


async def dispatch_notification(
    db: AsyncSession,
    *,
    recipient_id: uuid.UUID,
    notif_type: str,
    title: str,
    body: str,
    actor_id: Optional[uuid.UUID] = None,
    action_url: Optional[str] = None,
    dedupe_key: Optional[str] = None,
    payload: Optional[dict[str, Any]] = None,
) -> Optional[Notification]:
    if actor_id and actor_id == recipient_id:
        return None

    recipient = await db.get(User, recipient_id)
    if recipient is None or recipient.status != "active":
        return None

    # Deduplicate across retries/devices
    if dedupe_key:
        existing = (
            await db.execute(
                select(Notification).where(Notification.dedupe_key == dedupe_key)
            )
        ).scalar_one_or_none()
        if existing is not None:
            return existing

    prefs = recipient.notification_preferences or {}
    pref_key = PREF_KEY_BY_TYPE.get(notif_type)
    if pref_key and prefs.get(pref_key) is False:
        return None

    notif = Notification(
        recipient_id=recipient_id,
        actor_id=actor_id,
        type=notif_type,
        title=title[:200],
        body=body[:500],
        action_url=action_url,
        dedupe_key=dedupe_key,
        payload=payload or {},
    )
    db.add(notif)
    await db.flush()

    # Suppress real-time push alert while Do Not Disturb is active (except incoming calls)
    dnd_active = recipient.dnd_enabled and (
        recipient.dnd_until is None or recipient.dnd_until > utc_now()
    )
    if not dnd_active or notif_type == "incoming_call":
        await ws_manager.send_to_users(
            [recipient_id],
            "notification:new",
            {
                "id": str(notif.id),
                "type": notif.type,
                "title": notif.title,
                "body": notif.body,
                "action_url": notif.action_url,
                "payload": notif.payload,
                "read_at": None,
                "created_at": utc_now().isoformat(),
            },
        )
    return notif

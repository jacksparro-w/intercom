import asyncio
from datetime import timedelta
import logging

from sqlalchemy import select, update
from sqlalchemy.orm import selectinload

from app.core.logging import configure_logging
from app.core.security import utc_now
from app.db.session import AsyncSessionLocal
from app.models.collaboration import LocationShare, Meeting, Poll, Story
from app.models.identity import UserSession
from app.services.notification_service import dispatch_notification

logger = logging.getLogger(__name__)


async def run_maintenance_cycle() -> dict[str, int]:
    """Executes background maintenance: 24h story expiry, live location expiry, poll closing, and meeting reminders."""
    now = utc_now()
    async with AsyncSessionLocal() as db:
        # 1. Soft-delete expired 24h stories
        exp_stories = await db.execute(
            update(Story)
            .where(Story.deleted_at.is_(None), Story.expires_at <= now)
            .values(deleted_at=now)
        )

        # 2. Deactivate expired live location shares
        exp_locs = await db.execute(
            update(LocationShare)
            .where(LocationShare.is_active.is_(True), LocationShare.expires_at <= now)
            .values(is_active=False, stopped_at=now)
        )

        # 3. Close polls past closes_at
        exp_polls = await db.execute(
            update(Poll)
            .where(
                Poll.is_closed.is_(False),
                Poll.closes_at.is_not(None),
                Poll.closes_at <= now,
            )
            .values(is_closed=True)
        )

        # 4. Revoke expired user sessions
        exp_sessions = await db.execute(
            update(UserSession)
            .where(
                UserSession.revoked_at.is_(None),
                UserSession.expires_at <= now,
            )
            .values(revoked_at=now)
        )

        # 5. Send 15-minute meeting reminders
        upcoming_window = now + timedelta(minutes=15)
        upcoming_mtgs = (
            await db.execute(
                select(Meeting)
                .where(
                    Meeting.status == "scheduled",
                    Meeting.reminder_sent.is_(False),
                    Meeting.deleted_at.is_(None),
                    Meeting.scheduled_start <= upcoming_window,
                    Meeting.scheduled_start >= now - timedelta(minutes=5),
                )
                .options(selectinload(Meeting.participants))
            )
        ).scalars().all()

        reminders_dispatched = 0
        for mtg in upcoming_mtgs:
            mtg.reminder_sent = True
            for mp in mtg.participants:
                await dispatch_notification(
                    db,
                    recipient_id=mp.user_id,
                    notif_type="meeting_reminder",
                    title=f"Reminder: {mtg.title} starts soon",
                    body=f"Join code: {mtg.meeting_code}",
                    dedupe_key=f"mtg_rem:{mtg.id}:{mp.user_id}",
                    payload={
                        "meeting_id": str(mtg.id),
                        "meeting_code": mtg.meeting_code,
                    },
                )
                reminders_dispatched += 1

        await db.commit()
        return {
            "stories_expired": exp_stories.rowcount or 0,
            "locations_expired": exp_locs.rowcount or 0,
            "polls_closed": exp_polls.rowcount or 0,
            "sessions_cleaned": exp_sessions.rowcount or 0,
            "reminders_sent": reminders_dispatched,
        }


async def worker_loop() -> None:
    configure_logging()
    logger.info("Sagittariuz Connect background worker started.")
    while True:
        try:
            stats = await run_maintenance_cycle()
            if any(stats.values()):
                logger.info("Worker maintenance cycle stats: %s", stats)
        except Exception as exc:
            logger.exception("Worker cycle error: %s", exc)
        await asyncio.sleep(30)


if __name__ == "__main__":
    asyncio.run(worker_loop())

from datetime import timedelta
from typing import Any, Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.rbac import AuthContext, get_current_auth, require_permissions
from app.core.security import utc_now
from app.db.session import get_db
from app.models.collaboration import FileRecord, Story, StoryMute, StoryView
from app.models.identity import EmployeeProfile
from app.services.notification_service import dispatch_notification
from app.services.storage import storage_service

router = APIRouter(prefix="/api/stories", tags=["Stories & Employee Status"])


class CreateStoryRequest(BaseModel):
    media_type: str = Field(default="text")  # text | image | video
    file_id: Optional[uuid.UUID] = None
    text_content: Optional[str] = Field(default=None, max_length=600)
    caption: Optional[str] = Field(default=None, max_length=300)
    emoji_badge: Optional[str] = Field(default=None, max_length=32)
    background_style: str = Field(default="navy", max_length=64)
    visibility: str = Field(default="all_employees")  # all_employees | department_only | custom
    allowed_viewer_ids: list[str] = Field(default_factory=list)
    track_views_enabled: bool = True
    is_company_update: bool = False


class StoryReactRequest(BaseModel):
    emoji: str = Field(..., min_length=1, max_length=32)


def _can_view_story(
    story: Story,
    author_dept_id: Optional[uuid.UUID],
    viewer_ctx: AuthContext,
) -> bool:
    if story.author_id == viewer_ctx.user.id or story.is_company_update:
        return True
    if story.visibility == "all_employees":
        return True
    if story.visibility == "department_only":
        viewer_dept = (
            viewer_ctx.user.profile.department_id
            if viewer_ctx.user.profile
            else None
        )
        return author_dept_id is not None and author_dept_id == viewer_dept
    if story.visibility == "custom":
        return str(viewer_ctx.user.id) in set(story.allowed_viewer_ids or [])
    return False


async def _serialize_story(
    db: AsyncSession,
    story: Story,
    viewer_id: uuid.UUID,
    prof_map: dict[uuid.UUID, EmployeeProfile],
) -> dict[str, Any]:
    author_prof = prof_map.get(story.author_id)
    media_url: Optional[str] = None
    if story.file_id:
        f_rec = await db.get(FileRecord, story.file_id)
        if f_rec and f_rec.deleted_at is None:
            media_url = storage_service.generate_signed_url(
                bucket=f_rec.bucket_name,
                key=f_rec.storage_key,
                original_name=f_rec.original_name,
                inline=True,
            )

    reactions: dict[str, int] = {}
    viewed_by_me = False
    my_reaction: Optional[str] = None
    viewers_list: list[dict[str, Any]] = []

    for vw in story.views:
        if vw.viewer_id == viewer_id:
            viewed_by_me = True
            my_reaction = vw.reaction_emoji
        if vw.reaction_emoji:
            reactions[vw.reaction_emoji] = reactions.get(vw.reaction_emoji, 0) + 1
        if story.author_id == viewer_id and story.track_views_enabled:
            vp = prof_map.get(vw.viewer_id)
            viewers_list.append(
                {
                    "viewer_id": str(vw.viewer_id),
                    "full_name": vp.full_name if vp else "Colleague",
                    "reaction_emoji": vw.reaction_emoji,
                    "viewed_at": vw.created_at.isoformat(),
                }
            )

    return {
        "id": str(story.id),
        "author_id": str(story.author_id),
        "author_name": author_prof.full_name if author_prof else "Employee",
        "author_designation": author_prof.designation if author_prof else "",
        "author_avatar": author_prof.avatar_url if author_prof else None,
        "media_type": story.media_type,
        "media_url": media_url,
        "text_content": story.text_content,
        "caption": story.caption,
        "emoji_badge": story.emoji_badge,
        "background_style": story.background_style,
        "visibility": story.visibility,
        "track_views_enabled": story.track_views_enabled,
        "is_company_update": story.is_company_update,
        "view_count": len(story.views) if story.track_views_enabled else 0,
        "viewed_by_me": viewed_by_me,
        "my_reaction": my_reaction,
        "reactions": reactions,
        "viewers": viewers_list,
        "created_at": story.created_at.isoformat(),
        "expires_at": story.expires_at.isoformat(),
    }


@router.get("")
async def list_active_stories(
    include_muted: bool = False,
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    now = utc_now()
    muted_rows = (
        await db.execute(
            select(StoryMute.muted_author_id).where(
                StoryMute.user_id == ctx.user.id
            )
        )
    ).scalars().all()
    muted_set = set(muted_rows)

    stories = (
        await db.execute(
            select(Story)
            .where(
                Story.deleted_at.is_(None),
                Story.expires_at > now,
            )
            .options(selectinload(Story.views))
            .order_by(Story.created_at.desc())
        )
    ).scalars().all()

    all_uids = {s.author_id for s in stories} | {
        vw.viewer_id for s in stories for vw in s.views
    }
    profs = (
        await db.execute(
            select(EmployeeProfile).where(EmployeeProfile.user_id.in_(all_uids))
        )
    ).scalars().all()
    prof_map = {p.user_id: p for p in profs}

    company_updates: list[dict[str, Any]] = []
    colleague_stories: list[dict[str, Any]] = []

    for st in stories:
        author_prof = prof_map.get(st.author_id)
        author_dept = author_prof.department_id if author_prof else None
        if not _can_view_story(st, author_dept, ctx):
            continue
        if (
            not st.is_company_update
            and not include_muted
            and st.author_id in muted_set
            and st.author_id != ctx.user.id
        ):
            continue

        item = await _serialize_story(db, st, ctx.user.id, prof_map)
        if st.is_company_update:
            company_updates.append(item)
        else:
            colleague_stories.append(item)

    return {
        "company_updates": company_updates,
        "colleague_stories": colleague_stories,
        "muted_author_ids": [str(uid) for uid in muted_set],
    }


@router.post("", status_code=status.HTTP_201_CREATED)
async def publish_story(
    payload: CreateStoryRequest,
    ctx: AuthContext = Depends(require_permissions("stories:publish")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    if payload.media_type not in {"text", "image", "video"}:
        raise HTTPException(status_code=400, detail="Invalid story media_type.")
    if payload.visibility not in {"all_employees", "department_only", "custom"}:
        raise HTTPException(status_code=400, detail="Invalid story visibility.")

    if payload.is_company_update and not ctx.has_any_permission(
        "stories:company_update", "channels:company_announce", "hr:announcements"
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only authorized administrators can publish Company Update stories.",
        )

    if payload.media_type == "text" and not (payload.text_content or "").strip():
        raise HTTPException(status_code=400, detail="Text story content is required.")
    if payload.media_type in {"image", "video"} and not payload.file_id:
        raise HTTPException(status_code=400, detail="Media file_id is required.")

    now = utc_now()
    story = Story(
        author_id=ctx.user.id,
        media_type=payload.media_type,
        file_id=payload.file_id,
        text_content=payload.text_content.strip() if payload.text_content else None,
        caption=payload.caption.strip() if payload.caption else None,
        emoji_badge=payload.emoji_badge,
        background_style=payload.background_style,
        visibility=payload.visibility,
        allowed_viewer_ids=payload.allowed_viewer_ids,
        track_views_enabled=payload.track_views_enabled,
        is_company_update=payload.is_company_update,
        expires_at=now + timedelta(hours=24),
    )
    db.add(story)
    await db.commit()

    reloaded = (
        await db.execute(
            select(Story)
            .where(Story.id == story.id)
            .options(selectinload(Story.views))
        )
    ).scalar_one()
    prof_map = (
        {ctx.user.id: ctx.user.profile} if ctx.user.profile else {}
    )
    return await _serialize_story(db, reloaded, ctx.user.id, prof_map)


@router.post("/{story_id}/view")
async def record_story_view(
    story_id: uuid.UUID,
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    story = await db.get(Story, story_id)
    if story is None or story.deleted_at is not None or story.expires_at <= utc_now():
        raise HTTPException(status_code=404, detail="Story not found or expired.")

    if story.author_id != ctx.user.id and story.track_views_enabled:
        existing = (
            await db.execute(
                select(StoryView).where(
                    StoryView.story_id == story_id,
                    StoryView.viewer_id == ctx.user.id,
                )
            )
        ).scalar_one_or_none()
        if existing is None:
            db.add(StoryView(story_id=story_id, viewer_id=ctx.user.id))
            await db.commit()
    return {"status": "viewed"}


@router.post("/{story_id}/react")
async def react_to_story(
    story_id: uuid.UUID,
    payload: StoryReactRequest,
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    story = await db.get(Story, story_id)
    if story is None or story.deleted_at is not None or story.expires_at <= utc_now():
        raise HTTPException(status_code=404, detail="Story not found or expired.")

    vw = (
        await db.execute(
            select(StoryView).where(
                StoryView.story_id == story_id,
                StoryView.viewer_id == ctx.user.id,
            )
        )
    ).scalar_one_or_none()
    if vw is None:
        vw = StoryView(
            story_id=story_id,
            viewer_id=ctx.user.id,
            reaction_emoji=payload.emoji,
        )
        db.add(vw)
    else:
        vw.reaction_emoji = payload.emoji

    actor_name = ctx.user.profile.full_name if ctx.user.profile else ctx.user.email
    await dispatch_notification(
        db,
        recipient_id=story.author_id,
        actor_id=ctx.user.id,
        notif_type="story",
        title=f"{actor_name} reacted {payload.emoji} to your story",
        body=story.caption or (story.text_content or "Your story")[:100],
        dedupe_key=f"story_rx:{story.id}:{ctx.user.id}:{payload.emoji}",
        payload={"story_id": str(story.id)},
    )
    await db.commit()
    return {"status": "reacted", "emoji": payload.emoji}


@router.delete("/{story_id}")
async def delete_story(
    story_id: uuid.UUID,
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    story = await db.get(Story, story_id)
    if story is None or story.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Story not found.")
    if story.author_id != ctx.user.id and "super_admin" not in ctx.roles:
        raise HTTPException(status_code=403, detail="Not permitted to delete story.")
    story.deleted_at = utc_now()
    await db.commit()
    return {"status": "deleted"}


@router.post("/mutes/{author_id}")
async def mute_author_stories(
    author_id: uuid.UUID,
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    existing = (
        await db.execute(
            select(StoryMute).where(
                StoryMute.user_id == ctx.user.id,
                StoryMute.muted_author_id == author_id,
            )
        )
    ).scalar_one_or_none()
    if not existing:
        db.add(StoryMute(user_id=ctx.user.id, muted_author_id=author_id))
        await db.commit()
    return {"status": "muted"}


@router.delete("/mutes/{author_id}")
async def unmute_author_stories(
    author_id: uuid.UUID,
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    await db.execute(
        delete(StoryMute).where(
            StoryMute.user_id == ctx.user.id,
            StoryMute.muted_author_id == author_id,
        )
    )
    await db.commit()
    return {"status": "unmuted"}

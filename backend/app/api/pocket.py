from typing import Any, Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.rbac import AuthContext, get_current_auth, require_permissions
from app.core.security import utc_now
from app.db.session import get_db
from app.models.collaboration import FileRecord, PocketItem
from app.services.storage import storage_service

router = APIRouter(prefix="/api/pocket", tags=["Pocket — Personal Storage"])


class PocketCreateRequest(BaseModel):
    item_type: str = Field(default="note")  # note | saved_message | link | document | image
    folder: str = Field(default="General", min_length=1, max_length=80)
    tags: list[str] = Field(default_factory=list)
    title: str = Field(..., min_length=1, max_length=220)
    content: str = Field(default="", max_length=20000)
    url: Optional[str] = Field(default=None, max_length=1024)
    file_id: Optional[uuid.UUID] = None
    source_message_id: Optional[uuid.UUID] = None
    is_pinned: bool = False


class PocketUpdateRequest(BaseModel):
    folder: Optional[str] = Field(default=None, min_length=1, max_length=80)
    tags: Optional[list[str]] = None
    title: Optional[str] = Field(default=None, min_length=1, max_length=220)
    content: Optional[str] = Field(default=None, max_length=20000)
    url: Optional[str] = Field(default=None, max_length=1024)
    is_pinned: Optional[bool] = None


async def _serialize_pocket_item(
    db: AsyncSession, item: PocketItem
) -> dict[str, Any]:
    file_name: Optional[str] = None
    file_url: Optional[str] = None
    if item.file_id:
        f_rec = await db.get(FileRecord, item.file_id)
        if f_rec and f_rec.deleted_at is None:
            file_name = f_rec.original_name
            file_url = storage_service.generate_signed_url(
                bucket=f_rec.bucket_name,
                key=f_rec.storage_key,
                original_name=f_rec.original_name,
                inline=True,
            )

    return {
        "id": str(item.id),
        "item_type": item.item_type,
        "folder": item.folder,
        "tags": item.tags or [],
        "title": item.title,
        "content": item.content,
        "url": item.url,
        "file_id": str(item.file_id) if item.file_id else None,
        "file_name": file_name,
        "file_url": file_url,
        "source_message_id": (
            str(item.source_message_id) if item.source_message_id else None
        ),
        "is_pinned": item.is_pinned,
        "created_at": item.created_at.isoformat(),
        "updated_at": item.updated_at.isoformat(),
    }


@router.get("")
async def list_my_pocket_items(
    q: Optional[str] = Query(default=None, max_length=120),
    folder: Optional[str] = Query(default=None, max_length=80),
    tag: Optional[str] = Query(default=None, max_length=60),
    item_type: Optional[str] = Query(default=None, max_length=32),
    ctx: AuthContext = Depends(require_permissions("pocket:use")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    # Strictly isolated to owner_id == ctx.user.id (even Super Admins cannot read other owners)
    stmt = select(PocketItem).where(
        PocketItem.owner_id == ctx.user.id,
        PocketItem.deleted_at.is_(None),
    )
    if folder:
        stmt = stmt.where(PocketItem.folder == folder)
    if item_type:
        stmt = stmt.where(PocketItem.item_type == item_type)
    if q:
        pattern = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                PocketItem.title.ilike(pattern),
                PocketItem.content.ilike(pattern),
                PocketItem.url.ilike(pattern),
            )
        )

    rows = (
        await db.execute(
            stmt.order_by(
                PocketItem.is_pinned.desc(), PocketItem.updated_at.desc()
            )
        )
    ).scalars().all()

    if tag:
        t_low = tag.strip().lower()
        rows = [
            r
            for r in rows
            if any(str(x).lower() == t_low for x in (r.tags or []))
        ]

    all_my_items = (
        await db.execute(
            select(PocketItem.folder, PocketItem.tags).where(
                PocketItem.owner_id == ctx.user.id,
                PocketItem.deleted_at.is_(None),
            )
        )
    ).all()
    folders = sorted({row[0] for row in all_my_items if row[0]})
    tags_set = sorted(
        {str(t) for row in all_my_items for t in (row[1] or []) if t}
    )

    return {
        "items": [await _serialize_pocket_item(db, r) for r in rows],
        "folders": folders,
        "tags": tags_set,
    }


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_pocket_item(
    payload: PocketCreateRequest,
    ctx: AuthContext = Depends(require_permissions("pocket:use")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    if payload.item_type not in {
        "note",
        "saved_message",
        "link",
        "document",
        "image",
    }:
        raise HTTPException(status_code=400, detail="Invalid Pocket item_type.")

    if payload.file_id:
        f_rec = await db.get(FileRecord, payload.file_id)
        if f_rec is None or f_rec.uploader_id != ctx.user.id:
            raise HTTPException(
                status_code=403,
                detail="Pocket files must belong exclusively to the Pocket owner.",
            )

    clean_tags = [t.strip() for t in payload.tags if t.strip()]
    item = PocketItem(
        owner_id=ctx.user.id,
        item_type=payload.item_type,
        folder=payload.folder.strip() or "General",
        tags=clean_tags,
        title=payload.title.strip(),
        content=payload.content,
        url=payload.url,
        file_id=payload.file_id,
        source_message_id=payload.source_message_id,
        is_pinned=payload.is_pinned,
    )
    db.add(item)
    await db.commit()
    await db.refresh(item)
    return await _serialize_pocket_item(db, item)


@router.get("/{item_id}")
async def get_pocket_item(
    item_id: uuid.UUID,
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    item = await db.get(PocketItem, item_id)
    if item is None or item.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Pocket item not found.")
    if item.owner_id != ctx.user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Pocket items are private and accessible only by their owner.",
        )
    return await _serialize_pocket_item(db, item)


@router.patch("/{item_id}")
async def update_pocket_item(
    item_id: uuid.UUID,
    payload: PocketUpdateRequest,
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    item = await db.get(PocketItem, item_id)
    if item is None or item.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Pocket item not found.")
    if item.owner_id != ctx.user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Pocket items are private and accessible only by their owner.",
        )

    if payload.folder is not None:
        item.folder = payload.folder.strip()
    if payload.tags is not None:
        item.tags = [t.strip() for t in payload.tags if t.strip()]
    if payload.title is not None:
        item.title = payload.title.strip()
    if payload.content is not None:
        item.content = payload.content
    if payload.url is not None:
        item.url = payload.url
    if payload.is_pinned is not None:
        item.is_pinned = payload.is_pinned

    await db.commit()
    await db.refresh(item)
    return await _serialize_pocket_item(db, item)


@router.delete("/{item_id}")
async def delete_pocket_item(
    item_id: uuid.UUID,
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    item = await db.get(PocketItem, item_id)
    if item is None or item.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Pocket item not found.")
    if item.owner_id != ctx.user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Pocket items are private and accessible only by their owner.",
        )
    item.deleted_at = utc_now()
    await db.commit()
    return {"status": "deleted"}

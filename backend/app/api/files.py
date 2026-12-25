import hashlib
from typing import Any, Optional
import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile, status
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.rbac import AuthContext, get_current_auth, require_permissions
from app.core.security import utc_now
from app.db.session import get_db
from app.models.collaboration import FileRecord
from app.models.identity import EmployeeProfile
from app.models.messaging import Channel, Conversation, ConversationMember, Group
from app.services.audit import record_audit_log
from app.services.scanner import scan_bytes_for_malware, validate_file_type_and_magic
from app.services.storage import storage_service

router = APIRouter(prefix="/api/files", tags=["File Sharing & Media Library"])


async def can_user_access_file(
    db: AsyncSession, ctx: AuthContext, file_rec: FileRecord
) -> bool:
    if file_rec.deleted_at is not None or file_rec.scan_status == "quarantined":
        return False
    if file_rec.uploader_id == ctx.user.id:
        return True
    if file_rec.visibility_scope in ("company", "avatar", "story"):
        return True
    if file_rec.visibility_scope == "pocket":
        return file_rec.uploader_id == ctx.user.id
    if file_rec.conversation_id:
        cm = (
            await db.execute(
                select(ConversationMember).where(
                    ConversationMember.conversation_id == file_rec.conversation_id,
                    ConversationMember.user_id == ctx.user.id,
                )
            )
        ).scalar_one_or_none()
        return cm is not None
    return False


def serialize_file_record(
    file_rec: FileRecord,
    uploader_name: str = "Employee",
    conversation_title: Optional[str] = None,
) -> dict[str, Any]:
    download_url = storage_service.generate_signed_url(
        bucket=file_rec.bucket_name,
        key=file_rec.storage_key,
        original_name=file_rec.original_name,
        inline=False,
    )
    preview_url = storage_service.generate_signed_url(
        bucket=file_rec.bucket_name,
        key=file_rec.storage_key,
        original_name=file_rec.original_name,
        inline=True,
    )
    return {
        "id": str(file_rec.id),
        "uploader_id": str(file_rec.uploader_id),
        "uploader_name": uploader_name,
        "conversation_id": str(file_rec.conversation_id)
        if file_rec.conversation_id
        else None,
        "conversation_title": conversation_title,
        "original_name": file_rec.original_name,
        "mime_type": file_rec.mime_type,
        "extension": file_rec.extension,
        "size_bytes": file_rec.size_bytes,
        "visibility_scope": file_rec.visibility_scope,
        "scan_status": file_rec.scan_status,
        "scan_engine": file_rec.scan_engine,
        "download_url": download_url,
        "preview_url": preview_url,
        "created_at": file_rec.created_at.isoformat(),
    }


@router.post("/upload", status_code=status.HTTP_201_CREATED)
async def upload_file(
    request: Request,
    file: UploadFile = File(...),
    conversation_id: Optional[uuid.UUID] = Form(default=None),
    visibility_scope: str = Form(default="conversation"),
    ctx: AuthContext = Depends(require_permissions("files:upload")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    if visibility_scope not in {
        "conversation",
        "pocket",
        "story",
        "company",
        "avatar",
    }:
        raise HTTPException(status_code=400, detail="Invalid visibility_scope.")

    if conversation_id:
        member = (
            await db.execute(
                select(ConversationMember).where(
                    ConversationMember.conversation_id == conversation_id,
                    ConversationMember.user_id == ctx.user.id,
                )
            )
        ).scalar_one_or_none()
        if member is None:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You are not a member of this conversation.",
            )

    raw_bytes = await file.read()
    original_name = (file.filename or "upload.bin").strip()
    ext, canonical_mime = validate_file_type_and_magic(
        original_name, file.content_type, raw_bytes
    )

    verdict = scan_bytes_for_malware(raw_bytes)
    sha256_digest = hashlib.sha256(raw_bytes).hexdigest()

    if not verdict.clean:
        bucket, key = storage_service.put_private_object(
            data=raw_bytes,
            extension=ext,
            mime_type=canonical_mime,
            prefix="quarantine",
            quarantine=True,
        )
        quarantined_rec = FileRecord(
            uploader_id=ctx.user.id,
            conversation_id=conversation_id,
            storage_key=key,
            bucket_name=bucket,
            original_name=original_name,
            mime_type=canonical_mime,
            extension=ext,
            size_bytes=len(raw_bytes),
            sha256_hash=sha256_digest,
            visibility_scope=visibility_scope,
            scan_status="quarantined",
            scan_engine=verdict.engine,
            scan_detail=verdict.detail,
        )
        db.add(quarantined_rec)
        await record_audit_log(
            db,
            actor_id=ctx.user.id,
            action="file.upload_quarantined",
            target_type="file",
            target_id=str(quarantined_rec.id),
            severity="critical",
            metadata={"filename": original_name, "detail": verdict.detail},
            request=request,
        )
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Upload blocked by malware scanner ({verdict.detail}).",
        )

    bucket, key = storage_service.put_private_object(
        data=raw_bytes,
        extension=ext,
        mime_type=canonical_mime,
        prefix=f"{visibility_scope}/{ctx.user.id}",
        quarantine=False,
    )
    file_rec = FileRecord(
        uploader_id=ctx.user.id,
        conversation_id=conversation_id,
        storage_key=key,
        bucket_name=bucket,
        original_name=original_name,
        mime_type=canonical_mime,
        extension=ext,
        size_bytes=len(raw_bytes),
        sha256_hash=sha256_digest,
        visibility_scope=visibility_scope,
        scan_status="clean",
        scan_engine=verdict.engine,
        scan_detail=verdict.detail,
    )
    db.add(file_rec)
    await db.commit()
    await db.refresh(file_rec)

    uploader_name = (
        ctx.user.profile.full_name if ctx.user.profile else ctx.user.email
    )
    return serialize_file_record(file_rec, uploader_name=uploader_name)


@router.get("")
async def list_accessible_files(
    q: Optional[str] = Query(default=None, max_length=120),
    extension: Optional[str] = Query(default=None, max_length=24),
    conversation_id: Optional[uuid.UUID] = Query(default=None),
    tab: str = Query(default="recent"),  # recent | shared | mine
    limit: int = Query(default=40, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    my_conv_subq = select(ConversationMember.conversation_id).where(
        ConversationMember.user_id == ctx.user.id
    )

    stmt = select(FileRecord).where(
        FileRecord.deleted_at.is_(None),
        FileRecord.scan_status == "clean",
        FileRecord.visibility_scope != "pocket",
    )

    if tab == "mine":
        stmt = stmt.where(FileRecord.uploader_id == ctx.user.id)
    elif tab == "shared":
        stmt = stmt.where(
            FileRecord.uploader_id != ctx.user.id,
            or_(
                FileRecord.visibility_scope == "company",
                FileRecord.conversation_id.in_(my_conv_subq),
            ),
        )
    else:
        stmt = stmt.where(
            or_(
                FileRecord.uploader_id == ctx.user.id,
                FileRecord.visibility_scope == "company",
                FileRecord.conversation_id.in_(my_conv_subq),
            )
        )

    if conversation_id:
        stmt = stmt.where(FileRecord.conversation_id == conversation_id)
    if extension:
        stmt = stmt.where(FileRecord.extension == extension.lower().lstrip("."))
    if q:
        stmt = stmt.where(FileRecord.original_name.ilike(f"%{q.strip()}%"))

    total = (
        await db.execute(select(func.count()).select_from(stmt.subquery()))
    ).scalar_one()

    my_usage_bytes = (
        await db.execute(
            select(func.coalesce(func.sum(FileRecord.size_bytes), 0)).where(
                FileRecord.uploader_id == ctx.user.id,
                FileRecord.deleted_at.is_(None),
            )
        )
    ).scalar_one()

    rows = (
        await db.execute(
            stmt.order_by(FileRecord.created_at.desc()).limit(limit).offset(offset)
        )
    ).scalars().all()

    uploader_ids = {f.uploader_id for f in rows}
    uploader_names: dict[uuid.UUID, str] = {}
    if uploader_ids:
        profs = (
            await db.execute(
                select(EmployeeProfile).where(
                    EmployeeProfile.user_id.in_(uploader_ids)
                )
            )
        ).scalars().all()
        uploader_names = {p.user_id: p.full_name for p in profs}

    conv_ids = {f.conversation_id for f in rows if f.conversation_id}
    conv_titles: dict[uuid.UUID, str] = {}
    if conv_ids:
        grps = (
            await db.execute(
                select(Group).where(Group.conversation_id.in_(conv_ids))
            )
        ).scalars().all()
        for g in grps:
            conv_titles[g.conversation_id] = g.name
        chs = (
            await db.execute(
                select(Channel).where(Channel.conversation_id.in_(conv_ids))
            )
        ).scalars().all()
        for c in chs:
            conv_titles[c.conversation_id] = f"#{c.slug}"
        convs = (
            await db.execute(
                select(Conversation).where(Conversation.id.in_(conv_ids))
            )
        ).scalars().all()
        for cv in convs:
            conv_titles.setdefault(cv.id, "Direct Message")

    return {
        "items": [
            serialize_file_record(
                f,
                uploader_name=uploader_names.get(f.uploader_id, "Employee"),
                conversation_title=(
                    conv_titles.get(f.conversation_id)
                    if f.conversation_id
                    else "Company Library"
                ),
            )
            for f in rows
        ],
        "total": total,
        "my_storage_used_bytes": int(my_usage_bytes),
    }


from fastapi.responses import StreamingResponse


@router.get("/stream")
async def stream_signed_private_file(
    token: str = Query(..., min_length=10),
) -> StreamingResponse:
    claims = storage_service.verify_proxy_stream_token(token)
    if claims is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Signed file link is invalid or expired.",
        )
    try:
        s3_obj = storage_service.get_private_object_stream(
            bucket=str(claims["b"]),
            key=str(claims["k"]),
        )
    except Exception as exc:
        raise HTTPException(status_code=404, detail="Object not found.") from exc

    original_name = str(claims.get("n", "download")).replace('"', "")
    disposition = (
        f'inline; filename="{original_name}"'
        if claims.get("i")
        else f'attachment; filename="{original_name}"'
    )
    media_type = s3_obj.get("ContentType") or "application/octet-stream"
    body = s3_obj["Body"]
    return StreamingResponse(
        body.iter_chunks(chunk_size=65536),
        media_type=media_type,
        headers={"Content-Disposition": disposition},
    )


@router.get("/{file_id}")
async def get_file_signed_urls(
    file_id: uuid.UUID,
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    file_rec = await db.get(FileRecord, file_id)
    if file_rec is None or not await can_user_access_file(db, ctx, file_rec):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to access this file.",
        )
    prof = (
        await db.execute(
            select(EmployeeProfile).where(
                EmployeeProfile.user_id == file_rec.uploader_id
            )
        )
    ).scalar_one_or_none()
    return serialize_file_record(
        file_rec, uploader_name=prof.full_name if prof else "Employee"
    )


@router.delete("/{file_id}")
async def delete_file(
    file_id: uuid.UUID,
    request: Request,
    ctx: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    file_rec = await db.get(FileRecord, file_id)
    if file_rec is None or file_rec.deleted_at is not None:
        raise HTTPException(status_code=404, detail="File not found.")
    if file_rec.uploader_id != ctx.user.id and "super_admin" not in ctx.roles:
        raise HTTPException(
            status_code=403, detail="Only the uploader or an admin can delete this file."
        )
    file_rec.deleted_at = utc_now()
    await record_audit_log(
        db,
        actor_id=ctx.user.id,
        action="file.deleted",
        target_type="file",
        target_id=str(file_rec.id),
        request=request,
    )
    await db.commit()
    return {"status": "deleted"}

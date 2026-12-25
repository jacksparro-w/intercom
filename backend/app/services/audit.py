from typing import Any, Optional
import uuid

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.collaboration import AuditLog


async def record_audit_log(
    db: AsyncSession,
    *,
    actor_id: Optional[uuid.UUID],
    action: str,
    target_type: str,
    target_id: Optional[str] = None,
    severity: str = "info",
    metadata: Optional[dict[str, Any]] = None,
    request: Optional[Request] = None,
) -> AuditLog:
    ip_addr: Optional[str] = None
    ua: Optional[str] = None
    if request is not None:
        ip_addr = (
            request.headers.get("X-Forwarded-For", "").split(",")[0].strip()
            or (request.client.host if request.client else None)
        )
        ua = request.headers.get("User-Agent", "")[:512]

    entry = AuditLog(
        actor_id=actor_id,
        action=action,
        target_type=target_type,
        target_id=str(target_id) if target_id is not None else None,
        severity=severity,
        ip_address=ip_addr,
        user_agent=ua,
        metadata_json=metadata or {},
    )
    db.add(entry)
    return entry

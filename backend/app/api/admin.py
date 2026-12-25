import csv
import io
from typing import Any, Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.rbac import (
    AuthContext,
    require_any_permission,
    require_permissions,
)
from app.core.security import hash_password, utc_now
from app.db.session import get_db
from app.models.collaboration import (
    AuditLog,
    FileRecord,
    Meeting,
    RetentionPolicy,
)
from app.models.identity import (
    EmployeeInvitation,
    EmployeeProfile,
    User,
    UserSession,
)
from app.models.messaging import Channel, Group, Message, MessageReport
from app.services.audit import record_audit_log
from app.ws.manager import ws_manager

router = APIRouter(prefix="/api/admin", tags=["Admin Dashboard & Compliance"])


class ModerateReportRequest(BaseModel):
    status: str  # reviewed | actioned | dismissed
    delete_message: bool = False
    resolution_note: Optional[str] = Field(default=None, max_length=600)


class RetentionPolicyUpdateRequest(BaseModel):
    retention_days: int = Field(..., ge=1, le=3650)
    allow_user_clear_history: bool = True
    legal_hold_enabled: bool = False


class AdminPasswordResetRequest(BaseModel):
    temporary_password: str = Field(..., min_length=10, max_length=128)


@router.get("/overview")
async def get_admin_overview(
    ctx: AuthContext = Depends(
        require_any_permission(
            "platform:manage", "employees:update", "department:moderate"
        )
    ),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    total_employees = (
        await db.execute(
            select(func.count(User.id)).where(User.deleted_at.is_(None))
        )
    ).scalar_one()
    active_employees = (
        await db.execute(
            select(func.count(User.id)).where(
                User.status == "active", User.deleted_at.is_(None)
            )
        )
    ).scalar_one()
    pending_approvals = (
        await db.execute(
            select(func.count(User.id)).where(
                User.status == "pending_approval", User.deleted_at.is_(None)
            )
        )
    ).scalar_one()

    online_ids = await ws_manager.get_online_user_ids()

    total_messages = (
        await db.execute(
            select(func.count(Message.id)).where(Message.deleted_at.is_(None))
        )
    ).scalar_one()
    active_groups = (
        await db.execute(
            select(func.count(Group.id)).where(Group.deleted_at.is_(None))
        )
    ).scalar_one()
    active_channels = (
        await db.execute(
            select(func.count(Channel.id)).where(Channel.deleted_at.is_(None))
        )
    ).scalar_one()
    meetings_scheduled = (
        await db.execute(
            select(func.count(Meeting.id)).where(
                Meeting.status.in_(["scheduled", "live"]),
                Meeting.deleted_at.is_(None),
            )
        )
    ).scalar_one()
    storage_bytes = (
        await db.execute(
            select(func.coalesce(func.sum(FileRecord.size_bytes), 0)).where(
                FileRecord.deleted_at.is_(None)
            )
        )
    ).scalar_one()
    open_reports = (
        await db.execute(
            select(func.count(MessageReport.id)).where(
                MessageReport.status == "open"
            )
        )
    ).scalar_one()

    return {
        "total_employees": int(total_employees),
        "active_employees": int(active_employees),
        "pending_approvals": int(pending_approvals),
        "online_employees": len(online_ids),
        "total_messages": int(total_messages),
        "active_groups": int(active_groups),
        "active_channels": int(active_channels),
        "meetings_scheduled": int(meetings_scheduled),
        "storage_consumption_bytes": int(storage_bytes),
        "open_moderation_reports": int(open_reports),
    }


@router.get("/invitations")
async def list_invitations(
    ctx: AuthContext = Depends(
        require_any_permission("employees:create", "platform:manage")
    ),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    rows = (
        await db.execute(
            select(EmployeeInvitation)
            .order_by(EmployeeInvitation.created_at.desc())
            .limit(100)
        )
    ).scalars().all()
    return [
        {
            "id": str(inv.id),
            "email": inv.email,
            "employee_code": inv.employee_code,
            "role_slug": inv.role_slug,
            "expires_at": inv.expires_at.isoformat(),
            "accepted_at": inv.accepted_at.isoformat()
            if inv.accepted_at
            else None,
            "revoked_at": inv.revoked_at.isoformat() if inv.revoked_at else None,
        }
        for inv in rows
    ]


@router.post("/employees/{user_id}/reset-account")
async def admin_reset_employee_account(
    user_id: uuid.UUID,
    payload: AdminPasswordResetRequest,
    request: Request,
    ctx: AuthContext = Depends(
        require_any_permission("security:manage", "platform:manage")
    ),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    user = await db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="Employee not found.")

    now = utc_now()
    user.password_hash = hash_password(payload.temporary_password)
    user.mfa_enabled = False
    user.mfa_secret = None
    await db.execute(
        update(UserSession)
        .where(UserSession.user_id == user.id, UserSession.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    await record_audit_log(
        db,
        actor_id=ctx.user.id,
        action="admin.employee_account_reset",
        target_type="user",
        target_id=str(user.id),
        severity="warning",
        request=request,
    )
    await db.commit()
    return {"status": "account_reset"}


@router.get("/reports")
async def list_moderation_reports(
    status_filter: Optional[str] = Query(default=None),
    ctx: AuthContext = Depends(
        require_any_permission(
            "channels:moderate", "department:moderate", "platform:manage"
        )
    ),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    stmt = select(MessageReport).order_by(MessageReport.created_at.desc()).limit(100)
    if status_filter:
        stmt = stmt.where(MessageReport.status == status_filter)
    reports = (await db.execute(stmt)).scalars().all()

    msg_ids = {r.message_id for r in reports}
    msgs = (
        await db.execute(select(Message).where(Message.id.in_(msg_ids)))
    ).scalars().all()
    msg_map = {m.id: m for m in msgs}

    uids = {r.reporter_id for r in reports} | {m.sender_id for m in msgs}
    profs = (
        await db.execute(
            select(EmployeeProfile).where(EmployeeProfile.user_id.in_(uids))
        )
    ).scalars().all()
    names = {p.user_id: p.full_name for p in profs}

    return [
        {
            "id": str(r.id),
            "message_id": str(r.message_id),
            "reported_content": (
                msg_map[r.message_id].content
                if r.message_id in msg_map
                else "[deleted]"
            ),
            "sender_name": (
                names.get(msg_map[r.message_id].sender_id, "Employee")
                if r.message_id in msg_map
                else "Employee"
            ),
            "reporter_name": names.get(r.reporter_id, "Employee"),
            "reason": r.reason,
            "details": r.details,
            "status": r.status,
            "resolution_note": r.resolution_note,
            "created_at": r.created_at.isoformat(),
        }
        for r in reports
    ]


@router.patch("/reports/{report_id}")
async def moderate_reported_message(
    report_id: uuid.UUID,
    payload: ModerateReportRequest,
    request: Request,
    ctx: AuthContext = Depends(
        require_any_permission(
            "channels:moderate", "department:moderate", "platform:manage"
        )
    ),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    if payload.status not in {"reviewed", "actioned", "dismissed"}:
        raise HTTPException(status_code=400, detail="Invalid report status.")
    rep = await db.get(MessageReport, report_id)
    if rep is None:
        raise HTTPException(status_code=404, detail="Report not found.")

    now = utc_now()
    rep.status = payload.status
    rep.reviewed_by_id = ctx.user.id
    rep.resolution_note = payload.resolution_note
    rep.resolved_at = now

    if payload.delete_message:
        msg = await db.get(Message, rep.message_id)
        if msg and msg.deleted_at is None:
            msg.deleted_at = now

    await record_audit_log(
        db,
        actor_id=ctx.user.id,
        action="admin.report_moderated",
        target_type="message_report",
        target_id=str(rep.id),
        metadata={
            "status": payload.status,
            "deleted_message": payload.delete_message,
        },
        request=request,
    )
    await db.commit()
    return {"status": rep.status}


@router.get("/audit-logs")
async def list_audit_logs(
    action: Optional[str] = Query(default=None),
    severity: Optional[str] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    ctx: AuthContext = Depends(require_permissions("audit:read")),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    stmt = select(AuditLog).order_by(AuditLog.created_at.desc()).limit(limit)
    if action:
        stmt = stmt.where(AuditLog.action.ilike(f"%{action.strip()}%"))
    if severity:
        stmt = stmt.where(AuditLog.severity == severity)
    logs = (await db.execute(stmt)).scalars().all()

    actor_ids = {lg.actor_id for lg in logs if lg.actor_id}
    profs = (
        await db.execute(
            select(EmployeeProfile).where(EmployeeProfile.user_id.in_(actor_ids))
        )
    ).scalars().all()
    names = {p.user_id: p.full_name for p in profs}

    return [
        {
            "id": str(lg.id),
            "actor_id": str(lg.actor_id) if lg.actor_id else None,
            "actor_name": names.get(lg.actor_id, "System / Anonymous")
            if lg.actor_id
            else "System",
            "action": lg.action,
            "target_type": lg.target_type,
            "target_id": lg.target_id,
            "severity": lg.severity,
            "ip_address": lg.ip_address,
            "metadata": lg.metadata_json or {},
            "created_at": lg.created_at.isoformat(),
        }
        for lg in logs
    ]


@router.get("/sessions")
async def list_platform_active_sessions(
    ctx: AuthContext = Depends(require_permissions("security:manage")),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    rows = (
        await db.execute(
            select(UserSession, User, EmployeeProfile)
            .join(User, User.id == UserSession.user_id)
            .outerjoin(EmployeeProfile, EmployeeProfile.user_id == User.id)
            .where(
                UserSession.revoked_at.is_(None),
                UserSession.expires_at > utc_now(),
            )
            .order_by(UserSession.last_active_at.desc())
            .limit(100)
        )
    ).all()
    return [
        {
            "session_id": str(sess.id),
            "user_id": str(u.id),
            "email": u.email,
            "full_name": prof.full_name if prof else u.email,
            "ip_address": sess.ip_address,
            "user_agent": sess.user_agent,
            "last_active_at": sess.last_active_at.isoformat(),
        }
        for sess, u, prof in rows
    ]


@router.delete("/sessions/{session_id}")
async def admin_revoke_session(
    session_id: uuid.UUID,
    request: Request,
    ctx: AuthContext = Depends(require_permissions("security:manage")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    sess = await db.get(UserSession, session_id)
    if sess is None:
        raise HTTPException(status_code=404, detail="Session not found.")
    sess.revoked_at = utc_now()
    await record_audit_log(
        db,
        actor_id=ctx.user.id,
        action="admin.session_force_revoked",
        target_type="user_session",
        target_id=str(session_id),
        severity="warning",
        request=request,
    )
    await db.commit()
    return {"status": "revoked"}


@router.get("/retention")
async def list_retention_policies(
    ctx: AuthContext = Depends(require_permissions("security:manage")),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    rows = (
        await db.execute(
            select(RetentionPolicy).order_by(RetentionPolicy.scope.asc())
        )
    ).scalars().all()
    return [
        {
            "scope": r.scope,
            "retention_days": r.retention_days,
            "allow_user_clear_history": r.allow_user_clear_history,
            "legal_hold_enabled": r.legal_hold_enabled,
            "updated_at": r.updated_at.isoformat(),
        }
        for r in rows
    ]


@router.put("/retention/{scope}")
async def update_retention_policy(
    scope: str,
    payload: RetentionPolicyUpdateRequest,
    request: Request,
    ctx: AuthContext = Depends(require_permissions("security:manage")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    pol = (
        await db.execute(
            select(RetentionPolicy).where(RetentionPolicy.scope == scope)
        )
    ).scalar_one_or_none()
    if pol is None:
        raise HTTPException(status_code=404, detail="Retention scope not found.")

    pol.retention_days = payload.retention_days
    pol.allow_user_clear_history = payload.allow_user_clear_history
    pol.legal_hold_enabled = payload.legal_hold_enabled
    pol.updated_by_id = ctx.user.id

    await record_audit_log(
        db,
        actor_id=ctx.user.id,
        action="admin.retention_policy_updated",
        target_type="retention_policy",
        target_id=scope,
        severity="warning",
        metadata=payload.model_dump(),
        request=request,
    )
    await db.commit()
    return {
        "scope": pol.scope,
        "retention_days": pol.retention_days,
        "allow_user_clear_history": pol.allow_user_clear_history,
        "legal_hold_enabled": pol.legal_hold_enabled,
    }


@router.get("/reports/export.csv")
async def export_admin_csv_report(
    request: Request,
    kind: str = Query(default="audit_logs"),  # audit_logs | employees
    ctx: AuthContext = Depends(require_permissions("audit:read")),
    db: AsyncSession = Depends(get_db),
) -> StreamingResponse:
    buf = io.StringIO()
    writer = csv.writer(buf)

    if kind == "employees":
        writer.writerow(
            [
                "Employee ID",
                "Full Name",
                "Email",
                "Department",
                "Designation",
                "Status",
                "MFA Enabled",
            ]
        )
        users = (
            await db.execute(
                select(User)
                .where(User.deleted_at.is_(None))
                .options(
                    selectinload(User.profile).selectinload(
                        EmployeeProfile.department
                    )
                )
            )
        ).scalars().all()
        for u in users:
            p = u.profile
            writer.writerow(
                [
                    p.employee_code if p else "",
                    p.full_name if p else "",
                    u.email,
                    p.department.name if (p and p.department) else "",
                    p.designation if p else "",
                    u.status,
                    "Yes" if u.mfa_enabled else "No",
                ]
            )
    else:
        writer.writerow(
            [
                "Timestamp",
                "Action",
                "Severity",
                "Target Type",
                "Target ID",
                "Actor ID",
                "IP Address",
            ]
        )
        logs = (
            await db.execute(
                select(AuditLog).order_by(AuditLog.created_at.desc()).limit(500)
            )
        ).scalars().all()
        for lg in logs:
            writer.writerow(
                [
                    lg.created_at.isoformat(),
                    lg.action,
                    lg.severity,
                    lg.target_type,
                    lg.target_id or "",
                    str(lg.actor_id) if lg.actor_id else "system",
                    lg.ip_address or "",
                ]
            )

    await record_audit_log(
        db,
        actor_id=ctx.user.id,
        action="admin.report_exported",
        target_type="csv_report",
        target_id=kind,
        request=request,
    )
    await db.commit()

    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={
            "Content-Disposition": f'attachment; filename="sagittariuz-{kind}-report.csv"'
        },
    )

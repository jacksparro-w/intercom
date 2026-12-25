from contextlib import asynccontextmanager
import logging
from typing import Any

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from app.api import (
    admin,
    auth,
    calls,
    channels,
    conversations,
    departments,
    employees,
    files,
    groups,
    location,
    meetings,
    messages,
    notifications,
    pocket,
    polls,
    search,
    stories,
    users,
)
from app.ws import router as ws_router
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.db.seed import seed_database
from app.db.session import AsyncSessionLocal, close_redis, get_redis

configure_logging()
logger = logging.getLogger(__name__)
settings = get_settings()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    if settings.app_env != "test":
        try:
            await seed_database()
        except Exception as exc:
            logger.warning("Startup seed skipped or deferred: %s", exc)
    yield
    await close_redis()


app = FastAPI(
    title="Sagittariuz Connect API",
    description="Enterprise Internal Communication & Collaboration Platform for Sagittariuz",
    version="1.0.0",
    lifespan=lifespan,
)

allowed_origins = list(
    {
        settings.frontend_origin,
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    }
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization", "X-CSRF-Token", "X-Client-Device"],
)


from fastapi import Depends
from fastapi.responses import JSONResponse, PlainTextResponse
from sqlalchemy import func
from app.core.rbac import AuthContext, require_any_permission
from app.models.identity import User, UserSession
from app.models.messaging import Message
from app.services.storage import storage_service
from app.ws.manager import ws_manager


@app.middleware("http")
async def security_headers_middleware(request: Request, call_next) -> Response:
    response: Response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Cross-Origin-Opener-Policy"] = "same-origin"
    response.headers["Permissions-Policy"] = (
        "camera=(self), microphone=(self), geolocation=(self)"
    )
    path = request.url.path
    if not path.startswith(("/docs", "/redoc", "/openapi.json")):
        response.headers["Content-Security-Policy"] = (
            "default-src 'none'; frame-ancestors 'none'"
        )
    if path.startswith(("/api/auth", "/api/admin")):
        response.headers["Cache-Control"] = "no-store, max-age=0"
    if settings.cookie_secure:
        response.headers["Strict-Transport-Security"] = (
            "max-age=63072000; includeSubDomains; preload"
        )
    return response


@app.get("/api/health", tags=["System"])
async def health_check() -> dict[str, Any]:
    db_ok = False
    redis_ok = False
    async with AsyncSessionLocal() as db:
        try:
            await db.execute(text("SELECT 1"))
            db_ok = True
        except Exception:
            db_ok = False
    try:
        pong = await get_redis().ping()
        redis_ok = bool(pong)
    except Exception:
        redis_ok = False

    return {
        "status": "healthy" if (db_ok and redis_ok) else "degraded",
        "organization": settings.organization_name,
        "database": db_ok,
        "redis": redis_ok,
    }


@app.get("/api/ready", tags=["System"])
async def readiness_check() -> JSONResponse:
    db_ok = False
    redis_ok = False
    storage_ok = False
    async with AsyncSessionLocal() as db:
        try:
            await db.execute(text("SELECT 1"))
            db_ok = True
        except Exception:
            db_ok = False
    try:
        redis_ok = bool(await get_redis().ping())
    except Exception:
        redis_ok = False
    try:
        storage_service.ensure_buckets()
        storage_ok = True
    except Exception:
        storage_ok = False

    all_ready = db_ok and redis_ok and storage_ok
    return JSONResponse(
        status_code=200 if all_ready else 503,
        content={
            "status": "ready" if all_ready else "not_ready",
            "database": db_ok,
            "redis": redis_ok,
            "object_storage": storage_ok,
        },
    )


@app.get("/api/metrics", tags=["System"], response_class=PlainTextResponse)
async def prometheus_metrics(
    _ctx: AuthContext = Depends(
        require_any_permission("platform:manage", "audit:read")
    ),
) -> PlainTextResponse:
    async with AsyncSessionLocal() as db:
        active_users = (
            await db.execute(
                select_active := text(
                    "SELECT COUNT(*) FROM users WHERE status = 'active' AND deleted_at IS NULL"
                )
            )
        ).scalar_one()
        total_messages = (
            await db.execute(
                text("SELECT COUNT(*) FROM messages WHERE deleted_at IS NULL")
            )
        ).scalar_one()
        active_sessions = (
            await db.execute(
                text(
                    "SELECT COUNT(*) FROM user_sessions WHERE revoked_at IS NULL AND expires_at > NOW()"
                )
            )
        ).scalar_one()
    online_count = len(await ws_manager.get_online_user_ids())
    lines = [
        "# HELP sagittariuz_active_employees Total active employee accounts.",
        "# TYPE sagittariuz_active_employees gauge",
        f"sagittariuz_active_employees {int(active_users)}",
        "# HELP sagittariuz_online_employees Currently connected WebSocket users.",
        "# TYPE sagittariuz_online_employees gauge",
        f"sagittariuz_online_employees {online_count}",
        "# HELP sagittariuz_messages_total Non-deleted messages stored.",
        "# TYPE sagittariuz_messages_total gauge",
        f"sagittariuz_messages_total {int(total_messages)}",
        "# HELP sagittariuz_active_sessions_total Active non-expired user sessions.",
        "# TYPE sagittariuz_active_sessions_total gauge",
        f"sagittariuz_active_sessions_total {int(active_sessions)}",
        "",
    ]
    return PlainTextResponse("\n".join(lines), media_type="text/plain; version=0.0.4")


app.include_router(auth.router)
app.include_router(users.router)
app.include_router(employees.router)
app.include_router(departments.router)
app.include_router(conversations.router)
app.include_router(messages.router)
app.include_router(groups.router)
app.include_router(channels.router)
app.include_router(stories.router)
app.include_router(polls.router)
app.include_router(pocket.router)
app.include_router(calls.router)
app.include_router(meetings.router)
app.include_router(files.router)
app.include_router(notifications.router)
app.include_router(search.router)
app.include_router(location.router)
app.include_router(admin.router)
app.include_router(ws_router.router)

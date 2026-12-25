import time
from typing import Callable

from fastapi import HTTPException, Request, status

from app.core.config import get_settings
from app.db.session import get_redis


def rate_limit(
    bucket: str, max_requests: int = 30, window_seconds: int = 60
) -> Callable[..., None]:
    async def dependency(request: Request) -> None:
        settings = get_settings()
        if settings.app_env == "test":
            # In automated tests, only enforce when explicitly testing rate limits
            if request.headers.get("X-Enforce-Rate-Limit") != "1":
                return

        client_ip = (
            request.headers.get("X-Forwarded-For", "").split(",")[0].strip()
            or (request.client.host if request.client else "unknown")
        )
        key = f"rl:{bucket}:{client_ip}:{int(time.time() // window_seconds)}"
        try:
            redis = get_redis()
            current = await redis.incr(key)
            if current == 1:
                await redis.expire(key, window_seconds + 2)
            if current > max_requests:
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail="Too many requests. Please try again shortly.",
                )
        except HTTPException:
            raise
        except Exception:
            # Fail open only if Redis is momentarily unreachable so auth doesn't hard-lock
            return

    return dependency

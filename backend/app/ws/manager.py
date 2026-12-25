import asyncio
import json
import logging
from typing import Any, Optional
import uuid

from fastapi import WebSocket

from app.core.security import utc_now
from app.db.session import get_redis

logger = logging.getLogger(__name__)


class ConnectionManager:
    """Real-time WebSocket hub with Redis Presence, Pub/Sub fanout, and Stream event replay."""

    def __init__(self) -> None:
        self._connections: dict[str, set[WebSocket]] = {}
        self._lock = asyncio.Lock()

    async def connect(
        self, websocket: WebSocket, user_id: uuid.UUID, broadcast_online: bool = True
    ) -> None:
        await websocket.accept()
        uid_str = str(user_id)
        first_socket = False
        async with self._lock:
            bucket = self._connections.setdefault(uid_str, set())
            if not bucket:
                first_socket = True
            bucket.add(websocket)

        try:
            redis = get_redis()
            await redis.sadd("presence:online_users", uid_str)
            await redis.hset(
                "presence:last_seen", uid_str, utc_now().isoformat()
            )
        except Exception as exc:
            logger.warning("Redis presence update failed on connect: %s", exc)

        if first_socket and broadcast_online:
            await self.broadcast_all(
                {
                    "event": "user:online",
                    "data": {"user_id": uid_str, "timestamp": utc_now().isoformat()},
                }
            )

    async def disconnect(
        self, websocket: WebSocket, user_id: uuid.UUID, broadcast_offline: bool = True
    ) -> None:
        uid_str = str(user_id)
        became_empty = False
        async with self._lock:
            bucket = self._connections.get(uid_str)
            if bucket and websocket in bucket:
                bucket.remove(websocket)
                if not bucket:
                    self._connections.pop(uid_str, None)
                    became_empty = True

        if became_empty:
            try:
                redis = get_redis()
                await redis.srem("presence:online_users", uid_str)
                await redis.hset(
                    "presence:last_seen", uid_str, utc_now().isoformat()
                )
            except Exception as exc:
                logger.warning("Redis presence cleanup failed: %s", exc)

            if broadcast_offline:
                await self.broadcast_all(
                    {
                        "event": "user:offline",
                        "data": {
                            "user_id": uid_str,
                            "timestamp": utc_now().isoformat(),
                        },
                    }
                )

    async def send_to_users(
        self,
        user_ids: list[uuid.UUID] | set[uuid.UUID],
        event_name: str,
        data: dict[str, Any],
        persist_for_replay: bool = True,
    ) -> None:
        now_iso = utc_now().isoformat()
        redis = None
        try:
            redis = get_redis()
        except Exception:
            redis = None

        for uid in {str(u) for u in user_ids}:
            stream_id = f"{int(utc_now().timestamp() * 1000)}-0"
            envelope: dict[str, Any] = {
                "event": event_name,
                "data": data,
                "timestamp": now_iso,
            }
            if persist_for_replay and redis is not None:
                try:
                    stream_id = await redis.xadd(
                        f"ws:stream:user:{uid}",
                        {"payload": json.dumps(envelope)},
                        maxlen=300,
                        approximate=True,
                    )
                except Exception:
                    pass
            envelope["event_id"] = stream_id

            sockets = list(self._connections.get(uid, set()))
            for ws in sockets:
                try:
                    await ws.send_json(envelope)
                except Exception:
                    pass

    async def replay_missed_events(
        self, websocket: WebSocket, user_id: uuid.UUID, last_event_id: str
    ) -> int:
        if not last_event_id or "-" not in last_event_id:
            return 0
        count = 0
        try:
            redis = get_redis()
            entries = await redis.xrange(
                f"ws:stream:user:{user_id}", min=f"({last_event_id}", max="+", count=200
            )
            for entry_id, fields in entries:
                raw = fields.get("payload")
                if not raw:
                    continue
                parsed = json.loads(raw)
                parsed["event_id"] = entry_id
                parsed["replayed"] = True
                await websocket.send_json(parsed)
                count += 1
        except Exception as exc:
            logger.warning("WS missed-event replay failed: %s", exc)
        return count

    async def broadcast_all(self, payload: dict[str, Any]) -> None:
        all_sockets: list[WebSocket] = []
        async with self._lock:
            for bucket in self._connections.values():
                all_sockets.extend(bucket)
        for ws in all_sockets:
            try:
                await ws.send_json(payload)
            except Exception:
                pass

    async def get_online_user_ids(self) -> list[str]:
        try:
            redis = get_redis()
            members = await redis.smembers("presence:online_users")
            if members:
                return sorted(members)
        except Exception:
            pass
        return sorted(self._connections.keys())


ws_manager = ConnectionManager()

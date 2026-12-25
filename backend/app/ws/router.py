import json
from typing import Any, Optional
import uuid

from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect
from sqlalchemy import select

from app.core.config import get_settings
from app.core.rbac import authenticate_raw_session_token
from app.core.security import utc_now
from app.db.session import AsyncSessionLocal
from app.models.messaging import ConversationMember, Message, MessageReceipt
from app.ws.manager import ws_manager

router = APIRouter()


async def _get_conversation_member_ids(conversation_id: uuid.UUID) -> list[uuid.UUID]:
    async with AsyncSessionLocal() as db:
        rows = (
            await db.execute(
                select(ConversationMember.user_id).where(
                    ConversationMember.conversation_id == conversation_id
                )
            )
        ).scalars().all()
        return list(rows)


from app.db.session import AsyncSessionLocal, get_redis


@router.websocket("/ws")
async def websocket_endpoint(
    websocket: WebSocket,
    token: Optional[str] = Query(default=None),
    ticket: Optional[str] = Query(default=None),
    last_event_id: Optional[str] = Query(default=None),
) -> None:
    settings = get_settings()
    raw_token = websocket.cookies.get(settings.session_cookie_name) or token
    prehashed_digest: Optional[str] = None
    if not raw_token and ticket:
        try:
            prehashed_digest = await get_redis().getdel(f"ws:ticket:{ticket}")
        except Exception:
            prehashed_digest = None

    async with AsyncSessionLocal() as db:
        try:
            if prehashed_digest:
                ctx = await authenticate_raw_session_token(
                    db, prehashed_digest, prehashed=True
                )
            else:
                ctx = await authenticate_raw_session_token(db, raw_token)
        except Exception:
            await websocket.close(code=4401, reason="Unauthorized")
            return

    user = ctx.user
    user_name = user.profile.full_name if user.profile else user.email
    show_online = bool((user.privacy_settings or {}).get("show_online_status", True))

    await ws_manager.connect(websocket, user.id, broadcast_online=show_online)

    try:
        online_ids = await ws_manager.get_online_user_ids()
        await websocket.send_json(
            {
                "event": "connection:ready",
                "data": {
                    "user_id": str(user.id),
                    "online_user_ids": online_ids,
                },
            }
        )

        if last_event_id:
            await ws_manager.replay_missed_events(websocket, user.id, last_event_id)

        while True:
            raw_msg = await websocket.receive_text()
            try:
                packet: dict[str, Any] = json.loads(raw_msg)
            except json.JSONDecodeError:
                continue

            action = packet.get("action") or packet.get("event")
            req_id = packet.get("req_id")
            data = packet.get("data") or {}

            if action == "ping":
                await websocket.send_json(
                    {"event": "pong", "req_id": req_id, "timestamp": utc_now().isoformat()}
                )
                continue

            if action == "replay:since":
                since_id = str(data.get("last_event_id", ""))
                replayed = await ws_manager.replay_missed_events(
                    websocket, user.id, since_id
                )
                await websocket.send_json(
                    {"event": "ack", "req_id": req_id, "data": {"replayed": replayed}}
                )
                continue

            if action in ("typing:start", "typing:stop"):
                conv_raw = data.get("conversation_id")
                if conv_raw:
                    try:
                        conv_id = uuid.UUID(str(conv_raw))
                        member_ids = await _get_conversation_member_ids(conv_id)
                        if user.id in member_ids:
                            targets = [m for m in member_ids if m != user.id]
                            await ws_manager.send_to_users(
                                targets,
                                "user:typing",
                                {
                                    "conversation_id": str(conv_id),
                                    "user_id": str(user.id),
                                    "user_name": user_name,
                                    "is_typing": action == "typing:start",
                                },
                                persist_for_replay=False,
                            )
                    except ValueError:
                        pass
                if req_id:
                    await websocket.send_json({"event": "ack", "req_id": req_id})
                continue

            if action == "message:ack_read":
                conv_raw = data.get("conversation_id")
                msg_raw = data.get("message_id")
                if conv_raw and msg_raw:
                    try:
                        conv_id = uuid.UUID(str(conv_raw))
                        msg_id = uuid.UUID(str(msg_raw))
                        async with AsyncSessionLocal() as db:
                            cm = (
                                await db.execute(
                                    select(ConversationMember).where(
                                        ConversationMember.conversation_id == conv_id,
                                        ConversationMember.user_id == user.id,
                                    )
                                )
                            ).scalar_one_or_none()
                            msg = await db.get(Message, msg_id)
                            if cm and msg and msg.conversation_id == conv_id:
                                now = utc_now()
                                cm.last_read_message_id = msg_id
                                cm.last_read_at = now
                                cm.unread_count = 0
                                receipt = (
                                    await db.execute(
                                        select(MessageReceipt).where(
                                            MessageReceipt.message_id == msg_id,
                                            MessageReceipt.user_id == user.id,
                                        )
                                    )
                                ).scalar_one_or_none()
                                if receipt is None:
                                    db.add(
                                        MessageReceipt(
                                            message_id=msg_id,
                                            user_id=user.id,
                                            delivered_at=now,
                                            read_at=now,
                                        )
                                    )
                                else:
                                    receipt.read_at = receipt.read_at or now
                                await db.commit()
                                member_ids = await _get_conversation_member_ids(conv_id)
                                if (user.privacy_settings or {}).get(
                                    "show_read_receipts", True
                                ):
                                    await ws_manager.send_to_users(
                                        member_ids,
                                        "message:read",
                                        {
                                            "conversation_id": str(conv_id),
                                            "message_id": str(msg_id),
                                            "reader_id": str(user.id),
                                            "read_at": now.isoformat(),
                                        },
                                    )
                    except ValueError:
                        pass
                if req_id:
                    await websocket.send_json({"event": "ack", "req_id": req_id})
                continue

            if req_id:
                await websocket.send_json({"event": "ack", "req_id": req_id})

    except WebSocketDisconnect:
        pass
    finally:
        await ws_manager.disconnect(
            websocket, user.id, broadcast_offline=show_online
        )

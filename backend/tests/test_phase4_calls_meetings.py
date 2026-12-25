import httpx
import jwt
import pytest

from app.core.config import get_settings
from tests.conftest import login_as


@pytest.mark.asyncio
async def test_audio_video_calls_livekit_jwt_and_missed_calls(
    client: httpx.AsyncClient,
) -> None:
    settings = get_settings()
    transport = client._transport
    async with (
        httpx.AsyncClient(transport=transport, base_url="http://testserver") as caller_c,
        httpx.AsyncClient(transport=transport, base_url="http://testserver") as callee_c,
    ):
        a_login = await login_as(caller_c, "ananya.sharma@sagittariuz.com")
        b_login = await login_as(callee_c, "rohan.kapoor@sagittariuz.com")
        a_csrf = a_login["csrf_token"]
        b_csrf = b_login["csrf_token"]

        dm = await caller_c.post(
            "/api/conversations/direct",
            json={"peer_user_id": b_login["user"]["id"]},
            headers={"X-CSRF-Token": a_csrf},
        )
        conv_id = dm.json()["id"]

        # Start video call
        start_resp = await caller_c.post(
            "/api/calls/start",
            json={"conversation_id": conv_id, "call_type": "video"},
            headers={"X-CSRF-Token": a_csrf},
        )
        assert start_resp.status_code == 201
        call_payload = start_resp.json()
        call_id = call_payload["call"]["id"]
        lk_token = call_payload["token"]

        # Verify short-lived JWT signature & claims using LiveKit API secret
        claims = jwt.decode(
            lk_token, settings.livekit_api_secret, algorithms=["HS256"]
        )
        assert claims["sub"] == a_login["user"]["id"]
        assert claims["video"]["room"] == call_payload["call"]["livekit_room"]
        assert claims["video"]["roomJoin"] is True

        # Callee accepts call -> transitions to active
        acc_resp = await callee_c.post(
            f"/api/calls/{call_id}/accept", headers={"X-CSRF-Token": b_csrf}
        )
        assert acc_resp.status_code == 200
        assert acc_resp.json()["call"]["status"] == "active"

        # End call
        end_resp = await caller_c.post(
            f"/api/calls/{call_id}/end", headers={"X-CSRF-Token": a_csrf}
        )
        assert end_resp.status_code == 200
        assert end_resp.json()["status"] == "ended"

        # Unanswered call becomes missed
        start2 = await caller_c.post(
            "/api/calls/start",
            json={"conversation_id": conv_id, "call_type": "audio"},
            headers={"X-CSRF-Token": a_csrf},
        )
        call2_id = start2.json()["call"]["id"]
        end2 = await caller_c.post(
            f"/api/calls/{call2_id}/end", headers={"X-CSRF-Token": a_csrf}
        )
        assert end2.status_code == 200
        assert end2.json()["status"] == "missed"

        missed_hist = await callee_c.get("/api/calls?missed_only=true")
        assert any(c["id"] == call2_id for c in missed_hist.json())


@pytest.mark.asyncio
async def test_schedule_and_join_meeting_waiting_room_and_recording(
    client: httpx.AsyncClient,
) -> None:
    # Scenario 10: Employees schedule and join a meeting
    transport = client._transport
    async with (
        httpx.AsyncClient(transport=transport, base_url="http://testserver") as host_c,
        httpx.AsyncClient(transport=transport, base_url="http://testserver") as attendee_c,
    ):
        h_login = await login_as(host_c, "ananya.sharma@sagittariuz.com")
        att_login = await login_as(attendee_c, "meera.iyer@sagittariuz.com")
        h_csrf = h_login["csrf_token"]
        att_csrf = att_login["csrf_token"]

        create_resp = await host_c.post(
            "/api/meetings",
            json={
                "title": "Design & Frontend Weekly Sync",
                "description": "Component review and screen share walkthrough",
                "waiting_room_enabled": True,
                "access_level": "invited_only",
                "invitee_ids": [att_login["user"]["id"]],
            },
            headers={"X-CSRF-Token": h_csrf},
        )
        assert create_resp.status_code == 201
        mtg = create_resp.json()
        mtg_id = mtg["id"]
        mtg_code = mtg["meeting_code"]

        # Lookup by unique meeting code
        by_code = await attendee_c.get(f"/api/meetings/code/{mtg_code}")
        assert by_code.status_code == 200
        assert by_code.json()["id"] == mtg_id

        # First join attempt places attendee in waiting room
        join1 = await attendee_c.post(
            f"/api/meetings/{mtg_id}/join", headers={"X-CSRF-Token": att_csrf}
        )
        assert join1.status_code == 200
        assert join1.json()["status"] == "waiting_room"
        assert join1.json()["token"] is None

        # Host admits attendee from waiting room
        admit = await host_c.post(
            f"/api/meetings/{mtg_id}/admit/{att_login['user']['id']}",
            headers={"X-CSRF-Token": h_csrf},
        )
        assert admit.status_code == 200

        # Attendee now joins and receives LiveKit room token
        join2 = await attendee_c.post(
            f"/api/meetings/{mtg_id}/join", headers={"X-CSRF-Token": att_csrf}
        )
        assert join2.status_code == 200
        assert join2.json()["status"] == "joined"
        assert join2.json()["token"] is not None

        # Team Leader (Ananya) has 'meetings:record' permission and starts recording -> posts notice in meeting chat
        rec_ctrl = await host_c.post(
            f"/api/meetings/{mtg_id}/host-control",
            json={"action": "start_recording"},
            headers={"X-CSRF-Token": h_csrf},
        )
        assert rec_ctrl.status_code == 200
        assert rec_ctrl.json()["recording_enabled"] is True

        chat_msgs = await attendee_c.get(
            f"/api/messages?conversation_id={mtg['conversation_id']}"
        )
        assert any(
            "Recording started" in m["content"]
            for m in chat_msgs.json()["items"]
        )

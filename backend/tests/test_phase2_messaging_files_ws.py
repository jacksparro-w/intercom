import uuid

from fastapi.testclient import TestClient
import httpx
import pytest

from app.main import app
from app.services.scanner import EICAR_SIGNATURE
from tests.conftest import login_as

VALID_PNG_BYTES = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0"
    b"\x00\x00\x03\x01\x01\x00\xc9\xfe\x92\xef\x00\x00\x00\x00IEND\xaeB`\x82"
)
VALID_PDF_BYTES = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\n%%EOF\n"
VALID_WEBM_BYTES = b"\x1a\x45\xdf\xa3\x93\x42\x82\x88matroska\x00\x00"


@pytest.mark.asyncio
async def test_direct_messaging_and_private_acl_protection(
    client: httpx.AsyncClient,
) -> None:
    transport = client._transport
    async with (
        httpx.AsyncClient(transport=transport, base_url="http://testserver") as emp_a,
        httpx.AsyncClient(transport=transport, base_url="http://testserver") as emp_b,
        httpx.AsyncClient(transport=transport, base_url="http://testserver") as outsider,
    ):
        a_login = await login_as(emp_a, "ananya.sharma@sagittariuz.com")
        b_login = await login_as(emp_b, "meera.iyer@sagittariuz.com")
        c_login = await login_as(outsider, "rohan.kapoor@sagittariuz.com")

        a_csrf = a_login["csrf_token"]
        b_csrf = b_login["csrf_token"]
        _ = c_login["csrf_token"]
        b_uid = b_login["user"]["id"]

        # Create/open 1:1 DM between Employee A (Ananya) and Employee B (Meera)
        dm_resp = await emp_a.post(
            "/api/conversations/direct",
            json={"peer_user_id": b_uid},
            headers={"X-CSRF-Token": a_csrf},
        )
        assert dm_resp.status_code == 201
        conv_id = dm_resp.json()["id"]

        # Scenario 1: Employee A sends idempotent message to Employee B
        c_msg_id = f"client-{uuid.uuid4().hex}"
        send_resp = await emp_a.post(
            "/api/messages",
            json={
                "conversation_id": conv_id,
                "content": "Hi Meera, sharing the updated Q1 mobile tokens!",
                "client_msg_id": c_msg_id,
            },
            headers={"X-CSRF-Token": a_csrf},
        )
        assert send_resp.status_code == 201
        msg_1 = send_resp.json()

        # Idempotent retry returns exact same message ID
        dup_resp = await emp_a.post(
            "/api/messages",
            json={
                "conversation_id": conv_id,
                "content": "Hi Meera, sharing the updated Q1 mobile tokens!",
                "client_msg_id": c_msg_id,
            },
            headers={"X-CSRF-Token": a_csrf},
        )
        assert dup_resp.status_code == 201
        assert dup_resp.json()["id"] == msg_1["id"]

        # Scenario 2 & 3: Employee B reads and replies
        b_hist = await emp_b.get(f"/api/messages?conversation_id={conv_id}")
        assert b_hist.status_code == 200
        assert any(m["id"] == msg_1["id"] for m in b_hist.json()["items"])

        reply_resp = await emp_b.post(
            "/api/messages",
            json={
                "conversation_id": conv_id,
                "content": "Looks super clean, Ananya!",
                "reply_to_id": msg_1["id"],
            },
            headers={"X-CSRF-Token": b_csrf},
        )
        assert reply_resp.status_code == 201
        reply_id = reply_resp.json()["id"]
        assert reply_resp.json()["reply_preview"]["id"] == msg_1["id"]

        # Scenario 4: Employee A sees the reply, reacts, pins, stars, and edits own message
        rx_resp = await emp_a.post(
            f"/api/messages/{reply_id}/reactions",
            json={"emoji": "👍"},
            headers={"X-CSRF-Token": a_csrf},
        )
        assert rx_resp.status_code == 200
        assert rx_resp.json()["reactions"][0]["emoji"] == "👍"

        pin_resp = await emp_a.post(
            f"/api/messages/{reply_id}/pin", headers={"X-CSRF-Token": a_csrf}
        )
        assert pin_resp.status_code == 200

        star_resp = await emp_a.post(
            f"/api/messages/{reply_id}/star", headers={"X-CSRF-Token": a_csrf}
        )
        assert star_resp.status_code == 200

        edit_resp = await emp_a.patch(
            f"/api/messages/{msg_1['id']}",
            json={"content": "Hi Meera, sharing the FINAL Q1 mobile tokens!"},
            headers={"X-CSRF-Token": a_csrf},
        )
        assert edit_resp.status_code == 200
        assert edit_resp.json()["edited_at"] is not None

        # Scenario 12: Unauthorized user (Rohan) CANNOT read Ananya & Meera's private DM
        unauth_read = await outsider.get(f"/api/messages?conversation_id={conv_id}")
        assert unauth_read.status_code == 403


@pytest.mark.asyncio
async def test_group_creation_three_members_permissions_and_ownership(
    client: httpx.AsyncClient,
) -> None:
    # Scenarios 5, 6, 7
    transport = client._transport
    async with (
        httpx.AsyncClient(transport=transport, base_url="http://testserver") as creator,
        httpx.AsyncClient(transport=transport, base_url="http://testserver") as member1,
    ):
        c_login = await login_as(creator, "ananya.sharma@sagittariuz.com")
        m1_login = await login_as(member1, "rohan.kapoor@sagittariuz.com")
        c_csrf = c_login["csrf_token"]
        m1_csrf = m1_login["csrf_token"]

        dir_resp = await creator.get("/api/employees")
        emp_ids = [
            e["user_id"]
            for e in dir_resp.json()["items"]
            if e["email"]
            in {
                "rohan.kapoor@sagittariuz.com",
                "meera.iyer@sagittariuz.com",
                "vikram.rao@sagittariuz.com",
            }
        ]
        assert len(emp_ids) == 3

        # Employee A creates a group and adds 3 employees
        grp_resp = await creator.post(
            "/api/groups",
            json={
                "name": f"Mobile Release Taskforce {uuid.uuid4().hex[:4]}",
                "description": "Cross-functional launch squad",
                "member_ids": emp_ids,
            },
            headers={"X-CSRF-Token": c_csrf},
        )
        assert grp_resp.status_code == 201
        grp = grp_resp.json()
        assert len(grp["members"]) == 4
        grp_id = grp["id"]
        grp_conv_id = grp["conversation_id"]

        # Member communicates in the group
        m_post = await member1.post(
            "/api/messages",
            json={
                "conversation_id": grp_conv_id,
                "content": "Backend readiness checks complete for launch!",
            },
            headers={"X-CSRF-Token": m1_csrf},
        )
        assert m_post.status_code == 201

        # Restrict sending messages to admins_only -> regular member is blocked from posting
        pol_resp = await creator.patch(
            f"/api/groups/{grp_id}",
            json={"permission_policy": {"who_can_send_messages": "admins_only"}},
            headers={"X-CSRF-Token": c_csrf},
        )
        assert pol_resp.status_code == 200

        blocked_post = await member1.post(
            "/api/messages",
            json={"conversation_id": grp_conv_id, "content": "Should be blocked"},
            headers={"X-CSRF-Token": m1_csrf},
        )
        assert blocked_post.status_code == 403

        # Transfer ownership to Rohan -> now Rohan is owner and can post
        xfer = await creator.post(
            f"/api/groups/{grp_id}/transfer-ownership",
            json={"new_owner_id": m1_login["user"]["id"]},
            headers={"X-CSRF-Token": c_csrf},
        )
        assert xfer.status_code == 200
        assert xfer.json()["owner_id"] == m1_login["user"]["id"]

        owner_post = await member1.post(
            "/api/messages",
            json={"conversation_id": grp_conv_id, "content": "Posting as new group owner!"},
            headers={"X-CSRF-Token": m1_csrf},
        )
        assert owner_post.status_code == 201


@pytest.mark.asyncio
async def test_file_upload_s3_signed_url_malware_and_acl(
    client: httpx.AsyncClient,
) -> None:
    # Scenario 11: Upload & download files + malware & magic-byte validation + ACL
    transport = client._transport
    async with (
        httpx.AsyncClient(transport=transport, base_url="http://testserver") as uploader,
        httpx.AsyncClient(transport=transport, base_url="http://testserver") as peer,
        httpx.AsyncClient(transport=transport, base_url="http://testserver") as outsider,
    ):
        u_login = await login_as(uploader, "rohan.kapoor@sagittariuz.com")
        p_login = await login_as(peer, "meera.iyer@sagittariuz.com")
        _ = await login_as(outsider, "priya.nair@sagittariuz.com")
        u_csrf = u_login["csrf_token"]

        dm = await uploader.post(
            "/api/conversations/direct",
            json={"peer_user_id": p_login["user"]["id"]},
            headers={"X-CSRF-Token": u_csrf},
        )
        conv_id = dm.json()["id"]

        # 1. Valid PDF upload into private MinIO S3 bucket
        up_pdf = await uploader.post(
            "/api/files/upload",
            data={"conversation_id": conv_id, "visibility_scope": "conversation"},
            files={"file": ("architecture-spec.pdf", VALID_PDF_BYTES, "application/pdf")},
            headers={"X-CSRF-Token": u_csrf},
        )
        assert up_pdf.status_code == 201, up_pdf.text
        pdf_meta = up_pdf.json()
        assert pdf_meta["scan_status"] == "clean"
        assert "X-Amz-Signature" in pdf_meta["download_url"]

        # Verify actual download from live MinIO container via presigned URL!
        async with httpx.AsyncClient() as external_http:
            dl = await external_http.get(pdf_meta["download_url"])
            assert dl.status_code == 200
            assert dl.content == VALID_PDF_BYTES

        # Peer in conversation CAN fetch signed URL; outsider CANNOT (403)
        peer_get = await peer.get(f"/api/files/{pdf_meta['id']}")
        assert peer_get.status_code == 200
        outsider_get = await outsider.get(f"/api/files/{pdf_meta['id']}")
        assert outsider_get.status_code == 403

        # 2. Voice message (.webm) upload + attach to voice message
        up_voice = await uploader.post(
            "/api/files/upload",
            data={"conversation_id": conv_id, "visibility_scope": "conversation"},
            files={"file": ("voice-note.webm", VALID_WEBM_BYTES, "audio/webm")},
            headers={"X-CSRF-Token": u_csrf},
        )
        assert up_voice.status_code == 201
        voice_msg = await uploader.post(
            "/api/messages",
            json={
                "conversation_id": conv_id,
                "message_type": "voice",
                "content": "Voice message",
                "attachment_file_ids": [up_voice.json()["id"]],
                "voice_duration_seconds": 9,
            },
            headers={"X-CSRF-Token": u_csrf},
        )
        assert voice_msg.status_code == 201
        assert voice_msg.json()["attachments"][0]["attachment_kind"] == "voice"
        assert voice_msg.json()["attachments"][0]["duration_seconds"] == 9

        # 3. Disguised Windows executable renamed to .pdf is rejected (400)
        bad_exe = await uploader.post(
            "/api/files/upload",
            files={"file": ("invoice.pdf", b"MZ\x90\x00\x03\x00", "application/pdf")},
            headers={"X-CSRF-Token": u_csrf},
        )
        assert bad_exe.status_code == 400

        # 4. EICAR malware payload inside valid PDF header is quarantined & blocked (422)
        eicar_pdf = await uploader.post(
            "/api/files/upload",
            files={
                "file": (
                    "infected.pdf",
                    b"%PDF-1.4\n" + EICAR_SIGNATURE,
                    "application/pdf",
                )
            },
            headers={"X-CSRF-Token": u_csrf},
        )
        assert eicar_pdf.status_code == 422


def test_websocket_realtime_delivery_typing_and_replay() -> None:
    # Real WebSocket handshake + presence + instant message:new + Redis Stream replay
    with TestClient(app) as server:
        res_b = server.post(
            "/api/auth/login",
            json={
                "email": "rohan.kapoor@sagittariuz.com",
                "password": "Sagittariuz@2026!",
            },
        )
        assert res_b.status_code == 200
        rohan_id = res_b.json()["user"]["id"]
        b_session_cookie = server.cookies.get("sgz_session")
        assert b_session_cookie is not None

        # Connect Rohan's WebSocket using his session token, then log in Ananya to send message
        with server.websocket_connect(f"/ws?token={b_session_cookie}") as ws_b:
            first = ws_b.receive_json()
            second = ws_b.receive_json()
            assert {first["event"], second["event"]} == {
                "user:online",
                "connection:ready",
            }

            res_a = server.post(
                "/api/auth/login",
                json={
                    "email": "ananya.sharma@sagittariuz.com",
                    "password": "Sagittariuz@2026!",
                },
            )
            assert res_a.status_code == 200
            csrf_a = res_a.json()["csrf_token"]

            dm = server.post(
                "/api/conversations/direct",
                json={"peer_user_id": rohan_id},
                headers={"X-CSRF-Token": csrf_a},
            )
            conv_id = dm.json()["id"]

            sent = server.post(
                "/api/messages",
                json={
                    "conversation_id": conv_id,
                    "content": "Instant WebSocket delivery verification!",
                },
                headers={"X-CSRF-Token": csrf_a},
            )
            assert sent.status_code == 201
            sent_id = sent.json()["id"]

            received_events = []
            last_event_id = None
            for _ in range(5):
                pkt = ws_b.receive_json()
                received_events.append(pkt)
                if pkt.get("event_id"):
                    last_event_id = pkt["event_id"]
                if pkt.get("event") == "message:new" and pkt["data"]["id"] == sent_id:
                    break

            assert any(
                e.get("event") == "message:new" and e["data"]["id"] == sent_id
                for e in received_events
            )
            assert last_event_id is not None

            # Send second message while B disconnects, then reconnect with last_event_id to verify replay
        missed = server.post(
            "/api/messages",
            json={
                "conversation_id": conv_id,
                "content": "Message sent while WS was disconnected!",
            },
            headers={"X-CSRF-Token": csrf_a},
        )
        assert missed.status_code == 201
        missed_id = missed.json()["id"]

        with server.websocket_connect(
            f"/ws?token={b_session_cookie}&last_event_id={last_event_id}"
        ) as ws_b_reconnected:
            replayed = []
            for _ in range(6):
                pkt = ws_b_reconnected.receive_json()
                replayed.append(pkt)
                if (
                    pkt.get("event") == "message:new"
                    and pkt.get("data", {}).get("id") == missed_id
                ):
                    break
            assert any(
                e.get("event") == "message:new"
                and e.get("data", {}).get("id") == missed_id
                and e.get("replayed") is True
                for e in replayed
            )

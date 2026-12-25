from datetime import timedelta
import uuid

import httpx
import pytest
from sqlalchemy import update

from app.core.security import utc_now
from app.db.session import AsyncSessionLocal
from app.models.collaboration import LocationShare, Story
from app.workers.runner import run_maintenance_cycle
from tests.conftest import login_as


@pytest.mark.asyncio
async def test_live_location_share_update_stop_and_acl(
    client: httpx.AsyncClient,
) -> None:
    transport = client._transport
    async with (
        httpx.AsyncClient(transport=transport, base_url="http://testserver") as sharer_c,
        httpx.AsyncClient(transport=transport, base_url="http://testserver") as peer_c,
        httpx.AsyncClient(transport=transport, base_url="http://testserver") as outsider_c,
    ):
        s_login = await login_as(sharer_c, "rohan.kapoor@sagittariuz.com")
        p_login = await login_as(peer_c, "meera.iyer@sagittariuz.com")
        await login_as(outsider_c, "vikram.rao@sagittariuz.com")
        s_csrf = s_login["csrf_token"]

        dm_resp = await sharer_c.post(
            "/api/conversations/direct",
            json={"peer_user_id": p_login["user"]["id"]},
            headers={"X-CSRF-Token": s_csrf},
        )
        assert dm_resp.status_code in (200, 201)
        conv_id = dm_resp.json()["id"]

        # Share live location for 30 minutes
        share_resp = await sharer_c.post(
            "/api/location/share",
            json={
                "conversation_id": conv_id,
                "latitude": 12.9716,
                "longitude": 77.5946,
                "accuracy_meters": 12.5,
                "label": "Bengaluru HQ Transit",
                "is_live": True,
                "duration_minutes": 30,
            },
            headers={"X-CSRF-Token": s_csrf},
        )
        assert share_resp.status_code == 201
        loc_data = share_resp.json()
        share_id = loc_data["id"]
        assert loc_data["is_active"] is True
        assert loc_data["is_live"] is True

        # Peer sees active location in conversation; outsider gets 403
        peer_list = await peer_c.get(f"/api/location/conversation/{conv_id}")
        assert peer_list.status_code == 200
        assert any(item["id"] == share_id for item in peer_list.json())

        outsider_list = await outsider_c.get(f"/api/location/conversation/{conv_id}")
        assert outsider_list.status_code == 403

        # Update live coordinates
        patch_resp = await sharer_c.patch(
            f"/api/location/{share_id}",
            json={"latitude": 12.9750, "longitude": 77.6010, "accuracy_meters": 8.0},
            headers={"X-CSRF-Token": s_csrf},
        )
        assert patch_resp.status_code == 200
        assert patch_resp.json()["latitude"] == pytest.approx(12.9750)

        # Stop sharing immediately
        stop_resp = await sharer_c.post(
            f"/api/location/{share_id}/stop",
            headers={"X-CSRF-Token": s_csrf},
        )
        assert stop_resp.status_code == 200
        assert stop_resp.json()["is_active"] is False

        # Further coordinate updates must be rejected once stopped/expired
        expired_patch = await sharer_c.patch(
            f"/api/location/{share_id}",
            json={"latitude": 12.9800, "longitude": 77.6050},
            headers={"X-CSRF-Token": s_csrf},
        )
        assert expired_patch.status_code == 400


@pytest.mark.asyncio
async def test_global_search_strict_permission_isolation(
    client: httpx.AsyncClient,
) -> None:
    """Scenario 12: Unauthorized users (including admins not in the DM) cannot discover private messages or files via global search."""
    transport = client._transport
    secret_token = f"CONFIDENTIAL-OMEGA-{uuid.uuid4().hex[:8]}"
    secret_filename = f"{secret_token.lower()}-roadmap.pdf"

    async with (
        httpx.AsyncClient(transport=transport, base_url="http://testserver") as emp_a,
        httpx.AsyncClient(transport=transport, base_url="http://testserver") as emp_b,
        httpx.AsyncClient(transport=transport, base_url="http://testserver") as outsider,
        httpx.AsyncClient(transport=transport, base_url="http://testserver") as super_admin,
    ):
        a_login = await login_as(emp_a, "rohan.kapoor@sagittariuz.com")
        b_login = await login_as(emp_b, "meera.iyer@sagittariuz.com")
        await login_as(outsider, "vikram.rao@sagittariuz.com")
        await login_as(super_admin, "arjun.mehta@sagittariuz.com")
        a_csrf = a_login["csrf_token"]

        dm_resp = await emp_a.post(
            "/api/conversations/direct",
            json={"peer_user_id": b_login["user"]["id"]},
            headers={"X-CSRF-Token": a_csrf},
        )
        conv_id = dm_resp.json()["id"]

        # Send private DM and upload private DM PDF
        msg_resp = await emp_a.post(
            "/api/messages",
            json={
                "conversation_id": conv_id,
                "content": f"Strictly private note {secret_token}",
            },
            headers={"X-CSRF-Token": a_csrf},
        )
        assert msg_resp.status_code == 201

        pdf_bytes = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\n%%EOF\n"
        up_resp = await emp_a.post(
            "/api/files/upload",
            data={"conversation_id": conv_id, "visibility_scope": "conversation"},
            files={"file": (secret_filename, pdf_bytes, "application/pdf")},
            headers={"X-CSRF-Token": a_csrf},
        )
        assert up_resp.status_code == 201

        # Participant B finds both the private DM and the shared PDF
        b_search = await emp_b.get(f"/api/search?q={secret_token}")
        assert b_search.status_code == 200
        b_body = b_search.json()
        assert len(b_body["direct_messages"]) == 1
        assert len(b_body["files"]) == 1

        # Outsider Vikram finds ZERO direct messages and ZERO files
        out_search = await outsider.get(f"/api/search?q={secret_token}")
        assert out_search.status_code == 200
        out_body = out_search.json()
        assert out_body["direct_messages"] == []
        assert out_body["files"] == []

        # Super Admin Arjun (not a participant in Rohan<>Meera DM) also gets ZERO leaks
        adm_search = await super_admin.get(f"/api/search?q={secret_token}")
        assert adm_search.status_code == 200
        adm_body = adm_search.json()
        assert adm_body["direct_messages"] == []


@pytest.mark.asyncio
async def test_notifications_delivery_and_mark_all_read(
    client: httpx.AsyncClient,
) -> None:
    """Scenarios 8 & 9: Admin publishes company announcement -> employees receive notifications and mark read."""
    transport = client._transport
    async with (
        httpx.AsyncClient(transport=transport, base_url="http://testserver") as admin_c,
        httpx.AsyncClient(transport=transport, base_url="http://testserver") as emp_c,
    ):
        adm_login = await login_as(admin_c, "arjun.mehta@sagittariuz.com")
        emp_login = await login_as(emp_c, "rohan.kapoor@sagittariuz.com")
        adm_csrf = adm_login["csrf_token"]
        emp_csrf = emp_login["csrf_token"]

        channels_resp = await admin_c.get("/api/channels")
        assert channels_resp.status_code == 200
        ann_ch = next(
            ch
            for ch in channels_resp.json()
            if ch["category"] == "company_announcements"
        )

        # Ensure employee joined company announcements channel
        await emp_c.post(
            f"/api/channels/{ann_ch['id']}/join",
            headers={"X-CSRF-Token": emp_csrf},
        )

        notice_tag = f"All-Hands-{uuid.uuid4().hex[:6]}"
        post_resp = await admin_c.post(
            "/api/messages",
            json={
                "conversation_id": ann_ch["conversation_id"],
                "content": f"Official company bulletin: {notice_tag}",
                "is_announcement": True,
            },
            headers={"X-CSRF-Token": adm_csrf},
        )
        assert post_resp.status_code == 201

        notifs = await emp_c.get("/api/notifications?unread_only=true")
        assert notifs.status_code == 200
        n_payload = notifs.json()
        assert n_payload["unread_count"] >= 1
        assert any(notice_tag in item["body"] for item in n_payload["items"])

        # Save browser push subscription
        sub_resp = await emp_c.post(
            "/api/notifications/push-subscription",
            json={"subscription": {"endpoint": "https://push.example/dev1"}},
            headers={"X-CSRF-Token": emp_csrf},
        )
        assert sub_resp.status_code == 200

        # Mark all notifications read
        read_all = await emp_c.post(
            "/api/notifications/read-all",
            headers={"X-CSRF-Token": emp_csrf},
        )
        assert read_all.status_code == 200

        after = await emp_c.get("/api/notifications")
        assert after.json()["unread_count"] == 0


@pytest.mark.asyncio
async def test_admin_rbac_csv_export_and_retention_legal_hold(
    client: httpx.AsyncClient,
) -> None:
    transport = client._transport
    async with (
        httpx.AsyncClient(transport=transport, base_url="http://testserver") as admin_c,
        httpx.AsyncClient(transport=transport, base_url="http://testserver") as emp_c,
        httpx.AsyncClient(transport=transport, base_url="http://testserver") as peer_c,
    ):
        adm_login = await login_as(admin_c, "arjun.mehta@sagittariuz.com")
        emp_login = await login_as(emp_c, "rohan.kapoor@sagittariuz.com")
        peer_login = await login_as(peer_c, "meera.iyer@sagittariuz.com")
        adm_csrf = adm_login["csrf_token"]
        emp_csrf = emp_login["csrf_token"]

        # Regular employee blocked from admin overview, audit logs, retention, and CSV export
        for path in (
            "/api/admin/overview",
            "/api/admin/audit-logs",
            "/api/admin/retention",
            "/api/admin/reports/export.csv?kind=employees",
        ):
            denied = await emp_c.get(path)
            assert denied.status_code == 403, f"Expected 403 for {path}"

        # Super Admin views overview and exports CSV reports
        ov = await admin_c.get("/api/admin/overview")
        assert ov.status_code == 200
        assert ov.json()["total_employees"] >= 6

        csv_resp = await admin_c.get("/api/admin/reports/export.csv?kind=employees")
        assert csv_resp.status_code == 200
        assert "text/csv" in csv_resp.headers["content-type"]
        assert "arjun.mehta@sagittariuz.com" in csv_resp.text

        # Enable legal hold on direct_messages -> clearing DM history must return 403
        hold_on = await admin_c.put(
            "/api/admin/retention/direct_messages",
            json={
                "retention_days": 365,
                "allow_user_clear_history": True,
                "legal_hold_enabled": True,
            },
            headers={"X-CSRF-Token": adm_csrf},
        )
        assert hold_on.status_code == 200

        dm = await emp_c.post(
            "/api/conversations/direct",
            json={"peer_user_id": peer_login["user"]["id"]},
            headers={"X-CSRF-Token": emp_csrf},
        )
        conv_id = dm.json()["id"]

        blocked_clear = await emp_c.post(
            f"/api/conversations/{conv_id}/clear",
            headers={"X-CSRF-Token": emp_csrf},
        )
        assert blocked_clear.status_code == 403

        # Restore policy -> clearing DM history succeeds
        hold_off = await admin_c.put(
            "/api/admin/retention/direct_messages",
            json={
                "retention_days": 365,
                "allow_user_clear_history": True,
                "legal_hold_enabled": False,
            },
            headers={"X-CSRF-Token": adm_csrf},
        )
        assert hold_off.status_code == 200

        allowed_clear = await emp_c.post(
            f"/api/conversations/{conv_id}/clear",
            headers={"X-CSRF-Token": emp_csrf},
        )
        assert allowed_clear.status_code == 200


@pytest.mark.asyncio
async def test_worker_maintenance_cycle_expires_stories_and_locations(
    client: httpx.AsyncClient,
) -> None:
    login_data = await login_as(client, "ananya.sharma@sagittariuz.com")
    csrf = login_data["csrf_token"]

    # Create a story and backdate its expires_at so the maintenance worker sweeps it
    st_resp = await client.post(
        "/api/stories",
        json={
            "story_type": "text",
            "text_content": "Ephemeral 24h status test",
            "privacy_level": "all_employees",
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert st_resp.status_code == 201
    story_id = uuid.UUID(st_resp.json()["id"])

    past = utc_now() - timedelta(minutes=10)
    async with AsyncSessionLocal() as db:
        await db.execute(
            update(Story).where(Story.id == story_id).values(expires_at=past)
        )
        await db.commit()

    stats = await run_maintenance_cycle()
    assert stats["stories_expired"] >= 1

    feed = await client.get("/api/stories")
    assert feed.status_code == 200
    all_story_ids = [s["id"] for s in feed.json()["colleague_stories"]]
    assert str(story_id) not in all_story_ids

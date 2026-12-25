import httpx
import pytest

from tests.conftest import login_as


@pytest.mark.asyncio
async def test_company_announcement_channel_publisher_restriction_and_comments(
    client: httpx.AsyncClient,
) -> None:
    # Scenario 8: Admin publishes company announcement; regular employee cannot publish top-level post
    transport = client._transport
    async with (
        httpx.AsyncClient(transport=transport, base_url="http://testserver") as admin_c,
        httpx.AsyncClient(transport=transport, base_url="http://testserver") as emp_c,
    ):
        admin_data = await login_as(admin_c, "arjun.mehta@sagittariuz.com")
        emp_data = await login_as(emp_c, "rohan.kapoor@sagittariuz.com")
        admin_csrf = admin_data["csrf_token"]
        emp_csrf = emp_data["csrf_token"]

        channels_resp = await emp_c.get("/api/channels?category=company_announcements")
        assert channels_resp.status_code == 200
        comp_ch = channels_resp.json()[0]
        conv_id = comp_ch["conversation_id"]

        # Regular employee CANNOT publish top-level post in company-wide announcement channel
        emp_post = await emp_c.post(
            "/api/messages",
            json={
                "conversation_id": conv_id,
                "content": "Unauthorized announcement attempt",
            },
            headers={"X-CSRF-Token": emp_csrf},
        )
        assert emp_post.status_code == 403

        # Super Admin CAN publish official announcement
        adm_post = await admin_c.post(
            "/api/messages",
            json={
                "conversation_id": conv_id,
                "content": "Q1 All-Hands Townhall will take place Friday at 4:00 PM IST.",
                "message_type": "announcement",
                "is_announcement": True,
            },
            headers={"X-CSRF-Token": admin_csrf},
        )
        assert adm_post.status_code == 201
        ann_id = adm_post.json()["id"]

        # Employee CAN comment in thread where comments_enabled is True
        comment = await emp_c.post(
            "/api/messages",
            json={
                "conversation_id": conv_id,
                "content": "Looking forward to the townhall!",
                "thread_parent_id": ann_id,
            },
            headers={"X-CSRF-Token": emp_csrf},
        )
        assert comment.status_code == 201


@pytest.mark.asyncio
async def test_stories_privacy_reactions_and_muting(
    client: httpx.AsyncClient,
) -> None:
    transport = client._transport
    async with (
        httpx.AsyncClient(transport=transport, base_url="http://testserver") as author_c,
        httpx.AsyncClient(transport=transport, base_url="http://testserver") as viewer_c,
    ):
        a_login = await login_as(author_c, "meera.iyer@sagittariuz.com")
        v_login = await login_as(viewer_c, "rohan.kapoor@sagittariuz.com")
        a_csrf = a_login["csrf_token"]
        v_csrf = v_login["csrf_token"]

        # Regular employee cannot publish Company Update story
        forbid_cu = await author_c.post(
            "/api/stories",
            json={
                "media_type": "text",
                "text_content": "Fake company update",
                "is_company_update": True,
            },
            headers={"X-CSRF-Token": a_csrf},
        )
        assert forbid_cu.status_code == 403

        # Regular employee publishes colleague story
        st_resp = await author_c.post(
            "/api/stories",
            json={
                "media_type": "text",
                "text_content": "Shipping accessible native dialog primitives!",
                "emoji_badge": "🎨",
                "visibility": "all_employees",
            },
            headers={"X-CSRF-Token": a_csrf},
        )
        assert st_resp.status_code == 201
        story_id = st_resp.json()["id"]

        # Viewer views & reacts
        vw = await viewer_c.post(
            f"/api/stories/{story_id}/view", headers={"X-CSRF-Token": v_csrf}
        )
        assert vw.status_code == 200
        rx = await viewer_c.post(
            f"/api/stories/{story_id}/react",
            json={"emoji": "🎉"},
            headers={"X-CSRF-Token": v_csrf},
        )
        assert rx.status_code == 200

        # Viewer mutes author -> author's stories hidden from viewer feed by default
        mute = await viewer_c.post(
            f"/api/stories/mutes/{a_login['user']['id']}",
            headers={"X-CSRF-Token": v_csrf},
        )
        assert mute.status_code == 200

        feed = await viewer_c.get("/api/stories")
        assert all(
            s["author_id"] != a_login["user"]["id"]
            for s in feed.json()["colleague_stories"]
        )

        # Unmute restores feed
        await viewer_c.delete(
            f"/api/stories/mutes/{a_login['user']['id']}",
            headers={"X-CSRF-Token": v_csrf},
        )


@pytest.mark.asyncio
async def test_polls_voting_anonymity_and_closing(
    client: httpx.AsyncClient,
) -> None:
    transport = client._transport
    async with (
        httpx.AsyncClient(transport=transport, base_url="http://testserver") as creator_c,
        httpx.AsyncClient(transport=transport, base_url="http://testserver") as voter_c,
    ):
        c_login = await login_as(creator_c, "vikram.rao@sagittariuz.com")
        v_login = await login_as(voter_c, "rohan.kapoor@sagittariuz.com")
        c_csrf = c_login["csrf_token"]
        v_csrf = v_login["csrf_token"]

        ch_list = await creator_c.get("/api/channels?category=engineering")
        eng_conv_id = ch_list.json()[0]["conversation_id"]

        poll_resp = await creator_c.post(
            "/api/polls",
            json={
                "conversation_id": eng_conv_id,
                "question": "Which day works best for the Engineering Retro?",
                "options": ["Wednesday", "Thursday", "Friday"],
                "is_multiple_choice": False,
                "is_anonymous": True,
            },
            headers={"X-CSRF-Token": c_csrf},
        )
        assert poll_resp.status_code == 201
        poll = poll_resp.json()
        poll_id = poll["id"]
        opt_thu_id = poll["options"][1]["id"]

        vote_resp = await voter_c.post(
            f"/api/polls/{poll_id}/vote",
            json={"option_ids": [opt_thu_id]},
            headers={"X-CSRF-Token": v_csrf},
        )
        assert vote_resp.status_code == 200
        voted_poll = vote_resp.json()
        assert voted_poll["total_votes"] == 1
        assert voted_poll["options"][1]["percentage"] == 100.0
        # Anonymous poll never exposes voter_names
        assert voted_poll["options"][1]["voter_names"] == []

        # Close poll -> further votes rejected
        close_resp = await creator_c.post(
            f"/api/polls/{poll_id}/close", headers={"X-CSRF-Token": c_csrf}
        )
        assert close_resp.status_code == 200
        assert close_resp.json()["is_closed"] is True

        late_vote = await creator_c.post(
            f"/api/polls/{poll_id}/vote",
            json={"option_ids": [opt_thu_id]},
            headers={"X-CSRF-Token": c_csrf},
        )
        assert late_vote.status_code == 400


@pytest.mark.asyncio
async def test_pocket_strict_owner_isolation_and_org_hierarchy(
    client: httpx.AsyncClient,
) -> None:
    transport = client._transport
    async with (
        httpx.AsyncClient(transport=transport, base_url="http://testserver") as owner_c,
        httpx.AsyncClient(transport=transport, base_url="http://testserver") as admin_c,
    ):
        o_login = await login_as(owner_c, "meera.iyer@sagittariuz.com")
        _ = await login_as(admin_c, "arjun.mehta@sagittariuz.com")
        o_csrf = o_login["csrf_token"]

        created = await owner_c.post(
            "/api/pocket",
            json={
                "item_type": "note",
                "folder": "Personal",
                "tags": ["private", "1on1"],
                "title": "Career Growth Reflection",
                "content": "Strictly private notes for my eyes only.",
            },
            headers={"X-CSRF-Token": o_csrf},
        )
        assert created.status_code == 201
        item_id = created.json()["id"]

        # Owner can read and search
        my_list = await owner_c.get("/api/pocket?tag=private")
        assert my_list.status_code == 200
        assert any(i["id"] == item_id for i in my_list.json()["items"])

        # Even Super Admin CANNOT read another employee's Pocket item!
        admin_peek = await admin_c.get(f"/api/pocket/{item_id}")
        assert admin_peek.status_code == 403

        # Verify organizational hierarchy endpoint returns tree rooted at CTO
        tree = await owner_c.get("/api/employees/hierarchy")
        assert tree.status_code == 200
        assert len(tree.json()) >= 1
        assert any(
            node["employee_code"] == "SGZ-001" for node in tree.json()
        )

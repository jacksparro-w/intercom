import httpx
import pytest

from tests.conftest import login_as


@pytest.mark.asyncio
async def test_security_headers_readiness_probe_and_metrics_rbac(
    client: httpx.AsyncClient,
) -> None:
    # 1. Readiness probe verifies PostgreSQL, Redis, and S3/MinIO private bucket
    ready = await client.get("/api/ready")
    assert ready.status_code == 200
    r_json = ready.json()
    assert r_json["status"] == "ready"
    assert r_json["database"] is True
    assert r_json["redis"] is True
    assert r_json["object_storage"] is True

    # 2. Hardened HTTP security headers on API & auth responses
    assert ready.headers["x-content-type-options"] == "nosniff"
    assert ready.headers["x-frame-options"] == "DENY"
    assert ready.headers["cross-origin-opener-policy"] == "same-origin"
    assert "frame-ancestors 'none'" in ready.headers["content-security-policy"]

    transport = client._transport
    async with (
        httpx.AsyncClient(transport=transport, base_url="http://testserver") as emp_c,
        httpx.AsyncClient(transport=transport, base_url="http://testserver") as admin_c,
    ):
        login_resp = await emp_c.post(
            "/api/auth/login",
            json={
                "email": "rohan.kapoor@sagittariuz.com",
                "password": "Sagittariuz@2026!",
            },
        )
        assert login_resp.status_code == 200
        assert "no-store" in login_resp.headers.get("cache-control", "")

        # 3. Prometheus metrics endpoint enforces admin/audit RBAC
        emp_metrics = await emp_c.get("/api/metrics")
        assert emp_metrics.status_code == 403

        await login_as(admin_c, "arjun.mehta@sagittariuz.com")
        adm_metrics = await admin_c.get("/api/metrics")
        assert adm_metrics.status_code == 200
        assert "sagittariuz_active_employees" in adm_metrics.text
        assert "sagittariuz_messages_total" in adm_metrics.text


@pytest.mark.asyncio
async def test_redis_rate_limiter_blocks_brute_force_login(
    client: httpx.AsyncClient,
) -> None:
    """Verify Redis rate limiting returns HTTP 429 on excessive login attempts."""
    headers = {
        "X-Enforce-Rate-Limit": "1",
        "X-Forwarded-For": "203.0.113.77",
    }
    statuses: list[int] = []
    for _ in range(16):
        resp = await client.post(
            "/api/auth/login",
            json={
                "email": "rohan.kapoor@sagittariuz.com",
                "password": "WrongPassword123!",
            },
            headers=headers,
        )
        statuses.append(resp.status_code)
        if resp.status_code == 429:
            break

    assert 429 in statuses


@pytest.mark.asyncio
async def test_render_cloud_url_normalization_ws_ticket_and_signed_file_proxy(
    client: httpx.AsyncClient,
) -> None:
    from app.core.config import Settings
    from app.services.storage import storage_service

    # 1. Render postgres:// and postgresql:// connection strings normalize to asyncpg
    s1 = Settings(DATABASE_URL="postgres://u:p@dpg-123:5432/sgz")
    s2 = Settings(DATABASE_URL="postgresql://u:p@dpg-123:5432/sgz")
    assert s1.database_url == "postgresql+asyncpg://u:p@dpg-123:5432/sgz"
    assert s2.database_url == "postgresql+asyncpg://u:p@dpg-123:5432/sgz"

    # 2. RENDER_EXTERNAL_URL maps to wss://<service>.onrender.com/ws
    s3 = Settings(RENDER_EXTERNAL_URL="https://sagittariuz-api.onrender.com")
    assert s3.resolved_public_ws_url == "wss://sagittariuz-api.onrender.com/ws"

    # 3. Authenticated /api/auth/ws-ticket issues single-use ticket
    await login_as(client, "rohan.kapoor@sagittariuz.com")
    ticket_resp = await client.get("/api/auth/ws-ticket")
    assert ticket_resp.status_code == 200
    assert "ticket" in ticket_resp.json()
    assert ticket_resp.json()["ws_url"].endswith("/ws")

    # 4. Private S3 HMAC-signed proxy stream endpoint serves exact bytes and rejects tampering
    pdf_bytes = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\n%%EOF\n"
    bucket, key = storage_service.put_private_object(
        data=pdf_bytes,
        extension="pdf",
        mime_type="application/pdf",
    )
    token = storage_service.mint_proxy_stream_token(
        bucket=bucket,
        key=key,
        original_name="render-handbook.pdf",
        inline=False,
        ttl_seconds=300,
    )
    stream_resp = await client.get(f"/api/files/stream?token={token}")
    assert stream_resp.status_code == 200
    assert stream_resp.content == pdf_bytes
    assert 'filename="render-handbook.pdf"' in stream_resp.headers["content-disposition"]

    tampered = await client.get(f"/api/files/stream?token={token}tamper")
    assert tampered.status_code == 403

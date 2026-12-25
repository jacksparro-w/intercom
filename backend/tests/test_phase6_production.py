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

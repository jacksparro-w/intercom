from collections.abc import AsyncGenerator
import os

os.environ["APP_ENV"] = "test"

import httpx
import pytest_asyncio

from app.db.seed import seed_database
from app.main import app


@pytest_asyncio.fixture(scope="session", autouse=True)
async def ensure_seeded() -> None:
    await seed_database()


@pytest_asyncio.fixture
async def client() -> AsyncGenerator[httpx.AsyncClient, None]:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as ac:
        yield ac


async def login_as(
    client: httpx.AsyncClient, email: str, password: str = "Sagittariuz@2026!"
) -> dict:
    resp = await client.post(
        "/api/auth/login",
        json={"email": email, "password": password, "device_name": "Pytest Suite"},
    )
    assert resp.status_code == 200, resp.text
    return resp.json()

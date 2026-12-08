"""FastAPI 应用骨架冒烟测试。"""

from __future__ import annotations

import httpx

from app.config import APP_VERSION
from app.main import app


async def test_health_endpoint() -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport,
        base_url="http://test",
    ) as client:
        response = await client.get("/api/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "service": "dao-sandbox",
        "version": APP_VERSION,
    }


async def test_cors_allows_local_frontend() -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport,
        base_url="http://test",
    ) as client:
        response = await client.options(
            "/api/health",
            headers={
                "Origin": "http://localhost:9001",
                "Access-Control-Request-Method": "GET",
            },
        )

    assert response.status_code == 200
    assert (
        response.headers["access-control-allow-origin"]
        == "http://localhost:9001"
    )

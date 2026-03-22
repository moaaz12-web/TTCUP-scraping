from __future__ import annotations

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.exc import SQLAlchemyError

from app.db.session import get_db_session


@pytest.mark.asyncio
async def test_health_returns_ok_when_database_is_reachable(configured_database) -> None:
    from app.main import app

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
        response = await client.get("/health")

    assert response.status_code == 200
    body = response.json()
    assert body["service"] == "ttcup-backend"
    assert body["status"] == "ok"
    assert body["database"] == "up"
    assert "timestamp" in body


@pytest.mark.asyncio
async def test_health_returns_503_when_database_is_unavailable() -> None:
    from app.main import app

    class BrokenSession:
        async def execute(self, *_args, **_kwargs):
            raise SQLAlchemyError("database unavailable")

    async def broken_dependency():
        yield BrokenSession()

    app.dependency_overrides[get_db_session] = broken_dependency

    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            response = await client.get("/health")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 503
    body = response.json()
    assert body["service"] == "ttcup-backend"
    assert body["status"] == "degraded"
    assert body["database"] == "down"
    assert "timestamp" in body

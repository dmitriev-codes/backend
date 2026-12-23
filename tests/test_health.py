from typing import cast
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.testclient import TestClient
from redis.asyncio import Redis
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncEngine

from app.main import Services, app, create_app, get_services
from app.settings import get_settings


@pytest.fixture
def services() -> Services:
    database = MagicMock(spec=AsyncEngine)
    connection = AsyncMock()
    database.connect.return_value.__aenter__.return_value = connection
    redis = AsyncMock(spec=Redis)
    redis.ping = AsyncMock(return_value=True)
    return Services(database=database, redis=redis, sessionmaker=MagicMock())


@pytest.mark.parametrize(
    "postgres_available,redis_available",
    [(True, True), (False, True), (True, False), (False, False)],
)
def test_health(
    services: Services, postgres_available: bool, redis_available: bool
) -> None:
    if not postgres_available:
        cast(
            MagicMock, services.database
        ).connect.return_value.__aenter__.side_effect = OperationalError(
            "private database address", {}, Exception("secret")
        )
    if not redis_available:
        cast(AsyncMock, services.redis).ping.side_effect = RedisConnectionError(
            "private redis address"
        )
    app.dependency_overrides[get_services] = lambda: services
    try:
        response = TestClient(app).get("/health")
    finally:
        app.dependency_overrides.clear()
    available = postgres_available and redis_available
    assert response.status_code == (200 if available else 503)
    assert response.json() == {
        "status": "ok" if available else "unavailable",
        "services": {
            "postgres": "ok" if postgres_available else "unavailable",
            "redis": "ok" if redis_available else "unavailable",
        },
    }
    assert "secret" not in response.text
    assert "private" not in response.text


@pytest.mark.integration
def test_health_with_real_services() -> None:
    get_settings.cache_clear()
    with TestClient(app) as client:
        response = client.get("/health")
        assert response.status_code == 200
        assert response.json() == {
            "status": "ok",
            "services": {"postgres": "ok", "redis": "ok"},
        }
    get_settings.cache_clear()


@pytest.mark.integration
@pytest.mark.parametrize(
    "variable,value,failed_service",
    [
        (
            "DATABASE_URL",
            "postgresql+asyncpg://postgres@127.0.0.1:1/site_test",
            "postgres",
        ),
        ("REDIS_URL", "redis://127.0.0.1:1/0", "redis"),
    ],
)
def test_health_with_unreachable_service(
    monkeypatch: pytest.MonkeyPatch, variable: str, value: str, failed_service: str
) -> None:
    monkeypatch.setenv(variable, value)
    get_settings.cache_clear()
    try:
        with TestClient(app) as client:
            response = client.get("/health")
            assert response.status_code == 503
            assert response.json()["status"] == "unavailable"
            assert response.json()["services"][failed_service] == "unavailable"
            assert "127.0.0.1" not in response.text
    finally:
        get_settings.cache_clear()


def test_openapi() -> None:
    response = TestClient(app).get("/openapi.json")
    assert response.status_code == 200
    assert "/health" in response.json()["paths"]
    assert TestClient(app).get("/docs").status_code == 200


def test_docs_with_root_path(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ROOT_PATH", "/api")
    get_settings.cache_clear()
    try:
        client = TestClient(create_app())

        docs = client.get("/docs")
        assert docs.status_code == 200
        assert "url: '/api/openapi.json'" in docs.text
        assert "/api/docs/oauth2-redirect" in docs.text

        redoc = client.get("/redoc")
        assert redoc.status_code == 200
        assert "/api/openapi.json" in redoc.text

        schema = client.get("/openapi.json")
        assert schema.status_code == 200
        assert schema.json()["servers"] == [{"url": "/api"}]
    finally:
        get_settings.cache_clear()

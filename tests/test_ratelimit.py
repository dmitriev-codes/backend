from unittest.mock import MagicMock

import httpx
import pytest
from fastapi import Depends, FastAPI
from redis.asyncio import Redis
from redis.exceptions import ConnectionError as RedisConnectionError
from uvicorn import Config

from app.ratelimit import TOO_MANY_REQUESTS, rate_limit, window_key

pytestmark = pytest.mark.integration


def make_app(redis: Redis) -> FastAPI:
    application = FastAPI()
    application.state.services = MagicMock(redis=redis)

    @application.get("/a", dependencies=[Depends(rate_limit("a", 3))])
    async def a() -> dict[str, str]:
        return {"ok": "a"}

    @application.get("/b", dependencies=[Depends(rate_limit("b", 1))])
    async def b() -> dict[str, str]:
        return {"ok": "b"}

    return application


def client_for(application: FastAPI, ip: str) -> httpx.AsyncClient:
    transport = httpx.ASGITransport(app=application, client=(ip, 1234))
    return httpx.AsyncClient(transport=transport, base_url="http://test")


@pytest.fixture
def frozen(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    now = [6000.0 + 15.25]
    monkeypatch.setattr("app.ratelimit.time.time", lambda: now[0])
    return now


async def test_limit_per_ip_and_name(redis: Redis, frozen: list[float]) -> None:
    application = make_app(redis)
    async with client_for(application, "198.51.100.1") as first:
        statuses = [(await first.get("/a")).status_code for _ in range(4)]
        assert statuses == [200, 200, 200, 429]
        assert (await first.get("/b")).status_code == 200
        assert (await first.get("/b")).status_code == 429
    async with client_for(application, "198.51.100.2") as second:
        assert (await second.get("/a")).status_code == 200


async def test_too_many_requests_response(redis: Redis, frozen: list[float]) -> None:
    async with client_for(make_app(redis), "198.51.100.1") as client:
        for _ in range(3):
            await client.get("/a")
        response = await client.get("/a")
    assert response.status_code == 429
    assert response.json() == {"detail": TOO_MANY_REQUESTS}
    assert response.headers["Retry-After"] == "45"


async def test_window_expires(redis: Redis, frozen: list[float]) -> None:
    async with client_for(make_app(redis), "198.51.100.1") as client:
        assert (await client.get("/b")).status_code == 200
        assert (await client.get("/b")).status_code == 429
        frozen[0] += 45
        assert (await client.get("/b")).status_code == 200
    window = int(frozen[0] // 60)
    ttl = await redis.ttl(window_key("b", "198.51.100.1", window))
    assert 0 < ttl <= 60


async def test_redis_unavailable_allows(caplog: pytest.LogCaptureFixture) -> None:
    broken = MagicMock(spec=Redis)
    broken.pipeline.side_effect = RedisConnectionError("down")
    async with client_for(make_app(broken), "198.51.100.1") as client:
        statuses = [(await client.get("/b")).status_code for _ in range(3)]
    assert statuses == [200, 200, 200]
    assert "rate limit unavailable" in caplog.text


def proxied(application: FastAPI, ip: str) -> httpx.AsyncClient:
    config = Config(application, log_config=None, forwarded_allow_ips="172.20.0.2")
    config.load()
    transport = httpx.ASGITransport(app=config.loaded_app, client=(ip, 1234))
    return httpx.AsyncClient(transport=transport, base_url="http://test")


async def test_client_ip_from_trusted_proxy_only(
    redis: Redis, frozen: list[float]
) -> None:
    application = make_app(redis)
    async with proxied(application, "172.20.0.2") as proxy:
        for ip in ("203.0.113.1", "203.0.113.2"):
            headers = {"X-Forwarded-For": ip}
            assert (await proxy.get("/b", headers=headers)).status_code == 200
            assert (await proxy.get("/b", headers=headers)).status_code == 429
    async with proxied(application, "198.51.100.7") as direct:
        spoofed = [
            (await direct.get("/b", headers={"X-Forwarded-For": ip})).status_code
            for ip in ("203.0.113.3", "203.0.113.4")
        ]
    assert spoofed == [200, 429]
    window = int(frozen[0] // 60)
    assert await redis.get(window_key("b", "198.51.100.7", window)) == b"2"

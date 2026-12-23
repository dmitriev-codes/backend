import json
from collections.abc import AsyncIterator
from unittest.mock import MagicMock

import httpx
import pytest
from redis.asyncio import Redis
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.content import find_phones, publish, rollback
from app.content.cache import CURRENT_KEY
from app.main import Services, create_app
from app.models import ContentVersion, Job
from app.seed import load

pytestmark = pytest.mark.integration


def make_client(
    sessionmaker: async_sessionmaker[AsyncSession], redis: Redis
) -> httpx.AsyncClient:
    application = create_app()
    application.state.services = Services(
        database=MagicMock(), redis=redis, sessionmaker=sessionmaker
    )
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=application), base_url="http://test"
    )


@pytest.fixture
async def client(
    sessionmaker: async_sessionmaker[AsyncSession], redis: Redis
) -> AsyncIterator[httpx.AsyncClient]:
    async with make_client(sessionmaker, redis) as client:
        yield client


async def test_not_published(client: httpx.AsyncClient) -> None:
    response = await client.get("/content")
    assert response.status_code == 404
    assert response.json() == {"detail": "Содержимое ещё не опубликовано"}


async def test_content(
    client: httpx.AsyncClient, session: AsyncSession, redis: Redis
) -> None:
    await load(session, redis)
    await redis.flushdb()
    response = await client.get("/content")
    assert response.status_code == 200
    body = response.json()
    assert body["version"] == 1
    content = body["content"]
    assert content["profile"]["position"] == "Python-разработчик"
    assert [contact["kind"] for contact in content["contacts"]] == ["telegram", "email"]
    assert len(content["jobs"]) == 4
    assert find_phones(response.text) == []
    assert find_phones(json.dumps(body, ensure_ascii=False)) == []
    assert await redis.get(CURRENT_KEY) == b"1"


async def test_cache_hit(
    client: httpx.AsyncClient, session: AsyncSession, redis: Redis
) -> None:
    await load(session, redis)
    first = (await client.get("/content")).json()
    await session.execute(update(ContentVersion).values(payload={"changed": True}))
    await session.commit()
    cached = await client.get("/content")
    assert cached.json() == first
    await redis.flushdb()
    fresh = await client.get("/content")
    assert fresh.json()["content"] == {"changed": True}


async def test_cache_reset_on_publish_and_rollback(
    client: httpx.AsyncClient, session: AsyncSession, redis: Redis
) -> None:
    first = await load(session, redis)
    assert first is not None
    assert (await client.get("/content")).json()["version"] == 1

    await session.execute(update(Job).values(city="Казань"))
    await session.commit()
    await publish(session, redis, comment="город")
    body = (await client.get("/content")).json()
    assert body["version"] == 2
    assert {job["city"] for job in body["content"]["jobs"]} == {"Казань"}

    await rollback(session, redis, first.id)
    body = (await client.get("/content")).json()
    assert body["version"] == 1
    assert "Москва" in {job["city"] for job in body["content"]["jobs"]}


async def test_stale_reader_cannot_override_publish(
    client: httpx.AsyncClient, session: AsyncSession, redis: Redis
) -> None:
    from app.content import cache, load_published

    await load(session, redis)
    await redis.flushdb()
    stale = await load_published(session)
    assert stale is not None
    await publish(session, redis)
    await cache.store(redis, stale, 60)
    assert (await client.get("/content")).json()["version"] == 2


async def test_content_without_redis(
    sessionmaker: async_sessionmaker[AsyncSession], session: AsyncSession, redis: Redis
) -> None:
    await load(session, redis)
    broken = Redis.from_url("redis://127.0.0.1:1/0", socket_connect_timeout=0.2)
    try:
        async with make_client(sessionmaker, broken) as client:
            response = await client.get("/content")
    finally:
        await broken.aclose()
    assert response.status_code == 200
    assert response.json()["version"] == 1
    assert await session.scalar(select(ContentVersion.number)) == 1


async def test_content_languages(
    client: httpx.AsyncClient, session: AsyncSession, redis: Redis
) -> None:
    await load(session, redis)
    ru = await client.get("/content", params={"lang": "ru"})
    en = await client.get("/content", params={"lang": "en"})
    assert ru.json()["lang"] == "ru"
    assert en.json()["lang"] == "en"
    assert ru.headers["vary"] == "Accept-Language"
    assert ru.json()["content"]["profile"]["position"] == "Python-разработчик"
    assert en.json()["content"]["profile"]["position"] == "Python Developer"
    assert en.json()["content"]["jobs"][0]["short_name"] == "SKOP LLC"
    assert ru.json()["content"].keys() == en.json()["content"].keys()
    assert "_en" not in ru.text
    assert "_en" not in en.text
    assert find_phones(en.text) == []

    by_header = await client.get("/content", headers={"Accept-Language": "en-GB"})
    assert by_header.json()["lang"] == "en"
    explicit = await client.get(
        "/content", params={"lang": "ru"}, headers={"Accept-Language": "en"}
    )
    assert explicit.json()["lang"] == "ru"
    assert (await client.get("/content")).json()["lang"] == "ru"
    assert (await client.get("/content", params={"lang": "de"})).status_code == 422


async def test_old_version_is_russian(
    client: httpx.AsyncClient, session: AsyncSession, redis: Redis
) -> None:
    await load(session, redis)
    await session.execute(
        update(ContentVersion).values(payload={"schema": 1, "profile": {"name": "Д"}})
    )
    await session.commit()
    await redis.flushdb()
    body = (await client.get("/content", params={"lang": "en"})).json()
    assert body["lang"] == "ru"
    assert body["content"] == {"schema": 1, "profile": {"name": "Д"}}

import pytest
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.content import (
    ContentValidationError,
    EmptyContentError,
    VersionNotFoundError,
    build_snapshot,
    load_published,
    publish,
    rollback,
)
from app.content.cache import CURRENT_KEY, version_key
from app.models import BoardLine, Job, PublishedContent
from app.seed import load

pytestmark = pytest.mark.integration


async def test_empty_draft(session: AsyncSession, redis: Redis) -> None:
    assert await load_published(session) is None
    with pytest.raises(EmptyContentError):
        await build_snapshot(session)
    with pytest.raises(EmptyContentError):
        await publish(session, redis)


async def test_snapshot_is_draft(session: AsyncSession, redis: Redis) -> None:
    await load(session, redis)
    line = await session.scalar(select(BoardLine).order_by(BoardLine.id))
    assert line is not None
    line.enabled = False
    await session.commit()
    snapshot = await build_snapshot(session)
    assert line.text not in [item["text"] for item in snapshot["board"]]
    published = await load_published(session)
    assert published is not None
    assert line.text in [item["text"] for item in published["content"]["board"]]


async def test_publish_and_rollback(session: AsyncSession, redis: Redis) -> None:
    first = await load(session, redis)
    assert first is not None
    job = await session.scalar(select(Job).where(Job.short_name == "КФУ"))
    assert job is not None
    job.position = "Новая должность"
    await session.commit()

    second = await publish(session, redis, comment="должность", author="danil")
    assert second.number == 2
    assert second.comment == "должность"
    assert int(await redis.get(CURRENT_KEY)) == 2
    assert await redis.exists(version_key(2))
    published = await load_published(session)
    assert published is not None
    assert published["version"] == 2
    positions = [item["position"] for item in published["content"]["jobs"]]
    assert "Новая должность" in positions

    restored = await rollback(session, redis, first.id)
    assert restored.number == 1
    assert int(await redis.get(CURRENT_KEY)) == 1
    published = await load_published(session)
    assert published is not None
    assert published["version"] == 1
    assert "Новая должность" not in [
        item["position"] for item in published["content"]["jobs"]
    ]
    pointer = await session.get(PublishedContent, 1)
    assert pointer is not None
    assert pointer.version_id == first.id
    await session.refresh(job)
    assert job.position == "Новая должность"

    third = await publish(session, redis)
    assert third.number == 3


async def test_rollback_unknown_version(session: AsyncSession, redis: Redis) -> None:
    with pytest.raises(VersionNotFoundError):
        await rollback(session, redis, 999)


async def test_publish_rejects_phone(session: AsyncSession, redis: Redis) -> None:
    await load(session, redis)
    job = await session.scalar(select(Job).order_by(Job.id))
    assert job is not None
    job.project = "Звоните +7 917 891-12-02"
    await session.commit()
    with pytest.raises(ContentValidationError):
        await publish(session, redis)
    await session.rollback()
    published = await load_published(session)
    assert published is not None
    assert published["version"] == 1


async def test_publish_without_redis(session: AsyncSession) -> None:
    broken = Redis.from_url("redis://127.0.0.1:1/0", socket_connect_timeout=0.2)
    try:
        await load(session, broken)
    finally:
        await broken.aclose()
    published = await load_published(session)
    assert published is not None
    assert published["version"] == 1

from typing import Any

from redis.asyncio import Redis
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.content import cache
from app.content.snapshot import build_snapshot
from app.content.validation import validate_snapshot
from app.models import ContentVersion, PublishedContent
from app.settings import get_settings

# Номер блокировки Postgres, которая упорядочивает публикации и откаты.
PUBLISH_LOCK_ID = 3_000_001


class VersionNotFoundError(LookupError):
    """Версии с таким id нет."""


def published_view(
    version: ContentVersion, pointer: PublishedContent
) -> dict[str, Any]:
    return {
        "version": version.number,
        "published_at": pointer.published_at.isoformat(),
        "content": version.payload,
    }


async def load_published(session: AsyncSession) -> dict[str, Any] | None:
    """Текущая опубликованная версия из базы или None, если публикаций не было."""
    row = (
        await session.execute(
            select(PublishedContent, ContentVersion).join(
                ContentVersion, PublishedContent.version_id == ContentVersion.id
            )
        )
    ).first()
    if row is None:
        return None
    pointer, version = row
    return published_view(version, pointer)


async def _make_current(
    session: AsyncSession, redis: Redis, version: ContentVersion, cache_ttl: int | None
) -> None:
    pointer = await session.get(PublishedContent, 1, with_for_update=True)
    if pointer is None:
        pointer = PublishedContent(id=1, version_id=version.id)
        session.add(pointer)
    else:
        pointer.version_id = version.id
        pointer.published_at = func.now()
    await session.commit()
    await session.refresh(pointer)
    ttl = cache_ttl if cache_ttl is not None else get_settings().content_cache_ttl
    await cache.reset(redis, published_view(version, pointer), ttl)


async def publish(
    session: AsyncSession,
    redis: Redis,
    *,
    comment: str | None = None,
    author: str | None = None,
    cache_ttl: int | None = None,
) -> ContentVersion:
    """Сохранить черновик новой версией, сделать её текущей и сбросить кэш.

    Коммитит сессию сама. Бросает ContentValidationError, если в черновике
    есть ошибки, и EmptyContentError, если профиль не заполнен.
    """
    await session.execute(text(f"SELECT pg_advisory_xact_lock({PUBLISH_LOCK_ID})"))
    snapshot = await build_snapshot(session)
    validate_snapshot(snapshot)
    last = await session.scalar(select(func.max(ContentVersion.number)))
    version = ContentVersion(
        number=(last or 0) + 1, payload=snapshot, comment=comment, author=author
    )
    session.add(version)
    await session.flush()
    await _make_current(session, redis, version, cache_ttl)
    return version


async def rollback(
    session: AsyncSession,
    redis: Redis,
    version_id: int,
    *,
    cache_ttl: int | None = None,
) -> ContentVersion:
    """Сделать текущей ранее опубликованную версию и сбросить кэш.

    Черновик не меняется. Коммитит сессию сама. Бросает VersionNotFoundError.
    """
    await session.execute(text(f"SELECT pg_advisory_xact_lock({PUBLISH_LOCK_ID})"))
    version = await session.get(ContentVersion, version_id)
    if version is None:
        raise VersionNotFoundError(f"Версия {version_id} не найдена")
    await _make_current(session, redis, version, cache_ttl)
    return version

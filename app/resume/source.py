"""Резюме из опубликованной версии: те же данные и тот же кэш, что у /content."""

from typing import Any

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.content import cache, load_published
from app.content.i18n import Lang, localize
from app.settings import get_settings

# Поля снимка, которые не относятся к резюме: служебная версия схемы и табло сайта.
NOT_RESUME = ("schema", "board")


async def load_resume(
    sessionmaker: async_sessionmaker[AsyncSession], redis: Redis, lang: Lang
) -> dict[str, Any] | None:
    """``{version, published_at, lang, resume}`` на нужном языке или None.

    ``lang`` в ответе — фактический язык данных, как у /content.
    """
    published = await cache.get_cached(redis)
    if published is None:
        async with sessionmaker() as session:
            published = await load_published(session)
        if published is None:
            return None
        await cache.store(redis, published, get_settings().content_cache_ttl)
    localized = localize(published, lang)
    content = localized["content"]
    return {
        "version": localized["version"],
        "published_at": localized["published_at"],
        "lang": localized["lang"],
        "resume": {
            key: value for key, value in content.items() if key not in NOT_RESUME
        },
    }

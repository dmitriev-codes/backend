"""Кэш опубликованного содержимого в Redis.

Снимок каждой версии неизменяем и лежит под своим ключом ``content:v2:version:<n>``.
Ключ ``content:v2:current`` хранит номер текущей версии. Публикация и откат после
коммита перезаписывают этот номер, а читатели записывают его только при
отсутствии (``SET NX``), поэтому прочитанный до публикации старый номер не
может затереть новый.
"""

import json
import logging
from typing import Any

from redis.asyncio import Redis
from redis.exceptions import RedisError

logger = logging.getLogger(__name__)

# v2: дата обновления в снимке переименована в profile.cv_updated_at. Записи старого вида
# после выкладки не читаются и истекают по TTL.
CURRENT_KEY = "content:v2:current"

CacheErrors = (RedisError, OSError, TimeoutError)


def version_key(number: int) -> str:
    return f"content:v2:version:{number}"


async def get_cached(redis: Redis) -> dict[str, Any] | None:
    """Опубликованное содержимое из кэша или None при промахе."""
    try:
        number = await redis.get(CURRENT_KEY)
        if number is None:
            return None
        raw = await redis.get(version_key(int(number)))
    except CacheErrors:
        logger.warning("content cache unavailable")
        return None
    if raw is None:
        return None
    result: dict[str, Any] = json.loads(raw)
    return result


async def store(redis: Redis, published: dict[str, Any], ttl: int) -> None:
    """Положить в кэш содержимое, прочитанное из базы читателем."""
    try:
        await redis.set(
            version_key(published["version"]), json.dumps(published), ex=ttl
        )
        await redis.set(CURRENT_KEY, published["version"], ex=ttl, nx=True)
    except CacheErrors:
        logger.warning("content cache unavailable")


async def reset(redis: Redis, published: dict[str, Any], ttl: int) -> None:
    """Сбросить кэш после публикации или отката: текущей становится новая версия."""
    try:
        await redis.set(
            version_key(published["version"]), json.dumps(published), ex=ttl
        )
        await redis.set(CURRENT_KEY, published["version"], ex=ttl)
    except CacheErrors:
        logger.warning("content cache unavailable, dropping current pointer")
        try:
            await redis.delete(CURRENT_KEY)
        except CacheErrors:
            logger.error("content cache may be stale until ttl expires")

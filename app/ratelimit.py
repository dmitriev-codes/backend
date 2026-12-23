"""Лимит запросов по IP клиента в Redis.

Окно фиксированное, одна минута: ключ ``ratelimit:<имя>:<ip>:<минута>`` считает
запросы через ``INCR`` и живёт до конца окна. IP берётся из ``request.client``:
uvicorn подставляет туда адрес из X-Forwarded-For только для прокси из
FORWARDED_ALLOW_IPS, поэтому подделать заголовок в обход nginx нельзя.
Если Redis недоступен, запрос пропускается: лимит защищает от перебора,
а не от недоступности сайта.
"""

import logging
import math
import time
from collections.abc import Awaitable, Callable

from fastapi import HTTPException, Request
from redis.asyncio import Redis
from redis.exceptions import RedisError

logger = logging.getLogger(__name__)

WINDOW_SECONDS = 60
TOO_MANY_REQUESTS = "Слишком много запросов, попробуйте позже"


def window_key(name: str, client: str, window: int) -> str:
    return f"ratelimit:{name}:{client}:{window}"


def rate_limit(name: str, per_minute: int) -> Callable[[Request], Awaitable[None]]:
    """Зависимость FastAPI: не больше ``per_minute`` запросов с одного IP в минуту.

    Запросы с разными ``name`` считаются отдельно. При превышении — 429
    с заголовком Retry-After в секундах до конца окна.
    """

    async def check(request: Request) -> None:
        redis: Redis = request.app.state.services.redis
        client = request.client.host if request.client else "unknown"
        now = time.time()
        window = int(now // WINDOW_SECONDS)
        key = window_key(name, client, window)
        try:
            async with redis.pipeline(transaction=True) as pipe:
                pipe.incr(key)
                pipe.expire(key, WINDOW_SECONDS, nx=True)
                count, _ = await pipe.execute()
        except (RedisError, OSError, TimeoutError):
            logger.warning("rate limit unavailable, request allowed")
            return
        if int(count) > per_minute:
            retry_after = max(1, math.ceil((window + 1) * WINDOW_SECONDS - now))
            raise HTTPException(
                status_code=429,
                detail=TOO_MANY_REQUESTS,
                headers={"Retry-After": str(retry_after)},
            )

    return check

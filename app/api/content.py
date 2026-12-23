from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from pydantic import BaseModel
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.content import cache, load_published
from app.content.i18n import Lang, localize, parse_accept_language
from app.settings import get_settings

router = APIRouter(tags=["content"])

NOT_PUBLISHED = "Содержимое ещё не опубликовано"


class PublishedContentOut(BaseModel):
    version: int
    published_at: datetime
    lang: Lang
    content: dict[str, Any]


class ErrorOut(BaseModel):
    detail: str


def get_sessionmaker(request: Request) -> async_sessionmaker[AsyncSession]:
    sessionmaker: async_sessionmaker[AsyncSession] = (
        request.app.state.services.sessionmaker
    )
    return sessionmaker


def get_redis(request: Request) -> Redis:
    redis: Redis = request.app.state.services.redis
    return redis


@router.get(
    "/content",
    response_model=PublishedContentOut,
    responses={404: {"model": ErrorOut, "description": NOT_PUBLISHED}},
    summary="Опубликованное содержимое сайта",
)
async def get_content(
    sessionmaker: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_sessionmaker)
    ],
    redis: Annotated[Redis, Depends(get_redis)],
    response: Response,
    lang: Annotated[
        Lang | None,
        Query(description="Язык ответа; без параметра — по Accept-Language"),
    ] = None,
    accept_language: Annotated[str | None, Header()] = None,
) -> dict[str, Any]:
    published = await cache.get_cached(redis)
    if published is None:
        async with sessionmaker() as session:
            published = await load_published(session)
        if published is None:
            raise HTTPException(status_code=404, detail=NOT_PUBLISHED)
        await cache.store(redis, published, get_settings().content_cache_ttl)
    response.headers["Vary"] = "Accept-Language"
    return localize(published, lang or parse_accept_language(accept_language))

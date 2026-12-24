from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from fastapi.responses import PlainTextResponse, RedirectResponse
from pydantic import BaseModel
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.content import NOT_PUBLISHED, ErrorOut, get_redis, get_sessionmaker
from app.content.i18n import Lang, parse_accept_language
from app.cv.source import load_cv
from app.cv.text import render
from app.ratelimit import rate_limit
from app.settings import get_settings

CV_PER_MINUTE = 60

router = APIRouter(tags=["cv"], dependencies=[Depends(rate_limit("cv", CV_PER_MINUTE))])

ERRORS: dict[int | str, dict[str, Any]] = {
    404: {"model": ErrorOut, "description": NOT_PUBLISHED},
    429: {"model": ErrorOut, "description": "Превышен лимит запросов"},
}

# Старые адреса /resume… переехали на /cv…: 308 сохраняет метод и тело (POST /resume/pdf).
moved_router = APIRouter(include_in_schema=False)


@moved_router.api_route("/resume{rest:path}", methods=["GET", "HEAD", "POST"])
async def moved(request: Request, rest: str) -> RedirectResponse:
    url = get_settings().root_path + "/cv" + rest
    if request.url.query:
        url += "?" + request.url.query
    return RedirectResponse(url, status_code=308)


LangQuery = Annotated[
    Lang | None, Query(description="Язык ответа; без параметра — по Accept-Language")
]


class CvOut(BaseModel):
    version: int
    published_at: datetime
    lang: Lang
    cv: dict[str, Any]


async def cv_or_404(
    request: Request, lang: Lang | None, accept_language: str | None
) -> dict[str, Any]:
    sessionmaker: async_sessionmaker[AsyncSession] = get_sessionmaker(request)
    redis: Redis = get_redis(request)
    cv = await load_cv(
        sessionmaker, redis, lang or parse_accept_language(accept_language)
    )
    if cv is None:
        raise HTTPException(status_code=404, detail=NOT_PUBLISHED)
    return cv


def site_urls() -> tuple[str, str]:
    settings = get_settings()
    site = str(settings.site_url)
    api = site.rstrip("/") + settings.root_path + "/cv.json"
    return site, api


@router.get(
    "/cv.json",
    response_model=CvOut,
    responses=ERRORS,
    summary="Резюме целиком в JSON",
)
async def get_cv_json(
    request: Request,
    response: Response,
    lang: LangQuery = None,
    accept_language: Annotated[str | None, Header()] = None,
) -> dict[str, Any]:
    cv = await cv_or_404(request, lang, accept_language)
    response.headers["Vary"] = "Accept-Language"
    return cv


@router.get(
    "/cv.txt",
    response_class=PlainTextResponse,
    responses={
        200: {"content": {"text/plain": {}}, "description": "Резюме в виде чека"},
        **ERRORS,
    },
    summary="Резюме текстом для curl",
)
async def get_cv_text(
    request: Request,
    lang: LangQuery = None,
    accept_language: Annotated[str | None, Header()] = None,
) -> PlainTextResponse:
    cv = await cv_or_404(request, lang, accept_language)
    site, api = site_urls()
    return PlainTextResponse(render(cv, site, api), headers={"Vary": "Accept-Language"})

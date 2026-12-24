"""Сборка PDF резюме через очередь и выдача готового файла."""

import asyncio
import uuid
from functools import lru_cache
from typing import Annotated, Any, Literal, get_args
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Response
from pydantic import BaseModel
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.content import NOT_PUBLISHED, ErrorOut, get_redis, get_sessionmaker
from app.content.i18n import Lang
from app.ratelimit import rate_limit
from app.resume import pdf_builds
from app.resume.pdf_builds import State, StepKey
from app.resume.source import load_resume
from app.resume.storage import Storage, StorageUnavailableError, object_key
from app.settings import get_settings

router = APIRouter(tags=["resume"])

UNAVAILABLE = "Сборка PDF сейчас недоступна, попробуйте позже"
BUILD_NOT_FOUND = "Сборка не найдена"
FILE_NOT_FOUND = "Файла нет: резюме обновилось или файл ещё не собран"
FILE_PER_MINUTE = 30
# Сколько прямой адрес ждёт сборку файла и как часто проверяет её.
WAIT_SECONDS = 20.0
POLL_SECONDS = 0.25

RedisErrors = (RedisError, OSError, TimeoutError)


class Step(BaseModel):
    key: StepKey
    at: int


class Build(BaseModel):
    job_id: str
    state: State
    cached: bool
    version: int
    lang: Lang
    steps: list[Step]
    url: str | None
    filename: str
    error: Literal["build_failed", "version_changed"] | None


class Dispatcher:
    """Ставит задачу сборки в очередь Celery."""

    def send(self, job_id: str, lang: Lang) -> None:
        from app.worker import build_pdf

        build_pdf.apply_async(args=(job_id, lang), retry=False)


@lru_cache
def _storage() -> Storage:
    return Storage.from_settings(get_settings())


def get_storage() -> Storage:
    try:
        return _storage()
    except StorageUnavailableError as error:
        raise HTTPException(status_code=503, detail=UNAVAILABLE) from error


def get_dispatcher() -> Dispatcher:
    if get_settings().celery_broker_url is None:
        raise HTTPException(status_code=503, detail=UNAVAILABLE)
    return Dispatcher()


Sessionmaker = Annotated[async_sessionmaker[AsyncSession], Depends(get_sessionmaker)]
RedisDep = Annotated[Redis, Depends(get_redis)]
StorageDep = Annotated[Storage, Depends(get_storage)]
LangQuery = Annotated[Lang, Query(description="Язык резюме")]


def _url(version: int, lang: Lang) -> str:
    return pdf_builds.file_url(get_settings().root_path, version, lang)


def _pdf(data: bytes, name: str, lang: Lang) -> Response:
    return Response(
        content=data,
        media_type="application/pdf",
        headers={
            "Content-Disposition": (
                f"inline; filename=\"resume-{lang}.pdf\"; filename*=UTF-8''{quote(name)}"
            ),
            "Cache-Control": "no-cache",
        },
    )


async def _get_file(storage: Storage, version: int, lang: Lang) -> bytes | None:
    try:
        return await asyncio.to_thread(storage.get, object_key(version, lang))
    except StorageUnavailableError as error:
        raise HTTPException(status_code=503, detail=UNAVAILABLE) from error


async def queue_published(
    sessionmaker: async_sessionmaker[AsyncSession],
    redis: Redis,
    dispatcher: Dispatcher,
) -> None:
    """Поставить сборку PDF текущей версии на обоих языках (после публикации)."""
    for lang in get_args(Lang):
        resume = await load_resume(sessionmaker, redis, lang)
        if resume is None:
            return
        await pdf_builds.ensure_version_build(
            redis,
            resume["version"],
            resume["lang"],
            resume["resume"]["profile"]["name"],
            dispatcher.send,
            get_settings().pdf_job_ttl,
        )


@router.post(
    "/resume/pdf",
    status_code=202,
    response_model=Build,
    responses={
        404: {"model": ErrorOut, "description": NOT_PUBLISHED},
        503: {"model": ErrorOut, "description": UNAVAILABLE},
    },
    dependencies=[Depends(rate_limit("pdf", 6))],
    summary="Собрать PDF резюме",
)
async def start_build(
    sessionmaker: Sessionmaker,
    redis: RedisDep,
    storage: StorageDep,
    dispatcher: Annotated[Dispatcher, Depends(get_dispatcher)],
    lang: LangQuery = "ru",
) -> dict[str, Any]:
    steps = [pdf_builds.step("accepted")]
    resume = await load_resume(sessionmaker, redis, lang)
    if resume is None:
        raise HTTPException(status_code=404, detail=NOT_PUBLISHED)
    version: int = resume["version"]
    actual: Lang = resume["lang"]
    name: str = resume["resume"]["profile"]["name"]
    ttl = get_settings().pdf_job_ttl
    try:
        cached = await asyncio.to_thread(storage.exists, object_key(version, actual))
    except StorageUnavailableError as error:
        raise HTTPException(status_code=503, detail=UNAVAILABLE) from error
    steps.append(pdf_builds.step("cache_check"))
    build = pdf_builds.new_build(uuid.uuid4().hex, version, actual, name, steps)
    try:
        if cached:
            build = {**build, "cached": True}
            await pdf_builds.save(redis, build, ttl)
            return await pdf_builds.issue_link(redis, build, _url(version, actual), ttl)
        build = pdf_builds.advance(build, "queued")
        await pdf_builds.save(redis, build, ttl)
    except RedisErrors as error:
        raise HTTPException(status_code=503, detail=UNAVAILABLE) from error
    try:
        await asyncio.to_thread(dispatcher.send, build["job_id"], actual)
    except Exception as error:
        await redis.delete(pdf_builds.build_key(build["job_id"]))
        raise HTTPException(status_code=503, detail=UNAVAILABLE) from error
    return build


@router.get(
    "/resume/pdf/{job_id}",
    response_model=Build,
    responses={404: {"model": ErrorOut, "description": BUILD_NOT_FOUND}},
    dependencies=[Depends(rate_limit("pdf-status", 120))],
    summary="Состояние сборки PDF",
)
async def build_status(
    redis: RedisDep, job_id: Annotated[str, Path(pattern=r"^[0-9a-f]{32}$")]
) -> dict[str, Any]:
    try:
        build = await pdf_builds.load(redis, job_id)
        if build is None:
            raise HTTPException(status_code=404, detail=BUILD_NOT_FOUND)
        steps = [item["key"] for item in build["steps"]]
        if build["state"] == "running" and steps[-1] == "file_ready":
            build = await pdf_builds.issue_link(
                redis,
                build,
                _url(build["version"], build["lang"]),
                get_settings().pdf_job_ttl,
            )
    except RedisErrors as error:
        raise HTTPException(status_code=503, detail=UNAVAILABLE) from error
    return build


@router.get(
    "/resume/files/{version}/{lang}.pdf",
    response_class=Response,
    responses={
        200: {"content": {"application/pdf": {}}},
        404: {"model": ErrorOut, "description": FILE_NOT_FOUND},
    },
    dependencies=[Depends(rate_limit("pdf-file", FILE_PER_MINUTE))],
    summary="Готовый PDF текущей версии резюме",
)
async def resume_file(
    sessionmaker: Sessionmaker,
    redis: RedisDep,
    storage: StorageDep,
    version: int,
    lang: Lang,
) -> Response:
    resume = await load_resume(sessionmaker, redis, lang)
    if resume is None or resume["version"] != version or resume["lang"] != lang:
        raise HTTPException(status_code=404, detail=FILE_NOT_FOUND)
    data = await _get_file(storage, version, lang)
    if data is None:
        raise HTTPException(status_code=404, detail=FILE_NOT_FOUND)
    return _pdf(
        data, pdf_builds.filename(resume["resume"]["profile"]["name"], lang), lang
    )


@router.get(
    "/resume.pdf",
    response_class=Response,
    responses={
        200: {"content": {"application/pdf": {}}},
        404: {"model": ErrorOut, "description": NOT_PUBLISHED},
        503: {"model": ErrorOut, "description": UNAVAILABLE},
    },
    dependencies=[Depends(rate_limit("pdf-direct", FILE_PER_MINUTE))],
    summary="PDF текущей версии резюме одним ответом",
)
async def resume_pdf(
    sessionmaker: Sessionmaker,
    redis: RedisDep,
    storage: StorageDep,
    dispatcher: Annotated[Dispatcher, Depends(get_dispatcher)],
    lang: LangQuery = "ru",
) -> Response:
    resume = await load_resume(sessionmaker, redis, lang)
    if resume is None:
        raise HTTPException(status_code=404, detail=NOT_PUBLISHED)
    version: int = resume["version"]
    actual: Lang = resume["lang"]
    name: str = resume["resume"]["profile"]["name"]
    data = await _get_file(storage, version, actual)
    if data is None:
        try:
            job_id = await pdf_builds.ensure_version_build(
                redis,
                version,
                actual,
                name,
                dispatcher.send,
                get_settings().pdf_job_ttl,
            )
            ready = await pdf_builds.wait_file(
                redis, version, actual, job_id, WAIT_SECONDS, POLL_SECONDS
            )
        except Exception as error:
            raise HTTPException(status_code=503, detail=UNAVAILABLE) from error
        data = await _get_file(storage, version, actual) if ready else None
        if data is None:
            raise HTTPException(status_code=503, detail=UNAVAILABLE)
    return _pdf(data, pdf_builds.filename(name, actual), actual)

import asyncio
from collections.abc import AsyncIterator, Iterator
from typing import Any
from unittest.mock import MagicMock

import boto3
import httpx
import pytest
from fastapi import FastAPI, HTTPException
from moto import mock_aws
from redis import Redis as SyncRedis
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api import pdf as api
from app.content import publish
from app.content.i18n import Lang
from app.main import Services
from app.models import Profile
from app.resume import pdf_builds
from app.resume.storage import Storage, StorageUnavailableError, object_key
from app.seed import load
from app.settings import get_settings
from app.worker import run_build

pytestmark = pytest.mark.integration

FULL = [
    "accepted",
    "cache_check",
    "queued",
    "worker_started",
    "data_loaded",
    "file_ready",
    "link_issued",
]
CACHED = ["accepted", "cache_check", "link_issued"]


class InlineDispatcher(api.Dispatcher):
    """Выполняет сборку сразу, как это сделал бы воркер."""

    def __init__(self, storage: Storage) -> None:
        self.storage = storage
        self.sent: list[tuple[str, Lang]] = []

    def send(self, job_id: str, lang: Lang) -> None:
        self.sent.append((job_id, lang))
        redis = SyncRedis.from_url(str(get_settings().redis_url))
        try:
            run_build(
                job_id, lang, redis=redis, storage=self.storage, settings=get_settings()
            )
        finally:
            redis.close()


class FailingDispatcher(api.Dispatcher):
    def send(self, job_id: str, lang: Lang) -> None:
        raise ConnectionError("broker is down")


@pytest.fixture
def storage() -> Iterator[Storage]:
    with mock_aws():
        yield Storage(boto3.client("s3", region_name="us-east-1"), "resume")


@pytest.fixture
def dispatcher(storage: Storage) -> InlineDispatcher:
    return InlineDispatcher(storage)


@pytest.fixture
def application(
    sessionmaker: async_sessionmaker[AsyncSession],
    redis: Redis,
    storage: Storage,
    dispatcher: InlineDispatcher,
) -> FastAPI:
    application = FastAPI()
    application.include_router(api.router)
    application.state.services = Services(
        database=MagicMock(), redis=redis, sessionmaker=sessionmaker
    )
    application.dependency_overrides[api.get_storage] = lambda: storage
    application.dependency_overrides[api.get_dispatcher] = lambda: dispatcher
    return application


@pytest.fixture
async def client(application: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=application), base_url="http://test"
    ) as client:
        yield client


@pytest.fixture
async def seeded(session: AsyncSession, redis: Redis) -> None:
    await load(session, redis)


def keys(build: dict[str, Any]) -> list[str]:
    return [step["key"] for step in build["steps"]]


async def test_not_published(client: httpx.AsyncClient) -> None:
    response = await client.post("/resume/pdf")
    assert response.status_code == 404


async def test_build_then_cache(
    client: httpx.AsyncClient, seeded: None, dispatcher: InlineDispatcher
) -> None:
    started = await client.post("/resume/pdf", params={"lang": "en"})
    assert started.status_code == 202
    build = started.json()
    assert build["state"] == "pending"
    assert keys(build) == ["accepted", "cache_check", "queued"]
    assert build["filename"].endswith(".pdf")

    status = (await client.get(f"/resume/pdf/{build['job_id']}")).json()
    assert status["state"] == "done"
    assert keys(status) == FULL
    assert status["url"] == f"/resume/files/{build['version']}/en.pdf"
    again = (await client.get(f"/resume/pdf/{build['job_id']}")).json()
    assert keys(again) == FULL

    file = await client.get(status["url"])
    assert file.status_code == 200
    assert file.headers["content-type"] == "application/pdf"
    assert file.content.startswith(b"%PDF")

    cached = await client.post("/resume/pdf", params={"lang": "en"})
    assert cached.status_code == 202
    assert cached.json()["cached"] is True
    assert keys(cached.json()) == CACHED
    assert len(dispatcher.sent) == 1


async def test_status_unknown_and_invalid(client: httpx.AsyncClient) -> None:
    assert (await client.get(f"/resume/pdf/{'0' * 32}")).status_code == 404
    assert (await client.get("/resume/pdf/nope")).status_code == 422


async def test_publish_resets_pdf_cache(
    client: httpx.AsyncClient,
    seeded: None,
    session: AsyncSession,
    redis: Redis,
    dispatcher: InlineDispatcher,
) -> None:
    first = (await client.post("/resume/pdf")).json()
    assert (await client.post("/resume/pdf")).json()["cached"] is True

    profile = await session.get(Profile, 1)
    assert profile is not None
    profile.about = "Новый текст о себе"
    await session.commit()
    version = await publish(session, redis, comment="правка")
    assert version.number == first["version"] + 1

    rebuilt = await client.post("/resume/pdf")
    assert rebuilt.json()["cached"] is False
    assert rebuilt.json()["version"] == version.number
    assert keys(rebuilt.json()) == ["accepted", "cache_check", "queued"]
    status = (await client.get(f"/resume/pdf/{rebuilt.json()['job_id']}")).json()
    assert status["url"] == f"/resume/files/{version.number}/ru.pdf"
    file = await client.get(status["url"])
    assert file.status_code == 200
    assert len(dispatcher.sent) == 2


async def test_file_of_other_version(client: httpx.AsyncClient, seeded: None) -> None:
    assert (await client.get("/resume/files/99/ru.pdf")).status_code == 404
    assert (await client.get("/resume/files/1/ru.pdf")).status_code == 404


async def test_worker_skips_changed_version(
    client: httpx.AsyncClient, seeded: None, redis: Redis, storage: Storage
) -> None:
    build = pdf_builds.new_build("a" * 32, 99, "ru", "Имя", [])
    await pdf_builds.save(redis, build, 60)
    sync = SyncRedis.from_url(str(get_settings().redis_url))
    try:
        result = await asyncio.to_thread(
            run_build,
            build["job_id"],
            "ru",
            redis=sync,
            storage=storage,
            settings=get_settings(),
        )
        missing = await asyncio.to_thread(
            run_build,
            "b" * 32,
            "ru",
            redis=sync,
            storage=storage,
            settings=get_settings(),
        )
        assert missing is None
    finally:
        sync.close()
    assert result is not None
    assert result["error"] == "version_changed"
    assert storage.get(object_key(99, "ru")) is None


async def test_worker_storage_failure(
    seeded: None, redis: Redis, storage: Storage
) -> None:
    broken = MagicMock(spec=Storage)
    broken.put.side_effect = StorageUnavailableError("down")
    build = pdf_builds.new_build("c" * 32, 1, "ru", "Имя", [])
    await pdf_builds.save(redis, build, 60)
    sync = SyncRedis.from_url(str(get_settings().redis_url))
    try:
        result = await asyncio.to_thread(
            run_build,
            build["job_id"],
            "ru",
            redis=sync,
            storage=broken,
            settings=get_settings(),
        )
    finally:
        sync.close()
    assert result is not None
    assert result["state"] == "failed"
    assert result["error"] == "build_failed"


async def test_broker_down(
    application: FastAPI, client: httpx.AsyncClient, seeded: None, redis: Redis
) -> None:
    application.dependency_overrides[api.get_dispatcher] = FailingDispatcher
    response = await client.post("/resume/pdf")
    assert response.status_code == 503
    assert await redis.keys("pdf:build:*") == []


async def test_storage_down(
    application: FastAPI, client: httpx.AsyncClient, seeded: None
) -> None:
    broken = MagicMock(spec=Storage)
    broken.exists.side_effect = StorageUnavailableError("down")
    application.dependency_overrides[api.get_storage] = lambda: broken
    assert (await client.post("/resume/pdf")).status_code == 503


def test_unconfigured_dependencies() -> None:
    api._storage.cache_clear()
    with pytest.raises(HTTPException) as storage_error:
        api.get_storage()
    assert storage_error.value.status_code == 503
    with pytest.raises(HTTPException) as broker_error:
        api.get_dispatcher()
    assert broker_error.value.status_code == 503

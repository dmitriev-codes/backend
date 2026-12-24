import asyncio

import pytest
from redis.asyncio import Redis
from starlette.testclient import TestClient

from app.admin.views import PublicationView
from app.api.pdf import Dispatcher
from app.content.i18n import Lang
from app.resume import pdf_builds
from app.settings import Settings

from .test_admin_content import create_job, publish


class Recorder(Dispatcher):
    def __init__(self) -> None:
        self.sent: list[tuple[str, Lang]] = []

    def send(self, job_id: str, lang: Lang) -> None:
        self.sent.append((job_id, lang))


class Broken(Dispatcher):
    def send(self, job_id: str, lang: Lang) -> None:
        raise ConnectionError("broker is down")


def pdf_keys(settings: Settings) -> list[bytes]:
    async def keys() -> list[bytes]:
        redis = Redis.from_url(str(settings.redis_url))
        try:
            found: list[bytes] = await redis.keys("pdf:version:*")
            return sorted(found)
        finally:
            await redis.aclose()

    return asyncio.run(keys())


def test_publish_queues_pdf_for_both_languages(
    admin: TestClient,
    profile: None,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorder = Recorder()
    monkeypatch.setattr(PublicationView, "dispatcher", lambda self: recorder)
    create_job(admin)
    assert publish(admin).status_code == 303
    assert sorted(lang for _, lang in recorder.sent) == ["en", "ru"]
    assert pdf_keys(settings) == [
        pdf_builds.version_key(1, "en").encode(),
        pdf_builds.version_key(1, "ru").encode(),
    ]
    assert "Опубликована Версия 1" in admin.get("/admin/publication").text


def test_publish_succeeds_when_queue_fails(
    admin: TestClient,
    profile: None,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(PublicationView, "dispatcher", lambda self: Broken())
    create_job(admin)
    assert publish(admin).status_code == 303
    assert "Опубликована Версия 1" in admin.get("/admin/publication").text
    assert pdf_keys(settings) == []


def test_publish_without_broker(
    admin: TestClient, profile: None, settings: Settings
) -> None:
    assert settings.celery_broker_url is None
    create_job(admin)
    assert publish(admin).status_code == 303
    assert "Опубликована Версия 1" in admin.get("/admin/publication").text
    assert pdf_keys(settings) == []

import re
from collections.abc import AsyncIterator

import httpx
import pytest
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.content import find_phones, publish
from app.content.cache import CURRENT_KEY
from app.content.validation import iter_strings
from app.main import create_app
from app.models import Job
from app.ratelimit import TOO_MANY_REQUESTS
from app.resume.text import WIDTH
from app.seed import load
from app.settings import get_settings
from tests.test_content_api import make_client

pytestmark = pytest.mark.integration

CYRILLIC = re.compile(r"[А-Яа-яЁё]")
# Имена собственные, которые на английском остаются кириллицей. Сейчас таких нет;
# если появятся, их добавляют сюда явно, а не ослабляют проверку.
CYRILLIC_ALLOWED: tuple[str, ...] = ()

# Поля снимка, которых нет в тексте чека дословно: служебные значения, адреса
# контактов (в чеке их значение), дубли (короткое имя компании, заголовок и
# результат достижения повторяют его текст) и даты в другом формате.
NOT_PRINTED = re.compile(
    r"^(contacts\[\d+\]\.(kind|url)|jobs\[\d+\]\.(short_name|start_date|end_date)"
    r"|achievements\[\d+\]\.(title|result)|profile\.resume_updated_at)$"
)


def squash(text: str) -> str:
    return " ".join(text.split())


def cyrillic_outside_allowed(text: str) -> list[str]:
    for name in CYRILLIC_ALLOWED:
        text = text.replace(name, "")
    return CYRILLIC.findall(text)


@pytest.fixture
async def client(
    sessionmaker: async_sessionmaker[AsyncSession], redis: Redis
) -> AsyncIterator[httpx.AsyncClient]:
    async with make_client(sessionmaker, redis) as client:
        yield client


@pytest.fixture
async def seeded(session: AsyncSession, redis: Redis) -> None:
    await load(session, redis)


@pytest.mark.parametrize("path", ["/resume.json", "/resume.txt"])
async def test_not_published(client: httpx.AsyncClient, path: str) -> None:
    response = await client.get(path)
    assert response.status_code == 404
    assert response.json() == {"detail": "Содержимое ещё не опубликовано"}


@pytest.mark.parametrize("path", ["/resume.json", "/resume.txt"])
async def test_bad_lang(client: httpx.AsyncClient, seeded: None, path: str) -> None:
    assert (await client.get(path, params={"lang": "de"})).status_code == 422


@pytest.mark.parametrize("lang", ["ru", "en"])
async def test_json_matches_content(
    client: httpx.AsyncClient, seeded: None, lang: str
) -> None:
    content = (await client.get("/content", params={"lang": lang})).json()
    response = await client.get("/resume.json", params={"lang": lang})
    assert response.status_code == 200
    assert response.headers["Vary"] == "Accept-Language"
    body = response.json()
    expected = {
        key: value
        for key, value in content["content"].items()
        if key not in ("schema", "board")
    }
    assert body == {
        "version": content["version"],
        "published_at": content["published_at"],
        "lang": lang,
        "resume": expected,
    }


async def test_language_from_header(client: httpx.AsyncClient, seeded: None) -> None:
    headers = {"Accept-Language": "en-US,en;q=0.9,ru;q=0.5"}
    body = (await client.get("/resume.json", headers=headers)).json()
    assert body["lang"] == "en"
    assert body["resume"]["profile"]["position"] == "Python Developer"
    text = (await client.get("/resume.txt", headers=headers)).text
    assert "RECEIPT" in text
    assert (await client.get("/resume.json")).json()["lang"] == "ru"
    explicit = await client.get("/resume.txt", params={"lang": "ru"}, headers=headers)
    assert "КАССОВЫЙ ЧЕК" in explicit.text


@pytest.mark.parametrize("lang", ["ru", "en"])
async def test_text_matches_content(
    client: httpx.AsyncClient, seeded: None, lang: str
) -> None:
    content = (await client.get("/resume.json", params={"lang": lang})).json()
    response = await client.get("/resume.txt", params={"lang": lang})
    assert response.status_code == 200
    assert response.headers["content-type"] == "text/plain; charset=utf-8"
    assert response.headers["Vary"] == "Accept-Language"
    printed = squash(response.text)
    missing = [
        path
        for path, value in iter_strings(content["resume"])
        if value and not NOT_PRINTED.match(path) and squash(value) not in printed
    ]
    assert missing == []
    for job in content["resume"]["jobs"]:
        for item in job["items"]:
            assert squash(f"- {item}") in printed
    for contact in content["resume"]["contacts"]:
        assert contact["value"] in printed
    site = str(get_settings().site_url)
    assert printed.count(site) >= 2
    assert site.rstrip("/") + "/resume.json" in printed


@pytest.mark.parametrize("lang", ["ru", "en"])
async def test_text_width(client: httpx.AsyncClient, seeded: None, lang: str) -> None:
    text = (await client.get("/resume.txt", params={"lang": lang})).text
    assert text.endswith("\n")
    for line in text.splitlines():
        if len(line) > WIDTH:
            assert len(line.split()) == 1, line


@pytest.mark.parametrize("lang", ["ru", "en"])
async def test_no_phones(client: httpx.AsyncClient, seeded: None, lang: str) -> None:
    for path in ("/resume.json", "/resume.txt"):
        response = await client.get(path, params={"lang": lang})
        assert find_phones(response.text) == []


async def test_english_without_cyrillic(
    client: httpx.AsyncClient, seeded: None
) -> None:
    body = (await client.get("/resume.json", params={"lang": "en"})).json()
    leaks = {
        path: value
        for path, value in iter_strings(body)
        if cyrillic_outside_allowed(value)
    }
    assert leaks == {}
    text = (await client.get("/resume.txt", params={"lang": "en"})).text
    assert cyrillic_outside_allowed(text) == []


async def test_russian_labels(client: httpx.AsyncClient, seeded: None) -> None:
    text = (await client.get("/resume.txt", params={"lang": "ru"})).text
    for label in ("ОБО МНЕ", "ОПЫТ РАБОТЫ", "ПРОЕКТ", "ТЕХНОЛОГИИ", "НАВЫКИ", "ИТОГ"):
        assert label in text
    assert "Резюме обновлено" in text
    assert "22 декабря 2026" in text
    assert "н. в." in text


async def test_new_publication_reaches_text(
    client: httpx.AsyncClient, session: AsyncSession, redis: Redis, seeded: None
) -> None:
    before = await client.get("/resume.txt")
    assert "Версия 1" in before.text
    job = (await session.scalars(select(Job).order_by(Job.order))).first()
    assert job is not None
    job.position = "Ведущий разработчик"
    await session.commit()
    await publish(session, redis, comment="правка", author="test")
    after = await client.get("/resume.txt")
    assert "Версия 2" in after.text
    assert "Ведущий разработчик" in after.text
    body = (await client.get("/resume.json")).json()
    assert body["version"] == 2
    assert body["resume"]["jobs"][0]["position"] == "Ведущий разработчик"


async def test_root_path_in_json_link(
    client: httpx.AsyncClient, seeded: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "root_path", "/api")
    text = (await client.get("/resume.txt")).text
    site = str(get_settings().site_url).rstrip("/")
    assert f"{site}/api/resume.json" in text


async def test_rate_limit(
    client: httpx.AsyncClient, seeded: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.ratelimit.time.time", lambda: 1_800_000_030.0)
    statuses: list[int] = []
    for index in range(61):
        path = "/resume.json" if index % 2 else "/resume.txt"
        statuses.append((await client.get(path)).status_code)
    assert statuses[:60] == [200] * 60
    assert statuses[60] == 429
    limited = await client.get("/resume.json")
    assert limited.status_code == 429
    assert limited.json() == {"detail": TOO_MANY_REQUESTS}
    assert limited.headers["Retry-After"] == "30"
    assert (await client.get("/content")).status_code == 200


def test_openapi_lists_resume() -> None:
    paths = create_app().openapi()["paths"]
    assert "/resume.json" in paths
    assert "/resume.txt" in paths
    assert "429" in paths["/resume.json"]["get"]["responses"]


async def test_cache_miss_reads_database(
    client: httpx.AsyncClient, redis: Redis, seeded: None
) -> None:
    await redis.flushdb()
    response = await client.get("/resume.json")
    assert response.status_code == 200
    assert response.json()["version"] == 1
    assert await redis.get(CURRENT_KEY) == b"1"

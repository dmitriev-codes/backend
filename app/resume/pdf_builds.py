"""Сборки PDF: запись о сборке в Redis и её шаги.

Запись ``pdf:build:<job_id>`` — JSON с состоянием и шагами, живёт PDF_JOB_TTL.
Шаги пишут те, кто их на самом деле выполнил: API — «запрос принят»,
«проверка кэша», «задача в очереди» и «ссылка отдана», воркер — «воркер взял
задачу», «данные из базы», «файл готов». Пока воркер работает, API запись не
перезаписывает, поэтому шаги не теряются. «Ссылку отдана» ставит тот запрос
статуса, который первым увидел готовый файл (``SET NX`` на отдельном ключе).

Сборки для прямого адреса ``/resume.pdf`` и для публикации не показываются
на экране. Одна такая сборка на версию и язык: её ``job_id`` лежит
в ``pdf:version:<версия>:<язык>``, остальные запросы ждут её же.
"""

import asyncio
import json
import time
import uuid
from collections.abc import Callable
from time import monotonic
from typing import Any, Literal

from redis import Redis as SyncRedis
from redis.asyncio import Redis

from app.content.i18n import Lang
from app.resume.pdf import labels

State = Literal["pending", "running", "done", "failed"]
StepKey = Literal[
    "accepted",
    "cache_check",
    "queued",
    "worker_started",
    "data_loaded",
    "file_ready",
    "link_issued",
]


def build_key(job_id: str) -> str:
    return f"pdf:build:{job_id}"


def link_key(job_id: str) -> str:
    return f"pdf:link:{job_id}"


def version_key(version: int, lang: Lang) -> str:
    return f"pdf:version:{version}:{lang}"


def now_ms() -> int:
    return int(time.time() * 1000)


def step(key: StepKey) -> dict[str, Any]:
    return {"key": key, "at": now_ms()}


def file_url(root_path: str, version: int, lang: Lang) -> str:
    return f"{root_path}/resume/files/{version}/{lang}.pdf"


def filename(name: str, lang: Lang) -> str:
    return f"{name} — {labels(lang)['title']}.pdf"


def new_build(
    job_id: str, version: int, lang: Lang, name: str, steps: list[dict[str, Any]]
) -> dict[str, Any]:
    return {
        "job_id": job_id,
        "state": "pending",
        "cached": False,
        "version": version,
        "lang": lang,
        "steps": steps,
        "url": None,
        "filename": filename(name, lang),
        "error": None,
    }


async def save(redis: Redis, build: dict[str, Any], ttl: int) -> None:
    await redis.set(build_key(build["job_id"]), json.dumps(build), ex=ttl)


async def load(redis: Redis, job_id: str) -> dict[str, Any] | None:
    raw = await redis.get(build_key(job_id))
    if raw is None:
        return None
    build: dict[str, Any] = json.loads(raw)
    return build


async def issue_link(
    redis: Redis, build: dict[str, Any], url: str, ttl: int
) -> dict[str, Any]:
    """Отдать ссылку на готовый файл: шаг «ссылка отдана» пишется один раз."""
    if await redis.set(link_key(build["job_id"]), 1, ex=ttl, nx=True):
        build = {
            **build,
            "state": "done",
            "url": url,
            "steps": [*build["steps"], step("link_issued")],
        }
        await save(redis, build, ttl)
        return build
    stored = await load(redis, build["job_id"])
    return stored or build


def sync_load(redis: SyncRedis, job_id: str) -> dict[str, Any] | None:
    raw = redis.get(build_key(job_id))
    if raw is None:
        return None
    build: dict[str, Any] = json.loads(raw)  # type: ignore[arg-type]
    return build


def sync_save(redis: SyncRedis, build: dict[str, Any], ttl: int) -> None:
    redis.set(build_key(build["job_id"]), json.dumps(build), ex=ttl)


def advance(
    build: dict[str, Any],
    key: StepKey,
    state: State | None = None,
    error: str | None = None,
) -> dict[str, Any]:
    result = {**build, "steps": [*build["steps"], step(key)]}
    if state is not None:
        result["state"] = state
    if error is not None:
        result["error"] = error
    return result


def fail(build: dict[str, Any], error: str) -> dict[str, Any]:
    return {**build, "state": "failed", "error": error}


async def ensure_version_build(
    redis: Redis,
    version: int,
    lang: Lang,
    name: str,
    send: Callable[[str, Lang], None],
    ttl: int,
) -> str:
    """Поставить сборку файла версии, если её ещё нет; вернуть её ``job_id``."""
    key = version_key(version, lang)
    job_id = uuid.uuid4().hex
    while not await redis.set(key, job_id, ex=ttl, nx=True):
        existing = await redis.get(key)
        if existing is not None:
            return str(existing.decode())
    build = advance(new_build(job_id, version, lang, name, []), "queued")
    try:
        await save(redis, build, ttl)
        await asyncio.to_thread(send, job_id, lang)
    except BaseException:
        await redis.delete(key, build_key(job_id))
        raise
    return job_id


async def wait_file(
    redis: Redis, version: int, lang: Lang, job_id: str, timeout: float, poll: float
) -> bool:
    """Ждать, пока воркер положит файл; False — сборка не удалась или не успела.

    Неудачную сборку забывает, чтобы следующий запрос поставил новую.
    """
    deadline = monotonic() + timeout
    while True:
        build = await load(redis, job_id)
        if build is None or build["state"] == "failed":
            key = version_key(version, lang)
            stored = await redis.get(key)
            if stored is not None and stored.decode() == job_id:
                await redis.delete(key)
            return False
        if build["steps"][-1]["key"] == "file_ready":
            return True
        if monotonic() >= deadline:
            return False
        await asyncio.sleep(poll)

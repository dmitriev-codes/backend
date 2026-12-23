"""Начальные данные из резюме от 22.12.2026: ``python -m app.seed``."""

import json
from datetime import date, datetime
from pathlib import Path
from typing import Any

from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.content import publish
from app.models import (
    Achievement,
    BoardLine,
    BoardScreen,
    Contact,
    ContactKind,
    ContentVersion,
    Education,
    Job,
    JobItem,
    Language,
    Link,
    Profile,
    Skill,
)

SEED_FILE = Path(__file__).with_name("resume.json")
SEED_COMMENT = "Начальные данные из резюме от 22.12.2026"
SEED_AUTHOR = "seed"


def read_seed(path: Path = SEED_FILE) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return data


def _date(value: str | None) -> date | None:
    return date.fromisoformat(value) if value else None


def build_objects(data: dict[str, Any]) -> list[Any]:
    profile = data["profile"]
    objects: list[Any] = [
        Profile(
            id=1,
            name=profile["name"],
            position=profile["position"],
            nickname=profile["nickname"],
            location=profile["location"],
            about=profile["about"],
            resume_updated_at=datetime.fromisoformat(profile["resume_updated_at"]),
        )
    ]
    objects += [
        Contact(
            kind=ContactKind(item["kind"]),
            value=item["value"],
            url=item["url"],
            label=item["label"],
            order=item["order"],
        )
        for item in data["contacts"]
    ]
    objects += [
        Link(title=item["title"], url=item["url"], order=item["order"])
        for item in data["links"]
    ]
    jobs: dict[str, Job] = {}
    for item in data["jobs"]:
        job = Job(
            company=item["company"],
            short_name=item["short_name"],
            position=item["position"],
            start_date=_date(item["start_date"]),
            end_date=_date(item["end_date"]),
            city=item["city"],
            website=item["website"],
            industry=item["industry"],
            project=item["project"],
            extra_projects=item["extra_projects"],
            technologies=item["technologies"],
            order=item["order"],
            items=[
                JobItem(text=text, order=index)
                for index, text in enumerate(item["items"], start=1)
            ],
        )
        jobs[job.short_name] = job
        objects.append(job)
    objects += [
        Skill(name=item["name"], level=item["level"], order=item["order"])
        for item in data["skills"]
    ]
    objects += [
        Education(
            level=item["level"],
            institution=item["institution"],
            city=item["city"],
            degree=item["degree"],
            year=item["year"],
            order=item["order"],
        )
        for item in data["education"]
    ]
    objects += [
        Language(
            name=item["name"],
            level=item["level"],
            native=item["native"],
            order=item["order"],
        )
        for item in data["languages"]
    ]
    objects += [
        Achievement(
            text=item["text"],
            title=item["title"],
            result=item["result"],
            order=item["order"],
        )
        for item in data["achievements"]
    ]
    objects += [
        BoardLine(
            screen=BoardScreen(item["screen"]),
            text=item["text"],
            source=item["source"],
            job=jobs[item["job"]] if item.get("job") else None,
            order=item["order"],
            enabled=True,
        )
        for item in data["board"]
    ]
    return objects


async def load(
    session: AsyncSession, redis: Redis, data: dict[str, Any] | None = None
) -> ContentVersion | None:
    """Загрузить резюме и опубликовать версию 1, только если база пуста.

    Если есть профиль или хоть одна версия, ничего не меняет и возвращает None:
    сид запускается при каждой выкладке и не должен затирать правки из админки.
    """
    has_profile = await session.scalar(select(Profile.id).limit(1)) is not None
    has_versions = await session.scalar(select(ContentVersion.id).limit(1)) is not None
    if has_profile or has_versions:
        return None
    session.add_all(build_objects(data or read_seed()))
    await session.flush()
    return await publish(session, redis, comment=SEED_COMMENT, author=SEED_AUTHOR)

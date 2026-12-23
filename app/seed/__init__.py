"""Начальные данные из резюме от 22.12.2026: ``python -m app.seed``."""

import json
import logging
from collections.abc import Awaitable, Callable
from datetime import date, datetime
from pathlib import Path
from typing import Any

from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.content import build_snapshot, publish
from app.content.i18n import localize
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
    PublishedContent,
    SeedPatch,
    Skill,
)

logger = logging.getLogger(__name__)

SEED_FILE = Path(__file__).with_name("resume.json")
SEED_EN_FILE = Path(__file__).with_name("resume.en.json")
SEED_COMMENT = "Начальные данные из резюме от 22.12.2026"
TRANSLATION_COMMENT = "Английский перевод резюме от 22.12.2026"
SEED_AUTHOR = "seed"

# Раздел файла резюме: модель, поле для поиска строки и переводимые поля.
TRANSLATED: dict[str, tuple[type[Any], str, tuple[str, ...]]] = {
    "contacts": (Contact, "value", ("label",)),
    "links": (Link, "url", ("title",)),
    "skills": (Skill, "name", ("name", "level")),
    "education": (Education, "institution", ("level", "institution", "city", "degree")),
    "languages": (Language, "name", ("name", "level")),
    "achievements": (Achievement, "text", ("text", "title", "result")),
    "board": (BoardLine, "text", ("text", "source")),
}
PROFILE_FIELDS = ("name", "position", "location", "about")
JOB_FIELDS = (
    "company",
    "short_name",
    "position",
    "city",
    "industry",
    "project",
    "extra_projects",
    "technologies",
)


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


def _translate(row: Any, fields: tuple[str, ...], ru: Any, en: Any) -> bool:
    """Записать перевод в пустые поля ``*_en``, если русский текст не менялся."""
    changed = False
    for field in fields:
        value = en[field]
        if (
            value
            and getattr(row, field) == ru[field]
            and getattr(row, f"{field}_en") is None
        ):
            setattr(row, f"{field}_en", value)
            changed = True
    return changed


async def apply_translation(
    session: AsyncSession, ru: dict[str, Any], en: dict[str, Any]
) -> bool:
    """Перенести английский перевод в черновик; вернуть True, если что-то изменилось.

    Перевод попадает только в пустые поля ``*_en`` и только туда, где русский
    текст совпадает с резюме: правки из админки не затираются, а к изменённому
    русскому тексту не приклеивается чужой перевод.
    """
    changed = False
    profile = await session.get(Profile, 1)
    if profile is not None:
        changed |= _translate(profile, PROFILE_FIELDS, ru["profile"], en["profile"])
    jobs = await session.scalars(select(Job).options(selectinload(Job.items)))
    by_company = {job.company: job for job in jobs}
    for ru_job, en_job in zip(ru["jobs"], en["jobs"], strict=True):
        job = by_company.get(ru_job["company"])
        if job is None:
            continue
        changed |= _translate(job, JOB_FIELDS, ru_job, en_job)
        by_text = {item.text: item for item in job.items}
        for ru_text, en_text in zip(ru_job["items"], en_job["items"], strict=True):
            item = by_text.get(ru_text)
            if item is not None:
                changed |= _translate(
                    item, ("text",), {"text": ru_text}, {"text": en_text}
                )
    for section, (model, key, fields) in TRANSLATED.items():
        rows: Any = await session.scalars(select(model))
        by_key = {getattr(row, key): row for row in rows}
        for ru_item, en_item in zip(ru[section], en[section], strict=True):
            row = by_key.get(ru_item[key])
            if row is not None:
                changed |= _translate(row, fields, ru_item, en_item)
    return changed


async def _goskey(session: AsyncSession) -> bool:
    """Госключ в первом переводе был транслитом Gosklyuch."""
    items = list(
        await session.scalars(
            select(JobItem).where(JobItem.text_en.contains("Gosklyuch"))
        )
    )
    for item in items:
        item.text_en = (item.text_en or "").replace("Gosklyuch", "Goskey")
    return bool(items)


async def _links(session: AsyncSession) -> bool:
    """Добавить ссылки GitHub, GitLab и LinkedIn и выставить порядок из резюме."""
    by_url = {link.url: link for link in await session.scalars(select(Link))}
    changed = False
    for item in read_seed()["links"]:
        link = by_url.get(item["url"])
        if link is None:
            session.add(
                Link(
                    title=item["title"],
                    title_en=item["title"],
                    url=item["url"],
                    order=item["order"],
                )
            )
            changed = True
        elif link.order != item["order"]:
            link.order = item["order"]
            changed = True
    return changed


# Неточные места первого перевода: старый текст → новый.
WORDING = (
    ("price fixing against the market", "locking in the market price"),
    ("price-fixing service", "price-locking service"),
    ("fiscalized under 54-FZ", "fiscalized under Federal Law 54-FZ"),
)


async def _wording(session: AsyncSession) -> bool:
    """Price fixing по-английски значит ценовой сговор; 54-ФЗ — федеральный закон."""
    changed = False
    jobs = await session.scalars(select(Job).options(selectinload(Job.items)))
    rows: list[tuple[Any, str]] = []
    for job in jobs:
        rows.append((job, "project_en"))
        rows += [(item, "text_en") for item in job.items]
    for row, field in rows:
        text = getattr(row, field)
        if not text:
            continue
        new = text
        for old, replacement in WORDING:
            new = new.replace(old, replacement)
        if new != text:
            setattr(row, field, new)
            changed = True
    return changed


# Правки уже загруженных данных: каждая применяется к базе один раз, по
# идентификатору. Резюме в файлах уже содержит их результат, поэтому на пустой
# базе они только отмечаются применёнными.
PATCHES: dict[str, Callable[[AsyncSession], Awaitable[bool]]] = {
    "2026-12-24-goskey": _goskey,
    "2026-12-24-links": _links,
    "2026-12-24-wording": _wording,
}


async def apply_patches(session: AsyncSession) -> bool:
    """Применить новые правки; вернуть True, если изменились данные."""
    done = set(await session.scalars(select(SeedPatch.id)))
    changed = False
    for patch_id, patch in PATCHES.items():
        if patch_id in done:
            continue
        changed |= await patch(session)
        session.add(SeedPatch(id=patch_id))
    return changed


def _mark_patches_applied(session: AsyncSession) -> None:
    session.add_all(SeedPatch(id=patch_id) for patch_id in PATCHES)


def _russian(content: dict[str, Any]) -> dict[str, Any]:
    result: dict[str, Any] = localize({"content": content}, "ru")["content"]
    result.pop("schema", None)
    return result


async def _draft_is_published(session: AsyncSession) -> bool:
    published = await session.scalar(
        select(ContentVersion.payload).join(
            PublishedContent, PublishedContent.version_id == ContentVersion.id
        )
    )
    if published is None:
        return False
    return _russian(await build_snapshot(session)) == _russian(published)


async def load(
    session: AsyncSession,
    redis: Redis,
    data: dict[str, Any] | None = None,
    data_en: dict[str, Any] | None = None,
) -> ContentVersion | None:
    """Загрузить резюме и опубликовать его; вернуть новую версию или None.

    На пустой базе загружает резюме с переводом и публикует версию 1. На
    заполненной базе только дописывает недостающий английский перевод
    (см. :func:`apply_translation`) и публикует новую версию, если черновик
    совпадал с опубликованной версией. Если в черновике есть неопубликованные
    правки, перевод остаётся в черновике до публикации из админки. Сид
    запускается при каждой выкладке, поэтому повторный запуск ничего не меняет.
    """
    ru = data or read_seed()
    en = data_en or read_seed(SEED_EN_FILE)
    has_profile = await session.scalar(select(Profile.id).limit(1)) is not None
    has_versions = await session.scalar(select(ContentVersion.id).limit(1)) is not None
    if not has_profile and not has_versions:
        session.add_all(build_objects(ru))
        await session.flush()
        await apply_translation(session, ru, en)
        _mark_patches_applied(session)
        return await publish(session, redis, comment=SEED_COMMENT, author=SEED_AUTHOR)
    if not has_profile:
        return None
    publishable = await _draft_is_published(session)
    changed = await apply_translation(session, ru, en)
    changed |= await apply_patches(session)
    if not changed or not publishable:
        await session.commit()
        if changed:
            logger.warning("seed changes saved to draft, publish them from the admin")
        return None
    return await publish(
        session, redis, comment=TRANSLATION_COMMENT, author=SEED_AUTHOR
    )

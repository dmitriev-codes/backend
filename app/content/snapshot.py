from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models import (
    Achievement,
    BoardLine,
    Contact,
    Education,
    Job,
    Language,
    Link,
    Profile,
    Skill,
)

SCHEMA_VERSION = 1


class EmptyContentError(LookupError):
    """В черновике нет профиля: публиковать нечего."""


async def build_snapshot(session: AsyncSession) -> dict[str, Any]:
    """Собрать снимок черновика (текущих таблиц) в виде JSON-совместимого словаря.

    Тот же словарь сохраняется в версию при публикации и служит предпросмотром.
    """
    profile = await session.get(Profile, 1)
    if profile is None:
        raise EmptyContentError("Профиль не заполнен")

    contacts = await session.scalars(
        select(Contact).order_by(Contact.order, Contact.id)
    )
    links = await session.scalars(select(Link).order_by(Link.order, Link.id))
    jobs = await session.scalars(
        select(Job).options(selectinload(Job.items)).order_by(Job.order, Job.id)
    )
    skills = await session.scalars(select(Skill).order_by(Skill.order, Skill.id))
    education = await session.scalars(
        select(Education).order_by(Education.order, Education.id)
    )
    languages = await session.scalars(
        select(Language).order_by(Language.order, Language.id)
    )
    achievements = await session.scalars(
        select(Achievement).order_by(Achievement.order, Achievement.id)
    )
    board = await session.scalars(
        select(BoardLine)
        .where(BoardLine.enabled)
        .order_by(BoardLine.screen, BoardLine.order, BoardLine.id)
    )

    return {
        "schema": SCHEMA_VERSION,
        "profile": {
            "name": profile.name,
            "position": profile.position,
            "nickname": profile.nickname,
            "location": profile.location,
            "about": profile.about,
            "resume_updated_at": profile.resume_updated_at.isoformat(),
        },
        "contacts": [
            {
                "kind": contact.kind.value,
                "value": contact.value,
                "url": contact.url,
                "label": contact.label,
            }
            for contact in contacts
        ],
        "links": [{"title": link.title, "url": link.url} for link in links],
        "jobs": [
            {
                "id": job.id,
                "company": job.company,
                "short_name": job.short_name,
                "position": job.position,
                "start_date": job.start_date.isoformat(),
                "end_date": job.end_date.isoformat() if job.end_date else None,
                "city": job.city,
                "website": job.website,
                "industry": job.industry,
                "project": job.project,
                "items": [item.text for item in job.items],
                "extra_projects": job.extra_projects,
                "technologies": job.technologies,
            }
            for job in jobs
        ],
        "skills": [{"name": skill.name, "level": skill.level} for skill in skills],
        "education": [
            {
                "level": item.level,
                "institution": item.institution,
                "city": item.city,
                "degree": item.degree,
                "year": item.year,
            }
            for item in education
        ],
        "languages": [
            {"name": item.name, "level": item.level, "native": item.native}
            for item in languages
        ],
        "achievements": [
            {"text": item.text, "title": item.title, "result": item.result}
            for item in achievements
        ],
        "board": [
            {
                "screen": line.screen.value,
                "text": line.text,
                "source": line.source,
                "job_id": line.job_id,
            }
            for line in board
        ],
    }

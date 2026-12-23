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

SCHEMA_VERSION = 2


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
            "name_en": profile.name_en,
            "position": profile.position,
            "position_en": profile.position_en,
            "nickname": profile.nickname,
            "location": profile.location,
            "location_en": profile.location_en,
            "about": profile.about,
            "about_en": profile.about_en,
            "resume_updated_at": profile.resume_updated_at.isoformat(),
        },
        "contacts": [
            {
                "kind": contact.kind.value,
                "value": contact.value,
                "url": contact.url,
                "label": contact.label,
                "label_en": contact.label_en,
            }
            for contact in contacts
        ],
        "links": [
            {"title": link.title, "title_en": link.title_en, "url": link.url}
            for link in links
        ],
        "jobs": [
            {
                "id": job.id,
                "company": job.company,
                "company_en": job.company_en,
                "short_name": job.short_name,
                "short_name_en": job.short_name_en,
                "position": job.position,
                "position_en": job.position_en,
                "start_date": job.start_date.isoformat(),
                "end_date": job.end_date.isoformat() if job.end_date else None,
                "city": job.city,
                "city_en": job.city_en,
                "website": job.website,
                "industry": job.industry,
                "industry_en": job.industry_en,
                "project": job.project,
                "project_en": job.project_en,
                "items": [item.text for item in job.items],
                "items_en": [item.text_en for item in job.items],
                "extra_projects": job.extra_projects,
                "extra_projects_en": job.extra_projects_en,
                "technologies": job.technologies,
                "technologies_en": job.technologies_en,
            }
            for job in jobs
        ],
        "skills": [
            {
                "name": skill.name,
                "name_en": skill.name_en,
                "level": skill.level,
                "level_en": skill.level_en,
            }
            for skill in skills
        ],
        "education": [
            {
                "level": item.level,
                "level_en": item.level_en,
                "institution": item.institution,
                "institution_en": item.institution_en,
                "city": item.city,
                "city_en": item.city_en,
                "degree": item.degree,
                "degree_en": item.degree_en,
                "year": item.year,
            }
            for item in education
        ],
        "languages": [
            {
                "name": item.name,
                "name_en": item.name_en,
                "level": item.level,
                "level_en": item.level_en,
                "native": item.native,
            }
            for item in languages
        ],
        "achievements": [
            {
                "text": item.text,
                "text_en": item.text_en,
                "title": item.title,
                "title_en": item.title_en,
                "result": item.result,
                "result_en": item.result_en,
            }
            for item in achievements
        ],
        "board": [
            {
                "screen": line.screen.value,
                "text": line.text,
                "text_en": line.text_en,
                "source": line.source,
                "source_en": line.source_en,
                "job_id": line.job_id,
            }
            for line in board
        ],
    }

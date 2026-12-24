from datetime import date
from typing import Any

import pytest
from redis.asyncio import Redis
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.testclient import TestClient

from app.content import load_published
from app.content.cache import CURRENT_KEY
from app.models import ContentVersion, Job, JobItem, Profile
from app.settings import Settings

from .conftest import InSession

JOB = {
    "company": "ООО «Пример»",
    "short_name": "Пример",
    "position": "Python-разработчик",
    "start_date": "2024-01-01",
    "end_date": "2025-06-30",
    "city": "Москва",
    "project": "Внутренний сервис",
    "technologies": "Python, PostgreSQL",
    "order": "1",
}


def create_job(admin: TestClient, **changes: str) -> Any:
    return admin.post("/admin/job/create", data={**JOB, **changes})


def jobs(in_session: InSession) -> list[Job]:
    async def load(session: AsyncSession) -> list[Job]:
        return list((await session.scalars(select(Job).order_by(Job.id))).all())

    return in_session(load)


def published(in_session: InSession) -> dict[str, Any] | None:
    return in_session(load_published)


def versions_count(in_session: InSession) -> int:
    async def count(session: AsyncSession) -> int:
        return await session.scalar(select(func.count(ContentVersion.id))) or 0

    return in_session(count)


def publish(admin: TestClient, comment: str = "") -> Any:
    return admin.post("/admin/publication/publish", data={"comment": comment})


@pytest.mark.parametrize(
    "identity",
    [
        "contact",
        "link",
        "job",
        "job-item",
        "skill",
        "education",
        "language",
        "achievement",
        "board-line",
    ],
)
def test_draft_pages_open(admin: TestClient, identity: str) -> None:
    assert admin.get(f"/admin/{identity}/list").status_code == 200
    assert admin.get(f"/admin/{identity}/create").status_code == 200


def test_menu_lists_publication(admin: TestClient) -> None:
    page = admin.get("/admin/").text
    assert "Публикация и история" in page
    assert "Строки табло" in page


def test_job_crud(admin: TestClient, in_session: InSession) -> None:
    response = create_job(admin)
    assert response.status_code == 302
    [job] = jobs(in_session)
    assert job.short_name == "Пример"
    assert job.start_date == date(2024, 1, 1)
    assert admin.get("/admin/job/list").text.count("ООО «Пример»") >= 1

    response = admin.post(
        f"/admin/job/edit/{job.id}", data={**JOB, "short_name": "Пример 2"}
    )
    assert response.status_code == 302
    [job] = jobs(in_session)
    assert job.short_name == "Пример 2"

    response = admin.post(
        "/admin/job-item/create",
        data={"job": str(job.id), "text": "Пункт", "order": "0"},
    )
    assert response.status_code == 302

    async def items(session: AsyncSession) -> list[str]:
        return list((await session.scalars(select(JobItem.text))).all())

    assert in_session(items) == ["Пункт"]

    response = admin.delete(f"/admin/job/delete?pks={job.id}")
    assert response.status_code == 200
    assert jobs(in_session) == []
    assert in_session(items) == []


@pytest.mark.parametrize(
    "changes,field,message",
    [
        ({"short_name": "Тринадцать зн"}, "short_name", "длиннее 12"),
        ({"end_date": "2023-12-31"}, "end_date", "раньше даты начала"),
        ({"project": "звоните +7 912 345-67-89"}, "project", "телефон"),
        ({"short_name_en": "Thirteen char"}, "short_name_en", "длиннее 12"),
        ({"project_en": "call +7 912 345-67-89"}, "project_en", "телефон"),
    ],
)
def test_validation_on_save(
    admin: TestClient,
    in_session: InSession,
    changes: dict[str, str],
    field: str,
    message: str,
) -> None:
    response = create_job(admin, **changes)
    assert response.status_code == 400
    assert message in response.text
    assert jobs(in_session) == []


def test_english_fields_saved(admin: TestClient, in_session: InSession) -> None:
    response = create_job(
        admin, company_en="Example LLC", short_name_en="Example", short_name=""
    )
    assert response.status_code == 400
    response = create_job(admin, company_en="Example LLC", short_name_en="Example")
    assert response.status_code == 302
    [job] = jobs(in_session)
    assert (job.company_en, job.short_name_en) == ("Example LLC", "Example")
    assert "Компания (EN)" in admin.get(f"/admin/job/edit/{job.id}").text


def test_validation_on_edit(admin: TestClient, in_session: InSession) -> None:
    create_job(admin)
    [job] = jobs(in_session)
    response = admin.post(
        f"/admin/job/edit/{job.id}", data={**JOB, "short_name": "x" * 13}
    )
    assert response.status_code == 400
    assert jobs(in_session)[0].short_name == "Пример"


def test_profile_cannot_be_created_or_deleted(admin: TestClient, profile: None) -> None:
    assert admin.get("/admin/profile/create").status_code == 403
    assert admin.delete("/admin/profile/delete?pks=1").status_code == 403
    assert admin.get("/admin/profile/edit/1").status_code == 200


def test_preview_shows_draft(admin: TestClient, profile: None) -> None:
    create_job(admin)
    response = admin.get("/admin/publication/preview")
    assert response.status_code == 200
    assert "ООО «Пример»" in response.text
    assert "Python-разработчик" in response.text


def test_preview_without_profile(admin: TestClient) -> None:
    response = admin.get("/admin/publication/preview")
    assert response.status_code == 303
    assert "Профиль не заполнен" in admin.get("/admin/publication").text


def test_publish_creates_version(
    admin: TestClient, in_session: InSession, profile: None, settings: Settings
) -> None:
    create_job(admin)
    response = publish(admin, "первая версия")
    assert response.status_code == 303
    assert versions_count(in_session) == 1
    current = published(in_session)
    assert current is not None
    assert current["version"] == 1
    assert [job["company"] for job in current["content"]["jobs"]] == ["ООО «Пример»"]

    async def author(session: AsyncSession) -> tuple[str | None, str | None]:
        version = await session.scalar(select(ContentVersion))
        assert version is not None
        return version.author, version.comment

    assert in_session(author) == ("danil", "первая версия")

    page = admin.get("/admin/publication").text
    assert "Опубликована Версия 1" in page
    assert "первая версия" in page
    assert "на сайте" in page

    async def cached() -> bytes | None:
        redis = Redis.from_url(str(settings.redis_url))
        try:
            value: bytes | None = await redis.get(CURRENT_KEY)
            return value
        finally:
            await redis.aclose()

    import asyncio

    assert asyncio.run(cached()) == b"1"


def test_draft_not_visible_until_published(
    admin: TestClient, in_session: InSession, profile: None
) -> None:
    publish(admin)
    create_job(admin)
    current = published(in_session)
    assert current is not None
    assert current["content"]["jobs"] == []


def test_publish_without_profile(admin: TestClient, in_session: InSession) -> None:
    response = publish(admin)
    assert response.status_code == 303
    assert "Не опубликовано" in admin.get("/admin/publication").text
    assert versions_count(in_session) == 0


def test_publish_rejects_invalid_draft(
    admin: TestClient, in_session: InSession, profile: None
) -> None:
    async def add_phone(session: AsyncSession) -> None:
        profile = await session.get(Profile, 1)
        assert profile is not None
        profile.about = "телефон 89123456789"
        await session.commit()

    in_session(add_phone)
    publish(admin)
    assert "Не опубликовано" in admin.get("/admin/publication").text
    assert versions_count(in_session) == 0


def test_history_and_rollback(
    admin: TestClient, in_session: InSession, profile: None
) -> None:
    publish(admin, "без места работы")
    create_job(admin)
    publish(admin, "с местом работы")
    current = published(in_session)
    assert current is not None
    assert current["version"] == 2
    assert len(current["content"]["jobs"]) == 1

    async def first_id(session: AsyncSession) -> int:
        version_id = await session.scalar(
            select(ContentVersion.id).where(ContentVersion.number == 1)
        )
        assert version_id is not None
        return version_id

    version_id = in_session(first_id)
    page = admin.get("/admin/publication").text
    assert "без места работы" in page
    assert f"/admin/publication/rollback/{version_id}" in page

    details = admin.get(f"/admin/publication/versions/{version_id}")
    assert details.status_code == 200
    assert "ООО «Пример»" not in details.text

    response = admin.post(f"/admin/publication/rollback/{version_id}")
    assert response.status_code == 303
    current = published(in_session)
    assert current is not None
    assert current["version"] == 1
    assert current["content"]["jobs"] == []
    assert "На сайте снова Версия 1" in admin.get("/admin/publication").text
    assert len(jobs(in_session)) == 1


def test_rollback_unknown_version(admin: TestClient, profile: None) -> None:
    response = admin.post("/admin/publication/rollback/999")
    assert response.status_code == 303
    assert "Версия 999 не найдена" in admin.get("/admin/publication").text


def test_unknown_version_page(admin: TestClient) -> None:
    response = admin.get("/admin/publication/versions/999")
    assert response.status_code == 303


def test_publication_requires_login(client: TestClient) -> None:
    assert client.post("/admin/publication/publish").status_code == 302
    assert client.post("/admin/publication/rollback/1").status_code == 302

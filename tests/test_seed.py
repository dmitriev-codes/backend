import re
from datetime import UTC, datetime

import pytest
from redis.asyncio import Redis
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.content import find_phones, publish
from app.models import BoardScreen, ContentVersion, Job, Profile
from app.seed import SEED_FILE, load, read_seed
from app.seed.__main__ import main
from app.settings import get_settings

DIGITS = re.compile(r"\d")


def test_seed_file_has_no_phones() -> None:
    raw = SEED_FILE.read_text(encoding="utf-8")
    assert find_phones(raw) == []
    assert "+7" not in raw
    digits_only = DIGITS.findall(raw)
    assert "".join(digits_only).find("9178911202") == -1
    assert "".join(digits_only).find("9673791337") == -1


def test_seed_file_has_no_personal_data() -> None:
    raw = SEED_FILE.read_text(encoding="utf-8").lower()
    for word in ("рождения", "родился", "мужчина", "гражданство", "телефон"):
        assert word not in raw


def test_board_lines_are_resume_items() -> None:
    data = read_seed()
    items_by_job = {job["short_name"]: job["items"] for job in data["jobs"]}
    for line in data["board"]:
        assert any(line["text"] in item for item in items_by_job[line["job"]]), line
    home = [line for line in data["board"] if line["screen"] == BoardScreen.home]
    assert home
    assert not any(
        "Менял схему на живой базе" in line["text"] for line in data["board"]
    )


def test_seed_shape() -> None:
    data = read_seed()
    assert [contact["kind"] for contact in data["contacts"]] == ["telegram", "email"]
    assert data["contacts"][0]["label"] == "предпочитаемый способ связи"
    assert all(len(job["short_name"]) <= 12 for job in data["jobs"])
    assert data["profile"]["resume_updated_at"].startswith("2026-12-22T21:20")


@pytest.mark.integration
async def test_load_publishes_first_version(
    session: AsyncSession, redis: Redis
) -> None:
    version = await load(session, redis)
    assert version is not None
    assert version.number == 1
    assert version.author == "seed"
    profile = await session.get(Profile, 1)
    assert profile is not None
    assert profile.position == "Python-разработчик"
    jobs = (await session.scalars(select(Job).order_by(Job.order))).all()
    assert [job.short_name for job in jobs] == [
        "ООО «СКОП»",
        "QIWI Ltd",
        "КФУ",
        "Mega Motors",
    ]
    assert version.payload["board"]
    assert find_phones(str(version.payload)) == []


@pytest.mark.integration
async def test_load_is_noop_after_edits(session: AsyncSession, redis: Redis) -> None:
    await load(session, redis)
    profile = await session.get(Profile, 1)
    assert profile is not None
    profile.position = "Изменено в админке"
    await session.commit()
    await publish(session, redis, comment="правка")

    assert await load(session, redis) is None
    await session.refresh(profile)
    assert profile.position == "Изменено в админке"
    assert await session.scalar(select(func.count(ContentVersion.id))) == 2


@pytest.mark.integration
async def test_load_does_not_publish_existing_draft(
    session: AsyncSession, redis: Redis
) -> None:
    session.add(
        Profile(
            name="Черновик",
            position="",
            nickname="",
            resume_updated_at=datetime(2026, 12, 22, tzinfo=UTC),
        )
    )
    await session.commit()
    assert await load(session, redis) is None
    assert await session.scalar(select(func.count(ContentVersion.id))) == 0
    assert await session.scalar(select(func.count(Job.id))) == 0


@pytest.mark.integration
async def test_main(
    session: AsyncSession, redis: Redis, capsys: pytest.CaptureFixture[str]
) -> None:
    get_settings.cache_clear()
    await main()
    assert "опубликована версия 1" in capsys.readouterr().out
    await main()
    assert "ничего не изменено" in capsys.readouterr().out

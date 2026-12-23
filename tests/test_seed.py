import re
from datetime import UTC, datetime
from typing import Any

import pytest
from redis.asyncio import Redis
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.content import find_phones, publish
from app.content.i18n import Lang, localize
from app.models import (
    Base,
    BoardScreen,
    ContentVersion,
    Job,
    JobItem,
    Link,
    Profile,
    SeedPatch,
)
from app.seed import (
    PATCHES,
    SEED_EN_FILE,
    SEED_FILE,
    TRANSLATED,
    WORDING,
    load,
    read_seed,
)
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


def _strings(value: object) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for item in value.values() for s in _strings(item)]
    if isinstance(value, list):
        return [s for item in value for s in _strings(item)]
    return []


def test_translation_has_no_phones() -> None:
    raw = SEED_EN_FILE.read_text(encoding="utf-8")
    assert find_phones(raw) == []
    assert "+7" not in raw


def test_translation_matches_resume() -> None:
    """Перевод повторяет структуру резюме; непереводимые поля совпадают."""
    ru, en = read_seed(), read_seed(SEED_EN_FILE)
    translated = {"source", "profile.name", "profile.position", "profile.location"}
    translated |= {"profile.about", "jobs.items"}
    translated |= {f"jobs.{field}" for field in ("company", "short_name", "position")}
    translated |= {
        f"jobs.{field}"
        for field in ("city", "industry", "project", "extra_projects", "technologies")
    }
    for section, (_, _, fields) in TRANSLATED.items():
        translated |= {f"{section}.{field}" for field in fields}

    def compare(a: object, b: object, path: str) -> None:
        if path in translated:
            assert type(a) is type(b), path
            if isinstance(a, list) and isinstance(b, list):
                assert len(a) == len(b), path
            return
        if isinstance(a, dict) and isinstance(b, dict):
            assert a.keys() == b.keys(), path
            for key in a:
                compare(a[key], b[key], f"{path}.{key}" if path else key)
        elif isinstance(a, list) and isinstance(b, list):
            assert len(a) == len(b), path
            for x, y in zip(a, b, strict=True):
                compare(x, y, path)
        else:
            assert a == b, path

    translated.add("board.job")
    compare(ru, en, "")
    short_names = {
        a["short_name"]: b["short_name"]
        for a, b in zip(ru["jobs"], en["jobs"], strict=True)
    }
    assert [short_names[line["job"]] for line in ru["board"]] == [
        line["job"] for line in en["board"]
    ]
    assert all(len(job["short_name"]) <= 12 for job in en["jobs"])


async def _clear_translations(session: AsyncSession) -> None:
    for table in Base.metadata.sorted_tables:
        columns = {c.name: None for c in table.columns if c.name.endswith("_en")}
        if columns:
            await session.execute(update(table).values(**columns))


@pytest.mark.integration
async def test_load_fills_translation_on_existing_data(
    session: AsyncSession, redis: Redis
) -> None:
    await load(session, redis)
    await _clear_translations(session)
    await session.commit()
    await publish(session, redis, comment="без перевода")

    version = await load(session, redis)
    assert version is not None
    assert version.number == 3
    assert version.payload["profile"]["position_en"] == "Python Developer"
    assert version.payload["jobs"][0]["items_en"][0]
    assert await load(session, redis) is None


@pytest.mark.integration
async def test_load_keeps_admin_edits_and_unpublished_draft(
    session: AsyncSession, redis: Redis
) -> None:
    await load(session, redis)
    await _clear_translations(session)
    profile = await session.get(Profile, 1)
    assert profile is not None
    profile.position = "Изменено в админке"
    await session.commit()

    assert await load(session, redis) is None
    await session.refresh(profile)
    assert profile.position_en is None
    assert profile.name_en == "Danil Dmitriev"
    assert await session.scalar(select(func.count(ContentVersion.id))) == 1


def test_translation_has_no_transliteration() -> None:
    raw = SEED_EN_FILE.read_text(encoding="utf-8")
    assert "Gosklyuch" not in raw


@pytest.mark.integration
async def test_load_marks_patches_on_empty_database(
    session: AsyncSession, redis: Redis
) -> None:
    await load(session, redis)
    assert set(await session.scalars(select(SeedPatch.id))) == set(PATCHES)


async def _old_goskey(session: AsyncSession) -> None:
    await session.execute(
        update(JobItem)
        .where(JobItem.text_en.contains("Goskey"))
        .values(text_en=func.replace(JobItem.text_en, "Goskey", "Gosklyuch"))
    )
    await session.execute(delete(SeedPatch))
    await session.commit()


@pytest.mark.integration
async def test_load_patches_published_data(session: AsyncSession, redis: Redis) -> None:
    await load(session, redis)
    await _old_goskey(session)
    await publish(session, redis, comment="старый перевод")

    version = await load(session, redis)
    assert version is not None
    assert version.number == 3
    assert "Gosklyuch" not in str(version.payload)
    assert "Goskey" in str(version.payload)
    assert await load(session, redis) is None


@pytest.mark.integration
async def test_load_keeps_patch_in_draft_with_admin_edits(
    session: AsyncSession, redis: Redis
) -> None:
    await load(session, redis)
    await _old_goskey(session)
    await publish(session, redis, comment="старый перевод")
    profile = await session.get(Profile, 1)
    assert profile is not None
    profile.position = "Изменено в админке"
    await session.commit()

    assert await load(session, redis) is None
    texts = list(await session.scalars(select(JobItem.text_en)))
    assert not any("Gosklyuch" in (text or "") for text in texts)
    assert await session.scalar(select(func.count(ContentVersion.id))) == 2


LINKS = [
    ("GitHub", "https://github.com/senss1337"),
    ("GitLab", "https://gitlab.com/senss"),
    ("LinkedIn", "https://www.linkedin.com/in/danil-dmitriev-dev/"),
    ("Telegram", "https://t.me/dmitriev_work"),
]


def _links(content: dict[str, Any], lang: Lang) -> list[tuple[str, str]]:
    links = localize({"content": content}, lang)["content"]["links"]
    return [(link["title"], link["url"]) for link in links]


def test_seed_links_are_same_in_both_languages() -> None:
    for path in (SEED_FILE, SEED_EN_FILE):
        links = sorted(read_seed(path)["links"], key=lambda link: link["order"])
        assert [(link["title"], link["url"]) for link in links] == LINKS


async def _before_links(session: AsyncSession) -> None:
    await session.execute(delete(Link).where(Link.url != LINKS[3][1]))
    await session.execute(update(Link).values(order=1))
    await session.execute(delete(SeedPatch).where(SeedPatch.id == "2026-12-24-links"))
    await session.commit()


@pytest.mark.integration
async def test_load_publishes_links_once(session: AsyncSession, redis: Redis) -> None:
    first = await load(session, redis)
    assert first is not None
    assert _links(first.payload, "ru") == LINKS
    assert _links(first.payload, "en") == LINKS
    await _before_links(session)
    old = await publish(session, redis, comment="без ссылок")
    assert _links(old.payload, "en") == [LINKS[3]]

    version = await load(session, redis)
    assert version is not None
    assert version.number == 3
    assert _links(version.payload, "ru") == LINKS
    assert _links(version.payload, "en") == LINKS
    assert await load(session, redis) is None
    assert await session.scalar(select(func.count(Link.id))) == 4


@pytest.mark.integration
async def test_load_does_not_restore_deleted_link(
    session: AsyncSession, redis: Redis
) -> None:
    await load(session, redis)
    await _before_links(session)
    await publish(session, redis, comment="без ссылок")
    await load(session, redis)
    await session.execute(delete(Link).where(Link.title == "LinkedIn"))
    await session.commit()
    version = await publish(session, redis, comment="удалил в админке")

    assert await load(session, redis) is None
    assert _links(version.payload, "en") == [LINKS[0], LINKS[1], LINKS[3]]
    assert await session.scalar(select(func.count(Link.id))) == 3


@pytest.mark.integration
async def test_load_keeps_links_in_draft_with_admin_edits(
    session: AsyncSession, redis: Redis
) -> None:
    await load(session, redis)
    await _before_links(session)
    await publish(session, redis, comment="без ссылок")
    profile = await session.get(Profile, 1)
    assert profile is not None
    profile.position = "Изменено в админке"
    await session.commit()

    assert await load(session, redis) is None
    assert await session.scalar(select(func.count(Link.id))) == 4
    assert await session.scalar(select(func.count(ContentVersion.id))) == 2


def test_translation_has_no_price_fixing() -> None:
    raw = SEED_EN_FILE.read_text(encoding="utf-8")
    for old, new in WORDING:
        assert old not in raw
        assert new in raw


@pytest.mark.integration
async def test_load_fixes_wording_once(session: AsyncSession, redis: Redis) -> None:
    await load(session, redis)
    for old, new in WORDING:
        for model, column in ((Job, Job.project_en), (JobItem, JobItem.text_en)):
            await session.execute(
                update(model)
                .where(column.contains(new))
                .values({column: func.replace(column, new, old)})
            )
    await session.execute(delete(SeedPatch).where(SeedPatch.id == "2026-12-24-wording"))
    await session.commit()
    old_version = await publish(session, redis, comment="старый перевод")
    assert "price fixing" in str(old_version.payload)

    version = await load(session, redis)
    assert version is not None
    assert version.number == 3
    payload = str(version.payload)
    assert "price fixing" not in payload
    assert "price-fixing" not in payload
    assert all(new in payload for _, new in WORDING)
    assert await load(session, redis) is None

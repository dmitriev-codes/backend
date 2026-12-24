import io
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from typing import Any

import pytest
from pypdf import PdfReader
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.content import find_phones, load_published
from app.content.i18n import localize
from app.resume import pdf
from app.seed import load

SITE = "http://localhost:8080"


def pdf_text(data: bytes) -> str:
    reader = PdfReader(io.BytesIO(data))
    return "\n".join(page.extract_text() or "" for page in reader.pages)


def test_total_months_merges_overlaps() -> None:
    jobs: list[dict[str, Any]] = [
        {"start_date": "2024-09-01", "end_date": "2026-03-01"},
        {"start_date": "2026-01-01", "end_date": None},
        {"start_date": "2023-05-01", "end_date": "2024-09-01"},
    ]
    assert pdf.total_months(jobs, date(2026, 12, 22)) == 44


@pytest.mark.parametrize(
    ("months", "lang", "expected"),
    [
        (64, "ru", "5 лет 4 месяца"),
        (13, "ru", "1 год 1 месяц"),
        (24, "ru", "2 года"),
        (5, "ru", "5 месяцев"),
        (0, "ru", "0 месяцев"),
        (64, "en", "5 years 4 months"),
        (13, "en", "1 year 1 month"),
        (0, "en", "0 months"),
    ],
)
def test_format_duration(months: int, lang: Any, expected: str) -> None:
    assert pdf.format_duration(months, lang) == expected


def test_dates() -> None:
    assert pdf.format_period("2026-01-01", None, "н. в.") == "01.2026 - н. в."
    assert pdf.format_period("2024-09-01", "2026-03-01", "x") == "09.2024 - 03.2026"
    assert pdf.format_long_date("2026-12-22T21:20:00+03:00", "ru") == "22 декабря 2026"
    assert pdf.format_long_date("2026-12-22", "en") == "22 December 2026"


def test_parse_about() -> None:
    about = "Первый абзац.\n\nЧто делаю:\n- раз\n- два\n\n- без заголовка"
    assert pdf.parse_about(about) == [
        ("Первый абзац.", []),
        ("Что делаю", ["раз", "два"]),
        (None, ["без заголовка"]),
    ]


@pytest.mark.integration
async def test_render_seed_resume(session: AsyncSession, redis: Redis) -> None:
    await load(session, redis)
    published = await load_published(session)
    assert published is not None

    ru = localize(published, "ru")["content"]
    data = pdf.render(ru, "ru", SITE)
    assert data.startswith(b"%PDF")
    reader = PdfReader(io.BytesIO(data))
    width, height = reader.pages[0].mediabox.width, reader.pages[0].mediabox.height
    assert (round(float(width)), round(float(height))) == (595, 842)
    text = pdf_text(data)
    assert find_phones(text) == []
    assert text.index("@dmitriev_work") < text.index("work.danil.dmitriev@gmail.com")
    assert SITE in text
    for job in ru["jobs"]:
        assert job["company"] in text
    assert "Обо мне" in text

    en = localize(published, "en")["content"]
    text_en = pdf_text(pdf.render(en, "en", SITE))
    assert find_phones(text_en) == []
    assert "About me" in text_en
    assert "Python Developer" in text_en
    assert re.search("[А-Яа-яЁё]", text_en) is None


def test_render_minimal_content() -> None:
    content = {
        "profile": {
            "name": "Имя <b>",
            "position": "Роль",
            "nickname": "nick",
            "location": "Город",
            "about": "",
            "resume_updated_at": "2026-12-22T00:00:00+03:00",
        },
        "contacts": [],
        "links": [],
        "jobs": [],
        "skills": [{"name": "Python", "level": None}],
        "education": [],
        "languages": [],
        "achievements": [],
    }
    text = pdf_text(pdf.render(content, "ru", SITE))
    assert "Имя <b>" in text
    assert "Python" in text


def test_render_in_parallel_threads() -> None:
    def content(about: str) -> dict[str, Any]:
        return {
            "profile": {
                "name": "Имя",
                "position": "Роль",
                "nickname": "nick",
                "location": "Город",
                "about": about,
                "resume_updated_at": "2026-12-22T00:00:00+03:00",
            },
            "contacts": [],
            "links": [],
            "jobs": [],
            "skills": [{"name": "Python", "level": None}],
            "education": [],
            "languages": [],
            "achievements": [],
        }

    abouts = [
        "Съешь же ещё этих мягких французских булок " * 20,
        "Quick brown fox jumps " * 20,
    ]
    interval = sys.getswitchinterval()
    sys.setswitchinterval(1e-6)
    try:
        with ThreadPoolExecutor(max_workers=8) as executor:
            results = list(
                executor.map(
                    lambda i: pdf.render(content(abouts[i % 2]), "ru", SITE), range(32)
                )
            )
    finally:
        sys.setswitchinterval(interval)
    for i, data in enumerate(results):
        assert abouts[i % 2].split()[0] in pdf_text(data)

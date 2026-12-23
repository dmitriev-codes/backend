from datetime import date
from typing import Any

import pytest

from app.content.i18n import Lang
from app.resume.text import (
    LABELS,
    WIDTH,
    format_duration,
    format_long_date,
    format_period,
    period_months,
    render,
    row,
    total_months,
    wrap,
)

TODAY = date(2026, 12, 23)


@pytest.mark.parametrize(
    "months,lang,short,expected",
    [
        (64, "ru", False, "5 лет 4 месяца"),
        (13, "ru", False, "1 год 1 месяц"),
        (24, "ru", False, "2 года"),
        (0, "ru", False, "0 месяцев"),
        (11 * 12 + 5, "ru", False, "11 лет 5 месяцев"),
        (21 * 12 + 2, "ru", False, "21 год 2 месяца"),
        (19, "ru", True, "1 год 7 мес"),
        (64, "en", False, "5 years 4 months"),
        (13, "en", False, "1 year 1 month"),
        (12, "en", False, "1 year"),
        (19, "en", True, "1 yr 7 mo"),
        (3, "en", True, "3 mo"),
    ],
)
def test_duration(months: int, lang: Lang, short: bool, expected: str) -> None:
    assert format_duration(months, lang, short) == expected


def test_months() -> None:
    assert (
        period_months({"start_date": "2024-09-01", "end_date": "2026-03-01"}, TODAY)
        == 19
    )
    assert period_months({"start_date": "2026-01-01", "end_date": None}, TODAY) == 12
    assert (
        period_months({"start_date": "2026-05-01", "end_date": "2026-01-01"}, TODAY)
        == 0
    )
    jobs: list[dict[str, Any]] = [
        {"start_date": "2024-09-01", "end_date": "2026-03-01"},
        {"start_date": "2026-01-01", "end_date": None},
        {"start_date": "2023-05-01", "end_date": "2024-09-01"},
        {"start_date": "2025-01-01", "end_date": "2025-02-01"},
    ]
    assert total_months(jobs, TODAY) == 44


def test_dates() -> None:
    assert format_long_date("2026-12-22T21:20:00+03:00", "ru") == "22 декабря 2026"
    assert format_long_date("2026-01-05", "en") == "5 January 2026"
    assert format_period(
        {"start_date": "2024-09-01", "end_date": "2026-03-01"}, "x"
    ) == ("09.2024 - 03.2026")
    assert format_period({"start_date": "2026-01-01", "end_date": None}, "н. в.") == (
        "01.2026 - н. в."
    )


def test_wrap_keeps_lines_and_bullets() -> None:
    text = "Первая строка\n\n- " + "слово " * 20 + "\n• короткий пункт"
    lines = wrap(text, "  ")
    assert lines[0] == "  Первая строка"
    assert lines[1] == ""
    assert lines[2].startswith("  - слово")
    assert lines[3].startswith("    слово")
    assert lines[-1] == "  • короткий пункт"
    assert all(len(line) <= WIDTH for line in lines)


def test_wrap_does_not_break_urls() -> None:
    url = "https://example.org/" + "a" * 80
    assert wrap(f"см. {url}") == ["см.", url]


def test_row() -> None:
    assert row("Python", "Advanced") == ["Python" + " " * (WIDTH - 14) + "Advanced"]
    long = row("Подпись " * 5, "значение " * 5, "  ")
    assert long[0].startswith("  Подпись")
    assert all(line.endswith("значение") for line in long[1:])
    assert all(len(line) <= WIDTH for line in long)


def minimal(lang: Lang) -> dict[str, Any]:
    return {
        "version": 7,
        "published_at": "2026-12-23T10:00:00+00:00",
        "lang": lang,
        "resume": {
            "profile": {
                "name": "Имя",
                "position": "Должность",
                "nickname": "nick",
                "location": None,
                "about": "",
                "resume_updated_at": "2026-12-22T21:20:00+03:00",
            },
            "contacts": [
                {"kind": "other", "value": "value", "url": None, "label": None}
            ],
            "links": [],
            "jobs": [
                {
                    "company": "Компания",
                    "position": "Разработчик",
                    "start_date": "2025-01-01",
                    "end_date": None,
                    "city": None,
                    "website": None,
                    "industry": None,
                    "project": None,
                    "items": [],
                    "extra_projects": "Бот",
                    "technologies": None,
                }
            ],
            "skills": [],
            "education": [],
            "languages": [],
            "achievements": [],
        },
    }


def test_render_minimal_skips_empty_sections() -> None:
    text = render(
        minimal("ru"), "https://site.test/", "https://site.test/resume.json", TODAY
    )
    labels = LABELS["ru"]
    for key in ("links", "about", "skills", "education", "languages", "achievements"):
        assert labels[key].upper() not in text
    assert labels["project"].upper() not in [line.strip() for line in text.splitlines()]
    assert "ДРУГИЕ ПРОЕКТЫ" in text
    assert "other" in text
    assert "Версия 7" in text
    assert "2 года" in text
    assert "01.2025 - н. в." in text
    assert "мест работы: 1" in text
    assert "-" * WIDTH + "\n" + "=" * WIDTH not in text
    assert text.startswith("=" * WIDTH + "\n")


def test_labels_have_same_keys() -> None:
    assert LABELS["ru"].keys() == LABELS["en"].keys()
    assert all(value.isascii() for value in LABELS["en"].values())


def test_render_english_labels() -> None:
    text = render(
        minimal("en"), "https://site.test/", "https://site.test/resume.json", TODAY
    )
    assert "RECEIPT" in text
    assert "OTHER PROJECTS" in text
    assert "01.2025 - present" in text
    assert "Version 7" in text
    assert "published 23 December 2026" in text

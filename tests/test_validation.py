from datetime import date

import pytest

from app.content import (
    ContentValidationError,
    find_phones,
    validate_instance,
    validate_record,
    validate_snapshot,
)
from app.content.validation import validate_dates, validate_short_name
from app.models import Job, Skill


@pytest.mark.parametrize(
    "text",
    [
        "+7 917 891-12-02",
        "звоните 8 (967) 379-13-37 вечером",
        "+79178911202",
        "8-917-891-12-02",
        "+7.917.891.12.02",
    ],
)
def test_finds_phones(text: str) -> None:
    assert find_phones(text)
    with pytest.raises(ContentValidationError):
        validate_snapshot({"profile": {"about": text}})


@pytest.mark.parametrize(
    "text",
    [
        "около 5000-10000 пользователей",
        "2 млн лицевых счетов, 108 городов, 78 регионов",
        "платежи фискализируются по 54-ФЗ",
        "01.2026 - 03.2026",
        "2024-09-01",
        "Python 3.13, Django 4/5",
        "250 эндпоинтов и 950 тестов",
    ],
)
def test_ignores_other_numbers(text: str) -> None:
    assert find_phones(text) == []


def test_short_name() -> None:
    validate_short_name("Mega Motors")
    validate_short_name("123456789012")
    with pytest.raises(ContentValidationError) as error:
        validate_short_name("1234567890123")
    assert error.value.field == "short_name"
    with pytest.raises(ContentValidationError):
        validate_short_name("  ")


def test_dates() -> None:
    validate_dates(date(2024, 9, 1), None)
    validate_dates(date(2024, 9, 1), date(2024, 9, 1))
    validate_dates(None, date(2024, 9, 1))
    with pytest.raises(ContentValidationError) as error:
        validate_dates(date(2024, 9, 1), date(2024, 8, 1))
    assert error.value.field == "end_date"


def test_validate_record() -> None:
    assert validate_record(Skill, {"name": "Python", "order": 1}) == {}
    assert validate_record(Skill, {"name": "+7 917 891-12-02"}) == {
        "name": "В тексте не должно быть телефонов"
    }
    errors = validate_record(
        Job,
        {
            "company": "QIWI Ltd",
            "short_name": "Очень длинное название",
            "start_date": date(2026, 3, 1),
            "end_date": date(2024, 9, 1),
            "project": "тел. +7 917 891-12-02",
        },
    )
    assert set(errors) == {"short_name", "end_date", "project"}


def test_validate_instance() -> None:
    validate_instance(Skill(name="Python", level=""))
    with pytest.raises(ContentValidationError) as error:
        validate_instance(
            Job(
                company="QIWI Ltd",
                short_name="QIWI Ltd",
                position="",
                start_date=date(2026, 3, 1),
                end_date=date(2024, 9, 1),
            )
        )
    assert error.value.field == "end_date"


def test_validate_snapshot_jobs() -> None:
    job = {"short_name": "QIWI Ltd", "start_date": "2024-09-01", "end_date": None}
    validate_snapshot({"jobs": [job], "items": ["a", {"b": 1}]})
    with pytest.raises(ContentValidationError) as error:
        validate_snapshot({"jobs": [{**job, "end_date": "2024-01-01"}]})
    assert error.value.field == "jobs[0].end_date"
    with pytest.raises(ContentValidationError) as error:
        validate_snapshot({"jobs": [{**job, "short_name": "x" * 13}]})
    assert error.value.field == "jobs[0].short_name"
    with pytest.raises(ContentValidationError) as error:
        validate_snapshot({"a": [{"b": "+7 917 891-12-02"}]})
    assert error.value.field == "a[0].b"


def test_english_short_name() -> None:
    job = {"short_name": "Пример", "start_date": date(2024, 1, 1)}
    assert validate_record(Job, {**job, "short_name_en": None}) == {}
    assert validate_record(Job, {**job, "short_name_en": ""}) == {}
    assert "short_name_en" in validate_record(Job, {**job, "short_name_en": "x" * 13})
    snapshot = {
        "jobs": [
            {
                "short_name": "Пример",
                "short_name_en": "x" * 13,
                "start_date": "2024-01-01",
                "end_date": None,
            }
        ]
    }
    with pytest.raises(ContentValidationError) as error:
        validate_snapshot(snapshot)
    assert error.value.field == "jobs[0].short_name_en"

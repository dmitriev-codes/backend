import pytest

from app.content.i18n import Lang, localize, parse_accept_language

CONTENT = {
    "schema": 2,
    "profile": {"name": "Данил", "name_en": "Danil", "about": "Текст", "about_en": ""},
    "jobs": [
        {
            "short_name": "КФУ",
            "short_name_en": None,
            "website": "https://kpfu.ru",
            "items": ["Первый", "Второй", "Третий"],
            "items_en": ["First", None],
        }
    ],
}
PUBLISHED = {"version": 3, "published_at": "2026-12-23T00:00:00+00:00"}


def test_russian_drops_translations() -> None:
    result = localize({**PUBLISHED, "content": CONTENT}, "ru")
    assert result["lang"] == "ru"
    assert result["version"] == 3
    assert result["content"] == {
        "schema": 2,
        "profile": {"name": "Данил", "about": "Текст"},
        "jobs": [
            {
                "short_name": "КФУ",
                "website": "https://kpfu.ru",
                "items": ["Первый", "Второй", "Третий"],
            }
        ],
    }


def test_english_falls_back_to_russian() -> None:
    result = localize({**PUBLISHED, "content": CONTENT}, "en")
    assert result["lang"] == "en"
    assert result["content"]["profile"] == {"name": "Danil", "about": "Текст"}
    [job] = result["content"]["jobs"]
    assert job["short_name"] == "КФУ"
    assert job["items"] == ["First", "Второй", "Третий"]


def test_old_schema_is_russian() -> None:
    content = {"schema": 1, "profile": {"name": "Данил"}}
    result = localize({**PUBLISHED, "content": content}, "en")
    assert result["lang"] == "ru"
    assert result["content"] == content


@pytest.mark.parametrize(
    "header,expected",
    [
        (None, "ru"),
        ("", "ru"),
        ("en-US,en;q=0.9", "en"),
        ("ru-RU,ru;q=0.9,en;q=0.8", "ru"),
        ("de-DE,en;q=0.5,ru;q=0.4", "en"),
        ("en;q=0.3,ru;q=0.7", "ru"),
        ("en;q=0, fr", "ru"),
        ("en;q=abc", "ru"),
        ("*", "ru"),
    ],
)
def test_accept_language(header: str | None, expected: Lang) -> None:
    assert parse_accept_language(header) == expected

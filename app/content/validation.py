import re
from collections.abc import Iterator, Mapping
from datetime import date
from typing import Any

from app.models import SHORT_NAME_MAX_LENGTH, Base, Job

# Десять и больше цифр, между которыми не больше двух пробелов, дефисов,
# точек или скобок: так пишут телефоны в любом формате.
PHONE_PATTERN = re.compile(r"(?<![\d.\-])\+?\d(?:[\s\-().]{0,2}\d){9,}")


PHONE_MESSAGE = "В тексте не должно быть телефонов"


class ContentValidationError(ValueError):
    def __init__(self, field: str, message: str) -> None:
        super().__init__(message)
        self.field = field
        self.message = message


def find_phones(text: str) -> list[str]:
    return [match.group() for match in PHONE_PATTERN.finditer(text)]


def validate_no_phone(text: str | None, field: str = "text") -> None:
    if text and find_phones(text):
        raise ContentValidationError(field, PHONE_MESSAGE)


def validate_short_name(short_name: str, field: str = "short_name") -> None:
    if not short_name.strip():
        raise ContentValidationError(field, "Короткое название не может быть пустым")
    if len(short_name) > SHORT_NAME_MAX_LENGTH:
        raise ContentValidationError(
            field,
            f"Короткое название длиннее {SHORT_NAME_MAX_LENGTH} знаков",
        )


def validate_dates(
    start: date | None, end: date | None, field: str = "end_date"
) -> None:
    if start is not None and end is not None and end < start:
        raise ContentValidationError(field, "Дата окончания раньше даты начала")


def iter_strings(value: Any, path: str = "") -> Iterator[tuple[str, str]]:
    if isinstance(value, str):
        yield path, value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield from iter_strings(item, f"{path}.{key}" if path else str(key))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from iter_strings(item, f"{path}[{index}]")


def validate_record(model: type[Base], data: Mapping[str, Any]) -> dict[str, str]:
    """Проверить поля записи перед сохранением; вернуть {поле: сообщение}.

    Пустой словарь означает, что запись можно сохранять.
    """
    errors: dict[str, str] = {}
    for field, value in data.items():
        if isinstance(value, str) and find_phones(value):
            errors[field] = PHONE_MESSAGE
    if issubclass(model, Job):
        try:
            validate_short_name(data.get("short_name") or "")
        except ContentValidationError as error:
            errors.setdefault(error.field, error.message)
        if data.get("short_name_en"):
            try:
                validate_short_name(data["short_name_en"], "short_name_en")
            except ContentValidationError as error:
                errors.setdefault(error.field, error.message)
        try:
            validate_dates(data.get("start_date"), data.get("end_date"))
        except ContentValidationError as error:
            errors.setdefault(error.field, error.message)
    return errors


def validate_instance(instance: Base) -> None:
    """Проверить объект модели; бросает ContentValidationError."""
    data = {
        column.key: getattr(instance, column.key, None)
        for column in instance.__table__.columns
    }
    errors = validate_record(type(instance), data)
    if errors:
        field, message = next(iter(errors.items()))
        raise ContentValidationError(field, message)


def validate_snapshot(snapshot: dict[str, Any]) -> None:
    for path, text in iter_strings(snapshot):
        validate_no_phone(text, path)
    for index, job in enumerate(snapshot.get("jobs", [])):
        validate_short_name(job["short_name"], f"jobs[{index}].short_name")
        if job.get("short_name_en"):
            validate_short_name(job["short_name_en"], f"jobs[{index}].short_name_en")
        validate_dates(
            date.fromisoformat(job["start_date"]),
            date.fromisoformat(job["end_date"]) if job["end_date"] else None,
            f"jobs[{index}].end_date",
        )

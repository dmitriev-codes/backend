"""Резюме текстом в виде кассового чека для ``curl <адрес сайта>/resume``.

Чек шириной :data:`WIDTH` знаков. Подписи берутся из :data:`LABELS` на языке
ответа, содержимое — из опубликованной версии, уже свёрнутой на этот язык
(:func:`app.resume.source.load_resume`). Длинные адреса не переносятся,
поэтому строка с одним таким словом может быть длиннее чека.
"""

import textwrap
from datetime import date
from typing import Any

from app.content.i18n import Lang

WIDTH = 64

LABELS: dict[Lang, dict[str, str]] = {
    "ru": {
        "title": "Кассовый чек",
        "sale": "приход",
        "updated": "Резюме обновлено",
        "telegram": "Telegram",
        "email": "Почта",
        "links": "Ссылки",
        "about": "Обо мне",
        "experience": "Опыт работы",
        "now": "н. в.",
        "project": "Проект",
        "items": "Обязанности и достижения",
        "extra": "Другие проекты",
        "tech": "Технологии",
        "skills": "Навыки",
        "education": "Образование",
        "languages": "Языки",
        "achievements": "Достижения",
        "total": "Итог",
        "jobs": "мест работы",
        "version": "Версия",
        "published": "опубликована",
        "site": "Сайт",
        "json": "JSON",
    },
    "en": {
        "title": "Receipt",
        "sale": "sale",
        "updated": "Resume updated",
        "telegram": "Telegram",
        "email": "Email",
        "links": "Links",
        "about": "About me",
        "experience": "Work experience",
        "now": "present",
        "project": "Project",
        "items": "Responsibilities and achievements",
        "extra": "Other projects",
        "tech": "Technologies",
        "skills": "Skills",
        "education": "Education",
        "languages": "Languages",
        "achievements": "Achievements",
        "total": "Total",
        "jobs": "jobs",
        "version": "Version",
        "published": "published",
        "site": "Site",
        "json": "JSON",
    },
}

RU_MONTHS = (
    "января",
    "февраля",
    "марта",
    "апреля",
    "мая",
    "июня",
    "июля",
    "августа",
    "сентября",
    "октября",
    "ноября",
    "декабря",
)
EN_MONTHS = (
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)

INDENT = "   "


def _month_index(iso: str) -> int:
    year, month = iso.split("-")[:2]
    return int(year) * 12 + int(month) - 1


def _end_index(end: str | None, today: date) -> int:
    return _month_index(end) if end else today.year * 12 + today.month - 1


def period_months(job: dict[str, Any], today: date) -> int:
    """Стаж одного места в месяцах, оба крайних месяца включены (как на экране)."""
    end = _end_index(job.get("end_date"), today)
    return max(0, end - _month_index(job["start_date"]) + 1)


def total_months(jobs: list[dict[str, Any]], today: date) -> int:
    """Общий стаж: пересекающиеся периоды считаются один раз."""
    ranges = sorted(
        (_month_index(job["start_date"]), _end_index(job.get("end_date"), today))
        for job in jobs
    )
    total = 0
    covered = -1
    for start, end in ranges:
        start = max(start, covered + 1)
        if end >= start:
            total += end - start + 1
            covered = end
    return total


def _ru_plural(value: int, one: str, few: str, many: str) -> str:
    if value % 10 == 1 and value % 100 != 11:
        return one
    if 2 <= value % 10 <= 4 and not 12 <= value % 100 <= 14:
        return few
    return many


def format_duration(months: int, lang: Lang, short: bool = False) -> str:
    """«5 лет 4 месяца» / «5 years 4 months»; short — «1 год 7 мес» / «1 yr 7 mo»."""
    years, rest = divmod(months, 12)
    parts: list[str] = []
    if lang == "ru":
        if years:
            parts.append(f"{years} {_ru_plural(years, 'год', 'года', 'лет')}")
        if rest or not years:
            unit = "мес" if short else _ru_plural(rest, "месяц", "месяца", "месяцев")
            parts.append(f"{rest} {unit}")
    else:
        if years:
            unit = "yr" if short else ("year" if years == 1 else "years")
            parts.append(f"{years} {unit}")
        if rest or not years:
            unit = "mo" if short else ("month" if rest == 1 else "months")
            parts.append(f"{rest} {unit}")
    return " ".join(parts)


def format_long_date(iso: str, lang: Lang) -> str:
    """«22 декабря 2026» / «22 December 2026»."""
    year, month, day = (int(part) for part in iso[:10].split("-"))
    names = RU_MONTHS if lang == "ru" else EN_MONTHS
    return f"{day} {names[month - 1]} {year}"


def format_period(job: dict[str, Any], now_label: str) -> str:
    """«09.2024 - 03.2026» или «01.2026 - н. в.»."""

    def month(iso: str) -> str:
        year, number = iso.split("-")[:2]
        return f"{number}.{year}"

    end = job.get("end_date")
    return f"{month(job['start_date'])} - {month(end) if end else now_label}"


def wrap(text: str, indent: str = "") -> list[str]:
    """Перенести текст по ширине чека, сохраняя строки и абзацы исходного текста.

    Строки-пункты («- », «• ») переносятся с отступом под текст пункта.
    """
    lines: list[str] = []
    for line in text.splitlines():
        if not line.strip():
            lines.append("")
            continue
        bullet = next((mark for mark in ("- ", "• ") if line.startswith(mark)), "")
        lines.extend(
            textwrap.wrap(
                line,
                width=WIDTH,
                initial_indent=indent,
                subsequent_indent=indent + " " * len(bullet),
                break_long_words=False,
                break_on_hyphens=False,
            )
        )
    return lines


def row(left: str, right: str, indent: str = "") -> list[str]:
    """Строка чека: подпись слева, значение справа; не влезает — значение ниже."""
    left = indent + left
    if len(left) + 1 + len(right) <= WIDTH:
        return [left + " " * (WIDTH - len(left) - len(right)) + right]
    lines = wrap(left)
    for line in wrap(right):
        lines.append(line.rjust(WIDTH))
    return lines


def heading(text: str, indent: str = "") -> list[str]:
    return wrap(text.upper(), indent)


def render(
    published: dict[str, Any],
    site_url: str,
    api_url: str,
    today: date | None = None,
) -> str:
    """Чек из ``{version, published_at, lang, resume}`` (см. ``load_resume``)."""
    today = today or date.today()
    lang: Lang = published["lang"]
    label = LABELS[lang]
    resume = published["resume"]
    profile = resume["profile"]
    jobs = resume["jobs"]
    double = "=" * WIDTH
    single = "-" * WIDTH

    out: list[str] = [double, label["title"].upper().center(WIDTH).rstrip()]
    out.append(label["sale"].center(WIDTH).rstrip())
    out.append(double)
    out.append(profile["nickname"].center(WIDTH).rstrip())
    out += wrap(profile["name"])
    out += wrap(profile["position"])
    if profile.get("location"):
        out += wrap(profile["location"])
    out.append(single)
    out += row(label["updated"], format_long_date(profile["resume_updated_at"], lang))
    out.append(single)

    for contact in resume["contacts"]:
        out += row(label.get(contact["kind"], contact["kind"]), contact["value"])
        if contact.get("label"):
            out += wrap(contact["label"], INDENT)
    if resume["links"]:
        out.append(single)
        out += heading(label["links"])
        for link in resume["links"]:
            out += row(link["title"], link["url"])
    out.append(single)

    if profile.get("about"):
        out += heading(label["about"])
        out += wrap(profile["about"])
        out.append(single)

    out += row(
        label["experience"].upper(), format_duration(total_months(jobs, today), lang)
    )
    for number, job in enumerate(jobs, start=1):
        out.append("")
        out += wrap(f"{number}. {job['company']}")
        out += row(
            format_period(job, label["now"]),
            format_duration(period_months(job, today), lang, short=True),
            INDENT,
        )
        out += wrap(job["position"], INDENT)
        place = ", ".join(
            value for value in (job.get("city"), job.get("website")) if value
        )
        if place:
            out += wrap(place, INDENT)
        if job.get("industry"):
            out += wrap(job["industry"], INDENT)
        if job.get("project"):
            out += heading(label["project"], INDENT)
            out += wrap(job["project"], INDENT)
        if job["items"]:
            out += heading(label["items"], INDENT)
            for item in job["items"]:
                out += wrap(f"- {item}", INDENT)
        if job.get("extra_projects"):
            out += heading(label["extra"], INDENT)
            out += wrap(job["extra_projects"], INDENT)
        if job.get("technologies"):
            out += heading(label["tech"], INDENT)
            out += wrap(job["technologies"], INDENT)
    out.append(single)

    if resume["skills"]:
        out += heading(label["skills"])
        for skill in resume["skills"]:
            out += row(skill["name"], skill.get("level") or "")
        out.append(single)

    if resume["education"]:
        out += heading(label["education"])
        for item in resume["education"]:
            title = [item.get("level"), item.get("degree"), item.get("year")]
            out += wrap(", ".join(str(value) for value in title if value))
            where = [item.get("institution"), item.get("city")]
            out += wrap(", ".join(value for value in where if value), INDENT)
        out.append(single)

    if resume["languages"]:
        out += heading(label["languages"])
        for language in resume["languages"]:
            out += row(language["name"], language.get("level") or "")
        out.append(single)

    if resume["achievements"]:
        out += heading(label["achievements"])
        for achievement in resume["achievements"]:
            out += wrap(f"- {achievement['text']}")
        out.append(single)

    out[-1] = double
    out += row(label["total"].upper(), f"{label['jobs']}: {len(jobs)}")
    published_on = format_long_date(published["published_at"], lang)
    out += row(
        f"{label['version']} {published['version']}",
        f"{label['published']} {published_on}",
    )
    out += row(label["site"], site_url)
    out += row(label["json"], api_url)
    out.append(double)
    return "\n".join(line.rstrip() for line in out) + "\n"

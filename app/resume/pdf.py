"""PDF резюме: весь текст на листах A4 в виде кассового чека.

Чек — колонка бумаги по центру листа с зубцами отрыва сверху и снизу, текст
шрифтом чека (Handjet с нулём Kassa Zero, как на сайте), мелкие подписи и
ссылки — Golos Text. Порядок и подписи те же, что на экранах «Резюме» и
«Опыт»: шапка, контакты (Telegram первым, потом почта), стаж, образование,
языки, места работы, навыки, «Обо мне», достижения, ссылки.
"""

import io
import re
import threading
from collections.abc import Sequence
from datetime import date
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import (
    BaseDocTemplate,
    CondPageBreak,
    Flowable,
    Frame,
    KeepTogether,
    PageTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
)

from app.content.i18n import Lang

FONTS = Path(__file__).with_name("pdf_fonts")
RECEIPT = "Receipt"
RECEIPT_BOLD = "Receipt-Bold"
TEXT = "GolosText"
TEXT_BOLD = "GolosText-Bold"

PAPER = HexColor("#fcfcfa")
INK = HexColor("#000000")
EDGE = HexColor("#d6d6d2")

PAGE_WIDTH, PAGE_HEIGHT = A4
TAPE_WIDTH = 372.0
TAPE_PAD = 20.0
TAPE_LEFT = (PAGE_WIDTH - TAPE_WIDTH) / 2
TAPE_TOP = 28.0
TAPE_BOTTOM = 28.0
TOOTH_WIDTH = 9.0
TOOTH_HEIGHT = 6.0
CONTENT_WIDTH = TAPE_WIDTH - 2 * TAPE_PAD

LABELS: dict[Lang, dict[str, str]] = {
    "ru": {
        "title": "Резюме",
        "updated": "Обновлено",
        "telegram": "Telegram",
        "email": "Почта",
        "total": "Опыт работы",
        "education": "Образование",
        "languages": "Языки",
        "experience": "Опыт",
        "project": "Проект",
        "items": "Обязанности и достижения",
        "extra": "Другие проекты",
        "tech": "Технологии",
        "skills": "Навыки",
        "about": "Обо мне",
        "achievements": "Достижения",
        "links": "Ссылки",
        "now": "н. в.",
        "page": "Лист",
    },
    "en": {
        "title": "CV",
        "updated": "Updated",
        "telegram": "Telegram",
        "email": "Email",
        "total": "Work experience",
        "education": "Education",
        "languages": "Languages",
        "experience": "Experience",
        "project": "Project",
        "items": "Responsibilities and achievements",
        "extra": "Other projects",
        "tech": "Technologies",
        "skills": "Skills",
        "about": "About me",
        "achievements": "Achievements",
        "links": "Links",
        "now": "present",
        "page": "Page",
    },
}

RU_MONTHS = [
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
]
EN_MONTHS = [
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
]

ITEM = re.compile(r"^\s*-\s+")

_registered = False
# Подмножества шрифтов reportlab собирает в общих TTFont — сборки в потоках не параллелим.
_render_lock = threading.Lock()


def register_fonts() -> None:
    global _registered
    if _registered:
        return
    for name, file in (
        (RECEIPT, "receipt-500.ttf"),
        (RECEIPT_BOLD, "receipt-700.ttf"),
        (TEXT, "golos-text-400.ttf"),
        (TEXT_BOLD, "golos-text-600.ttf"),
    ):
        pdfmetrics.registerFont(TTFont(name, str(FONTS / file)))
    pdfmetrics.registerFontFamily(RECEIPT, normal=RECEIPT, bold=RECEIPT_BOLD)
    pdfmetrics.registerFontFamily(TEXT, normal=TEXT, bold=TEXT_BOLD)
    _registered = True


def _style(
    name: str, font: str, size: float, leading: float, **kw: Any
) -> ParagraphStyle:
    return ParagraphStyle(name, fontName=font, fontSize=size, leading=leading, **kw)


STYLES = {
    "nickname": _style("nickname", RECEIPT, 64, 56, alignment=1),
    "name": _style("name", RECEIPT_BOLD, 19, 22, alignment=1),
    "role": _style("role", RECEIPT, 14, 17, alignment=1, spaceAfter=2),
    "row": _style("row", RECEIPT, 12.5, 15),
    "row_right": _style("row_right", RECEIPT, 12.5, 15, alignment=2),
    "title": _style("title", RECEIPT_BOLD, 15, 18),
    "title_right": _style("title_right", RECEIPT_BOLD, 15, 18, alignment=2),
    "company": _style("company", RECEIPT_BOLD, 19, 21),
    "label": _style("label", RECEIPT_BOLD, 12.5, 15, spaceBefore=3),
    "text": _style("text", RECEIPT, 12.5, 14.5, spaceAfter=3),
    "item": _style("item", RECEIPT, 12.5, 14.5, leftIndent=16, firstLineIndent=-16),
    "small": _style("small", TEXT, 8, 11),
    "link": _style("link", TEXT, 8.5, 11.5),
    "link_right": _style("link_right", TEXT, 8.5, 11.5, alignment=2),
}


def labels(lang: Lang) -> dict[str, str]:
    return LABELS[lang]


def month_index(iso: str) -> int:
    year, month = iso.split("-")[:2]
    return int(year) * 12 + int(month) - 1


def format_month(iso: str) -> str:
    year, month = iso.split("-")[:2]
    return f"{month}.{year}"


def format_period(start: str, end: str | None, now_label: str) -> str:
    return f"{format_month(start)} - {format_month(end) if end else now_label}"


def total_months(jobs: Sequence[dict[str, Any]], today: date) -> int:
    """Общий стаж, пересечения периодов считаются один раз (как на экране)."""
    current = today.year * 12 + today.month - 1
    ranges = sorted(
        (
            month_index(job["start_date"]),
            month_index(job["end_date"]) if job["end_date"] else current,
        )
        for job in jobs
    )
    total = 0
    covered = -1
    for start, end in ranges:
        begin = max(start, covered + 1)
        if end >= begin:
            total += end - begin + 1
            covered = end
    return total


def _ru_plural(value: int, one: str, few: str, many: str) -> str:
    if value % 10 == 1 and value % 100 != 11:
        return one
    if 2 <= value % 10 <= 4 and not 12 <= value % 100 <= 14:
        return few
    return many


def format_duration(months: int, lang: Lang) -> str:
    years, rest = divmod(months, 12)
    parts: list[str] = []
    if lang == "ru":
        if years:
            parts.append(f"{years} {_ru_plural(years, 'год', 'года', 'лет')}")
        if rest or not years:
            parts.append(f"{rest} {_ru_plural(rest, 'месяц', 'месяца', 'месяцев')}")
    else:
        if years:
            parts.append(f"{years} {'year' if years == 1 else 'years'}")
        if rest or not years:
            parts.append(f"{rest} {'month' if rest == 1 else 'months'}")
    return " ".join(parts)


def format_long_date(iso: str, lang: Lang) -> str:
    year, month, day = (int(part) for part in iso[:10].split("-"))
    names = RU_MONTHS if lang == "ru" else EN_MONTHS
    return f"{day} {names[month - 1]} {year}"


def parse_about(about: str) -> list[tuple[str | None, list[str]]]:
    """Абзацы «Обо мне»: (текст, []) или (заголовок списка | None, пункты)."""
    blocks: list[tuple[str | None, list[str]]] = []
    for chunk in re.split(r"\n\s*\n", about):
        lines = [line for line in chunk.split("\n") if line.strip()]
        if not lines:
            continue
        items = [ITEM.sub("", line) for line in lines if ITEM.match(line)]
        if not items:
            blocks.append(("\n".join(lines), []))
            continue
        head = " ".join(line for line in lines if not ITEM.match(line)).strip()
        blocks.append((head.removesuffix(":") or None, items))
    return blocks


def _p(text: str, style: str) -> Paragraph:
    return Paragraph(escape(text).replace("\n", "<br/>"), STYLES[style])


def _link(text: str, url: str, style: str = "link") -> Paragraph:
    return Paragraph(
        f'<a href="{escape(url, {chr(34): "&quot;"})}">{escape(text)}</a>',
        STYLES[style],
    )


class Rule(Flowable):
    """Пунктирная линия на всю ширину чека."""

    def __init__(self, space: float = 7) -> None:
        super().__init__()
        self.space = space

    def wrap(
        self, available_width: float, available_height: float
    ) -> tuple[float, float]:
        self.width = available_width
        return available_width, 2 * self.space

    def draw(self) -> None:
        canvas = self.canv
        canvas.setStrokeColor(INK)
        canvas.setLineWidth(1)
        canvas.setDash(4, 3)
        canvas.line(0, self.space, self.width, self.space)
        canvas.setDash()


def _row(left: Any, right: Any = "", bold: bool = False) -> Table:
    left_style, right_style = ("title", "title_right") if bold else ("row", "row_right")
    cells = [
        left if isinstance(left, Flowable) else _p(str(left), left_style),
        right if isinstance(right, Flowable) else _p(str(right), right_style),
    ]
    right_width = CONTENT_WIDTH * 0.62 if isinstance(right, Flowable) or right else 0.0
    table = Table([cells], colWidths=[CONTENT_WIDTH - right_width, right_width])
    table.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "BOTTOM"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ("TOPPADDING", (0, 0), (-1, -1), 1),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 1),
            ]
        )
    )
    return table


def _contact(content: dict[str, Any], kind: str) -> dict[str, Any] | None:
    return next((c for c in content["contacts"] if c["kind"] == kind), None)


def story(content: dict[str, Any], lang: Lang) -> list[Flowable]:
    """Содержимое чека; ``content`` — уже локализованный снимок."""
    t = labels(lang)
    profile = content["profile"]
    updated = format_long_date(profile["resume_updated_at"], lang)
    flow: list[Flowable] = [
        _p(profile["nickname"], "nickname"),
        _p(profile["name"], "name"),
        _p(profile["position"], "role"),
        _p(profile["location"], "small"),
        Rule(),
        _row(t["title"], "PDF", bold=True),
        _row(t["updated"], updated),
        Rule(),
    ]

    telegram = _contact(content, "telegram")
    email = _contact(content, "email")
    if telegram:
        flow.append(
            _row(t["telegram"], _link(telegram["value"], telegram["url"], "link_right"))
        )
        if telegram.get("label"):
            flow.append(_p(telegram["label"], "small"))
    if email:
        flow.append(_row(t["email"], _link(email["value"], email["url"], "link_right")))
    flow.append(Rule())

    today = date.fromisoformat(profile["resume_updated_at"][:10])
    flow.append(
        _row(t["total"], format_duration(total_months(content["jobs"], today), lang))
    )
    for item in content["education"]:
        right = ", ".join(
            str(part) for part in (item["level"], item["degree"], item["year"]) if part
        )
        flow.append(_row(t["education"], right))
        flow.append(
            _p(
                ", ".join(part for part in (item["institution"], item["city"]) if part),
                "text",
            )
        )
    flow.append(Rule())
    if content["languages"]:
        for language in content["languages"]:
            flow.append(_row(language["name"], language["level"]))
        flow.append(Rule())

    flow.append(_row(t["experience"], str(len(content["jobs"])), bold=True))
    flow.append(Rule())
    for job in content["jobs"]:
        head: list[Flowable] = [
            _p(job["company"], "company"),
            _row(
                job["position"],
                format_period(job["start_date"], job["end_date"], t["now"]),
            ),
        ]
        place = ", ".join(part for part in (job["city"], job.get("website")) if part)
        if place:
            head.append(_p(place, "small"))
        if job.get("industry"):
            head.append(_p(job["industry"], "small"))
        flow.append(CondPageBreak(120))
        flow.append(KeepTogether(head))
        if job.get("project"):
            flow.append(_p(t["project"], "label"))
            flow.append(_p(job["project"], "text"))
        if job["items"]:
            flow.append(_row(t["items"], str(len(job["items"])), bold=False))
            for number, text in enumerate(job["items"], start=1):
                flow.append(_p(f"{number}.\u00a0{text}", "item"))
        if job.get("extra_projects"):
            flow.append(_p(t["extra"], "label"))
            flow.append(_p(job["extra_projects"], "text"))
        if job.get("technologies"):
            flow.append(_p(t["tech"], "label"))
            flow.append(_p(job["technologies"], "text"))
        flow.append(Rule())

    if content["skills"]:
        flow.append(CondPageBreak(80))
        flow.append(_row(t["skills"], str(len(content["skills"])), bold=True))
        groups: dict[str, list[str]] = {}
        for skill in content["skills"]:
            groups.setdefault(skill["level"] or "", []).append(skill["name"])
        for level, names in groups.items():
            if level:
                flow.append(_row(level))
            flow.append(_p(", ".join(names), "text"))
        flow.append(Rule())

    if profile.get("about"):
        flow.append(CondPageBreak(80))
        flow.append(_row(t["about"], bold=True))
        for head_text, items in parse_about(profile["about"]):
            if not items:
                flow.append(_p(head_text or "", "text"))
                continue
            if head_text:
                flow.append(_row(head_text, str(len(items))))
            for text in items:
                flow.append(_p(f"-\u00a0{text}", "item"))
            flow.append(Spacer(0, 3))
        flow.append(Rule())

    if content["achievements"]:
        flow.append(
            _row(t["achievements"], str(len(content["achievements"])), bold=True)
        )
        for item in content["achievements"]:
            flow.append(_p(item["text"], "text"))
        flow.append(Rule())

    if content["links"]:
        flow.append(_row(t["links"], bold=True))
        for link in content["links"]:
            flow.append(
                _row(link["title"], _link(link["url"], link["url"], "link_right"))
            )
        flow.append(Rule())
    return flow


def _teeth(canvas: Canvas, y: float, down: bool) -> None:
    """Зубцы отрыва по краю чека: ``down`` — зубцы смотрят вниз."""
    path = canvas.beginPath()
    x = TAPE_LEFT
    path.moveTo(x, y)
    sign = -1 if down else 1
    while x < TAPE_LEFT + TAPE_WIDTH - 0.1:
        path.lineTo(x + TOOTH_WIDTH / 2, y + sign * TOOTH_HEIGHT)
        x = min(x + TOOTH_WIDTH, TAPE_LEFT + TAPE_WIDTH)
        path.lineTo(x, y)
    path.close()
    canvas.drawPath(path, stroke=0, fill=1)


class ReceiptDocument(BaseDocTemplate):
    def __init__(
        self, buffer: io.BytesIO, *, lang: Lang, site_url: str, title: str
    ) -> None:
        super().__init__(
            buffer,
            pagesize=A4,
            title=title,
            author=title,
            lang=lang,
            leftMargin=0,
            rightMargin=0,
            topMargin=0,
            bottomMargin=0,
        )
        self.receipt_lang: Lang = lang
        self.site_url = site_url
        frame = Frame(
            TAPE_LEFT + TAPE_PAD,
            TAPE_BOTTOM + 30,
            CONTENT_WIDTH,
            PAGE_HEIGHT - TAPE_TOP - TAPE_BOTTOM - 54,
            leftPadding=0,
            rightPadding=0,
            topPadding=0,
            bottomPadding=0,
        )
        self.addPageTemplates([PageTemplate("tape", [frame], onPage=self.decorate)])

    def decorate(self, canvas: Canvas, document: BaseDocTemplate) -> None:
        top = PAGE_HEIGHT - TAPE_TOP
        canvas.saveState()
        canvas.setFillColor(EDGE)
        canvas.rect(TAPE_LEFT + 2, TAPE_BOTTOM - 2, TAPE_WIDTH, top - TAPE_BOTTOM, 0, 1)
        canvas.setFillColor(PAPER)
        canvas.rect(TAPE_LEFT, TAPE_BOTTOM, TAPE_WIDTH, top - TAPE_BOTTOM, 0, 1)
        canvas.setFillColor(HexColor("#ffffff"))
        _teeth(canvas, top + 0.01, down=True)
        _teeth(canvas, TAPE_BOTTOM - 0.01, down=False)
        canvas.setFillColor(INK)
        canvas.setFont(TEXT, 8)
        footer_y = TAPE_BOTTOM + 14
        canvas.drawString(TAPE_LEFT + TAPE_PAD, footer_y, self.site_url)
        canvas.linkURL(
            self.site_url,
            (
                TAPE_LEFT + TAPE_PAD,
                footer_y - 2,
                TAPE_LEFT + TAPE_WIDTH / 2,
                footer_y + 9,
            ),
        )
        canvas.drawRightString(
            TAPE_LEFT + TAPE_WIDTH - TAPE_PAD,
            footer_y,
            f"{labels(self.receipt_lang)['page']} {document.page}",
        )
        canvas.restoreState()


def render(content: dict[str, Any], lang: Lang, site_url: str) -> bytes:
    """PDF из локализованного снимка опубликованной версии."""
    buffer = io.BytesIO()
    title = f"{content['profile']['name']} — {labels(lang)['title']}"
    with _render_lock:
        register_fonts()
        document = ReceiptDocument(buffer, lang=lang, site_url=site_url, title=title)
        document.build(story(content, lang))
    return buffer.getvalue()

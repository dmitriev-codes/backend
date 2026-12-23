"""Выбор языка содержимого.

Снимок схемы 2 хранит рядом с каждым переводимым полем ``<поле>`` поле
``<поле>_en``. Для ответа API снимок сворачивается в прежнюю форму: остаются
только поля без суффикса, а для английского их значения берутся из ``_en``,
если перевод не пустой. Снимки схемы 1 переводов не содержат и всегда отдаются
на русском.
"""

from typing import Any, Literal

Lang = Literal["ru", "en"]
LANGS: tuple[Lang, ...] = ("ru", "en")
DEFAULT_LANG: Lang = "ru"
SUFFIX = "_en"


def has_translation(content: dict[str, Any]) -> bool:
    return int(content.get("schema", 1)) >= 2


def _pick(original: Any, translated: Any) -> Any:
    if isinstance(original, list) and isinstance(translated, list):
        return [
            item_en if item_en else item
            for item, item_en in zip(original, translated, strict=False)
        ] + original[len(translated) :]
    return translated if translated else original


def _localize(value: Any, lang: Lang) -> Any:
    if isinstance(value, list):
        return [_localize(item, lang) for item in value]
    if not isinstance(value, dict):
        return value
    result: dict[str, Any] = {}
    for key, item in value.items():
        if key.endswith(SUFFIX) and key[: -len(SUFFIX)] in value:
            continue
        translated = value.get(key + SUFFIX)
        if lang == "en" and translated is not None:
            item = _pick(item, translated)
        result[key] = _localize(item, lang)
    return result


def localize(published: dict[str, Any], lang: Lang) -> dict[str, Any]:
    """Опубликованная версия на нужном языке; ``lang`` — фактический язык данных."""
    content = published["content"]
    actual: Lang = lang if has_translation(content) else DEFAULT_LANG
    return {**published, "lang": actual, "content": _localize(content, actual)}


def parse_accept_language(header: str | None) -> Lang:
    """Язык из заголовка Accept-Language с учётом весов q; по умолчанию ru."""
    best: tuple[float, Lang] | None = None
    for part in (header or "").split(","):
        tag, _, params = part.strip().partition(";")
        primary = tag.strip().lower().split("-")[0]
        if primary not in LANGS:
            continue
        weight = 1.0
        for param in params.split(";"):
            name, _, number = param.strip().partition("=")
            if name == "q":
                try:
                    weight = float(number)
                except ValueError:
                    weight = 0.0
        if weight > 0 and (best is None or weight > best[0]):
            best = (weight, "en" if primary == "en" else "ru")
    return best[1] if best else DEFAULT_LANG

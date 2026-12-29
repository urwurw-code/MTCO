"""Tiny helper for bilingual GUI strings without a heavy framework."""

from __future__ import annotations

from mtco.core.i18n import get_language


def lt(ru: str, en: str) -> str:
    return en if get_language() == "en" else ru


def is_english() -> bool:
    return get_language() == "en"

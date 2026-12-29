"""Lightweight Russian/English translation helper.

The source language is Russian; English catalogs live in
``data/i18n/en.json``.  Missing keys fall back to the Russian source text so a
partially translated UI never shows raw identifiers.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from mtco.core.config import package_data_dir


class Translator:
    def __init__(self, language: str = "ru") -> None:
        self.language = "en" if str(language).lower().startswith("en") else "ru"
        self._cache: dict[str, dict[str, str]] = {}

    def set_language(self, language: str) -> None:
        self.language = "en" if str(language).lower().startswith("en") else "ru"

    def _catalog(self, language: str) -> dict[str, str]:
        if language not in self._cache:
            path = package_data_dir() / "i18n" / f"{language}.json"
            try:
                self._cache[language] = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                self._cache[language] = {}
        return self._cache[language]

    def tr(self, text: str, **kwargs: Any) -> str:
        if self.language == "ru":
            result = text
        else:
            result = self._catalog("en").get(text, text)
        if kwargs:
            try:
                return result.format(**kwargs)
            except (KeyError, ValueError):
                return result
        return result

    def choice(self, ru: str, en: str) -> str:
        return en if self.language == "en" else ru


_TRANSLATOR = Translator()


def tr(text: str, **kwargs: Any) -> str:
    return _TRANSLATOR.tr(text, **kwargs)


def set_language(language: str) -> None:
    _TRANSLATOR.set_language(language)


def get_language() -> str:
    return _TRANSLATOR.language


def translator() -> Translator:
    return _TRANSLATOR

"""Display formatting shared by GUI pages."""

from __future__ import annotations

from typing import Any


def fmt(value: Any, empty: str = "—") -> str:
    if value is None or value == "":
        return empty
    if isinstance(value, bool):
        return "да" if value else "нет"
    if isinstance(value, float):
        return f"{value:.2f}".rstrip("0").rstrip(".")
    if isinstance(value, (list, tuple)):
        return ", ".join(str(x) for x in value) if value else empty
    if isinstance(value, dict):
        return "; ".join(f"{k}={v}" for k, v in value.items()) if value else empty
    return str(value)


def risk_label(risk: str, language: str = "ru") -> str:
    ru = {"low": "Низкий", "medium": "Средний", "high": "Высокий", "critical": "Критический"}
    en = {"low": "Low", "medium": "Medium", "high": "High", "critical": "Critical"}
    return (en if language == "en" else ru).get(str(risk).lower(), str(risk))


def risk_tone(risk: str) -> str:
    return {"low": "ok", "medium": "warn", "high": "bad", "critical": "bad"}.get(str(risk).lower(), "muted")


def status_tone(status: str) -> str:
    return {"passed": "ok", "failed": "bad", "running": "info", "aborted": "warn", "untested": "muted"}.get(str(status).lower(), "muted")


def status_label(status: str, language: str = "ru") -> str:
    ru = {"passed": "Пройден", "failed": "Ошибки", "running": "Выполняется", "aborted": "Не подтверждён", "untested": "Не тестировался"}
    en = {"passed": "Passed", "failed": "Failed", "running": "Running", "aborted": "Unconfirmed", "untested": "Untested"}
    return (en if language == "en" else ru).get(str(status).lower(), str(status))


def confidence_label(confidence: str, language: str = "ru") -> str:
    ru = {"high": "Высокая", "medium": "Средняя", "low": "Низкая", "unknown": "Неизвестна"}
    en = {"high": "High", "medium": "Medium", "low": "Low", "unknown": "Unknown"}
    return (en if language == "en" else ru).get(str(confidence).lower(), str(confidence))


def confidence_tone(confidence: str) -> str:
    return {"high": "ok", "medium": "warn", "low": "muted", "unknown": "muted"}.get(str(confidence).lower(), "muted")

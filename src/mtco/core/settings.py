"""Key/value application settings persisted in SQLite."""

from __future__ import annotations

import json
from typing import Any

from mtco.core.logging_config import get_logger

log = get_logger(__name__)

DEFAULTS: dict[str, Any] = {
    "language": "ru",
    "theme": "dark",
    "contrast": "normal",
    "font_scale": 100,
    "pawnio_dll": "",
    "pawnio_modules_dir": "",
    "driver_preference": "auto",
    "amd_live_experimental": False,
    "monitor_enabled": False,
    "monitor_interval_s": 60,
    "monitor_cpu_temp_warn_c": 85.0,
    "monitor_spd_temp_warn_c": 70.0,
    "tray_enabled": False,
    "auto_save_spd": True,
    "show_expert_timings": True,
    "disclaimer_ack": False,
    "last_profile_id": "",
}


class SettingsService:
    def __init__(self, repository: Any) -> None:
        self._repo = repository
        self._cache: dict[str, Any] = {}

    def get(self, key: str, default: Any = None) -> Any:
        if key in self._cache:
            return self._cache[key]
        raw = self._repo.get(key)
        if raw is None:
            value = DEFAULTS.get(key, default)
        else:
            try:
                value = json.loads(raw)
            except ValueError:
                value = raw
        self._cache[key] = value
        return value

    def set(self, key: str, value: Any) -> None:
        self._cache[key] = value
        self._repo.set(key, json.dumps(value, ensure_ascii=False))

    def language(self) -> str:
        return str(self.get("language", "ru"))

    def theme(self) -> str:
        return str(self.get("theme", "dark"))

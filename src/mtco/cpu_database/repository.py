"""CPU catalog: per-model socket, memory channels and JEDEC support."""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from typing import Any

from mtco.core.config import package_data_dir
from mtco.core.logging_config import get_logger
from mtco.core.models import Confidence, MemoryType

log = get_logger(__name__)


@dataclass(slots=True)
class CpuCatalogEntry:
    id: str
    vendor: str
    name: str
    match_regex: str
    family: str = ""
    platform: str = ""
    memory_types: list[str] = field(default_factory=list)
    memory_channels: int | None = None
    max_memory_mts: dict[str, int] = field(default_factory=dict)
    cores: int | None = None
    threads: int | None = None
    release_year: int | None = None
    notes_ru: str = ""
    notes_en: str = ""
    sources: list[str] = field(default_factory=list)
    data_confidence: str = Confidence.MEDIUM.value

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "CpuCatalogEntry":
        known = set(cls.__dataclass_fields__)
        payload = {key: value for key, value in data.items() if key in known}
        entry = cls(**payload)
        entry.memory_types = [MemoryType.parse(item).value for item in entry.memory_types if MemoryType.parse(item) is not MemoryType.UNKNOWN]
        entry.memory_channels = int(entry.memory_channels) if entry.memory_channels else None
        entry.max_memory_mts = {str(key): int(value) for key, value in (entry.max_memory_mts or {}).items() if str(value).isdigit()}
        return entry

    def notes(self, language: str) -> str:
        return self.notes_en if str(language).lower().startswith("en") and self.notes_en else self.notes_ru

    def supported_mts(self, memory_type: str) -> int | None:
        mtype = MemoryType.parse(memory_type).value
        return self.max_memory_mts.get(mtype)


class CpuDatabase:
    def __init__(self) -> None:
        self._seed = self._load_seed()

    @staticmethod
    def _load_seed() -> list[CpuCatalogEntry]:
        path = package_data_dir() / "cpus.json"
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            return [CpuCatalogEntry.from_dict(item) for item in raw if isinstance(item, dict)]
        except (OSError, ValueError, TypeError) as exc:
            log.warning("CPU catalog unavailable: %s", exc)
            return []

    def all(self) -> list[CpuCatalogEntry]:
        return sorted(self._seed, key=lambda item: (item.vendor, item.platform, item.name))

    def get(self, entry_id: str) -> CpuCatalogEntry | None:
        return next((item for item in self._seed if item.id == entry_id), None)

    def match(self, cpu_name: str) -> CpuCatalogEntry | None:
        if not cpu_name:
            return None
        for entry in self._seed:
            if entry.match_regex:
                try:
                    if re.search(entry.match_regex, cpu_name, re.I):
                        return entry
                except re.error:
                    log.warning("Invalid CPU catalog regex for %s", entry.id)
        return None

    def by_platform(self, platform: str) -> list[CpuCatalogEntry]:
        return [item for item in self.all() if item.platform.lower() == str(platform).lower()]

    def export_payload(self) -> dict[str, Any]:
        return {"schema": "mtco.cpus/1", "records": [item.to_dict() for item in self.all()]}

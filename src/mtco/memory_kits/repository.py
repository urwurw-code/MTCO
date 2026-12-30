"""Memory kit seed/user database.

Kit entries describe retail kits and their rated profiles.  They are not a
guarantee that a particular motherboard/CPU will train the kit at that speed.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from typing import Any

from mtco.core.config import package_data_dir
from mtco.core.logging_config import get_logger
from mtco.core.models import Confidence, MemoryType, utc_now

log = get_logger(__name__)


@dataclass(slots=True)
class MemoryKit:
    id: str
    vendor: str
    family: str
    part_number: str
    memory_type: str
    kit_capacity_gb: float
    module_capacity_gb: float
    module_count: int
    rated_mts: int
    timings: dict[str, int] = field(default_factory=dict)
    voltage_v: float | None = None
    profile: str = ""
    rank_per_module: int | None = None
    ecc: bool = False
    ic_vendor: str = ""
    ic_family: str = ""
    ic_confidence: str = Confidence.UNKNOWN.value
    notes_ru: str = ""
    notes_en: str = ""
    sources: list[str] = field(default_factory=list)
    user_defined: bool = False
    updated_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "MemoryKit":
        payload = dict(data)
        defaults: dict[str, Any] = {
            "id": "", "vendor": "", "family": "", "part_number": "", "memory_type": "Unknown",
            "kit_capacity_gb": 0.0, "module_capacity_gb": 0.0, "module_count": 0, "rated_mts": 0,
        }
        for key, value in defaults.items():
            payload.setdefault(key, value)
        known = set(cls.__dataclass_fields__)
        kit = cls(**{key: value for key, value in payload.items() if key in known})
        kit.memory_type = MemoryType.parse(kit.memory_type).value
        kit.timings = {
            str(key): int(value) for key, value in (kit.timings or {}).items()
            if isinstance(value, (int, float, str)) and str(value).strip().isdigit()
        }
        try:
            kit.voltage_v = float(kit.voltage_v) if kit.voltage_v not in (None, "") else None
        except (TypeError, ValueError):
            kit.voltage_v = None
        kit.rank_per_module = int(kit.rank_per_module) if kit.rank_per_module else None
        return kit

    def label(self) -> str:
        return f"{self.vendor} {self.family} {self.part_number}".strip()

    def notes(self, language: str) -> str:
        return self.notes_en if str(language).lower().startswith("en") and self.notes_en else self.notes_ru


def _normalise(text: str) -> str:
    return "".join(ch for ch in str(text or "").lower() if ch.isalnum())


class MemoryKitDatabase:
    def __init__(self, user_repo: Any | None = None) -> None:
        self._user_repo = user_repo
        self._seed = self._load_seed()

    @staticmethod
    def _load_seed() -> list[MemoryKit]:
        path = package_data_dir() / "memory_kits.json"
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            return [MemoryKit.from_dict(item) for item in raw if isinstance(item, dict)]
        except (OSError, ValueError, TypeError) as exc:
            log.warning("Memory kit catalog unavailable: %s", exc)
            return []

    def user_entries(self) -> list[MemoryKit]:
        if self._user_repo is None:
            return []
        result: list[MemoryKit] = []
        for payload in self._user_repo.list_payloads():
            try:
                result.append(MemoryKit.from_dict(payload))
            except (TypeError, ValueError) as exc:
                log.warning("Skipping malformed user memory kit: %s", exc)
        return result

    def all(self) -> list[MemoryKit]:
        seed_ids = {item.id for item in self._seed}
        user = [item for item in self.user_entries() if item.id not in seed_ids]
        for item in user:
            item.user_defined = True
        return sorted(self._seed + user, key=lambda item: (item.vendor.lower(), item.family.lower(), item.part_number.lower()))

    def get(self, kit_id: str) -> MemoryKit | None:
        return next((item for item in self.all() if item.id == kit_id), None)

    def find_by_part_number(self, part_number: str) -> MemoryKit | None:
        needle = _normalise(part_number)
        if not needle:
            return None
        for kit in self.all():
            if _normalise(kit.part_number) == needle:
                return kit
        for kit in self.all():
            candidate = _normalise(kit.part_number)
            if candidate and (candidate in needle or needle in candidate):
                return kit
        return None

    def by_type(self, memory_type: str) -> list[MemoryKit]:
        mtype = MemoryType.parse(memory_type).value
        return [item for item in self.all() if item.memory_type == mtype]

    def upsert(self, kit: MemoryKit) -> None:
        if self._user_repo is None:
            raise RuntimeError("User memory kit database is not available")
        kit.user_defined = True
        kit.updated_at = utc_now()
        self._user_repo.upsert_payload(kit.id, kit.to_dict())

    def delete(self, kit_id: str) -> None:
        if self._user_repo is None:
            return
        if any(item.id == kit_id for item in self._seed):
            raise ValueError("Bundled memory kit records cannot be deleted; copy with a new id instead")
        self._user_repo.delete(kit_id)

    def export_payload(self) -> dict[str, Any]:
        return {"schema": "mtco.memory-kits/1", "exported_at": utc_now(), "records": [kit.to_dict() for kit in self.all()]}

    def import_payload(self, payload: dict[str, Any]) -> int:
        if self._user_repo is None:
            raise RuntimeError("User memory kit database is not available")
        records = payload.get("records") if isinstance(payload, dict) else None
        if not isinstance(records, list):
            raise ValueError("Ожидается объект с массивом records")
        imported = 0
        seed_ids = {kit.id for kit in self._seed}
        for raw in records:
            if not isinstance(raw, dict) or not raw.get("id") or not raw.get("part_number"):
                continue
            kit = MemoryKit.from_dict(raw)
            if kit.id in seed_ids:
                kit.id = f"{kit.id}_user"
            self.upsert(kit)
            imported += 1
        return imported


def validate_kit(kit: MemoryKit) -> list[str]:
    errors: list[str] = []
    if not kit.id.strip():
        errors.append("Не задан id записи")
    if not kit.vendor.strip() or not kit.part_number.strip():
        errors.append("Не заданы производитель и part number")
    if MemoryType.parse(kit.memory_type) is MemoryType.UNKNOWN:
        errors.append("Тип памяти должен быть DDR3, DDR4 или DDR5")
    if kit.rated_mts <= 0:
        errors.append("Рейтинговая частота должна быть положительной")
    if kit.module_count <= 0 or kit.kit_capacity_gb <= 0 or kit.module_capacity_gb <= 0:
        errors.append("Количество модулей и ёмкости должны быть положительными")
    if kit.voltage_v is not None and kit.voltage_v <= 0:
        errors.append("Напряжение должно быть положительным")
    if not kit.sources:
        errors.append("Укажите хотя бы один источник данных")
    return errors

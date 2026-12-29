"""DRAM IC database: bundled seed plus user entries stored in SQLite.

The seed records are curated *planning baselines*.  They are deliberately not
presented as measured limits or as a way to identify a die from a module brand.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from typing import Any

from mtco.core.config import package_data_dir
from mtco.core.logging_config import get_logger
from mtco.core.models import Confidence, MemoryType, utc_now

log = get_logger(__name__)

REFERENCE_KEYS = (
    "tCL", "tRCD", "tRP", "tRAS", "tRC", "tRRD_S", "tRRD_L", "tFAW",
    "tWTR_S", "tWTR_L", "tWR", "tRTP", "tCCD_L", "tCCD_S", "tCKE",
    "tRDRD_SCL", "tRDRD_SC", "tRDRD_SD", "tRDRD_DD",
    "tWRWR_SCL", "tWRWR_SC", "tWRWR_SD", "tWRWR_DD", "tRDWR", "tWRRD",
)


@dataclass(slots=True)
class ICVoltage:
    stock_v: float = 1.20
    reference_v: float = 1.35
    oc_min_v: float = 1.35
    oc_max_v: float = 1.45
    warn_v: float = 1.50


@dataclass(slots=True)
class DramIC:
    id: str
    vendor: str
    family: str
    marking: str
    revision: str
    process_nm: int | None
    memory_type: str
    density_gb: int | float
    die_organization: str
    ranks_supported: list[int] = field(default_factory=lambda: [1, 2])
    voltage: ICVoltage = field(default_factory=ICVoltage)
    reference_mts: int = 3200
    reference: dict[str, int] = field(default_factory=dict)
    tRFC_ns: float = 350.0
    tRFC2_ns: float | None = None
    tRFCSB_ns: float | None = None
    sweet_spot_mts: list[int] = field(default_factory=list)
    max_recommended_mts: int = 0
    max_frequency_mts: int = 0
    overclocking_notes_ru: str = ""
    overclocking_notes_en: str = ""
    notes_ru: str = ""
    notes_en: str = ""
    sources: list[str] = field(default_factory=list)
    data_confidence: str = Confidence.LOW.value
    user_defined: bool = False
    updated_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["voltage"] = asdict(self.voltage)
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any], *, user_defined: bool = False) -> "DramIC":
        payload = dict(data)
        # Tolerate partial imports; validate_ic() reports the missing/invalid
        # fields to the user instead of from_dict crashing with a TypeError.
        payload.setdefault("id", "")
        payload.setdefault("vendor", "")
        payload.setdefault("family", "")
        payload.setdefault("marking", "")
        payload.setdefault("revision", "")
        payload.setdefault("process_nm", None)
        payload.setdefault("memory_type", "Unknown")
        payload.setdefault("density_gb", 0)
        payload.setdefault("die_organization", "")
        payload.setdefault("ranks_supported", [1, 2])
        payload.setdefault("reference_mts", 0)
        payload.setdefault("reference", {})
        payload.setdefault("tRFC_ns", 0.0)
        payload.setdefault("sweet_spot_mts", [])
        payload.setdefault("max_recommended_mts", 0)
        payload.setdefault("max_frequency_mts", 0)
        payload.setdefault("sources", [])
        voltage = payload.get("voltage") or {}
        if isinstance(voltage, dict):
            voltage = ICVoltage(**{k: float(v) for k, v in voltage.items() if k in ICVoltage.__dataclass_fields__})
        else:
            voltage = ICVoltage()
        known = {f for f in cls.__dataclass_fields__}
        payload = {k: v for k, v in payload.items() if k in known and k != "voltage"}
        reference = payload.get("reference") or {}
        payload["reference"] = {k: int(v) for k, v in reference.items() if k in REFERENCE_KEYS and v is not None}
        for key in ("tRFC_ns", "tRFC2_ns", "tRFCSB_ns"):
            if payload.get(key) is not None:
                payload[key] = float(payload[key])
        ic = cls(voltage=voltage, **payload)
        ic.memory_type = MemoryType.parse(ic.memory_type).value
        ic.user_defined = user_defined or bool(payload.get("user_defined", False))
        return ic

    def label(self, language: str = "ru") -> str:
        return f"{self.vendor} {self.family} {self.density_gb}Gb"

    @property
    def maximum_frequency_mts(self) -> int:
        return int(self.max_frequency_mts or self.max_recommended_mts or self.reference_mts)

    @property
    def safe_max_mts(self) -> int:
        return int(self.sweet_spot_mts[0] if self.sweet_spot_mts else self.reference_mts)

    def notes(self, language: str) -> str:
        return self.notes_en if language == "en" and self.notes_en else self.notes_ru

    def overclocking_notes(self, language: str) -> str:
        return self.overclocking_notes_en if language == "en" and self.overclocking_notes_en else self.overclocking_notes_ru


class DramICDatabase:
    """Combines read-only seed data with user-added records in the repository."""

    def __init__(self, user_repo: Any | None = None) -> None:
        self._user_repo = user_repo
        self._seed: list[DramIC] = self._load_seed()

    @staticmethod
    def _load_seed() -> list[DramIC]:
        path = package_data_dir() / "dram_ics.json"
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            return [DramIC.from_dict(item) for item in raw]
        except (OSError, ValueError, TypeError) as exc:
            log.error("Cannot load DRAM IC seed: %s", exc)
            return []

    def user_entries(self) -> list[DramIC]:
        if self._user_repo is None:
            return []
        result: list[DramIC] = []
        for payload in self._user_repo.list_payloads():
            try:
                result.append(DramIC.from_dict(payload, user_defined=True))
            except (TypeError, ValueError) as exc:
                log.warning("Skipping malformed user IC: %s", exc)
        return result

    def all(self) -> list[DramIC]:
        seed_ids = {ic.id for ic in self._seed}
        user = [ic for ic in self.user_entries() if ic.id not in seed_ids]
        return sorted(self._seed + user, key=lambda ic: (ic.vendor, ic.memory_type, ic.family))

    def get(self, ic_id: str) -> DramIC | None:
        for ic in self.all():
            if ic.id == ic_id:
                return ic
        return None

    def by_type(self, memory_type: str) -> list[DramIC]:
        mtype = MemoryType.parse(memory_type).value
        return [ic for ic in self.all() if ic.memory_type == mtype]

    def upsert(self, ic: DramIC) -> None:
        if self._user_repo is None:
            raise RuntimeError("User DRAM database is not available")
        ic.user_defined = True
        ic.updated_at = utc_now()
        self._user_repo.upsert_payload(ic.id, ic.to_dict())

    def delete(self, ic_id: str) -> None:
        if self._user_repo is None:
            return
        if any(seed.id == ic_id for seed in self._seed):
            raise ValueError("Bundled seed records cannot be deleted; override with a new id instead")
        self._user_repo.delete(ic_id)

    def export_payload(self) -> dict[str, Any]:
        return {
            "schema": "mtco.dram-ics/1",
            "exported_at": utc_now(),
            "records": [ic.to_dict() for ic in self.all()],
        }

    def import_payload(self, payload: dict[str, Any]) -> int:
        if self._user_repo is None:
            raise RuntimeError("User DRAM database is not available")
        records = payload.get("records") if isinstance(payload, dict) else None
        if not isinstance(records, list):
            raise ValueError("Ожидается объект с массивом records")
        imported = 0
        seed_ids = {ic.id for ic in self._seed}
        for raw in records:
            if not isinstance(raw, dict) or not raw.get("id"):
                continue
            ic = DramIC.from_dict(raw, user_defined=True)
            if ic.id in seed_ids:
                # Never silently overwrite curated seeds during import.
                ic.id = f"{ic.id}_user"
            self.upsert(ic)
            imported += 1
        return imported


def validate_ic(ic: DramIC) -> list[str]:
    """Return a list of blocking schema errors for a user-created IC."""
    errors: list[str] = []
    if not ic.id.strip():
        errors.append("Не задан id записи")
    if not ic.vendor.strip() or not ic.family.strip():
        errors.append("Не заданы производитель и семейство")
    if MemoryType.parse(ic.memory_type) is MemoryType.UNKNOWN:
        errors.append("Тип памяти должен быть DDR3, DDR4 или DDR5")
    if ic.reference_mts <= 0 or ic.reference_mts > 20000:
        errors.append("Reference frequency вне допустимого диапазона")
    missing = [key for key in ("tCL", "tRCD", "tRP", "tRAS") if key not in ic.reference or ic.reference[key] <= 0]
    if missing:
        errors.append("Не заданы обязательные первичные тайминги: " + ", ".join(missing))
    if ic.tRFC_ns <= 0:
        errors.append("tRFC (нс) должен быть больше нуля")
    if ic.voltage.oc_max_v < ic.voltage.oc_min_v:
        errors.append("oc_max_v не может быть меньше oc_min_v")
    if any(v <= 0 for v in (ic.voltage.stock_v, ic.voltage.reference_v, ic.voltage.oc_min_v, ic.voltage.oc_max_v)):
        errors.append("Напряжения должны быть положительными")
    if not ic.sources:
        errors.append("Укажите хотя бы один источник данных")
    return errors

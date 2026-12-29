"""Motherboard database combining bundled records and user records."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from typing import Any

from mtco.core.config import package_data_dir
from mtco.core.logging_config import get_logger
from mtco.core.models import Confidence, MemoryType, utc_now

log = get_logger(__name__)


@dataclass(slots=True)
class MotherboardRecord:
    id: str
    vendor: str
    model: str
    chipset: str
    memory_types: list[str] = field(default_factory=list)
    dimm_slots: int | None = None
    ranks_per_channel_max: int | None = None
    topology: str = ""
    platform_profile: str = ""
    notes_ru: str = ""
    notes_en: str = ""
    bios_notes: str = ""
    sources: list[str] = field(default_factory=list)
    is_generic: bool = False
    user_defined: bool = False
    updated_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any], *, user_defined: bool = False) -> "MotherboardRecord":
        known = {f for f in cls.__dataclass_fields__}
        payload = {k: v for k, v in data.items() if k in known}
        board = cls(**payload)
        board.memory_types = [MemoryType.parse(t).value for t in board.memory_types]
        board.user_defined = user_defined or bool(payload.get("user_defined", False))
        return board

    def label(self) -> str:
        return f"{self.vendor} {self.model}".strip()

    def notes(self, language: str = "ru") -> str:
        return self.notes_en if language == "en" and self.notes_en else self.notes_ru

    def supports(self, memory_type: str) -> bool:
        return MemoryType.parse(memory_type).value in self.memory_types


class MotherboardDatabase:
    def __init__(self, user_repo: Any | None = None) -> None:
        self._user_repo = user_repo
        self._seed = self._load_seed()

    @staticmethod
    def _load_seed() -> list[MotherboardRecord]:
        path = package_data_dir() / "motherboards.json"
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            return [MotherboardRecord.from_dict(item) for item in raw]
        except (OSError, ValueError, TypeError) as exc:
            log.error("Cannot load motherboard seed: %s", exc)
            return []

    def user_entries(self) -> list[MotherboardRecord]:
        if self._user_repo is None:
            return []
        result: list[MotherboardRecord] = []
        for payload in self._user_repo.list_payloads():
            try:
                result.append(MotherboardRecord.from_dict(payload, user_defined=True))
            except (TypeError, ValueError) as exc:
                log.warning("Skipping malformed user motherboard: %s", exc)
        return result

    def all(self) -> list[MotherboardRecord]:
        seed_ids = {item.id for item in self._seed}
        return sorted(
            self._seed + [b for b in self.user_entries() if b.id not in seed_ids],
            key=lambda b: (b.vendor.lower(), b.model.lower()),
        )

    def get(self, board_id: str) -> MotherboardRecord | None:
        for board in self.all():
            if board.id == board_id:
                return board
        return None

    @staticmethod
    def _normalise(text: str) -> str:
        return "".join(ch for ch in str(text).lower() if ch.isalnum())

    def match(self, vendor: str, model: str, memory_type: str | None = None) -> MotherboardRecord | None:
        """Find a record by vendor+model substring; unverified matches are approximate."""
        n_model = self._normalise(model)
        n_vendor = self._normalise(vendor)
        if not n_model:
            return None
        candidates: list[tuple[int, MotherboardRecord]] = []
        for board in self.all():
            b_model = self._normalise(board.model)
            b_vendor = self._normalise(board.vendor)
            if not b_model:
                continue
            if b_model == n_model:
                score = 100
            elif b_model in n_model or n_model in b_model:
                score = 70 + min(len(b_model), len(n_model))
            else:
                tokens = [t for t in str(board.model).lower().replace("_", " ").replace("-", " ").split() if len(t) > 2]
                matched = sum(1 for token in tokens if token in str(model).lower())
                score = matched * 12
            if n_vendor and b_vendor == n_vendor:
                score += 10
            if memory_type:
                if MemoryType.parse(memory_type).value in board.memory_types:
                    score += 5
                else:
                    score -= 30
            if score >= 30:
                candidates.append((score, board))
        if not candidates:
            return None
        candidates.sort(key=lambda item: (item[0], not item[1].user_defined), reverse=True)
        return candidates[0][1]

    def confidence_for_match(self, board: MotherboardRecord, vendor: str, model: str) -> str:
        exact = self._normalise(board.vendor) == self._normalise(vendor) and self._normalise(board.model) == self._normalise(model)
        return Confidence.HIGH.value if exact else Confidence.MEDIUM.value

    def upsert(self, board: MotherboardRecord) -> None:
        if self._user_repo is None:
            raise RuntimeError("User motherboard database is not available")
        board.user_defined = True
        board.updated_at = utc_now()
        self._user_repo.upsert_payload(board.id, board.to_dict())

    def delete(self, board_id: str) -> None:
        if self._user_repo is None:
            return
        if any(item.id == board_id for item in self._seed):
            raise ValueError("Bundled motherboard records cannot be deleted")
        self._user_repo.delete(board_id)

    def export_payload(self) -> dict[str, Any]:
        return {
            "schema": "mtco.motherboards/1",
            "exported_at": utc_now(),
            "records": [b.to_dict() for b in self.all()],
        }

    def import_payload(self, payload: dict[str, Any]) -> int:
        if self._user_repo is None:
            raise RuntimeError("User motherboard database is not available")
        records = payload.get("records") if isinstance(payload, dict) else None
        if not isinstance(records, list):
            raise ValueError("Ожидается объект с массивом records")
        seed_ids = {item.id for item in self._seed}
        imported = 0
        for raw in records:
            if not isinstance(raw, dict) or not raw.get("id"):
                continue
            board = MotherboardRecord.from_dict(raw, user_defined=True)
            if board.id in seed_ids:
                board.id = f"{board.id}_user"
            self.upsert(board)
            imported += 1
        return imported


def validate_board(board: MotherboardRecord) -> list[str]:
    errors: list[str] = []
    if not board.id.strip():
        errors.append("Не задан id записи")
    if not board.vendor.strip() or not board.model.strip():
        errors.append("Не заданы производитель и модель")
    if not board.memory_types:
        errors.append("Укажите хотя бы один поддерживаемый тип памяти")
    if board.dimm_slots is not None and board.dimm_slots <= 0:
        errors.append("Количество слотов DIMM должно быть положительным")
    if not board.sources:
        errors.append("Укажите источник данных о плате")
    return errors

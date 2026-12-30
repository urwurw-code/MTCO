"""QVL (qualified vendor list) records with source URLs."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from typing import Any

from mtco.core.config import package_data_dir
from mtco.core.logging_config import get_logger
from mtco.core.models import utc_now

log = get_logger(__name__)


@dataclass(slots=True)
class QvlRecord:
    id: str
    board_id: str
    vendor: str
    part_number: str
    configuration: str = ""
    rated_mts: int = 0
    kit_id: str = ""
    source: str = ""
    notes_ru: str = ""
    notes_en: str = ""
    user_defined: bool = False
    updated_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "QvlRecord":
        payload = dict(data)
        for key, value in {
            "id": "", "board_id": "", "vendor": "", "part_number": "", "configuration": "",
            "rated_mts": 0, "kit_id": "", "source": "", "notes_ru": "", "notes_en": "",
        }.items():
            payload.setdefault(key, value)
        known = set(cls.__dataclass_fields__)
        record = cls(**{key: value for key, value in payload.items() if key in known})
        try:
            record.rated_mts = int(record.rated_mts or 0)
        except (TypeError, ValueError):
            record.rated_mts = 0
        return record


def _normalise(text: str) -> str:
    return "".join(ch for ch in str(text or "").lower() if ch.isalnum())


class QvlDatabase:
    def __init__(self, user_repo: Any | None = None) -> None:
        self._user_repo = user_repo
        self._seed = self._load_seed()

    @staticmethod
    def _load_seed() -> list[QvlRecord]:
        path = package_data_dir() / "qvl.json"
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            return [QvlRecord.from_dict(item) for item in raw if isinstance(item, dict)]
        except (OSError, ValueError, TypeError) as exc:
            log.warning("QVL seed unavailable: %s", exc)
            return []

    def user_entries(self) -> list[QvlRecord]:
        if self._user_repo is None:
            return []
        result: list[QvlRecord] = []
        for payload in self._user_repo.list_payloads():
            try:
                result.append(QvlRecord.from_dict(payload))
            except (TypeError, ValueError) as exc:
                log.warning("Skipping malformed QVL record: %s", exc)
        return result

    def all(self) -> list[QvlRecord]:
        seed_ids = {item.id for item in self._seed}
        user = [item for item in self.user_entries() if item.id not in seed_ids]
        for item in user:
            item.user_defined = True
        return sorted(self._seed + user, key=lambda item: (item.board_id, item.vendor.lower(), item.part_number.lower()))

    def get(self, qvl_id: str) -> QvlRecord | None:
        return next((item for item in self.all() if item.id == qvl_id), None)

    def by_board(self, board_id: str) -> list[QvlRecord]:
        return [item for item in self.all() if item.board_id == board_id]

    def matches_board(self, board_id: str, part_number: str) -> list[QvlRecord]:
        needle = _normalise(part_number)
        if not needle:
            return []
        return [
            item for item in self.by_board(board_id)
            if _normalise(item.part_number) and (_normalise(item.part_number) in needle or needle in _normalise(item.part_number))
        ]

    def upsert(self, record: QvlRecord) -> None:
        if self._user_repo is None:
            raise RuntimeError("User QVL database is not available")
        record.user_defined = True
        record.updated_at = utc_now()
        self._user_repo.upsert_payload(record.id, record.to_dict())

    def delete(self, qvl_id: str) -> None:
        if self._user_repo is None:
            return
        if any(item.id == qvl_id for item in self._seed):
            raise ValueError("Bundled QVL records cannot be deleted; copy with a new id instead")
        self._user_repo.delete(qvl_id)

    def export_payload(self) -> dict[str, Any]:
        return {"schema": "mtco.qvl/1", "exported_at": utc_now(), "records": [item.to_dict() for item in self.all()]}

    def import_payload(self, payload: dict[str, Any]) -> int:
        if self._user_repo is None:
            raise RuntimeError("User QVL database is not available")
        records = payload.get("records") if isinstance(payload, dict) else None
        if not isinstance(records, list):
            raise ValueError("Ожидается объект с массивом records")
        imported = 0
        seed_ids = {item.id for item in self._seed}
        for raw in records:
            if not isinstance(raw, dict) or not raw.get("id") or not raw.get("part_number"):
                continue
            record = QvlRecord.from_dict(raw)
            if record.id in seed_ids:
                record.id = f"{record.id}_user"
            self.upsert(record)
            imported += 1
        return imported


def validate_qvl(record: QvlRecord) -> list[str]:
    errors: list[str] = []
    if not record.id.strip():
        errors.append("Не задан id записи")
    if not record.board_id.strip():
        errors.append("Не выбрана материнская плата")
    if not record.vendor.strip() or not record.part_number.strip():
        errors.append("Не заданы производитель и part number модуля")
    if not record.source.strip():
        errors.append("Укажите источник QVL")
    if record.rated_mts < 0:
        errors.append("Частота не может быть отрицательной")
    return errors

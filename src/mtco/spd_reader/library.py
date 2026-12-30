"""Local SPD dump library with deduplication and decode/error metadata."""

from __future__ import annotations

import hashlib
import json
import os
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from mtco.core.errors import SpdReadError
from mtco.core.logging_config import get_logger
from mtco.core.models import utc_now
from mtco.spd_decoder import decode_spd
from mtco.spd_decoder.models import SpdModule

log = get_logger(__name__)


@dataclass(slots=True)
class SpdLibraryEntry:
    id: str
    file: str
    sha256: str
    size: int
    saved_at: str = ""
    last_seen_at: str = ""
    memory_type: str = "Unknown"
    module_manufacturer: str = ""
    part_number: str = ""
    serial_number: str = ""
    capacity_gb: float = 0.0
    smbus_address: int | None = None
    slot: int | None = None
    source: str = ""
    crc_status: str = ""
    decode_ok: bool = False
    error: str = ""
    temperature_c: float | None = None
    kind: str = "dump"
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "SpdLibraryEntry":
        known = set(cls.__dataclass_fields__)
        return cls(**{key: value for key, value in data.items() if key in known})


class SpdLibrary:
    """Files in ``spd_dir`` plus an atomic JSON index."""

    SCHEMA = "mtco.spd-library/1"

    def __init__(self, root: Path | str) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.index_path = self.root / "index.json"

    # --------------------------------------------------------------- index
    def _load(self) -> list[dict[str, Any]]:
        if not self.index_path.is_file():
            return []
        try:
            data = json.loads(self.index_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            log.warning("SPD library index is unreadable: %s", exc)
            return []
        entries = data.get("entries") if isinstance(data, dict) else None
        return [item for item in entries if isinstance(item, dict)] if isinstance(entries, list) else []

    def _write(self, entries: list[dict[str, Any]]) -> None:
        temp = self.index_path.with_suffix(".json.tmp")
        temp.write_text(
            json.dumps({"schema": self.SCHEMA, "entries": entries}, ensure_ascii=False, indent=1),
            encoding="utf-8",
        )
        os.replace(temp, self.index_path)

    def list(self) -> list[SpdLibraryEntry]:
        entries: list[SpdLibraryEntry] = []
        for item in self._load():
            try:
                entry = SpdLibraryEntry.from_dict(item)
                if entry.file and (self.root / entry.file).is_file():
                    entries.append(entry)
            except (TypeError, ValueError):
                continue
        return sorted(entries, key=lambda item: item.saved_at or "", reverse=True)

    def get(self, entry_id: str) -> SpdLibraryEntry | None:
        return next((entry for entry in self.list() if entry.id == entry_id), None)

    def path_for(self, entry: SpdLibraryEntry) -> Path:
        path = (self.root / entry.file).resolve()
        root = self.root.resolve()
        if root not in path.parents:
            raise SpdReadError("Некорректный путь файла в индексе SPD-библиотеки.")
        return path

    def read_bytes(self, entry: SpdLibraryEntry) -> bytes:
        path = self.path_for(entry)
        try:
            return path.read_bytes()
        except OSError as exc:
            raise SpdReadError(f"Не удалось прочитать SPD-дамп {path}: {exc}") from exc

    def delete(self, entry_id: str) -> bool:
        raw = self._load()
        kept: list[dict[str, Any]] = []
        removed_file = ""
        found = False
        for item in raw:
            if item.get("id") == entry_id:
                found = True
                removed_file = str(item.get("file") or "")
            else:
                kept.append(item)
        if not found:
            return False
        self._write(kept)
        if removed_file:
            try:
                self.path_for(SpdLibraryEntry.from_dict(next(x for x in raw if x.get("id") == entry_id))).unlink(missing_ok=True)
            except (OSError, StopIteration, TypeError, ValueError):
                pass
        return True

    # --------------------------------------------------------------- write
    def save_module(self, module: SpdModule, *, source: str = "") -> SpdLibraryEntry | None:
        if not module.raw:
            return None
        crc = "; ".join(f"{item.get('label')}: {item.get('status')}" for item in (module.crc_checks or []))
        return self.save_raw(
            module.raw,
            memory_type=module.memory_type,
            module_manufacturer=module.module_manufacturer,
            part_number=module.part_number,
            serial_number=module.serial_number,
            capacity_gb=module.capacity_gb,
            smbus_address=module.smbus_address,
            slot=module.slot,
            source=source or module.source,
            crc_status=crc,
            decode_ok=True,
            error="",
            temperature_c=module.temperature_c,
            kind="decoded",
        )

    def save_raw(
        self,
        raw: bytes,
        *,
        memory_type: str = "Unknown",
        module_manufacturer: str = "",
        part_number: str = "",
        serial_number: str = "",
        capacity_gb: float = 0.0,
        smbus_address: int | None = None,
        slot: int | None = None,
        source: str = "",
        crc_status: str = "",
        decode_ok: bool = False,
        error: str = "",
        temperature_c: float | None = None,
        kind: str = "dump",
    ) -> SpdLibraryEntry:
        if not raw:
            raise SpdReadError("Нельзя сохранить пустой SPD-дамп.")
        entries = self._load()
        sha = hashlib.sha256(raw).hexdigest()
        now = utc_now()
        existing = next((item for item in entries if item.get("sha256") == sha), None)
        if existing is not None:
            existing["last_seen_at"] = now
            existing["temperature_c"] = temperature_c
            if decode_ok and not existing.get("decode_ok"):
                existing.update({
                    "decode_ok": True, "error": "", "memory_type": memory_type, "kind": kind,
                    "module_manufacturer": module_manufacturer, "part_number": part_number,
                    "serial_number": serial_number, "capacity_gb": capacity_gb,
                    "smbus_address": smbus_address, "slot": slot, "source": source,
                    "crc_status": crc_status,
                })
            self._write(entries)
            return SpdLibraryEntry.from_dict(existing)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"spd_{stamp}_{sha[:10]}.bin"
        if (self.root / filename).exists():
            filename = f"spd_{stamp}_{sha[:10]}_{uuid.uuid4().hex[:4]}.bin"
        (self.root / filename).write_bytes(raw)
        entry = SpdLibraryEntry(
            id=f"spd_{uuid.uuid4().hex[:12]}",
            file=filename,
            sha256=sha,
            size=len(raw),
            saved_at=now,
            last_seen_at=now,
            memory_type=memory_type or "Unknown",
            module_manufacturer=module_manufacturer,
            part_number=part_number,
            serial_number=serial_number,
            capacity_gb=float(capacity_gb or 0.0),
            smbus_address=smbus_address,
            slot=slot,
            source=source,
            crc_status=crc_status,
            decode_ok=decode_ok,
            error=error,
            temperature_c=temperature_c,
            kind=kind,
        )
        entries.append(entry.to_dict())
        self._write(entries)
        return entry

    def decode(self, entry: SpdLibraryEntry) -> SpdModule:
        try:
            return decode_spd(self.read_bytes(entry), source="library", slot=entry.slot, smbus_address=entry.smbus_address)
        except Exception as exc:
            raise SpdReadError(f"Не удалось декодировать дамп {entry.file}: {exc}") from exc

    def export_zip(self, destination: Path | str) -> Path:
        import zipfile

        entries = self.list()
        if not entries:
            raise SpdReadError("SPD-библиотека пуста.")
        path = Path(destination)
        path.parent.mkdir(parents=True, exist_ok=True)
        manifest = {
            "schema": self.SCHEMA,
            "exported_at": utc_now(),
            "entries": [entry.to_dict() for entry in entries],
        }
        with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for entry in entries:
                archive.writestr(f"dumps/{entry.file}", self.read_bytes(entry))
            archive.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
            archive.writestr(
                "README.txt",
                "MTCO SPD library export.\r\n"
                "Each dump is a byte-for-byte SPD read. manifest.json includes SHA-256 hashes and metadata.\r\n"
                "MTCO never writes these bytes back to SPD EEPROM.\r\n",
            )
        return path

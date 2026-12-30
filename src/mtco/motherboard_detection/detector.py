"""Detect motherboard/SMBIOS identity and combine it with the board database."""

from __future__ import annotations

import re
from typing import Any

from mtco.core.logging_config import get_logger
from mtco.core.models import Confidence, CpuInfo, MemoryType, MotherboardInfo
from mtco.database.repositories import SettingsStore
from mtco.motherboard_database import MotherboardDatabase, MotherboardRecord

log = get_logger(__name__)

_CHIPSET_RE = re.compile(r"\b([XZBHQA])(\d{3})(E)?\b", re.I)

# Two-digit Intel X-series and AMD workstation chipset names are common in
# retail model strings; inferring them is still low-confidence metadata.
_HEDT_CHIPSETS = {
    "X58": "Intel", "X79": "Intel", "X99": "Intel", "X299": "Intel",
    "X399": "AMD", "TRX40": "AMD", "WRX80": "AMD", "TRX50": "AMD", "WRX90": "AMD",
}


def _intel_or_amd(vendor: str, chipset: str) -> str:
    letter, number = chipset[0].upper(), chipset[1:4]
    num = int(number)
    # AMD desktop chipsets: 300/400/500 series for AM4, 600/800 series for AM5.
    if vendor.upper() == "AMD":
        if letter in {"A", "B", "X"} and (300 <= num <= 899):
            return f"AMD {chipset.upper()}"
    if vendor.upper() == "INTEL":
        if letter in {"A", "B", "H", "Q", "W", "Z"} and (num >= 100):
            return f"Intel {chipset.upper()}"
    # Fall back to a plain label; the caller keeps the confidence low.
    return chipset.upper()


def infer_chipset(model: str, cpu_vendor: str = "") -> tuple[str, str]:
    """Infer a chipset name from the retail board model.

    Returns ``(chipset, source)``.  A model name is weak evidence: OEM boards
    often omit the chipset, and some model names include other numbers.
    """
    upper = (model or "").upper()
    for chipset, vendor in _HEDT_CHIPSETS.items():
        if re.search(rf"(?<![A-Z0-9]){re.escape(chipset)}(?![A-Z0-9])", upper):
            return f"{vendor} {chipset}", "Inferred from board model"
    match = _CHIPSET_RE.search(model or "")
    if not match:
        # Common ASRock/Gigabyte suffixes such as "B760M" still match the regex.
        return "", "Unavailable"
    chipset = f"{match.group(1).upper()}{match.group(2)}"
    vendor = cpu_vendor if cpu_vendor in {"Intel", "AMD"} else ""
    return _intel_or_amd(vendor, chipset), "Inferred from board model"


class MotherboardDetector:
    def __init__(self, board_db: MotherboardDatabase | None = None) -> None:
        self._board_db = board_db

    def detect(
        self,
        baseboard: dict[str, Any],
        bios: dict[str, Any],
        cpu: CpuInfo,
        modules_types: list[str] | None = None,
        memory_array_slots: int | None = None,
    ) -> tuple[MotherboardInfo, MotherboardRecord | None]:
        vendor = str(baseboard.get("Manufacturer") or "Unknown").strip()
        model = str(baseboard.get("Product") or "Unknown board").strip()
        info = MotherboardInfo(
            vendor=vendor,
            model=model,
            version=str(baseboard.get("Version") or "").strip(),
            bios_version=str(bios.get("SMBIOSBIOSVersion") or bios.get("Version") or "").strip(),
            bios_date=_format_date(bios.get("ReleaseDate")),
            dimm_slots=memory_array_slots,
            source="SMBIOS (Win32_BaseBoard / Win32_BIOS / Win32_PhysicalMemoryArray)",
        )
        record: MotherboardRecord | None = None
        if self._board_db is not None:
            record = self._board_db.match(vendor, model, modules_types[0] if modules_types else None)
        chipset = ""
        chipset_source = "Unavailable"
        confidence = Confidence.UNKNOWN.value
        if record is not None:
            chipset = record.chipset
            chipset_source = "Motherboard database (model match)"
            confidence = self._board_db.confidence_for_match(record, vendor, model) if self._board_db else Confidence.MEDIUM.value
            if record.dimm_slots and info.dimm_slots is None:
                info.dimm_slots = record.dimm_slots
            if record.memory_types:
                info.supported_memory_types = list(record.memory_types)
            info.topology_notes = record.topology
            info.notes = record.notes("ru")
        else:
            chipset, chipset_source = infer_chipset(model, cpu.vendor)
            if chipset:
                confidence = Confidence.LOW.value
            # Without a board record, installed module type is the only reliable hint.
            info.supported_memory_types = sorted(set(modules_types or []))
        info.chipset = chipset
        info.chipset_source = chipset_source
        info.chipset_confidence = confidence
        if not info.supported_memory_types:
            info.supported_memory_types = [t for t in cpu.memory_types_supported if t in {"DDR3", "DDR4", "DDR5"}]
        if record is None:
            info.topology_notes = (
                f"Плата отсутствует в базе; слотов DIMM по SMBIOS: {info.dimm_slots or 'н/д'}. "
                "Топология каналов выводится только из имён слотов."
            )
        return info, record


def _format_date(value: Any) -> str:
    """Win32_BIOS.ReleaseDate may arrive as ISO or as /Date(ms)/ after JSON."""
    if value is None:
        return ""
    text = str(value)
    match = re.search(r"/Date\((-?\d+)\)/", text)
    if match:
        try:
            from datetime import datetime, timezone
            return datetime.fromtimestamp(int(match.group(1)) / 1000.0, tz=timezone.utc).strftime("%Y-%m-%d")
        except (ValueError, OSError):
            return text
    return text[:10]

"""Decode Win32_PhysicalMemory rows into modules and a topology summary."""

from __future__ import annotations

import re
from typing import Any

from mtco.core.logging_config import get_logger
from mtco.core.models import Confidence, MemoryModuleInfo, MemoryType

log = get_logger(__name__)

_SMBIOS_TYPES = {
    20: "DDR",
    21: "DDR2",
    22: "DDR2 FB-DIMM",
    24: "DDR3",
    26: "DDR4",
    27: "LPDDR",
    28: "LPDDR2",
    29: "LPDDR3",
    30: "LPDDR4",
    34: "DDR5",
    35: "LPDDR5",
}

_FORM_FACTORS = {
    1: "Other",
    2: "SIP",
    3: "DIP",
    4: "ZIP",
    5: "SOJ",
    6: "Proprietary",
    7: "SIMM",
    8: "DIMM",
    9: "TSOP",
    10: "PGA",
    11: "RIMM",
    12: "SO-DIMM",
    13: "SRIMM",
    14: "SMD",
    15: "SSMP",
    16: "QFP",
    17: "TQFP",
    18: "SOIC",
    19: "LCC",
    20: "PLCC",
    21: "BGA",
    22: "FPBGA",
    23: "LGA",
}


def _manufacturer(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    # Some firmware exposes a JEDEC ID as a hex string instead of a name.
    if re.fullmatch(r"0x[0-9A-Fa-f]{4,}", text):
        from mtco.spd_decoder.jep106 import manufacturer_name
        return manufacturer_name(text, fallback=text)
    return text


def _clean_part(value: Any) -> str:
    return str(value or "").strip().strip("\ue000").replace("\x00", "")


def parse_channel(locator: str) -> str:
    """Extract a channel label from a DIMM locator, if the firmware exposes it."""
    text = locator or ""
    # Some Intel boards put each channel on its own memory controller:
    # "Controller0-ChannelA-DIMM1" and "Controller1-ChannelA-DIMM1".
    # Counting only "Channel A" would wrongly merge both channels into one.
    match = re.search(r"(Controller\s*\d+|P\d+)\s*[-_/ ]*\s*Channel[\s_-]*([A-D]|\d+)", text, re.I)
    if match:
        controller = re.sub(r"\s+", " ", match.group(1)).title().replace("Controller", "Controller ")
        controller = re.sub(r"\s+", " ", controller).strip()
        return f"{controller} · Channel {match.group(2).upper()}"
    # Intel style: Controller0-ChannelA-DIMM1 / ChannelB / Channel 0
    match = re.search(r"channel[\s_-]*([A-D]|\d+)", text, re.I)
    if match:
        token = match.group(1).upper()
        return f"Channel {token}"
    # AMD style often uses "P0 CHANNEL A" or "DIMM 0"/"DIMM 1" only.
    match = re.search(r"CHANNEL[\s_-]*([A-D]|\d+)", text, re.I)
    if match:
        return f"Channel {match.group(1).upper()}"
    return ""


def _smbios_memory_type(row: dict[str, Any]) -> MemoryType:
    raw = row.get("SMBIOSMemoryType")
    try:
        code = int(raw) if raw is not None else 0
    except (TypeError, ValueError):
        code = 0
    name = _SMBIOS_TYPES.get(code, "")
    if name.startswith("DDR"):
        result = MemoryType.parse(name)
        if result is not MemoryType.UNKNOWN:
            return result
    # MemoryType property uses different codes (20=DDR, 21=DDR2, 24=DDR3, 26=DDR4, 34=DDR5).
    raw2 = row.get("MemoryType")
    try:
        code2 = int(raw2) if raw2 is not None else 0
    except (TypeError, ValueError):
        code2 = 0
    return MemoryType.parse(_SMBIOS_TYPES.get(code2, ""))


class MemoryDetector:
    def detect(self, rows: list[dict[str, Any]]) -> list[MemoryModuleInfo]:
        modules: list[MemoryModuleInfo] = []
        for index, row in enumerate(rows):
            if not isinstance(row, dict):
                continue
            capacity = _as_int(row.get("Capacity")) or 0
            if capacity <= 0:
                continue  # empty SMBIOS slots are sometimes returned as zero-size entries
            locator = str(row.get("DeviceLocator") or "").strip()
            speed = _as_int(row.get("Speed"))
            configured = _as_int(row.get("ConfiguredClockSpeed")) or _as_int(row.get("ConfiguredMemoryClockSpeed"))
            voltage_raw = _as_float(row.get("ConfiguredVoltage"))
            voltage = None
            if voltage_raw is not None and voltage_raw > 0:
                voltage = voltage_raw / 1000.0 if voltage_raw > 20 else voltage_raw
            memory_type = _smbios_memory_type(row)
            manufacturer = _manufacturer(row.get("Manufacturer"))
            part = _clean_part(row.get("PartNumber"))
            serial = _clean_part(row.get("SerialNumber"))
            form = _FORM_FACTORS.get(_as_int(row.get("FormFactor")) or 0, str(row.get("FormFactor") or ""))
            module = MemoryModuleInfo(
                index=index,
                locator=locator,
                bank_label=str(row.get("BankLabel") or "").strip(),
                capacity_gib=round(capacity / (1024 ** 3), 2),
                rated_speed_mts=speed,
                configured_speed_mts=configured,
                voltage_v=round(voltage, 3) if voltage is not None else None,
                memory_type=memory_type.value,
                manufacturer=manufacturer or "Unknown (SMBIOS)",
                part_number=part,
                serial_number=serial,
                form_factor=str(form or ""),
                data_width=_as_int(row.get("DataWidth")),
                total_width=_as_int(row.get("TotalWidth")),
                channel=parse_channel(locator),
                source="SMBIOS Win32_PhysicalMemory",
                confidence=Confidence.MEDIUM.value if memory_type is not MemoryType.UNKNOWN else Confidence.LOW.value,
                notes=(
                    "ConfiguredClockSpeed — частота, заявленная прошивкой Windows, а не измерение в реальном времени. "
                    "Rank и производитель DRAM в Win32_PhysicalMemory обычно отсутствуют; их даёт SPD."
                ),
            )
            modules.append(module)
        return modules


def detect_topology(modules: list[MemoryModuleInfo], total_slots: int | None = None) -> dict[str, Any]:
    channels = sorted({m.channel for m in modules if m.channel})
    channel_count = len(channels)
    if channel_count == 0:
        # Desktop boards are dual-channel unless only one DIMM or modules occupy one channel.
        channel_count = 1 if len(modules) == 1 else 2
        channel_source = "assumed from module count (locators do not expose channels)"
    else:
        channel_source = "parsed from SMBIOS DeviceLocator"
    dimm_per_channel = (len(modules) / channel_count) if channel_count else 0
    if dimm_per_channel <= 1.01:
        topology = "1DPC"
    elif dimm_per_channel <= 2.01:
        topology = "2DPC"
    else:
        topology = "unknown (>2 DIMM per channel)"
    if total_slots and len(modules) < total_slots:
        free = total_slots - len(modules)
        summary = f"{topology}, {len(modules)} из {total_slots} слотов занято ({free} свободно), каналов: {channel_count}"
    else:
        summary = f"{topology}, модулей: {len(modules)}, каналов: {channel_count}"
    return {
        "channel_count": channel_count,
        "channels": channels,
        "channel_source": channel_source,
        "dimm_per_channel": round(dimm_per_channel, 2),
        "topology": topology,
        "summary": summary,
    }


def _as_int(value: Any) -> int | None:
    try:
        return int(value) if value is not None and value != "" else None
    except (TypeError, ValueError):
        return None


def _as_float(value: Any) -> float | None:
    try:
        return float(value) if value is not None and value != "" else None
    except (TypeError, ValueError):
        return None

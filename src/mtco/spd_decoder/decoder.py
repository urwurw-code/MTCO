"""SPD type detection and decoder dispatch."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from mtco.core.errors import SpdDecodeError as _BaseSpdDecodeError
from mtco.core.models import MemoryType
from mtco.spd_decoder import ddr3, ddr4, ddr5
from mtco.spd_decoder.models import SpdModule

SpdDecodeError = _BaseSpdDecodeError


def detect_spd_type(data: bytes) -> MemoryType:
    if len(data) < 4:
        return MemoryType.UNKNOWN
    device_type = data[2]
    if device_type == 0x12:
        return MemoryType.DDR5
    if device_type == 0x0C:
        return MemoryType.DDR4
    if device_type == 0x0B:
        return MemoryType.DDR3
    # Fall back to byte 0 for dumps with an erased type byte.
    if data[0] == 0x30 and len(data) >= 1024:
        return MemoryType.DDR5
    if data[0] == 0x23:
        return MemoryType.DDR4
    return MemoryType.DDR3 if data[0] == 0x92 else MemoryType.UNKNOWN


def decode_spd(
    data: bytes,
    *,
    source: str = "file",
    slot: int | None = None,
    file_path: str | Path = "",
    smbus_address: int | None = None,
) -> SpdModule:
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise SpdDecodeError("SPD dump must be bytes")
    raw = bytes(data)
    if len(raw) < 128:
        raise SpdDecodeError(f"SPD dump слишком короткий: {len(raw)} байт (минимум 128)")
    memory_type = detect_spd_type(raw)
    if memory_type is MemoryType.DDR5:
        if len(raw) < 512:
            raise SpdDecodeError("DDR5 SPD должен содержать минимум 512 байт (полный дамп — 1024)")
        module = ddr5.decode(raw)
    elif memory_type is MemoryType.DDR4:
        module = ddr4.decode(raw)
    elif memory_type is MemoryType.DDR3:
        module = ddr3.decode(raw)
    else:
        raise SpdDecodeError(
            f"Неподдерживаемый тип SPD: byte[2]=0x{raw[2]:02X}, byte[0]=0x{raw[0]:02X}. "
            "Поддерживаются DDR3 (0x0B), DDR4 (0x0C) и DDR5 (0x12)."
        )
    module.raw = raw
    module.size = len(raw)
    module.source = source
    module.slot = slot
    module.file_path = str(file_path) if file_path else ""
    module.smbus_address = smbus_address
    return module


def load_spd_file(path: str | Path, slot: int | None = None) -> SpdModule:
    file_path = Path(path)
    try:
        data = file_path.read_bytes()
    except OSError as exc:
        raise SpdDecodeError(f"Не удалось прочитать файл SPD: {exc}") from exc
    return decode_spd(data, source="file", slot=slot, file_path=file_path)


def compare_spd(a: SpdModule, b: SpdModule) -> list[dict[str, Any]]:
    """Return a field-by-field comparison of two SPD images."""
    fields = [
        "memory_type", "part_number", "module_manufacturer", "dram_manufacturer",
        "dram_stepping", "capacity_gb", "rank_count", "device_width", "bus_width",
        "serial_number", "tck_min_ps", "nominal_voltage_v",
    ]
    rows: list[dict[str, Any]] = []
    for name in fields:
        left, right = getattr(a, name), getattr(b, name)
        rows.append({"field": name, "left": left, "right": right, "same": left == right})
    if a.jedec_profiles and b.jedec_profiles:
        pa, pb = a.jedec_profiles[0], b.jedec_profiles[0]
        rows.append({"field": "frequency_mts", "left": pa.frequency_mts, "right": pb.frequency_mts, "same": pa.frequency_mts == pb.frequency_mts})
        for key in ("tCL", "tRCD", "tRP", "tRAS", "tRC", "tRFC", "tRFC2"):
            rows.append({"field": key, "left": pa.timings.get(key), "right": pb.timings.get(key), "same": pa.timings.get(key) == pb.timings.get(key)})
    rows.append({"field": "xmp_profiles", "left": len(a.xmp_profiles), "right": len(b.xmp_profiles), "same": len(a.xmp_profiles) == len(b.xmp_profiles)})
    rows.append({"field": "expo_profiles", "left": len(a.expo_profiles), "right": len(b.expo_profiles), "same": len(a.expo_profiles) == len(b.expo_profiles)})
    return rows

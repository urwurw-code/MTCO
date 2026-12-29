"""Bit/byte helpers shared by SPD decoders."""

from __future__ import annotations

import math
from typing import Any


def u16(data: bytes, offset: int) -> int:
    if offset + 1 >= len(data):
        return 0
    return data[offset] | (data[offset + 1] << 8)


def u32(data: bytes, offset: int) -> int:
    if offset + 3 >= len(data):
        return 0
    return int.from_bytes(data[offset:offset + 4], "little")


def s8(value: int) -> int:
    return value - 256 if value & 0x80 else value


def bcd(value: int) -> int:
    """Decode packed BCD, tolerating plain binary values used by some vendors."""
    high, low = (value >> 4) & 0x0F, value & 0x0F
    if high <= 9 and low <= 9:
        return high * 10 + low
    return value


def revision_text(value: int) -> str:
    return f"{(value >> 4) & 0x0F}.{value & 0x0F}"


def ascii_text(data: bytes, start: int, length: int) -> str:
    chunk = data[start:start + length]
    text = "".join(chr(b) for b in chunk if 0x20 <= b <= 0x7E)
    return text.strip(" \x00")


def hex_bytes(data: bytes, start: int, length: int) -> str:
    return data[start:start + length].hex().upper()


def cycles(time_ps: float, tck_ps: float) -> int:
    """Minimum whole DRAM cycles for a time at the given tCK (ps)."""
    if tck_ps <= 0 or time_ps <= 0:
        return 0
    return int(math.ceil(time_ps / tck_ps - 1e-7))


def frequency_from_tck_ps(tck_ps: float) -> int:
    if tck_ps <= 0:
        return 0
    raw = 2_000_000.0 / tck_ps
    nearest_hundred = round(raw / 100.0) * 100
    # SPD stores tCK in coarse ps steps for some DDR5 modules (e.g. 416 ps
    # for 4800 MT/s).  Snap to the nominal data rate only when it is very
    # close, so non-standard values such as 3733 are preserved.
    if abs(raw - nearest_hundred) <= 15.0:
        return int(nearest_hundred)
    return int(round(raw))


def xmp2_voltage(byte: int) -> float:
    """XMP 2.0 voltage byte: bit7 = 1.00 V, bits 6:0 = hundredths."""
    return round((((byte >> 7) & 1) * 100 + (byte & 0x7F)) / 100.0, 2)


def ddr5_voltage(byte: int) -> float:
    """XMP 3.0 / EXPO voltage encoding used by DDR5 SPD profiles."""
    return round((((byte >> 5) & 0x07) * 100 + (byte & 0x1F) * 5) / 100.0, 2)


def factor_1000(value: int) -> float:
    return float(value) / 1000.0


def crc16_xmodem(data: bytes) -> int:
    """CRC-16/XMODEM: polynomial 0x1021, init 0, no reflection, no xorout."""
    crc = 0
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    return crc


def field(offset: int, label: str, value: Any, raw: str = "") -> dict[str, Any]:
    return {"offset": f"0x{offset:03X}", "label": label, "value": str(value), "raw": raw}


def crc_result(label: str, stored: int, calculated: int, covered: str) -> dict[str, Any]:
    if stored == 0:
        status = "not_programmed"
    elif stored == calculated:
        status = "ok"
    else:
        status = "mismatch"
    return {
        "label": label,
        "covered": covered,
        "stored": f"0x{stored:04X}",
        "calculated": f"0x{calculated:04X}",
        "status": status,
        "ok": True if status in {"ok", "not_programmed"} else False,
    }


def parse_cas_bitmap(data: bytes, offset: int, byte_count: int, base: int, step: int = 1, max_cl: int = 100) -> list[int]:
    value = 0
    for i in range(byte_count):
        if offset + i < len(data):
            value |= data[offset + i] << (8 * i)
    result: list[int] = []
    bit = 0
    while bit < byte_count * 8:
        if value & (1 << bit):
            cl = base + bit * step
            if cl <= max_cl:
                result.append(cl)
        bit += 1
    return result

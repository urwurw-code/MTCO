"""Small conversion helpers with explicit units.

Memory timings are stored in DRAM cycles unless the function name or argument
suffix says ``ns``, ``ps`` or ``us``.  ``MT/s`` is the effective data rate;
DCLK (the memory clock) is half of it for DDR3/DDR4/DDR5.
"""

from __future__ import annotations

from math import ceil


def mts_to_dclk_mhz(mts: int | float) -> float:
    return float(mts) / 2.0


def dclk_mhz_to_mts(mhz: int | float) -> int:
    return int(round(float(mhz) * 2))


def cycles_from_ns(ns: float, mts: int | float) -> int:
    """Minimum integer number of cycles that covers ``ns`` at ``mts``."""
    return int(ceil(ns * float(mts) / 2000.0 - 1e-9))


def ns_from_cycles(cycles: int | float, mts: int | float) -> float:
    return float(cycles) * 2000.0 / float(mts)


def cycles_from_ps(ps: float, mts: int | float) -> int:
    return int(ceil(ps * float(mts) / 2_000_000.0 - 1e-9))


def ns_from_cycles_at_tck(cycles: int | float, tck_ps: float) -> float:
    return float(cycles) * tck_ps / 1000.0


def ps_to_ns(ps: float) -> float:
    return float(ps) / 1000.0


def hex16(value: int) -> str:
    return f"0x{value & 0xFFFF:04X}"


def format_voltage(value: float | None) -> str:
    return "—" if value is None else f"{value:.2f} В"

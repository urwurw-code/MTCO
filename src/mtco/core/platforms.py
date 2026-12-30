"""CPU/chipset platform profiles used by the calculator and optimizer.

Profiles are *planning envelopes*, not guarantees that a particular CPU,
memory controller sample or board will run a given frequency.  Every profile
carries a source note and a limitations note.  A board may be more restrictive
than its chipset profile because of DIMM topology, BIOS or signal integrity.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any

from mtco.core.config import package_data_dir
from mtco.core.logging_config import get_logger
from mtco.core.models import CpuVendor, MemoryType

log = get_logger(__name__)


@dataclass(frozen=True)
class PlatformProfile:
    id: str
    vendor: str
    label_ru: str
    label_en: str
    cpu_regex: str
    chipset_regex: str
    memory_types: tuple[str, ...]
    socket: str = ""
    channels: int = 2
    safe_freq: dict[str, int] = field(default_factory=dict)
    typical_freq: dict[str, int] = field(default_factory=dict)
    extreme_freq: dict[str, int] = field(default_factory=dict)
    two_dpc_delta_mts: int = 0
    gear_threshold_mts: int | None = None
    gear_low: str = ""
    gear_high: str = ""
    gear_note_ru: str = ""
    gear_note_en: str = ""
    fclk_default_mhz: int | None = None
    fclk_max_mhz: int | None = None
    uclk_threshold_mts: int | None = None
    uclk_sync_mode: str = ""
    uclk_async_mode: str = ""
    notes_ru: str = ""
    notes_en: str = ""
    limitations_ru: str = ""
    limitations_en: str = ""
    sources: tuple[str, ...] = ()
    is_generic: bool = False

    def frequency_limits(self, memory_type: str, dimm_count: int, channels: int | None = None) -> tuple[int, int, int]:
        """Return planning (safe, typical, extreme) frequency ceilings."""
        mtype = MemoryType.parse(memory_type).value
        safe = int(self.safe_freq.get(mtype, 0))
        typical = int(self.typical_freq.get(mtype, safe))
        extreme = int(self.extreme_freq.get(mtype, typical))
        slots_per_channel = max(1, int(channels or self.channels or 2))
        if dimm_count > slots_per_channel and self.two_dpc_delta_mts:
            safe = max(1600, safe + self.two_dpc_delta_mts)
            typical = max(1600, typical + self.two_dpc_delta_mts)
            extreme = max(1600, extreme + self.two_dpc_delta_mts)
        return safe, typical, extreme

    def gear_for(self, frequency_mts: int) -> str:
        if not self.gear_low or self.gear_threshold_mts is None:
            return ""
        return self.gear_low if frequency_mts <= self.gear_threshold_mts else self.gear_high

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "vendor": self.vendor,
            "label_ru": self.label_ru,
            "label_en": self.label_en,
            "socket": self.socket,
            "memory_types": list(self.memory_types),
            "channels": int(self.channels or 2),
            "safe_freq": dict(self.safe_freq),
            "typical_freq": dict(self.typical_freq),
            "extreme_freq": dict(self.extreme_freq),
            "limitations_ru": self.limitations_ru,
            "limitations_en": self.limitations_en,
            "sources": list(self.sources),
        }


@lru_cache(maxsize=1)
def load_platforms() -> tuple[PlatformProfile, ...]:
    path = package_data_dir() / "platforms.json"
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:  # pragma: no cover - packaging error
        log.error("Cannot load platform profiles: %s", exc)
        return ()
    result: list[PlatformProfile] = []
    for item in raw:
        result.append(
            PlatformProfile(
                id=str(item["id"]),
                vendor=str(item.get("vendor", "Generic")),
                label_ru=str(item.get("label_ru", item["id"])),
                label_en=str(item.get("label_en", item["id"])),
                cpu_regex=str(item.get("cpu_regex", "")),
                chipset_regex=str(item.get("chipset_regex", "")),
                memory_types=tuple(item.get("memory_types", [])),
                socket=str(item.get("socket", "")),
                channels=int(item.get("channels") or 2),
                safe_freq={str(k): int(v) for k, v in item.get("safe_freq", {}).items()},
                typical_freq={str(k): int(v) for k, v in item.get("typical_freq", {}).items()},
                extreme_freq={str(k): int(v) for k, v in item.get("extreme_freq", {}).items()},
                two_dpc_delta_mts=int(item.get("two_dpc_delta_mts", 0)),
                gear_threshold_mts=item.get("gear_threshold_mts"),
                gear_low=str(item.get("gear_low", "")),
                gear_high=str(item.get("gear_high", "")),
                gear_note_ru=str(item.get("gear_note_ru", "")),
                gear_note_en=str(item.get("gear_note_en", "")),
                fclk_default_mhz=item.get("fclk_default_mhz"),
                fclk_max_mhz=item.get("fclk_max_mhz"),
                uclk_threshold_mts=item.get("uclk_threshold_mts"),
                uclk_sync_mode=str(item.get("uclk_sync_mode", "")),
                uclk_async_mode=str(item.get("uclk_async_mode", "")),
                notes_ru=str(item.get("notes_ru", "")),
                notes_en=str(item.get("notes_en", "")),
                limitations_ru=str(item.get("limitations_ru", "")),
                limitations_en=str(item.get("limitations_en", "")),
                sources=tuple(item.get("sources", [])),
                is_generic=bool(item.get("is_generic", False)),
            )
        )
    return tuple(result)


def get_platform(profile_id: str) -> PlatformProfile | None:
    for profile in load_platforms():
        if profile.id == profile_id:
            return profile
    return None


def generic_profile(memory_type: str) -> PlatformProfile | None:
    mtype = MemoryType.parse(memory_type).value
    for profile in load_platforms():
        if profile.is_generic and mtype in profile.memory_types:
            return profile
    return None


def match_platform(
    vendor: str,
    cpu_name: str,
    chipset: str,
    memory_type: str | MemoryType | None = None,
) -> PlatformProfile | None:
    """Best-effort deterministic match, preferring CPU+chipset, then chipset.

    The match is metadata for planning only.  When nothing matches, a generic
    profile for the detected memory generation is returned (and flagged).
    """
    mtype = MemoryType.parse(memory_type).value if memory_type else ""
    best: tuple[int, PlatformProfile] | None = None
    for profile in load_platforms():
        if profile.is_generic:
            continue
        if mtype and mtype not in profile.memory_types:
            continue
        if vendor and profile.vendor not in ("Generic", vendor):
            continue
        cpu_match = bool(profile.cpu_regex and re.search(profile.cpu_regex, cpu_name or "", re.I))
        chip_match = bool(profile.chipset_regex and re.search(profile.chipset_regex, chipset or "", re.I))
        score = (3 if cpu_match else 0) + (3 if chip_match else 0)
        if mtype and mtype in profile.memory_types:
            score += 1
        if score < 4:
            continue
        # Prefer more specific profiles for equal scores.
        if best is None or score > best[0]:
            best = (score, profile)
    if best:
        return best[1]
    if mtype:
        return generic_profile(mtype)
    return None

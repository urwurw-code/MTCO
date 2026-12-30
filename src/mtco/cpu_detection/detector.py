"""Classify Intel/AMD CPUs for the timing engine.

Data comes from Win32_Processor and the CPU registry key.  Socket/support
columns are *platform metadata inferred from the CPU generation*, because
Windows does not expose the package or the IMC capability set directly.
"""

from __future__ import annotations

import re
from functools import lru_cache
from typing import Any

from mtco.core.models import Confidence, CpuInfo, CpuVendor

_IDENT_RE = re.compile(r"Family\s+(\d+)\s+Model\s+(\d+)\s+Stepping\s+(\d+)", re.I)


@lru_cache(maxsize=1)
def _cpu_catalog():
    try:
        from mtco.cpu_database import CpuDatabase
        return CpuDatabase()
    except Exception:
        return None


def _apply_cpu_catalog(info: CpuInfo) -> None:
    """Enrich/replace missing identification from the curated CPU catalog."""
    catalog = _cpu_catalog()
    entry = catalog.match(info.name) if catalog is not None else None
    if entry is None:
        return
    if entry.memory_channels:
        info.memory_channels = int(entry.memory_channels)
    if entry.platform and (not info.platform or "не классифицировано" in info.generation):
        info.platform = entry.platform
        info.socket = entry.platform
    if entry.family and (not info.generation or "не классифицировано" in info.generation):
        info.generation = entry.family
    if entry.memory_types and not info.memory_types_supported:
        info.memory_types_supported = list(entry.memory_types)
    if entry.max_memory_mts:
        info.max_memory_speed_mts = max(entry.max_memory_mts.values())
    info.source = info.source + " + CPU catalog"

# family 6 model -> (generation label, socket/platform, memory types, IMC label)
_INTEL_DESKTOP: dict[int, tuple[str, str, tuple[str, ...], str]] = {
    0x1A: ("1st Gen (Nehalem/Bloomfield)", "LGA1366", ("DDR3",), "Intel IMC (Nehalem, DDR3)"),
    0x1E: ("1st Gen (Lynnfield)", "LGA1156", ("DDR3",), "Intel IMC (Lynnfield, DDR3)"),
    0x25: ("1st Gen (Clarkdale)", "LGA1156", ("DDR3",), "Intel IMC (Clarkdale, DDR3)"),
    0x2C: ("1st/2nd Gen (Gulftown/Westmere)", "LGA1366", ("DDR3",), "Intel IMC (Westmere, DDR3)"),
    0x2A: ("2nd Gen (Sandy Bridge)", "LGA1155", ("DDR3",), "Intel IMC (Sandy Bridge, DDR3)"),
    0x2D: ("2nd Gen (Sandy Bridge-E)", "LGA2011", ("DDR3",), "Intel IMC (Sandy Bridge-E, DDR3)"),
    0x3A: ("3rd Gen (Ivy Bridge)", "LGA1155", ("DDR3",), "Intel IMC (Ivy Bridge, DDR3)"),
    0x3C: ("4th Gen (Haswell)", "LGA1150", ("DDR3",), "Intel IMC (Haswell, DDR3)"),
    0x3E: ("3rd Gen (Ivy Bridge-E)", "LGA2011", ("DDR3",), "Intel IMC (Ivy Bridge-E, DDR3)"),
    0x3F: ("4th Gen (Haswell-E)", "LGA2011-3", ("DDR4",), "Intel IMC (Haswell-E, DDR4)"),
    0x4F: ("5th Gen (Broadwell-EP)", "LGA2011-3", ("DDR4",), "Intel IMC (Broadwell-EP, DDR4)"),
    0x45: ("4th Gen (Haswell ULT)", "Mobile", ("DDR3", "LPDDR3"), "Intel IMC (Haswell ULT)"),
    0x46: ("4th Gen (Haswell GT3)", "Mobile", ("DDR3", "LPDDR3"), "Intel IMC (Haswell)"),
    0x47: ("5th Gen (Broadwell-H)", "LGA1150", ("DDR3",), "Intel IMC (Broadwell, DDR3)"),
    0x56: ("5th Gen (Broadwell-DE)", "LGA2011-3", ("DDR4",), "Intel IMC (Broadwell-DE)"),
    0x54: ("Skylake-X/W", "LGA2066", ("DDR4",), "Intel IMC (Skylake-X/W, DDR4)"),
    0x55: ("Cascade Lake-X/W", "LGA2066", ("DDR4",), "Intel IMC (Cascade Lake-X/W, DDR4)"),
    0x5E: ("6th/7th Gen (Skylake/Kaby Lake)", "LGA1151", ("DDR4", "DDR3L"), "Intel IMC (Skylake/Kaby Lake)"),
    0x8E: ("7th/8th Gen (Kaby Lake/Coffee Lake)", "LGA1151", ("DDR4",), "Intel IMC (Coffee Lake)"),
    0x9E: ("8th/9th Gen (Coffee Lake)", "LGA1151", ("DDR4",), "Intel IMC (Coffee Lake Refresh)"),
    0xA5: ("10th Gen (Comet Lake)", "LGA1200", ("DDR4",), "Intel IMC (Comet Lake)"),
    0xA6: ("10th Gen (Comet Lake-H)", "Mobile", ("DDR4",), "Intel IMC (Comet Lake-H)"),
    0xA7: ("11th Gen (Rocket Lake)", "LGA1200", ("DDR4",), "Intel IMC (Rocket Lake)"),
    0x97: ("12th Gen (Alder Lake)", "LGA1700", ("DDR4", "DDR5"), "Intel IMC (Alder Lake)"),
    0x9A: ("12th Gen (Alder Lake-P)", "Mobile", ("DDR4", "DDR5", "LPDDR4X", "LPDDR5"), "Intel IMC (Alder Lake-P)"),
    0xB7: ("13th Gen (Raptor Lake-P)", "Mobile", ("DDR4", "DDR5", "LPDDR5"), "Intel IMC (Raptor Lake-P)"),
    0xBA: ("13th Gen (Raptor Lake)", "LGA1700", ("DDR4", "DDR5"), "Intel IMC (Raptor Lake)"),
    0xBF: ("14th Gen (Raptor Lake Refresh)", "LGA1700", ("DDR4", "DDR5"), "Intel IMC (Raptor Lake Refresh)"),
    0xAA: ("Core Ultra Series 1 (Meteor Lake)", "Mobile", ("DDR5", "LPDDR5X"), "Intel IMC (Meteor Lake)"),
    0xAC: ("Core Ultra 200 (Arrow Lake)", "LGA1851", ("DDR5",), "Intel IMC (Arrow Lake)"),
}

_INTEL_JEDEC: dict[str, dict[str, int]] = {
    "LGA1366": {"DDR3": 1333},
    "LGA1156": {"DDR3": 1333},
    "LGA2011": {"DDR3": 1600},
    "LGA2066": {"DDR4": 2666},
    "LGA1700-DDR5-12": {"DDR5": 4800},
    "LGA1700-DDR5-13": {"DDR5": 5600},
    "LGA1700-DDR5-14": {"DDR5": 5600},
    "LGA1700-DDR4": {"DDR4": 3200},
    "LGA1200": {"DDR4": 3200},
    "LGA1151": {"DDR4": 2666},
    "LGA1150": {"DDR3": 1600},
    "LGA1155": {"DDR3": 1600},
    "LGA2011-3": {"DDR4": 2133},
}


def parse_identifier(text: str) -> tuple[str, int | None, int | None, int | None]:
    """Parse 'GenuineIntel Family 6 Model 151 Stepping 2'."""
    source = str(text or "")
    vendor = "Intel" if "GenuineIntel" in source or "Intel" in source else ("AMD" if "AuthenticAMD" in source else "")
    match = _IDENT_RE.search(source)
    if not match:
        return vendor, None, None, None
    return vendor, int(match.group(1)), int(match.group(2)), int(match.group(3))


def _amd_generation(name: str) -> tuple[str, str, tuple[str, ...], str, str, int | None]:
    """Return generation, platform, memory types, IMC, Zen label and channels."""
    lower = name.lower()
    if "threadripper" in lower:
        pro = bool(re.search(r"threadripper\s+pro", lower))
        match = re.search(r"threadripper(?:\s+pro)?\s+(\d{4})", lower)
        model = int(match.group(1)) if match else 0
        first = model // 1000 if model else 0
        zen = {1: "Zen", 2: "Zen+", 3: "Zen 2", 5: "Zen 3", 7: "Zen 4", 9: "Zen 5"}.get(first, "—")
        if first in (1, 2):
            return ("Ryzen Threadripper 1000/2000", "TR4", ("DDR4",), "AMD IMC (TR4, 4 channels)", zen, 4)
        if first == 3:
            if pro:
                return ("Threadripper PRO 3000WX", "sWRX8", ("DDR4",), "AMD IMC (sWRX8, 8 channels)", zen, 8)
            return ("Ryzen Threadripper 3000", "sTRX4", ("DDR4",), "AMD IMC (sTRX4, 4 channels)", zen, 4)
        if first == 5:
            return ("Threadripper PRO 5000WX", "sWRX8", ("DDR4",), "AMD IMC (sWRX8, 8 channels)", zen, 8)
        if first == 7:
            if pro:
                return ("Threadripper PRO 7000WX", "sTR5", ("DDR5",), "AMD IMC (sTR5, 8 channels)", zen, 8)
            return ("Threadripper 7000", "sTR5", ("DDR5",), "AMD IMC (sTR5, 4 channels)", zen, 4)
        if first == 9:
            if pro:
                return ("Threadripper PRO 9000WX", "sTR5", ("DDR5",), "AMD IMC (sTR5, 8 channels)", zen, 8)
            return ("Threadripper 9000", "sTR5", ("DDR5",), "AMD IMC (sTR5, 4 channels)", zen, 4)
        return ("Ryzen Threadripper", "", ("DDR4", "DDR5"), "AMD IMC (Threadripper)", zen, None)
    match = re.search(r"(?<!\d)([1-9])\d{3}(?:X3D|XT|X|GT|GE|G|F|HX|HS|U|H)?\b", name, re.I)
    if match and "ryzen" in lower:
        first = match.group(1)
        if first in {"7", "8", "9"}:
            zen = {"7": "Zen 4", "8": "Zen 4 / Zen 5 APU", "9": "Zen 5"}.get(first, "Zen 4/5")
            generation = f"Ryzen {first}000 ({zen})"
            return generation, "AM5", ("DDR5",), "AMD IMC + Infinity Fabric (AM5)", zen, 2
        zen = {"1": "Zen", "2": "Zen+", "3": "Zen 2", "4": "Zen 3 (APU)", "5": "Zen 3 / Zen 3+"}.get(first, "Zen")
        generation = f"Ryzen {first}000 ({zen})"
        # A secondary match is not needed: four-digit Ryzen model numbers
        # (including X3D/X/XT/G suffixes) determine the generation.
        return generation, "AM4", ("DDR4",), "AMD IMC + Infinity Fabric (AM4)", zen, 2
    if "Athlon" in name:
        return "Athlon", "AM4", ("DDR4",), "AMD IMC + Infinity Fabric (AM4)", "—", 2
    return "AMD (не классифицировано)", "", (), "AMD IMC (не определено)", "—", None


def _intel_generation_from_name(name: str) -> tuple[str, str, tuple[str, ...], str] | None:
    match = re.search(r"(12th|13th|14th) Gen", name, re.I)
    if match:
        number = match.group(1).lower()
        if number == "12th":
            return ("12th Gen (Alder Lake)", "LGA1700", ("DDR4", "DDR5"), "Intel IMC (Alder Lake)")
        if number == "13th":
            return ("13th Gen (Raptor Lake)", "LGA1700", ("DDR4", "DDR5"), "Intel IMC (Raptor Lake)")
        return ("14th Gen (Raptor Lake Refresh)", "LGA1700", ("DDR4", "DDR5"), "Intel IMC (Raptor Lake Refresh)")
    if re.search(r"Core(?:\(TM\)|™)?\s+Ultra\s+(?:7|9|5)\s+2\d{2}", name, re.I):
        return ("Core Ultra 200 (Arrow Lake)", "LGA1851", ("DDR5",), "Intel IMC (Arrow Lake)")
    return None


def classify_cpu(
    name: str,
    vendor_text: str,
    registry_identifier: str = "",
    cores: int | None = None,
    threads: int | None = None,
) -> CpuInfo:
    vendor_from_text = "Intel" if "Intel" in vendor_text or "GenuineIntel" in vendor_text else ("AMD" if "AMD" in vendor_text or "AuthenticAMD" in vendor_text else "")
    vendor_code, family, model, stepping = parse_identifier(registry_identifier)
    vendor = vendor_from_text or vendor_code or "Other"
    info = CpuInfo(
        vendor=vendor if vendor in {"Intel", "AMD"} else "Other",
        name=name.strip() or "Unknown CPU",
        family=family,
        model=model,
        stepping=stepping,
        cores=cores,
        threads=threads,
        source="WMI Win32_Processor + registry CentralProcessor",
        confidence=Confidence.HIGH.value if family is not None else Confidence.MEDIUM.value,
    )
    types: tuple[str, ...] = ()
    max_speed: int | None = None
    if vendor == "Intel":
        entry = _INTEL_DESKTOP.get(model) if model is not None and family == 6 else None
        if entry is None:
            entry = _intel_generation_from_name(name)
        if entry:
            info.generation, info.platform, types, info.imc = entry
            info.memory_types_supported = list(types)
            info.socket = info.platform
            info.memory_channels = {
                "LGA1366": 3, "LGA2011": 4, "LGA2011-3": 4, "LGA2066": 4,
            }.get(info.platform, 2)
            # Generation-aware JEDEC speed metadata.
            if info.platform == "LGA1700":
                if "DDR5" in types:
                    max_speed = 4800 if "12th" in info.generation else 5600
                elif "DDR4" in types:
                    max_speed = 3200
            elif info.platform in _INTEL_JEDEC:
                max_speed = _INTEL_JEDEC[info.platform].get("DDR4") if "DDR4" in types else _INTEL_JEDEC[info.platform].get("DDR3")
        else:
            info.generation = "Intel Core (поколение не классифицировано)"
            info.imc = "Intel IMC (поколение не классифицировано)"
            info.notes = "Поколение не распознано; калькулятор использует универсальный профиль."
    elif vendor == "AMD":
        generation, platform, types, imc, zen, channels = _amd_generation(info.name)
        info.generation = generation
        info.platform = platform
        info.socket = platform
        info.memory_types_supported = list(types)
        info.memory_channels = channels
        info.imc = imc
        info.notes = f"Архитектура ядра: {zen}." if zen != "—" else ""
        if platform == "AM4":
            max_speed = 3200 if ("Zen 3" in zen) else (2933 if "Zen 2" in zen else 2667)
        elif platform == "AM5":
            max_speed = 5200 if "Zen 4" in zen else 5600
        elif platform == "TR4":
            max_speed = 2933
        elif platform in {"sTRX4", "sWRX8"}:
            max_speed = 3200
        elif platform == "sTR5":
            max_speed = 5200
    else:
        info.generation = "Не классифицировано"
        info.imc = "Не определено"
    info.max_memory_speed_mts = max_speed
    _apply_cpu_catalog(info)
    return info


class CpuDetector:
    """Thin wrapper kept for symmetry with the other detection modules."""

    def detect(self, processor: dict[str, Any], registry: dict[str, Any] | None = None) -> CpuInfo:
        registry = registry or {}
        name = str(processor.get("Name") or registry.get("ProcessorNameString") or "Unknown CPU").strip()
        vendor = str(processor.get("Manufacturer") or registry.get("VendorIdentifier") or "")
        try:
            cores = int(processor.get("NumberOfCores")) if processor.get("NumberOfCores") is not None else None
        except (TypeError, ValueError):
            cores = None
        try:
            threads = int(processor.get("NumberOfLogicalProcessors")) if processor.get("NumberOfLogicalProcessors") is not None else None
        except (TypeError, ValueError):
            threads = None
        return classify_cpu(name, vendor, str(registry.get("Identifier") or ""), cores, threads)

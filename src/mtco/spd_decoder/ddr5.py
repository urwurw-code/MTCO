"""DDR5 SPD decoder (JESD400-5B base blocks + XMP 3.0 + AMD EXPO).

XMP 3.0 and EXPO are vendor extensions and are not part of the public JEDEC
standard.  The offsets below follow the layouts used by the open-source
DDRXMPEditor project (edlf/DDRXMPEditor).  Unsupported or inconsistent
profiles are skipped, never invented.
"""

from __future__ import annotations

import math
from typing import Any

from mtco.core.models import MemoryType
from mtco.spd_decoder import common
from mtco.spd_decoder.jep106 import manufacturer_from_bytes, manufacturer_id_text
from mtco.spd_decoder.models import SpdModule, SpdProfile

_MODULE_TYPES = {
    1: "RDIMM", 2: "UDIMM", 3: "SO-DIMM", 4: "LRDIMM", 5: "CUDIMM",
    6: "CSODIMM", 7: "MRDIMM", 8: "CAMM2", 10: "DDIMM", 11: "Solder-down",
}
_DENSITY_GB = {1: 4, 2: 8, 3: 12, 4: 16, 5: 24, 6: 32, 7: 48, 8: 64}
_DIES_PER_PACKAGE = {0: 1, 2: 2, 3: 4, 4: 8, 5: 16}
_IO_WIDTH = {0: 4, 1: 8, 2: 16, 3: 32}
_BUS_WIDTH = {0: 8, 1: 16, 2: 32, 3: 64}
_DTYPE_VALUES = {
    "vdd_v": 1.10, "vddq_v": 1.10, "vpp_v": 1.80,
}

XMP_HEADER_OFFSET = 0x280
XMP_PROFILE_OFFSETS = (0x2C0, 0x300, 0x340, 0x380, 0x3C0)
XMP_PROFILE_SIZE = 0x40
EXPO_OFFSET = 0x340
EXPO_PROFILE_OFFSET = EXPO_OFFSET + 0x0A
EXPO_PROFILE_SIZE = 0x28


def _date(data: bytes) -> str:
    year_byte, week_byte = data[515], data[516]
    if year_byte in (0, 0xFF) and week_byte in (0, 0xFF):
        return ""
    year, week = common.bcd(year_byte), common.bcd(week_byte)
    if not (0 <= week <= 53):
        return f"0x{year_byte:02X}{week_byte:02X}"
    return f"20{year:02d}-W{week:02d}"


def _cl_even_bitmap(data: bytes, offset: int) -> list[int]:
    return common.parse_cas_bitmap(data, offset, 5, 20, 2, max_cl=98)


def _voltage_dict(vdd: float, vddq: float, vpp: float, warnings: list[str], label: str) -> dict[str, float]:
    result: dict[str, float] = {}
    if 0.8 <= vdd <= 2.0:
        result["vdd_v"] = vdd
    if 0.8 <= vddq <= 2.0:
        result["vddq_v"] = vddq
    if 1.2 <= vpp <= 2.5:
        result["vpp_v"] = vpp
    if not result:
        warnings.append(f"{label}: напряжения профиля вне правдоподобного диапазона; значения не показаны.")
    return result


def decode(data: bytes) -> SpdModule:
    if len(data) < 512:
        raise ValueError("DDR5 SPD is too short")
    module = SpdModule(memory_type=MemoryType.DDR5.value)
    warnings = module.warnings
    fields = module.raw_fields

    module.spd_revision = common.revision_text(data[1])
    module.module_type_code = data[3] & 0x0F
    module.module_type = _MODULE_TYPES.get(module.module_type_code, f"Reserved (0x{module.module_type_code:02X})")
    fields += [
        common.field(0, "Bytes used / device size", f"0x{data[0]:02X} (DDR5 SPD, 1024 bytes common)", f"0x{data[0]:02X}"),
        common.field(1, "SPD revision", module.spd_revision, f"0x{data[1]:02X}"),
        common.field(2, "DRAM device type", "DDR5 SDRAM", f"0x{data[2]:02X}"),
        common.field(3, "Module type", module.module_type, f"0x{data[3]:02X}"),
    ]

    density_code = data[4] & 0x1F
    density_gb = _DENSITY_GB.get(density_code)
    die_code = (data[4] >> 5) & 0x07
    dice = _DIES_PER_PACKAGE.get(die_code, 0)
    io_width = _IO_WIDTH.get((data[6] >> 5) & 0x07)
    module.density_gb = float(density_gb) if density_gb else None
    module.device_width = io_width
    org = data[234] if len(data) > 234 else 0
    symmetry = (org >> 6) & 0x01
    module.rank_count = ((org >> 3) & 0x07) + 1
    bus = data[235] if len(data) > 235 else 0
    module.bus_width = _BUS_WIDTH.get(bus & 0x07)
    channel_code = (bus >> 5) & 0x03
    module.channels = 1 if channel_code == 0 else 2
    module.rank_mix = "asymmetrical" if symmetry else "symmetrical"  # type: ignore[attr-defined]
    module.package_type = "Monolithic" if dice == 1 else (f"{dice}-die package" if dice else "Unknown/stacked")
    module.nominal_voltage_v = 1.1
    fields += [
        common.field(4, "First SDRAM density and package", f"{density_gb or '?'} Gb, {dice or '?'} die/package", f"0x{data[4]:02X}"),
        common.field(6, "First SDRAM I/O width", f"x{io_width or '?'}", f"0x{data[6]:02X}"),
        common.field(16, "VDD (base, nominal 1.1 V class)", f"0x{data[16]:02X} (raw, JEDEC nominal 1.1 V)", f"0x{data[16]:02X}"),
        common.field(17, "VDDQ (base, nominal 1.1 V class)", f"0x{data[17]:02X} (raw, JEDEC nominal 1.1 V)", f"0x{data[17]:02X}"),
        common.field(234, "Module organization", f"{module.rank_count}R, {module.rank_mix}", f"0x{org:02X}"),
        common.field(235, "Memory channel bus width", f"{module.channels} ch × {module.bus_width or '?'}-bit", f"0x{bus:02X}"),
    ]
    if symmetry:
        warnings.append("DDR5 SPD сообщает асимметричную организацию рангов; расчёт объёма по упрощённой формуле может быть неточным.")
    if density_gb and dice and io_width and module.bus_width and module.channels:
        module.capacity_gb = round(
            module.channels * module.bus_width / io_width * dice * density_gb * module.rank_count / 8.0, 2
        )
        module.capacity_gib = round(module.capacity_gb * 1_000_000_000 / (1024 ** 3), 2)
    else:
        warnings.append("Плотность/организация DDR5 не распознаны; объём модуля не рассчитан.")

    # Base configuration timings (picoseconds, little-endian).
    tck_min_ps = float(common.u16(data, 20))
    tck_max_ps = float(common.u16(data, 22))
    module.tck_min_ps = tck_min_ps
    module.tck_max_ps = tck_max_ps
    if tck_min_ps <= 0:
        warnings.append("tCKAVGmin равен нулю — JEDEC-профиль DDR5 не рассчитан.")
        module.raw_fields = fields
        return _finish(module, data)
    frequency = common.frequency_from_tck_ps(tck_min_ps)
    cas = _cl_even_bitmap(data, 24)
    module.cas_supported = cas
    taa = float(common.u16(data, 30))
    trcd = float(common.u16(data, 32))
    trp = float(common.u16(data, 34))
    tras = float(common.u16(data, 36))
    trc = float(common.u16(data, 38))
    twr = float(common.u16(data, 40))
    # JESD400-5 stores tRFC1/tRFC2/tRFCSB in the base table in nanoseconds
    # (unlike tAA/tRCD/... which are picoseconds).
    trfc1_ns = float(common.u16(data, 42))
    trfc2_ns = float(common.u16(data, 44))
    trfcsb_ns = float(common.u16(data, 46))
    trfc1 = trfc1_ns * 1000.0
    trfc2 = trfc2_ns * 1000.0
    trfcsb = trfcsb_ns * 1000.0
    needed_cl = int(math.ceil(taa / tck_min_ps - 1e-7)) if taa > 0 else 0
    chosen_cl = next((cl for cl in cas if cl >= needed_cl), None)
    if chosen_cl is None:
        chosen_cl = needed_cl
        if cas:
            warnings.append(f"Поддерживаемые CAS DDR5 не покрывают требуемый CL={needed_cl}; показан расчётный CL.")
    timings: dict[str, int] = {
        "tCL": int(chosen_cl),
        "tRCD": common.cycles(trcd, tck_min_ps),
        "tRP": common.cycles(trp, tck_min_ps),
        "tRAS": common.cycles(tras, tck_min_ps),
        "tRC": common.cycles(trc, tck_min_ps),
        "tWR": common.cycles(twr, tck_min_ps),
        "tRFC": common.cycles(trfc1, tck_min_ps),
        "tRFC2": common.cycles(trfc2, tck_min_ps),
        "tRFCsb": common.cycles(trfcsb, tck_min_ps),
    }
    timings = {k: v for k, v in timings.items() if v > 0}
    base_profile = SpdProfile(
        name="JEDEC (SPD base)",
        kind="JEDEC",
        index=1,
        version=module.spd_revision,
        frequency_mts=frequency,
        timings=timings,
        voltages=dict(_DTYPE_VALUES),
        cas_latencies=cas,
        notes=[
            "Профиль рассчитан из picosecond-полей JEDEC-таблицы SPD. tREFI и часть вторичных таймингов "
            "в базовых блоках не задаются и здесь не выдумываются."
        ],
        source_offsets={
            "tCKAVGmin": "20–21", "tAA": "30–31", "tRCD": "32–33", "tRP": "34–35",
            "tRAS": "36–37", "tRC": "38–39", "tWR": "40–41", "tRFC1/2/SB": "42–47",
        },
    )
    module.profiles.append(base_profile)

    fields += [
        common.field(20, "tCKAVGmin", f"{tck_min_ps:.0f} ps → {frequency} MT/s"),
        common.field(22, "tCKAVGmax", f"{tck_max_ps:.0f} ps"),
        common.field(24, "Supported CAS latencies", ", ".join(map(str, cas)) or "—"),
        common.field(30, "tAAmin", f"{taa:.0f} ps → CL={needed_cl}"),
        common.field(32, "tRCDmin", f"{trcd:.0f} ps"),
        common.field(34, "tRPmin", f"{trp:.0f} ps"),
        common.field(36, "tRASmin", f"{tras:.0f} ps"),
        common.field(38, "tRCmin", f"{trc:.0f} ps"),
        common.field(40, "tWRmin", f"{twr:.0f} ps"),
        common.field(42, "tRFC1min", f"{trfc1_ns:.0f} ns"),
        common.field(44, "tRFC2min", f"{trfc2_ns:.0f} ns"),
        common.field(46, "tRFCsb min", f"{trfcsb_ns:.0f} ns"),
    ]

    # Page 4 (bytes 512..) — manufacturing information.
    module.module_manufacturer_id = manufacturer_id_text(data[512], data[513])
    module.module_manufacturer = manufacturer_from_bytes(data[512], data[513])
    location = data[514]
    module.manufacturing_location = chr(location) if 0x20 <= location <= 0x7E else f"0x{location:02X}"
    module.manufacturing_date = _date(data)
    module.serial_number = common.hex_bytes(data, 517, 4)
    module.part_number = common.ascii_text(data, 521, 30)
    rev_byte = data[551]
    module.module_revision = common.revision_text(rev_byte) if rev_byte not in (0x00, 0xFF) and (rev_byte >> 4) <= 9 and (rev_byte & 0x0F) <= 9 else f"0x{rev_byte:02X}"
    module.dram_manufacturer_id = manufacturer_id_text(data[552], data[553])
    module.dram_manufacturer = manufacturer_from_bytes(data[552], data[553])
    step = data[554] if len(data) > 554 else 0
    module.dram_stepping = f"0x{step:02X}" if step not in (0x00, 0xFF) else ""
    module.dram_revision = chr(step) if 0x21 <= step <= 0x7A else ""
    fields += [
        common.field(512, "Module manufacturer ID", f"{module.module_manufacturer} ({module.module_manufacturer_id})", f"0x{data[512]:02X} 0x{data[513]:02X}"),
        common.field(514, "Manufacturing location", module.manufacturing_location, f"0x{location:02X}"),
        common.field(515, "Manufacturing date", module.manufacturing_date or "не задана", f"0x{data[515]:02X} 0x{data[516]:02X}"),
        common.field(517, "Module serial number", module.serial_number or "—"),
        common.field(521, "Module part number", module.part_number or "—"),
        common.field(551, "Module revision", module.module_revision, f"0x{rev_byte:02X}"),
        common.field(552, "DRAM manufacturer ID", f"{module.dram_manufacturer} ({module.dram_manufacturer_id})", f"0x{data[552]:02X} 0x{data[553]:02X}"),
        common.field(554, "DRAM stepping", (module.dram_stepping + (f" ('{module.dram_revision}')" if module.dram_revision else "")) if module.dram_stepping else "не задан", f"0x{step:02X}"),
    ]

    # CRC for base blocks (bytes 0..509, stored at 510..511).
    stored = common.u16(data, 510) if len(data) >= 512 else 0
    module.crc_checks.append(common.crc_result("CRC DDR5 base blocks (0–509)", stored, common.crc16_xmodem(data[0:510]), "0..509"))
    for check in module.crc_checks:
        if check["status"] == "mismatch":
            warnings.append("CRC DDR5 не совпадает: дамп может быть повреждён или модифицирован без пересчёта CRC.")

    # XMP 3.0 (header at 0x280, profiles at 0x2C0, 0x300, 0x340, ...).
    xmp_present = len(data) >= XMP_HEADER_OFFSET + 64 and data[XMP_HEADER_OFFSET] == 0x0C and data[XMP_HEADER_OFFSET + 1] == 0x4A and data[XMP_HEADER_OFFSET + 2] == 0x30
    expo_present = len(data) >= EXPO_OFFSET + 4 and data[EXPO_OFFSET:EXPO_OFFSET + 4] == b"EXPO"
    if xmp_present:
        header = data[XMP_HEADER_OFFSET:XMP_HEADER_OFFSET + 64]
        enabled = header[3]
        module.xmp_version = "3.0"
        header_crc = common.u16(header, 62)
        calc_crc = common.crc16_xmodem(header[:62])
        module.crc_checks.append(common.crc_result("CRC XMP 3.0 header", header_crc, calc_crc, "640..701"))
        names = [common.ascii_text(header, 14 + i * 16, 16) for i in range(3)]
        for index, (base, profile_name) in enumerate(zip(XMP_PROFILE_OFFSETS[:3], names), start=1):
            if not (enabled & (1 << (index - 1))):
                continue
            if index == 3 and expo_present:
                warnings.append("XMP 3.0 профиль 3 и блок EXPO занимают один диапазон SPD; показан EXPO, XMP-профиль 3 не декодируется.")
                continue
            if base + XMP_PROFILE_SIZE > len(data):
                warnings.append(f"XMP 3.0 профиль {index} обрезан в дампе.")
                continue
            if not any(data[base:base + XMP_PROFILE_SIZE]):
                continue  # enabled slot with an empty profile is common in the wild
            profile = _decode_xmp3(data, base, index, profile_name or f"XMP 3.0 Profile {index}", warnings)
            if profile:
                module.profiles.append(profile)
        if enabled & 0x18:
            warnings.append("XMP 3.0 user profiles 4–5 присутствуют в SPD, но не декодируются: их формат не нужен калькулятору таймингов.")
    elif len(data) >= XMP_HEADER_OFFSET + 64:
        fields.append(common.field(0x280, "XMP 3.0 header", "не найден (нет 0x0C 0x4A 0x30)"))

    # AMD EXPO block (0x340, two 40-byte profiles).
    if expo_present:
        module.expo_version = _revision_text(data[EXPO_OFFSET + 4])
        enabled = data[EXPO_OFFSET + 5]
        for index in range(2):
            if not (enabled & (1 << index)):
                continue
            base = EXPO_PROFILE_OFFSET + index * EXPO_PROFILE_SIZE
            if base + EXPO_PROFILE_SIZE > len(data):
                warnings.append(f"Профиль EXPO {index + 1} обрезан в дампе.")
                continue
            if not any(data[base:base + EXPO_PROFILE_SIZE]):
                continue  # enabled slot with an empty profile
            profile = _decode_expo(data, base, index + 1, module.expo_version, warnings)
            if profile:
                module.profiles.append(profile)
        if len(data) >= EXPO_OFFSET + 0x80:
            stored_expo = common.u16(data, EXPO_OFFSET + 0x7E)
            module.crc_checks.append(common.crc_result("CRC блока EXPO", stored_expo, common.crc16_xmodem(data[EXPO_OFFSET:EXPO_OFFSET + 0x7E]), "832..957"))
    module.raw_fields = fields
    return _finish(module, data)


def _finish(module: SpdModule, data: bytes) -> SpdModule:
    if len(data) < 1024:
        module.warnings.append(f"Файл содержит {len(data)} байт; полный SPD DDR5 — 1024 байта. Страницы 4+ могут быть недоступны.")
    module.confidence = "high" if all(c.get("ok", True) for c in module.crc_checks) and module.base_profile else "medium"
    module.thermal_sensor = False
    return module


def _revision_text(value: int) -> str:
    return f"{common.bcd(value >> 4)}.{common.bcd(value & 0x0F)}" if value not in (0, 0xFF) else ""


def _decode_xmp3(data: bytes, base: int, number: int, name: str, warnings: list[str]) -> SpdProfile | None:
    profile = data[base:base + XMP_PROFILE_SIZE]
    tck_ps = float(common.u16(profile, 5))
    if not (150.0 <= tck_ps <= 5000.0):
        warnings.append(f"XMP 3.0 профиль {number}: некорректный tCK ({tck_ps:.0f} пс), пропущен.")
        return None
    frequency = common.frequency_from_tck_ps(tck_ps)
    cas = _cl_even_bitmap(profile, 7)
    taa = float(common.u16(profile, 13))
    needed_cl = int(math.ceil(taa / tck_ps - 1e-7)) if taa > 0 else 0
    chosen_cl = next((cl for cl in cas if cl >= needed_cl), needed_cl)
    timings: dict[str, int] = {}

    def add_ps(key: str, offset: int) -> None:
        value = common.u16(profile, offset)
        if value > 0:
            timings[key] = common.cycles(float(value), tck_ps)

    def add_ns(key: str, offset: int) -> None:
        value = common.u16(profile, offset)
        if value > 0:
            timings[key] = common.cycles(float(value) * 1000.0, tck_ps)

    timings["tCL"] = int(chosen_cl)
    add_ps("tRCD", 15)
    add_ps("tRP", 17)
    add_ps("tRAS", 19)
    add_ps("tRC", 21)
    add_ps("tWR", 23)
    add_ns("tRFC", 25)
    add_ns("tRFC2", 27)
    add_ns("tRFCsb", 29)
    add_ps("tRRD_L", 31)
    add_ps("tCCD_L", 46)
    add_ps("tWTR_L", 40)
    add_ps("tWTR_S", 43)
    add_ps("tRTP", 49)
    add_ps("tFAW", 52)
    timings = {k: v for k, v in timings.items() if v > 0}
    if not all(key in timings for key in ("tCL", "tRCD", "tRP", "tRAS")):
        warnings.append(f"XMP 3.0 профиль {number}: нет обязательных первичных таймингов; профиль пропущен.")
        return None
    vdd = common.ddr5_voltage(profile[1])
    vddq = common.ddr5_voltage(profile[2])
    vpp = common.ddr5_voltage(profile[0])
    voltages = _voltage_dict(vdd, vddq, vpp, warnings, f"XMP 3.0 профиль {number}")
    checksum = common.u16(profile, 62)
    checksum_ok = (checksum == 0) or (checksum == common.crc16_xmodem(profile[:62]))
    notes = ["XMP 3.0 — профиль производителя; значения считаны из SPD, а не измерены."]
    if checksum not in (0, common.crc16_xmodem(profile[:62])):
        notes.append("CRC профиля XMP 3.0 не совпадает с расчётным; значения могут быть недостоверны.")
    return SpdProfile(
        name=name,
        kind="XMP",
        index=number,
        version="3.0",
        frequency_mts=frequency,
        timings=timings,
        voltages=voltages,
        command_rate={1: "1N", 2: "2N", 3: "3N"}.get(profile[60] & 0x0F, ""),
        cas_latencies=cas,
        notes=notes,
        source_offsets={"base": f"0x{base:03X}", "tCK": f"0x{base + 5:03X}", "tAA": f"0x{base + 13:03X}", "VDD": f"0x{base + 1:03X}", "VDDQ": f"0x{base + 2:03X}"},
        checksum_ok=checksum_ok if checksum else None,
    )


def _decode_expo(data: bytes, base: int, number: int, version: str, warnings: list[str]) -> SpdProfile | None:
    profile = data[base:base + EXPO_PROFILE_SIZE]
    tck_ps = float(common.u16(profile, 4))
    if not (150.0 <= tck_ps <= 5000.0):
        warnings.append(f"EXPO профиль {number}: некорректный tCK ({tck_ps:.0f} пс), пропущен.")
        return None
    frequency = common.frequency_from_tck_ps(tck_ps)
    timings: dict[str, int] = {}

    def add_ps(key: str, offset: int) -> None:
        value = common.u16(profile, offset)
        if value > 0:
            timings[key] = common.cycles(float(value), tck_ps)

    def add_ns(key: str, offset: int) -> None:
        value = common.u16(profile, offset)
        if value > 0:
            timings[key] = common.cycles(float(value) * 1000.0, tck_ps)

    taa = common.u16(profile, 6)
    timings["tCL"] = int(math.ceil(taa / tck_ps - 1e-7)) if taa > 0 else 0
    add_ps("tRCD", 8)
    add_ps("tRP", 10)
    add_ps("tRAS", 12)
    add_ps("tRC", 14)
    add_ps("tWR", 16)
    add_ns("tRFC", 18)
    add_ns("tRFC2", 20)
    add_ns("tRFCsb", 22)
    add_ps("tRRD_L", 24)
    add_ps("tCCD_L", 26)
    add_ps("tFAW", 32)
    add_ps("tWTR_L", 34)
    add_ps("tWTR_S", 36)
    add_ps("tRTP", 38)
    timings = {k: v for k, v in timings.items() if v > 0}
    if not all(key in timings for key in ("tCL", "tRCD", "tRP", "tRAS")):
        warnings.append(f"EXPO профиль {number}: нет обязательных первичных таймингов; профиль пропущен.")
        return None
    vdd = common.ddr5_voltage(profile[0])
    vddq = common.ddr5_voltage(profile[1])
    vpp = common.ddr5_voltage(profile[2])
    voltages = _voltage_dict(vdd, vddq, vpp, warnings, f"EXPO профиль {number}")
    return SpdProfile(
        name=f"EXPO Profile {number}",
        kind="EXPO",
        index=number,
        version=version,
        frequency_mts=frequency,
        timings=timings,
        voltages=voltages,
        notes=["AMD EXPO — профиль производителя; значения считаны из SPD, а не измерены."],
        source_offsets={"base": f"0x{base:03X}", "tCK": f"0x{base + 4:03X}", "tAA": f"0x{base + 6:03X}"},
    )

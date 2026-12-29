"""DDR4 SPD decoder (JESD21-C / SPD4.1.2 + Intel XMP 2.0 blocks).

Byte offsets are documented inline so that every displayed value can be
checked against the dump.  XMP is proprietary to Intel; the layout here is the
commonly used XMP 2.0 profile layout, and malformed profiles are skipped
rather than guessed.
"""

from __future__ import annotations

import math
from typing import Any

from mtco.core.models import MemoryType
from mtco.spd_decoder import common
from mtco.spd_decoder.jep106 import manufacturer_from_bytes, manufacturer_id_text
from mtco.spd_decoder.models import SpdModule, SpdProfile

_MODULE_TYPES = {
    1: "RDIMM", 2: "UDIMM", 3: "SO-DIMM", 4: "LRDIMM", 5: "Mini-RDIMM",
    6: "Mini-UDIMM", 8: "72b-SO-RDIMM", 9: "72b-SO-UDIMM", 12: "16b-SO-DIMM",
    13: "32b-SO-DIMM", 15: "No base memory",
}


def _time_ps(mtb_byte: int, fine_byte: int | None) -> float:
    """DDR4 timing = MTB (125 ps) * byte + signed fine offset (1 ps)."""
    return mtb_byte * 125.0 + (common.s8(fine_byte) if fine_byte is not None else 0)


def _date(data: bytes) -> str:
    year_byte, week_byte = data[323], data[324]
    if year_byte in (0, 0xFF) and week_byte in (0, 0xFF):
        return ""
    year, week = common.bcd(year_byte), common.bcd(week_byte)
    if not (0 <= week <= 53):
        return f"0x{year_byte:02X}{week_byte:02X}"
    return f"20{year:02d}-W{week:02d}"


def decode(data: bytes) -> SpdModule:
    if len(data) < 128:
        raise ValueError("DDR4 SPD is too short")
    module = SpdModule(memory_type=MemoryType.DDR4.value)
    warnings = module.warnings
    fields = module.raw_fields

    module.spd_revision = common.revision_text(data[1]) if data[1] != 0xFF else ""
    module.module_type_code = data[3]
    module.module_type = _MODULE_TYPES.get(data[3] & 0x0F, f"Reserved (0x{data[3] & 0x0F:02X})")
    fields += [
        common.field(0, "Bytes used / total size", f"0x{data[0]:02X}"),
        common.field(1, "SPD revision", module.spd_revision, f"0x{data[1]:02X}"),
        common.field(2, "DRAM device type", "DDR4 SDRAM", f"0x{data[2]:02X}"),
        common.field(3, "Module type", module.module_type, f"0x{data[3]:02X}"),
    ]

    # Capacity and organisation: bytes 4, 6, 12, 13.
    density_code = data[4] & 0x0F
    density_gb = 2.0 ** (density_code - 2) if 2 <= density_code <= 7 else None
    module.density_gb = density_gb
    bank_groups = 1 << ((data[4] >> 6) & 0x03)
    banks_per_group = 1 << ((data[4] >> 4) & 0x03)
    module.bank_groups = bank_groups
    module.banks_per_group = banks_per_group
    module.row_bits = ((data[5] >> 3) & 0x07) + 12
    module.column_bits = (data[5] & 0x07) + 9
    signal_loading = data[6] & 0x03
    die_count = ((data[6] >> 4) & 0x07) + 1
    is_3ds = signal_loading == 0x02
    module.package_type = (
        f"3DS ({die_count} dies)" if is_3ds else
        "Multi-load stack" if signal_loading == 0x01 else
        f"Monolithic ({die_count} die)" if die_count > 1 else "Monolithic"
    )
    module.rank_count = ((data[12] >> 3) & 0x07) + 1
    module.device_width = 4 << (data[12] & 0x07)
    module.bus_width = 8 << (data[13] & 0x07)
    ext_code = (data[13] >> 3) & 0x03
    module.bus_width_extension = 8 if ext_code else 0
    if density_gb and module.device_width and module.bus_width:
        dies = die_count if is_3ds else 1
        module.capacity_gb = round(
            (density_gb / 8.0) * (module.bus_width / module.device_width) * module.rank_count * dies, 2
        )
        module.capacity_gib = round(module.capacity_gb * 1_000_000_000 / (1024 ** 3), 2)
    else:
        warnings.append("Плотность или организация DDR4 не распознаны; объём модуля не рассчитан.")
    module.thermal_sensor = bool(data[14] & 0x80)
    if data[11] & 0x03:
        module.nominal_voltage_v = 1.2
    fields += [
        common.field(4, "SDRAM density and banks", f"{density_gb or '?'} Gb, {bank_groups} BG × {banks_per_group} banks", f"0x{data[4]:02X}"),
        common.field(5, "SDRAM addressing", f"{module.row_bits} rows / {module.column_bits} columns", f"0x{data[5]:02X}"),
        common.field(6, "Primary package type", module.package_type, f"0x{data[6]:02X}"),
        common.field(11, "Module nominal voltage", f"{module.nominal_voltage_v or '?'} V", f"0x{data[11]:02X}"),
        common.field(12, "Module organization", f"{module.rank_count}R × x{module.device_width}", f"0x{data[12]:02X}"),
        common.field(13, "Module memory bus width", f"{module.bus_width}-bit", f"0x{data[13]:02X}"),
        common.field(14, "Thermal sensor", "TSE2004-compatible" if module.thermal_sensor else "Not incorporated", f"0x{data[14]:02X}"),
    ]

    # Timebase and base timings.
    if data[17] & 0x03:
        warnings.append("Байт 17 (timebases) содержит ненулевые младшие биты; использованы стандартные MTB=125 пс, FTB=1 пс.")
    tck_min_ps = _time_ps(data[18], data[125] if len(data) > 125 else None)
    tck_max_ps = _time_ps(data[19], data[124] if len(data) > 124 else None)
    module.tck_min_ps = tck_min_ps
    module.tck_max_ps = tck_max_ps
    if tck_min_ps <= 0:
        warnings.append("tCKAVGmin равен нулю — профиль JEDEC не рассчитан.")
        return _finish(module, data)
    frequency = common.frequency_from_tck_ps(tck_min_ps)
    cas = common.parse_cas_bitmap(data, 20, 4, 7, 1, max_cl=36)
    module.cas_supported = cas
    taa_ps = _time_ps(data[24], data[123] if len(data) > 123 else None)
    trcd_ps = _time_ps(data[25], data[122] if len(data) > 122 else None)
    trp_ps = _time_ps(data[26], data[121] if len(data) > 121 else None)
    tras_ticks = ((data[27] & 0x0F) << 8) | data[28]
    trc_ticks = ((data[27] & 0xF0) << 4) | data[29]
    tras_ps = tras_ticks * 125.0
    trc_ps = trc_ticks * 125.0 + (common.s8(data[120]) if len(data) > 120 else 0)
    trfc1_ps = common.u16(data, 30) * 125.0
    trfc2_ps = common.u16(data, 32) * 125.0
    trfc4_ps = common.u16(data, 34) * 125.0
    tfaw_ticks = ((data[36] & 0x0F) << 8) | data[37]
    trrds_ps = _time_ps(data[38], data[119] if len(data) > 119 else None)
    trrdl_ps = _time_ps(data[39], data[118] if len(data) > 118 else None)
    tccdl_ps = _time_ps(data[40], data[117] if len(data) > 117 else None)
    twr_ticks = ((data[41] & 0x0F) << 8) | data[42]
    twtrs_ticks = ((data[43] & 0x0F) << 8) | data[44]
    twtrl_ticks = ((data[43] & 0xF0) << 4) | data[45]

    needed_cl = int(math.ceil(taa_ps / tck_min_ps - 1e-7)) if taa_ps > 0 else 0
    chosen_cl = next((cl for cl in cas if cl >= needed_cl), None)
    if chosen_cl is None:
        chosen_cl = max(cas) if cas else needed_cl
        if cas:
            warnings.append(
                f"Поддерживаемые CAS ({min(cas)}–{max(cas)}) не покрывают требуемый CL={needed_cl}; "
                f"в JEDEC-профиле показан CL={chosen_cl}."
            )

    timings = {
        "tCL": int(chosen_cl),
        "tRCD": common.cycles(trcd_ps, tck_min_ps),
        "tRP": common.cycles(trp_ps, tck_min_ps),
        "tRAS": common.cycles(tras_ps, tck_min_ps),
        "tRC": common.cycles(trc_ps, tck_min_ps),
        "tRFC": common.cycles(trfc1_ps, tck_min_ps),
        "tRFC2": common.cycles(trfc2_ps, tck_min_ps),
        "tRFC4": common.cycles(trfc4_ps, tck_min_ps),
        "tRRD_S": common.cycles(trrds_ps, tck_min_ps),
        "tRRD_L": common.cycles(trrdl_ps, tck_min_ps),
        "tFAW": common.cycles(tfaw_ticks * 125.0, tck_min_ps),
        "tWTR_S": common.cycles(twtrs_ticks * 125.0, tck_min_ps),
        "tWTR_L": common.cycles(twtrl_ticks * 125.0, tck_min_ps),
        "tWR": common.cycles(twr_ticks * 125.0, tck_min_ps),
        "tCCD_L": common.cycles(tccdl_ps, tck_min_ps),
    }
    voltages = {"vddq_v": module.nominal_voltage_v} if module.nominal_voltage_v else {}
    base_profile = SpdProfile(
        name="JEDEC (SPD base)",
        kind="JEDEC",
        index=1,
        version=module.spd_revision,
        frequency_mts=frequency,
        timings={k: v for k, v in timings.items() if v > 0},
        voltages=voltages,
        cas_latencies=cas,
        notes=["Профиль рассчитан из минимальных времён JEDEC-таблицы SPD; tREFI/tRTP/tCKE в базовом SPD DDR4 не заданы."],
        source_offsets={"tCKAVGmin": "18/125", "tAA": "24/123", "tRCD": "25/122", "tRP": "26/121", "tRAS": "27:28", "tRC": "27/29/120"},
    )
    module.profiles.append(base_profile)
    fields += [
        common.field(17, "Timebases", f"MTB=125 ps, FTB=1 ps", f"0x{data[17]:02X}"),
        common.field(18, "tCKAVGmin", f"{tck_min_ps / 1000:.3f} ns → {frequency} MT/s"),
        common.field(19, "tCKAVGmax", f"{tck_max_ps / 1000:.3f} ns"),
        common.field(24, "tAAmin", f"{taa_ps / 1000:.3f} ns → CL={needed_cl}"),
        common.field(25, "tRCDmin", f"{trcd_ps / 1000:.3f} ns"),
        common.field(26, "tRPmin", f"{trp_ps / 1000:.3f} ns"),
        common.field(27, "tRASmin / tRCmin (upper nibbles)", f"{tras_ticks} / {trc_ticks} MTB", f"0x{data[27]:02X}"),
        common.field(30, "tRFC1min", f"{trfc1_ps / 1000:.1f} ns"),
        common.field(32, "tRFC2min", f"{trfc2_ps / 1000:.1f} ns"),
        common.field(34, "tRFC4min", f"{trfc4_ps / 1000:.1f} ns"),
        common.field(36, "tFAW", f"{tfaw_ticks * 0.125:.1f} ns"),
        common.field(38, "tRRD_S", f"{trrds_ps / 1000:.3f} ns"),
        common.field(39, "tRRD_L", f"{trrdl_ps / 1000:.3f} ns"),
        common.field(40, "tCCD_L", f"{tccdl_ps / 1000:.3f} ns"),
        common.field(20, "Supported CAS latencies", ", ".join(map(str, cas)) or "—"),
    ]
    module.raw_fields = fields

    # Manufacturer block (bytes 320+).  A 256-byte window (page 0 only) is a
    # valid partial read; do not invent the manufacturer fields in that case.
    if len(data) >= 353:
        module.module_manufacturer_id = manufacturer_id_text(data[320], data[321])
        module.module_manufacturer = manufacturer_from_bytes(data[320], data[321])
        module.dram_manufacturer_id = manufacturer_id_text(data[350], data[351])
        module.dram_manufacturer = manufacturer_from_bytes(data[350], data[351])
        location = data[322]
        module.manufacturing_location = chr(location) if 0x20 <= location <= 0x7E else f"0x{location:02X}"
        module.manufacturing_date = _date(data)
        module.serial_number = common.hex_bytes(data, 325, 4)
        module.part_number = common.ascii_text(data, 329, 20)
        rev_byte = data[349]
        module.module_revision = common.revision_text(rev_byte) if rev_byte != 0xFF and (rev_byte & 0x0F) <= 9 else f"0x{rev_byte:02X}"
        step = data[352]
        module.dram_stepping = f"0x{step:02X}" if step not in (0x00, 0xFF) else ""
        module.dram_revision = chr(step) if 0x30 <= step <= 0x7A else ""
        fields += [
            common.field(320, "Module manufacturer ID", f"{module.module_manufacturer} ({module.module_manufacturer_id})", f"0x{data[320]:02X} 0x{data[321]:02X}"),
            common.field(322, "Manufacturing location", module.manufacturing_location, f"0x{data[322]:02X}"),
            common.field(323, "Manufacturing date", module.manufacturing_date or "не задана", f"0x{data[323]:02X} 0x{data[324]:02X}"),
            common.field(325, "Module serial number", module.serial_number or "—"),
            common.field(329, "Module part number", module.part_number or "—"),
            common.field(349, "Module revision", module.module_revision, f"0x{rev_byte:02X}"),
            common.field(350, "DRAM manufacturer ID", f"{module.dram_manufacturer} ({module.dram_manufacturer_id})", f"0x{data[350]:02X} 0x{data[351]:02X}"),
            common.field(352, "DRAM stepping", module.dram_stepping or "не задан", f"0x{step:02X}"),
        ]
    else:
        warnings.append("Дамп DDR4 короче 353 байт: производитель, part number и DRAM-степпинг недоступны.")
    module.raw_fields = fields

    # CRC blocks.
    module.crc_checks.append(common.crc_result("CRC base block (0–125)", common.u16(data, 126), common.crc16_xmodem(data[0:126]), "0..125"))
    if len(data) >= 256:
        module.crc_checks.append(common.crc_result("CRC module-specific block (128–253)", common.u16(data, 254), common.crc16_xmodem(data[128:254]), "128..253"))
        if any(c["status"] == "mismatch" for c in module.crc_checks):
            warnings.append("CRC DDR4 не совпадает: дамп может быть повреждён или содержать незавершённую модификацию.")

    # XMP 2.0.
    if len(data) >= 512 and data[384] == 0x0C and data[385] == 0x4A:
        enabled = data[386]
        rev = data[387]
        module.xmp_version = "2.0"
        if rev not in (0x20, 0x00):
            module.xmp_version = f"2.{common.bcd(rev):02d}" if rev else "2.0"
        for index, base in enumerate((393, 440)):
            if not (enabled & (1 << index)):
                continue
            if base + 47 > len(data):
                warnings.append(f"XMP 2.0 профиль {index + 1} обрезан в дампе.")
                continue
            profile = _decode_xmp2(data, base, index + 1, module.xmp_version, warnings)
            if profile:
                module.profiles.append(profile)
    else:
        if len(data) >= 512:
            fields.append(common.field(384, "XMP 2.0 header", "не найден (нет сигнатуры 0x0C 0x4A)"))
    module.raw_fields = fields
    return _finish(module, data)


def _finish(module: SpdModule, data: bytes) -> SpdModule:
    total = len(data)
    if total < 512:
        module.warnings.append(f"Файл содержит {total} байт; для DDR4 XMP-область обычно требует 512-байтного дампа.")
    module.confidence = "high" if all(c.get("ok", True) for c in module.crc_checks) and module.base_profile else "medium"
    return module


def _decode_xmp2(data: bytes, base: int, number: int, version: str, warnings: list[str]) -> SpdProfile | None:
    # Layout (47 bytes): +0 Vdd, +3 tCK (MTB), +4..6 CL bitmap, +8 CL, +9 RCD,
    # +10 RP, +11 tRAS/tRC nibbles, +12 tRAS LSB, +13 tRC LSB, +14 tRFC1,
    # +16 tRFC2, +18 tRFC4, +20 tFAW nibble, +21 tFAW LSB, +22 tRRD_S,
    # +23 tRRD_L; fine offsets: +32 RRD_L, +33 RRD_S, +34 tRC, +35 tRP,
    # +36 tRCD, +37 tCL, +38 tCK.
    def fine(offset: int) -> int:
        return common.s8(data[base + offset])

    tck_ps = data[base + 3] * 125.0 + fine(38)
    if not (150.0 <= tck_ps <= 5000.0):
        warnings.append(f"XMP 2.0 профиль {number}: некорректный tCK ({tck_ps:.0f} пс), профиль пропущен.")
        return None
    frequency = common.frequency_from_tck_ps(tck_ps)
    cas = common.parse_cas_bitmap(data, base + 4, 3, 7, 1, max_cl=30)
    timings: dict[str, int] = {}

    def add_ps(key: str, ticks: int, fine_offset: int | None = None, unit_ps: float = 125.0) -> None:
        value = ticks * unit_ps + (fine(fine_offset) if fine_offset is not None else 0)
        cycles = common.cycles(value, tck_ps)
        if cycles > 0:
            timings[key] = cycles

    add_ps("tCL", data[base + 8], 37)
    add_ps("tRCD", data[base + 9], 36)
    add_ps("tRP", data[base + 10], 35)
    timings["tRAS"] = common.cycles((((data[base + 11] & 0x0F) << 8) | data[base + 12]) * 125.0, tck_ps)
    add_ps("tRC", ((data[base + 11] & 0xF0) << 4) | data[base + 13], 34)
    timings["tRFC"] = common.cycles(common.u16(data, base + 14) * 125.0, tck_ps)
    timings["tRFC2"] = common.cycles(common.u16(data, base + 16) * 125.0, tck_ps)
    timings["tRFC4"] = common.cycles(common.u16(data, base + 18) * 125.0, tck_ps)
    timings["tFAW"] = common.cycles((((data[base + 20] & 0x0F) << 8) | data[base + 21]) * 125.0, tck_ps)
    add_ps("tRRD_S", data[base + 22], 33)
    add_ps("tRRD_L", data[base + 23], 32)
    timings = {key: value for key, value in timings.items() if value > 0}
    if not all(key in timings for key in ("tCL", "tRCD", "tRP", "tRAS")):
        warnings.append(f"XMP 2.0 профиль {number}: нет обязательных первичных таймингов; профиль пропущен.")
        return None
    voltage = common.xmp2_voltage(data[base])
    return SpdProfile(
        name=f"XMP 2.0 Profile {number}",
        kind="XMP",
        index=number,
        version=version,
        frequency_mts=frequency,
        timings=timings,
        voltages={"vddq_v": voltage} if 0.8 <= voltage <= 2.0 else {},
        cas_latencies=cas,
        notes=["XMP 2.0 — профиль производителя; значения считаны из байтов профиля, а не измерены."],
        source_offsets={
            "base": f"0x{base:03X}", "tCK": f"0x{base + 3:03X} + fine 0x{base + 38:03X}",
            "voltage": f"0x{base:03X}", "tCL": f"0x{base + 8:03X}", "tRCD": f"0x{base + 9:03X}", "tRP": f"0x{base + 10:03X}",
        },
    )

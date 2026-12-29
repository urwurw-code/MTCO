"""DDR3 SPD decoder (JEDEC SPD 1.0–1.3, 256-byte EEPROM).

DDR3 support is intentionally limited to the fields defined in the DDR3 SPD
standard: JEDEC base configuration and manufacturing information.  DDR4/DDR5
only timings and XMP/EXPO are not fabricated for DDR3.
"""

from __future__ import annotations

import math

from mtco.core.models import MemoryType
from mtco.spd_decoder import common
from mtco.spd_decoder.jep106 import manufacturer_from_bytes, manufacturer_id_text
from mtco.spd_decoder.models import SpdModule, SpdProfile

_MODULE_TYPES = {
    1: "RDIMM", 2: "UDIMM", 3: "SO-DIMM", 4: "Micro-DIMM", 5: "Mini-RDIMM",
    6: "Mini-UDIMM", 7: "Mini-CDIMM", 8: "72b-SO-UDIMM", 9: "72b-SO-RDIMM",
    10: "72b-SO-CDIMM", 11: "LRDIMM", 12: "16b-SO-DIMM", 13: "32b-SO-DIMM",
}


def _date(data: bytes) -> str:
    year_byte, week_byte = data[120], data[121]
    if year_byte in (0, 0xFF) and week_byte in (0, 0xFF):
        return ""
    year, week = common.bcd(year_byte), common.bcd(week_byte)
    if not (0 <= week <= 53):
        return f"0x{year_byte:02X}{week_byte:02X}"
    return f"20{year:02d}-W{week:02d}"


def decode(data: bytes) -> SpdModule:
    if len(data) < 128:
        raise ValueError("DDR3 SPD is too short")
    module = SpdModule(memory_type=MemoryType.DDR3.value)
    warnings = module.warnings
    fields = module.raw_fields
    module.spd_revision = common.revision_text(data[1]) if data[1] != 0xFF else ""
    module.module_type_code = data[3]
    module.module_type = _MODULE_TYPES.get(data[3], f"Reserved (0x{data[3]:02X})")
    fields += [
        common.field(0, "Bytes used / CRC coverage", f"0x{data[0]:02X} (CRC covers {'0–116' if data[0] & 0x80 else '0–125'})", f"0x{data[0]:02X}"),
        common.field(1, "SPD revision", module.spd_revision, f"0x{data[1]:02X}"),
        common.field(2, "DRAM device type", "DDR3 SDRAM", f"0x{data[2]:02X}"),
        common.field(3, "Module type", module.module_type, f"0x{data[3]:02X}"),
    ]

    density_code = data[4] & 0x0F
    density_gb = 2.0 ** (density_code - 2) if 1 <= density_code <= 6 else None
    module.density_gb = density_gb
    module.bank_groups = 1
    module.banks_per_group = 8
    module.row_bits = ((data[5] >> 3) & 0x1F) + 12
    module.column_bits = (data[5] & 0x07) + 9
    module.rank_count = (data[7] & 0x07) + 1
    # Byte 7: bits 2:0 = package ranks - 1; bits 5:3 = device width code
    # (0=x4, 1=x8, 2=x16, 3=x32).
    module.device_width = 4 << ((data[7] >> 3) & 0x07)
    module.bus_width = 8 << (data[8] & 0x07)
    ext_code = (data[8] >> 3) & 0x03
    module.bus_width_extension = 8 if ext_code else 0
    if density_gb and module.device_width and module.bus_width:
        module.capacity_gb = round(
            density_gb / 8.0 * (module.bus_width / module.device_width) * module.rank_count, 2
        )
        module.capacity_gib = round(module.capacity_gb * 1_000_000_000 / (1024 ** 3), 2)
        if density_code in (1, 2):
            warnings.append("DDR3 SPD использует старую кодировку плотности (512 Мбит/1 Гбит); объём рассчитан по общей формуле.")
    else:
        warnings.append("Плотность/организация DDR3 не распознаны; объём модуля не рассчитан.")
    voltage_byte = data[6] & 0x07
    module.nominal_voltage_v = 1.5 if voltage_byte == 0 else (1.5 if voltage_byte & 1 else (1.35 if voltage_byte & 2 else (1.25 if voltage_byte & 4 else None)))
    fields += [
        common.field(4, "SDRAM density and banks", f"{density_gb or '?'} Gb, 8 banks", f"0x{data[4]:02X}"),
        common.field(5, "SDRAM addressing", f"{module.row_bits} rows / {module.column_bits} columns", f"0x{data[5]:02X}"),
        common.field(6, "Module nominal voltage", f"{module.nominal_voltage_v or '?'} V", f"0x{data[6]:02X}"),
        common.field(7, "Module organization", f"{module.rank_count}R × x{module.device_width}", f"0x{data[7]:02X}"),
        common.field(8, "Module memory bus width", f"{module.bus_width}-bit", f"0x{data[8]:02X}"),
    ]

    ftb_byte = data[9]
    if (ftb_byte & 0x0F) == 0 or data[11] == 0:
        warnings.append("Некорректные делители timebase DDR3; тайминги JEDEC не рассчитаны.")
        module.raw_fields = fields
        return _finish(module, data)
    ftb_ps = ((ftb_byte >> 4) & 0x0F) / (ftb_byte & 0x0F)
    mtb_ns = data[10] / data[11]
    mtb_ps = mtb_ns * 1000.0

    def time_ps(mtb_byte: int, fine_byte: int | None = None) -> float:
        fine = common.s8(data[fine_byte]) * ftb_ps if fine_byte is not None and fine_byte < len(data) else 0.0
        return mtb_byte * mtb_ps + fine

    tck_ps = time_ps(data[12], 34 if len(data) > 34 else None)
    module.tck_min_ps = tck_ps
    # tCKmax is not part of the DDR3 SPD base table at a fixed offset; keep it unknown.
    cas_value = (data[15] << 8) | data[14]
    cas = [bit + 4 for bit in range(16) if cas_value & (1 << bit)]
    module.cas_supported = cas
    fields += [
        common.field(9, "Fine timebase", f"{ftb_ps:.3f} ps (raw 0x{ftb_byte:02X})", f"0x{ftb_byte:02X}"),
        common.field(10, "Medium timebase", f"{mtb_ns:.4f} ns ({data[10]}/{data[11]})", f"0x{data[10]:02X} 0x{data[11]:02X}"),
        common.field(14, "Supported CAS latencies", ", ".join(map(str, cas)) or "—"),
    ]
    if tck_ps <= 0:
        warnings.append("tCK равен нулю — JEDEC-профиль DDR3 не рассчитан.")
        module.raw_fields = fields
        return _finish(module, data)
    frequency = common.frequency_from_tck_ps(tck_ps)
    taa_ps = time_ps(data[16], 35 if len(data) > 35 else None)
    twr_ps = data[17] * mtb_ps
    trcd_ps = time_ps(data[18], 36 if len(data) > 36 else None)
    trrd_ps = data[19] * mtb_ps
    trp_ps = time_ps(data[20], 37 if len(data) > 37 else None)
    tras_ticks = ((data[21] & 0x0F) << 8) | data[22]
    trc_ticks = ((data[21] & 0xF0) << 4) | data[23]
    tras_ps = tras_ticks * mtb_ps
    trc_ps = trc_ticks * mtb_ps + (common.s8(data[38]) * ftb_ps if len(data) > 38 else 0.0)
    trfc_ps = ((data[25] << 8) | data[24]) * mtb_ps
    twtr_ps = data[26] * mtb_ps
    trtp_ps = data[27] * mtb_ps
    tfaw_ps = (((data[28] & 0x0F) << 8) | data[29]) * mtb_ps
    needed_cl = int(math.ceil(taa_ps / tck_ps - 1e-7)) if taa_ps > 0 else 0
    chosen_cl = next((cl for cl in cas if cl >= needed_cl), None)
    if chosen_cl is None:
        chosen_cl = max(cas) if cas else needed_cl
        if cas:
            warnings.append(f"Поддерживаемые CAS DDR3 не покрывают требуемый CL={needed_cl}; показан CL={chosen_cl}.")
    timings = {
        "tCL": int(chosen_cl),
        "tRCD": common.cycles(trcd_ps, tck_ps),
        "tRP": common.cycles(trp_ps, tck_ps),
        "tRAS": common.cycles(tras_ps, tck_ps),
        "tRC": common.cycles(trc_ps, tck_ps),
        "tRFC": common.cycles(trfc_ps, tck_ps),
        "tRRD_S": common.cycles(trrd_ps, tck_ps),
        "tFAW": common.cycles(tfaw_ps, tck_ps),
        "tWTR_S": common.cycles(twtr_ps, tck_ps),
        "tWR": common.cycles(twr_ps, tck_ps),
        "tRTP": common.cycles(trtp_ps, tck_ps),
    }
    timings = {k: v for k, v in timings.items() if v > 0}
    module.profiles.append(
        SpdProfile(
            name="JEDEC (SPD base)",
            kind="JEDEC",
            index=1,
            version=module.spd_revision,
            frequency_mts=frequency,
            timings=timings,
            voltages={"vddq_v": module.nominal_voltage_v} if module.nominal_voltage_v else {},
            cas_latencies=cas,
            notes=["DDR3 JEDEC-профиль; tRRD/tWTR показаны под ключами tRRD_S/tWTR_S как единственные применимые значения DDR3."],
            source_offsets={"tCK": "12/34", "tAA": "16/35", "tRCD": "18/36", "tRP": "20/37", "tRAS": "21:22", "tRC": "21/23/38"},
        )
    )
    fields += [
        common.field(12, "tCK (minimum cycle time)", f"{tck_ps / 1000:.3f} ns → {frequency} MT/s"),
        common.field(16, "tAAmin", f"{taa_ps / 1000:.3f} ns → CL={needed_cl}"),
        common.field(17, "tWRmin", f"{twr_ps / 1000:.3f} ns"),
        common.field(18, "tRCDmin", f"{trcd_ps / 1000:.3f} ns"),
        common.field(19, "tRRDmin", f"{trrd_ps / 1000:.3f} ns"),
        common.field(20, "tRPmin", f"{trp_ps / 1000:.3f} ns"),
        common.field(21, "tRASmin / tRCmin (upper nibbles)", f"0x{data[21]:02X}"),
        common.field(24, "tRFCmin", f"{trfc_ps / 1000:.1f} ns"),
        common.field(26, "tWTRmin", f"{twtr_ps / 1000:.3f} ns"),
        common.field(27, "tRTPmin", f"{trtp_ps / 1000:.3f} ns"),
        common.field(28, "tFAWmin", f"{tfaw_ps / 1000:.1f} ns"),
    ]

    # Manufacturing block (bytes 117–149).
    module.module_manufacturer_id = manufacturer_id_text(data[117], data[118])
    module.module_manufacturer = manufacturer_from_bytes(data[117], data[118])
    module.dram_manufacturer_id = manufacturer_id_text(data[148], data[149])
    module.dram_manufacturer = manufacturer_from_bytes(data[148], data[149])
    location = data[119]
    module.manufacturing_location = chr(location) if 0x20 <= location <= 0x7E else f"0x{location:02X}"
    module.manufacturing_date = _date(data)
    module.serial_number = common.hex_bytes(data, 122, 4)
    module.part_number = common.ascii_text(data, 128, 18)
    module.module_revision = common.hex_bytes(data, 146, 2) if data[146:148] != b"\xFF\xFF" else ""
    module.dram_stepping = ""
    module.thermal_sensor = False
    fields += [
        common.field(117, "Module manufacturer ID", f"{module.module_manufacturer} ({module.module_manufacturer_id})", f"0x{data[117]:02X} 0x{data[118]:02X}"),
        common.field(119, "Manufacturing location", module.manufacturing_location, f"0x{location:02X}"),
        common.field(120, "Manufacturing date", module.manufacturing_date or "не задана", f"0x{data[120]:02X} 0x{data[121]:02X}"),
        common.field(122, "Module serial number", module.serial_number or "—"),
        common.field(128, "Module part number", module.part_number or "—"),
        common.field(146, "Module revision", module.module_revision or "—"),
        common.field(148, "DRAM manufacturer ID", f"{module.dram_manufacturer} ({module.dram_manufacturer_id})", f"0x{data[148]:02X} 0x{data[149]:02X}"),
    ]
    module.crc_checks.append(
        common.crc_result(
            "CRC DDR3 SPD",
            common.u16(data, 126),
            common.crc16_xmodem(data[0:117 if data[0] & 0x80 else 126]),
            "0..116" if data[0] & 0x80 else "0..125",
        )
    )
    for check in module.crc_checks:
        if check["status"] == "mismatch":
            warnings.append("CRC DDR3 не совпадает: дамп может быть повреждён или содержать старую версию SPD без CRC.")
    module.raw_fields = fields
    return _finish(module, data)


def _finish(module: SpdModule, data: bytes) -> SpdModule:
    if len(data) != 256:
        module.warnings.append(f"Размер дампа DDR3 {len(data)} байт; классический SPD DDR3 занимает 256 байт.")
    module.confidence = "high" if all(c.get("ok", True) for c in module.crc_checks) and module.base_profile else "medium"
    return module

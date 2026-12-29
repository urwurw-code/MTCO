from __future__ import annotations

from pathlib import Path

import pytest

from mtco.core.errors import SpdDecodeError
from mtco.spd_decoder import decode_spd
from mtco.spd_decoder.common import crc16_xmodem
from mtco.spd_decoder.decoder import compare_spd, detect_spd_type, load_spd_file
from mtco.spd_decoder.jep106 import decode_id, manufacturer_from_bytes, manufacturer_name
from spd_factory import make_ddr3_spd, make_ddr4_spd, make_ddr5_spd


def test_ddr5_base_xmp_expo_and_manufacturing():
    module = decode_spd(make_ddr5_spd())
    assert module.memory_type == "DDR5"
    assert module.module_manufacturer == "Micron"
    assert module.dram_manufacturer == "SK Hynix"
    assert module.part_number == "SYNTH-DDR5-16G"
    assert module.capacity_gb == 16.0
    assert module.rank_count == 1 and module.device_width == 8 and module.bus_width == 32
    assert module.channels == 2
    base = module.jedec_profiles[0]
    assert base.frequency_mts == 6000
    assert base.timings["tCL"] == 30
    assert base.timings["tRCD"] == 36 and base.timings["tRP"] == 36
    assert base.timings["tRAS"] == 50
    assert base.timings["tRFC"] == 886 and base.timings["tRFC2"] == 481 and base.timings["tRFCsb"] == 391
    xmp = module.xmp_profiles[0]
    assert xmp.name == "TEST XMP 6000"
    assert xmp.frequency_mts == 6400
    assert xmp.timings["tCL"] == 34 and xmp.timings["tRCD"] == 46
    assert xmp.voltages["vddq_v"] == 1.35 and xmp.voltages["vpp_v"] == 1.8
    assert xmp.command_rate == "2N" and xmp.checksum_ok is True
    expo = module.expo_profiles[0]
    assert expo.frequency_mts == 6400
    assert expo.timings["tCL"] == 34 and expo.timings["tRFC"] == 946
    assert expo.voltages["vdd_v"] == 1.35
    assert all(c["status"] in {"ok", "not_programmed"} for c in module.crc_checks)
    assert module.confidence == "high"


def test_ddr4_base_xmp_and_overlap():
    module = decode_spd(make_ddr4_spd())
    assert module.memory_type == "DDR4"
    assert module.module_manufacturer == "SK Hynix"
    assert module.dram_manufacturer == "Samsung"
    assert module.part_number == "SYNTH DDR4 16GB"
    assert module.capacity_gb == 16.0
    assert module.rank_count == 2 and module.device_width == 8 and module.bus_width == 64
    assert module.thermal_sensor is True
    base = module.jedec_profiles[0]
    assert base.frequency_mts == 3200
    assert base.timings["tCL"] == 22
    assert base.timings["tRFC"] == 560 and base.timings["tRFC2"] == 416 and base.timings["tRFC4"] == 256
    assert base.timings["tWTR_S"] == 4 and base.timings["tWTR_L"] == 12
    xmp = module.xmp_profiles[0]
    assert xmp.frequency_mts == 3200
    assert xmp.timings["tCL"] == 14 and xmp.timings["tRCD"] == 14 and xmp.timings["tRP"] == 14
    assert xmp.timings["tRAS"] == 30 and xmp.timings["tRC"] == 46
    assert xmp.voltages["vddq_v"] == 1.35
    assert all(c["status"] == "ok" for c in module.crc_checks if c["stored"] != "0x0000")
    assert "XMP 2.0" in xmp.name
    assert not module.expo_profiles


def test_ddr3_base_and_applicability():
    module = decode_spd(make_ddr3_spd())
    assert module.memory_type == "DDR3"
    assert module.capacity_gb == 4.0
    assert module.rank_count == 1 and module.device_width == 8 and module.bus_width == 64
    base = module.jedec_profiles[0]
    assert base.frequency_mts == 1600
    assert base.timings == {
        "tCL": 11, "tRCD": 11, "tRP": 11, "tRAS": 28, "tRC": 39, "tRFC": 208,
        "tRRD_S": 4, "tFAW": 20, "tWTR_S": 4, "tWR": 12, "tRTP": 4,
    }
    assert "tRFCsb" not in base.timings and "tRDRD_SCL" not in base.timings
    assert not module.xmp_profiles and not module.expo_profiles


def test_crc_mismatch_is_reported_not_hidden():
    data = bytearray(make_ddr5_spd())
    data[30] ^= 0x01  # tAA
    module = decode_spd(data)
    checks = {c["label"]: c["status"] for c in module.crc_checks}
    assert checks["CRC DDR5 base blocks (0–509)"] == "mismatch"
    assert any("CRC DDR5" in w for w in module.warnings)
    assert module.confidence != "high"


def test_ddr4_short_dump_is_decoded_without_fake_manufacturer():
    data = make_ddr4_spd()[:256]
    # CRC of base block remains valid in the first 256 bytes.
    data = bytearray(data)
    data[126:128] = crc16_xmodem(bytes(data[:126])).to_bytes(2, "little")
    module = decode_spd(bytes(data))
    assert module.memory_type == "DDR4"
    assert module.part_number == ""
    assert module.module_manufacturer == ""
    assert any("короче 353" in w for w in module.warnings)
    assert module.base_profile is not None


def test_invalid_or_truncated_inputs():
    with pytest.raises(SpdDecodeError):
        decode_spd(b"\x00" * 20)
    with pytest.raises(SpdDecodeError):
        decode_spd(bytes([0x30, 0x11, 0x12, 0x02]) + b"\x00" * 100)  # DDR5 < 512
    with pytest.raises(SpdDecodeError):
        decode_spd(bytes([0x00, 0x00, 0x77, 0x01]) + b"\x00" * 300)  # unsupported type
    assert detect_spd_type(make_ddr5_spd()) == detect_spd_type(make_ddr5_spd())
    assert detect_spd_type(make_ddr5_spd()).value == "DDR5"


def test_file_io_and_compare(tmp_path: Path):
    data = make_ddr5_spd()
    path = tmp_path / "dump.bin"
    path.write_bytes(data)
    left = load_spd_file(path)
    right = decode_spd(data)
    rows = compare_spd(left, right)
    assert all(row["same"] for row in rows)
    assert any(row["field"] == "tCL" and row["left"] == 30 for row in rows)
    changed = bytearray(data)
    changed[521:531] = b"OTHERMODUL"
    other = decode_spd(bytes(changed))
    diff = {row["field"]: row for row in compare_spd(left, other)}
    assert diff["part_number"]["same"] is False
    with pytest.raises(SpdDecodeError):
        load_spd_file(tmp_path / "missing.bin")


def test_jep106_helpers():
    assert decode_id(0x80, 0xAD) == 0x002D
    assert manufacturer_from_bytes(0x80, 0xAD) == "SK Hynix"
    assert manufacturer_name("0x0B12") == "Kingbank"
    assert manufacturer_name("0x0B92") == "Kingbank"  # WMI's parity-bearing form
    assert manufacturer_from_bytes(0x80, 0x2C) == "Micron"

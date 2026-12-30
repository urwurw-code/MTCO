"""Tests for the local SPD dump library and raw-on-error handling."""

from __future__ import annotations

import hashlib
import json
import zipfile
from contextlib import contextmanager

import pytest
from spd_factory import make_ddr5_spd

from mtco.core.errors import SpdReadError, SpdReadErrorWithData
from mtco.spd_decoder import decode_spd
from mtco.spd_reader import RawSpdDump, SpdLibrary, SpdReaderService


def test_spd_library_dedupe_decode_and_upgrade(tmp_path):
    raw = make_ddr5_spd()
    module = decode_spd(raw, source="hardware", slot=1, smbus_address=0x51)
    library = SpdLibrary(tmp_path / "spd")
    first = library.save_module(module)
    assert first is not None and first.decode_ok is True
    assert first.size == len(raw) and first.sha256 == hashlib.sha256(raw).hexdigest()
    assert first.part_number == module.part_number
    assert library.path_for(first).read_bytes() == raw

    # Same bytes at another slot/address are deduplicated, not copied twice.
    again = library.save_raw(raw, memory_type="DDR5", smbus_address=0x53, slot=3, decode_ok=True)
    assert again.id == first.id
    assert again.sha256 == first.sha256
    assert len(library.list()) == 1
    assert len(list((tmp_path / "spd").glob("*.bin"))) == 1

    decoded = library.decode(library.get(first.id))
    assert decoded.part_number == module.part_number
    restored = decode_spd(library.read_bytes(first), source="hardware")
    assert restored.part_number == module.part_number


def test_spd_library_raw_marked_and_later_decoded_upgrade(tmp_path):
    raw = make_ddr5_spd()
    library = SpdLibrary(tmp_path / "spd")
    bad = library.save_raw(
        raw, memory_type="Unknown", module_manufacturer="", part_number="", source="PawnIO",
        decode_ok=False, error="CRC mismatch", kind="raw_after_error",
    )
    assert bad.decode_ok is False and bad.error == "CRC mismatch"
    assert library.list()[0].decode_ok is False

    module = decode_spd(raw, source="hardware", slot=0, smbus_address=0x50)
    fixed = library.save_module(module)
    assert fixed is not None and fixed.id == bad.id
    assert fixed.decode_ok is True and fixed.error == ""
    assert fixed.part_number == module.part_number and fixed.kind == "decoded"


def test_spd_library_zip_export_contains_manifest_and_dump(tmp_path):
    raw = make_ddr5_spd()
    module = decode_spd(raw, source="hardware", slot=0, smbus_address=0x50)
    library = SpdLibrary(tmp_path / "spd")
    entry = library.save_module(module)
    destination = library.export_zip(tmp_path / "out" / "spd_library.zip")
    assert destination.is_file()
    with zipfile.ZipFile(destination) as archive:
        names = set(archive.namelist())
        assert f"dumps/{entry.file}" in names
        assert "manifest.json" in names and "README.txt" in names
        manifest = json.loads(archive.read("manifest.json"))
        assert manifest["schema"] == "mtco.spd-library/1"
        assert manifest["entries"][0]["sha256"] == hashlib.sha256(raw).hexdigest()
        assert archive.read(f"dumps/{entry.file}") == raw
    empty = SpdLibrary(tmp_path / "empty")
    with pytest.raises(SpdReadError):
        empty.export_zip(tmp_path / "empty.zip")


def test_spd_library_delete_removes_file_and_path_traversal_rejected(tmp_path):
    raw = make_ddr5_spd()
    library = SpdLibrary(tmp_path / "spd")
    entry = library.save_raw(raw, module_manufacturer="Test", part_number="TM5")
    file_path = library.path_for(entry)
    assert file_path.is_file()
    assert library.delete(entry.id) is True
    assert library.list() == []
    assert not file_path.exists()
    assert library.delete(entry.id) is False

    # Corrupt index with an escaping filename: path_for must refuse it.
    (tmp_path / "outside.bin").write_bytes(b"outside")
    (tmp_path / "spd" / "index.json").write_text(json.dumps({
        "schema": "mtco.spd-library/1",
        "entries": [{"id": "evil", "file": "../outside.bin", "sha256": "0", "size": 1}],
    }), encoding="utf-8")
    evil = library.get("evil")
    assert evil is not None
    with pytest.raises(SpdReadError):
        library.path_for(evil)


def test_raw_spd_dump_metadata():
    raw = b"\x30" * 32
    dump = RawSpdDump(slot=0, address=0x50, data=raw, error="CRC mismatch")
    data = dump.to_dict()
    assert data["slot"] == 0 and data["address"] == "0x50" and data["size"] == 32
    assert data["sha256"] == hashlib.sha256(raw).hexdigest()
    assert data["error"] == "CRC mismatch" and "data" not in data


class _FakeSmbus:
    """Minimal read-only DDR5 SMBus fake for SpdReaderService._read_ddr5."""

    def __init__(self, data: bytes) -> None:
        self.data = data
        self.page = 0
        self.locked = 0
        self.writes = 0

    @contextmanager
    def lock(self):
        self.locked += 1
        try:
            yield
        finally:
            self.locked -= 1

    def proc_call(self, address: int, command: int, value: int) -> None:
        # SPD5118 volatile page-select (MR11); never an EEPROM write.
        if command != 0x0B:
            raise AssertionError(f"unexpected PROC_CALL command 0x{command:02X}")
        self.page = value & 7

    def try_read_byte_data(self, address: int, command: int) -> int:
        if command == 0x80:
            return self.data[self.page * 128]
        if command == 0x82:
            return self.data[self.page * 128 + 2]
        if 0x80 <= command <= 0xFF:
            offset = self.page * 128 + (command - 0x80)
            return self.data[offset] if offset < len(self.data) else 0xFF
        raise AssertionError(f"unexpected byte read 0x{command:02X}")

    def read_byte_data(self, address: int, command: int) -> int:
        if command == 0x31:
            return 0xA8  # MR49: raw 168 -> 42.0 C after >>2
        if command == 0x32:
            return 0x00  # MR50 high bits
        raise AssertionError(f"unexpected hub register 0x{command:02X}")


def test_ddr5_reader_preserves_raw_bytes_on_crc_error_and_validates_crc():
    service = SpdReaderService()
    raw = make_ddr5_spd()
    smbus = _FakeSmbus(raw)
    data, temperature = service._read_ddr5(smbus, 0x51)
    assert data == raw and temperature is not None
    assert smbus.page == 0

    corrupted = bytearray(raw)
    corrupted[30] ^= 0x01
    smbus = _FakeSmbus(bytes(corrupted))
    with pytest.raises(SpdReadErrorWithData) as caught:
        service._read_ddr5(smbus, 0x51)
    assert caught.value.raw == bytes(corrupted)
    assert smbus.page == 0  # page restored before CRC validation
    assert "CRC DDR5" in str(caught.value)

    # Decode failure of CRC-invalid bytes keeps the exact raw payload too.
    with pytest.raises(SpdReadErrorWithData) as decode_error:
        service._decode_or_carry(b"not-an-spd", 0, 0x50)
    assert decode_error.value.raw == b"not-an-spd"

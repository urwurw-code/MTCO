"""Tests for the experimental AMD UMC adapter (no real AMD hardware needed)."""

from __future__ import annotations

import hashlib
from contextlib import contextmanager
from pathlib import Path

import pytest

from mtco.core.errors import HardwareProbeError
from mtco.core.models import CpuInfo, HardwareSnapshot, MemoryModuleInfo, MemoryType
from mtco.drivers.pawnio import (
    SmnError,
    is_allowed_umc_smn,
    module_hash_allowlist,
    verify_module_file,
)
from mtco.live_memory_reader.amd import (
    AmdGateError,
    AmdUmcAdapter,
    decode_command_rate,
    decode_umc_clock,
    decode_umc_timings,
    validate_core_timings,
)


def pack(*parts: tuple[int, int, int]) -> int:
    value = 0
    for amount, high, low in parts:
        width = high - low + 1
        assert 0 <= amount < (1 << width)
        value |= amount << low
    return value


def ddr4_registers() -> dict[int, int]:
    return {
        0x200: 57 | (1 << 10),  # MEMCLK ratio 57 (DDR4-3800), Cmd2T=1
        0x204: pack((16, 5, 0), (36, 14, 8), (18, 21, 16), (20, 29, 24)),
        0x208: pack((54, 7, 0), (18, 21, 16)),
        0x20C: pack((4, 4, 0), (6, 12, 8), (8, 28, 24)),
        0x210: pack((24, 7, 0)),
        0x214: pack((16, 5, 0), (4, 12, 8), (12, 22, 16)),
        0x218: pack((16, 7, 0)),
        0x220: pack((4, 3, 0), (5, 11, 8), (6, 19, 16), (8, 29, 24)),
        0x224: pack((4, 3, 0), (5, 11, 8), (6, 19, 16), (8, 29, 24)),
        0x228: pack((8, 12, 8), (3, 3, 0)),
        0x230: 7800,
        0x254: pack((6, 28, 24)),
        0x260: pack((350, 10, 0), (160, 21, 11)),
        0x264: pack((0x21060138, 31, 0)),  # unused CS default: must not be selected
    }


def ddr5_registers() -> dict[int, int]:
    return {
        0x200: 3000 | (1 << 17) | (1 << 18),  # MEMCLK 3000 MHz, Cmd2T=1, GDM=1
        0x204: pack((30, 5, 0), (96, 14, 8), (38, 21, 16), (38, 29, 24)),
        0x208: pack((134, 7, 0), (38, 21, 16)),
        0x20C: pack((8, 4, 0), (12, 12, 8), (12, 28, 24)),
        0x210: pack((32, 7, 0)),
        0x214: pack((28, 5, 0), (6, 12, 8), (16, 22, 16)),
        0x218: pack((24, 7, 0)),
        0x220: pack((8, 3, 0), (8, 11, 8), (8, 19, 16), (8, 29, 24)),
        0x224: pack((8, 3, 0), (8, 11, 8), (8, 19, 16), (8, 29, 24)),
        0x228: pack((12, 13, 8), (3, 3, 0)),
        0x230: 11988,
        0x260: pack((600, 15, 0), (300, 31, 16)),
        0x2C0: 160,
    }


def registers_for(mtype: str) -> dict[int, int]:
    return ddr5_registers() if mtype == "DDR5" else ddr4_registers()


def make_hw(
    mtype: str = "DDR4", *, platform: str = "AM4", family: int = 0x19,
    name: str = "AMD Ryzen 7 5800X 8-Core Processor", configured: int | None = None,
) -> HardwareSnapshot:
    return HardwareSnapshot(
        cpu=CpuInfo(
            vendor="AMD", name=name, family=family, model=33, stepping=0,
            platform=platform, socket=platform, generation="Ryzen 5000 (Zen 3)",
        ),
        modules=[MemoryModuleInfo(
            index=0, locator="DIMM 0", memory_type=mtype,
            configured_speed_mts=configured or (3800 if mtype == "DDR4" else 6000),
            capacity_gib=16,
        )],
    )


class FakeSmn:
    """In-memory SMN transport mirroring the read-only interface."""

    def __init__(self, registers: dict[int, int], *, active_umc: int = 0) -> None:
        self.registers = registers
        self.active_umc = active_umc
        self.calls: list[str] = []
        self.locks = 0
        self.locked = False
        self.open_called = False
        self.write_called = False
        self._build()

    def _build(self) -> None:
        base = 0x50000 + self.active_umc * 0x100000
        self.map: dict[int, int] = {base + offset: word for offset, word in self.registers.items()}
        self.map[base + 0xDF0] = 0x00000A00  # bit19=0, DdrMaxRate nonzero
        self.map[base + 0x100] = self.registers.get(0x100, 0 if self.registers.get(0x200, 0) <= 0xFFFF else 1)
        if self.registers.get(0x200, 0) <= 0xFFFF:
            self.map[base + 0x100] = 0  # DDR5 clock word is also <= 0xFFFF, fixed in factory
        self.map[base + 0x000] = 0x1  # CS0 enabled

    def __enter__(self) -> "FakeSmn":
        self.open_called = True
        return self

    def __exit__(self, *args) -> None:
        self.open_called = False

    @contextmanager
    def lock(self):
        self.locks += 1
        self.locked = True
        try:
            yield
        finally:
            self.locked = False

    def read_smn(self, address: int) -> int:
        assert self.locked, "SMN read without holding the simulated PCI mutex"
        self.calls.append("ioctl_read_smn")
        if not is_allowed_umc_smn(address):
            raise SmnError(f"not allowlisted: 0x{address:X}")
        return self.map.get(address, 0)

    def write_smn(self, address: int, value: int) -> None:  # pragma: no cover - must never be called
        self.write_called = True
        raise AssertionError("AMD adapter must never write SMN")


def make_fake(mtype: str, *, active_umc: int = 0) -> tuple[FakeSmn, AmdUmcAdapter]:
    registers = registers_for(mtype)
    if mtype == "DDR5":
        registers[0x100] = 1
        registers[0xD6C] = 0  # active memory P-state P0
    else:
        registers[0x100] = 0
    fake = FakeSmn(registers, active_umc=active_umc)
    # Correct the DramType assumption made by the generic constructor.
    base = 0x50000 + active_umc * 0x100000
    fake.map[base + 0x100] = 1 if mtype == "DDR5" else 0
    adapter = AmdUmcAdapter(enabled=True, smn_factory=lambda **_: fake)
    return fake, adapter


def test_decode_ddr4_and_ddr5_timings():
    ddr4 = decode_umc_timings(ddr4_registers(), "DDR4")
    assert ddr4["tCL"] == 16 and ddr4["tRCD"] == 18 and ddr4["tRCDWR"] == 20
    assert ddr4["tRP"] == 18 and ddr4["tRAS"] == 36 and ddr4["tRC"] == 54
    assert ddr4["tRFC"] == 350 and ddr4["tRFC2"] == 160 and ddr4["tRFCsb"] is None
    assert ddr4["tCKE"] == 6 and ddr4["tCWL"] == 16
    assert ddr4["tRDRD_DD"] == 4 and ddr4["tRDRD_SCL"] == 8
    assert ddr4["tCCD_L"] is None and ddr4["tCCD_S"] is None
    validate_core_timings(ddr4, "DDR4")

    ddr5 = decode_umc_timings(ddr5_registers(), "DDR5")
    assert ddr5["tCL"] == 30 and ddr5["tRAS"] == 96 and ddr5["tRCD"] == 38
    assert ddr5["tRP"] == 38 and ddr5["tRC"] == 134
    assert ddr5["tRFC"] == 600 and ddr5["tRFC2"] == 300 and ddr5["tRFCsb"] == 160
    assert ddr5["tREFI"] == 11988 and ddr5["tCKE"] is None
    assert ddr5["tRDWR"] == 12 and ddr5["tWRRD"] == 3
    validate_core_timings(ddr5, "DDR5")


def test_decode_clock_and_command_rate():
    assert decode_umc_clock(57, "DDR4") == (3800, 1900.0)
    assert decode_umc_clock(3000, "DDR5") == (6000, 3000.0)
    assert decode_command_rate(57 | (1 << 10), "DDR4") == "2T"
    assert decode_command_rate(57, "DDR4") == "1T"
    assert decode_command_rate(3000 | (1 << 17), "DDR5") == "2T"
    assert decode_command_rate(3000, "DDR5") == "1T"
    for bad in (0, 0xFFFFFFFF, 0x7F):
        with pytest.raises(HardwareProbeError):
            decode_umc_clock(bad, "DDR4")


def test_decode_rejects_zero_sentinel_and_inconsistent_timings():
    regs = ddr4_registers()
    regs[0x204] = 0
    values = decode_umc_timings(regs, "DDR4")
    with pytest.raises(HardwareProbeError):
        validate_core_timings(values, "DDR4")
    regs = ddr4_registers()
    # tRAS smaller than tRCDRD.
    regs[0x204] = pack((16, 5, 0), (10, 14, 8), (18, 21, 16), (20, 29, 24))
    regs[0x208] = pack((28, 7, 0), (18, 21, 16))
    with pytest.raises(HardwareProbeError):
        validate_core_timings(decode_umc_timings(regs, "DDR4"), "DDR4")


def test_adapter_reads_ddr4_with_mutex_and_allowlist_only():
    fake, adapter = make_fake("DDR4")
    snapshot = adapter.read(make_hw("DDR4"))
    assert fake.open_called is False  # closed after the read
    assert fake.locks >= 1
    assert fake.calls and set(fake.calls) == {"ioctl_read_smn"}
    assert fake.write_called is False
    assert snapshot.adapter == "amd-umc" and "unverified" in snapshot.adapter_source
    assert snapshot.clock.effective_mts == 3800
    assert snapshot.clock.memory_type == "DDR4"
    assert snapshot.clock.command_rate == "2T"
    assert snapshot.clock.confidence == "low"
    assert snapshot.timing("tCL").value == 16
    assert snapshot.timing("tCL").confidence == "low"
    assert snapshot.timing("tRCD").value == 18
    assert snapshot.timing("tRFC").value == 350
    assert snapshot.timing("tCCD_L").value is None
    assert snapshot.timing("tRFCsb") is None
    assert any(item.key == "tRCDWR" and item.value == 20 for item in snapshot.timings)
    assert any("эксперимент" in note.lower() or "unverified" in note.lower() for note in snapshot.notes)
    assert any(key.startswith("UMC0_0x50") and value.startswith("0x") for key, value in snapshot.raw_registers.items())


def test_adapter_reads_ddr5_and_uses_active_type():
    fake, adapter = make_fake("DDR5")
    snapshot = adapter.read(make_hw("DDR5", platform="AM5", family=0x19,
                                    name="AMD Ryzen 7 7800X3D 8-Core Processor"))
    assert snapshot.clock.effective_mts == 6000
    assert snapshot.clock.command_rate == "2T"
    assert snapshot.timing("tREFI").value == 11988
    assert snapshot.timing("tRFCsb").value == 160
    assert snapshot.timing("tCKE") is None
    assert snapshot.timing("tCCD_S").value is None
    assert "0x50D6C" in " ".join(snapshot.raw_registers)
    assert fake.write_called is False


def test_adapter_requires_explicit_enable_and_narrow_platform():
    with pytest.raises(HardwareProbeError, match="отключено"):
        AmdUmcAdapter(enabled=False).read(make_hw())
    registers = registers_for("DDR4")
    registers[0x100] = 0
    fake = FakeSmn(registers)
    adapter = AmdUmcAdapter(enabled=True, smn_factory=lambda **_: fake)
    for hardware in (
        make_hw(name="AMD Ryzen 7 5700G 8-Core Processor"),
        make_hw(name="AMD Ryzen 7 7840HS w/ Radeon 780M Graphics", platform="AM5", family=0x19),
        make_hw(platform="sTRX4", name="AMD Ryzen Threadripper 3960X 24-Core"),
        make_hw(platform="AM5", family=0x19, name="AMD Ryzen 7 5800X 8-Core Processor"),
    ):
        with pytest.raises(HardwareProbeError):
            adapter.read(hardware)
    assert fake.calls == []


def test_adapter_rejects_type_mismatch_unknown_pstate_and_no_active_umc():
    fake, adapter = make_fake("DDR4")
    with pytest.raises(HardwareProbeError, match="не совпадает"):
        adapter.read(make_hw("DDR5", configured=6000))

    fake, adapter = make_fake("DDR5")
    base = 0x50000
    fake.map[base + 0xD6C] = 1
    with pytest.raises(HardwareProbeError, match="P-state"):
        adapter.read(make_hw(
            "DDR5", platform="AM5", family=0x19,
            name="AMD Ryzen 7 7800X3D 8-Core Processor",
        ))

    base_empty = 0x50000
    empty = FakeSmn({}, active_umc=0)
    empty.map = {base_empty + 0xDF0: 0xFFFFFFFF}
    empty_adapter = AmdUmcAdapter(enabled=True, smn_factory=lambda **_: empty)
    with pytest.raises(HardwareProbeError, match="активные UMC"):
        empty_adapter.read(make_hw("DDR4"))


def test_pawnio_module_integrity_allowlist():
    allowlist = module_hash_allowlist()
    assert "AMDFamily17.bin" in allowlist
    module = Path(__file__).resolve().parents[1] / "src" / "mtco" / "data" / "pawnio" / "AMDFamily17.bin"
    trusted, actual = verify_module_file(module, "AMDFamily17.bin")
    assert trusted is True
    assert actual == hashlib.sha256(module.read_bytes()).hexdigest()
    assert actual == allowlist["AMDFamily17.bin"]
    assert is_allowed_umc_smn(0x50204) and is_allowed_umc_smn(0x50000)
    assert not is_allowed_umc_smn(0x50300)
    assert not is_allowed_umc_smn(0x100)
    assert not is_allowed_umc_smn(0x50000 + 12 * 0x100000)

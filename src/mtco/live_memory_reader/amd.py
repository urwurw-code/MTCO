"""Experimental, read-only AMD UMC live timing adapter.

The adapter uses the signed PawnIO.Modules 0.2.12 ``AMDFamily17.bin`` module
(``ioctl_read_smn`` only) and an allowlist of documented UMC registers.  It is
**disabled by default** and reports every value as low-confidence/unverified:
the register map is derived from public documentation and open-source projects,
but has not been validated by this project on real AM4/AM5 hardware.

Safety properties:
* vendor+family+platform+gates fail closed (desktop AM4/AM5 only, no APU,
  mobile, Threadripper or EPYC);
* all reads happen while holding the shared ``Global\\Access_PCI`` mutex;
* sentinel values, unknown DRAM type, non-P0 DDR5 P-state, implausible clocks
  and inconsistent core timings abort the read instead of showing guessed data;
* there is no write path: the only executed module function is
  ``ioctl_read_smn``.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from mtco.core.errors import HardwareProbeError
from mtco.core.models import (
    Confidence,
    HardwareSnapshot,
    LiveMemorySnapshot,
    MemoryClockInfo,
    MemoryType,
    TimingReadValue,
)
from mtco.drivers.pawnio import PawnIOSmn, is_admin
from mtco.live_memory_reader.base import LiveMemoryAdapter
from mtco.timing_engine.definitions import TIMING_BY_KEY, applicable_keys
from mtco.timing_engine.tables import valid_frequency_range

AMD_SOURCE = "PawnIO AMDFamily17 (experimental, unverified)"
AMD_UNCERTAINTY_NOTE = (
    "Экспериментальное чтение AMD UMC: источник — регистры SMN через подписанный PawnIO "
    "AMDFamily17.bin. Карта регистров взята из публичной документации и открытых проектов, "
    "но в MTCO не проверена на реальном AM4/AM5. Значения имеют достоверность «низкая» и "
    "не должны использоваться как единственное основание для изменения BIOS."
)

SUPPORTED_AMD_FAMILIES = {0x17, 0x19, 0x1A}
UMC_COUNT = 12
UMC_BASE = 0x50000
UMC_STRIDE = 0x100000


class AmdGateError(HardwareProbeError):
    """The platform is outside the deliberately narrow AMD experimental scope."""


def amd_gate(hardware: HardwareSnapshot, memory_type: MemoryType | None = None) -> str | None:
    """Return a human-readable reason when AMD reading must not start, else None."""
    cpu = hardware.cpu
    if cpu.vendor != "AMD":
        return "адаптер AMD UMC применяется только к процессорам AMD"
    mtype = memory_type or hardware.memory_type
    if mtype not in (MemoryType.DDR4, MemoryType.DDR5):
        return "поддерживается только DDR4/DDR5; LPDDR/неизвестный тип не читаются"
    platform = (cpu.platform or "").upper()
    if platform not in {"AM4", "AM5"}:
        return "экспериментальный адаптер разрешён только для настольных платформ AM4/AM5"
    if cpu.family not in SUPPORTED_AMD_FAMILIES:
        return "семейство CPU не входит в проверяемый набор 0x17/0x19/0x1A (family=" + str(cpu.family) + ")"
    name = (cpu.name or "").lower()
    generation = (cpu.generation or "").lower()
    if "threadripper" in name or "epyc" in name or "athlon" in name or "athlon" in generation:
        return "Threadripper/EPYC/Athlon исключены из экспериментального адаптера"
    if "mobile" in name or "laptop" in name or "apu" in name:
        return "мобильные/APU-процессоры исключены: у них другой memory P-state и WCK"
    if re.search(r"\b\d{4}(?:ge|g|gt|hx|hs|h|u)\b", name):
        return "APU/мобильный Ryzen (суффикс G/GE/GT/H/HS/HX/U) исключён из чтения UMC"
    ryzen_model = re.search(r"\bryzen\s+[3579]\s+(?:pro\s+)?(\d{4})", name)
    if ryzen_model:
        series = ryzen_model.group(1)[0]
        if platform == "AM4" and series not in {"1", "2", "3", "4", "5"}:
            return "модель Ryzen не соответствует платформе AM4 (ожидаются серии 1000–5000)"
        if platform == "AM5" and series not in {"7", "8", "9"}:
            return "модель Ryzen не соответствует платформе AM5 (ожидаются серии 7000–9000)"
    if platform == "AM4" and cpu.family not in {0x17, 0x19}:
        return "для AM4 допустимы семейства 0x17/0x19"
    if platform == "AM5" and cpu.family not in {0x19, 0x1A}:
        return "для AM5 допустимы семейства 0x19/0x1A"
    if not hardware.modules:
        return "SMBIOS не сообщил модули памяти; тип DRAM нельзя перепроверить"
    return None


def _bits(word: int, high: int, low: int) -> int:
    width = high - low + 1
    return (int(word) >> low) & ((1 << width) - 1)


def _valid_word(word: int | None) -> bool:
    return word is not None and word not in (0, 0xFFFFFFFF)


def decode_umc_clock(word: int, memory_type: str | MemoryType) -> tuple[int, float]:
    """Return ``(effective_mts, memclk_mhz)`` from UMC 0x50200.

    DDR4: MEMCLK = ratio[6:0] / 3 * 100 MHz, data rate = 2 * MEMCLK.
    DDR5: MEMCLK = word[15:0] MHz, data rate = 2 * MEMCLK.
    """
    mtype = MemoryType.parse(memory_type)
    if not _valid_word(word):
        raise AmdGateError("регистр частоты UMC 0x50200 пуст или содержит sentinel 0xFFFFFFFF")
    if mtype is MemoryType.DDR4:
        ratio = word & 0x7F
        if ratio == 0:
            raise AmdGateError("DDR4 MEMCLK ratio в 0x50200 равен нулю")
        memclk = ratio / 3.0 * 100.0
    elif mtype is MemoryType.DDR5:
        memclk = float(word & 0xFFFF)
        if memclk == 0:
            raise AmdGateError("DDR5 MEMCLK в 0x50200 равен нулю")
    else:
        raise AmdGateError(f"тип памяти {mtype.value} не поддерживается AMD UMC адаптером")
    effective = int(round(2.0 * memclk))
    low, high = valid_frequency_range(mtype)
    if not low <= effective <= high:
        raise AmdGateError(
            f"частота {effective} MT/s, рассчитанная из 0x50200, вне правдоподобного диапазона "
            f"{low}–{high} для {mtype.value}"
        )
    return effective, memclk


def decode_command_rate(word: int, memory_type: str | MemoryType) -> str:
    """Return '1T'/'2T' from the Cmd2T bit (1 means 2T)."""
    mtype = MemoryType.parse(memory_type)
    if not _valid_word(word):
        return "Unavailable"
    bit = 10 if mtype is MemoryType.DDR4 else 17
    return "2T" if (word >> bit) & 1 else "1T"


def decode_umc_timings(
    registers: Mapping[int, int | None],
    memory_type: str | MemoryType,
    *,
    cs: int = 0,
) -> dict[str, int | None]:
    """Decode offsets relative to one UMC base into MTCO keys.

    Missing, zero or ``0xFFFFFFFF`` registers become ``None`` for the affected
    fields.  ``tRCDWR`` and ``tCWL`` are controller extras; canonical ``tRCD``
    is tRCDRD.  ``tCCD_L``/``tCCD_S`` are intentionally unavailable because
    their decode is AGESA-dependent and not verified.
    """
    mtype = MemoryType.parse(memory_type)
    if cs not in (0, 1, 2, 3):
        raise ValueError("CS index must be 0..3")
    regs = {int(k): v for k, v in registers.items()}

    def get(offset: int) -> int | None:
        word = regs.get(offset)
        return word if _valid_word(word) else None

    def field(offset: int, high: int, low: int) -> int | None:
        word = get(offset)
        if word is None:
            return None
        value = _bits(word, high, low)
        return value if value > 0 else None

    values: dict[str, int | None] = {}
    values["tCL"] = field(0x204, 5, 0)
    values["tRAS"] = field(0x204, 14, 8)
    values["tRCD"] = field(0x204, 21, 16)
    values["tRCDWR"] = field(0x204, 29, 24)
    values["tRC"] = field(0x208, 7, 0)
    values["tRP"] = field(0x208, 21, 16)
    values["tRRD_S"] = field(0x20C, 4, 0)
    values["tRRD_L"] = field(0x20C, 12, 8)
    values["tRTP"] = field(0x20C, 28, 24)
    values["tFAW"] = field(0x210, 7, 0)
    values["tCWL"] = field(0x214, 5, 0)
    values["tWTR_S"] = field(0x214, 12, 8)
    values["tWTR_L"] = field(0x214, 22, 16)
    values["tWR"] = field(0x218, 7, 0)
    values["tRDRD_DD"] = field(0x220, 3, 0)
    values["tRDRD_SD"] = field(0x220, 11, 8)
    values["tRDRD_SC"] = field(0x220, 19, 16)
    values["tRDRD_SCL"] = field(0x220, 29, 24)
    values["tWRWR_DD"] = field(0x224, 3, 0)
    values["tWRWR_SD"] = field(0x224, 11, 8)
    values["tWRWR_SC"] = field(0x224, 19, 16)
    values["tWRWR_SCL"] = field(0x224, 29, 24)
    rdwr_high = 12 if mtype is MemoryType.DDR4 else 13
    values["tRDWR"] = field(0x228, rdwr_high, 8)
    values["tWRRD"] = field(0x228, 3, 0)
    values["tREFI"] = field(0x230, 15, 0)
    if mtype is MemoryType.DDR4:
        values["tCKE"] = field(0x254, 28, 24)
    else:
        values["tCKE"] = None
    rfc = get(0x260 + 4 * cs)
    if mtype is MemoryType.DDR4:
        values["tRFC"] = _bits(rfc, 10, 0) if rfc is not None else None
        values["tRFC2"] = _bits(rfc, 21, 11) if rfc is not None else None
        values["tRFCsb"] = None
        rfc_secondary = None
    else:
        values["tRFC"] = _bits(rfc, 15, 0) if rfc is not None else None
        values["tRFC2"] = _bits(rfc, 31, 16) if rfc is not None else None
        rfc_secondary = get(0x2C0 + 4 * cs)
        values["tRFCsb"] = _bits(rfc_secondary, 10, 0) if rfc_secondary is not None else None
    for key in ("tRFC", "tRFC2", "tRFCsb"):
        if not values.get(key):
            values[key] = None
    values["tCCD_L"] = None
    values["tCCD_S"] = None
    for key in ("tCKE", "tRFCsb"):
        if key not in applicable_keys(mtype):
            values[key] = None
    return values


def validate_core_timings(values: Mapping[str, int | None], memory_type: str | MemoryType) -> None:
    """Fail closed on impossible primary relationships before exposing data."""
    mtype = MemoryType.parse(memory_type)
    required = ("tCL", "tRCD", "tRP", "tRAS", "tRC", "tRFC", "tREFI")
    for key in required:
        if values.get(key) is None:
            raise AmdGateError(f"обязательное поле {key} не прочитано")
    for key, low, high in (
        ("tCL", 2, 100), ("tRCD", 2, 100), ("tRP", 2, 100),
        ("tRAS", 2, 128), ("tRC", 8, 256),
    ):
        value = int(values[key] or 0)
        if not low <= value <= high:
            raise AmdGateError(f"{key}={value} вне правдоподобного диапазона {low}–{high}")
    if int(values["tRAS"]) < int(values["tRCD"]):
        raise AmdGateError("tRAS меньше tRCDRD — вероятно, прочитан неверный регистр/тип DRAM")
    expected_rc = int(values["tRAS"]) + int(values["tRP"])
    if abs(int(values["tRC"]) - expected_rc) > 2:
        raise AmdGateError(
            f"tRC={values['tRC']} не согласуется с tRAS+tRP={expected_rc} (±2); чтение отклонено"
        )
    rfc_low, rfc_high = (160, 1500) if mtype is MemoryType.DDR4 else (200, 3000)
    rfc = int(values["tRFC"] or 0)
    if not rfc_low <= rfc <= rfc_high:
        raise AmdGateError(f"tRFC={rfc} вне диапазона {rfc_low}–{rfc_high}")
    tREFI = int(values["tREFI"] or 0)
    if not 500 <= tREFI <= 100000:
        raise AmdGateError(f"tREFI={tREFI} вне диапазона 500–100000")


def _read_optional(read, address: int, raw: dict[str, str], key: str) -> int | None:
    try:
        word = int(read(address)) & 0xFFFFFFFF
    except Exception as exc:  # missing UMC/read error: let CS/presence decide
        raw[key] = f"read-error: {exc}"
        return None
    raw[key] = f"0x{word:08X}"
    return word


def _collect_channel(smn: Any, index: int, raw: dict[str, str]) -> dict[str, Any] | None:
    base = UMC_BASE + index * UMC_STRIDE
    status = _read_optional(smn.read_smn, base + 0xDF0, raw, f"UMC{index}_0x50DF0")
    if not _valid_word(status) or (status & (1 << 19)):
        return None
    primary: list[int] = []
    secondary: list[int] = []
    for cs in range(4):
        word = _read_optional(smn.read_smn, base + 4 * cs, raw, f"UMC{index}_0x50{4 * cs:03X}")
        if word and (word & 1):
            primary.append(cs)
        word2 = _read_optional(smn.read_smn, base + 0x10 + 4 * cs, raw, f"UMC{index}_0x50{0x10 + 4 * cs:03X}")
        if word2 and (word2 & 1):
            secondary.append(cs)
    if not primary and not secondary:
        return None
    if not primary:
        raise AmdGateError(
            f"UMC{index}: включены только secondary CS ({secondary}); такой layout не поддерживается v1"
        )
    dram_word = _read_optional(smn.read_smn, base + 0x100, raw, f"UMC{index}_0x50100")
    # DramType code 0 means DDR4, so an all-zero word is a legitimate value
    # here; only a failed/sentinel read is rejected.
    if dram_word is None or dram_word == 0xFFFFFFFF:
        raise AmdGateError(f"UMC{index}: регистр DramType 0x50100 не прочитан (sentinel)")
    dram_code = dram_word & 0x7
    type_map = {0: MemoryType.DDR4, 1: MemoryType.DDR5}
    if dram_code not in type_map:
        raise AmdGateError(f"UMC{index}: DramType={dram_code} не поддерживается (только DDR4/DDR5)")
    mtype = type_map[dram_code]
    pstate = 0
    if mtype is MemoryType.DDR5:
        ps_word = _read_optional(smn.read_smn, base + 0xD6C, raw, f"UMC{index}_0x50D6C")
        if ps_word is None or ps_word == 0xFFFFFFFF:
            raise AmdGateError(f"UMC{index}: активный memory P-state не прочитан")
        pstate = ps_word & 0x7
        if pstate > 3:
            raise AmdGateError(f"UMC{index}: memory P-state={pstate} вне диапазона 0..3")
        if pstate != 0:
            raise AmdGateError(
                f"UMC{index}: активен memory P-state {pstate}; экспериментальный v1 читает только P0"
            )
    clock_word = _read_optional(smn.read_smn, base + 0x200, raw, f"UMC{index}_0x50200")
    if clock_word is None:
        raise AmdGateError(f"UMC{index}: частота 0x50200 не прочитана")
    effective, memclk = decode_umc_clock(clock_word, mtype)
    command_rate = decode_command_rate(clock_word, mtype)
    registers: dict[int, int | None] = {}
    for offset in (
        0x204, 0x208, 0x20C, 0x210, 0x214, 0x218, 0x220, 0x224, 0x228, 0x230, 0x254,
    ):
        registers[offset] = _read_optional(smn.read_smn, base + offset, raw, f"UMC{index}_0x{offset:X}")
    for cs in primary:
        offset = 0x260 + 4 * cs
        registers[offset] = _read_optional(smn.read_smn, base + offset, raw, f"UMC{index}_0x{offset:X}")
        if mtype is MemoryType.DDR5:
            offset = 0x2C0 + 4 * cs
            registers[offset] = _read_optional(smn.read_smn, base + offset, raw, f"UMC{index}_0x{offset:X}")
    # Use tRFC from the first enabled CS; additional populated CS registers
    # remain in raw_registers so a user can inspect them.
    values = decode_umc_timings(registers, mtype, cs=primary[0])
    validate_core_timings(values, mtype)
    return {
        "index": index, "type": mtype, "type_code": dram_code, "pstate": pstate,
        "primary_cs": primary, "secondary_cs": secondary, "clock_word": clock_word,
        "effective_mts": effective, "memclk_mhz": memclk, "command_rate": command_rate,
        "timings": values, "registers": registers,
    }


class AmdUmcAdapter(LiveMemoryAdapter):
    name = "amd-umc"
    source = AMD_SOURCE

    def __init__(
        self,
        *,
        dll_path: str = "",
        modules_dir: str = "",
        enabled: bool = False,
        smn_factory: Any = None,
    ) -> None:
        self.dll_path = dll_path
        self.modules_dir = modules_dir
        self.enabled = bool(enabled)
        self._smn_factory = smn_factory or PawnIOSmn

    def read(self, hardware: HardwareSnapshot, configured_mts: int | None = None) -> LiveMemorySnapshot:
        if not self.enabled:
            raise AmdGateError(
                "Экспериментальное чтение AMD UMC отключено. Включите его в Настройках только для "
                "диагностики на настольной AM4/AM5: значения не проверены на реальном железе."
            )
        mtype = hardware.memory_type
        reason = amd_gate(hardware, mtype)
        if reason:
            raise AmdGateError(reason)
        raw: dict[str, str] = {}
        smn = self._smn_factory(dll_path=self.dll_path, modules_dir=self.modules_dir)
        with smn:
            with smn.lock():
                channels: list[dict[str, Any]] = []
                for index in range(UMC_COUNT):
                    channel = _collect_channel(smn, index, raw)
                    if channel is not None:
                        channels.append(channel)
        if not channels:
            raise AmdGateError(
                "активные UMC-каналы не найдены (нет включённых CS или все UMC сообщают sentinel); тайминги не показаны"
            )
        first = channels[0]
        detected_type = first["type"]
        if detected_type is not mtype:
            raise AmdGateError(
                f"тип DRAM в UMC ({detected_type.value}) не совпадает с SMBIOS ({mtype.value}); чтение отклонено"
            )
        for channel in channels[1:]:
            if channel["type"] is not mtype:
                raise AmdGateError("UMC-каналы сообщают разные типы DRAM; чтение отклонено")
        smbios_mts = configured_mts
        if smbios_mts is None:
            speeds = [m.configured_speed_mts for m in hardware.modules if m.configured_speed_mts]
            smbios_mts = max(speeds) if speeds else None
        notes = [AMD_UNCERTAINTY_NOTE]
        if smbios_mts and abs(int(smbios_mts) - int(first["effective_mts"])) > 100:
            notes.append(
                f"Частота из UMC ({first['effective_mts']} MT/s) отличается от SMBIOS ({smbios_mts} MT/s); "
                "показано значение регистра, но его следует сверить с эталонной утилитой."
            )
        if len(channels) > 1:
            differing = [
                key for key in first["timings"]
                if any(c["timings"].get(key) != first["timings"].get(key) for c in channels[1:])
            ]
            if differing:
                notes.append(
                    "UMC-каналы различаются по полям: " + ", ".join(differing)
                    + f". Показан UMC{first['index']}; остальные UMC требуют проверки."
                )
        snapshot = LiveMemorySnapshot(
            adapter=self.name,
            adapter_source=AMD_SOURCE,
            driver_available=True,
            admin=is_admin(),
            notes=notes,
            raw_registers=raw,
        )
        clock = MemoryClockInfo(
            effective_mts=int(first["effective_mts"]),
            dclk_mhz=round(first["memclk_mhz"], 2),
            memory_type=mtype.value,
            gear="Unavailable",
            gear_source="AMD UMC does not expose Intel Gear mode",
            mclk_mhz=round(first["memclk_mhz"], 2),
            uclk_mode="Unavailable",
            command_rate=first["command_rate"],
            source=f"{AMD_SOURCE}: UMC{first['index']}@0x{UMC_BASE + first['index'] * UMC_STRIDE:X} 0x50200",
            confidence=Confidence.LOW.value,
        )
        snapshot.clock = clock
        source_text = f"{AMD_SOURCE}: UMC{first['index']} registers"
        for key in applicable_keys(mtype):
            spec = TIMING_BY_KEY[key]
            if key == "CommandRate":
                snapshot.timings.append(TimingReadValue(
                    key=key, label=spec.label_ru, group=spec.group.value, value=None, unit="",
                    source=source_text, confidence=Confidence.LOW.value,
                    raw_register="UMC 0x50200 Cmd2T bit",
                    note="Command Rate прочитан из Cmd2T; см. clock.command_rate.",
                ))
                snapshot.readings.append(TimingReadValue(
                    key="CommandRate", label="Command Rate", group=spec.group.value, value=None, unit="",
                    source=source_text, confidence=Confidence.LOW.value,
                    raw_register="UMC 0x50200 Cmd2T bit",
                    note=str(first["command_rate"]),
                ))
                continue
            value = first["timings"].get(key)
            register = _REGISTER_HINTS.get(key, "")
            snapshot.timings.append(TimingReadValue(
                key=key, label=spec.label_ru, group=spec.group.value, value=value, unit="cycles",
                source=source_text if value is not None else f"Unavailable ({AMD_SOURCE})",
                confidence=Confidence.LOW.value if value is not None else Confidence.UNKNOWN.value,
                raw_register=register,
                note=(
                    "Экспериментальное чтение AMD UMC (unverified); не эталон измерения."
                    if value is not None else
                    "Недоступно: tCCD_L/tCCD_S в v1 не декодируются (AGESA-зависимо), либо регистр пуст."
                ),
            ))
        for key in ("tRCDWR", "tCWL"):
            value = first["timings"].get(key)
            snapshot.timings.append(TimingReadValue(
                key=key, label=key, group="Additional", value=value, unit="cycles",
                source=source_text if value is not None else f"Unavailable ({AMD_SOURCE})",
                confidence=Confidence.LOW.value if value is not None else Confidence.UNKNOWN.value,
                raw_register=_REGISTER_HINTS.get(key, ""),
                note="Дополнительное поле контроллера (нет в каноническом списке калькулятора). tRCD = tRCDRD.",
            ))
        snapshot.notes.append(
            "Показаны только UMC-каналы с включённым CS; UMC не сопоставляется с буквами каналов SMBIOS. "
            "Команда чтения выполнялась под мьютексом Global\\Access_PCI; запись в SMN/BIOS/SPD не выполняется."
        )
        return snapshot


_REGISTER_HINTS = {
    "tCL": "0x50204[5:0]", "tRAS": "0x50204[14:8]", "tRCD": "0x50204[21:16] (tRCDRD)",
    "tRCDWR": "0x50204[29:24]", "tRC": "0x50208[7:0]", "tRP": "0x50208[21:16]",
    "tRRD_S": "0x5020C[4:0]", "tRRD_L": "0x5020C[12:8]", "tRTP": "0x5020C[28:24]",
    "tFAW": "0x50210[7:0] (DDR5) / [6:0] (DDR4)", "tCWL": "0x50214[5:0]",
    "tWTR_S": "0x50214[12:8]", "tWTR_L": "0x50214[22:16]", "tWR": "0x50218[7:0]",
    "tRDRD_DD": "0x50220[3:0]", "tRDRD_SD": "0x50220[11:8]", "tRDRD_SC": "0x50220[19:16]",
    "tRDRD_SCL": "0x50220[29:24]", "tWRWR_DD": "0x50224[3:0]", "tWRWR_SD": "0x50224[11:8]",
    "tWRWR_SC": "0x50224[19:16]", "tWRWR_SCL": "0x50224[29:24]",
    "tRDWR": "0x50228[13:8] (DDR5) / [12:8] (DDR4)", "tWRRD": "0x50228[3:0]",
    "tREFI": "0x50230[15:0]", "tCKE": "0x50254[28:24]",
    "tRFC": "0x50260+4*CS low bits", "tRFC2": "0x50260+4*CS high bits",
    "tRFCsb": "0x502C0+4*CS[10:0]",
}

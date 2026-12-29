"""Intel Core 12th–14th generation live timing adapter (MCHBAR, read-only).

Register map (Intel 12th Gen Core datasheet Vol. 2, MCHBAR ``TC_*`` registers;
13th/14th Gen reuse the same fields):

* ``MCHBAR+0x5918`` SA_PERF_STATUS — QCLK ratio; ``MCHBAR+0x5E04`` MC_BIOS_DATA
  holds the QCLK reference selector and Gear; ``MCHBAR+0xD800`` MAD_INTER_CHANNEL
  holds the DRAM type.
* Channel A/B bases ``MC0: 0xE000 / 0xE800``, ``MC1: 0x1E000 / 0x1E800``.
* Timing fields are decoded from TC_PRE/TC_ACT/TC_RFTP/TC_RDRD/TC_RDWR/
  TC_WRRD/TC_WRWR/TC_PWRDN/TC_SRFTP/TC_SREXITTP.

The module ``IntelMCHBAR.bin`` (PawnIO.Modules 0.2.12) itself refuses offsets
outside the mapped MCHBAR window and exposes only reads.  This project never
loads or calls any MSR write function.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from mtco.core.errors import HardwareProbeError
from mtco.core.logging_config import get_logger
from mtco.core.models import (
    Confidence,
    HardwareSnapshot,
    LiveMemorySnapshot,
    MemoryClockInfo,
    MemoryType,
    TimingReadValue,
)
from mtco.drivers.pawnio import PawnIOClient, PawnIOError, is_admin
from mtco.live_memory_reader.base import LiveMemoryAdapter
from mtco.timing_engine.definitions import TIMING_BY_KEY, applicable_keys
from mtco.timing_engine.tables import valid_frequency_range

log = get_logger(__name__)

SUPPORTED_INTEL_MODELS = {0x97, 0x9A, 0xB7, 0xBA, 0xBF}

_CHANNELS = (
    ("MC0-A", 0xE000, 0xD80C, 0x007F007F),
    ("MC0-B", 0xE800, 0xD810, 0x007F007F),
    ("MC1-A", 0x1E000, 0x1D80C, 0x007F007F),
    ("MC1-B", 0x1E800, 0x1D810, 0x007F007F),
)

# (output key, group, offset from channel base, size, bits high:low, register name)
_FIELDS: tuple[tuple[str, str, int, int, str, str], ...] = (
    ("tCL", "Primary", 0x070, 4, "22:16", "TC_ODT"),
    ("tRCD", "Primary", 0x000, 8, "58:51", "TC_PRE"),
    ("tRP", "Primary", 0x000, 8, "7:0", "TC_PRE"),
    ("tRAS", "Primary", 0x000, 8, "50:42", "TC_PRE"),
    ("tCWL", "Secondary", 0x070, 4, "31:24", "TC_ODT"),
    ("tRDPRE", "Secondary", 0x000, 8, "19:13", "TC_PRE"),
    ("tWRPRE", "Secondary", 0x000, 8, "41:32", "TC_PRE"),
    ("tFAW", "Secondary", 0x008, 4, "8:0", "TC_ACT"),
    ("tRRD_L", "Secondary", 0x008, 4, "14:9", "TC_ACT"),
    ("tRRD_S", "Secondary", 0x008, 4, "21:15", "TC_ACT"),
    ("tRFC", "Secondary", 0x43C, 4, "30:18", "TC_RFTP"),
    ("tREFI", "Secondary", 0x43C, 4, "17:0", "TC_RFTP"),
    ("tRDRD_SCL", "Tertiary", 0x00C, 4, "6:0", "TC_RDRD (sg)"),
    ("tRDRD_SC", "Tertiary", 0x00C, 4, "14:8", "TC_RDRD (dg)"),
    ("tRDRD_SD", "Tertiary", 0x00C, 4, "23:16", "TC_RDRD (dr)"),
    ("tRDRD_DD", "Tertiary", 0x00C, 4, "31:24", "TC_RDRD (dd)"),
    ("tRDWR_sg", "Tertiary", 0x010, 4, "7:0", "TC_RDWR (sg)"),
    ("tRDWR_dg", "Tertiary", 0x010, 4, "15:8", "TC_RDWR (dg)"),
    ("tRDWR_dr", "Tertiary", 0x010, 4, "23:16", "TC_RDWR (dr)"),
    ("tRDWR_dd", "Tertiary", 0x010, 4, "31:24", "TC_RDWR (dd)"),
    ("tWRRD_sg", "Tertiary", 0x014, 4, "8:0", "TC_WRRD (sg)"),
    ("tWRRD_dg", "Tertiary", 0x014, 4, "17:9", "TC_WRRD (dg)"),
    ("tWRRD_dr", "Tertiary", 0x014, 4, "24:18", "TC_WRRD (dr)"),
    ("tWRRD_dd", "Tertiary", 0x014, 4, "31:25", "TC_WRRD (dd)"),
    ("tWRWR_SCL", "Tertiary", 0x018, 4, "6:0", "TC_WRWR (sg)"),
    ("tWRWR_SC", "Tertiary", 0x018, 4, "14:8", "TC_WRWR (dg)"),
    ("tWRWR_SD", "Tertiary", 0x018, 4, "22:16", "TC_WRWR (dr)"),
    ("tWRWR_DD", "Tertiary", 0x018, 4, "31:24", "TC_WRWR (dd)"),
    ("tCKE", "Tertiary", 0x050, 4, "6:0", "TC_PWRDN"),
    ("tXP", "Tertiary", 0x050, 4, "13:7", "TC_PWRDN"),
    ("tXPDLL", "Tertiary", 0x050, 4, "20:14", "TC_PWRDN"),
    ("tXSDLL", "Tertiary", 0x440, 4, "12:0", "TC_SRFTP"),
    ("tXSR", "Tertiary", 0x4C0, 8, "12:0", "TC_SREXITTP"),
)

_MEMORY_TYPES = {0: "DDR4", 1: "DDR5", 2: "LPDDR5", 3: "LPDDR4"}
_GEAR_LABELS = {0: "Gear 1 (1:1)", 1: "Gear 2 (1:2)", 2: "Gear 4 (1:4)"}
_CR_LABELS = {0: "1N", 1: "2N", 2: "3N", 3: "N:1"}


def _hex(value: str) -> int:
    return int(value, 16)


def _extract(raw: int, bits: str) -> int:
    parts = bits.split(":")
    high = int(parts[0])
    low = int(parts[1]) if len(parts) > 1 else high
    width = high - low + 1
    return (raw >> low) & ((1 << width) - 1)


class _Mchbar:
    def __init__(self, client: PawnIOClient) -> None:
        self.client = client
        self.cache: dict[tuple[int, int], int] = {}

    def read(self, offset: int, size: int = 4) -> int:
        key = (offset, size)
        if key not in self.cache:
            function = "ioctl_read_qword" if size == 8 else "ioctl_read_dword"
            out = self.client.execute(function, [offset], 1)
            if not out:
                raise PawnIOError(f"{function} не вернул значение")
            self.cache[key] = int(out[0])
        return self.cache[key]


@dataclass(slots=True)
class _ChannelData:
    name: str
    base: int
    values: dict[str, int | None]
    raw_cache: dict[tuple[int, int], int]


class IntelMchbarAdapter(LiveMemoryAdapter):
    name = "intel-mchbar"
    source = "PawnIO IntelMCHBAR (hardware registers, read-only)"

    def __init__(self, *, dll_path: str = "", modules_dir: str = "") -> None:
        self._dll_path = dll_path
        self._modules_dir = modules_dir

    def read(self, hardware: HardwareSnapshot, configured_mts: int | None = None) -> LiveMemorySnapshot:
        cpu = hardware.cpu
        if cpu.vendor != "Intel" or cpu.model not in SUPPORTED_INTEL_MODELS:
            raise HardwareProbeError(
                "Живое чтение таймингов реализовано для Intel Core 12–14 поколения "
                f"(family 6, model 0x97/0x9A/0xB7/0xBA/0xBF); обнаружено: {cpu.vendor} model={cpu.model}."
            )
        if not is_admin():
            raise HardwareProbeError("Для аппаратного чтения MCHBAR нужны права администратора.")
        snapshot = LiveMemorySnapshot(
            adapter=self.name,
            adapter_source=self.source,
            admin=True,
            driver_available=True,
        )
        client = PawnIOClient("IntelMCHBAR.bin", dll_path=self._dll_path, modules_dir=self._modules_dir)
        try:
            client.open()
            bar = _Mchbar(client)
            snapshot.raw_registers["mchbar_addr"] = ""
            try:
                addr = client.execute("ioctl_get_mchbar_addr", [0], 1)
                if addr:
                    snapshot.raw_registers["mchbar_addr"] = f"0x{addr[0]:X}"
            except PawnIOError:
                pass
            self._read_from_bar(bar, hardware, configured_mts, snapshot)
            return snapshot
        except PawnIOError as exc:
            raise HardwareProbeError(f"Intel MCHBAR недоступен: {exc}") from exc
        finally:
            client.close()

    def _read_from_bar(
        self,
        bar: _Mchbar,
        hardware: HardwareSnapshot,
        configured_mts: int | None,
        snapshot: LiveMemorySnapshot,
    ) -> None:
        bios = bar.read(0x5E04, 4)
        snapshot.raw_registers["MC_BIOS_DATA@0x5E04"] = f"0x{bios:08X}"
        perf = bar.read(0x5918, 4)
        snapshot.raw_registers["SA_PERF_STATUS@0x5918"] = f"0x{perf:08X}"
        inter = bar.read(0xD800, 4)
        snapshot.raw_registers["MAD_INTER_CHANNEL@0xD800"] = f"0x{inter:08X}"
        reg_type = _MEMORY_TYPES.get(inter & 0x7, "")
        mtype = MemoryType.parse(reg_type) if reg_type in {"DDR4", "DDR5"} else hardware.memory_type
        if mtype is MemoryType.UNKNOWN:
            mtype = MemoryType.DDR5 if reg_type == "DDR5" else MemoryType.DDR4
        notes: list[str] = []
        if reg_type and hardware.memory_type is not MemoryType.UNKNOWN and reg_type != hardware.memory_type.value:
            notes.append(
                f"Тип памяти в регистре контроллера ({reg_type}) отличается от SMBIOS ({hardware.memory_type.value}); "
                "для расшифровки используется регистр."
            )
        if reg_type not in {"DDR4", "DDR5"}:
            notes.append(f"Тип памяти в MAD_INTER_CHANNEL не распознан (raw={reg_type or 'n/a'}); использован тип из оборудования.")

        # Presence and channel data.
        all_channels: list[_ChannelData] = []
        for name, base, presence_offset, mask in _CHANNELS:
            try:
                present_raw = bar.read(presence_offset, 4)
            except PawnIOError:
                present_raw = 0xFFFFFFFF
            if present_raw == 0xFFFFFFFF or (present_raw & mask) == 0:
                continue
            values: dict[str, int | None] = {}
            for key, _group, offset, size, bits, _register in _FIELDS:
                try:
                    raw = bar.read(base + offset, size)
                except PawnIOError:
                    values[key] = None
                    continue
                value = _extract(raw, bits)
                values[key] = int(value) if value > 0 else None
            if values.get("tCL") is None or values.get("tRFC") is None:
                continue
            all_channels.append(_ChannelData(name=name, base=base, values=values, raw_cache={}))
        if not all_channels:
            raise HardwareProbeError(
                "MCHBAR доступен, но ни один канал памяти не отмечен как заполненный; "
                "чтение таймингов остановлено, чтобы не показать нулевые значения."
            )
        # Presence registers on some ADL/RPL boards mirror one populated
        # pattern across all channel bases, so they cannot tell which physical
        # channels carry DIMMs.  Prefer the SMBIOS DeviceLocator mapping
        # (ControllerN-ChannelX) to choose real channels; use the DIMM count
        # only as an explicit, documented fallback.
        by_name = {c.name: c for c in all_channels}
        expected: list[str] = []
        for module in hardware.modules:
            found = re.search(r"Controller\s*(\d+).*?Channel\s*([A-D])", module.locator or "", re.I)
            if found:
                expected.append(f"MC{found.group(1)}-{found.group(2).upper()}")
        # de-duplicate preserving order
        expected = list(dict.fromkeys(expected))
        channels_source = ""
        if expected and all(name in by_name for name in expected):
            channels = [by_name[name] for name in expected]
            channels_source = "SMBIOS DeviceLocator (ControllerN-ChannelX)"
            if len(channels) != len(all_channels):
                snapshot.notes.append(
                    f"Регистры каналов B/A на этой платформе читаются зеркально ({', '.join(by_name)}); "
                    f"реально заполненные каналы выбраны по SMBIOS: {', '.join(expected)}."
                )
        else:
            count = max(1, min(len(all_channels), len(hardware.modules) or 1))
            channels = all_channels[:count]
            channels_source = "Inferred from DIMM count (channel presence registers not discriminating)"
            snapshot.notes.append(
                "Регистры присутствия/таймингов каналов на этой платформе не позволяют достоверно отличить заполненные каналы "
                f"(прочитаны все: {', '.join(by_name)}). Показаны первые {count} канал(а) по числу модулей SMBIOS; "
                "проверьте соответствие каналов физическим слотам."
            )
        snapshot.notes.extend(notes)
        snapshot.raw_registers["channels_present"] = ", ".join(c.name for c in channels)
        snapshot.raw_registers["channels_source"] = channels_source
        snapshot.raw_registers["channels_read_all"] = ", ".join(by_name)

        # Memory clock: QCLK ratio (bits 9:2 of SA_PERF_STATUS) × reference × gear × 0.5.
        ratio = _extract(perf, "9:2")
        ref_sel = _extract(bios, "11:8")
        ref_mhz = {0: 133.333333, 1: 100.0}.get(ref_sel)
        gear_sel = _extract(bios, "13:12")
        gear_factor = {0: 1.0, 1: 2.0, 2: 4.0}.get(gear_sel)
        gear_label = _GEAR_LABELS.get(gear_sel, "Unavailable")
        dclk: float | None = None
        effective: int | None = None
        if ratio > 0 and ref_mhz is not None and gear_factor is not None:
            dclk = round(ratio * ref_mhz * gear_factor * 0.5, 2)
            effective = int(round(dclk * 2.0))
        elif ratio > 0:
            notes.append("Регистр Gear/Reference содержит неопределённую комбинацию; частота не рассчитана.")
        smbios_mts = configured_mts
        if smbios_mts is None:
            speeds = [m.configured_speed_mts for m in hardware.modules if m.configured_speed_mts]
            smbios_mts = max(speeds) if speeds else None
        clock_conf = Confidence.HIGH.value if effective else Confidence.UNKNOWN.value
        clock_source = "PawnIO IntelMCHBAR: SA_PERF_STATUS@0x5918, MC_BIOS_DATA@0x5E04 (hardware registers)"
        if effective and smbios_mts and abs(effective - smbios_mts) > 60:
            # Match the conservative check used by open hardware monitors:
            # DDR4 can read exactly 2x too high depending on platform/bios;
            # only halve when the match becomes exact within tolerance.
            if mtype is MemoryType.DDR4 and abs(effective - 2 * smbios_mts) <= 120 and dclk:
                dclk = round(dclk / 2.0, 2)
                effective = int(round(dclk * 2.0))
                clock_conf = Confidence.MEDIUM.value
                notes.append(
                    f"Регистр дал {effective * 2} MT/s, ровно вдвое больше SMBIOS ({smbios_mts} MT/s); "
                    f"частота DCLK уменьшена вдвое по правилу для DDR4. Требуется сверка с CPU-Z/HWiNFO."
                )
            else:
                clock_conf = Confidence.MEDIUM.value
                notes.append(
                    f"Частота из регистров ({effective} MT/s) не совпадает с SMBIOS ({smbios_mts} MT/s) в пределах 60 MT/s. "
                    "Показано аппаратное значение; проверьте его в CPU-Z/HWiNFO."
                )
        elif effective and smbios_mts:
            notes.append(f"Частота из регистров ({effective} MT/s) согласуется с SMBIOS ({smbios_mts} MT/s).")
        if effective and smbios_mts is None:
            notes.append("SMBIOS не сообщил частоту; показана частота, рассчитанная из регистров.")
        reference_mhz = round(ref_mhz, 3) if ref_mhz else None
        snapshot.notes.append(
            f"Расчёт DCLK: QCLK_RATIO={ratio} × {reference_mhz or '?'} МГц × Gear-фактор {gear_factor or '?'} × 0.5 = {dclk or '?'} МГц."
        )
        cr = None
        try:
            cr_code = _extract(bar.read(channels[0].base + 0x088, 4), "4:3")
            cr = _CR_LABELS.get(cr_code)
        except PawnIOError:
            cr = None
        ring_mhz: float | None = None
        ring_ratio = _extract(perf, "31:24")
        if ring_ratio:
            ring_mhz = float(ring_ratio * 100)
        memory_type_valid = mtype in (MemoryType.DDR4, MemoryType.DDR5)
        snapshot.clock = MemoryClockInfo(
            effective_mts=effective,
            dclk_mhz=dclk,
            memory_type=mtype.value,
            voltage_v=None,
            gear=gear_label,
            gear_source="MC_BIOS_DATA@0x5E04 bits 13:12 (hardware register)",
            fclk_mhz=None,
            uclk_mhz=None,
            mclk_mhz=dclk,
            uclk_mode="Unavailable",
            command_rate=cr or "Unavailable",
            source=clock_source,
            confidence=clock_conf,
        )
        if ring_mhz:
            snapshot.raw_registers["ring_mhz"] = f"{ring_mhz:.0f}"
        snapshot.notes = _dedupe(snapshot.notes + notes)
        if not memory_type_valid:
            snapshot.notes.append("Адаптер MCHBAR поддерживает DDR4/DDR5; для этого типа памяти тайминги не расшифровываются.")
            self._fill_unavailable(snapshot, mtype)
            return

        # Populate timing readings.  Channel A/channel 0 is shown; differences
        # between populated channels are reported instead of hidden.
        first = channels[0]
        diffs: list[str] = []
        for key, _group, _offset, _size, _bits, _register in _FIELDS:
            base_value = first.values.get(key)
            if any(c.values.get(key) != base_value for c in channels[1:]):
                diffs.append(key)
        if diffs:
            snapshot.notes.append(
                "Каналы различаются по полям: " + ", ".join(diffs) + f". Показаны значения канала {first.name}; остальные каналы требуют отдельной проверки."
            )
        for key in applicable_keys(mtype):
            spec = TIMING_BY_KEY[key]
            if key == "CommandRate":
                snapshot.timings.append(
                    TimingReadValue(key=key, label=spec.label_ru, group=spec.group.value, value=None, unit="",
                                    source="PawnIO IntelMCHBAR" if cr else "Unavailable",
                                    confidence=Confidence.MEDIUM.value if cr else Confidence.UNKNOWN.value,
                                    raw_register="SC_GS_CFG+0x088 bits 4:3", note="Command Rate прочитан отдельно от таймингов; см. поле контроллера.")
                )
                if cr:
                    snapshot.readings.append(
                        TimingReadValue(key="CommandRate", label="Command Rate", group="Primary", value=None, unit="",
                                        source="PawnIO IntelMCHBAR", confidence=Confidence.MEDIUM.value,
                                        raw_register="SC_GS_CFG+0x088 bits 4:3", note=cr)
                    )
                continue
            if key in first.values:
                value = first.values.get(key)
                raw_bits = next((bits for k, _g, _o, _s, bits, _r in _FIELDS if k == key), "")
                register = next((r for k, _g, _o, _s, _b, r in _FIELDS if k == key), "")
                snapshot.timings.append(
                    TimingReadValue(key=key, label=spec.label_ru, group=spec.group.value, value=value, unit="cycles",
                                    source="PawnIO IntelMCHBAR" if value is not None else "Unavailable (register read 0 or failed)",
                                    confidence=Confidence.MEDIUM.value if value is not None else Confidence.UNKNOWN.value,
                                    raw_register=f"base 0x{first.base:X} + 0x{next((o for k, _g, o, _s, _b, _r in _FIELDS if k == key), 0):X} [{register} bits {raw_bits}]",
                                    note="Прямое чтение регистра контроллера памяти; не измерение программным таймером.")
                )
            elif any(k == key for k, *_ in _FIELDS):
                snapshot.timings.append(
                    TimingReadValue(key=key, label=spec.label_ru, group=spec.group.value, value=None, unit="cycles",
                                    source="Unavailable (not exposed by the Intel 12–14 Gen MCHBAR map)",
                                    confidence=Confidence.UNKNOWN.value)
                )
        # Extra hardware fields exposed by the controller but not part of the
        # canonical list: expose them under their controller names.
        canonical = set(applicable_keys(mtype, include_command_rate=False))
        for key, group, offset, _size, bits, register in _FIELDS:
            if key in canonical:
                continue
            if key == "tCKE" and mtype is MemoryType.DDR5:
                continue  # tCKE is not a DDR5 parameter
            value = first.values.get(key)
            snapshot.timings.append(
                TimingReadValue(key=key, label=key, group=group, value=value, unit="cycles",
                                source="PawnIO IntelMCHBAR" if value is not None else "Unavailable (register read 0 or failed)",
                                confidence=Confidence.MEDIUM.value if value is not None else Confidence.UNKNOWN.value,
                                raw_register=f"base 0x{first.base:X} + 0x{offset:X} [{register} bits {bits}]",
                                note="Дополнительное поле контроллера (нет в каноническом списке калькулятора).")
            )
        snapshot.notes.append(
            "Тайминги считаны напрямую из регистров Intel MCHBAR. Карта регистров 12–14 поколений основана на документации Intel "
            "и открытых проектах; на этом конкретном CPU она не сверялась с CPU-Z, поэтому достоверность — средняя."
        )
        snapshot.notes.append("Температура модулей/напряжения памяти через этот адаптер недоступны; они не подставляются предположительно.")

    @staticmethod
    def _fill_unavailable(snapshot: LiveMemorySnapshot, mtype: MemoryType) -> None:
        for key in applicable_keys(mtype):
            spec = TIMING_BY_KEY[key]
            snapshot.timings.append(
                TimingReadValue(key=key, label=spec.label_ru, group=spec.group.value, value=None,
                                unit="" if key == "CommandRate" else "cycles", source="Unavailable",
                                confidence=Confidence.UNKNOWN.value)
            )


def _dedupe(items: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        if item and item not in seen:
            seen.add(item)
            result.append(item)
    return result

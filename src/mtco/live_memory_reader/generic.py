"""SMBIOS-based fallback: reports clocks but never invents live timings."""

from __future__ import annotations

from mtco.core.models import (
    Confidence,
    HardwareSnapshot,
    LiveMemorySnapshot,
    MemoryClockInfo,
    MemoryType,
    TimingReadValue,
)
from mtco.core.logging_config import get_logger
from mtco.live_memory_reader.base import LiveMemoryAdapter
from mtco.timing_engine.definitions import TIMING_BY_KEY, applicable_keys
from mtco.timing_engine.tables import valid_frequency_range

log = get_logger(__name__)


class SmbiosMemoryAdapter(LiveMemoryAdapter):
    name = "smbios"
    source = "SMBIOS (firmware-reported, not a live hardware register)"

    def read(self, hardware: HardwareSnapshot, configured_mts: int | None = None) -> LiveMemorySnapshot:
        snapshot = LiveMemorySnapshot(
            adapter=self.name,
            adapter_source=self.source,
            driver_available=False,
            notes=[],
        )
        modules = hardware.modules
        mtype = hardware.memory_type
        configured = configured_mts
        if configured is None:
            speeds = [m.configured_speed_mts for m in modules if m.configured_speed_mts and m.configured_speed_mts > 0]
            if not speeds and modules:
                speeds = [m.rated_speed_mts for m in modules if m.rated_speed_mts and m.rated_speed_mts > 0]
            configured = max(speeds) if speeds else None
        voltage = next((m.voltage_v for m in modules if m.voltage_v), None)
        low, high = valid_frequency_range(mtype) if mtype is not MemoryType.UNKNOWN else (4000, 12000)
        dclk = round(configured / 2.0, 1) if configured else None
        status = "SMBIOS" if configured else "Unavailable"
        confidence = Confidence.MEDIUM.value if configured else Confidence.UNKNOWN.value
        if configured and not low <= configured <= high * 2:
            confidence = Confidence.LOW.value
            snapshot.notes.append(
                f"Значение SMBIOS ConfiguredClockSpeed={configured} выглядит необычно для {mtype.value}; проверьте источник."
            )
        source_text = (
            f"SMBIOS ConfiguredClockSpeed (снимок BIOS/прошивки, считан {hardware.generated_at})"
            if configured else "SMBIOS не сообщил ConfiguredClockSpeed"
        )
        gear = "Unavailable"
        uclk_mode = "Unavailable"
        snapshot.clock = MemoryClockInfo(
            effective_mts=configured,
            dclk_mhz=dclk,
            memory_type=mtype.value,
            voltage_v=voltage,
            gear=gear,
            gear_source="SMBIOS does not expose Intel Gear mode",
            fclk_mhz=None,
            uclk_mhz=None,
            mclk_mhz=dclk,
            uclk_mode=uclk_mode,
            command_rate="Unavailable",
            source=source_text,
            confidence=confidence,
        )
        snapshot.notes.append(
            "SMBIOS сообщает частоту, записанную прошивкой при загрузке; это не измерение в реальном времени. "
            "Текущие тайминги через SMBIOS недоступны."
        )
        if configured:
            snapshot.notes.append(
                "Реальная частота может меняться (DPLL/динамическое управление), а BIOS может округлять значение. "
                "Для аппаратного подтверждения нужен платформенный адаптер (Intel MCHBAR и т. п.)."
            )
        for key in applicable_keys(mtype):
            if key == "CommandRate":
                snapshot.timings.append(
                    TimingReadValue(key=key, label=TIMING_BY_KEY[key].label_ru, group=TIMING_BY_KEY[key].group.value,
                                    value=None, unit="", source="Unavailable", confidence=Confidence.UNKNOWN.value,
                                    note="SMBIOS не предоставляет Command Rate.")
                )
            else:
                snapshot.timings.append(
                    TimingReadValue(key=key, label=TIMING_BY_KEY[key].label_ru, group=TIMING_BY_KEY[key].group.value,
                                    value=None, source="Unavailable", confidence=Confidence.UNKNOWN.value,
                                    note="SMBIOS не предоставляет текущие тайминги; требуется аппаратный адаптер.")
                )
        return snapshot

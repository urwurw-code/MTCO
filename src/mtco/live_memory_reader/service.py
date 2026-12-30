"""Selection and orchestration of live memory adapters."""

from __future__ import annotations

from typing import Any

from mtco.core.errors import HardwareProbeError
from mtco.core.logging_config import get_logger
from mtco.core.models import HardwareSnapshot, LiveMemorySnapshot, MemoryType
from mtco.core.settings import SettingsService
from mtco.drivers.pawnio import driver_status, find_pawnio_dll, find_pawnio_module, is_admin
from mtco.live_memory_reader.amd import AmdUmcAdapter, amd_gate
from mtco.live_memory_reader.generic import SmbiosMemoryAdapter
from mtco.live_memory_reader.intel import SUPPORTED_INTEL_MODELS, IntelMchbarAdapter

log = get_logger(__name__)


class LiveMemoryReaderService:
    def __init__(self, settings: SettingsService | None = None) -> None:
        self.settings = settings
        self._dll = str(settings.get("pawnio_dll", "") or "") if settings else ""
        self._modules = str(settings.get("pawnio_modules_dir", "") or "") if settings else ""

    def capabilities(self, hardware: HardwareSnapshot | None = None) -> dict[str, Any]:
        """Describe which live source will be attempted; no hardware access."""
        info = driver_status(self._dll, self._modules)
        intel_available = bool(
            info["dll_found"] and info["admin"]
            and info["modules"].get("IntelMCHBAR.bin")
            and hardware is not None and hardware.cpu.vendor == "Intel"
            and hardware.cpu.model in SUPPORTED_INTEL_MODELS
        )
        info["intel_mchbar_adapter"] = intel_available
        amd_enabled = bool(self.settings.get("amd_live_experimental", False)) if self.settings else False
        amd_module = bool(info["modules"].get("AMDFamily17.bin"))
        amd_available = bool(
            amd_enabled and info["dll_found"] and info["admin"] and amd_module
            and hardware is not None and hardware.cpu.vendor == "AMD"
            and amd_gate(hardware) is None
        )
        info["amd_umc_adapter"] = amd_available
        info["amd_live_experimental"] = amd_enabled
        if hardware is not None and hardware.cpu.vendor == "AMD":
            reason = amd_gate(hardware)
            if not amd_enabled:
                info["hint"] = (
                    "AMD UMC (экспериментально, не проверено) выключен. Доступны SPD, частота из SMBIOS, "
                    "калькулятор/оптимизатор и рекомендации FCLK/UCLK. Включить чтение можно в Настройках."
                )
            elif reason:
                info["hint"] = f"AMD UMC включён, но чтение отклонено: {reason}. Показаны только данные SMBIOS."
            elif not (info["dll_found"] and info["admin"] and amd_module):
                info["hint"] = (
                    "AMD UMC включён, но нужны PawnIO, права администратора и модуль AMDFamily17.bin. "
                    "Показаны только данные SMBIOS."
                )
            else:
                info["hint"] = (
                    "AMD UMC: экспериментальное чтение через PawnIO AMDFamily17 включено. Значения не проверены "
                    "на реальном AM4/AM5, достоверность низкая; перед вводом в BIOS сверьте с эталоном."
                )
        elif hardware is not None and hardware.cpu.vendor == "Intel" and hardware.cpu.model not in SUPPORTED_INTEL_MODELS:
            info["hint"] = (
                "Intel MCHBAR адаптер поддерживает 12–14 поколения; для этого CPU доступна только частота из SMBIOS."
            )
        return info

    def read(self, hardware: HardwareSnapshot, preferred: str = "auto") -> LiveMemorySnapshot:
        """Read live data; never raises for adapter unavailability (GUI safe)."""
        fallback = SmbiosMemoryAdapter().read(hardware)
        if preferred == "smbios":
            fallback.notes.append("Пользователь выбрал только SMBIOS; аппаратные адаптеры не запускались.")
            return fallback
        adapter: Any = None
        if hardware.cpu.vendor == "Intel":
            if hardware.cpu.model in SUPPORTED_INTEL_MODELS:
                adapter = IntelMchbarAdapter(dll_path=self._dll, modules_dir=self._modules)
            else:
                fallback.notes.append(
                    f"Intel MCHBAR адаптер не поддерживает model={hardware.cpu.model}; показаны только данные SMBIOS."
                )
                return fallback
        elif hardware.cpu.vendor == "AMD":
            if not (bool(self.settings.get("amd_live_experimental", False)) if self.settings else False):
                fallback.notes.append(
                    "AMD UMC: экспериментальное чтение выключено (Настройки → AMD UMC). "
                    "Показаны только сведения SMBIOS/SPD."
                )
                return fallback
            reason = amd_gate(hardware)
            if reason:
                fallback.notes.append(f"AMD UMC недоступен: {reason}. Показаны только сведения SMBIOS/SPD.")
                return fallback
            adapter = AmdUmcAdapter(
                dll_path=self._dll, modules_dir=self._modules, enabled=True,
            )
        else:
            fallback.notes.append("Производитель CPU не распознан как Intel/AMD; аппаратный адаптер не выбран.")
            return fallback
        if preferred == "auto" and not (find_pawnio_dll(self._dll) and is_admin()):
            fallback.notes.append(
                "Папка/библиотека PawnIO не найдена или программа запущена без прав администратора. "
                "Аппаратные тайминги недоступны; показаны только сведения SMBIOS. Установите PawnIO и перезапустите от администратора."
            )
            return fallback
        try:
            live = adapter.read(hardware)
        except Exception as exc:
            log.info("Live adapter %s unavailable: %s", getattr(adapter, "name", "?"), exc)
            fallback.notes.append(f"Адаптер {getattr(adapter, 'name', '?')} недоступен: {exc}")
            return fallback
        # Adapter data are authoritative for fields it exposed.  Fill only
        # clearly missing, non-measured context (memory type, SMBIOS clock)
        # where useful; never copy SMBIOS timings into timing slots.
        if live.clock.memory_type in ("", MemoryType.UNKNOWN.value):
            live.clock.memory_type = fallback.clock.memory_type
        if live.clock.effective_mts is None and fallback.clock.effective_mts:
            live.clock.effective_mts = fallback.clock.effective_mts
            live.clock.dclk_mhz = fallback.clock.dclk_mhz
            live.clock.source += " | frequency fallback: SMBIOS"
            live.clock.confidence = "medium"
            live.notes.append("Адаптер не дал частоту; показана частота из SMBIOS (не измерение).")
        if live.clock.voltage_v is None and fallback.clock.voltage_v is not None:
            live.clock.voltage_v = fallback.clock.voltage_v
            live.notes.append("Напряжение памяти взято из SMBIOS (firmware-reported), а не из аппаратного датчика.")
        live.admin = is_admin()
        return live

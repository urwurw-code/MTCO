"""Hardware detection orchestration and manual-entry fallback."""

from __future__ import annotations

import json
import sys
from typing import Any

from mtco.core.config import package_data_dir
from mtco.core.logging_config import get_logger
from mtco.core.models import (
    Confidence,
    CpuInfo,
    HardwareSnapshot,
    MemoryModuleInfo,
    MemoryType,
    MotherboardInfo,
    utc_now,
)
from mtco.core.platforms import PlatformProfile, get_platform, match_platform
from mtco.cpu_detection import CpuDetector
from mtco.database.repositories import SettingsStore
from mtco.hardware_detection.windows_cim import first_row, query_windows_hardware, read_cpu_registry, rows
from mtco.memory_detection import MemoryDetector, detect_topology
from mtco.motherboard_detection import MotherboardDetector
from mtco.motherboard_database import MotherboardDatabase

log = get_logger(__name__)


class HardwareDetectionService:
    def __init__(self, board_db: MotherboardDatabase | None = None, settings: SettingsStore | None = None) -> None:
        self.board_db = board_db or MotherboardDatabase()
        self.settings = settings

    def detect(self, prefer_manual: bool = False) -> HardwareSnapshot:
        if prefer_manual and self.settings is not None:
            raw_manual = self.settings.get("manual_hardware")
            if raw_manual:
                try:
                    payload = json.loads(raw_manual)
                    if isinstance(payload, dict) and payload.get("cpu_name"):
                        snapshot = manual_snapshot(payload, self.board_db)
                        snapshot.warnings.append("Используются данные ручного ввода оборудования (автоопределение отключено пользователем).")
                        return snapshot
                except (ValueError, TypeError) as exc:
                    log.warning("Manual hardware payload invalid: %s", exc)
        if sys.platform != "win32":
            snapshot = HardwareSnapshot(is_windows=False, generated_at=utc_now())
            snapshot.warnings.append("Программа запущена не в Windows: автоматическое определение оборудования недоступно.")
            return snapshot
        try:
            raw = query_windows_hardware()
            return self._build_snapshot(raw, read_cpu_registry())
        except Exception as exc:  # the GUI must remain usable when WMI fails
            log.exception("Hardware detection failed")
            snapshot = HardwareSnapshot(is_windows=True, generated_at=utc_now())
            snapshot.warnings.append(
                f"Автоматическое определение оборудования не удалось: {exc}. "
                "Можно ввести оборудование вручную на вкладке Memory Info или повторить сканирование."
            )
            snapshot.sources["hardware"] = "Unavailable"
            return snapshot

    def _build_snapshot(self, raw: dict[str, Any], registry: dict[str, Any]) -> HardwareSnapshot:
        computer = first_row(raw, "computer")
        baseboard = first_row(raw, "baseboard")
        bios = first_row(raw, "bios")
        processor = first_row(raw, "processors")
        os_row = first_row(raw, "os")
        array_rows = rows(raw, "memory_array")
        total_slots: int | None = None
        if array_rows:
            values = []
            for row in array_rows:
                try:
                    values.append(int(row.get("MemoryDevices")))
                except (TypeError, ValueError):
                    pass
            total_slots = max(values) if values else None

        cpu = CpuDetector().detect(processor, registry)
        modules = MemoryDetector().detect(rows(raw, "memory"))
        module_types = sorted({m.memory_type for m in modules if m.memory_type != MemoryType.UNKNOWN.value})
        board, board_record = MotherboardDetector(self.board_db).detect(baseboard, bios, cpu, module_types, total_slots)
        topology = detect_topology(modules, total_slots)
        snapshot = HardwareSnapshot(
            generated_at=utc_now(),
            cpu=cpu,
            motherboard=board,
            modules=modules,
            total_memory_gib=round(sum(m.capacity_gib for m in modules), 2),
            used_slots=len(modules),
            channels_populated=int(topology["channel_count"]),
            topology=str(topology["summary"]),
            is_windows=True,
            sources={
                "CPU": cpu.source,
                "Motherboard": board.source,
                "BIOS": "SMBIOS Win32_BIOS",
                "Memory": "SMBIOS Win32_PhysicalMemory",
                "DIMM slots": "SMBIOS Win32_PhysicalMemoryArray",
                "OS": "SMBIOS Win32_OperatingSystem",
                "topology": topology["channel_source"],
            },
        )
        snapshot.sources["os_caption"] = str(os_row.get("Caption") or "")
        snapshot.sources["os_build"] = str(os_row.get("BuildNumber") or "")
        snapshot.sources["computer_manufacturer"] = str(computer.get("Manufacturer") or "")
        snapshot.sources["computer_model"] = str(computer.get("Model") or "")
        snapshot.sources["bios_vendor"] = str(bios.get("Manufacturer") or "")

        mtype = snapshot.memory_type
        profile: PlatformProfile | None = None
        if board_record is not None and board_record.platform_profile:
            candidate = get_platform(board_record.platform_profile)
            if candidate is not None and (mtype is MemoryType.UNKNOWN or mtype.value in candidate.memory_types):
                profile = candidate
        if profile is None:
            profile = match_platform(cpu.vendor, cpu.name, board.chipset, mtype if mtype is not MemoryType.UNKNOWN else None)
        if profile is not None:
            snapshot.platform_profile_id = profile.id
            snapshot.platform_profile_label = profile.label_ru
        else:
            snapshot.warnings.append("Профиль платформы не распознан; используются универсальные ориентиры по типу памяти.")

        if not modules:
            snapshot.warnings.append("SMBIOS не сообщил установленные модули памяти. Укажите оборудование вручную.")
        for module in modules:
            if module.memory_type == MemoryType.UNKNOWN.value:
                snapshot.warnings.append(f"Тип памяти для {module.locator or 'модуля'} не распознан в SMBIOS.")
        if total_slots is None:
            snapshot.warnings.append("Количество слотов DIMM не получено из SMBIOS.")
        if not board.chipset:
            snapshot.warnings.append("Чипсет не определён: нет однозначного совпадения в базе плат и в названии модели.")
        elif board.chipset_confidence != Confidence.HIGH.value:
            snapshot.warnings.append(
                f"Чипсет «{board.chipset}» определён с достоверностью «{board.chipset_confidence}» "
                f"({board.chipset_source}). Это не аппаратное измерение."
            )
        if "assumed" in str(topology["channel_source"]):
            snapshot.warnings.append(
                "Каналы памяти определены по количеству модулей: имена слотов не содержат ChannelA/ChannelB. "
                "Проверьте топологию вручную."
            )
        if cpu.notes:
            snapshot.warnings.append(f"CPU: {cpu.notes}")
        snapshot.sources["manual"] = "false"
        return snapshot


def manual_snapshot(payload: dict[str, Any], board_db: MotherboardDatabase | None = None) -> HardwareSnapshot:
    """Build a snapshot from the manual-entry form.

    This is explicitly marked ``manual_entry=True``; it is never presented as
    auto-detected hardware data.
    """
    memory_type = MemoryType.parse(payload.get("memory_type"))
    dimm_count = max(1, int(payload.get("dimm_count") or 2))
    ranks = max(1, int(payload.get("ranks_per_dimm") or 1))
    freq = int(payload.get("frequency_mts") or 0) or None
    capacity = float(payload.get("capacity_per_dimm_gib") or 0.0)
    vendor = str(payload.get("cpu_vendor") or "Intel")
    cpu_name = str(payload.get("cpu_name") or "Unknown CPU")
    from mtco.cpu_detection import classify_cpu
    cpu = classify_cpu(cpu_name, vendor, "", None, None)
    board_vendor = str(payload.get("board_vendor") or "Unknown")
    board_model = str(payload.get("board_model") or "Unknown board")
    chipset = str(payload.get("chipset") or "")
    if not chipset:
        from mtco.motherboard_detection.detector import infer_chipset
        chipset, _ = infer_chipset(board_model, cpu.vendor)
    board = MotherboardInfo(
        vendor=board_vendor,
        model=board_model,
        chipset=chipset,
        chipset_source="Manual user input",
        chipset_confidence=Confidence.LOW.value if chipset else Confidence.UNKNOWN.value,
        bios_version=str(payload.get("bios_version") or ""),
        supported_memory_types=[memory_type.value] if memory_type is not MemoryType.UNKNOWN else [],
        dimm_slots=int(payload.get("total_slots") or dimm_count),
        topology_notes=str(payload.get("topology") or f"Введено вручную: {dimm_count} модулей, {ranks} ранга/модуль"),
    )
    modules: list[MemoryModuleInfo] = []
    for index in range(dimm_count):
        channel = f"Channel {'AB'[index % 2]}" if dimm_count > 1 else "Channel A"
        modules.append(
            MemoryModuleInfo(
                index=index,
                locator=f"Manual DIMM {index + 1}",
                capacity_gib=capacity,
                rated_speed_mts=freq,
                configured_speed_mts=freq,
                memory_type=memory_type.value,
                manufacturer=str(payload.get("module_manufacturer") or "Manual entry"),
                part_number=str(payload.get("part_number") or ""),
                rank=ranks,
                channel=channel,
                source="Manual user input",
                confidence=Confidence.LOW.value,
            )
        )
    count = len(modules)
    topology = f"{'1DPC' if count <= 2 else '2DPC'}, модулей: {count}, рангов на модуль: {ranks} (введено вручную)"
    snapshot = HardwareSnapshot(
        generated_at=utc_now(),
        cpu=cpu,
        motherboard=board,
        modules=modules,
        total_memory_gib=round(sum(m.capacity_gib for m in modules), 2),
        used_slots=count,
        channels_populated=2 if count > 1 else 1,
        topology=topology,
        is_windows=False,
        manual_entry=True,
        sources={"CPU": "Manual user input", "Motherboard": "Manual user input", "Memory": "Manual user input"},
    )
    profile = match_platform(cpu.vendor, cpu.name, chipset, memory_type)
    if profile is not None:
        snapshot.platform_profile_id = profile.id
        snapshot.platform_profile_label = profile.label_ru
    snapshot.sources["manual"] = "true"
    return snapshot

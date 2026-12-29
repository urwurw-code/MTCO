"""Shared GUI application state and change signals."""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal

from mtco.app_context import AppContext
from mtco.core.models import HardwareSnapshot, LiveMemorySnapshot, OptimizationGoal, TimingPlan
from mtco.core.platforms import get_platform, match_platform
from mtco.spd_decoder.models import SpdModule
from mtco.timing_engine import CalculatorRequest


class AppState(QObject):
    hardware_changed = Signal()
    live_changed = Signal()
    spd_changed = Signal()
    profiles_changed = Signal()
    optimization_changed = Signal()
    databases_changed = Signal()
    scan_changed = Signal()

    def __init__(self, context: AppContext) -> None:
        super().__init__()
        self.ctx = context
        self.hardware: HardwareSnapshot | None = None
        self.live: LiveMemorySnapshot | None = None
        self.spd_modules: list[SpdModule] = []
        self.spd_meta: dict = {}
        self.spd_error: str = ""
        self.last_optimization = None
        self.last_optimization_request: CalculatorRequest | None = None
        self.scanning: bool = False
        self.scan_stage: str = ""
        self.scan_error: str = ""
        self.initial_scan_done: bool = False

    # ----------------------------------------------------------- SPD helpers
    def replace_hardware_spd(self, modules: list[SpdModule]) -> None:
        self.spd_modules = [m for m in self.spd_modules if not m.source.startswith("PawnIO SMBus")] + list(modules)

    def add_loaded_spd(self, module: SpdModule) -> None:
        module.source = "file"
        self.spd_modules.append(module)

    def get_spd(self, index: int) -> SpdModule | None:
        if 0 <= index < len(self.spd_modules):
            return self.spd_modules[index]
        return None

    def hardware_spd(self) -> list[SpdModule]:
        return [m for m in self.spd_modules if m.source.startswith("PawnIO SMBus")]

    # ------------------------------------------------------ request defaults
    def base_request(self, language: str | None = None) -> CalculatorRequest:
        hw = self.hardware
        live = self.live
        language = language or self.ctx.language
        mtype = hw.memory_type if hw else None
        if mtype is None or mtype.value == "Unknown":
            mtype = "DDR5" if live and live.clock.memory_type == "DDR5" else "DDR4"
        freq = 0
        if live and live.clock.effective_mts:
            freq = live.clock.effective_mts
        elif hw and hw.modules:
            speeds = [m.configured_speed_mts or m.rated_speed_mts for m in hw.modules if m.configured_speed_mts or m.rated_speed_mts]
            freq = max(speeds) if speeds else 0
        if not freq:
            freq = {"DDR3": 1600, "DDR4": 3600, "DDR5": 6000}.get(mtype, 6000)
        dimms = len(hw.modules) if hw and hw.modules else 2
        ranks = 1
        if hw:
            ranks = max((m.rank or 1) for m in hw.modules) if hw.modules else 1
        vendor = hw.cpu.vendor if hw else ""
        cpu_name = hw.cpu.name if hw else ""
        chipset = hw.motherboard.chipset if hw else ""
        profile_id = ""
        if hw and hw.platform_profile_id:
            profile = get_platform(hw.platform_profile_id)
            if profile is not None and mtype in profile.memory_types:
                profile_id = profile.id
        if not profile_id:
            profile = match_platform(vendor, cpu_name, chipset, mtype)
            profile_id = profile.id if profile else ""
        return CalculatorRequest(
            memory_type=mtype,
            frequency_mts=int(freq),
            ic_id="",
            dimm_count=max(1, int(dimms)),
            ranks_per_dimm=max(1, int(ranks)),
            vendor=vendor,
            cpu_name=cpu_name,
            chipset=chipset,
            platform_profile_id=profile_id,
            goal=OptimizationGoal.BALANCED.value,
            language=language,
        )

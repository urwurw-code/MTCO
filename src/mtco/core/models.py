"""Typed domain models shared by the core and the GUI."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class MemoryType(str, Enum):
    DDR3 = "DDR3"
    DDR4 = "DDR4"
    DDR5 = "DDR5"
    UNKNOWN = "Unknown"

    @classmethod
    def parse(cls, value: Any) -> "MemoryType":
        if isinstance(value, cls):
            return value
        text = str(value or "").upper().replace(" ", "")
        for item in cls:
            if item.value.upper() == text:
                return item
        if text in {"34", "DDR5SDRAM"}:
            return cls.DDR5
        if text in {"26", "DDR4SDRAM"}:
            return cls.DDR4
        if text in {"24", "DDR3SDRAM"}:
            return cls.DDR3
        return cls.UNKNOWN


class CpuVendor(str, Enum):
    INTEL = "Intel"
    AMD = "AMD"
    OTHER = "Other"


class Confidence(str, Enum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    UNKNOWN = "unknown"


class RiskLevel(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class VariantTier(str, Enum):
    SAFE = "Safe"
    BALANCED = "Balanced"
    PERFORMANCE = "Performance"
    EXTREME = "Extreme"
    BASELINE = "Baseline"


class OptimizationGoal(str, Enum):
    MAX_PERFORMANCE = "max_performance"
    MIN_LATENCY = "min_latency"
    MAX_BANDWIDTH = "max_bandwidth"
    BALANCED = "balanced"
    GAMING = "gaming"
    WORKLOAD = "workload"


class TestStatus(str, Enum):
    UNTESTED = "untested"
    PASSED = "passed"
    FAILED = "failed"
    ABORTED = "aborted"
    RUNNING = "running"


class TimingGroup(str, Enum):
    PRIMARY = "Primary"
    SECONDARY = "Secondary"
    TERTIARY = "Tertiary"


def _serialise(value: Any) -> Any:
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, dict):
        return {str(k): _serialise(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_serialise(v) for v in value]
    return value


class SerializableMixin:
    def to_dict(self) -> dict[str, Any]:
        return _serialise(asdict(self))  # type: ignore[call-overload]


@dataclass(slots=True)
class CpuInfo(SerializableMixin):
    vendor: str = "Unknown"
    name: str = "Unknown CPU"
    family: int | None = None
    model: int | None = None
    stepping: int | None = None
    cores: int | None = None
    threads: int | None = None
    generation: str = ""
    imc: str = ""
    platform: str = ""
    socket: str = ""
    memory_types_supported: list[str] = field(default_factory=list)
    memory_channels: int | None = None
    max_memory_speed_mts: int | None = None
    source: str = "Unavailable"
    confidence: str = Confidence.UNKNOWN.value
    notes: str = ""


@dataclass(slots=True)
class MotherboardInfo(SerializableMixin):
    vendor: str = "Unknown"
    model: str = "Unknown board"
    version: str = ""
    chipset: str = ""
    chipset_source: str = "Unavailable"
    chipset_confidence: str = Confidence.UNKNOWN.value
    bios_version: str = ""
    bios_date: str = ""
    supported_memory_types: list[str] = field(default_factory=list)
    dimm_slots: int | None = None
    topology_notes: str = ""
    source: str = "Unavailable"
    notes: str = ""


@dataclass(slots=True)
class MemoryModuleInfo(SerializableMixin):
    index: int = 0
    locator: str = ""
    bank_label: str = ""
    capacity_gib: float = 0.0
    rated_speed_mts: int | None = None
    configured_speed_mts: int | None = None
    voltage_v: float | None = None
    memory_type: str = MemoryType.UNKNOWN.value
    manufacturer: str = "Unknown"
    part_number: str = ""
    serial_number: str = ""
    revision: str = ""
    form_factor: str = ""
    data_width: int | None = None
    total_width: int | None = None
    rank: int | None = None
    device_width: int | None = None
    channel: str = ""
    dram_manufacturer: str = ""
    dram_stepping: str = ""
    source: str = "SMBIOS"
    confidence: str = Confidence.MEDIUM.value
    notes: str = ""


@dataclass(slots=True)
class HardwareSnapshot(SerializableMixin):
    generated_at: str = field(default_factory=utc_now)
    cpu: CpuInfo = field(default_factory=CpuInfo)
    motherboard: MotherboardInfo = field(default_factory=MotherboardInfo)
    modules: list[MemoryModuleInfo] = field(default_factory=list)
    total_memory_gib: float = 0.0
    used_slots: int = 0
    channels_populated: int = 0
    topology: str = ""
    is_windows: bool = False
    platform_profile_id: str = ""
    platform_profile_label: str = ""
    warnings: list[str] = field(default_factory=list)
    sources: dict[str, str] = field(default_factory=dict)
    manual_entry: bool = False

    @property
    def memory_type(self) -> MemoryType:
        types = [MemoryType.parse(m.memory_type) for m in self.modules]
        known = [t for t in types if t is not MemoryType.UNKNOWN]
        return known[0] if known else MemoryType.UNKNOWN


@dataclass(slots=True)
class TimingReadValue(SerializableMixin):
    key: str
    label: str
    group: str
    value: int | None = None
    unit: str = "cycles"
    source: str = "Unavailable"
    confidence: str = Confidence.UNKNOWN.value
    raw_register: str = ""
    note: str = ""
    derived: bool = False


@dataclass(slots=True)
class MemoryClockInfo(SerializableMixin):
    effective_mts: int | None = None
    dclk_mhz: float | None = None
    memory_type: str = MemoryType.UNKNOWN.value
    voltage_v: float | None = None
    gear: str = ""
    gear_source: str = "Unavailable"
    fclk_mhz: float | None = None
    uclk_mhz: float | None = None
    mclk_mhz: float | None = None
    uclk_mode: str = ""
    command_rate: str = ""
    source: str = "Unavailable"
    confidence: str = Confidence.UNKNOWN.value


@dataclass(slots=True)
class LiveMemorySnapshot(SerializableMixin):
    generated_at: str = field(default_factory=utc_now)
    clock: MemoryClockInfo = field(default_factory=MemoryClockInfo)
    timings: list[TimingReadValue] = field(default_factory=list)
    adapter: str = ""
    adapter_source: str = "Unavailable"
    driver_available: bool = False
    admin: bool = False
    notes: list[str] = field(default_factory=list)
    raw_registers: dict[str, str] = field(default_factory=dict)
    readings: list[TimingReadValue] = field(default_factory=list)

    def timing(self, key: str) -> TimingReadValue | None:
        for item in self.timings:
            if item.key == key:
                return item
        return None


@dataclass(slots=True)
class TimingPlan(SerializableMixin):
    name: str = ""
    tier: str = VariantTier.SAFE.value
    goal: str = OptimizationGoal.BALANCED.value
    memory_type: str = MemoryType.DDR5.value
    frequency_mts: int = 0
    timings: dict[str, Any] = field(default_factory=dict)
    voltages: dict[str, float] = field(default_factory=dict)
    cas_latency_ns: float | None = None
    bandwidth_gbs: float | None = None
    channels: int = 2
    base_latency_ns: float | None = None
    base_bandwidth_gbs: float | None = None
    latency_gain_pct: float | None = None
    bandwidth_gain_pct: float | None = None
    risk: str = RiskLevel.LOW.value
    risk_score: int = 0
    warnings: list[str] = field(default_factory=list)
    stability_required: bool = True
    stability_advice: str = ""
    ic_id: str = ""
    ic_label: str = "JEDEC generic baseline"
    ic_confidence: str = Confidence.LOW.value
    reference_mts: int = 0
    reference_mts_used: int = 0
    platform_profile: str = ""
    platform_label: str = ""
    gear: str = ""
    fclk_mhz: int | None = None
    uclk_mode: str = ""
    dimm_count: int = 2
    ranks_per_dimm: int = 1
    objective_label_ru: str = ""
    notes: list[str] = field(default_factory=list)
    validation: list[str] = field(default_factory=list)
    computed_at: str = field(default_factory=utc_now)
    profile_id: str = ""

    def timings_display(self) -> str:
        return " ".join(
            f"{k}={self.timings[k]}"
            for k in ("tCL", "tRCD", "tRP", "tRAS")
            if k in self.timings
        )


@dataclass(slots=True)
class TestRun(SerializableMixin):
    __test__ = False  # prevent pytest from treating this model as a test class

    id: str = ""
    profile_id: str = ""
    profile_name: str = ""
    tool: str = ""
    tool_path: str = ""
    status: str = TestStatus.UNTESTED.value
    started_at: str = ""
    finished_at: str = ""
    exit_code: int | None = None
    errors: int | None = None
    log_path: str = ""
    command: str = ""
    notes: str = ""
    evidence: str = ""
    error_count_source: str = ""
    whea_errors: int | None = None
    whea_events: list[dict[str, Any]] = field(default_factory=list)
    max_cpu_temp_c: float | None = None
    max_spd_temp_c: float | None = None
    monitor_samples: int = 0
    duration_s: float | None = None
    monitor_path: str = ""


@dataclass(slots=True)
class ProfileRecord(SerializableMixin):
    id: str = ""
    name: str = ""
    created_at: str = field(default_factory=utc_now)
    updated_at: str = field(default_factory=utc_now)
    status: str = TestStatus.UNTESTED.value
    source: str = "calculator"
    notes: str = ""
    plan: dict[str, Any] = field(default_factory=dict)
    hardware: dict[str, Any] = field(default_factory=dict)
    tags: list[str] = field(default_factory=list)
    is_favorite: bool = False


@dataclass(slots=True)
class ValidationIssue(SerializableMixin):
    severity: str = "warning"
    code: str = ""
    message: str = ""

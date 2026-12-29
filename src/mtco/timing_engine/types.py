"""Request and reference dataclasses for the timing engine."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from mtco.core.models import Confidence, MemoryType, OptimizationGoal


@dataclass(slots=True)
class CalculatorRequest:
    memory_type: str = MemoryType.DDR5.value
    frequency_mts: int = 6000
    ic_id: str = ""  # empty -> generic JEDEC-oriented baseline
    dimm_count: int = 2
    ranks_per_dimm: int = 1
    vendor: str = ""
    cpu_name: str = ""
    chipset: str = ""
    platform_profile_id: str = ""
    channels: int | None = None
    gear: str = ""
    fclk_mhz: int | None = None
    uclk_mode: str = ""
    goal: str = OptimizationGoal.BALANCED.value
    overrides: dict[str, Any] = field(default_factory=dict)
    language: str = "ru"
    name: str = ""

    def copy_with(self, **changes: Any) -> "CalculatorRequest":
        data = asdict(self)
        data.update(changes)
        return CalculatorRequest(**data)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "CalculatorRequest":
        payload = dict(data or {})
        known = set(cls.__dataclass_fields__)
        result = cls(**{k: v for k, v in payload.items() if k in known})
        result.memory_type = MemoryType.parse(result.memory_type).value
        try:
            result.goal = OptimizationGoal(result.goal).value
        except ValueError:
            result.goal = OptimizationGoal.BALANCED.value
        return result


@dataclass(slots=True)
class ReferenceProfile:
    label_ru: str
    label_en: str
    memory_type: str
    reference_mts: int
    timings: dict[str, int] = field(default_factory=dict)
    tRFC_ns: float = 350.0
    tRFC2_ns: float | None = None
    tRFCSB_ns: float | None = None
    stock_v: float = 1.2
    reference_v: float = 1.2
    oc_min_v: float = 1.2
    oc_max_v: float = 1.2
    warn_v: float = 1.5
    sweet_spot_mts: list[int] = field(default_factory=list)
    max_recommended_mts: int = 0
    max_frequency_mts: int = 0
    safe_max_mts: int = 0
    ic_id: str = ""
    is_generic: bool = True
    confidence: str = Confidence.LOW.value
    sources: list[str] = field(default_factory=list)
    notes_ru: str = ""
    notes_en: str = ""

    @property
    def vpp_v(self) -> float | None:
        return 1.8 if self.memory_type == "DDR5" else None

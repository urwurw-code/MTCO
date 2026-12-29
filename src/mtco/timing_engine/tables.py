"""Planning tables for the timing engine.

The reference profiles below are *planning baselines* assembled from JEDEC
timing structure and commonly observed overclocking practice.  They are not
measurements, not SPD dumps, and not a promise that a particular module will
run them.  Every candidate is validated for structural consistency and comes
with risk/stability guidance.
"""

from __future__ import annotations

from dataclasses import dataclass

from mtco.core.models import MemoryType, OptimizationGoal, VariantTier

# JEDEC-oriented fallback reference profiles in DRAM cycles at reference_mts.
GENERIC_REFERENCE: dict[str, dict] = {
    "DDR3": {
        "reference_mts": 1600,
        "timings": {
            "tCL": 11, "tRCD": 11, "tRP": 11, "tRAS": 28, "tRC": 39,
            "tRRD_S": 5, "tFAW": 20, "tWTR_S": 5, "tWR": 12, "tRTP": 4,
            "tCCD_S": 4, "tCKE": 4,
        },
        "tRFC_ns": 260.0, "tRFC2_ns": None, "tRFCSB_ns": None,
        "max_recommended_mts": 1866, "max_frequency_mts": 2133,
        "label_ru": "Универсальная JEDEC-ориентированная база DDR3",
        "label_en": "Generic JEDEC-oriented DDR3 baseline",
    },
    "DDR4": {
        "reference_mts": 3200,
        "timings": {
            "tCL": 22, "tRCD": 22, "tRP": 22, "tRAS": 52, "tRC": 74,
            "tRRD_S": 6, "tRRD_L": 8, "tFAW": 34, "tWTR_S": 4, "tWTR_L": 12,
            "tWR": 24, "tRTP": 12, "tCCD_L": 6, "tCCD_S": 4, "tCKE": 6,
            "tRDRD_SCL": 6, "tRDRD_SC": 6, "tRDRD_SD": 8, "tRDRD_DD": 10,
            "tWRWR_SCL": 6, "tWRWR_SC": 6, "tWRWR_SD": 8, "tWRWR_DD": 10,
            "tRDWR": 14, "tWRRD": 6,
        },
        "tRFC_ns": 350.0, "tRFC2_ns": 192.5, "tRFCSB_ns": None,
        "max_recommended_mts": 3200, "max_frequency_mts": 3600,
        "label_ru": "Универсальная JEDEC-ориентированная база DDR4",
        "label_en": "Generic JEDEC-oriented DDR4 baseline",
    },
    "DDR5": {
        "reference_mts": 4800,
        "timings": {
            "tCL": 40, "tRCD": 40, "tRP": 40, "tRAS": 77, "tRC": 117,
            "tRRD_S": 8, "tRRD_L": 8, "tFAW": 32, "tWTR_S": 8, "tWTR_L": 18,
            "tWR": 72, "tRTP": 24, "tCCD_L": 8, "tCCD_S": 8,
            "tRDRD_SCL": 8, "tRDRD_SC": 8, "tRDRD_SD": 12, "tRDRD_DD": 16,
            "tWRWR_SCL": 8, "tWRWR_SC": 8, "tWRWR_SD": 12, "tWRWR_DD": 16,
            "tRDWR": 16, "tWRRD": 8,
        },
        "tRFC_ns": 295.0, "tRFC2_ns": 160.0, "tRFCSB_ns": 130.0,
        "max_recommended_mts": 5600, "max_frequency_mts": 6000,
        "label_ru": "Универсальная JEDEC-ориентированная база DDR5",
        "label_en": "Generic JEDEC-oriented DDR5 baseline",
    },
}

# Engineering sanity floors (cycles).  They prevent absurd results from very
# aggressive tiers; they are not a substitute for IC/JEDEC minimum times.
FLOORS: dict[str, dict[str, int]] = {
    "DDR3": {
        "tCL": 5, "tRCD": 5, "tRP": 5, "tRAS": 15, "tRC": 20, "tRRD_S": 3,
        "tFAW": 12, "tWTR_S": 2, "tWR": 6, "tRTP": 3, "tCCD_S": 4, "tCKE": 3,
    },
    "DDR4": {
        "tCL": 10, "tRCD": 8, "tRP": 8, "tRAS": 22, "tRC": 30, "tRRD_S": 4,
        "tRRD_L": 4, "tFAW": 12, "tWTR_S": 2, "tWTR_L": 4, "tWR": 10, "tRTP": 4,
        "tCCD_L": 4, "tCCD_S": 4, "tCKE": 4,
        "tRDRD_SCL": 2, "tRDRD_SC": 2, "tRDRD_SD": 2, "tRDRD_DD": 2,
        "tWRWR_SCL": 2, "tWRWR_SC": 2, "tWRWR_SD": 2, "tWRWR_DD": 2,
        "tRDWR": 2, "tWRRD": 2,
    },
    "DDR5": {
        "tCL": 20, "tRCD": 16, "tRP": 16, "tRAS": 32, "tRC": 48, "tRRD_S": 4,
        "tRRD_L": 4, "tFAW": 16, "tWTR_S": 2, "tWTR_L": 8, "tWR": 24, "tRTP": 8,
        "tCCD_L": 8, "tCCD_S": 4,
        "tRDRD_SCL": 4, "tRDRD_SC": 4, "tRDRD_SD": 4, "tRDRD_DD": 4,
        "tWRWR_SCL": 4, "tWRWR_SC": 4, "tWRWR_SD": 4, "tWRWR_DD": 4,
        "tRDWR": 4, "tWRRD": 4,
    },
}

BASE_REFRESH_US = {"DDR3": 7.8, "DDR4": 7.8, "DDR5": 3.9}
MAX_TREFI = 65535


@dataclass(frozen=True)
class TierParameters:
    primary: float
    secondary: float
    tertiary: float
    refresh_multiplier: float
    command_rate: str
    risk_base: int
    voltage_mode: str  # ref | ref_plus_003 | max | stock


TIER_PARAMS: dict[VariantTier, TierParameters] = {
    VariantTier.SAFE: TierParameters(1.08, 1.06, 1.08, 1.0, "2N", 10, "ref"),
    VariantTier.BALANCED: TierParameters(1.00, 1.00, 1.00, 1.0, "1N", 24, "ref"),
    VariantTier.PERFORMANCE: TierParameters(0.95, 0.86, 0.88, 2.0, "1N", 48, "ref_plus_003"),
    VariantTier.EXTREME: TierParameters(0.90, 0.76, 0.78, 4.0, "1N", 70, "max"),
    VariantTier.BASELINE: TierParameters(1.00, 1.00, 1.00, 1.0, "1N", 20, "ref"),
}

# Objective modifiers (primary, secondary, tertiary, refresh multiplier delta).
# For Safe/Balanced only loosening (>0) modifiers are applied; tightening is
# reserved for Performance/Extreme.
OBJECTIVE_MODS: dict[OptimizationGoal, tuple[float, float, float, float]] = {
    OptimizationGoal.MAX_PERFORMANCE: (-0.01, -0.03, -0.02, 0.0),
    OptimizationGoal.MIN_LATENCY: (-0.03, 0.02, 0.0, 0.0),
    OptimizationGoal.MAX_BANDWIDTH: (0.02, -0.05, -0.02, 0.0),
    OptimizationGoal.BALANCED: (0.0, 0.0, 0.0, 0.0),
    OptimizationGoal.GAMING: (-0.01, -0.04, -0.02, 0.0),
    OptimizationGoal.WORKLOAD: (0.03, 0.04, 0.03, -0.5),
}

OBJECTIVE_LABELS: dict[OptimizationGoal, tuple[str, str]] = {
    OptimizationGoal.MAX_PERFORMANCE: ("Максимальная производительность", "Maximum performance"),
    OptimizationGoal.MIN_LATENCY: ("Минимальная задержка", "Minimum latency"),
    OptimizationGoal.MAX_BANDWIDTH: ("Максимальная пропускная способность", "Maximum bandwidth"),
    OptimizationGoal.BALANCED: ("Баланс производительности и стабильности", "Balanced performance and stability"),
    OptimizationGoal.GAMING: ("Повышение производительности в играх", "Gaming performance"),
    OptimizationGoal.WORKLOAD: ("Оптимизация для рабочих нагрузок", "Workload optimisation"),
}

TIER_LABELS: dict[VariantTier, tuple[str, str]] = {
    VariantTier.SAFE: ("Безопасный", "Safe"),
    VariantTier.BALANCED: ("Сбалансированный", "Balanced"),
    VariantTier.PERFORMANCE: ("Производительный", "Performance"),
    VariantTier.EXTREME: ("Экстремальный", "Extreme"),
    VariantTier.BASELINE: ("Исходный референс", "Baseline reference"),
}


def valid_frequency_range(memory_type: MemoryType | str) -> tuple[int, int]:
    mtype = MemoryType.parse(memory_type)
    return {
        MemoryType.DDR3: (800, 3200),
        MemoryType.DDR4: (1600, 5333),
        MemoryType.DDR5: (4000, 12000),
    }.get(mtype, (1600, 6000))

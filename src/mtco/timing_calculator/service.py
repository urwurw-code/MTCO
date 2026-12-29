"""User-facing timing calculation helpers (variants, baseline, comparison)."""

from __future__ import annotations

import copy
from typing import Any

from mtco.core.logging_config import get_logger
from mtco.core.models import TimingPlan, VariantTier
from mtco.dram_database import DramICDatabase
from mtco.timing_engine import CalculatorRequest, TimingEngine

log = get_logger(__name__)


class TimingCalculator:
    def __init__(self, ic_db: DramICDatabase | None = None, engine: TimingEngine | None = None) -> None:
        self.engine = engine or TimingEngine(ic_db)

    def calculate(self, request: CalculatorRequest, tier: VariantTier | str) -> TimingPlan:
        return self.engine.compute(request, tier)

    def variants(self, request: CalculatorRequest) -> list[TimingPlan]:
        return [self.calculate(request, tier) for tier in (VariantTier.SAFE, VariantTier.BALANCED, VariantTier.PERFORMANCE, VariantTier.EXTREME)]

    def baseline(self, request: CalculatorRequest) -> TimingPlan:
        req = request.copy_with(goal="balanced", overrides={}, name="")
        return self.calculate(req, VariantTier.BASELINE)

    @staticmethod
    def compare(plan: TimingPlan, baseline: TimingPlan) -> TimingPlan:
        """Return a copy of ``plan`` with estimated deltas vs ``baseline``."""
        result = copy.deepcopy(plan)
        result.base_latency_ns = baseline.cas_latency_ns
        result.base_bandwidth_gbs = baseline.bandwidth_gbs
        if baseline.cas_latency_ns and plan.cas_latency_ns is not None:
            result.latency_gain_pct = round((baseline.cas_latency_ns - plan.cas_latency_ns) / baseline.cas_latency_ns * 100.0, 1)
        if baseline.bandwidth_gbs and plan.bandwidth_gbs is not None:
            result.bandwidth_gain_pct = round((plan.bandwidth_gbs - baseline.bandwidth_gbs) / baseline.bandwidth_gbs * 100.0, 1)
        return result

    def with_comparison(self, request: CalculatorRequest, tier: VariantTier | str) -> TimingPlan:
        plan = self.calculate(request, tier)
        return self.compare(plan, self.baseline(request))

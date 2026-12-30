"""Generate tiered memory timing proposals with estimated gains and risks.

The optimizer proposes planning targets; it never applies BIOS settings.
Frequency per tier is selected inside documented platform/IC envelopes and
every variant is computed by the same timing engine as the manual calculator.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from typing import Any

from mtco.core.logging_config import get_logger
from mtco.core.models import MemoryType, OptimizationGoal, TimingPlan, VariantTier, utc_now
from mtco.dram_database import DramICDatabase
from mtco.timing_calculator import TimingCalculator
from mtco.timing_engine import CalculatorRequest
from mtco.timing_engine.tables import (
    OBJECTIVE_LABELS,
    TIER_LABELS,
    TIER_PARAMS,
    valid_frequency_range,
)

log = get_logger(__name__)


def _txt(language: str, ru: str, en: str) -> str:
    return en if str(language).lower().startswith("en") else ru


@dataclass(slots=True)
class OptimizationResult:
    request: dict[str, Any] = field(default_factory=dict)
    plans: list[TimingPlan] = field(default_factory=list)
    baseline: TimingPlan | None = None
    target_frequency_mts: int = 0
    allow_exceed_target: bool = False
    goal: str = OptimizationGoal.BALANCED.value
    notes: list[str] = field(default_factory=list)
    generated_at: str = field(default_factory=utc_now)

    def to_dict(self) -> dict[str, Any]:
        return {
            "request": self.request,
            "plans": [p.to_dict() for p in self.plans],
            "baseline": self.baseline.to_dict() if self.baseline else None,
            "target_frequency_mts": self.target_frequency_mts,
            "allow_exceed_target": self.allow_exceed_target,
            "goal": self.goal,
            "notes": list(self.notes),
            "generated_at": self.generated_at,
        }


class MemoryOptimizer:
    def __init__(self, calculator: TimingCalculator | None = None, ic_db: DramICDatabase | None = None) -> None:
        self.calculator = calculator or TimingCalculator(ic_db)
        self.engine = self.calculator.engine

    def optimize(
        self,
        request: CalculatorRequest,
        *,
        allow_exceed_target: bool = False,
        target_frequency_mts: int | None = None,
    ) -> OptimizationResult:
        mtype = MemoryType.parse(request.memory_type)
        if mtype is MemoryType.UNKNOWN:
            raise ValueError("Тип памяти должен быть DDR3, DDR4 или DDR5.")
        goal = OptimizationGoal(request.goal if request.goal in {g.value for g in OptimizationGoal} else OptimizationGoal.BALANCED.value)
        lang = request.language or "ru"
        target = int(target_frequency_mts if target_frequency_mts is not None else request.frequency_mts)
        low, high = valid_frequency_range(mtype)
        if not low <= target <= high:
            raise ValueError(f"Целевая частота {target} MT/s вне диапазона {low}–{high} MT/s для {mtype.value}.")
        reference = self.engine.resolve_reference(request)
        platform, _ = self.engine.resolve_platform(request)
        if platform is None:
            from mtco.core.platforms import generic_profile
            platform = generic_profile(mtype.value)
        if platform is None:  # pragma: no cover
            raise ValueError("Не найден профиль платформы")
        p_safe, p_typ, p_ext = platform.frequency_limits(
            mtype.value, int(request.dimm_count), self.engine._effective_channels(request, platform),
        )
        # A known IC can impose a lower envelope than the platform.  Generic
        # fallback uses platform envelopes but caps performance/extreme at the
        # user's target unless allow_exceed_target is explicitly requested.
        if reference.is_generic:
            ic_safe = 10 ** 9
            ic_rec = 10 ** 9
            ic_max = 10 ** 9
        else:
            ic_safe = reference.safe_max_mts or reference.reference_mts
            ic_rec = reference.max_recommended_mts or reference.reference_mts
            ic_max = reference.max_frequency_mts or ic_rec
        safe_freq = int(min(target, p_safe, ic_safe))
        balanced_freq = int(min(target, p_typ, ic_rec))
        perf_cap = int(min(p_ext, ic_rec))
        performance_freq = int(min(target, perf_cap))
        hard_cap = int(min(p_ext, ic_max))
        if allow_exceed_target:
            step = 200 if mtype is MemoryType.DDR5 else 133
            sweet = sorted(s for s in reference.sweet_spot_mts if performance_freq < s <= hard_cap)
            if sweet:
                extreme_freq = int(min(sweet))
            else:
                candidate = max(performance_freq, target) + step
                extreme_freq = int(min(hard_cap, candidate)) if hard_cap > performance_freq else performance_freq
                if extreme_freq < performance_freq:
                    extreme_freq = performance_freq
        else:
            extreme_freq = performance_freq
        # Never let Safe/Balanced exceed the user's target even with envelopes.
        safe_freq = max(low, min(safe_freq, target))
        balanced_freq = max(low, min(balanced_freq, target))
        performance_freq = max(low, min(performance_freq, target if not allow_exceed_target else max(target, performance_freq)))
        extreme_freq = max(low, extreme_freq)

        notes: list[str] = []
        if reference.is_generic:
            notes.append(_txt(lang, "DRAM IC не выбран: рекомендации основаны на универсальной JEDEC-ориентированной базе. Для точного подбора выберите чип в IC Database.", "No DRAM IC selected: recommendations use a generic JEDEC-oriented baseline. Select the IC in IC Database for a more specific proposal."))
        if safe_freq < target or balanced_freq < target:
            notes.append(_txt(lang, f"Safe/Balanced ограничены профилем платформы/IC: {safe_freq} / {balanced_freq} MT/s при цели {target} MT/s.", f"Safe/Balanced are capped by the platform/IC envelope: {safe_freq} / {balanced_freq} MT/s versus a {target} MT/s target."))
        if performance_freq < target or extreme_freq < target:
            notes.append(_txt(lang, f"Performance/Extreme ограничены допустимым потолком {min(perf_cap, hard_cap)} MT/s; превышение цели не гарантируется.", f"Performance/Extreme are capped by the {min(perf_cap, hard_cap)} MT/s envelope; exceeding the target is not guaranteed."))
        if allow_exceed_target and extreme_freq > target and extreme_freq > performance_freq:
            notes.append(_txt(lang, f"Extreme предлагает {extreme_freq} MT/s — это следующий ориентир/шаг выше цели; частота не гарантируется и требует отдельной проверки.", f"Extreme proposes {extreme_freq} MT/s, the next reference point/step above the target; the frequency is not guaranteed and needs separate validation."))
        if not allow_exceed_target:
            notes.append(_txt(lang, "Повышение частоты выше цели отключено: все варианты, кроме Safe/Balanced, используют целевую частоту (если она в пределах профиля).", "Raising frequency above the target is disabled: non-Safe/Balanced variants use the target frequency when it is inside the envelope."))
        notes.append(_txt(lang, "Прирост рассчитан относительно референсного профиля выбранного IC/JEDEC на целевой частоте и является оценкой, а не результатом теста.", "Gains are relative to the selected IC/JEDEC reference profile at the target frequency and are estimates, not test results."))
        if goal is OptimizationGoal.WORKLOAD:
            notes.append(_txt(lang, "Цель «рабочие нагрузки» уменьшает агрессию tREFI и вторичных таймингов.", "The Workload goal reduces tREFI and secondary-timing aggressiveness."))

        base_req = request.copy_with(frequency_mts=target, goal=OptimizationGoal.BALANCED.value, overrides={}, name="", language=lang)
        baseline = self.calculator.baseline(base_req)
        baseline.name = f"{_txt(lang, *TIER_LABELS[VariantTier.BASELINE])} · {target} MT/s"
        baseline.notes = [_txt(lang, "Опорный референс для расчёта прироста; не является измеренным текущим профилем.", "Reference for gain estimates; not a measured current profile.")]

        frequencies = {
            VariantTier.SAFE: safe_freq,
            VariantTier.BALANCED: balanced_freq,
            VariantTier.PERFORMANCE: performance_freq,
            VariantTier.EXTREME: extreme_freq,
        }
        plans: list[TimingPlan] = []
        for tier in (VariantTier.SAFE, VariantTier.BALANCED, VariantTier.PERFORMANCE, VariantTier.EXTREME):
            freq = max(low, int(frequencies[tier]))
            tier_req = request.copy_with(
                frequency_mts=freq,
                goal=goal.value,
                overrides=dict(request.overrides or {}),
                language=lang,
                name=f"{_txt(lang, *TIER_LABELS[tier])} · {freq} MT/s",
            )
            plan = self.calculator.calculate(tier_req, tier)
            plan = self.calculator.compare(plan, baseline)
            # Add context when a tier had to be clamped from the target.
            if freq != target:
                plan.notes.append(_txt(lang, f"Частота этого варианта ({freq} MT/s) отличается от целевой ({target} MT/s).", f"This variant's frequency ({freq} MT/s) differs from the target ({target} MT/s)."))
            plans.append(plan)

        return OptimizationResult(
            request=request.to_dict(),
            plans=plans,
            baseline=baseline,
            target_frequency_mts=target,
            allow_exceed_target=bool(allow_exceed_target),
            goal=goal.value,
            notes=notes,
        )

"""Core timing computation for DDR3/DDR4/DDR5.

The engine is deterministic and UI-independent.  It combines:

* a DRAM IC reference profile from the local database (or a generic
  JEDEC-oriented baseline when the IC is unknown),
* frequency scaling of timing values,
* tier/objective modifiers and topology corrections,
* IC/density-class refresh times (never shortened below their reference),
* platform Gear / FCLK / UCLK guidance,
* validation and risk reporting.

All latency/bandwidth figures are explicitly estimates ("first-word CAS
latency" and theoretical peak bandwidth), not benchmark results.
"""

from __future__ import annotations

import math
from typing import Any

from mtco.core.logging_config import get_logger
from mtco.core.models import (
    Confidence,
    MemoryType,
    OptimizationGoal,
    RiskLevel,
    TimingPlan,
    VariantTier,
)
from mtco.core.platforms import PlatformProfile, generic_profile, get_platform, match_platform
from mtco.dram_database import DramICDatabase
from mtco.timing_engine.definitions import (
    PRIMARY_KEYS,
    SECONDARY_KEYS,
    TERTIARY_KEYS,
    TIMING_BY_KEY,
    applicable_keys,
    keys_for_group,
)
from mtco.timing_engine.tables import (
    BASE_REFRESH_US,
    FLOORS,
    GENERIC_REFERENCE,
    MAX_TREFI,
    OBJECTIVE_LABELS,
    OBJECTIVE_MODS,
    TIER_LABELS,
    TIER_PARAMS,
    valid_frequency_range,
)
from mtco.timing_engine.types import CalculatorRequest, ReferenceProfile
from mtco.timing_engine.validation import validate_timings

log = get_logger(__name__)


def _txt(language: str, ru: str, en: str) -> str:
    return en if str(language).lower().startswith("en") else ru


class TimingEngine:
    def __init__(self, ic_db: DramICDatabase | None = None) -> None:
        self.ic_db = ic_db or DramICDatabase()

    # ------------------------------------------------------------ references
    def resolve_reference(self, request: CalculatorRequest) -> ReferenceProfile:
        mtype = MemoryType.parse(request.memory_type)
        if mtype is MemoryType.UNKNOWN:
            raise ValueError("Тип памяти должен быть DDR3, DDR4 или DDR5.")
        if request.ic_id:
            ic = self.ic_db.get(request.ic_id)
            if ic is not None and ic.memory_type == mtype.value and ic.reference:
                sweet = sorted(int(x) for x in ic.sweet_spot_mts if x > 0)
                return ReferenceProfile(
                    label_ru=ic.label("ru"),
                    label_en=ic.label("en"),
                    memory_type=mtype.value,
                    reference_mts=int(ic.reference_mts),
                    timings=dict(ic.reference),
                    tRFC_ns=float(ic.tRFC_ns),
                    tRFC2_ns=float(ic.tRFC2_ns) if ic.tRFC2_ns else None,
                    tRFCSB_ns=float(ic.tRFCSB_ns) if ic.tRFCSB_ns else None,
                    stock_v=float(ic.voltage.stock_v),
                    reference_v=float(ic.voltage.reference_v),
                    oc_min_v=float(ic.voltage.oc_min_v),
                    oc_max_v=float(ic.voltage.oc_max_v),
                    warn_v=float(ic.voltage.warn_v),
                    sweet_spot_mts=sweet,
                    max_recommended_mts=int(ic.max_recommended_mts or ic.reference_mts),
                    max_frequency_mts=int(ic.max_frequency_mts or ic.max_recommended_mts or ic.reference_mts),
                    safe_max_mts=min(sweet) if sweet else int(ic.reference_mts),
                    ic_id=ic.id,
                    is_generic=False,
                    confidence=ic.data_confidence,
                    sources=list(ic.sources),
                    notes_ru=ic.notes_ru,
                    notes_en=ic.notes_en,
                )
        generic = GENERIC_REFERENCE[mtype.value]
        stock = {"DDR3": 1.5, "DDR4": 1.2, "DDR5": 1.1}.get(mtype.value, 1.2)
        return ReferenceProfile(
            label_ru=generic["label_ru"],
            label_en=generic["label_en"],
            memory_type=mtype.value,
            reference_mts=int(generic["reference_mts"]),
            timings=dict(generic["timings"]),
            tRFC_ns=float(generic["tRFC_ns"]),
            tRFC2_ns=generic.get("tRFC2_ns"),
            tRFCSB_ns=generic.get("tRFCSB_ns"),
            stock_v=stock,
            reference_v=stock,
            oc_min_v=stock,
            oc_max_v=stock,
            warn_v=stock,
            sweet_spot_mts=[],
            max_recommended_mts=int(generic["max_recommended_mts"]),
            max_frequency_mts=int(generic["max_frequency_mts"]),
            safe_max_mts=int(generic["reference_mts"]),
            ic_id="",
            is_generic=True,
            confidence=Confidence.LOW.value,
            sources=[
                "JEDEC timing structure / density-class refresh times",
                "Planning baseline assembled for MTCO; not a measured profile",
            ],
            notes_ru="IC не выбран: используются консервативные JEDEC-ориентированные значения.",
            notes_en="No IC selected: conservative JEDEC-oriented values are used.",
        )

    @staticmethod
    def resolve_platform(request: CalculatorRequest) -> tuple[PlatformProfile | None, bool]:
        """Return (profile, requested_profile_was_incompatible)."""
        mtype = MemoryType.parse(request.memory_type).value
        if request.platform_profile_id:
            candidate = get_platform(request.platform_profile_id)
            if candidate is not None and mtype in candidate.memory_types:
                return candidate, False
            fallback = match_platform(request.vendor, request.cpu_name, request.chipset, mtype)
            return fallback, True
        return match_platform(request.vendor, request.cpu_name, request.chipset, mtype), False

    @staticmethod
    def _effective_channels(request: CalculatorRequest, platform: PlatformProfile | None) -> int:
        """Channels actually used for bandwidth and DPC logic.

        Explicit request channels win. Otherwise the platform's channel count
        is capped by the number of installed DIMMs (a 4-channel board with two
        modules cannot use more than two channels in a 1DPC configuration).
        """
        requested = getattr(request, "channels", None)
        if requested and 1 <= int(requested) <= 8:
            return int(requested)
        dimms = max(1, int(getattr(request, "dimm_count", 1) or 1))
        platform_channels = int(getattr(platform, "channels", 2) or 2) if platform is not None else 2
        return max(1, min(platform_channels, dimms))

    # ------------------------------------------------------------- computation
    def compute(self, request: CalculatorRequest, tier: VariantTier | str) -> TimingPlan:
        tier = VariantTier(tier.value if isinstance(tier, VariantTier) else str(tier))
        mtype = MemoryType.parse(request.memory_type)
        if mtype is MemoryType.UNKNOWN:
            raise ValueError("Тип памяти должен быть DDR3, DDR4 или DDR5.")
        try:
            frequency = int(request.frequency_mts)
        except (TypeError, ValueError) as exc:
            raise ValueError("Частота памяти должна быть целым числом.") from exc
        low, high = valid_frequency_range(mtype)
        if not low <= frequency <= high:
            raise ValueError(f"Частота {frequency} MT/s вне диапазона {low}–{high} MT/s для {mtype.value}.")
        if not 1 <= int(request.dimm_count) <= 8:
            raise ValueError("Количество модулей должно быть от 1 до 8.")
        if not 1 <= int(request.ranks_per_dimm) <= 8:
            raise ValueError("Количество рангов на модуль должно быть от 1 до 8.")
        try:
            goal = OptimizationGoal(request.goal)
        except ValueError:
            goal = OptimizationGoal.BALANCED
        lang = request.language or "ru"
        reference = self.resolve_reference(request)
        platform, profile_mismatch = self.resolve_platform(request)
        if platform is None:
            platform = generic_profile(mtype.value)
        if platform is None:  # pragma: no cover - seeds always provide generics
            raise ValueError("Нет профиля платформы для выбранного типа памяти.")

        timings = self._build_timings(request, reference, tier, goal, mtype, platform)
        validation_errors: list[str] = []
        override_errors = self._apply_overrides(request, tier, request.overrides, timings, mtype, reference, platform)
        validation_errors.extend(validate_timings(mtype, frequency, timings))
        validation_errors.extend(override_errors)

        warnings = self._build_warnings(
            request, reference, platform, tier, goal, timings, mtype, profile_mismatch,
        )
        risk_score, risk_label = self._risk(
            request, reference, platform, tier, goal, timings, mtype,
        )
        voltages = self._voltages(reference, tier, mtype)
        channels = self._effective_channels(request, platform)
        cas_ns = round(float(timings["tCL"]) * 2000.0 / frequency, 2)
        bandwidth = round(frequency * 8.0 * channels / 1000.0, 2)
        gear, fclk, uclk_mode = self._platform_modes(request, platform, frequency)

        label_tier = _txt(lang, *TIER_LABELS[tier])
        label_goal = _txt(lang, *OBJECTIVE_LABELS[goal])
        name = request.name or f"{label_tier} · {frequency} MT/s"
        notes = [
            _txt(lang, "Расчётная задержка — оценка CAS latency (tCL × tCK), а не измеренная задержка системы.", "The latency figure is an estimated CAS latency (tCL × tCK), not a measured system latency."),
            _txt(lang, "Пропускная способность — теоретический пик шины (частота × ширина × каналы), а не результат бенчмарка.", "Bandwidth is the theoretical bus peak (data rate × width × channels), not a benchmark result."),
            _txt(lang, "Перед изменением настроек в BIOS сохраните резервную копию данных и исходный профиль.", "Back up your data and save the original profile before changing BIOS settings."),
        ]
        if tier is VariantTier.BASELINE:
            notes.append(_txt(lang, "Исходный референс: референсный профиль выбранного IC/JEDEC на заданной частоте, без поправок на топологию и цель.", "Baseline reference: the selected IC/JEDEC reference profile at the requested frequency, without topology or objective modifiers."))
        if reference.is_generic:
            notes.append(_txt(lang, "DRAM IC не выбран — используйте результат как консервативную отправную точку, а не как точную рекомендацию для ваших чипов.", "No DRAM IC selected — treat this as a conservative starting point, not a precise recommendation for your ICs."))
        reference_note = _txt(lang, reference.notes_ru, reference.notes_en)
        if reference_note:
            notes.append(reference_note)
        if reference.is_generic and tier not in (VariantTier.SAFE, VariantTier.BALANCED, VariantTier.BASELINE):
            warnings.append(_txt(lang, "Чипы DRAM не идентифицированы: агрессивный вариант основан на усреднённой базе и требует особой осторожности.", "DRAM ICs are not identified: this aggressive variant is based on an averaged baseline and needs extra caution."))

        stability = _txt(
            lang,
            {
                VariantTier.SAFE: "Рекомендуется быстрая проверка (1–2 прохода TM5/OCCT) и контроль WHEA; для постоянной работы желателен расширенный тест.",
                VariantTier.BALANCED: "Проверка стабильности обязательна: несколько проходов TM5/OCCT, контроль WHEA и температур; при ошибках вернитесь к Safe.",
                VariantTier.PERFORMANCE: "Обязательна расширенная проверка: MemTest86/TestMem5/Karhu в течение нескольких часов, контроль WHEA и температуры; держите под рукой Safe-профиль.",
                VariantTier.EXTREME: "Высокий риск. Только для экспериментов при наличии резервной копии: длительный стресс-тест, контроль температур, готовность вернуть исходный профиль в BIOS.",
                VariantTier.BASELINE: "Референс для сравнения; не является проверенным стабильным профилем.",
            }[tier],
            {
                VariantTier.SAFE: "A quick check (1–2 passes of TM5/OCCT) and WHEA monitoring are recommended; use an extended test for daily operation.",
                VariantTier.BALANCED: "Stability validation is required: several passes of TM5/OCCT, WHEA and temperature checks; return to Safe on errors.",
                VariantTier.PERFORMANCE: "Extended validation is required: MemTest86/TestMem5/Karhu for several hours, WHEA and temperature monitoring; keep a Safe profile ready.",
                VariantTier.EXTREME: "High risk. Experiments only, with backups: long stress tests, temperature monitoring, and readiness to restore the original BIOS profile.",
                VariantTier.BASELINE: "Comparison reference only; not a validated stable profile.",
            }[tier],
        )
        if tier is VariantTier.EXTREME:
            warnings.append(_txt(lang, "Экстремальный режим: возможны повреждение данных и необходимость сброса BIOS. Не применяйте автоматически.", "Extreme mode: data corruption and a BIOS reset are possible. Never apply it automatically."))

        plan = TimingPlan(
            name=name,
            tier=tier.value,
            goal=goal.value,
            memory_type=mtype.value,
            frequency_mts=frequency,
            timings=timings,
            voltages=voltages,
            cas_latency_ns=cas_ns,
            bandwidth_gbs=bandwidth,
            channels=channels,
            risk=risk_label,
            risk_score=int(risk_score),
            warnings=_dedupe(warnings),
            stability_required=True,
            stability_advice=stability,
            ic_id=reference.ic_id,
            ic_label=_txt(lang, reference.label_ru, reference.label_en),
            ic_confidence=reference.confidence,
            reference_mts=reference.reference_mts,
            reference_mts_used=reference.reference_mts,
            platform_profile=platform.id,
            platform_label=_txt(lang, platform.label_ru, platform.label_en),
            gear=gear,
            fclk_mhz=fclk,
            uclk_mode=uclk_mode,
            dimm_count=int(request.dimm_count),
            ranks_per_dimm=int(request.ranks_per_dimm),
            objective_label_ru=label_goal,
            notes=notes,
            validation=validation_errors,
        )
        return plan

    # --------------------------------------------------------------- timings
    def _build_timings(
        self,
        request: CalculatorRequest,
        reference: ReferenceProfile,
        tier: VariantTier,
        goal: OptimizationGoal,
        mtype: MemoryType,
        platform: PlatformProfile,
    ) -> dict[str, Any]:
        freq = int(request.frequency_mts)
        ratio = freq / float(reference.reference_mts)
        channels = self._effective_channels(request, platform)
        params = TIER_PARAMS[tier]
        primary, secondary, tertiary = params.primary, params.secondary, params.tertiary
        refresh_multiplier = params.refresh_multiplier
        obj_p, obj_s, obj_t, obj_r = OBJECTIVE_MODS[goal]
        if tier is not VariantTier.BASELINE:
            if tier in (VariantTier.SAFE, VariantTier.BALANCED):
                # Safe/Balanced never get tighter than the reference profile
                # because of an objective; they may only be loosened.
                primary *= 1.0 + max(0.0, obj_p)
                secondary *= 1.0 + max(0.0, obj_s)
                tertiary *= 1.0 + max(0.0, obj_t)
                refresh_multiplier *= 1.0 + max(0.0, obj_r)
            else:
                primary *= 1.0 + obj_p
                secondary *= 1.0 + obj_s
                tertiary *= 1.0 + obj_t
                refresh_multiplier = max(1.0, refresh_multiplier * (1.0 + obj_r))
            # More DIMMs/ranks load the memory controller.  Add a modest,
            # documented topology margin to the timing factors.
            weight = 1.0 if tier in (VariantTier.SAFE, VariantTier.BALANCED) else 0.7
            if int(request.dimm_count) > channels:
                primary += 0.02 * weight
                secondary += 0.04 * weight
                tertiary += 0.04 * weight
            if int(request.ranks_per_dimm) > 1:
                primary += 0.01 * weight
                secondary += 0.02 * weight
                tertiary += 0.02 * weight
        floors = FLOORS.get(mtype.value, {})
        ref = reference.timings

        def scaled(key: str, factor: float, even: bool = False) -> int | None:
            base = ref.get(key)
            if base is None or base <= 0:
                return None
            raw = float(base) * ratio * factor
            value = max(int(floors.get(key, 1)), int(math.ceil(raw - 1e-9)))
            if even and value % 2:
                value += 1
            return value

        timings: dict[str, Any] = {}
        # Secondary: scale IC reference values by the secondary factor.
        for key in ("tRRD_S", "tRRD_L", "tFAW", "tWTR_S", "tWTR_L", "tWR", "tRTP"):
            if not TIMING_BY_KEY[key].applies(mtype):
                continue
            value = scaled(key, secondary)
            if value is not None:
                timings[key] = value
        # Refresh times come from IC/density-class minimum times; tiers must
        # never shorten them.  DDR4 tRFC2 (if absent) is conservatively 55%
        # of tRFC1; DDR5 uses its own density-class values.
        timings["tRFC"] = max(1, int(math.ceil(reference.tRFC_ns * freq / 2000.0 - 1e-9)))
        if mtype in (MemoryType.DDR4, MemoryType.DDR5):
            rfc2_ns = reference.tRFC2_ns if reference.tRFC2_ns else reference.tRFC_ns * 0.55
            timings["tRFC2"] = max(1, int(math.ceil(rfc2_ns * freq / 2000.0 - 1e-9)))
        if mtype is MemoryType.DDR5 and reference.tRFCSB_ns:
            timings["tRFCsb"] = max(1, int(math.ceil(reference.tRFCSB_ns * freq / 2000.0 - 1e-9)))
        base_refresh = BASE_REFRESH_US.get(mtype.value, 7.8)
        trefi = int(round(base_refresh * refresh_multiplier * freq / 2.0))
        timings["tREFI"] = max(1, min(MAX_TREFI, trefi))

        # Tertiary.
        for key in ("tRDRD_SCL", "tRDRD_SC", "tRDRD_SD", "tRDRD_DD", "tWRWR_SCL", "tWRWR_SC", "tWRWR_SD", "tWRWR_DD", "tRDWR", "tWRRD", "tCKE", "tCCD_L", "tCCD_S"):
            if not TIMING_BY_KEY[key].applies(mtype):
                continue
            value = scaled(key, tertiary)
            if value is not None:
                timings[key] = value

        # Primary.
        timings["tCL"] = max(1, scaled("tCL", primary, even=(mtype is MemoryType.DDR5)) or 1)
        timings["tRCD"] = max(1, scaled("tRCD", primary) or 1)
        timings["tRP"] = max(1, scaled("tRP", primary) or 1)
        timings["tRAS"] = max(1, scaled("tRAS", primary) or 1)
        # Structural constraints: tRAS >= tRCD + tRTP, tRC = tRAS + tRP.
        rtp = timings.get("tRTP")
        if rtp:
            timings["tRAS"] = max(timings["tRAS"], timings["tRCD"] + int(rtp))
        timings["tRC"] = max(1, timings["tRAS"] + timings["tRP"])
        timings["CommandRate"] = params.command_rate
        if tier is VariantTier.BALANCED and int(request.dimm_count) > channels:
            timings["CommandRate"] = "2N"

        # Consistency clamps for automatically derived values.
        if "tRRD_S" in timings and "tRRD_L" in timings:
            timings["tRRD_L"] = max(timings["tRRD_L"], timings["tRRD_S"])
        if "tRRD_S" in timings and "tFAW" in timings:
            timings["tFAW"] = max(timings["tFAW"], 4 * timings["tRRD_S"])
        if "tWTR_S" in timings and "tWTR_L" in timings:
            timings["tWTR_L"] = max(timings["tWTR_L"], timings["tWTR_S"])
        if "tCCD_L" in timings and "tCCD_S" in timings:
            timings["tCCD_L"] = max(timings["tCCD_L"], timings["tCCD_S"])

        # Output only parameters applicable to this DDR generation, in a
        # stable, human-friendly order.
        ordered: dict[str, Any] = {}
        for key in applicable_keys(mtype):
            if key in timings:
                ordered[key] = timings[key]
        return ordered

    def _apply_overrides(
        self,
        request: CalculatorRequest,
        tier: VariantTier,
        overrides: dict[str, Any],
        timings: dict[str, Any],
        mtype: MemoryType,
        reference: ReferenceProfile,
        platform: PlatformProfile,
    ) -> list[str]:
        errors: list[str] = []
        if not overrides:
            return errors
        allowed = set(applicable_keys(mtype))
        for key, raw_value in overrides.items():
            if key not in TIMING_BY_KEY:
                errors.append(f"Переопределение неизвестного параметра: {key}.")
                continue
            if key not in allowed:
                errors.append(f"Переопределение {key} неприменимо к {mtype.value} и проигнорировано.")
                continue
            if key == "CommandRate":
                value: Any = str(raw_value).strip().upper()
                if value == "1N" or value == "2N" or value == "3N" or value == "N:1":
                    timings[key] = value
                else:
                    errors.append(f"CommandRate={raw_value!r} недопустим.")
                continue
            try:
                number = int(raw_value)
            except (TypeError, ValueError):
                errors.append(f"{key}: значение {raw_value!r} не является целым числом.")
                continue
            if number <= 0:
                errors.append(f"{key}: вручную заданное значение должно быть больше нуля.")
            timings[key] = number
        return errors

    # --------------------------------------------------------------- warnings
    def _build_warnings(
        self,
        request: CalculatorRequest,
        reference: ReferenceProfile,
        platform: PlatformProfile,
        tier: VariantTier,
        goal: OptimizationGoal,
        timings: dict[str, Any],
        mtype: MemoryType,
        profile_mismatch: bool,
    ) -> list[str]:
        lang = request.language or "ru"
        warnings: list[str] = []
        freq = int(request.frequency_mts)
        dimms = int(request.dimm_count)
        ranks = int(request.ranks_per_dimm)
        channels = self._effective_channels(request, platform)
        safe_lim, typical_lim, extreme_lim = platform.frequency_limits(mtype.value, dimms, channels)
        if profile_mismatch:
            warnings.append(_txt(lang, "Выбранный профиль платформы не поддерживает этот тип памяти; использован профиль по оборудованию/универсальный.", "The selected platform profile does not support this memory type; a hardware-matched or generic profile was used instead."))
        if platform.is_generic:
            warnings.append(_txt(lang, "Платформа не распознана: Gear/UCLK/FCLK и реальные пределы платы не учтены.", "Platform not recognised: Gear/UCLK/FCLK and real board limits are not modelled."))
        if tier is not VariantTier.BASELINE:
            if freq > extreme_lim:
                warnings.append(_txt(lang, f"Частота выше экстремального ориентира платформы ({extreme_lim} MT/s): только для отбора удачных CPU/плат.", f"Frequency is above the platform's extreme envelope ({extreme_lim} MT/s): only for good CPU/board samples."))
            elif freq > typical_lim and tier is not VariantTier.SAFE:
                warnings.append(_txt(lang, f"Частота выше типичного ориентира платформы ({typical_lim} MT/s): возможны ограничения IMC/BIOS.", f"Frequency is above the platform's typical envelope ({typical_lim} MT/s): IMC/BIOS limits are possible."))
            if tier is VariantTier.SAFE and freq > safe_lim:
                warnings.append(_txt(lang, f"Даже Safe-вариант выше безопасного ориентира платформы ({safe_lim} MT/s).", f"Even the Safe variant is above the platform's safe envelope ({safe_lim} MT/s)."))
            if dimms > channels:
                warnings.append(_txt(lang, "2DPC (3+ модуля): применена поправка к таймингам; стабильность на высокой частоте обычно ниже.", "2DPC (3+ modules): a timing margin was applied; high-frequency stability is usually lower."))
            if ranks > 1:
                warnings.append(_txt(lang, "Более одного ранга на модуль: увеличена нагрузка на контроллер памяти.", "More than one rank per DIMM: memory-controller load is increased."))
            if not reference.is_generic:
                if freq > reference.max_frequency_mts:
                    warnings.append(_txt(lang, f"Частота выше верхней границы выбранного IC ({reference.max_frequency_mts} MT/s).", f"Frequency exceeds the selected IC's upper bound ({reference.max_frequency_mts} MT/s)."))
                elif freq > reference.max_recommended_mts:
                    warnings.append(_txt(lang, f"Частота выше рекомендуемого диапазона выбранного IC ({reference.max_recommended_mts} MT/s).", f"Frequency exceeds the selected IC's recommended range ({reference.max_recommended_mts} MT/s)."))
            if int(timings.get("tREFI", 0)) > int(round(BASE_REFRESH_US.get(mtype.value, 7.8) * freq / 2.0)):
                warnings.append(_txt(lang, "tREFI выше JEDEC-интервала: возможна нестабильность при нагреве; контролируйте температуру модулей.", "tREFI is above the JEDEC interval: heat-related instability is possible; monitor DIMM temperature."))
            if tier in (VariantTier.PERFORMANCE, VariantTier.EXTREME) and dimms > channels and timings.get("CommandRate") == "1N":
                warnings.append(_txt(lang, "Command Rate 1N на 2DPC — частая причина ошибок; при нестабильности переключитесь на 2N.", "Command Rate 1N on 2DPC is a common cause of errors; switch to 2N if unstable."))
            if dimms > channels and ranks > 1 and timings.get("CommandRate") == "1N":
                warnings.append(_txt(lang, "1N при четырёх модулях и двух рангах на модуль особенно рискован.", "1N with four DIMMs and two ranks per DIMM is especially risky."))
            if not reference.is_generic and tier in (VariantTier.PERFORMANCE, VariantTier.EXTREME):
                warnings.append(_txt(lang, "Напряжения — рекомендация из базы IC для планирования, а не подтверждённая производителем граница; выставляйте вручную и не превышайте oc_max.", "Voltages are an IC-database planning recommendation, not a vendor-confirmed limit; set them manually and do not exceed oc_max."))
        if goal is OptimizationGoal.WORKLOAD:
            warnings.append(_txt(lang, "Цель «рабочие нагрузки» снижает агрессию tREFI/вторичных таймингов в пользу стабильности.", "The Workload goal reduces tREFI/secondary-timing aggressiveness in favour of stability."))
        return warnings

    # -------------------------------------------------------------------- risk
    def _risk(
        self,
        request: CalculatorRequest,
        reference: ReferenceProfile,
        platform: PlatformProfile,
        tier: VariantTier,
        goal: OptimizationGoal,
        timings: dict[str, Any],
        mtype: MemoryType,
    ) -> tuple[int, str]:
        score = int(TIER_PARAMS[tier].risk_base)
        freq = int(request.frequency_mts)
        dimms = int(request.dimm_count)
        ranks = int(request.ranks_per_dimm)
        channels = self._effective_channels(request, platform)
        safe_lim, typical_lim, extreme_lim = platform.frequency_limits(mtype.value, dimms, channels)
        if tier is not VariantTier.BASELINE:
            if tier is VariantTier.SAFE:
                if freq > safe_lim:
                    score += 18
                if freq > typical_lim:
                    score += 10
            elif tier is VariantTier.BALANCED:
                if freq > typical_lim:
                    score += 12
                if freq > extreme_lim:
                    score += 15
            else:
                if freq > typical_lim:
                    score += 8
                if freq > extreme_lim:
                    score += 15
                if not reference.is_generic:
                    if freq > reference.max_recommended_mts:
                        score += 8
                    if freq > reference.max_frequency_mts:
                        score += 12
                else:
                    score += 6 if tier is VariantTier.PERFORMANCE else 10
                if dimms > channels:
                    score += 7
                if ranks > 1:
                    score += 4
                if int(timings.get("tREFI", 0)) > int(round(BASE_REFRESH_US.get(mtype.value, 7.8) * freq / 2.0)):
                    score += 5 if tier is VariantTier.PERFORMANCE else 9
                if not reference.is_generic and tier is VariantTier.EXTREME and reference.oc_max_v > reference.stock_v:
                    score += 3
            if dimms > channels and tier is not VariantTier.SAFE:
                score += 3
            if goal is OptimizationGoal.WORKLOAD:
                score -= 3
        score = max(0, min(100, int(score)))
        if score < 25:
            label = RiskLevel.LOW.value
        elif score < 50:
            label = RiskLevel.MEDIUM.value
        elif score < 75:
            label = RiskLevel.HIGH.value
        else:
            label = RiskLevel.CRITICAL.value
        return score, label

    # ---------------------------------------------------------------- voltages
    def _voltages(self, reference: ReferenceProfile, tier: VariantTier, mtype: MemoryType) -> dict[str, float]:
        if reference.is_generic:
            vddq = reference.stock_v
        elif tier in (VariantTier.SAFE, VariantTier.BALANCED, VariantTier.BASELINE):
            vddq = reference.reference_v
        elif tier is VariantTier.PERFORMANCE:
            vddq = min(reference.oc_max_v, round(reference.reference_v + 0.03, 2))
        else:
            vddq = reference.oc_max_v
        vddq = round(max(reference.stock_v, min(vddq, reference.oc_max_v, reference.warn_v)), 2)
        voltages: dict[str, float] = {"vddq_v": vddq}
        if mtype is MemoryType.DDR5:
            voltages["vdd_v"] = vddq
            voltages["vpp_v"] = reference.vpp_v or 1.8
        return voltages

    # -------------------------------------------------------------- platform
    def _platform_modes(
        self,
        request: CalculatorRequest,
        platform: PlatformProfile,
        frequency_mts: int,
    ) -> tuple[str, int | None, str]:
        vendor = platform.vendor
        gear = request.gear.strip() if request.gear else ""
        if vendor == "Intel" and not gear:
            gear = platform.gear_for(frequency_mts)
        fclk: int | None = None
        uclk_mode = request.uclk_mode.strip() if request.uclk_mode else ""
        if vendor == "AMD":
            if request.fclk_mhz:
                fclk = int(request.fclk_mhz)
            elif platform.id == "amd-am4":
                fclk = min(int(round(frequency_mts / 2.0)), int(platform.fclk_max_mhz or 1900))
            else:
                fclk = int(platform.fclk_default_mhz or 2000)
            if not uclk_mode:
                threshold = platform.uclk_threshold_mts or 0
                uclk_mode = platform.uclk_async_mode if threshold and frequency_mts > threshold else platform.uclk_sync_mode
        return gear, fclk, uclk_mode


def _dedupe(items: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        if item and item not in seen:
            seen.add(item)
            result.append(item)
    return result

from __future__ import annotations

import pytest

from mtco.core.models import OptimizationGoal, VariantTier
from mtco.memory_optimizer import MemoryOptimizer
from mtco.timing_calculator import TimingCalculator
from mtco.timing_engine import CalculatorRequest, TimingEngine
from mtco.timing_engine.definitions import TIMING_BY_KEY, applicable_keys
from mtco.timing_engine.validation import validate_timings


def req(**overrides) -> CalculatorRequest:
    base = dict(
        memory_type="DDR5", frequency_mts=6000, ic_id="hynix_a_die_16gb_ddr5",
        dimm_count=2, ranks_per_dimm=1, vendor="Intel",
        cpu_name="13th Gen Intel Core i7-13700K", chipset="Intel B760", goal="balanced", language="ru",
    )
    base.update(overrides)
    return CalculatorRequest(**base)


def test_reference_resolution_and_generic_fallback():
    engine = TimingEngine()
    known = engine.resolve_reference(req())
    assert not known.is_generic and known.ic_id == "hynix_a_die_16gb_ddr5"
    assert known.tRFC_ns == 295.0 and known.tRFCSB_ns == 130.0
    generic = engine.resolve_reference(req(ic_id=""))
    assert generic.is_generic and generic.confidence == "low"
    wrong_type = engine.resolve_reference(req(memory_type="DDR4", ic_id="hynix_a_die_16gb_ddr5"))
    assert wrong_type.is_generic


def test_four_tiers_are_structurally_consistent_and_monotonic():
    engine = TimingEngine()
    # Stay inside the platform's safe frequency envelope so tier risk is
    # expected to be monotonic; above it, Safe can be riskier than Balanced.
    safe_freq_req = req(frequency_mts=5600)
    plans = {tier: engine.compute(safe_freq_req, tier) for tier in ("Safe", "Balanced", "Performance", "Extreme")}
    for plan in plans.values():
        timings = plan.timings
        assert not plan.validation, plan.validation
        assert timings["tRC"] == timings["tRAS"] + timings["tRP"]
        assert timings["tRAS"] >= timings["tRCD"] + timings["tRTP"]
        assert timings["tFAW"] >= 4 * timings["tRRD_S"]
        assert timings["tWTR_L"] >= timings["tWTR_S"]
        assert timings["tRRD_L"] >= timings["tRRD_S"]
        assert timings["tCL"] % 2 == 0  # DDR5 even CAS
        assert set(timings) <= set(applicable_keys("DDR5"))
        assert "tRFCsb" in timings and "tCKE" not in timings
        assert plan.voltages["vddq_v"] == plan.voltages["vdd_v"]
        assert plan.cas_latency_ns == pytest.approx(timings["tCL"] * 2000 / 5600, abs=0.01)
        assert plan.bandwidth_gbs == pytest.approx(5600 * 8 * 2 / 1000, abs=0.01)
    for key in ("tCL", "tRCD", "tRP", "tRAS", "tRFCsb", "tRRD_S"):
        assert plans["Safe"].timings[key] >= plans["Balanced"].timings[key] >= plans["Performance"].timings[key] >= plans["Extreme"].timings[key], key
    assert plans["Safe"].timings["tREFI"] < plans["Performance"].timings["tREFI"] < plans["Extreme"].timings["tREFI"]
    assert plans["Safe"].risk_score <= plans["Balanced"].risk_score <= plans["Performance"].risk_score <= plans["Extreme"].risk_score
    assert plans["Safe"].timings["CommandRate"] == "2N"
    assert plans["Extreme"].risk in {"high", "critical"}
    assert plans["Safe"].voltages["vddq_v"] <= plans["Performance"].voltages["vddq_v"] <= plans["Extreme"].voltages["vddq_v"]
    assert plans["Extreme"].voltages["vddq_v"] <= 1.43


@pytest.mark.parametrize(
    ("mtype", "freq", "ic", "cpu", "chip"),
    [
        ("DDR4", 3600, "samsung_b_die_8gb_ddr4", "13th Gen Intel Core i7-13700K", "Intel B760"),
        ("DDR4", 3600, "", "AMD Ryzen 7 5800X3D", "AMD B550"),
        ("DDR5", 6000, "", "AMD Ryzen 7 7800X3D", "AMD B650E"),
        ("DDR3", 1600, "", "Intel Core i7-3770K", "Intel Z77"),
    ],
)
def test_memory_generation_specific_applicability(mtype, freq, ic, cpu, chip):
    request = req(memory_type=mtype, frequency_mts=freq, ic_id=ic, cpu_name=cpu, chipset=chip)
    plan = TimingEngine().compute(request, "Balanced")
    allowed = set(applicable_keys(mtype))
    assert set(plan.timings) <= allowed
    assert not plan.validation
    if mtype == "DDR3":
        assert "tRFCsb" not in plan.timings and "tRRD_L" not in plan.timings
        assert "tRDRD_SCL" not in plan.timings and "tCKE" in plan.timings
    if mtype == "DDR4":
        assert "tRFCsb" not in plan.timings and "tRFC2" in plan.timings and "tCKE" in plan.timings
        assert "tCKE" in plan.timings
    if mtype == "DDR5":
        assert "tRFCsb" in plan.timings and "tCKE" not in plan.timings
    assert plan.memory_type == mtype
    assert not any(v == 0 or v is None for v in plan.timings.values() if isinstance(v, int))


def test_ic_specific_rfc_and_refresh():
    engine = TimingEngine()
    bdie = engine.compute(req(memory_type="DDR4", frequency_mts=3600, ic_id="samsung_b_die_8gb_ddr4", cpu_name="13th Gen Intel Core i7-13700K", chipset="Intel Z790"), "Balanced")
    micron16 = engine.compute(req(memory_type="DDR4", frequency_mts=3600, ic_id="micron_b_die_16gb_ddr4", cpu_name="13th Gen Intel Core i7-13700K", chipset="Intel Z790"), "Balanced")
    assert bdie.timings["tRFC"] == 630   # 350 ns at 3600 MT/s
    assert micron16.timings["tRFC"] == 990  # 550 ns at 3600 MT/s
    assert micron16.timings["tRFC"] > bdie.timings["tRFC"]
    assert bdie.timings["tREFI"] == round(7.8 * 3600 / 2)
    generic = engine.compute(req(memory_type="DDR5", frequency_mts=6000, ic_id=""), "Performance")
    known = engine.compute(req(memory_type="DDR5", frequency_mts=6000, ic_id="hynix_a_die_16gb_ddr5"), "Performance")
    assert generic.timings["tCL"] > known.timings["tCL"]
    assert generic.risk_score > known.risk_score


def test_structural_validation_and_manual_overrides():
    errors = validate_timings("DDR5", 6000, {"tCL": 30})
    assert any("tRCD" in e for e in errors)
    errors = validate_timings("DDR5", 6000, {"tCL": 30, "tRCD": 36, "tRP": 36, "tRAS": 52, "tRC": 10, "tFAW": 8, "tRRD_S": 8, "tRRD_L": 4, "tWTR_S": 8, "tWTR_L": 4, "tRFCsb": 100, "tCKE": 5, "CommandRate": "4N"})
    joined = " ".join(errors)
    assert "tRC" in joined and "tFAW" in joined and "tRRD_L" in joined and "tWTR_L" in joined
    assert "tCKE" in joined  # not applicable to DDR5
    assert "CommandRate" in joined
    engine = TimingEngine()
    request = req(overrides={"tCL": 28})
    plan = engine.compute(request, "Balanced")
    assert plan.timings["tCL"] == 28
    assert not plan.validation
    bad = engine.compute(req(overrides={"tRC": 1, "tCL": 31}), "Balanced")
    assert bad.timings["tCL"] == 31 and bad.timings["tRC"] == 1
    assert any("tRC" in v for v in bad.validation)
    ignored = engine.compute(req(overrides={"tCKE": 8, "unknown": 1}), "Balanced")
    assert "tCKE" not in ignored.timings
    assert len(ignored.validation) == 2


def test_unknown_ic_aggressive_warning_and_language():
    ru = TimingEngine().compute(req(ic_id="", language="ru"), "Extreme")
    en = TimingEngine().compute(req(ic_id="", language="en"), "Extreme")
    assert any("Чипы DRAM не идентифицированы" in w for w in ru.warnings)
    assert any("DRAM ICs are not identified" in w for w in en.warnings)
    assert any("Extreme mode" in n for n in en.warnings)
    assert any("Не применяйте автоматически" in w or "Never apply it automatically" in w for w in ru.warnings)
    assert ru.risk in {"high", "critical"} and en.risk == ru.risk


def test_platform_guidance_intel_and_amd():
    engine = TimingEngine()
    intel = engine.compute(req(), "Balanced")
    assert intel.platform_profile == "intel-lga1700-ddr5"
    assert intel.gear.startswith("Gear 2")
    assert intel.fclk_mhz is None and intel.uclk_mode == ""
    intel_high = engine.compute(req(frequency_mts=6800), "Balanced")
    assert intel_high.gear.startswith("Gear 4")
    am5 = engine.compute(req(memory_type="DDR5", frequency_mts=6000, ic_id="hynix_a_die_16gb_ddr5", vendor="AMD", cpu_name="AMD Ryzen 7 7800X3D", chipset="AMD B650E"), "Balanced")
    assert am5.platform_profile == "amd-am5" and am5.fclk_mhz == 2000 and "1:1" in am5.uclk_mode
    am5_hi = engine.compute(req(memory_type="DDR5", frequency_mts=6400, ic_id="hynix_a_die_16gb_ddr5", vendor="AMD", cpu_name="AMD Ryzen 7 7800X3D", chipset="AMD B650E"), "Balanced")
    assert "1:2" in am5_hi.uclk_mode
    am4 = engine.compute(req(memory_type="DDR4", frequency_mts=3600, ic_id="samsung_b_die_8gb_ddr4", vendor="AMD", cpu_name="AMD Ryzen 7 5800X3D", chipset="AMD B550"), "Balanced")
    assert am4.platform_profile == "amd-am4" and am4.fclk_mhz == 1800 and "FCLK = DCLK" in am4.uclk_mode
    am4_hi = engine.compute(req(memory_type="DDR4", frequency_mts=3800, ic_id="samsung_b_die_8gb_ddr4", vendor="AMD", cpu_name="AMD Ryzen 7 5800X3D", chipset="AMD B550"), "Balanced")
    assert am4_hi.fclk_mhz == 1900 and "десинхрон" in am4_hi.uclk_mode


def test_topology_corrections_and_warnings():
    engine = TimingEngine()
    dual = engine.compute(req(), "Balanced")
    four = engine.compute(req(dimm_count=4, ranks_per_dimm=2), "Balanced")
    assert four.timings["tCL"] >= dual.timings["tCL"]
    assert four.timings["CommandRate"] == "2N"
    assert any("2DPC" in w for w in four.warnings)
    assert any("ранга" in w for w in four.warnings)
    assert four.risk_score >= dual.risk_score


def test_multichannel_platform_uses_effective_channels_and_dpc():
    from mtco.core.platforms import get_platform

    engine = TimingEngine()
    base = dict(
        memory_type="DDR4", frequency_mts=2133, ic_id="samsung_b_die_8gb_ddr4",
        vendor="Intel", cpu_name="Intel Core i7-5960X", chipset="Intel X99",
        platform_profile_id="intel-lga2011-3-ddr4", ranks_per_dimm=1,
    )
    quad = engine.compute(req(dimm_count=4, **base), "Balanced")
    assert quad.channels == 4
    assert quad.bandwidth_gbs == pytest.approx(2133 * 8 * 4 / 1000, abs=0.01)
    assert not any("2DPC" in warning for warning in quad.warnings)
    eight = engine.compute(req(dimm_count=8, **base), "Balanced")
    assert eight.channels == 4
    assert any("2DPC" in warning for warning in eight.warnings)
    two = engine.compute(req(dimm_count=2, **base), "Balanced")
    assert two.channels == 2
    profile = get_platform("intel-lga2011-3-ddr4")
    assert profile is not None and profile.channels == 4
    safe4 = profile.frequency_limits("DDR4", 4, 4)[0]
    safe8 = profile.frequency_limits("DDR4", 8, 4)[0]
    assert safe4 == profile.safe_freq["DDR4"] and safe8 < safe4


def test_invalid_frequency_and_topology_rejected():
    engine = TimingEngine()
    with pytest.raises(ValueError):
        engine.compute(req(frequency_mts=5), "Safe")
    with pytest.raises(ValueError):
        engine.compute(req(memory_type="DDR9"), "Safe")
    with pytest.raises(ValueError):
        engine.compute(req(dimm_count=0), "Safe")


def test_calculator_comparison():
    calc = TimingCalculator()
    request = req(frequency_mts=6400, ic_id="hynix_m_die_16gb_ddr5")
    variants = calc.variants(request)
    assert [p.tier for p in variants] == ["Safe", "Balanced", "Performance", "Extreme"]
    baseline = calc.baseline(request)
    assert baseline.tier == "Baseline"
    compared = calc.compare(variants[2], baseline)
    assert compared.latency_gain_pct is not None and compared.bandwidth_gain_pct == 0.0
    assert variants[0].base_latency_ns is None


def test_optimizer_envelopes_gains_and_allow_exceed():
    optimizer = MemoryOptimizer()
    request = req(memory_type="DDR5", frequency_mts=6800, ic_id="hynix_m_die_16gb_ddr5", goal=OptimizationGoal.GAMING.value)
    result = optimizer.optimize(request, allow_exceed_target=False)
    by_tier = {p.tier: p for p in result.plans}
    assert [p.tier for p in result.plans] == ["Safe", "Balanced", "Performance", "Extreme"]
    assert by_tier["Safe"].frequency_mts == 5600
    assert by_tier["Balanced"].frequency_mts == 6400
    assert by_tier["Performance"].frequency_mts == 6800
    assert by_tier["Extreme"].frequency_mts == 6800
    assert result.baseline is not None and result.baseline.frequency_mts == 6800
    assert all(p.bandwidth_gain_pct is not None for p in result.plans)
    assert by_tier["Performance"].cas_latency_ns <= by_tier["Balanced"].cas_latency_ns
    result2 = optimizer.optimize(request, allow_exceed_target=True)
    by_tier2 = {p.tier: p for p in result2.plans}
    assert by_tier2["Extreme"].frequency_mts > 6800
    assert any("Extreme" in n for n in result2.notes)
    # Unknown IC: never above the platform extreme envelope, and no invented voltage raise.
    generic = optimizer.optimize(req(ic_id="", frequency_mts=6000, goal="max_bandwidth"), allow_exceed_target=True)
    gt = {p.tier: p for p in generic.plans}
    assert gt["Extreme"].frequency_mts <= 7200
    assert gt["Performance"].voltages["vddq_v"] == pytest.approx(1.10)
    assert gt["Extreme"].voltages["vddq_v"] == pytest.approx(1.10)
    assert any("DRAM IC не выбран" in n for n in generic.notes)
    # Workload goal keeps refresh less aggressive than Performance at the same frequency.
    per = optimizer.optimize(req(ic_id="hynix_a_die_16gb_ddr5", goal="max_performance", frequency_mts=6000), allow_exceed_target=False).plans[2]
    work = optimizer.optimize(req(ic_id="hynix_a_die_16gb_ddr5", goal="workload", frequency_mts=6000), allow_exceed_target=False).plans[2]
    assert work.timings["tREFI"] <= per.timings["tREFI"]
    assert work.timings["tRFC"] == per.timings["tRFC"] == 885


def test_optimizer_validation_errors():
    optimizer = MemoryOptimizer()
    with pytest.raises(ValueError):
        optimizer.optimize(req(frequency_mts=1000), allow_exceed_target=False)
    with pytest.raises(ValueError):
        optimizer.optimize(req(memory_type="DDR4", frequency_mts=3600), target_frequency_mts=50)

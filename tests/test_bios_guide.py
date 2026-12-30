from __future__ import annotations

import re

import pytest

from mtco.core.models import (
    CpuInfo,
    HardwareSnapshot,
    MotherboardInfo,
    ProfileRecord,
    TimingPlan,
)
from mtco.guides import build_bios_guide_html

RU_TITLE = "MTCO — инструкция по вводу настроек в BIOS"
EN_TITLE = "MTCO — BIOS settings entry guide"


def _plan(**overrides):
    payload = dict(
        name="Safe 6000 profile",
        tier="Safe",
        goal="balanced",
        memory_type="DDR5",
        frequency_mts=6000,
        timings={
            "tCL": 36,
            "tRCD": 36,
            "tRP": 36,
            "tRAS": 76,
            "CommandRate": "1N",
            "tRC": 112,
            "tRFC": 500,
            "tREFI": 15500,
            "CustomX": 7,
        },
        voltages={"VDDQ": 1.35, "VDD": 1.1},
        risk="low",
        risk_score=12,
        warnings=["Проверьте охлаждение модулей памяти."],
        stability_advice="Несколько проходов TM5/OCCT и контроль WHEA.",
        ic_id="hynix_a_die_16gb_ddr5",
        ic_label="Hynix A-die 16Gb DDR5",
        platform_profile="amd-am5",
        platform_label="AMD AM5 · 2 DIMM",
        stability_required=True,
        computed_at="2026-12-30T10:15:00+00:00",
        notes=["План проверен для BIOS 2707."],
    )
    payload.update(overrides)
    return TimingPlan(**payload).to_dict()


def _hardware():
    return HardwareSnapshot(
        cpu=CpuInfo(vendor="AMD", name="AMD Ryzen 7 7800X3D"),
        motherboard=MotherboardInfo(
            vendor="ASUS",
            model="ROG STRIX B650E-E GAMING WIFI",
            bios_version="2707",
            bios_date="2025-03-14",
        ),
    ).to_dict()


def _record(**overrides):
    payload = dict(
        name="Мой профиль 6000",
        plan=_plan(),
        hardware=_hardware(),
        notes="Проверить после обновления BIOS.",
        created_at="2026-12-29T09:00:00+00:00",
        updated_at="2026-12-30T10:15:00+00:00",
    )
    payload.update(overrides)
    return ProfileRecord(**payload)


def _assert_document(html_text: str) -> None:
    assert isinstance(html_text, str)
    assert html_text.startswith("<!DOCTYPE html>")
    lower = html_text.lower()
    assert lower.count("<html") == 1 and lower.count("</html>") == 1
    assert "<style>" in lower and "</style>" in lower
    assert lower.count("<body>") == 1 and lower.count("</body>") == 1


def _assert_no_external_resources(html_text: str) -> None:
    lower = html_text.lower()
    assert "<script" not in lower
    assert "<link" not in lower
    assert "@import" not in lower
    assert "url(" not in lower
    assert not re.search(r"https?://", lower)


def test_ru_guide_has_steps_tables_and_estimate_notice():
    html_text = build_bios_guide_html(_record())
    _assert_document(html_text)
    _assert_no_external_resources(html_text)

    assert "<html lang='ru'>" in html_text
    assert f"<title>{RU_TITLE}</title>" in html_text
    assert f"<h1>{RU_TITLE}</h1>" in html_text

    # Seven-step numbered procedure.
    assert "<ol class='steps'>" in html_text
    steps_block = html_text.split("<ol class='steps'>", 1)[1].split("</ol>", 1)[0]
    assert steps_block.count("<li>") == 7
    for expected in (
        "резервную копию важных данных",
        "текущие настройки BIOS",
        "Сохраните текущий профиль BIOS",
        "Войдите в BIOS",
        "XMP/EXPO",
        "вручную задайте частоту памяти 6000 MT/s",
        "первичные тайминги tCL/tRCD/tRP/tRAS",
        "tCL=36, tRCD=36, tRP=36, tRAS=76",
        "только то, что явно задано в плане",
        "VDDQ=1.35 В, VDD=1.1 В",
        "только если BIOS предоставляет соответствующее поле",
        "остановитесь",
        "перезагрузитесь",
        "сверьте",
        "стресс-тест",
        "Несколько проходов TM5/OCCT и контроль WHEA.",
        "верните сохранённый профиль BIOS",
        "Clear CMOS",
        "Не пропускайте проверку стабильности",
    ):
        assert expected in steps_block, expected

    # Profile, hardware and plan parameters.
    for expected in (
        "Мой профиль 6000",
        "2026-12-29T09:00:00+00:00",
        "2026-12-30T10:15:00+00:00",
        "Safe",
        "6000 MT/s",
        "DDR5",
        "Hynix A-die 16Gb DDR5 (hynix_a_die_16gb_ddr5)",
        "AMD AM5 · 2 DIMM",
        "low (12)",
        "VDDQ=1.35 В, VDD=1.1 В",
        "AMD Ryzen 7 7800X3D",
        "ASUS ROG STRIX B650E-E GAMING WIFI",
        "2707 (2025-03-14)",
        "Проверить после обновления BIOS.",
        "План проверен для BIOS 2707.",
    ):
        assert expected in html_text, expected

    # Timing labels come from TIMING_BY_KEY; unknown keys are kept verbatim.
    assert "<tr><td>tCL</td><td>36</td></tr>" in html_text
    assert "<tr><td>tRCD</td><td>36</td></tr>" in html_text
    assert "<tr><td>tRP</td><td>36</td></tr>" in html_text
    assert "<tr><td>tRAS</td><td>76</td></tr>" in html_text
    assert "<tr><td>Command Rate</td><td>1N</td></tr>" in html_text
    assert "<tr><td>tRC</td><td>112</td></tr>" in html_text
    assert "<tr><td>tRFC</td><td>500</td></tr>" in html_text
    assert "<tr><td>CustomX</td><td>7</td></tr>" in html_text
    assert "<th colspan='2'>Первичные</th>" in html_text
    assert "<th colspan='2'>Вторичные</th>" in html_text
    assert "<th colspan='2'>Дополнительные</th>" in html_text

    # Voltage table rows.
    assert "<tr><td>VDDQ</td><td>1.35</td></tr>" in html_text
    assert "<tr><td>VDD</td><td>1.1</td></tr>" in html_text

    # Warnings, estimate explanation and the non-automatic reminder.
    assert "Проверьте охлаждение модулей памяти." in html_text
    assert "Почему значения являются оценкой" in html_text
    assert "MTCO не пишет BIOS/SPD и не применяет ничего автоматически." in html_text
    assert "Это оценка, а не измерение" in html_text
    assert "не являются результатом бенчмарка" in html_text

    # Compact, print-friendly, self-contained styling.
    assert "@media print" in html_text
    assert "size: A4" in html_text
    assert '"Segoe UI", Arial' in html_text


def test_en_guide_is_localised():
    record = _record(
        name="My 6000 profile",
        notes="Check after BIOS update.",
        plan=_plan(stability_advice="Several passes of TM5/OCCT and WHEA monitoring."),
    )
    html_text = build_bios_guide_html(record, language="en")
    _assert_document(html_text)
    _assert_no_external_resources(html_text)

    assert "<html lang='en'>" in html_text
    assert f"<title>{EN_TITLE}</title>" in html_text
    assert f"<h1>{EN_TITLE}</h1>" in html_text
    steps_block = html_text.split("<ol class='steps'>", 1)[1].split("</ol>", 1)[0]
    assert steps_block.count("<li>") == 7
    for expected in (
        "Back up important data",
        "current BIOS settings",
        "Save the current BIOS profile",
        "Enter the BIOS",
        "XMP/EXPO",
        "manually set the memory frequency to 6000 MT/s",
        "primary timings tCL/tRCD/tRP/tRAS",
        "tCL=36, tRCD=36, tRP=36, tRAS=76",
        "change only what the plan explicitly specifies",
        "VDDQ=1.35 V, VDD=1.1 V",
        "only if the BIOS exposes the corresponding field",
        "stop and do not guess",
        "reboot",
        "verify the actual frequency",
        "run a stress test",
        "Several passes of TM5/OCCT and WHEA monitoring.",
        "restore the saved BIOS profile",
        "Clear CMOS",
        "Do not skip the stability check",
    ):
        assert expected in steps_block, expected
    for expected in (
        "My 6000 profile",
        "Check after BIOS update.",
        "Profile and plan parameters",
        "Hardware",
        "Processor (CPU)",
        "Motherboard",
        "BIOS",
        "Tier level",
        "Frequency",
        "DRAM IC",
        "Platform",
        "Risk",
        "low (12)",
        "Timings to enter manually",
        "Voltages",
        "Plan warnings",
        "Why the values are estimates",
        "MTCO does not write to BIOS/SPD and does not apply anything automatically.",
        "<tr><td>Command Rate</td><td>1N</td></tr>",
        "<tr><td>VDDQ</td><td>1.35</td></tr>",
    ):
        assert expected in html_text, expected
    assert "Профиль и параметры плана" not in html_text
    assert "Порядок действий" not in html_text
    assert "Почему значения являются оценкой" not in html_text


def test_user_strings_are_html_escaped_everywhere():
    timings = dict(_plan()["timings"])
    timings["<script>key()</script>"] = "<script>value()</script>"
    plan = _plan(
        timings=timings,
        voltages={"<b>VDDQ</b>": "<script>volt()</script>"},
        name='<script>plan_name()</script>',
        tier="<script>tier()</script>",
        ic_label="<b>IC</b> & Co",
        platform_label="<svg onload=alert(1)>",
        risk="<script>risk()</script>",
        warnings=["<script>warn()</script>"],
        validation=["<script>validation()</script>"],
        stability_advice='<iframe srcdoc="<script>frame()</script>"></iframe>',
        notes=["<script>plan_note()</script>"],
    )
    hardware = {
        "cpu": {"vendor": "Evil<script>cpu()</script>", "name": "<b>CPU</b>"},
        "motherboard": {
            "vendor": "Board & Co",
            "model": "<img src=x onerror=alert(2)>",
            "bios_version": "<script>bios()</script>",
            "bios_date": "2026-01-01",
        },
    }
    record = _record(
        name='<script>alert("name")</script>',
        notes='<img src=x onerror="alert(1)"> & "quotes"',
        plan=plan,
        hardware=hardware,
    )
    html_text = build_bios_guide_html(record)
    _assert_document(html_text)
    _assert_no_external_resources(html_text)

    for forbidden in ("<script>", "<iframe", "<svg", "<img", "<b>CPU</b>", "<b>IC</b>", "<b>VDDQ</b>"):
        assert forbidden not in html_text, forbidden

    for expected in (
        "&lt;script&gt;alert(&quot;name&quot;)&lt;/script&gt;",
        "&lt;img src=x onerror=&quot;alert(1)&quot;&gt; &amp; &quot;quotes&quot;",
        "&lt;script&gt;cpu()&lt;/script&gt; &lt;b&gt;CPU&lt;/b&gt;",
        "Board &amp; Co &lt;img src=x onerror=alert(2)&gt;",
        "&lt;script&gt;bios()&lt;/script&gt; (2026-01-01)",
        "&lt;script&gt;tier()&lt;/script&gt;",
        "&lt;b&gt;IC&lt;/b&gt; &amp; Co",
        "&lt;svg onload=alert(1)&gt;",
        "&lt;script&gt;risk()&lt;/script&gt;",
        "&lt;script&gt;warn()&lt;/script&gt;",
        "&lt;script&gt;validation()&lt;/script&gt;",
        "&lt;iframe srcdoc=&quot;&lt;script&gt;frame()&lt;/script&gt;&quot;&gt;&lt;/iframe&gt;",
        "&lt;script&gt;plan_note()&lt;/script&gt;",
        "&lt;script&gt;key()&lt;/script&gt;",
        "&lt;script&gt;value()&lt;/script&gt;",
        "&lt;b&gt;VDDQ&lt;/b&gt;",
        "&lt;script&gt;volt()&lt;/script&gt;",
    ):
        assert expected in html_text, expected

    # The plan name is only used when the record has no name; it is escaped too.
    plan_named = build_bios_guide_html({"plan": plan, "hardware": hardware})
    assert "<script>plan_name()</script>" not in plan_named
    assert "&lt;script&gt;plan_name()&lt;/script&gt;" in plan_named


@pytest.mark.parametrize(
    "record",
    [
        ProfileRecord(name="Без плана", plan={}),
        ProfileRecord(name="Пустые тайминги", plan={"timings": {}}),
        ProfileRecord(name="Тайминги не словарь", plan={"timings": ["tCL"]}),
        {"name": "Словарь без плана"},
        {},
        None,
    ],
)
def test_missing_or_empty_plan_returns_valid_html(record):
    html_text = build_bios_guide_html(record)
    _assert_document(html_text)
    _assert_no_external_resources(html_text)
    assert RU_TITLE in html_text
    assert "План таймингов отсутствует или пуст" in html_text
    assert "данные оборудования не переданы" in html_text
    assert "Порядок действий" not in html_text
    assert "Тайминги для ручного ввода" not in html_text
    assert "Почему значения являются оценкой" not in html_text


def test_missing_plan_page_still_escapes_profile_and_hardware_names():
    record = _record(
        name="<script>no_plan_name()</script>",
        notes="<script>no_plan_note()</script>",
        plan={},
        hardware={"cpu": {"name": "<script>no_plan_cpu()</script>"}},
    )
    html_text = build_bios_guide_html(record)
    _assert_document(html_text)
    assert "<script>" not in html_text
    assert "&lt;script&gt;no_plan_name()&lt;/script&gt;" in html_text
    assert "&lt;script&gt;no_plan_cpu()&lt;/script&gt;" in html_text
    assert "План таймингов отсутствует или пуст" in html_text
    # Without a plan, plan-only sections are omitted entirely.
    assert "Порядок действий" not in html_text


def test_hardware_falls_back_to_record_and_can_be_overridden():
    missing = build_bios_guide_html(_record(hardware={}))
    assert "данные оборудования не переданы" in missing
    assert "AMD Ryzen 7 7800X3D" not in missing

    fallback = build_bios_guide_html(_record())
    assert "AMD Ryzen 7 7800X3D" in fallback
    assert "данные оборудования не переданы" not in fallback

    override = HardwareSnapshot(
        cpu=CpuInfo(vendor="Intel", name="Intel Core i7-13700K"),
        motherboard=MotherboardInfo(vendor="MSI", model="MAG B760M MORTAR", bios_version="7D90v1A"),
    )
    overridden = build_bios_guide_html(_record(), hardware=override)
    assert "Intel Core i7-13700K" in overridden
    assert "MSI MAG B760M MORTAR" in overridden
    assert "7D90v1A" in overridden
    assert "AMD Ryzen 7 7800X3D" not in overridden
    assert "ROG STRIX B650E-E GAMING WIFI" not in overridden

    as_dict = build_bios_guide_html(
        _record(),
        hardware={
            "cpu": {"vendor": "Intel", "name": "Intel Core i5-14600K"},
            "motherboard": {"vendor": "Gigabyte", "model": "B760M AORUS ELITE"},
        },
    )
    assert "Intel Core i5-14600K" in as_dict
    assert "Gigabyte B760M AORUS ELITE" in as_dict
    assert "AMD Ryzen 7 7800X3D" not in as_dict


def test_accepts_plain_dict_record_and_renders_live_comparison():
    record = {
        "name": "Dict profile",
        "plan": _plan(),
        "hardware": _hardware(),
        "notes": "dict notes",
    }
    live = {
        "clock": {"effective_mts": 4800, "voltage_v": 1.1, "memory_type": "DDR5", "gear": "Gear 2"},
        "timings": [
            {"key": "tCL", "value": 36},
            {"key": "tRCD", "value": 38},
            {"key": "LiveOnly", "label": "<i>live only</i>", "value": 11},
        ],
    }
    html_text = build_bios_guide_html(record, live=live)
    _assert_document(html_text)
    _assert_no_external_resources(html_text)
    for expected in (
        "Dict profile",
        "dict notes",
        "Сверка с Live-таймингами",
        "Live-данные: 4800 MT/s · DDR5 · 1.1 В · Gear 2",
        "<th>Live (сейчас)</th>",
        "<th>Цель плана</th>",
        "<th>Сверка</th>",
        "<tr><td>tCL</td><td>36</td><td>36</td><td>совпадает</td></tr>",
        "<tr><td>tRCD</td><td>38</td><td>36</td><td>отличается</td></tr>",
        "<tr><td>&lt;i&gt;live only&lt;/i&gt;</td><td>11</td><td>—</td><td>—</td></tr>",
    ):
        assert expected in html_text, expected
    assert "<i>live only</i>" not in html_text


def test_live_snapshot_without_timings_still_renders_clock_summary():
    record = _record()
    live = {"clock": {"effective_mts": 6000, "voltage_v": 1.35}, "timings": []}
    html_text = build_bios_guide_html(record, live=live)
    assert "Live-данные: 6000 MT/s · 1.35 В" in html_text
    assert "Live-тайминги не переданы." in html_text
    assert "<table class='live'>" not in html_text


def test_plan_without_voltages_or_warnings_renders_guidance():
    record = _record(notes="", plan=_plan(voltages={}, warnings=[], validation=[], notes=[]))
    html_text = build_bios_guide_html(record)
    _assert_document(html_text)
    assert "План не задаёт напряжения" in html_text
    assert "План не содержит предупреждений." in html_text
    assert "оставьте AUTO/по умолчанию" in html_text
    assert "План не задаёт напряжения — не меняйте их вручную, оставьте AUTO/по умолчанию." in html_text
    # No voltage table is emitted when the plan has none.
    assert "<table class='voltages'>" not in html_text
    # Profile notes section is omitted when neither the record nor the plan has notes.
    assert "Примечания к профилю" not in html_text
    # The timing table still renders.
    assert "<tr><td>tCL</td><td>36</td></tr>" in html_text


def test_stability_advice_is_escaped_and_step_seven_remains_mandatory():
    record = _record(
        plan=_plan(
            stability_advice='<script>advice()</script> "quoted"',
            stability_required=False,
        )
    )
    html_text = build_bios_guide_html(record)
    assert "<script>advice()</script>" not in html_text
    assert "&lt;script&gt;advice()&lt;/script&gt; &quot;quoted&quot;" in html_text
    assert "Не пропускайте проверку стабильности" in html_text
    assert "не обязательна, но рекомендуется" in html_text


def test_bare_plan_dict_is_accepted_as_record():
    plan = _plan(name="Bare plan")
    html_text = build_bios_guide_html(plan)
    _assert_document(html_text)
    assert "Bare plan" in html_text
    assert "<tr><td>tCL</td><td>36</td></tr>" in html_text
    assert "данные оборудования не переданы" in html_text

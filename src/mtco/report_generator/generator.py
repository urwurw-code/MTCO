"""Generate self-contained HTML/PDF reports from plain dictionaries.

Reports are estimates and evidence summaries, never test results produced by
MTCO.  All dynamic text is HTML-escaped.  PDF export uses ReportLab and a
Unicode TTF font available on Windows (Arial/Segoe UI) for Cyrillic support.
"""

from __future__ import annotations

import html
import json
import os
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from mtco import APP_NAME, __version__
from mtco.core.errors import MtcoError
from mtco.core.logging_config import get_logger
from mtco.core.models import RiskLevel, TimingGroup
from mtco.timing_engine.definitions import GROUP_ORDER, PRIMARY_KEYS, SECONDARY_KEYS, TERTIARY_KEYS, TIMING_BY_KEY

log = get_logger(__name__)


@dataclass(slots=True)
class ReportData:
    language: str = "ru"
    title: str = ""
    generated_at: str = field(default_factory=lambda: datetime.now().astimezone().isoformat(timespec="seconds"))
    hardware: dict[str, Any] = field(default_factory=dict)
    live: dict[str, Any] = field(default_factory=dict)
    spd: list[dict[str, Any]] = field(default_factory=list)
    plans: list[dict[str, Any]] = field(default_factory=list)
    baseline: dict[str, Any] | None = None
    inputs: dict[str, Any] = field(default_factory=dict)
    extra_notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


_TEXT = {
    "ru": {
        "report_title": "Отчёт Memory Timing Calculator & Optimizer",
        "disclaimer": "Это расчётный отчёт и сведения об оборудовании/SPD, а не результаты стресс-тестов. Оценки задержки и пропускной способности не являются измеренными показателями.",
        "hardware": "Оборудование",
        "inputs": "Исходные данные расчёта",
        "live": "Текущие параметры памяти (Live Memory Reader)",
        "spd": "SPD-модули",
        "plans": "Предлагаемые профили таймингов",
        "timings": "Тайминги",
        "parameters": "Параметр",
        "value": "Значение",
        "source": "Источник",
        "confidence": "Достоверность",
        "warnings": "Предупреждения",
        "notes": "Примечания",
        "not_available": "Недоступно",
        "none": "—",
        "generated": "Сформирован",
        "version": "Версия",
        "frequency": "Частота (MT/s)",
        "cas_latency": "Оценка CAS latency, нс",
        "bandwidth": "Теоретический пик, ГБ/с",
        "risk": "Риск",
        "stability": "Проверка стабильности",
        "stability_required": "обязательна",
        "voltages": "Напряжения (В)",
        "platform": "Платформа",
        "ic": "DRAM IC",
        "gear": "Gear",
        "uclk": "UCLK/FCLK",
        "gain_latency": "Оценка выигрыша по latency, %",
        "gain_bandwidth": "Оценка выигрыша по ПСП, %",
        "baseline": "Исходный референс",
        "no_data": "Данные не переданы",
        "safety": "Безопасность и ограничения",
        "compact_note": "Краткий отчёт: первичные тайминги и ключевые параметры. Полная таблица таймингов доступна в режиме «Полный».",
    },
    "en": {
        "report_title": "Memory Timing Calculator & Optimizer report",
        "disclaimer": "This is a calculation/hardware/SPD report, not stress-test results. Latency and bandwidth figures are estimates, not measured performance.",
        "hardware": "Hardware",
        "inputs": "Calculation inputs",
        "live": "Current memory parameters (Live Memory Reader)",
        "spd": "SPD modules",
        "plans": "Recommended timing profiles",
        "timings": "Timings",
        "parameters": "Parameter",
        "value": "Value",
        "source": "Source",
        "confidence": "Confidence",
        "warnings": "Warnings",
        "notes": "Notes",
        "not_available": "Unavailable",
        "none": "—",
        "generated": "Generated",
        "version": "Version",
        "frequency": "Frequency (MT/s)",
        "cas_latency": "Estimated CAS latency, ns",
        "bandwidth": "Theoretical peak, GB/s",
        "risk": "Risk",
        "stability": "Stability validation",
        "stability_required": "required",
        "voltages": "Voltages (V)",
        "platform": "Platform",
        "ic": "DRAM IC",
        "gear": "Gear",
        "uclk": "UCLK/FCLK",
        "gain_latency": "Estimated latency gain, %",
        "gain_bandwidth": "Estimated bandwidth gain, %",
        "baseline": "Baseline reference",
        "no_data": "No data supplied",
        "safety": "Safety and limitations",
        "compact_note": "Compact report: primary timings and key parameters only. Use the Full mode for every timing.",
    },
}

_RISK_COLORS = {
    "low": "#1b8a5a",
    "medium": "#b7791f",
    "high": "#c05621",
    "critical": "#b91c1c",
}

_INPUT_LABELS = {
    "ru": {
        "mode": "Режим", "memory_type": "Тип памяти", "target_frequency_mts": "Целевая частота, MT/s",
        "selected_ic": "DRAM IC", "platform": "Платформа / IMC", "dimm_count": "Модулей DIMM",
        "ranks_per_dimm": "Рангов на модуль", "channels": "Каналов", "goal": "Цель оптимизации",
        "gear": "Gear (Intel)", "fclk_mhz": "FCLK (AMD), МГц", "allow_extreme_above_target": "Extreme выше цели",
        "manual_overrides": "Ручные правки таймингов",
    },
    "en": {
        "mode": "Mode", "memory_type": "Memory type", "target_frequency_mts": "Target frequency, MT/s",
        "selected_ic": "DRAM IC", "platform": "Platform / IMC", "dimm_count": "DIMMs",
        "ranks_per_dimm": "Ranks per DIMM", "channels": "Channels", "goal": "Optimization goal",
        "gear": "Gear (Intel)", "fclk_mhz": "FCLK (AMD), MHz", "allow_extreme_above_target": "Extreme above target",
        "manual_overrides": "Manual timing edits",
    },
}

_GOAL_LABELS = {
    "ru": {
        "max_performance": "Максимальная производительность", "min_latency": "Минимальная задержка",
        "max_bandwidth": "Максимальная пропускная способность",
        "balanced": "Баланс производительности и стабильности", "gaming": "Повышение производительности в играх",
        "workload": "Оптимизация для рабочих нагрузок",
    },
    "en": {
        "max_performance": "Maximum performance", "min_latency": "Minimum latency",
        "max_bandwidth": "Maximum bandwidth", "balanced": "Balanced performance and stability",
        "gaming": "Gaming performance", "workload": "Workload optimisation",
    },
}

_MODE_LABELS = {
    "ru": {"calculator": "Калькулятор таймингов", "optimizer": "Оптимизатор памяти", "profiles": "Профили"},
    "en": {"calculator": "Timing calculator", "optimizer": "Memory optimizer", "profiles": "Profiles"},
}


def _text(language: str) -> dict[str, str]:
    return _TEXT["en"] if str(language).lower().startswith("en") else _TEXT["ru"]


def _fmt(value: Any, empty: str = "—") -> str:
    if value is None or value == "":
        return empty
    if isinstance(value, float):
        return f"{value:g}"
    if isinstance(value, (list, tuple)):
        return ", ".join(str(v) for v in value) or empty
    if isinstance(value, dict):
        return "; ".join(f"{k}={v}" for k, v in value.items())
    return str(value)


def _h(value: Any) -> str:
    return html.escape(_fmt(value))


def _input_rows(inputs: dict[str, Any], language: str) -> list[tuple[str, str]]:
    """Localise and format the calculation inputs shown in reports."""
    lang = "en" if str(language).lower().startswith("en") else "ru"
    labels = _INPUT_LABELS[lang]
    rows: list[tuple[str, str]] = []
    for key, value in (inputs or {}).items():
        if value is None or value == "" or value == {} or value == []:
            continue
        if key == "goal":
            value = _GOAL_LABELS[lang].get(str(value), value)
        elif key == "mode":
            value = _MODE_LABELS[lang].get(str(value), value)
        elif isinstance(value, bool):
            value = ("да" if value else "нет") if lang == "ru" else ("yes" if value else "no")
        elif isinstance(value, str) and key == "selected_ic" and value == "__generic__":
            value = ("Универсальная JEDEC-база (IC не выбран)" if lang == "ru" else "Generic JEDEC baseline (no IC)")
        elif isinstance(value, str) and value == "__auto__":
            value = ("Авто" if lang == "ru" else "Auto")
        elif key == "manual_overrides":
            if isinstance(value, dict):
                parts = []
                for tier, edits in value.items():
                    if isinstance(edits, dict) and edits:
                        parts.append(f"{tier}: " + ", ".join(f"{k}={v}" for k, v in edits.items()))
                value = "; ".join(parts) if parts else None
            if not value:
                continue
        rows.append((labels.get(key, key), _fmt(value)))
    return rows


def _inputs_html(inputs: dict[str, Any], language: str) -> str:
    rows = _input_rows(inputs, language)
    if not rows:
        return ""
    t = _text(language)
    body = "".join(
        f"<tr><th style='text-align:left;padding:4px 14px 4px 0;vertical-align:top;'>{_h(label)}</th><td style='padding:4px 0;'>{_h(value)}</td></tr>"
        for label, value in rows
    )
    return f"<h2>{_h(t['inputs'])}</h2><table class='kv'>{body}</table>"


def _plan_table_rows(plan: dict[str, Any], language: str) -> list[list[str]]:
    t = _text(language)
    timings = plan.get("timings") or {}
    rows: list[list[str]] = []
    seen: set[str] = set()
    for group in GROUP_ORDER:
        for spec in TIMING_BY_KEY.values():
            if spec.group is group and spec.key in timings and spec.key not in seen:
                rows.append([spec.label_ru if language == "ru" else spec.label_en, _fmt(timings.get(spec.key), t["none"])])
                seen.add(spec.key)
    for key, value in timings.items():
        if key not in seen:
            rows.append([key, _fmt(value)])
    return rows


def _grouped_timings(plan: dict[str, Any]) -> list[tuple[str, list[tuple[str, Any]]]]:
    timings = plan.get("timings") or {}
    result: list[tuple[str, list[tuple[str, Any]]]] = []
    used: set[str] = set()
    for group in GROUP_ORDER:
        entries = []
        for spec in TIMING_BY_KEY.values():
            if spec.group is group and spec.key in timings and spec.key not in used:
                entries.append((spec.key, timings[spec.key]))
                used.add(spec.key)
        if entries:
            result.append((group.value, entries))
    extra = [(k, v) for k, v in timings.items() if k not in used]
    if extra:
        result.append(("Extra", extra))
    return result


def _hardware_html(hw: dict[str, Any]) -> str:
    if not hw:
        return ""
    cpu = hw.get("cpu") or {}
    mb = hw.get("motherboard") or {}
    modules = hw.get("modules") or []
    parts = [
        ("CPU", f"{_fmt(cpu.get('vendor'))} {_fmt(cpu.get('name'))}"),
        ("Поколение / платформа", f"{_fmt(cpu.get('generation'))} / {_fmt(cpu.get('platform'))}"),
        ("IMC", _fmt(cpu.get("imc"))),
        ("Ядра / потоки", f"{_fmt(cpu.get('cores'))} / {_fmt(cpu.get('threads'))}"),
        ("Материнская плата", f"{_fmt(mb.get('vendor'))} {_fmt(mb.get('model'))}"),
        ("Чипсет", f"{_fmt(mb.get('chipset'))} ({_fmt(mb.get('chipset_confidence'))})"),
        ("BIOS", f"{_fmt(mb.get('bios_version'))} от {_fmt(mb.get('bios_date'))}"),
        ("Слоты DIMM", f"{_fmt(hw.get('used_slots'))} занято из {_fmt(mb.get('dimm_slots'))}"),
        ("Топология", _fmt(hw.get("topology"))),
        ("Профиль платформы", _fmt(hw.get("platform_profile_label") or hw.get("platform_profile_id"))),
        ("Ручной ввод", "да" if hw.get("manual_entry") else "нет"),
    ]
    rows = "".join(f"<tr><th>{_h(k)}</th><td>{_h(v)}</td></tr>" for k, v in parts)
    module_rows = "".join(
        "<tr>" + "".join(f"<td>{_h(m.get(k))}</td>" for k in ("locator", "capacity_gib", "configured_speed_mts", "rated_speed_mts", "memory_type", "manufacturer", "part_number", "channel")) + "</tr>"
        for m in modules
    )
    warning_list = "".join(f"<li>{_h(w)}</li>" for w in (hw.get("warnings") or []))
    return (
        f"<h2>Оборудование</h2><table class='kv'>{rows}</table>"
        + ("<h3>Модули памяти (SMBIOS)</h3><table><thead><tr>" + "".join(f"<th>{_h(k)}</th>" for k in ("Слот", "ГиБ", "Текущая, MT/s", "Паспортная, MT/s", "Тип", "Производитель", "Part Number", "Канал")) + f"</tr></thead><tbody>{module_rows}</tbody></table>" if modules else "<p>Модули не обнаружены/не переданы.</p>")
        + (f"<div class='warn'><h4>Предупреждения</h4><ul>{warning_list}</ul></div>" if warning_list else "")
    )


def _live_html(live: dict[str, Any], t: dict[str, str]) -> str:
    if not live:
        return ""
    clock = live.get("clock") or {}
    cards = [
        ("Effective", f"{_fmt(clock.get('effective_mts'))} MT/s"),
        ("DCLK", f"{_fmt(clock.get('dclk_mhz'))} MHz"),
        ("Тип", _fmt(clock.get("memory_type"))),
        ("Gear", _fmt(clock.get("gear"))),
        ("UCLK/FCLK", f"{_fmt(clock.get('fclk_mhz'))} / {_fmt(clock.get('uclk_mode'))}"),
        ("Command Rate", _fmt(clock.get("command_rate"))),
        ("Напряжение", f"{_fmt(clock.get('voltage_v'))} V"),
        ("Адаптер", _fmt(live.get("adapter"))),
        ("Источник", _fmt(clock.get("source"))),
        ("Достоверность", _fmt(clock.get("confidence"))),
    ]
    cards_html = "".join(f"<div class='card'><span>{_h(k)}</span><strong>{_h(v)}</strong></div>" for k, v in cards)
    timings = live.get("timings") or []
    rows = "".join(
        f"<tr><td>{_h(x.get('key'))}</td><td>{_h(x.get('value') if x.get('value') is not None else t['not_available'])}</td>"
        f"<td>{_h(x.get('source'))}</td><td>{_h(x.get('confidence'))}</td><td>{_h(x.get('raw_register'))}</td></tr>"
        for x in timings
    )
    notes = "".join(f"<li>{_h(n)}</li>" for n in (live.get("notes") or []))
    return (
        f"<h2>{_h(t['live'])}</h2><div class='cards'>{cards_html}</div>"
        + ("<table><thead><tr><th>Тайминг</th><th>Значение</th><th>Источник</th><th>Достоверность</th><th>Регистр</th></tr></thead><tbody>" + rows + "</tbody></table>" if timings else "<p>Тайминги не переданы.</p>")
        + (f"<div class='notes'><h4>{_h(t['notes'])}</h4><ul>{notes}</ul></div>" if notes else "")
    )


def _spd_html(spd: list[dict[str, Any]], t: dict[str, str]) -> str:
    if not spd:
        return ""
    blocks: list[str] = []
    for module in spd:
        address = module.get("smbus_address")
        address_text = f"0x{int(address):02X}" if address else ""
        label = f"{address_text} {module.get('module_manufacturer') or ''} {module.get('part_number') or ''}".strip() or "SPD"
        blocks.append(f"<h3>{_h(label)}</h3>")
        facts = [
            ("Тип", module.get("memory_type")), ("Объём, ГБ", module.get("capacity_gb")), ("ГиБ", module.get("capacity_gib")),
            ("Ранги", module.get("rank_count")), ("Организация", f"x{_fmt(module.get('device_width'))}, шина {_fmt(module.get('bus_width'))}-bit × {_fmt(module.get('channels'))}"),
            ("DRAM", f"{_fmt(module.get('dram_manufacturer'))} {_fmt(module.get('dram_stepping'))} {_fmt(module.get('dram_revision'))}".strip()),
            ("Модуль", f"{_fmt(module.get('module_manufacturer'))}, rev {_fmt(module.get('module_revision'))}"),
            ("Серийный №", module.get("serial_number")), ("Дата", module.get("manufacturing_date")),
            ("Температура, °C", module.get("temperature_c")),
            ("CRC", "; ".join(f"{c.get('label')}: {c.get('status')}" for c in (module.get("crc_checks") or []))),
        ]
        rows = "".join(f"<tr><th>{_h(k)}</th><td>{_h(v)}</td></tr>" for k, v in facts)
        blocks.append(f"<table class='kv'>{rows}</table>")
        prof_rows = ""
        for p in module.get("profiles") or []:
            timings = ", ".join(f"{k}={v}" for k, v in (p.get("timings") or {}).items())
            volts = ", ".join(f"{k}={v}" for k, v in (p.get("voltages") or {}).items())
            prof_rows += f"<tr><td>{_h(p.get('kind'))}</td><td>{_h(p.get('name'))}</td><td>{_h(p.get('frequency_mts'))}</td><td>{_h(timings)}</td><td>{_h(volts)}</td></tr>"
        if prof_rows:
            blocks.append(f"<h4>Профили SPD (JEDEC / XMP / EXPO)</h4><table><thead><tr><th>Тип</th><th>Имя</th><th>MT/s</th><th>Тайминги (такты)</th><th>Напряжения</th></tr></thead><tbody>{prof_rows}</tbody></table>")
        warnings = module.get("warnings") or []
        if warnings:
            blocks.append("<div class='warn'><ul>" + "".join(f"<li>{_h(w)}</li>" for w in warnings) + "</ul></div>")
    return f"<h2>{_h(t['spd'])}</h2>" + "".join(blocks)


def _plans_html(plans: list[dict[str, Any]], t: dict[str, str], compact: bool = False, language: str = "ru") -> str:
    if not plans:
        return ""
    blocks: list[str] = []
    for plan in plans:
        if compact:
            timings = plan.get("timings") or {}
            rows = []
            for key in ("tCL", "tRCD", "tRP", "tRAS", "CommandRate", "tRFC", "tREFI", "tWR"):
                if key in timings:
                    spec = TIMING_BY_KEY.get(key)
                    label = (spec.label_en if str(language).lower().startswith("en") else spec.label_ru) if spec else key
                    rows.append(f"<tr><td>{_h(label)}</td><td>{_h(timings[key])}</td></tr>")
            voltages = ", ".join(f"{k}={v}" for k, v in (plan.get("voltages") or {}).items())
            risk = f"{_fmt(plan.get('risk'))} ({_fmt(plan.get('risk_score'))})"
            blocks.append(
                f"<section class='plan'><h3>{_h(plan.get('name') or plan.get('tier'))}</h3>"
                f"<p><b>{_h(t['frequency'])}:</b> {_h(plan.get('frequency_mts'))} MT/s; "
                f"<b>{_h(t['cas_latency'])}:</b> {_h(plan.get('cas_latency_ns'))} ns; "
                f"<b>{_h(t['bandwidth'])}:</b> {_h(plan.get('bandwidth_gbs'))} GB/s; "
                f"<b>{_h(t['risk'])}:</b> {_h(risk)}</p>"
                + f"<p><b>{_h(t['platform'])}:</b> {_h(plan.get('platform_label'))}; <b>{_h(t['ic'])}:</b> {_h(plan.get('ic_label'))}; "
                + f"<b>{_h(t['gear'])}:</b> {_h(plan.get('gear') or t['none'])}</p>"
                + f"<p><b>{_h(t['voltages'])}:</b> {_h(voltages or t['none'])}</p>"
                + f"<p><b>{_h(t['stability'])}:</b> {_h(plan.get('stability_advice') or t['stability_required'])}</p>"
                + f"<table class='timings'><thead><tr><th>{_h(t['parameters'])}</th><th>{_h(t['value'])}</th></tr></thead><tbody>{''.join(rows)}</tbody></table>"
                + "</section>"
            )
            continue
        timing_rows = "".join(
            f"<tr><td>{_h(k)}</td><td>{_h(v)}</td></tr>"
            for group, entries in _grouped_timings(plan)
            for k, v in entries
        )
        voltages = ", ".join(f"{k}={v}" for k, v in (plan.get("voltages") or {}).items())
        gain = ""
        if plan.get("latency_gain_pct") is not None or plan.get("bandwidth_gain_pct") is not None:
            gain = (
                f"<p class='small'>{_h(t['gain_latency'])}: {_h(plan.get('latency_gain_pct'))}; "
                f"{_h(t['gain_bandwidth'])}: {_h(plan.get('bandwidth_gain_pct'))}</p>"
            )
        warnings = plan.get("warnings") or []
        validation = plan.get("validation") or []
        blocks.append(
            f"<section class='plan'><h3>{_h(plan.get('name') or plan.get('tier'))}</h3>"
            + "<div class='cards'>"
            + f"<div class='card'><span>{_h(t['frequency'])}</span><strong>{_h(plan.get('frequency_mts'))}</strong></div>"
            + f"<div class='card'><span>{_h(t['cas_latency'])}</span><strong>{_h(plan.get('cas_latency_ns'))}</strong></div>"
            + f"<div class='card'><span>{_h(t['bandwidth'])}</span><strong>{_h(plan.get('bandwidth_gbs'))}</strong></div>"
            + f"<div class='card'><span>{_h(t['risk'])}</span><strong style='color:{_RISK_COLORS.get(str(plan.get('risk')), '#334155')}'>{_h(plan.get('risk'))} ({_h(plan.get('risk_score'))})</strong></div>"
            + "</div>"
            + f"<p><b>{_h(t['platform'])}:</b> {_h(plan.get('platform_label'))}; <b>{_h(t['ic'])}:</b> {_h(plan.get('ic_label'))}; "
            + f"<b>{_h(t['gear'])}:</b> {_h(plan.get('gear') or t['none'])}; <b>{_h(t['uclk'])}:</b> {_h(plan.get('fclk_mhz') or t['none'])} / {_h(plan.get('uclk_mode') or t['none'])}</p>"
            + f"<p><b>{_h(t['voltages'])}:</b> {_h(voltages)}</p>{gain}"
            + f"<p><b>{_h(t['stability'])}:</b> {_h(plan.get('stability_advice') or t['stability_required'])}</p>"
            + f"<table class='timings'><thead><tr><th>{_h(t['parameters'])}</th><th>{_h(t['value'])}</th></tr></thead><tbody>{timing_rows}</tbody></table>"
            + (f"<div class='warn'><h4>{_h(t['warnings'])}</h4><ul>" + "".join(f"<li>{_h(w)}</li>" for w in warnings) + "</ul></div>" if warnings else "")
            + (f"<div class='error'><h4>Validation</h4><ul>" + "".join(f"<li>{_h(w)}</li>" for w in validation) + "</ul></div>" if validation else "")
            + "</section>"
        )
    return f"<h2>{_h(t['plans'])}</h2>" + "".join(blocks)


def _report_css() -> str:
    return """
    :root { color-scheme: light; }
    body { font-family: "Segoe UI", Arial, sans-serif; color: #0f172a; background: #f1f5f9; margin: 0; padding: 28px; line-height: 1.45; }
    main { max-width: 1180px; margin: 0 auto; background: #fff; padding: 32px 36px; border-radius: 12px; box-shadow: 0 6px 30px rgba(15,23,42,.12); }
    h1 { margin: 0 0 4px; font-size: 26px; } h2 { margin-top: 32px; padding-bottom: 8px; border-bottom: 2px solid #e2e8f0; font-size: 20px; }
    h3 { margin: 24px 0 8px; font-size: 16px; } h4 { margin: 12px 0 6px; }
    .meta { color: #64748b; font-size: 13px; margin-bottom: 18px; }
    .disclaimer { background: #fff7ed; border-left: 4px solid #f59e0b; padding: 12px 16px; border-radius: 6px; margin: 16px 0 24px; }
    table { width: 100%; border-collapse: collapse; margin: 10px 0 18px; font-size: 13px; }
    th, td { border: 1px solid #cbd5e1; padding: 6px 8px; text-align: left; vertical-align: top; overflow-wrap: anywhere; }
    th { background: #f1f5f9; font-weight: 600; } table.kv th { width: 28%; }
    .cards { display: flex; flex-wrap: wrap; gap: 10px; margin: 10px 0 14px; }
    .card { border: 1px solid #cbd5e1; border-radius: 8px; padding: 8px 12px; min-width: 150px; max-width: 360px; background: #f8fafc; }
    .card span { display: block; color: #64748b; font-size: 11px; } .card strong { font-size: 14px; overflow-wrap: anywhere; }
    .warn { background: #fff7ed; border-left: 4px solid #f59e0b; padding: 8px 14px; margin: 10px 0; border-radius: 4px; font-size: 13px; }
    .error { background: #fef2f2; border-left: 4px solid #b91c1c; padding: 8px 14px; margin: 10px 0; border-radius: 4px; font-size: 13px; }
    .notes { background: #f8fafc; padding: 8px 14px; border-radius: 6px; font-size: 13px; }
    .small { color: #475569; font-size: 12px; } .plan { padding-top: 4px; }
    footer { margin-top: 28px; color: #64748b; font-size: 12px; border-top: 1px solid #e2e8f0; padding-top: 14px; }
    @media print { body { background: #fff; padding: 0; } main { box-shadow: none; border-radius: 0; padding: 0; max-width: none; } }
    """


def build_report_html(data: ReportData, mode: str = "full") -> str:
    t = _text(data.language)
    compact = str(mode or "full").lower() in {"compact", "short", "brief"}
    title = data.title or t["report_title"]
    sections = [
        f"<h1>{_h(title)}</h1>",
        f"<div class='meta'>{_h(t['generated'])}: {_h(data.generated_at)} · {_h(t['version'])}: {_h(__version__)}</div>",
        f"<div class='disclaimer'>{_h(t['disclaimer'])}</div>",
    ]
    inputs_html = _inputs_html(data.inputs, data.language)
    if inputs_html:
        sections.append(inputs_html)
    if data.hardware:
        sections.append(_hardware_html(data.hardware))
    else:
        sections.append(f"<h2>{_h(t['hardware'])}</h2><p>{_h(t['no_data'])}</p>")
    if data.live:
        sections.append(_live_html(data.live, t))
    if data.spd and not compact:
        sections.append(_spd_html(data.spd, t))
    if data.baseline:
        base = data.baseline
        sections.append(
            f"<h2>{_h(t['baseline'])}</h2><p>{_h(base.get('name'))}: {_h(base.get('frequency_mts'))} MT/s, "
            f"tCL={_h((base.get('timings') or {}).get('tCL'))}, risk={_h(base.get('risk'))}. "
            "Это референс для сравнения, а не измеренный текущий профиль.</p>"
        )
    if compact:
        sections.append(f"<div class='small'>{_h(t['compact_note'])}</div>")
    if data.plans:
        sections.append(_plans_html(data.plans, t, compact=compact, language=data.language))
    if data.extra_notes:
        sections.append(f"<h2>{_h(t['notes'])}</h2><div class='notes'><ul>" + "".join(f"<li>{_h(n)}</li>" for n in data.extra_notes) + "</ul></div>")
    sections.append(
        f"<h2>{_h(t['safety'])}</h2><div class='notes'><ul>"
        "<li>MTCO не записывает SPD EEPROM и не изменяет BIOS/настройки памяти автоматически.</li>"
        "<li>Настройки из отчёта вводятся вручную в BIOS. После ошибок верните исходный профиль.</li>"
        "<li>Нестабильная память может повреждать данные; перед экспериментами сделайте резервную копию.</li>"
        "<li>Результаты стресс-тестов и статусы профилей хранятся в БД и не подменяются расчётными оценками.</li>"
        "</ul></div>"
    )
    sections.append(f"<footer>{_h(APP_NAME)} · {_h(__version__)} · отчёт самодостаточен (без внешних ресурсов)</footer>")
    return (
        "<!DOCTYPE html><html lang='" + ("en" if data.language.startswith("en") else "ru") + "'><head><meta charset='utf-8'>"
        f"<meta name='viewport' content='width=device-width, initial-scale=1'><title>{_h(title)}</title><style>{_report_css()}</style></head>"
        "<body><main>" + "".join(sections) + "</main></body></html>"
    )


def write_html(data: ReportData, destination: str | Path, mode: str = "full") -> Path:
    path = Path(destination)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(build_report_html(data, mode=mode), encoding="utf-8")
    return path


def _register_pdf_font() -> tuple[str, str]:
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    regular = "MTCO-Regular"
    bold = "MTCO-Bold"
    if regular in pdfmetrics.getRegisteredFontNames():
        return regular, bold
    candidates: list[tuple[str, str]] = []
    if os.name == "nt":
        windir = os.environ.get("WINDIR", r"C:\Windows")
        fonts = Path(windir) / "Fonts"
        candidates += [
            (str(fonts / "arial.ttf"), str(fonts / "arialbd.ttf")),
            (str(fonts / "segoeui.ttf"), str(fonts / "segoeuib.ttf")),
            (str(fonts / "calibri.ttf"), str(fonts / "calibrib.ttf")),
        ]
    candidates += [
        ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
        ("/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf", "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"),
    ]
    for reg_path, bold_path in candidates:
        if Path(reg_path).is_file():
            pdfmetrics.registerFont(TTFont(regular, reg_path))
            if Path(bold_path).is_file():
                pdfmetrics.registerFont(TTFont(bold, bold_path))
            else:
                pdfmetrics.registerFont(TTFont(bold, reg_path))
            return regular, bold
    raise MtcoError("Для PDF с кириллицей нужен Unicode TTF-шрифт (Arial/Segoe UI/DejaVu Sans), но он не найден.")


def export_pdf(data: ReportData, destination: str | Path, mode: str = "full") -> Path:
    """Render a text-focused PDF report using ReportLab and a Unicode font."""
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_LEFT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    try:
        import reportlab  # noqa: F401
    except ImportError as exc:  # pragma: no cover
        raise MtcoError("Для PDF-экспорта установите пакет reportlab.") from exc
    regular, bold = _register_pdf_font()
    styles = getSampleStyleSheet()
    body = ParagraphStyle("MtcoBody", parent=styles["BodyText"], fontName=regular, fontSize=8.6, leading=11.5, alignment=TA_LEFT, spaceAfter=3)
    small = ParagraphStyle("MtcoSmall", parent=body, fontSize=7.3, leading=9.5, textColor=colors.HexColor("#475569"))
    warning_style = ParagraphStyle("MtcoWarn", parent=body, backColor=colors.HexColor("#fff7ed"), borderColor=colors.HexColor("#f59e0b"), borderWidth=0.6, borderPadding=5, spaceBefore=4, spaceAfter=6)
    h1 = ParagraphStyle("MtcoH1", parent=styles["Heading1"], fontName=bold, fontSize=17, leading=21, spaceAfter=5, textColor=colors.HexColor("#0f172a"))
    h2 = ParagraphStyle("MtcoH2", parent=styles["Heading2"], fontName=bold, fontSize=12, leading=15, spaceBefore=10, spaceAfter=4, textColor=colors.HexColor("#0f172a"))
    title = data.title or _text(data.language)["report_title"]
    t = _text(data.language)
    compact = str(mode or "full").lower() in {"compact", "short", "brief"}
    story: list[Any] = [
        Paragraph(_h(title), h1),
        Paragraph(_h(f"{t['generated']}: {data.generated_at} · {t['version']}: {__version__}"), small),
        Spacer(1, 3 * mm),
        Paragraph(_h(t["disclaimer"]), warning_style),
    ]

    def esc(value: Any) -> str:
        return _h(value)

    def table(rows: list[list[Any]], widths: list[float] | None = None, header: bool = True, font_size: float = 7.8) -> Table:
        cell_style = ParagraphStyle("MtcoCell", parent=body, fontSize=font_size, leading=font_size * 1.32, spaceAfter=0)
        cell_bold = ParagraphStyle("MtcoCellBold", parent=cell_style, fontName=bold)
        data_rows: list[list[Any]] = []
        for i, row in enumerate(rows):
            data_rows.append([Paragraph(esc(value), cell_bold if (header and i == 0) else cell_style) for value in row])
        result = Table(data_rows, colWidths=widths, repeatRows=1 if header else 0)
        style = [
            ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#cbd5e1")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 3), ("RIGHTPADDING", (0, 0), (-1, -1), 3),
            ("TOPPADDING", (0, 0), (-1, -1), 2.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
        ]
        if header:
            style += [("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#f1f5f9"))]
        result.setStyle(TableStyle(style))
        return result

    page_width = A4[0] - 30 * mm

    # Calculation inputs (frequency, IC, topology, goal and manual edits).
    input_rows = _input_rows(data.inputs, data.language)
    if input_rows:
        story.append(Paragraph(_h(t["inputs"]), h2))
        rows = [[t["parameters"], t["value"]]] + [[label, value] for label, value in input_rows]
        story.append(table(rows, [page_width * 0.34, page_width * 0.66]))

    # Hardware
    hw = data.hardware
    story.append(Paragraph(_h(t["hardware"]), h2))
    if hw:
        cpu, mb = hw.get("cpu") or {}, hw.get("motherboard") or {}
        rows = [
            ["Поле", "Значение"],
            ["CPU", f"{_fmt(cpu.get('vendor'))} {_fmt(cpu.get('name'))}"],
            ["Поколение / платформа / IMC", f"{_fmt(cpu.get('generation'))} / {_fmt(cpu.get('platform'))} / {_fmt(cpu.get('imc'))}"],
            ["Материнская плата", f"{_fmt(mb.get('vendor'))} {_fmt(mb.get('model'))}"],
            ["Чипсет / BIOS", f"{_fmt(mb.get('chipset'))} ({_fmt(mb.get('chipset_confidence'))}) / {_fmt(mb.get('bios_version'))} от {_fmt(mb.get('bios_date'))}"],
            ["Память / топология", f"{_fmt(hw.get('total_memory_gib'))} ГиБ; {_fmt(hw.get('topology'))}"],
            ["Профиль платформы", _fmt(hw.get("platform_profile_label") or hw.get("platform_profile_id"))],
        ]
        for module in hw.get("modules") or []:
            rows.append([
                f"Модуль {_fmt(module.get('locator'))}",
                f"{_fmt(module.get('capacity_gib'))} ГиБ, {_fmt(module.get('memory_type'))}, {_fmt(module.get('configured_speed_mts'))} MT/s, "
                f"{_fmt(module.get('manufacturer'))} {_fmt(module.get('part_number'))}, канал {_fmt(module.get('channel'))}",
            ])
        story.append(table(rows, [page_width * 0.3, page_width * 0.7]))
        for w in hw.get("warnings") or []:
            story.append(Paragraph("⚠ " + esc(w), small))
    else:
        story.append(Paragraph(esc(t["no_data"]), body))

    # Live
    live = data.live
    if live:
        story.append(Paragraph(_h(t["live"]), h2))
        clock = live.get("clock") or {}
        rows = [
            ["Поле", "Значение / источник"],
            ["Частота / DCLK", f"{_fmt(clock.get('effective_mts'))} MT/s / {_fmt(clock.get('dclk_mhz'))} МГц"],
            ["Тип / Gear / CR", f"{_fmt(clock.get('memory_type'))} / {_fmt(clock.get('gear'))} / {_fmt(clock.get('command_rate'))}"],
            ["UCLK/FCLK", f"FCLK {_fmt(clock.get('fclk_mhz'))} МГц; {_fmt(clock.get('uclk_mode'))}"],
            ["Напряжение", f"{_fmt(clock.get('voltage_v'))} В"],
            ["Адаптер / источник", f"{_fmt(live.get('adapter'))}: {_fmt(clock.get('source'))}"],
            ["Достоверность", _fmt(clock.get("confidence"))],
        ]
        story.append(table(rows, [page_width * 0.24, page_width * 0.76]))
        timing_rows = [["Тайминг", "Значение", "Источник"]]
        for item in live.get("timings") or []:
            timing_rows.append([item.get("key"), item.get("value") if item.get("value") is not None else t["not_available"], item.get("source")])
        if len(timing_rows) > 1:
            story.append(table(timing_rows, [page_width * 0.18, page_width * 0.17, page_width * 0.65], font_size=7.4))
        for note in live.get("notes") or []:
            story.append(Paragraph("• " + esc(note), small))

    # SPD
    if data.spd and not compact:
        story.append(Paragraph(_h(t["spd"]), h2))
        for module in data.spd:
            label = f"{_fmt(module.get('module_manufacturer'))} {_fmt(module.get('part_number'))} ({_fmt(module.get('memory_type'))}, {_fmt(module.get('capacity_gb'))} ГБ)".strip()
            story.append(Paragraph(esc(label), ParagraphStyle("MtcoH3", parent=h2, fontSize=9.5, leading=12, spaceBefore=5)))
            rows = [["Поле", "Значение"]]
            for k, label2 in [
                ("module_manufacturer", "Производитель модуля"), ("dram_manufacturer", "DRAM-производитель"),
                ("dram_stepping", "DRAM stepping"), ("rank_count", "Ранги"), ("device_width", "Организация"),
                ("tck_min_ps", "tCKmin, пс"), ("temperature_c", "Температура, °C"), ("serial_number", "Серийный номер"),
            ]:
                rows.append([label2, _fmt(module.get(k))])
            if module.get("crc_checks"):
                rows.append(["CRC", "; ".join(f"{c.get('label')}: {c.get('status')}" for c in module["crc_checks"])])
            story.append(table(rows, [page_width * 0.28, page_width * 0.72], font_size=7.5))
            prof_rows = [["Тип", "Имя", "MT/s", "Тайминги (такты)", "Напряжения"]]
            for profile in module.get("profiles") or []:
                prof_rows.append([
                    profile.get("kind"), profile.get("name"), profile.get("frequency_mts"),
                    ", ".join(f"{k}={v}" for k, v in (profile.get("timings") or {}).items()),
                    ", ".join(f"{k}={v}" for k, v in (profile.get("voltages") or {}).items()),
                ])
            if len(prof_rows) > 1:
                story.append(table(prof_rows, [page_width * 0.08, page_width * 0.18, page_width * 0.09, page_width * 0.43, page_width * 0.22], font_size=7.0))
            for warning in module.get("warnings") or []:
                story.append(Paragraph("⚠ " + esc(warning), small))

    # Baseline + plans
    if data.baseline:
        base = data.baseline
        story.append(Paragraph(_h(t["baseline"]), h2))
        story.append(Paragraph(esc(
            f"{base.get('name')}: {base.get('frequency_mts')} MT/s; tCL={_fmt((base.get('timings') or {}).get('tCL'))}; "
            f"estimated CAS latency={_fmt(base.get('cas_latency_ns'))} ns; theoretical bandwidth={_fmt(base.get('bandwidth_gbs'))} GB/s. "
            "Comparison reference only, not a measured current profile."
        ), body))
    if data.plans:
        story.append(Paragraph(_h(t["plans"]), h2))
        summary = [["Вариант", "MT/s", "tCL-tRCD-tRP-tRAS", "CAS est, нс", "ПСП теор., ГБ/с", "Риск"]]
        for plan in data.plans:
            tm = plan.get("timings") or {}
            summary.append([
                plan.get("name") or plan.get("tier"), plan.get("frequency_mts"),
                f"{_fmt(tm.get('tCL'))}-{_fmt(tm.get('tRCD'))}-{_fmt(tm.get('tRP'))}-{_fmt(tm.get('tRAS'))}",
                plan.get("cas_latency_ns"), plan.get("bandwidth_gbs"),
                f"{plan.get('risk')} ({plan.get('risk_score')})",
            ])
        story.append(table(summary, [page_width * 0.27, page_width * 0.09, page_width * 0.17, page_width * 0.12, page_width * 0.15, page_width * 0.2], font_size=7.6))
        if any(p.get("latency_gain_pct") is not None for p in data.plans):
            gain_rows = [["Вариант", "Оценка latency gain, %", "Оценка bandwidth gain, %"]]
            for plan in data.plans:
                gain_rows.append([plan.get("name") or plan.get("tier"), plan.get("latency_gain_pct"), plan.get("bandwidth_gain_pct")])
            story.append(table(gain_rows, [page_width * 0.45, page_width * 0.275, page_width * 0.275], font_size=7.6))
        for plan in data.plans:
            story.append(PageBreak() if False else Spacer(1, 3 * mm))
            story.append(Paragraph(esc(plan.get("name") or plan.get("tier")), ParagraphStyle("MtcoPlan", parent=h2, fontSize=10.5, leading=13, spaceBefore=5)))
            story.append(Paragraph(esc(
                f"{t['platform']}: {_fmt(plan.get('platform_label'))}; {t['ic']}: {_fmt(plan.get('ic_label'))}; "
                f"Gear: {_fmt(plan.get('gear') or t['none'])}; UCLK/FCLK: {_fmt(plan.get('fclk_mhz') or t['none'])} / {_fmt(plan.get('uclk_mode') or t['none'])}; "
                f"напряжения: {_fmt(plan.get('voltages'))}; риск: {_fmt(plan.get('risk'))} ({_fmt(plan.get('risk_score'))})."
            ), small))
            story.append(Paragraph(esc(f"{t['stability']}: {_fmt(plan.get('stability_advice'))}"), small))
            by_group = _grouped_timings(plan)
            if compact:
                keep = {"tCL", "tRCD", "tRP", "tRAS", "CommandRate", "tRFC", "tREFI", "tWR"}
                by_group = [(group, [(k, v) for k, v in entries if k in keep]) for group, entries in by_group]
                by_group = [(group, entries) for group, entries in by_group if entries]
            # Compact multi-column pair table: parameter, value, parameter, value.
            flat = [(k, v) for _group, entries in by_group for k, v in entries]
            rows = [["Параметр", "Значение", "Параметр", "Значение"]]
            half = (len(flat) + 1) // 2
            for i in range(half):
                left = flat[i]
                right = flat[i + half] if i + half < len(flat) else ("", "")
                rows.append([left[0], left[1], right[0], right[1]])
            story.append(table(rows, [page_width * 0.25, page_width * 0.15, page_width * 0.25, page_width * 0.35], font_size=7.3))
            for w in plan.get("warnings") or []:
                story.append(Paragraph("⚠ " + esc(w), small))
            for w in plan.get("validation") or []:
                story.append(Paragraph("Ошибка проверки: " + esc(w), small))
            for n in plan.get("notes") or []:
                story.append(Paragraph("• " + esc(n), small))

    if data.extra_notes:
        story.append(Paragraph(_h(t["notes"]), h2))
        for note in data.extra_notes:
            story.append(Paragraph("• " + esc(note), body))
    story.append(Spacer(1, 4 * mm))
    story.append(Paragraph(esc(
        "MTCO не записывает SPD EEPROM и не изменяет BIOS. Настройки вводятся вручную; сохраните резервную копию данных и исходный профиль. "
        "Оценки не являются результатами стресс-тестов."
    ), warning_style))

    path = Path(destination)
    path.parent.mkdir(parents=True, exist_ok=True)
    doc = SimpleDocTemplate(
        str(path), pagesize=A4,
        leftMargin=15 * mm, rightMargin=15 * mm, topMargin=14 * mm, bottomMargin=14 * mm,
        title=title, author=APP_NAME, subject="Memory timing report",
    )

    def footer(canvas: Any, doc_: Any) -> None:
        canvas.saveState()
        canvas.setFont(regular, 7)
        canvas.setFillColor(colors.HexColor("#64748b"))
        canvas.drawString(15 * mm, 8 * mm, f"{APP_NAME} · расчётный отчёт · стр. {doc_.page}")
        canvas.restoreState()

    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return path


def export_report(data: ReportData, destination: str | Path, mode: str = "full") -> Path:
    path = Path(destination)
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        return export_pdf(data, path, mode=mode)
    if suffix in {".html", ".htm"}:
        return write_html(data, path, mode=mode)
    raise MtcoError("Поддерживаются форматы отчёта .html и .pdf.")

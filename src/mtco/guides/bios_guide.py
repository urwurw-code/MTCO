"""Self-contained printable BIOS entry guide for saved MTCO profiles.

The guide is an independent backend helper: it renders values from a saved
profile plan for manual entry in UEFI/BIOS and never touches firmware.  All
dynamic text is HTML-escaped, and the generated document loads no scripts,
stylesheets, fonts or images from the network.
"""

from __future__ import annotations

import dataclasses
import html
from collections.abc import Mapping
from typing import Any

from mtco.core.models import HardwareSnapshot, LiveMemorySnapshot, ProfileRecord
from mtco.timing_engine.definitions import GROUP_ORDER, PRIMARY_KEYS, TIMING_BY_KEY

__all__ = ["build_bios_guide_html"]


_CSS = """
@page { size: A4; margin: 13mm 12mm; }
* { box-sizing: border-box; }
html { color-scheme: light; }
body { margin: 0; padding: 22px; background: #f1f5f9; color: #0f172a;
  font-family: "Segoe UI", Arial, Helvetica, sans-serif; font-size: 13px; line-height: 1.45; }
main { max-width: 920px; margin: 0 auto; padding: 26px 32px; background: #fff; border-radius: 10px;
  box-shadow: 0 4px 18px rgba(15, 23, 42, 0.10); }
h1 { margin: 0 0 6px; font-size: 22px; line-height: 1.25; }
h2 { margin: 22px 0 8px; padding-bottom: 5px; border-bottom: 1.5px solid #e2e8f0; font-size: 16px; }
h3 { margin: 12px 0 5px; font-size: 13.5px; }
p { margin: 6px 0 10px; }
.intro { color: #475569; font-size: 12.5px; }
.notice { margin: 12px 0 16px; padding: 9px 13px; background: #fff7ed; border-left: 4px solid #d97706;
  border-radius: 4px; overflow-wrap: anywhere; }
.missing { padding: 8px 12px; background: #f8fafc; border: 1px dashed #cbd5e1; border-radius: 4px; color: #475569; }
table { width: 100%; border-collapse: collapse; margin: 8px 0 14px; font-size: 12.5px; }
th, td { border: 1px solid #cbd5e1; padding: 5px 8px; text-align: left; vertical-align: top; overflow-wrap: anywhere; }
thead th { background: #f1f5f9; font-weight: 600; }
table.kv th { width: 30%; background: #f8fafc; font-weight: 600; }
tr.group th { background: #eef2f7; font-weight: 600; }
ol.steps { margin: 8px 0 14px; padding-left: 22px; }
ol.steps li { margin-bottom: 6px; }
ul { margin: 6px 0 12px; padding-left: 20px; }
li { margin-bottom: 3px; }
.muted { color: #64748b; }
.warn { background: #fff7ed; border-left: 4px solid #f59e0b; padding: 6px 12px; margin: 8px 0 12px; border-radius: 4px; }
.warn h2 { margin-top: 8px; }
.error { background: #fef2f2; border-left: 4px solid #b91c1c; padding: 6px 12px; margin: 8px 0 12px; border-radius: 4px; }
footer { margin-top: 24px; padding-top: 9px; border-top: 1px solid #e2e8f0; color: #64748b; font-size: 11px; }
@media print {
  body { padding: 0; background: #fff; font-size: 10.5px; line-height: 1.38; }
  main { max-width: none; padding: 0; border-radius: 0; box-shadow: none; }
  h1 { font-size: 17px; }
  h2 { margin-top: 14px; font-size: 13px; }
  table { font-size: 9.6px; }
  th, td { padding: 3px 5px; }
  .notice, .warn, .error, tr { break-inside: avoid; }
  thead { display: table-header-group; }
  footer { margin-top: 14px; }
}
"""


_TEXT: dict[str, dict[str, Any]] = {
    "ru": {
        "doc_title": "MTCO — инструкция по вводу настроек в BIOS",
        "intro": (
            "Пошаговая инструкция для ручного ввода параметров сохранённого профиля в UEFI/BIOS. "
            "Документ самодостаточен: его можно открыть в браузере и распечатать."
        ),
        "auto_apply": (
            "MTCO не пишет BIOS/SPD и не применяет ничего автоматически. "
            "Все настройки ниже вводятся вручную; вы делаете это на свой риск."
        ),
        "profile_section": "Профиль и параметры плана",
        "hardware_section": "Оборудование",
        "steps_section": "Порядок действий",
        "timings_section": "Тайминги для ручного ввода",
        "voltages_section": "Напряжения",
        "live_section": "Сверка с Live-таймингами",
        "live_summary_prefix": "Live-данные",
        "warnings_section": "Предупреждения плана",
        "validation_section": "Замечания проверки плана",
        "estimate_section": "Почему значения являются оценкой",
        "notes_section": "Примечания",
        "profile_notes": "Примечания к профилю",
        "plan_notes": "Примечания плана",
        "no_hardware": "данные оборудования не переданы",
        "no_plan": (
            "План таймингов отсутствует или пуст: в профиле нет таймингов для ручного ввода в BIOS. "
            "Сначала рассчитайте план и сохраните профиль в MTCO, затем сформируйте эту инструкцию."
        ),
        "no_warnings": "План не содержит предупреждений.",
        "no_voltages": "План не задаёт напряжения — не меняйте их вручную, оставьте AUTO/по умолчанию.",
        "live_disclaimer": (
            "Live-значения приведены только для сверки. Если чтение недоступно или возвращает пустые значения, "
            "ориентируйтесь на частоту и тайминги, показанные BIOS или утилитой мониторинга."
        ),
        "no_live_timings": (
            "Live-тайминги не переданы. После загрузки сверьте частоту и тайминги с планом через HWiNFO или CPU-Z."
        ),
        "matches": "совпадает",
        "differs": "отличается",
        "no_value": "—",
        "volt_unit": "В",
        "primary_fallback": "значения из таблицы ниже",
        "advice_fallback": "Проверка стабильности обязательна.",
        "footer": "MTCO · инструкция по ручному вводу настроек BIOS · без внешних ресурсов",
        "labels": {
            "name": "Имя профиля",
            "date": "Дата профиля",
            "updated": "Обновлён",
            "tier": "Уровень (tier)",
            "frequency": "Частота",
            "memory_type": "Тип памяти",
            "ic": "DRAM IC",
            "platform": "Платформа",
            "risk": "Риск",
            "voltages": "Напряжения",
            "stability": "Проверка стабильности",
            "stability_required": "обязательна",
            "stability_recommended": "не обязательна, но рекомендуется",
            "cpu": "Процессор (CPU)",
            "board": "Материнская плата",
            "bios": "BIOS",
        },
        "table_parameter": "Параметр",
        "table_value": "Значение",
        "table_voltage": "Напряжение",
        "table_voltage_value": "Значение (В)",
        "table_live_now": "Live (сейчас)",
        "table_plan_target": "Цель плана",
        "table_check": "Сверка",
        "groups": {
            "Primary": "Первичные",
            "Secondary": "Вторичные",
            "Tertiary": "Третичные",
            "Extra": "Дополнительные",
        },
        "estimate_bullets": [
            (
                "Тайминги рассчитаны по выбранной базе DRAM IC/JEDEC, типу памяти, платформе, топологии, "
                "числу модулей и рангов, а также цели оптимизации. Это оценка, а не измерение конкретного "
                "экземпляра памяти."
            ),
            (
                "Реальная стабильность зависит от экземпляра DRAM-чипов, платы, версии BIOS и его настроек, "
                "охлаждения и напряжений. Исходные данные могли быть определены неточно."
            ),
            (
                "Оценки CAS latency и пропускной способности являются теоретическими: они не заменяют "
                "стресс-тест и не являются результатом бенчмарка."
            ),
            (
                "Значения приведены для ручного ввода. Если BIOS показывает другие единицы или названия "
                "параметров, сопоставляйте их по смыслу и не угадывайте."
            ),
        ],
        "steps": [
            (
                "Сделайте резервную копию важных данных и сохраните/сфотографируйте текущие настройки BIOS: "
                "режим XMP/EXPO, частоту, тайминги и напряжения."
            ),
            (
                "Сохраните текущий профиль BIOS во встроенный слот (Save Profile / OC Profile) или "
                "экспортируйте его, если плата это поддерживает. Он понадобится для отката."
            ),
            (
                "Войдите в BIOS (обычно Del или F2 при загрузке). Отключите XMP/EXPO или не включайте его и "
                "не полагайтесь на авторазгон: вручную задайте частоту памяти {freq} и первичные тайминги "
                "tCL/tRCD/tRP/tRAS, затем остальные тайминги из таблицы ниже. Для первичных таймингов план "
                "задаёт: {primary}. Если BIOS не позволяет ввести значение или нужного поля нет — остановитесь "
                "и не угадывайте."
            ),
            "",
            (
                "Сохраните настройки (Save &amp; Exit / F10) и перезагрузитесь. После загрузки сверьте фактические "
                "частоту и тайминги с планом (через Live-чтение MTCO, если оно доступно, или HWiNFO/CPU-Z) и "
                "запустите стресс-тест. Рекомендация плана: {advice}"
            ),
            (
                "При ошибках, отказе загрузки, синих экранах или нестабильности верните сохранённый профиль "
                "BIOS. Если это невозможно — выполните Clear CMOS (перемычкой/кнопкой на плате) и загрузите "
                "BIOS с исходными настройками."
            ),
            (
                "Не пропускайте проверку стабильности и не оставляйте профиль в постоянной работе до успешного "
                "завершения теста. При ошибках вернитесь к сохранённому профилю или более безопасным настройкам."
            ),
        ],
        "step4_with_voltages": (
            "Напряжения: меняйте только то, что явно задано в плане ({voltages}), и только если BIOS "
            "предоставляет соответствующее поле и допускает такое значение. Если поля нет, значение не "
            "поддерживается или BIOS ограничивает диапазон — остановитесь и не подбирайте напряжение наугад."
        ),
        "step4_no_voltages": (
            "План не задаёт напряжения — не меняйте их вручную (оставьте AUTO/по умолчанию). Если для "
            "выбранной частоты BIOS требует изменить напряжение, а поля или допустимого значения нет — "
            "остановитесь и не подбирайте напряжение наугад."
        ),
    },
    "en": {
        "doc_title": "MTCO — BIOS settings entry guide",
        "intro": (
            "Step-by-step instructions for manually entering the saved profile settings in UEFI/BIOS. "
            "The document is self-contained: open it in a browser and print it."
        ),
        "auto_apply": (
            "MTCO does not write to BIOS/SPD and does not apply anything automatically. "
            "All settings below are entered manually; you do so at your own risk."
        ),
        "profile_section": "Profile and plan parameters",
        "hardware_section": "Hardware",
        "steps_section": "Procedure",
        "timings_section": "Timings to enter manually",
        "voltages_section": "Voltages",
        "live_section": "Live timing check",
        "live_summary_prefix": "Live data",
        "warnings_section": "Plan warnings",
        "validation_section": "Plan validation issues",
        "estimate_section": "Why the values are estimates",
        "notes_section": "Notes",
        "profile_notes": "Profile notes",
        "plan_notes": "Plan notes",
        "no_hardware": "hardware data was not provided",
        "no_plan": (
            "The timing plan is missing or empty: this profile has no timings to enter in the BIOS. "
            "Calculate a plan and save the profile in MTCO first, then generate this guide again."
        ),
        "no_warnings": "The plan contains no warnings.",
        "no_voltages": "The plan does not specify any voltages — do not change them manually; leave Auto/default.",
        "live_disclaimer": (
            "Live values are shown for comparison only. If the reading is unavailable or returns empty values, "
            "rely on the frequency and timings shown by the BIOS or a monitoring utility."
        ),
        "no_live_timings": (
            "Live timings were not provided. After boot, verify the frequency and timings against the plan "
            "with HWiNFO or CPU-Z."
        ),
        "matches": "matches",
        "differs": "differs",
        "no_value": "—",
        "volt_unit": "V",
        "primary_fallback": "the values in the table below",
        "advice_fallback": "Stability validation is required.",
        "footer": "MTCO · manual BIOS settings entry guide · no external resources",
        "labels": {
            "name": "Profile name",
            "date": "Profile date",
            "updated": "Updated",
            "tier": "Tier level",
            "frequency": "Frequency",
            "memory_type": "Memory type",
            "ic": "DRAM IC",
            "platform": "Platform",
            "risk": "Risk",
            "voltages": "Voltages",
            "stability": "Stability validation",
            "stability_required": "required",
            "stability_recommended": "not required, but recommended",
            "cpu": "Processor (CPU)",
            "board": "Motherboard",
            "bios": "BIOS",
        },
        "table_parameter": "Parameter",
        "table_value": "Value",
        "table_voltage": "Voltage",
        "table_voltage_value": "Value (V)",
        "table_live_now": "Live (current)",
        "table_plan_target": "Plan target",
        "table_check": "Check",
        "groups": {
            "Primary": "Primary",
            "Secondary": "Secondary",
            "Tertiary": "Tertiary",
            "Extra": "Additional",
        },
        "estimate_bullets": [
            (
                "The timings are calculated from the selected DRAM IC/JEDEC baseline, memory type, platform, "
                "topology, DIMM/rank count and optimisation goal. They are an estimate, not a measurement of "
                "your particular modules."
            ),
            (
                "Actual stability depends on the specific DRAM ICs, motherboard, BIOS version and settings, "
                "cooling and voltages. The source data may have been identified inaccurately."
            ),
            (
                "CAS latency and bandwidth figures are theoretical estimates: they do not replace a stress test "
                "and are not benchmark results."
            ),
            (
                "The values are intended for manual entry. If your BIOS uses different units or parameter names, "
                "map them by meaning and do not guess."
            ),
        ],
        "steps": [
            (
                "Back up important data and save/photograph the current BIOS settings: XMP/EXPO mode, frequency, "
                "timings and voltages."
            ),
            (
                "Save the current BIOS profile to a built-in slot (Save Profile / OC Profile), or export it if "
                "the board supports that. You will need it to roll back."
            ),
            (
                "Enter the BIOS (usually Del or F2 at boot). Disable XMP/EXPO or leave it off, and do not rely "
                "on auto-overclocking: manually set the memory frequency to {freq} and the primary timings "
                "tCL/tRCD/tRP/tRAS, then the remaining timings from the table below. The plan specifies these "
                "primary timings: {primary}. If the BIOS does not accept a value or the field is missing, stop "
                "and do not guess."
            ),
            "",
            (
                "Save the settings (Save &amp; Exit / F10) and reboot. After boot, verify the actual frequency and "
                "timings against the plan (using the MTCO Live reading when available, or HWiNFO/CPU-Z) and run "
                "a stress test. Plan recommendation: {advice}"
            ),
            (
                "On errors, boot failure, blue screens or instability, restore the saved BIOS profile. If that "
                "is not possible, perform a Clear CMOS (jumper/button on the board) and boot with the original "
                "BIOS settings."
            ),
            (
                "Do not skip the stability check and do not leave the profile in daily use until the test has "
                "completed successfully. On errors, return to the saved profile or safer settings."
            ),
        ],
        "step4_with_voltages": (
            "Voltages: change only what the plan explicitly specifies ({voltages}), and only if the BIOS "
            "exposes the corresponding field and accepts that value. If the field is missing, the value is "
            "unsupported, or the BIOS limits the range, stop and do not guess a voltage."
        ),
        "step4_no_voltages": (
            "The plan does not specify any voltages — do not change them manually (leave Auto/default). If the "
            "BIOS requires a voltage change to run the chosen frequency and the field or a valid value is "
            "unavailable, stop and do not guess a voltage."
        ),
    },
}


# --------------------------------------------------------------------------- helpers


def _lang_of(language: Any) -> str:
    return "en" if str(language or "").strip().lower().startswith("en") else "ru"


def _as_dict(value: Any) -> dict[str, Any]:
    """Best-effort conversion of a dataclass / model / mapping to a plain dict."""
    if value is None:
        return {}
    if isinstance(value, Mapping):
        return dict(value)
    to_dict = getattr(value, "to_dict", None)
    if callable(to_dict):
        try:
            result = to_dict()
        except Exception:
            return {}
        return dict(result) if isinstance(result, Mapping) else {}
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        try:
            return {field.name: getattr(value, field.name) for field in dataclasses.fields(value)}
        except Exception:
            return {}
    return {}


def _fmt(value: Any, empty: str = "—") -> str:
    if value is None or value == "":
        return empty
    if isinstance(value, float):
        return f"{value:g}"
    if isinstance(value, (list, tuple)):
        return ", ".join(_fmt(item, "") for item in value) or empty
    if isinstance(value, Mapping):
        return "; ".join(f"{key}={_fmt(item, '')}" for key, item in value.items()) or empty
    return str(value)


def _h(value: Any, empty: str = "—") -> str:
    return html.escape(_fmt(value, empty), quote=True)


def _list_items(value: Any) -> list[str]:
    """Normalise a warnings/notes-like field to a list of non-empty strings."""
    if value is None:
        return []
    if isinstance(value, str):
        raw_items: list[Any] = [value]
    elif isinstance(value, Mapping):
        raw_items = [value]
    elif isinstance(value, (list, tuple, set)):
        raw_items = list(value)
    else:
        raw_items = [value]
    result: list[str] = []
    for item in raw_items:
        text = _fmt(item, "").strip()
        if text:
            result.append(text)
    return result


def _voltage_text(value: Any, unit: str) -> str:
    volts = _as_dict(value)
    if not volts:
        return ""
    return ", ".join(f"{_fmt(name)}={_fmt(amount)} {unit}" for name, amount in volts.items())


def _timing_label(spec: Any, lang: str) -> str:
    return str(spec.label_ru if lang == "ru" else spec.label_en)


def _timing_entries(timings: Mapping[str, Any], lang: str) -> list[tuple[str, str, Any, str]]:
    """Return (key, label, value, group) with canonical timing groups first."""
    entries: list[tuple[str, str, Any, str]] = []
    seen: set[str] = set()
    for group in GROUP_ORDER:
        for spec in TIMING_BY_KEY.values():
            if spec.group is group and spec.key in timings and spec.key not in seen:
                entries.append((spec.key, _timing_label(spec, lang), timings.get(spec.key), group.value))
                seen.add(spec.key)
    for key, value in timings.items():
        if key not in seen:
            text_key = str(key)
            entries.append((text_key, text_key, value, "Extra"))
    return entries


def _split_record(record: Any) -> tuple[dict[str, Any], dict[str, Any]]:
    rec = _as_dict(record)
    plan = _as_dict(rec.get("plan"))
    # Tolerate a bare TimingPlan dict as a convenience; the documented input is
    # a ProfileRecord or a dict with a nested ``plan``.
    if not plan and "plan" not in rec and ("timings" in rec or "frequency_mts" in rec):
        plan = rec
    return rec, plan


def _identity(rec: dict[str, Any], plan: dict[str, Any]) -> tuple[str, str, str]:
    name = _fmt(rec.get("name"), "") or _fmt(plan.get("name"), "")
    created = _fmt(rec.get("created_at"), "")
    updated = _fmt(rec.get("updated_at"), "")
    explicit = _fmt(rec.get("date"), "")
    date_text = explicit or created or updated or _fmt(plan.get("computed_at"), "")
    show_updated = updated if (updated and updated != date_text and updated != created) else ""
    return name, date_text, show_updated


def _comparison(current: Any, target: Any, t: dict[str, Any]) -> str:
    current_text = _fmt(current, "")
    target_text = _fmt(target, "")
    if not current_text or not target_text:
        return t["no_value"]
    return t["matches"] if current_text == target_text else t["differs"]


# --------------------------------------------------------------------------- sections


def _profile_table_html(rec: dict[str, Any], plan: dict[str, Any], t: dict[str, Any]) -> str:
    name, date_text, updated = _identity(rec, plan)
    freq = _fmt(plan.get("frequency_mts"), "")
    ic_label = _fmt(plan.get("ic_label"), "")
    ic_id = _fmt(plan.get("ic_id"), "")
    ic_text = ic_label
    if ic_id and ic_id != ic_label:
        ic_text = f"{ic_label} ({ic_id})" if ic_label else ic_id
    platform = (
        _fmt(plan.get("platform_label"), "")
        or _fmt(plan.get("platform_profile"), "")
        or _fmt(plan.get("platform"), "")
    )
    risk = _fmt(plan.get("risk"), "")
    score = plan.get("risk_score")
    risk_text = f"{risk or t['no_value']} ({_fmt(score)})" if score not in (None, "") else (risk or t["no_value"])
    stability = (
        t["labels"]["stability_required"]
        if plan.get("stability_required", True)
        else t["labels"]["stability_recommended"]
    )
    rows: list[tuple[str, Any]] = [
        (t["labels"]["name"], name or t["no_value"]),
        (t["labels"]["date"], date_text or t["no_value"]),
    ]
    if updated:
        rows.append((t["labels"]["updated"], updated))
    rows.extend(
        [
            (t["labels"]["tier"], _fmt(plan.get("tier"))),
            (t["labels"]["frequency"], f"{freq} MT/s" if freq else t["no_value"]),
            (t["labels"]["memory_type"], _fmt(plan.get("memory_type"))),
            (t["labels"]["ic"], ic_text or t["no_value"]),
            (t["labels"]["platform"], platform or t["no_value"]),
            (t["labels"]["risk"], risk_text),
            (t["labels"]["voltages"], _voltage_text(plan.get("voltages"), t["volt_unit"]) or t["no_value"]),
            (t["labels"]["stability"], stability),
        ]
    )
    body = "".join(f"<tr><th>{_h(label)}</th><td>{_h(value)}</td></tr>" for label, value in rows)
    return f"<h2>{_h(t['profile_section'])}</h2><table class='kv'><tbody>{body}</tbody></table>"


def _hardware_section_html(hw: dict[str, Any], t: dict[str, Any]) -> str:
    title = f"<h2>{_h(t['hardware_section'])}</h2>"
    if not hw:
        return title + f"<p class='missing'>{_h(t['no_hardware'])}</p>"
    cpu = _as_dict(hw.get("cpu"))
    motherboard = _as_dict(hw.get("motherboard"))
    cpu_parts = [part for part in (_fmt(cpu.get("vendor"), ""), _fmt(cpu.get("name"), "")) if part]
    board_parts = [part for part in (_fmt(motherboard.get("vendor"), ""), _fmt(motherboard.get("model"), "")) if part]
    bios_version = _fmt(motherboard.get("bios_version"), "")
    bios_date = _fmt(motherboard.get("bios_date"), "")
    if bios_version and bios_date:
        bios_text = f"{bios_version} ({bios_date})"
    else:
        bios_text = bios_version or bios_date
    rows = [
        (t["labels"]["cpu"], " ".join(cpu_parts) or t["no_value"]),
        (t["labels"]["board"], " ".join(board_parts) or t["no_value"]),
        (t["labels"]["bios"], bios_text or t["no_value"]),
    ]
    body = "".join(f"<tr><th>{_h(label)}</th><td>{_h(value)}</td></tr>" for label, value in rows)
    return title + f"<table class='kv'><tbody>{body}</tbody></table>"


def _steps_html(plan: dict[str, Any], timings: Mapping[str, Any], t: dict[str, Any]) -> str:
    freq = _fmt(plan.get("frequency_mts"), "")
    freq_text = f"{freq} MT/s" if freq else t["no_value"]
    primary_parts: list[str] = []
    for key in PRIMARY_KEYS:
        if key in timings:
            value = _fmt(timings.get(key), "")
            primary_parts.append(f"{key}={value}" if value else key)
    primary = ", ".join(primary_parts) or t["primary_fallback"]
    voltages = _voltage_text(plan.get("voltages"), t["volt_unit"])
    advice = _fmt(plan.get("stability_advice"), "") or t["advice_fallback"]

    steps = list(t["steps"])
    steps[2] = steps[2].format(freq=_h(freq_text), primary=_h(primary))
    steps[3] = (
        t["step4_with_voltages"].format(voltages=_h(voltages)) if voltages else t["step4_no_voltages"]
    )
    steps[4] = steps[4].format(advice=_h(advice))
    items = "".join(f"<li>{step}</li>" for step in steps)
    return f"<h2>{_h(t['steps_section'])}</h2><ol class='steps'>{items}</ol>"


def _timings_table_html(entries: list[tuple[str, str, Any, str]], t: dict[str, Any]) -> str:
    body: list[str] = []
    current_group = ""
    for _key, label, value, group in entries:
        if group != current_group:
            current_group = group
            group_label = t["groups"].get(group, group)
            body.append(f"<tr class='group'><th colspan='2'>{_h(group_label)}</th></tr>")
        body.append(f"<tr><td>{_h(label)}</td><td>{_h(value, t['no_value'])}</td></tr>")
    table = (
        f"<table class='timings'><thead><tr><th>{_h(t['table_parameter'])}</th>"
        f"<th>{_h(t['table_value'])}</th></tr></thead><tbody>{''.join(body)}</tbody></table>"
    )
    return f"<h2>{_h(t['timings_section'])}</h2>{table}"


def _voltages_table_html(plan: dict[str, Any], t: dict[str, Any]) -> str:
    voltages = _as_dict(plan.get("voltages"))
    if not voltages:
        content = f"<p class='muted'>{_h(t['no_voltages'])}</p>"
    else:
        rows = "".join(
            f"<tr><td>{_h(name)}</td><td>{_h(amount, t['no_value'])}</td></tr>" for name, amount in voltages.items()
        )
        content = (
            f"<table class='voltages'><thead><tr><th>{_h(t['table_voltage'])}</th>"
            f"<th>{_h(t['table_voltage_value'])}</th></tr></thead><tbody>{rows}</tbody></table>"
        )
    return f"<h2>{_h(t['voltages_section'])}</h2>{content}"


def _live_html(
    live_data: dict[str, Any],
    entries: list[tuple[str, str, Any, str]],
    t: dict[str, Any],
    lang: str,
) -> str:
    if not live_data:
        return ""
    clock = _as_dict(live_data.get("clock"))
    summary_parts: list[str] = []
    if _fmt(clock.get("effective_mts"), ""):
        summary_parts.append(f"{_fmt(clock.get('effective_mts'))} MT/s")
    if _fmt(clock.get("memory_type"), ""):
        summary_parts.append(_fmt(clock.get("memory_type")))
    if _fmt(clock.get("voltage_v"), ""):
        summary_parts.append(f"{_fmt(clock.get('voltage_v'))} {t['volt_unit']}")
    if _fmt(clock.get("gear"), ""):
        summary_parts.append(_fmt(clock.get("gear")))
    summary = ""
    if summary_parts:
        summary = f"<p class='muted'>{_h(t['live_summary_prefix'])}: {_h(' · '.join(summary_parts))}</p>"

    raw = live_data.get("timings") or live_data.get("readings") or []
    live_items: dict[str, dict[str, Any]] = {}
    live_order: list[str] = []
    if isinstance(raw, (list, tuple)):
        for item in raw:
            data = _as_dict(item)
            key = _fmt(data.get("key"), "")
            if not key or key in live_items:
                continue
            live_items[key] = data
            live_order.append(key)

    rows: list[tuple[str, Any, Any, str]] = []
    seen: set[str] = set()
    if live_items:
        for key, label, target, _group in entries:
            seen.add(key)
            current = live_items.get(key, {}).get("value")
            rows.append((label, current, target, _comparison(current, target, t)))
        for key in live_order:
            if key in seen:
                continue
            data = live_items[key]
            spec = TIMING_BY_KEY.get(key)
            label = _timing_label(spec, lang) if spec is not None else (_fmt(data.get("label"), "") or key)
            rows.append((label, data.get("value"), None, t["no_value"]))

    if rows:
        body = "".join(
            f"<tr><td>{_h(label)}</td><td>{_h(current, t['no_value'])}</td>"
            f"<td>{_h(target, t['no_value'])}</td><td>{_h(check)}</td></tr>"
            for label, current, target, check in rows
        )
        content = (
            "<table class='live'><thead><tr>"
            f"<th>{_h(t['table_parameter'])}</th><th>{_h(t['table_live_now'])}</th>"
            f"<th>{_h(t['table_plan_target'])}</th><th>{_h(t['table_check'])}</th>"
            f"</tr></thead><tbody>{body}</tbody></table>"
            f"<p class='muted'>{_h(t['live_disclaimer'])}</p>"
        )
    else:
        content = f"<p class='muted'>{_h(t['no_live_timings'])}</p>"
    return f"<h2>{_h(t['live_section'])}</h2>{summary}{content}"


def _warnings_html(plan: dict[str, Any], t: dict[str, Any]) -> str:
    warnings = _list_items(plan.get("warnings"))
    if warnings:
        content = "<ul>" + "".join(f"<li>{_h(item)}</li>" for item in warnings) + "</ul>"
    else:
        content = f"<p class='muted'>{_h(t['no_warnings'])}</p>"
    validation = _list_items(plan.get("validation"))
    if validation:
        content += (
            f"<div class='error'><h3>{_h(t['validation_section'])}</h3><ul>"
            + "".join(f"<li>{_h(item)}</li>" for item in validation)
            + "</ul></div>"
        )
    return f"<section class='warn'><h2>{_h(t['warnings_section'])}</h2>{content}</section>"


def _estimates_html(t: dict[str, Any]) -> str:
    items = "".join(f"<li>{_h(item)}</li>" for item in t["estimate_bullets"])
    return f"<h2>{_h(t['estimate_section'])}</h2><ul>{items}</ul>"


def _notes_html(rec: dict[str, Any], plan: dict[str, Any], t: dict[str, Any]) -> str:
    profile_notes = _list_items(rec.get("notes"))
    plan_notes = _list_items(plan.get("notes"))
    if not profile_notes and not plan_notes:
        return ""
    blocks: list[str] = []
    if profile_notes:
        blocks.append(
            f"<h3>{_h(t['profile_notes'])}</h3><ul>"
            + "".join(f"<li>{_h(item)}</li>" for item in profile_notes)
            + "</ul>"
        )
    if plan_notes:
        blocks.append(
            f"<h3>{_h(t['plan_notes'])}</h3><ul>"
            + "".join(f"<li>{_h(item)}</li>" for item in plan_notes)
            + "</ul>"
        )
    return f"<h2>{_h(t['notes_section'])}</h2>{''.join(blocks)}"


def _footer_html(t: dict[str, Any]) -> str:
    return f"<footer>{_h(t['footer'])}</footer>"


def _page(lang: str, title: str, body: str) -> str:
    return (
        "<!DOCTYPE html>"
        f"<html lang='{lang}'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width, initial-scale=1'>"
        f"<title>{_h(title)}</title><style>{_CSS}</style></head>"
        f"<body><main>{body}</main></body></html>"
    )


def _no_plan_page(rec: dict[str, Any], hw: dict[str, Any], t: dict[str, Any], lang: str) -> str:
    title = t["doc_title"]
    plan = _as_dict(rec.get("plan"))
    name, date_text, updated = _identity(rec, plan)
    rows: list[tuple[str, Any]] = [
        (t["labels"]["name"], name or t["no_value"]),
        (t["labels"]["date"], date_text or t["no_value"]),
    ]
    if updated:
        rows.append((t["labels"]["updated"], updated))
    profile_body = "".join(f"<tr><th>{_h(label)}</th><td>{_h(value)}</td></tr>" for label, value in rows)
    body = [
        f"<h1>{_h(title)}</h1>",
        f"<p class='intro'>{_h(t['intro'])}</p>",
        f"<div class='notice'>{_h(t['no_plan'])}</div>",
        f"<h2>{_h(t['profile_section'])}</h2><table class='kv'><tbody>{profile_body}</tbody></table>",
        _hardware_section_html(hw, t),
        f"<div class='notice'>{_h(t['auto_apply'])}</div>",
        _footer_html(t),
    ]
    return _page(lang, title, "".join(body))


# --------------------------------------------------------------------------- public API


def build_bios_guide_html(
    record: ProfileRecord | dict[str, Any] | None,
    hardware: HardwareSnapshot | dict[str, Any] | None = None,
    live: LiveMemorySnapshot | dict[str, Any] | None = None,
    language: str = "ru",
) -> str:
    """Return a self-contained printable BIOS entry guide as HTML.

    Parameters
    ----------
    record:
        A :class:`ProfileRecord` or a dict with ``plan`` / ``hardware`` / ``name``
        (and optional ``notes`` and date fields).  A missing/empty plan yields a
        valid HTML page explaining that there is no plan instead of raising.
    hardware:
        Optional :class:`HardwareSnapshot` or dict.  When omitted or empty, the
        record's own hardware dict is used.  With neither, the guide states that
        no hardware data was provided.
    live:
        Optional :class:`LiveMemorySnapshot` or dict.  When given, current Live
        readings are rendered next to the plan targets for verification.
    language:
        ``"ru"`` (default) or ``"en"`` (any value starting with ``en``).

    All dynamic values are HTML-escaped.  The document contains inline CSS
    only and no scripts or external resources.
    """
    lang = _lang_of(language)
    t = _TEXT[lang]
    rec, plan = _split_record(record)

    hw = _as_dict(hardware)
    if not hw:
        hw = _as_dict(rec.get("hardware"))
    live_data = _as_dict(live)

    timings = plan.get("timings")
    if not isinstance(timings, Mapping) or not timings:
        return _no_plan_page(rec, hw, t, lang)
    timings = dict(timings)
    entries = _timing_entries(timings, lang)

    title = t["doc_title"]
    sections = [
        f"<h1>{_h(title)}</h1>",
        f"<p class='intro'>{_h(t['intro'])}</p>",
        f"<div class='notice'>{_h(t['auto_apply'])}</div>",
        _profile_table_html(rec, plan, t),
        _hardware_section_html(hw, t),
        _steps_html(plan, timings, t),
        _timings_table_html(entries, t),
        _voltages_table_html(plan, t),
        _live_html(live_data, entries, t, lang),
        _warnings_html(plan, t),
        _estimates_html(t),
        _notes_html(rec, plan, t),
        _footer_html(t),
    ]
    return _page(lang, title, "".join(sections))

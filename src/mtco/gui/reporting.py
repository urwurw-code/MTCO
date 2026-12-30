"""Build printable/PDF reports from the current calculator or optimizer result."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Iterable

from mtco.report_generator import ReportData, build_report_html


def _as_dict(value: Any) -> dict[str, Any]:
    if value is None:
        return {}
    if hasattr(value, "to_dict"):
        return value.to_dict()
    return dict(value)


def _as_dicts(values: Iterable[Any]) -> list[dict[str, Any]]:
    return [_as_dict(value) for value in values or []]


def _overrides_summary(overrides: dict[str, Any] | None) -> str:
    parts: list[str] = []
    for tier, edits in (overrides or {}).items():
        if isinstance(edits, dict) and edits:
            parts.append(f"{tier}: " + ", ".join(f"{key}={value}" for key, value in edits.items()))
    return "; ".join(parts)


def report_filename(prefix: str, extension: str) -> str:
    stamp = datetime.now().strftime("%Y%m%d_%H%M")
    return f"{prefix}_{stamp}.{extension.lstrip('.')}"


def build_calculation_report(
    *,
    language: str,
    mode: str,
    hardware: Any = None,
    live: Any = None,
    request: Any = None,
    plans: Iterable[Any] = (),
    baseline: Any = None,
    spd: Iterable[Any] = (),
    allow_extreme_above_target: bool | None = None,
    manual_overrides: dict[str, Any] | None = None,
    notes: list[str] | None = None,
    title: str = "",
) -> ReportData:
    """Create a focused report for the current calculation.

    Hardware and Live parameters provide context; SPD raw data is deliberately
    omitted here (the Profiles report and the SPD page own that content).
    """
    lang = "en" if str(language).lower().startswith("en") else "ru"
    plan_dicts = _as_dicts(plans)
    first = plan_dicts[0] if plan_dicts else {}
    req = _as_dict(request) if request is not None else {}
    hardware_dict = _as_dict(hardware)
    live_dict = _as_dict(live)

    inputs: dict[str, Any] = {"mode": mode}
    memory_type = req.get("memory_type") or first.get("memory_type")
    if memory_type:
        inputs["memory_type"] = memory_type
    target = req.get("frequency_mts") or first.get("frequency_mts")
    if target:
        inputs["target_frequency_mts"] = target
    if req:
        # Prefer the engine's human-readable IC label over the internal id.
        inputs["selected_ic"] = (first.get("ic_label") if req.get("ic_id") else "__generic__") or req.get("ic_id") or "__generic__"
        inputs["platform"] = first.get("platform_label") or req.get("platform_profile_id") or "__auto__"
        inputs["dimm_count"] = req.get("dimm_count")
        inputs["ranks_per_dimm"] = req.get("ranks_per_dimm")
        inputs["channels"] = req.get("channels") or first.get("channels") or "__auto__"
        inputs["goal"] = req.get("goal")
        inputs["gear"] = req.get("gear") or "__auto__"
        if req.get("fclk_mhz"):
            inputs["fclk_mhz"] = req.get("fclk_mhz")
    else:
        inputs["platform"] = first.get("platform_label") or "__auto__"
        inputs["dimm_count"] = first.get("dimm_count")
        inputs["ranks_per_dimm"] = first.get("ranks_per_dimm")
        inputs["channels"] = first.get("channels") or "__auto__"
        inputs["goal"] = first.get("goal")
    if allow_extreme_above_target is not None:
        inputs["allow_extreme_above_target"] = bool(allow_extreme_above_target)
    override_text = _overrides_summary(manual_overrides)
    if override_text:
        inputs["manual_overrides"] = override_text

    if not title:
        if mode == "optimizer":
            title = "Оптимизация памяти MTCO" if lang == "ru" else "MTCO memory optimization"
        else:
            title = "Расчёт таймингов MTCO" if lang == "ru" else "MTCO timing calculation"

    if notes is None:
        notes = (
            [
                "Расчёт выполнен для указанных исходных данных. На другом экземпляре CPU, платы или модулей памяти результат может отличаться.",
                "Тайминги и напряжения предназначены для ручного ввода в BIOS; перед постоянным использованием необходима проверка стабильности.",
            ]
            if lang == "ru"
            else [
                "This calculation applies to the stated inputs. Results may differ on another CPU, board or set of memory modules.",
                "Timings and voltages are for manual entry in BIOS; stability validation is required before daily use.",
            ]
        )

    return ReportData(
        language=lang,
        title=title,
        hardware=hardware_dict,
        live=live_dict,
        spd=_as_dicts(spd),
        plans=plan_dicts,
        baseline=_as_dict(baseline) if baseline is not None else None,
        inputs=inputs,
        extra_notes=list(notes),
    )


def make_print_document(data: ReportData, parent: Any = None, mode: str = "full"):
    """Return a QTextDocument ready for QPrintPreviewDialog / QPrinter."""
    from PySide6.QtGui import QFont, QTextDocument

    document = QTextDocument(parent)
    document.setDocumentMargin(10)
    font = QFont("Segoe UI")
    font.setPointSize(9)
    document.setDefaultFont(font)
    document.setHtml(build_report_html(data, mode=mode))
    return document

"""Native Excel (.xlsx) export for MTCO reports.

The workbook mirrors the information in the HTML/PDF report but splits it into
spreadsheet-friendly sheets: Summary, Profiles, Timings, SPD and Notes.

Design notes
------------
* Every user supplied string is written with ``write_string``/``merge_range``
  (never with ``write_formula`` or ``write_url``).  XlsxWriter's automatic
  string-to-number/formula/URL conversion is disabled as well, so names, notes
  and serial numbers always stay text cells.
* Numeric values stay numeric cells so the sheets remain sortable/filterable.
* Labels are localised with the same dictionaries and helper functions as the
  HTML report, keeping both exports consistent for ``ru`` and ``en``.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import xlsxwriter

from mtco import APP_NAME, __version__
from mtco.report_generator.generator import (
    ReportData,
    _INPUT_LABELS,
    _TEXT,
    _fmt,
    _grouped_timings,
    _input_rows,
)
from mtco.timing_engine.definitions import GROUP_ORDER, TIMING_BY_KEY

__all__ = ["export_xlsx"]

_SHEET_SUMMARY = "Summary"
_SHEET_PROFILES = "Profiles"
_SHEET_TIMINGS = "Timings"
_SHEET_SPD = "SPD"
_SHEET_NOTES = "Notes"

_PLAIN_NUMBER = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)$")

# Extra labels on top of the generator's _TEXT dictionary.  Keeping the base
# dictionary means report title, disclaimer, inputs and value formatting stay
# byte-for-byte consistent with the HTML/PDF exports.
_LABELS: dict[str, dict[str, str]] = {
    "ru": {
        "variant": "Вариант",
        "tier": "Tier",
        "risk_score": "Оценка риска",
        "group": "Группа",
        "key": "Ключ",
        "timing": "Тайминг",
        "register": "Регистр",
        "timing_matrix": "Матрица таймингов (ключи × варианты)",
        "no_plans": "Профили таймингов не переданы.",
        "no_timings": "Тайминги не переданы.",
        "no_spd": "SPD-модули не переданы.",
        "no_spd_profiles": "Профили SPD не переданы.",
        "modules_smbios": "Модули памяти (SMBIOS)",
        "no_modules": "Модули не обнаружены/не переданы.",
        "generation_platform": "Поколение / платформа",
        "cores_threads": "Ядра / потоки",
        "motherboard": "Материнская плата",
        "chipset": "Чипсет",
        "bios_from": "от",
        "memory_total": "Объём памяти, ГиБ",
        "dimm_used": "Занято слотов DIMM",
        "dimm_total": "Всего слотов DIMM",
        "topology": "Топология",
        "platform_profile": "Профиль платформы",
        "manual_entry": "Ручной ввод",
        "memory_type": "Тип памяти",
        "dclk": "DCLK, МГц",
        "command_rate": "Command Rate",
        "fclk": "FCLK, МГц",
        "voltage": "Напряжение, В",
        "adapter": "Адаптер",
        "baseline_note": "Это референс для сравнения, а не измеренный текущий профиль.",
        "name": "Название",
        "slot": "Слот",
        "gib": "ГиБ",
        "configured_mts": "Текущая, MT/s",
        "rated_mts": "Паспортная, MT/s",
        "type": "Тип",
        "manufacturer": "Производитель",
        "channel": "Канал",
        "module": "Модуль",
        "module_manufacturer": "Производитель модуля",
        "dram_manufacturer": "DRAM-производитель",
        "part_number": "Part Number",
        "serial_number": "Серийный номер",
        "capacity_gb": "Объём, ГБ",
        "trfc": "tRFC (такты, JEDEC)",
        "ranks": "Ранги",
        "temperature": "Температура, °C",
        "spd_profiles": "Профили SPD (JEDEC / XMP / EXPO)",
        "profile_kind": "Тип профиля",
        "timings_clocks": "Тайминги (такты)",
    },
    "en": {
        "variant": "Variant",
        "tier": "Tier",
        "risk_score": "Risk score",
        "group": "Group",
        "key": "Key",
        "timing": "Timing",
        "register": "Register",
        "timing_matrix": "Timing matrix (keys × variants)",
        "no_plans": "No timing plans supplied.",
        "no_timings": "No timings supplied.",
        "no_spd": "No SPD modules supplied.",
        "no_spd_profiles": "No SPD profiles supplied.",
        "modules_smbios": "Memory modules (SMBIOS)",
        "no_modules": "No memory modules detected/supplied.",
        "generation_platform": "Generation / platform",
        "cores_threads": "Cores / threads",
        "motherboard": "Motherboard",
        "chipset": "Chipset",
        "bios_from": "from",
        "memory_total": "Total memory, GiB",
        "dimm_used": "DIMM slots used",
        "dimm_total": "DIMM slots total",
        "topology": "Topology",
        "platform_profile": "Platform profile",
        "manual_entry": "Manual entry",
        "memory_type": "Memory type",
        "dclk": "DCLK, MHz",
        "command_rate": "Command Rate",
        "fclk": "FCLK, MHz",
        "voltage": "Voltage, V",
        "adapter": "Adapter",
        "baseline_note": "Comparison reference only, not a measured current profile.",
        "name": "Name",
        "slot": "Slot",
        "gib": "GiB",
        "configured_mts": "Configured, MT/s",
        "rated_mts": "Rated, MT/s",
        "type": "Type",
        "manufacturer": "Manufacturer",
        "channel": "Channel",
        "module": "Module",
        "module_manufacturer": "Module manufacturer",
        "dram_manufacturer": "DRAM manufacturer",
        "part_number": "Part Number",
        "serial_number": "Serial number",
        "capacity_gb": "Capacity, GB",
        "trfc": "tRFC (JEDEC clocks)",
        "ranks": "Ranks",
        "temperature": "Temperature, °C",
        "spd_profiles": "SPD profiles (JEDEC / XMP / EXPO)",
        "profile_kind": "Profile kind",
        "timings_clocks": "Timings (clocks)",
    },
}

_GROUP_LABELS: dict[str, dict[str, str]] = {
    "ru": {
        "Primary": "Первичные",
        "Secondary": "Вторичные",
        "Tertiary": "Третичные",
        "Extra": "Дополнительные",
    },
    "en": {
        "Primary": "Primary",
        "Secondary": "Secondary",
        "Tertiary": "Tertiary",
        "Extra": "Extra",
    },
}

# Safety notice: the Russian text is taken verbatim from generator.py; the
# English version conveys the same limitations for English reports.
_SAFETY: dict[str, list[str]] = {
    "ru": [
        "MTCO не записывает SPD EEPROM и не изменяет BIOS/настройки памяти автоматически.",
        "Настройки из отчёта вводятся вручную в BIOS. После ошибок верните исходный профиль.",
        "Нестабильная память может повреждать данные; перед экспериментами сделайте резервную копию.",
        "Результаты стресс-тестов и статусы профилей хранятся в БД и не подменяются расчётными оценками.",
    ],
    "en": [
        "MTCO does not write SPD EEPROM and does not change BIOS/memory settings automatically.",
        "Settings in this report are entered manually in BIOS. After errors, restore the original profile.",
        "Unstable memory can corrupt data; make a backup before experimenting.",
        "Stress-test results and profile statuses are stored in the database and are not replaced by calculated estimates.",
    ],
}


def _language(language: Any) -> str:
    """Return the report language exactly like the HTML generator does."""
    return "en" if str(language).lower().startswith("en") else "ru"


def _labels(language: str) -> dict[str, str]:
    merged: dict[str, str] = dict(_TEXT[language])
    merged.update(_LABELS[language])
    return merged


def _yes_no(value: Any, language: str) -> str:
    if language == "en":
        return "yes" if value else "no"
    return "да" if value else "нет"


def _as_number(value: Any) -> int | float | None:
    """Convert plain numeric values/strings to numbers, never booleans."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, str):
        text = value.strip()
        if not _PLAIN_NUMBER.match(text):
            return None
        if "." in text:
            return float(text)
        return int(text)
    return None


def _visible_len(text: Any) -> int:
    """Approximate spreadsheet column width of a value (widest line)."""
    widest = 0
    for line in ("" if text is None else str(text)).splitlines() or [""]:
        widest = max(widest, sum(2 if ord(char) > 0x2E7F else 1 for char in line))
    return widest


def _as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return list(value)
    return [value]


def _as_mapping(value: Any) -> dict[str, Any]:
    """Return a dict for plain mappings and for objects exposing to_dict()."""
    if isinstance(value, Mapping):
        return dict(value)
    to_dict = getattr(value, "to_dict", None)
    if callable(to_dict):
        try:
            converted = to_dict()
        except Exception:
            return {}
        if isinstance(converted, Mapping):
            return dict(converted)
        return {}
    try:
        return dict(value)
    except (TypeError, ValueError):
        return {}


def _parts(*values: Any, sep: str = " ", empty: str = "—") -> str:
    parts = [_fmt(value, "") for value in values]
    text = sep.join(part for part in parts if part)
    return text or empty


def _pairs_text(value: Any, empty: str = "—") -> str:
    pairs = _as_mapping(value)
    if not pairs:
        return empty
    return ", ".join(f"{key}={_fmt(item, empty)}" for key, item in pairs.items())


def _primary_timings(timings: Mapping[str, Any]) -> str:
    """Same tCL-tRCD-tRP-tRAS formatting as the HTML/PDF reports."""
    return "-".join(_fmt(timings.get(key)) for key in ("tCL", "tRCD", "tRP", "tRAS"))


def _variant_label(plan: Mapping[str, Any], index: int, labels: Mapping[str, str]) -> str:
    name = plan.get("name")
    tier = plan.get("tier")
    if name not in (None, ""):
        return str(name)
    if tier not in (None, ""):
        return str(tier)
    return f"{labels['variant']} {index}"


def _ordered_timing_keys(plans: list[dict[str, Any]]) -> list[str]:
    """Union of timing keys in canonical Primary/Secondary/Tertiary order."""
    all_keys: set[str] = set()
    first_seen: list[str] = []
    for plan in plans:
        for _group, entries in _grouped_timings(plan):
            for key, _value in entries:
                if key not in all_keys:
                    all_keys.add(key)
                    first_seen.append(key)
    ordered: list[str] = []
    for group in GROUP_ORDER:
        for spec in TIMING_BY_KEY.values():
            if spec.group is group and spec.key in all_keys and spec.key not in ordered:
                ordered.append(spec.key)
    known = set(ordered)
    ordered.extend(key for key in first_seen if key not in known)
    return ordered


def _module_label(module: Mapping[str, Any], index: int) -> str:
    address = module.get("smbus_address")
    address_text = ""
    if address not in (None, "", 0):
        try:
            address_text = f"0x{int(address):02X}"
        except (TypeError, ValueError):
            address_text = str(address)
    manufacturer = _fmt(module.get("module_manufacturer"), "")
    part = _fmt(module.get("part_number"), "")
    label = " ".join(part for part in (address_text, manufacturer, part) if part).strip()
    return label or f"SPD #{index}"


def _module_trfc(profiles: list[dict[str, Any]]) -> Any:
    """tRFC (clocks) of the base JEDEC profile, falling back to other profiles."""
    ordered = sorted(
        profiles,
        key=lambda profile: 0 if str(profile.get("kind") or "").upper() == "JEDEC" else 1,
    )
    for profile in ordered:
        timings = _as_mapping(profile.get("timings"))
        if "tRFC" in timings:
            return timings["tRFC"]
    return None


def _make_formats(workbook: xlsxwriter.Workbook) -> dict[str, Any]:
    base = {"font_name": "Calibri", "font_size": 10, "valign": "top"}

    def fmt(**options: Any) -> Any:
        return workbook.add_format({**base, **options})

    return {
        "title": fmt(bold=True, font_size=16, font_color="#1F3864", valign="vcenter"),
        "section": fmt(
            bold=True, font_size=11, font_color="#1F3864", bg_color="#E8EEF7",
            bottom=1, bottom_color="#8EA9DB", valign="vcenter",
        ),
        "caption": fmt(bold=True, font_color="#334155", valign="vcenter"),
        "header": fmt(
            bold=True, bg_color="#D9E2F3", border=1, border_color="#8EA9DB",
            valign="vcenter", text_wrap=True,
        ),
        "label": fmt(
            bold=True, bg_color="#F2F5FA", border=1, border_color="#D6DCE5",
        ),
        "kv_text": fmt(border=1, border_color="#D6DCE5"),
        "kv_num": fmt(border=1, border_color="#D6DCE5", num_format="#,##0.###"),
        "cell": fmt(),
        "row_header": fmt(bold=True),
        "note": fmt(italic=True, font_color="#64748B"),
        "note_bullet": fmt(text_wrap=True),
        "warning": fmt(
            text_wrap=True, bg_color="#FFF4E5", font_color="#7C4A03",
            border=1, border_color="#F0C27A",
        ),
        "disclaimer": fmt(
            text_wrap=True, bg_color="#FFF4E5", font_color="#6B4A0F",
            border=1, border_color="#F0C27A",
        ),
        "num": fmt(num_format="#,##0.###"),
        "int": fmt(num_format="#,##0"),
        "decimal": fmt(num_format="0.00"),
        "timing": fmt(num_format="0.###"),
    }


class _Writer:
    """Write cells safely, track column widths and size wrapped paragraphs.

    All scalar text goes through ``write_string``; numbers go through
    ``write_number``.  There is deliberately no code path to ``write_formula``
    or ``write_url``.
    """

    def __init__(
        self,
        worksheet: Any,
        language: str,
        *,
        max_width: float = 55.0,
        min_width: float = 9.0,
    ) -> None:
        self.ws = worksheet
        self.language = language
        self.max_width = max_width
        self.min_width = min_width
        self._widths: dict[int, int] = {}
        self._wrapped: list[tuple[int, int, int, str]] = []

    def _track(self, col: int, text: Any) -> None:
        width = _visible_len(text)
        if width > self._widths.get(col, 0):
            self._widths[col] = width

    def write(self, row: int, col: int, value: Any, fmt: Any = None, *, track: bool = True) -> None:
        if value is None or value == "":
            self.ws.write_blank(row, col, None, fmt)
            return
        if isinstance(value, bool):
            text = _yes_no(value, self.language)
            self.ws.write_string(row, col, text, fmt)
            if track:
                self._track(col, text)
            return
        if isinstance(value, (int, float)):
            number = _as_number(value)
            if number is None:
                text = _fmt(value, "")
                self.ws.write_string(row, col, text, fmt)
                if track:
                    self._track(col, text)
                return
            self.ws.write_number(row, col, number, fmt)
            if track:
                self._track(col, _fmt(number, ""))
            return
        if isinstance(value, str):
            self.ws.write_string(row, col, value, fmt)
            if track:
                self._track(col, value)
            return
        text = _fmt(value, "")
        self.ws.write_string(row, col, text, fmt)
        if track:
            self._track(col, text)

    def write_text(self, row: int, col: int, value: Any, fmt: Any = None, *, track: bool = True) -> None:
        """Write a string even when it looks numeric (serial numbers etc.)."""
        if value is None or value == "":
            self.ws.write_blank(row, col, None, fmt)
            return
        text = str(value)
        self.ws.write_string(row, col, text, fmt)
        if track:
            self._track(col, text)

    def write_number(self, row: int, col: int, value: Any, fmt: Any = None, *, track: bool = True) -> None:
        """Write a number when possible, otherwise fall back to a text cell."""
        if value is None or value == "":
            self.ws.write_blank(row, col, None, fmt)
            return
        number = _as_number(value)
        if number is None:
            self.write(row, col, value, fmt, track=track)
            return
        self.ws.write_number(row, col, number, fmt)
        if track:
            self._track(col, _fmt(number, ""))

    def paragraph(
        self, row: int, first_col: int, last_col: int, text: Any, fmt: Any, *, track: bool = False
    ) -> None:
        """Write wrapped text, merged over a span, and remember it for row sizing."""
        value = "" if text is None else str(text)
        if last_col > first_col:
            self.ws.merge_range(row, first_col, row, last_col, value, fmt)
        else:
            self.ws.write_string(row, first_col, value, fmt)
        self._wrapped.append((row, first_col, last_col, value))
        if track:
            self._track(first_col, value)

    def finish(self) -> None:
        widths: dict[int, float] = {}
        for col, measured in self._widths.items():
            widths[col] = float(max(self.min_width, min(self.max_width, measured + 2)))
        for col, width in sorted(widths.items()):
            self.ws.set_column(col, col, width)
        for row, first_col, last_col, text in self._wrapped:
            span = sum(widths.get(col, 8.43) for col in range(first_col, last_col + 1))
            usable = max(span - 1.5, 8.0)
            lines = 0
            for line in text.splitlines() or [""]:
                lines += max(1, math.ceil(_visible_len(line) / usable))
            height = min(409.0, max(16.0, lines * 14.0 + 4.0))
            self.ws.set_row(row, height)


def _section(writer: _Writer, row: int, text: str, styles: Mapping[str, Any]) -> int:
    writer.paragraph(row, 0, 1, text, styles["section"])
    return row + 1


def _kv_row(
    writer: _Writer,
    row: int,
    label: Any,
    value: Any,
    styles: Mapping[str, Any],
    *,
    number: bool = False,
) -> int:
    writer.write(row, 0, label, styles["label"])
    if number:
        writer.write_number(row, 1, value, styles["kv_num"])
    else:
        writer.write(row, 1, value, styles["kv_text"])
    return row + 1


def _write_bullets(
    writer: _Writer,
    row: int,
    notes: list[Any],
    styles: Mapping[str, Any],
    *,
    first_col: int,
    last_col: int,
    fmt_key: str = "note_bullet",
    track: bool = False,
) -> int:
    for note in notes:
        writer.paragraph(row, first_col, last_col, "• " + _fmt(note, ""), styles[fmt_key], track=track)
        row += 1
    return row


def _input_rows_for_excel(inputs: Mapping[str, Any], language: str) -> list[tuple[str, Any]]:
    """Localise inputs like the HTML report while keeping numbers numeric."""
    rows = _input_rows(dict(inputs), language)
    if not rows:
        return []
    label_map = _INPUT_LABELS[language]
    numeric: dict[str, int | float] = {}
    for key, raw in inputs.items():
        if key in {"goal", "mode", "manual_overrides"} or isinstance(raw, bool):
            continue
        number = _as_number(raw)
        if number is not None:
            numeric[label_map.get(key, key)] = number
    return [(label, numeric.get(label, value)) for label, value in rows]


def _write_summary(
    worksheet: Any,
    data: ReportData,
    styles: Mapping[str, Any],
    labels: Mapping[str, str],
    language: str,
    writer: _Writer,
) -> None:
    title = str(data.title or labels["report_title"])
    worksheet.merge_range(0, 0, 0, 1, title, styles["title"])
    worksheet.set_row(0, 26)

    row = 1
    row = _kv_row(writer, row, labels["generated"], data.generated_at, styles)
    row = _kv_row(writer, row, labels["version"], __version__, styles)
    writer.paragraph(row, 0, 1, labels["disclaimer"], styles["disclaimer"])
    row += 2  # blank row after the disclaimer

    # --- Calculation inputs -------------------------------------------------
    row = _section(writer, row, labels["inputs"], styles)
    input_rows = _input_rows_for_excel(_as_mapping(data.inputs), language)
    if input_rows:
        for label, value in input_rows:
            is_number = isinstance(value, (int, float)) and not isinstance(value, bool)
            row = _kv_row(writer, row, label, value, styles, number=is_number)
    else:
        writer.paragraph(row, 0, 1, labels["no_data"], styles["note"])
        row += 1
    row += 1

    # --- Hardware -----------------------------------------------------------
    row = _section(writer, row, labels["hardware"], styles)
    hardware = _as_mapping(data.hardware)
    if hardware:
        cpu = _as_mapping(hardware.get("cpu"))
        motherboard = _as_mapping(hardware.get("motherboard"))
        bios_version = _fmt(motherboard.get("bios_version"), "")
        bios_date = _fmt(motherboard.get("bios_date"), "")
        bios_parts = [bios_version]
        if bios_date:
            bios_parts.append(f"{labels['bios_from']} {bios_date}")
        bios_text = " ".join(part for part in bios_parts if part) or labels["none"]
        hardware_rows: list[tuple[str, Any, bool]] = [
            ("CPU", _parts(cpu.get("vendor"), cpu.get("name"), empty=labels["none"]), False),
            (
                labels["generation_platform"],
                _parts(cpu.get("generation"), cpu.get("platform"), sep=" / ", empty=labels["none"]),
                False,
            ),
            ("IMC", _fmt(cpu.get("imc"), labels["none"]), False),
            (
                labels["cores_threads"],
                f"{_fmt(cpu.get('cores'), labels['none'])} / {_fmt(cpu.get('threads'), labels['none'])}",
                False,
            ),
            (
                labels["motherboard"],
                _parts(motherboard.get("vendor"), motherboard.get("model"), empty=labels["none"]),
                False,
            ),
            (
                labels["chipset"],
                f"{_fmt(motherboard.get('chipset'), labels['none'])} "
                f"({_fmt(motherboard.get('chipset_confidence'), labels['none'])})",
                False,
            ),
            ("BIOS", bios_text, False),
            (labels["memory_total"], hardware.get("total_memory_gib"), True),
            (labels["dimm_used"], hardware.get("used_slots"), True),
            (labels["dimm_total"], motherboard.get("dimm_slots"), True),
            (labels["topology"], _fmt(hardware.get("topology"), labels["none"]), False),
            (
                labels["platform_profile"],
                _fmt(
                    hardware.get("platform_profile_label") or hardware.get("platform_profile_id"),
                    labels["none"],
                ),
                False,
            ),
            (
                labels["manual_entry"],
                _yes_no(bool(hardware.get("manual_entry")), language),
                False,
            ),
        ]
        for label, value, is_number in hardware_rows:
            row = _kv_row(writer, row, label, value, styles, number=is_number)

        modules = [_as_mapping(module) for module in _as_list(hardware.get("modules"))]
        if modules:
            writer.paragraph(row, 0, 7, labels["modules_smbios"], styles["caption"])
            row += 1
            module_headers = [
                labels["slot"], labels["gib"], labels["configured_mts"], labels["rated_mts"],
                labels["type"], labels["manufacturer"], labels["part_number"], labels["channel"],
            ]
            for col, header in enumerate(module_headers):
                writer.write(row, col, header, styles["header"])
            worksheet.set_row(row, 30)
            row += 1
            for module in modules:
                writer.write(row, 0, _fmt(module.get("locator"), labels["none"]), styles["cell"])
                writer.write_number(row, 1, module.get("capacity_gib"), styles["num"])
                writer.write_number(row, 2, module.get("configured_speed_mts"), styles["int"])
                writer.write_number(row, 3, module.get("rated_speed_mts"), styles["int"])
                writer.write(row, 4, _fmt(module.get("memory_type"), labels["none"]), styles["cell"])
                writer.write(row, 5, _fmt(module.get("manufacturer"), labels["none"]), styles["cell"])
                writer.write(row, 6, _fmt(module.get("part_number"), labels["none"]), styles["cell"])
                writer.write(row, 7, _fmt(module.get("channel"), labels["none"]), styles["cell"])
                row += 1
        else:
            writer.paragraph(row, 0, 1, labels["no_modules"], styles["note"])
            row += 1

        warnings = _as_list(hardware.get("warnings"))
        if warnings:
            row += 1
            writer.paragraph(row, 0, 7, labels["warnings"], styles["caption"])
            row += 1
            row = _write_bullets(writer, row, warnings, styles, first_col=0, last_col=7, fmt_key="warning")
    else:
        writer.paragraph(row, 0, 1, labels["no_data"], styles["note"])
        row += 1
    row += 1

    # --- Live memory snapshot ----------------------------------------------
    row = _section(writer, row, labels["live"], styles)
    live = _as_mapping(data.live)
    if live:
        clock = _as_mapping(live.get("clock"))
        live_rows: list[tuple[str, Any, bool]] = [
            (labels["frequency"], clock.get("effective_mts"), True),
            (labels["dclk"], clock.get("dclk_mhz"), True),
            (labels["memory_type"], _fmt(clock.get("memory_type"), labels["none"]), False),
            (labels["gear"], _fmt(clock.get("gear"), labels["none"]), False),
            (labels["command_rate"], _fmt(clock.get("command_rate"), labels["none"]), False),
            (labels["fclk"], clock.get("fclk_mhz"), True),
            (labels["uclk"], _fmt(clock.get("uclk_mode"), labels["none"]), False),
            (labels["voltage"], clock.get("voltage_v"), True),
            (labels["adapter"], _fmt(live.get("adapter"), labels["none"]), False),
            (labels["source"], _fmt(clock.get("source"), labels["none"]), False),
            (labels["confidence"], _fmt(clock.get("confidence"), labels["none"]), False),
        ]
        for label, value, is_number in live_rows:
            row = _kv_row(writer, row, label, value, styles, number=is_number)

        live_timings = [_as_mapping(item) for item in _as_list(live.get("timings"))]
        if live_timings:
            writer.paragraph(row, 0, 4, labels["timings"], styles["caption"])
            row += 1
            live_headers = [
                labels["timing"], labels["value"], labels["source"], labels["confidence"], labels["register"],
            ]
            for col, header in enumerate(live_headers):
                writer.write(row, col, header, styles["header"])
            worksheet.set_row(row, 30)
            row += 1
            for item in live_timings:
                writer.write(row, 0, _fmt(item.get("key"), labels["none"]), styles["cell"])
                value = item.get("value")
                if value is None:
                    writer.write(row, 1, labels["not_available"], styles["cell"])
                else:
                    writer.write_number(row, 1, value, styles["num"])
                writer.write(row, 2, _fmt(item.get("source"), labels["none"]), styles["cell"])
                writer.write(row, 3, _fmt(item.get("confidence"), labels["none"]), styles["cell"])
                writer.write(row, 4, _fmt(item.get("raw_register"), labels["none"]), styles["cell"])
                row += 1
        else:
            writer.paragraph(row, 0, 1, labels["no_timings"], styles["note"])
            row += 1

        live_notes = _as_list(live.get("notes"))
        if live_notes:
            writer.paragraph(row, 0, 4, labels["notes"], styles["caption"])
            row += 1
            row = _write_bullets(writer, row, live_notes, styles, first_col=0, last_col=4)
    else:
        writer.paragraph(row, 0, 1, labels["no_data"], styles["note"])
        row += 1
    row += 1

    # --- Baseline reference -------------------------------------------------
    baseline = _as_mapping(data.baseline)
    if baseline:
        row = _section(writer, row, labels["baseline"], styles)
        baseline_timings = _as_mapping(baseline.get("timings"))
        risk = _fmt(baseline.get("risk"), labels["none"])
        if baseline.get("risk_score") not in (None, ""):
            risk = f"{risk} ({_fmt(baseline.get('risk_score'))})"
        row = _kv_row(writer, row, labels["name"], _fmt(baseline.get("name"), labels["none"]), styles)
        row = _kv_row(writer, row, labels["frequency"], baseline.get("frequency_mts"), styles, number=True)
        row = _kv_row(writer, row, "tCL", baseline_timings.get("tCL"), styles, number=True)
        row = _kv_row(writer, row, labels["risk"], risk, styles)
        if baseline.get("cas_latency_ns") not in (None, ""):
            row = _kv_row(writer, row, labels["cas_latency"], baseline.get("cas_latency_ns"), styles, number=True)
        if baseline.get("bandwidth_gbs") not in (None, ""):
            row = _kv_row(writer, row, labels["bandwidth"], baseline.get("bandwidth_gbs"), styles, number=True)
        if baseline_timings:
            row = _kv_row(writer, row, labels["timings"], _pairs_text(baseline_timings), styles)
        writer.paragraph(row, 0, 1, labels["baseline_note"], styles["note"])
        row += 1
        row += 1

    # --- Extra notes --------------------------------------------------------
    notes = _as_list(data.extra_notes)
    if notes:
        row = _section(writer, row, labels["notes"], styles)
        row = _write_bullets(writer, row, notes, styles, first_col=0, last_col=1)

    writer.finish()


def _write_profiles(
    worksheet: Any,
    data: ReportData,
    styles: Mapping[str, Any],
    labels: Mapping[str, str],
    writer: _Writer,
) -> None:
    plans = [_as_mapping(plan) for plan in _as_list(data.plans)]
    if not plans:
        writer.write(0, 0, labels["no_plans"], styles["note"])
        writer.finish()
        return

    headers = [
        labels["variant"], labels["tier"], labels["frequency"], "tCL-tRCD-tRP-tRAS",
        labels["cas_latency"], labels["bandwidth"], labels["risk"], labels["risk_score"],
        labels["platform"], labels["ic"], labels["voltages"],
        labels["gain_latency"], labels["gain_bandwidth"],
    ]
    for col, header in enumerate(headers):
        writer.write(0, col, header, styles["header"])
    worksheet.set_row(0, 30)

    for index, plan in enumerate(plans, start=1):
        timings = _as_mapping(plan.get("timings"))
        row = index  # summary rows start directly below the header
        writer.write(row, 0, _variant_label(plan, index, labels), styles["cell"])
        writer.write(row, 1, _fmt(plan.get("tier"), labels["none"]), styles["cell"])
        writer.write_number(row, 2, plan.get("frequency_mts"), styles["int"])
        writer.write(row, 3, _primary_timings(timings), styles["cell"])
        writer.write_number(row, 4, plan.get("cas_latency_ns"), styles["decimal"])
        writer.write_number(row, 5, plan.get("bandwidth_gbs"), styles["decimal"])
        writer.write(row, 6, _fmt(plan.get("risk"), labels["none"]), styles["cell"])
        writer.write_number(row, 7, plan.get("risk_score"), styles["int"])
        writer.write(
            row, 8,
            _fmt(plan.get("platform_label") or plan.get("platform_profile"), labels["none"]),
            styles["cell"],
        )
        writer.write(
            row, 9,
            _fmt(plan.get("ic_label") or plan.get("ic_id"), labels["none"]),
            styles["cell"],
        )
        writer.write(row, 10, _pairs_text(plan.get("voltages"), labels["none"]), styles["cell"])
        writer.write_number(row, 11, plan.get("latency_gain_pct"), styles["decimal"])
        writer.write_number(row, 12, plan.get("bandwidth_gain_pct"), styles["decimal"])

    worksheet.autofilter(0, 0, len(plans), len(headers) - 1)
    worksheet.freeze_panes(1, 1)

    # Timing matrix: rows = keys, columns = variants.
    matrix_title_row = len(plans) + 2
    writer.paragraph(matrix_title_row, 0, len(plans), labels["timing_matrix"], styles["section"])
    header_row = matrix_title_row + 1
    writer.write(header_row, 0, labels["key"], styles["header"])
    for index, plan in enumerate(plans, start=1):
        writer.write(header_row, index, _variant_label(plan, index, labels), styles["header"])
    worksheet.set_row(header_row, 30)
    row = header_row + 1
    for key in _ordered_timing_keys(plans):
        writer.write(row, 0, key, styles["row_header"])
        for index, plan in enumerate(plans, start=1):
            timings = _as_mapping(plan.get("timings"))
            if key in timings:
                writer.write_number(row, index, timings.get(key), styles["timing"])
            else:
                worksheet.write_blank(row, index, None, styles["timing"])
        row += 1

    writer.finish()


def _write_timings(
    worksheet: Any,
    data: ReportData,
    styles: Mapping[str, Any],
    labels: Mapping[str, str],
    language: str,
    writer: _Writer,
) -> None:
    plans = [_as_mapping(plan) for plan in _as_list(data.plans)]
    if not plans:
        writer.write(0, 0, labels["no_timings"], styles["note"])
        writer.finish()
        return

    headers = [labels["variant"], labels["group"], labels["key"], labels["value"]]
    for col, header in enumerate(headers):
        writer.write(0, col, header, styles["header"])
    worksheet.set_row(0, 22)

    row = 1
    group_labels = _GROUP_LABELS[language]
    for index, plan in enumerate(plans, start=1):
        variant = _variant_label(plan, index, labels)
        for group, entries in _grouped_timings(plan):
            group_label = group_labels.get(group, group)
            for key, value in entries:
                writer.write(row, 0, variant, styles["cell"])
                writer.write(row, 1, group_label, styles["cell"])
                writer.write(row, 2, key, styles["cell"])
                writer.write_number(row, 3, value, styles["timing"])
                row += 1

    worksheet.autofilter(0, 0, row - 1, len(headers) - 1)
    worksheet.freeze_panes(1, 1)
    writer.finish()


def _write_spd(
    worksheet: Any,
    data: ReportData,
    styles: Mapping[str, Any],
    labels: Mapping[str, str],
    writer: _Writer,
) -> None:
    modules = [_as_mapping(module) for module in _as_list(data.spd)]
    if not modules:
        writer.write(0, 0, labels["no_spd"], styles["note"])
        writer.finish()
        return

    headers = [
        labels["module"], labels["type"], labels["module_manufacturer"], labels["dram_manufacturer"],
        labels["part_number"], labels["serial_number"], labels["capacity_gb"], labels["trfc"],
        labels["ranks"], labels["temperature"],
    ]
    for col, header in enumerate(headers):
        writer.write(0, col, header, styles["header"])
    worksheet.set_row(0, 32)

    module_profiles: list[tuple[str, list[dict[str, Any]]]] = []
    row = 1
    for index, module in enumerate(modules, start=1):
        label = _module_label(module, index)
        profiles = [_as_mapping(profile) for profile in _as_list(module.get("profiles"))]
        module_profiles.append((label, profiles))
        writer.write(row, 0, label, styles["cell"])
        writer.write(row, 1, _fmt(module.get("memory_type"), labels["none"]), styles["cell"])
        writer.write(row, 2, _fmt(module.get("module_manufacturer"), labels["none"]), styles["cell"])
        writer.write(row, 3, _fmt(module.get("dram_manufacturer"), labels["none"]), styles["cell"])
        writer.write(row, 4, _fmt(module.get("part_number"), labels["none"]), styles["cell"])
        writer.write_text(row, 5, module.get("serial_number"), styles["cell"])
        writer.write_number(row, 6, module.get("capacity_gb"), styles["num"])
        writer.write_number(row, 7, _module_trfc(profiles), styles["timing"])
        writer.write_number(row, 8, module.get("rank_count"), styles["int"])
        writer.write_number(row, 9, module.get("temperature_c"), styles["num"])
        row += 1

    worksheet.autofilter(0, 0, len(modules), len(headers) - 1)
    worksheet.freeze_panes(1, 1)

    profile_rows = [
        (label, profile) for label, profiles in module_profiles for profile in profiles
    ]
    row += 1
    writer.paragraph(row, 0, 9, labels["spd_profiles"], styles["caption"])
    row += 1
    if profile_rows:
        profile_headers = [
            labels["module"], labels["profile_kind"], labels["name"], labels["frequency"],
            labels["timings_clocks"], labels["voltages"],
        ]
        for col, header in enumerate(profile_headers):
            writer.write(row, col, header, styles["header"])
        worksheet.set_row(row, 30)
        row += 1
        for label, profile in profile_rows:
            writer.write(row, 0, label, styles["cell"])
            writer.write(row, 1, _fmt(profile.get("kind"), labels["none"]), styles["cell"])
            writer.write(row, 2, _fmt(profile.get("name"), labels["none"]), styles["cell"])
            writer.write_number(row, 3, profile.get("frequency_mts"), styles["int"])
            writer.write(row, 4, _pairs_text(profile.get("timings"), labels["none"]), styles["cell"])
            writer.write(row, 5, _pairs_text(profile.get("voltages"), labels["none"]), styles["cell"])
            row += 1
    else:
        writer.paragraph(row, 0, 9, labels["no_spd_profiles"], styles["note"])
        row += 1

    warnings: list[tuple[str, Any]] = []
    for module, (label, _profiles) in zip(modules, module_profiles):
        warnings.extend(
            (label, warning) for warning in _as_list(module.get("warnings"))
        )
    if warnings:
        row += 1
        writer.paragraph(row, 0, 9, labels["warnings"], styles["caption"])
        row += 1
        for label, warning in warnings:
            writer.paragraph(
                row, 0, 9, f"• {label}: {_fmt(warning, '')}", styles["warning"]
            )
            row += 1

    writer.finish()


def _write_notes(
    worksheet: Any,
    data: ReportData,
    styles: Mapping[str, Any],
    labels: Mapping[str, str],
    language: str,
    writer: _Writer,
) -> None:
    writer.write(0, 0, labels["notes"], styles["title"])
    worksheet.set_row(0, 26)
    row = 2

    notes = _as_list(data.extra_notes)
    if notes:
        row = _write_bullets(
            writer, row, notes, styles, first_col=0, last_col=0, track=True
        )
        row += 1

    writer.paragraph(row, 0, 0, labels["safety"], styles["section"])
    row += 1
    writer.paragraph(row, 0, 0, labels["disclaimer"], styles["disclaimer"], track=True)
    row += 1
    _write_bullets(
        writer, row, _SAFETY[language], styles, first_col=0, last_col=0, track=True
    )

    writer.finish()


def export_xlsx(data: ReportData, destination: str | Path) -> Path:
    """Export ``data`` to an XLSX workbook and return the destination path.

    The workbook contains the sheets ``Summary``, ``Profiles``, ``Timings``,
    ``SPD`` and ``Notes``.  Empty plans, hardware, live data, inputs or SPD are
    valid: those sheets simply contain a localised "no data" message.  User
    supplied text is always written as text (never as a formula or hyperlink).
    """
    path = Path(destination)
    path.parent.mkdir(parents=True, exist_ok=True)
    language = _language(data.language)
    labels = _labels(language)
    title = str(data.title or labels["report_title"])

    workbook = xlsxwriter.Workbook(
        str(path),
        {
            "strings_to_numbers": False,
            "strings_to_formulas": False,
            "strings_to_urls": False,
            "nan_inf_to_errors": False,
        },
    )
    try:
        workbook.set_properties(
            {
                "title": title,
                "subject": "Memory timing report" if language == "en" else "Отчёт по таймингам памяти",
                "author": APP_NAME,
                "category": "MTCO report",
                "keywords": "MTCO, memory timings, SPD, report",
                "comments": f"{APP_NAME} {__version__}",
            }
        )
        styles = _make_formats(workbook)

        summary = workbook.add_worksheet(_SHEET_SUMMARY)
        _write_summary(
            summary, data, styles, labels, language,
            _Writer(summary, language, max_width=60.0),
        )
        profiles = workbook.add_worksheet(_SHEET_PROFILES)
        _write_profiles(
            profiles, data, styles, labels,
            _Writer(profiles, language, max_width=55.0),
        )
        timings = workbook.add_worksheet(_SHEET_TIMINGS)
        _write_timings(
            timings, data, styles, labels, language,
            _Writer(timings, language, max_width=55.0),
        )
        spd = workbook.add_worksheet(_SHEET_SPD)
        _write_spd(
            spd, data, styles, labels,
            _Writer(spd, language, max_width=55.0),
        )
        notes = workbook.add_worksheet(_SHEET_NOTES)
        _write_notes(
            notes, data, styles, labels, language,
            _Writer(notes, language, max_width=100.0, min_width=45.0),
        )
    finally:
        workbook.close()
    return path

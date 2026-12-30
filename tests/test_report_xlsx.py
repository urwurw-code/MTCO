"""Tests for the native XLSX report export.

Only the standard library is used for validation (``zipfile`` + ElementTree);
no extra test dependency is required.
"""

from __future__ import annotations

import posixpath
import re
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

from mtco import __version__
from mtco.report_generator import ReportData
from mtco.report_generator.excel import export_xlsx

_MAIN_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_M = {"m": _MAIN_NS}
_REF = re.compile(r"^([A-Z]+)(\d+)$")


def _col_index(letters: str) -> int:
    value = 0
    for letter in letters:
        value = value * 26 + (ord(letter) - ord("A") + 1)
    return value


def _split_ref(ref: str) -> tuple[int, int]:
    match = _REF.match(ref)
    assert match, ref
    return _col_index(match.group(1)), int(match.group(2))


def _ref(col: int, row: int) -> str:
    letters = ""
    while col:
        col, remainder = divmod(col - 1, 26)
        letters = chr(ord("A") + remainder) + letters
    return f"{letters}{row}"


def _number(cell: dict) -> int | float:
    assert cell["t"] == "n", cell
    value = cell["value"]
    assert isinstance(value, (int, float)) and not isinstance(value, bool), cell
    return value


def _string(cell: dict) -> str:
    assert cell["t"] in {"s", "inlineStr", "str"}, cell
    return cell["value"]


class _Workbook:
    """Read-only view of an XLSX file using zipfile and ElementTree."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.strings: list[str] = []
        self.sheets: dict[str, dict] = {}
        self._rows: dict[str, dict[int, dict[int, dict]]] = {}
        with zipfile.ZipFile(self.path) as archive:
            self.names = archive.namelist()
            self.bad_member = archive.testzip()
            self.raw_parts = {
                name: archive.read(name)
                for name in self.names
                if name.endswith((".xml", ".rels"))
            }
            # Every XML/relationships part must be well formed.
            for blob in self.raw_parts.values():
                ET.fromstring(blob)
            if "xl/sharedStrings.xml" in self.raw_parts:
                root = ET.fromstring(self.raw_parts["xl/sharedStrings.xml"])
                for item in root.findall("m:si", _M):
                    self.strings.append(
                        "".join(node.text or "" for node in item.iter(f"{{{_MAIN_NS}}}t"))
                    )
            workbook = ET.fromstring(self.raw_parts["xl/workbook.xml"])
            self.sheet_names = [
                sheet.get("name") for sheet in workbook.findall("m:sheets/m:sheet", _M)
            ]
            rels = ET.fromstring(self.raw_parts["xl/_rels/workbook.xml.rels"])
            targets = {rel.get("Id"): rel.get("Target") for rel in rels}
            for sheet in workbook.findall("m:sheets/m:sheet", _M):
                target = targets[sheet.get(f"{{{_REL_NS}}}id")]
                assert target
                if target.startswith("/"):
                    part = target.lstrip("/")
                else:
                    part = posixpath.normpath(posixpath.join("xl", target))
                self.sheets[sheet.get("name")] = self._parse_sheet(self.raw_parts[part])

    def _parse_sheet(self, blob: bytes) -> dict:
        root = ET.fromstring(blob)
        cells: dict[str, dict] = {}
        for cell in root.findall("m:sheetData/m:row/m:c", _M):
            ref = cell.get("r")
            kind = cell.get("t", "n")
            style = int(cell.get("s", "0") or 0)
            value_node = cell.find("m:v", _M)
            if kind == "s":
                value = (
                    self.strings[int(value_node.text)]
                    if value_node is not None and value_node.text
                    else ""
                )
            elif kind == "inlineStr":
                inline = cell.find("m:is", _M)
                value = (
                    "".join(
                        node.text or "" for node in inline.iter(f"{{{_MAIN_NS}}}t")
                    )
                    if inline is not None
                    else ""
                )
            elif kind == "b":
                value = (value_node.text == "1") if value_node is not None else None
            elif value_node is None:
                value = None
            elif kind in {"str", "e"}:
                value = value_node.text or ""
            else:
                raw = value_node.text
                try:
                    value = float(raw) if raw is not None else None
                except (TypeError, ValueError):
                    value = raw
            cells[ref] = {"t": kind, "value": value, "style": style}

        cols: dict[int, float] = {}
        cols_node = root.find("m:cols", _M)
        if cols_node is not None:
            for col in cols_node.findall("m:col", _M):
                cols[int(col.get("min", "1"))] = float(col.get("width", "0"))

        filter_node = root.find("m:autoFilter", _M)
        pane = root.find("m:sheetViews/m:sheetView/m:pane", _M)
        freeze = None
        if pane is not None and pane.get("state") == "frozen":
            freeze = (int(pane.get("xSplit", "0")), int(pane.get("ySplit", "0")))
        return {
            "cells": cells,
            "cols": cols,
            "auto_filter": filter_node.get("ref") if filter_node is not None else None,
            "freeze": freeze,
            "formulas": len(root.findall(".//m:f", _M)),
            "error_cells": sum(1 for item in cells.values() if item["t"] == "e"),
            "hyperlinks": len(root.findall(".//m:hyperlink", _M)),
        }

    def cell(self, sheet: str, ref: str) -> dict:
        return self.sheets[sheet]["cells"].get(
            ref, {"t": None, "value": None, "style": None}
        )

    def value(self, sheet: str, ref: str):
        return self.cell(sheet, ref)["value"]

    def text(self, sheet: str) -> str:
        return "\n".join(
            str(cell["value"])
            for cell in self.sheets[sheet]["cells"].values()
            if isinstance(cell["value"], str)
        )

    def rows(self, sheet: str) -> dict[int, dict[int, dict]]:
        if sheet not in self._rows:
            grouped: dict[int, dict[int, dict]] = {}
            for ref, cell in self.sheets[sheet]["cells"].items():
                col, row = _split_ref(ref)
                grouped.setdefault(row, {})[col] = cell
            self._rows[sheet] = grouped
        return self._rows[sheet]

    def find_row(self, sheet: str, value) -> int:
        rows = [
            row
            for row, cells in self.rows(sheet).items()
            for cell in cells.values()
            if cell["value"] == value
        ]
        if not rows:
            raise AssertionError(f"{value!r} not found on {sheet}")
        return min(rows)

    def right_of(self, sheet: str, label) -> dict:
        for ref, cell in self.sheets[sheet]["cells"].items():
            if cell["value"] == label:
                col, row = _split_ref(ref)
                return self.cell(sheet, _ref(col + 1, row))
        raise AssertionError(f"label {label!r} not found on {sheet}")


def _sample_data(language: str = "ru") -> ReportData:
    ru = language == "ru"
    safe_timings = {
        "tCL": 30,
        "tRCD": 38,
        "tRP": 38,
        "tRAS": 96,
        "CommandRate": "1N",
        "tRC": 134,
        "tRFC": 295,
        "tREFI": 32768,
    }
    fast_timings = {
        "tCL": 28,
        "tRCD": 36,
        "tRP": 36,
        "tRAS": 92,
        "CommandRate": "2N",
        "tRC": 128,
        "tRFC": 295,
        "CustomTiming": 7,
    }
    extreme_timings = {
        "tCL": 26,
        "tRCD": 34,
        "tRP": 34,
        "tRAS": 88,
        "CommandRate": "1N",
        "tRFC": 280,
        "tREFI": "65535",
        "tRRD_S": 8,
    }
    plans = [
        {
            "name": "Safe 6000",
            "tier": "Safe",
            "frequency_mts": 6000,
            "timings": safe_timings,
            "cas_latency_ns": 10.0,
            "bandwidth_gbs": 96.0,
            "risk": "low",
            "risk_score": 10,
            "platform_label": "Intel B760",
            "ic_label": "Hynix A-die 16Gb",
            "voltages": {"VDDQ": 1.35, "VPP": 1.8},
            "latency_gain_pct": 1.5,
            "bandwidth_gain_pct": 2.5,
            "warnings": ["Keep airflow over the DIMMs."],
        },
        {
            "name": "Fast 6400",
            "tier": "Performance",
            "frequency_mts": 6400,
            "timings": fast_timings,
            "cas_latency_ns": 8.75,
            "bandwidth_gbs": 102.4,
            "risk": "medium",
            "risk_score": 35,
            "platform_label": "Intel B760",
            "ic_label": "Hynix A-die 16Gb",
            "voltages": {"VDDQ": 1.4},
            "latency_gain_pct": 4.25,
            "bandwidth_gain_pct": 6.0,
        },
        {
            # No name: the variant falls back to the tier like in the HTML report.
            "tier": "Extreme",
            "frequency_mts": "7200",
            "timings": extreme_timings,
            "risk": "high",
            "risk_score": 70,
        },
    ]
    return ReportData(
        language=language,
        title="Тестовый отчёт MTCO" if ru else "MTCO test report",
        generated_at="2026-12-30T18:30:00+04:00",
        inputs={
            "mode": "optimizer",
            "memory_type": "DDR5",
            "target_frequency_mts": 6000,
            "selected_ic": "__generic__",
            "platform": "__auto__",
            "dimm_count": 2,
            "ranks_per_dimm": 1,
            "channels": 2,
            "goal": "gaming",
            "gear": "__auto__",
            "allow_extreme_above_target": False,
            "manual_overrides": {"Safe": {"tCL": 30}},
        },
        hardware={
            "cpu": {
                "vendor": "Intel",
                "name": "Intel Core i7-12700KF",
                "generation": "Alder Lake",
                "platform": "LGA1700",
                "imc": "DDR5 IMC",
                "cores": 12,
                "threads": 20,
            },
            "motherboard": {
                "vendor": "ASUS",
                "model": "ROG STRIX B760-F",
                "chipset": "Intel B760",
                "chipset_confidence": "high",
                "bios_version": "F5",
                "bios_date": "2024-01-15",
                "dimm_slots": 4,
            },
            "modules": [
                {
                    "locator": "DIMM_A1",
                    "capacity_gib": 16.0,
                    "configured_speed_mts": 6000,
                    "rated_speed_mts": 6400,
                    "memory_type": "DDR5",
                    "manufacturer": "Hynix",
                    "part_number": "HMCG78MEBUA081N",
                    "channel": "A",
                },
                {
                    "locator": "DIMM_B1",
                    "capacity_gib": 16.0,
                    "configured_speed_mts": 6000,
                    "rated_speed_mts": 6400,
                    "memory_type": "DDR5",
                    "manufacturer": "Hynix",
                    "part_number": "HMCG78MEBUA081N",
                    "channel": "B",
                },
            ],
            "used_slots": 2,
            "total_memory_gib": 32.0,
            "topology": "2 x 16 GiB single-rank",
            "platform_profile_label": "Intel DDR5",
            "manual_entry": False,
            "warnings": ["BIOS version may be outdated."],
        },
        live={
            "adapter": "PawnIO 1.0",
            "clock": {
                "effective_mts": 6000,
                "dclk_mhz": 3000.0,
                "memory_type": "DDR5",
                "gear": "Gear 2",
                "command_rate": "1N",
                "fclk_mhz": 2000.0,
                "uclk_mode": "UCLK=MEMCLK/2",
                "voltage_v": 1.35,
                "source": "SMBIOS",
                "confidence": "medium",
            },
            "timings": [
                {
                    "key": "tCL",
                    "value": 30,
                    "source": "SMBIOS",
                    "confidence": "medium",
                    "raw_register": "0x10",
                },
                {
                    "key": "tRCD",
                    "value": None,
                    "source": "Unavailable",
                    "confidence": "unknown",
                    "raw_register": "",
                },
            ],
            "notes": ["Live values are read-only."],
        },
        spd=[
            {
                "smbus_address": 0x50,
                "memory_type": "DDR5",
                "module_manufacturer": "Hynix",
                "part_number": "HMCG78MEBUA081N",
                "serial_number": "00012345",
                "capacity_gb": 16.0,
                "dram_manufacturer": "SK hynix",
                "rank_count": 1,
                "temperature_c": 41.5,
                "profiles": [
                    {
                        "kind": "JEDEC",
                        "name": "JEDEC #1",
                        "frequency_mts": 4800,
                        "timings": {"tCL": 40, "tRCD": 39, "tRFC": 295},
                        "voltages": {"VDD": 1.1},
                    },
                    {
                        "kind": "XMP",
                        "name": "XMP 6000",
                        "frequency_mts": 6000,
                        "timings": {"tCL": 30, "tRCD": 38, "tRFC": 295},
                        "voltages": {"VDDQ": 1.35},
                    },
                ],
                "warnings": ["CRC mismatch in SPD profile"],
            },
            {
                # Only an EXPO profile: tRFC is taken from the first available one.
                "smbus_address": 0x51,
                "memory_type": "DDR5",
                "module_manufacturer": "Hynix",
                "part_number": "HMCG78MEBUA081N",
                "serial_number": "00012346",
                "capacity_gb": 16.0,
                "dram_manufacturer": "SK hynix",
                "rank_count": 1,
                "profiles": [
                    {
                        "kind": "EXPO",
                        "name": "EXPO 6400",
                        "frequency_mts": 6400,
                        "timings": {"tCL": 32, "tRFC": 300},
                        "voltages": {"VDDQ": 1.4},
                    },
                ],
            },
        ],
        plans=plans,
        baseline={
            "name": "JEDEC 4800",
            "frequency_mts": 4800,
            "timings": {"tCL": 40, "tRCD": 39, "tRP": 39, "tRAS": 77, "tRFC": 295},
            "risk": "low",
            "risk_score": 5,
            "cas_latency_ns": 16.67,
            "bandwidth_gbs": 76.8,
        },
        extra_notes=(
            [
                "Проверьте стабильность перед повседневным использованием.",
                "Отчёт является расчётным.",
            ]
            if ru
            else ["Validate stability before daily use.", "This report contains estimates only."]
        ),
    )


def test_export_creates_valid_xlsx_zip_with_expected_sheets(tmp_path):
    destination = tmp_path / "nested" / "report.xlsx"
    path = export_xlsx(_sample_data(), destination)

    assert path == destination
    assert path.is_file()
    assert path.read_bytes()[:4] == b"PK\x03\x04"

    book = _Workbook(path)
    assert book.bad_member is None
    assert "[Content_Types].xml" in book.names
    assert "xl/workbook.xml" in book.names
    assert "xl/styles.xml" in book.names
    assert "xl/sharedStrings.xml" in book.names
    assert book.sheet_names == ["Summary", "Profiles", "Timings", "SPD", "Notes"]
    assert book.value("Summary", "B3") == __version__
    sheet_parts = [
        name
        for name in book.names
        if name.startswith("xl/worksheets/") and name.endswith(".xml")
    ]
    assert len(sheet_parts) == 5


def test_russian_summary_contains_generator_labels_and_values(tmp_path):
    book = _Workbook(export_xlsx(_sample_data("ru"), tmp_path / "ru.xlsx"))
    summary = book.text("Summary")
    for expected in (
        "Тестовый отчёт MTCO",
        "Сформирован",
        "2026-12-30T18:30:00+04:00",
        "Версия",
        "Это расчётный отчёт и сведения об оборудовании/SPD, а не результаты стресс-тестов.",
        "Исходные данные расчёта",
        "Целевая частота, MT/s",
        "Цель оптимизации",
        "Повышение производительности в играх",
        "Оптимизатор памяти",
        "Ручные правки таймингов",
        "Safe: tCL=30",
        "Универсальная JEDEC-база (IC не выбран)",
        "Авто",
        "Extreme выше цели",
        "нет",
        "Оборудование",
        "Intel Core i7-12700KF",
        "DDR5 IMC",
        "12 / 20",
        "ASUS ROG STRIX B760-F",
        "Intel B760 (high)",
        "F5 от 2024-01-15",
        "Объём памяти, ГиБ",
        "2 x 16 GiB single-rank",
        "Модули памяти (SMBIOS)",
        "DIMM_A1",
        "HMCG78MEBUA081N",
        "BIOS version may be outdated.",
        "Текущие параметры памяти (Live Memory Reader)",
        "Частота (MT/s)",
        "Gear 2",
        "Command Rate",
        "1N",
        "FCLK, МГц",
        "UCLK=MEMCLK/2",
        "PawnIO 1.0",
        "SMBIOS",
        "Тайминги",
        "0x10",
        "Недоступно",
        "Live values are read-only.",
        "Исходный референс",
        "Название",
        "JEDEC 4800",
        "low (5)",
        "tCL=40, tRCD=39, tRP=39, tRAS=77, tRFC=295",
        "Это референс для сравнения, а не измеренный текущий профиль.",
        "Примечания",
        "Проверьте стабильность перед повседневным использованием.",
        "Отчёт является расчётным.",
    ):
        assert expected in summary, expected

    assert _number(book.right_of("Summary", "Целевая частота, MT/s")) == 6000
    assert _number(book.right_of("Summary", "Объём памяти, ГиБ")) == 32
    assert _number(book.right_of("Summary", "FCLK, МГц")) == 2000
    assert _number(book.right_of("Summary", "Частота (MT/s)")) == 6000
    assert _string(book.right_of("Summary", "BIOS")) == "F5 от 2024-01-15"
    assert _string(book.right_of("Summary", "Extreme выше цели")) == "нет"

    module_row = book.find_row("Summary", "DIMM_A1")
    module_cells = book.rows("Summary")[module_row]
    assert _number(module_cells[2]) == 16
    assert _number(module_cells[3]) == 6000
    assert _number(module_cells[4]) == 6400


def test_english_labels_are_used_for_all_sheets(tmp_path):
    book = _Workbook(export_xlsx(_sample_data("en"), tmp_path / "en.xlsx"))
    summary = book.text("Summary")
    for expected in (
        "MTCO test report",
        "Generated",
        "Version",
        "Calculation inputs",
        "Target frequency, MT/s",
        "Optimization goal",
        "Gaming performance",
        "Memory optimizer",
        "Manual timing edits",
        "Safe: tCL=30",
        "Generic JEDEC baseline (no IC)",
        "Auto",
        "Extreme above target",
        "no",
        "Hardware",
        "Motherboard",
        "BIOS",
        "F5 from 2024-01-15",
        "Topology",
        "Current memory parameters (Live Memory Reader)",
        "Adapter",
        "Source",
        "Baseline reference",
        "Comparison reference only, not a measured current profile.",
        "Validate stability before daily use.",
    ):
        assert expected in summary, expected

    profiles = book.text("Profiles")
    for expected in (
        "Variant",
        "Tier",
        "Frequency (MT/s)",
        "Estimated CAS latency, ns",
        "Theoretical peak, GB/s",
        "Risk score",
        "Platform",
        "DRAM IC",
        "Voltages (V)",
        "Estimated latency gain, %",
        "Estimated bandwidth gain, %",
        "Timing matrix (keys × variants)",
        "Key",
    ):
        assert expected in profiles, expected

    timings = book.text("Timings")
    for expected in ("Variant", "Group", "Key", "Value", "Primary", "Secondary", "Extra"):
        assert expected in timings, expected

    spd = book.text("SPD")
    for expected in (
        "Module",
        "Type",
        "Module manufacturer",
        "DRAM manufacturer",
        "Serial number",
        "Capacity, GB",
        "tRFC (JEDEC clocks)",
        "SPD profiles (JEDEC / XMP / EXPO)",
        "Profile kind",
        "Timings (clocks)",
    ):
        assert expected in spd, expected

    empty = _Workbook(export_xlsx(ReportData(language="en"), tmp_path / "empty-en.xlsx"))
    assert empty.text("Profiles") == "No timing plans supplied."
    assert empty.text("Timings") == "No timings supplied."
    assert empty.text("SPD") == "No SPD modules supplied."
    assert "No data supplied" in empty.text("Summary")
    empty_notes = empty.text("Notes")
    assert "Safety and limitations" in empty_notes
    assert "MTCO does not write SPD EEPROM and does not change BIOS/memory settings automatically." in empty_notes


def test_profiles_matrix_timings_numbers_and_filters(tmp_path):
    book = _Workbook(export_xlsx(_sample_data("en"), tmp_path / "profiles.xlsx"))

    headers = [
        "Variant",
        "Tier",
        "Frequency (MT/s)",
        "tCL-tRCD-tRP-tRAS",
        "Estimated CAS latency, ns",
        "Theoretical peak, GB/s",
        "Risk",
        "Risk score",
        "Platform",
        "DRAM IC",
        "Voltages (V)",
        "Estimated latency gain, %",
        "Estimated bandwidth gain, %",
    ]
    for col, label in enumerate(headers, start=1):
        assert _string(book.cell("Profiles", _ref(col, 1))) == label

    assert _string(book.cell("Profiles", "A2")) == "Safe 6000"
    assert _string(book.cell("Profiles", "B2")) == "Safe"
    assert _number(book.cell("Profiles", "C2")) == 6000
    assert _string(book.cell("Profiles", "D2")) == "30-38-38-96"
    assert _number(book.cell("Profiles", "E2")) == 10
    assert _number(book.cell("Profiles", "F2")) == 96
    assert _string(book.cell("Profiles", "G2")) == "low"
    assert _number(book.cell("Profiles", "H2")) == 10
    assert _string(book.cell("Profiles", "I2")) == "Intel B760"
    assert _string(book.cell("Profiles", "J2")) == "Hynix A-die 16Gb"
    assert _string(book.cell("Profiles", "K2")) == "VDDQ=1.35, VPP=1.8"
    assert _number(book.cell("Profiles", "L2")) == 1.5
    assert _number(book.cell("Profiles", "M2")) == 2.5

    assert _string(book.cell("Profiles", "A3")) == "Fast 6400"
    assert _number(book.cell("Profiles", "C3")) == 6400
    assert _number(book.cell("Profiles", "E3")) == 8.75
    assert _number(book.cell("Profiles", "F3")) == 102.4
    assert _string(book.cell("Profiles", "G3")) == "medium"
    assert _number(book.cell("Profiles", "H3")) == 35

    # The unnamed plan falls back to its tier; numeric strings become numbers.
    assert _string(book.cell("Profiles", "A4")) == "Extreme"
    assert _number(book.cell("Profiles", "C4")) == 7200
    assert _string(book.cell("Profiles", "D4")) == "26-34-34-88"
    assert _string(book.cell("Profiles", "G4")) == "high"
    assert _number(book.cell("Profiles", "H4")) == 70
    assert _string(book.cell("Profiles", "I4")) == "—"
    assert _string(book.cell("Profiles", "K4")) == "—"
    assert book.value("Profiles", "L4") is None
    assert book.value("Profiles", "M4") is None

    assert book.sheets["Profiles"]["auto_filter"] == "A1:M4"
    assert book.sheets["Profiles"]["freeze"] == (1, 1)

    # Timing matrix: keys in rows, variants in columns.
    header_row = book.find_row("Profiles", "Key")
    assert header_row == 7
    assert _string(book.cell("Profiles", f"A{header_row - 1}")) == "Timing matrix (keys × variants)"
    assert _string(book.cell("Profiles", f"B{header_row}")) == "Safe 6000"
    assert _string(book.cell("Profiles", f"C{header_row}")) == "Fast 6400"
    assert _string(book.cell("Profiles", f"D{header_row}")) == "Extreme"
    rows = book.rows("Profiles")
    matrix = {
        rows[row][1]["value"]: row
        for row in rows
        if row > header_row and 1 in rows[row]
    }
    assert list(matrix) == [
        "tCL",
        "tRCD",
        "tRP",
        "tRAS",
        "CommandRate",
        "tRC",
        "tRFC",
        "tREFI",
        "tRRD_S",
        "CustomTiming",
    ]
    matrix_values = {
        "tCL": (30, 28, 26),
        "tRFC": (295, 295, 280),
        "tREFI": (32768, None, 65535),
        "tRRD_S": (None, None, 8),
        "CustomTiming": (None, 7, None),
    }
    for key, expected_values in matrix_values.items():
        for col, expected in zip((2, 3, 4), expected_values):
            cell = rows[matrix[key]].get(col, {"value": None})
            if expected is None:
                assert cell["value"] is None, (key, col, cell)
            else:
                assert _number(cell) == expected, (key, col, cell)
    command_rate = rows[matrix["CommandRate"]]
    assert [_string(command_rate[col]) for col in (2, 3, 4)] == ["1N", "2N", "1N"]

    # Long timing table: variant / group / key / value for every plan.
    timing_rows = book.rows("Timings")
    assert [timing_rows[1][col]["value"] for col in range(1, 5)] == [
        "Variant", "Group", "Key", "Value",
    ]
    assert book.sheets["Timings"]["auto_filter"] == "A1:D25"
    assert book.sheets["Timings"]["freeze"] == (1, 1)
    assert max(timing_rows) == 25
    assert len(timing_rows) - 1 == 24

    first = timing_rows[2]
    assert _string(first[1]) == "Safe 6000"
    assert _string(first[2]) == "Primary"
    assert _string(first[3]) == "tCL"
    assert _number(first[4]) == 30

    by_key: dict[tuple[str, str], dict[int, dict]] = {}
    for row, cells in timing_rows.items():
        if row == 1:
            continue
        by_key[(cells[1]["value"], cells[3]["value"])] = cells
    assert len(by_key) == 24
    assert _string(by_key[("Safe 6000", "CommandRate")][2]) == "Primary"
    assert _string(by_key[("Safe 6000", "CommandRate")][4]) == "1N"
    assert _string(by_key[("Fast 6400", "CustomTiming")][2]) == "Extra"
    assert _number(by_key[("Fast 6400", "CustomTiming")][4]) == 7
    assert _string(by_key[("Fast 6400", "tRC")][2]) == "Secondary"
    assert _number(by_key[("Fast 6400", "tRC")][4]) == 128
    assert _string(by_key[("Extreme", "tRRD_S")][2]) == "Secondary"
    assert _number(by_key[("Extreme", "tRRD_S")][4]) == 8
    assert _number(by_key[("Extreme", "tREFI")][4]) == 65535


def test_spd_sheet_lists_modules_profiles_and_trfc(tmp_path):
    book = _Workbook(export_xlsx(_sample_data("ru"), tmp_path / "spd.xlsx"))
    headers = [
        "Модуль",
        "Тип",
        "Производитель модуля",
        "DRAM-производитель",
        "Part Number",
        "Серийный номер",
        "Объём, ГБ",
        "tRFC (такты, JEDEC)",
        "Ранги",
        "Температура, °C",
    ]
    for col, label in enumerate(headers, start=1):
        assert _string(book.cell("SPD", _ref(col, 1))) == label

    assert _string(book.cell("SPD", "A2")) == "0x50 Hynix HMCG78MEBUA081N"
    assert _string(book.cell("SPD", "B2")) == "DDR5"
    assert _string(book.cell("SPD", "C2")) == "Hynix"
    assert _string(book.cell("SPD", "D2")) == "SK hynix"
    assert _string(book.cell("SPD", "E2")) == "HMCG78MEBUA081N"
    assert _string(book.cell("SPD", "F2")) == "00012345"
    assert _number(book.cell("SPD", "G2")) == 16
    assert _number(book.cell("SPD", "H2")) == 295
    assert _number(book.cell("SPD", "I2")) == 1
    assert _number(book.cell("SPD", "J2")) == 41.5

    # Serial numbers stay text (leading zeroes); tRFC falls back to EXPO.
    assert book.cell("SPD", "F3")["t"] == "s"
    assert _string(book.cell("SPD", "F3")) == "00012346"
    assert _number(book.cell("SPD", "H3")) == 300
    assert book.sheets["SPD"]["auto_filter"] == "A1:J3"
    assert book.sheets["SPD"]["freeze"] == (1, 1)

    profile_header = book.find_row("SPD", "Тип профиля")
    assert profile_header == 6
    profile_table = book.rows("SPD")
    assert [profile_table[profile_header][col]["value"] for col in range(1, 7)] == [
        "Модуль",
        "Тип профиля",
        "Название",
        "Частота (MT/s)",
        "Тайминги (такты)",
        "Напряжения (В)",
    ]
    profiles = [
        cells
        for row, cells in sorted(profile_table.items())
        if row > profile_header
        and 2 in cells
        and cells[2]["value"] in {"JEDEC", "XMP", "EXPO"}
    ]
    assert [(cells[2]["value"], cells[3]["value"]) for cells in profiles] == [
        ("JEDEC", "JEDEC #1"),
        ("XMP", "XMP 6000"),
        ("EXPO", "EXPO 6400"),
    ]
    assert _number(profiles[0][4]) == 4800
    assert _string(profiles[0][5]) == "tCL=40, tRCD=39, tRFC=295"
    assert _string(profiles[0][6]) == "VDD=1.1"
    assert _number(profiles[1][4]) == 6000
    assert _string(profiles[1][5]) == "tCL=30, tRCD=38, tRFC=295"
    assert _string(profiles[1][6]) == "VDDQ=1.35"
    assert _number(profiles[2][4]) == 6400
    assert _string(profiles[2][5]) == "tCL=32, tRFC=300"
    assert _string(profiles[2][6]) == "VDDQ=1.4"

    spd_text = book.text("SPD")
    assert "SPD profiles (JEDEC / XMP / EXPO)" not in spd_text  # Russian workbook
    assert "Профили SPD (JEDEC / XMP / EXPO)" in spd_text
    assert "CRC mismatch in SPD profile" in spd_text
    assert "• 0x50 Hynix HMCG78MEBUA081N: CRC mismatch in SPD profile" in spd_text


def test_empty_report_data_exports_all_sheets_without_errors(tmp_path):
    path = export_xlsx(ReportData(), tmp_path / "empty.xlsx")
    book = _Workbook(path)
    assert book.bad_member is None
    assert book.sheet_names == ["Summary", "Profiles", "Timings", "SPD", "Notes"]

    summary = book.text("Summary")
    assert "Отчёт Memory Timing Calculator & Optimizer" in summary
    assert "Сформирован" in summary and "Версия" in summary
    assert "Исходные данные расчёта" in summary
    assert "Оборудование" in summary
    assert "Текущие параметры памяти (Live Memory Reader)" in summary
    assert summary.count("Данные не переданы") >= 3
    assert "Исходный референс" not in summary
    assert "Примечания" not in summary

    assert book.text("Profiles") == "Профили таймингов не переданы."
    assert book.text("Timings") == "Тайминги не переданы."
    assert book.text("SPD") == "SPD-модули не переданы."

    notes = book.text("Notes")
    for expected in (
        "Примечания",
        "Безопасность и ограничения",
        "Это расчётный отчёт и сведения об оборудовании/SPD, а не результаты стресс-тестов.",
        "MTCO не записывает SPD EEPROM и не изменяет BIOS/настройки памяти автоматически.",
        "Настройки из отчёта вводятся вручную в BIOS. После ошибок верните исходный профиль.",
        "Нестабильная память может повреждать данные; перед экспериментами сделайте резервную копию.",
        "Результаты стресс-тестов и статусы профилей хранятся в БД и не подменяются расчётными оценками.",
    ):
        assert expected in notes, expected
    assert notes.count("• ") == 4

    for sheet in ("Profiles", "Timings", "SPD"):
        assert book.sheets[sheet]["auto_filter"] is None, sheet
        assert book.sheets[sheet]["freeze"] is None, sheet


def test_user_text_never_becomes_formula_link_or_macro(tmp_path):
    bad_title = "=SUM(1,2)"
    bad_name = "=1+1"
    bad_note = '=HYPERLINK("http://evil.example","click")'
    bad_url = "http://evil.example/not-a-link"
    bad_markup = '<tag attr="x">&</tag>'
    data = ReportData(
        language="en",
        title=bad_title,
        generated_at="=1+1",
        inputs={"mode": "calculator", "manual_overrides": "=1+2", "platform": "=A1"},
        hardware={
            "cpu": {"vendor": "=1+1", "name": "@SUM(A1)"},
            "motherboard": {
                "vendor": "+1",
                "model": "-1",
                "bios_version": "=1+1",
                "bios_date": bad_url,
            },
            "modules": [
                {
                    "locator": "=cmd|' /C calc'!A0",
                    "part_number": "=1+1",
                    "manufacturer": bad_url,
                }
            ],
            "warnings": [bad_note],
        },
        live={
            "adapter": "=1+1",
            "clock": {"source": "=1+1"},
            "timings": [
                {
                    "key": "=1+1",
                    "value": "=1+1",
                    "source": "=1+1",
                    "confidence": "=1+1",
                    "raw_register": "=1+1",
                }
            ],
            "notes": [bad_url],
        },
        spd=[
            {
                "smbus_address": 0x50,
                "memory_type": "=1+1",
                "module_manufacturer": "=1+1",
                "part_number": bad_url,
                "serial_number": "=1+1",
                "capacity_gb": "=1+1",
                "dram_manufacturer": "+1",
                "profiles": [
                    {
                        "kind": "JEDEC",
                        "name": "=1+1",
                        "frequency_mts": "=1+1",
                        "timings": {"tCL": "=1+1", "tRFC": "=1+1"},
                        "voltages": {"VDD": "=1+1"},
                    }
                ],
                "warnings": [bad_note],
            }
        ],
        plans=[
            {
                "name": bad_name,
                "tier": "=1+1",
                "frequency_mts": "=1+1",
                "timings": {"tCL": "=1+1", "CommandRate": "=1N"},
                "cas_latency_ns": "=1+1",
                "bandwidth_gbs": "=1+1",
                "risk": "=1+1",
                "risk_score": "=1+1",
                "platform_label": "=1+1",
                "ic_label": "=1+1",
                "voltages": {"VDDQ": "=1+1"},
                "latency_gain_pct": "=1+1",
                "bandwidth_gain_pct": "=1+1",
            }
        ],
        baseline={
            "name": "=1+1",
            "frequency_mts": "=1+1",
            "timings": {"tCL": "=1+1"},
            "risk": "=1+1",
        },
        extra_notes=[bad_note, bad_url, bad_markup],
    )

    book = _Workbook(export_xlsx(data, tmp_path / "unsafe.xlsx"))
    assert book.bad_member is None

    for sheet_name, sheet in book.sheets.items():
        assert sheet["formulas"] == 0, sheet_name
        assert sheet["error_cells"] == 0, sheet_name
        assert sheet["hyperlinks"] == 0, sheet_name

    for part, blob in book.raw_parts.items():
        if not part.endswith(".rels"):
            continue
        for rel in ET.fromstring(blob):
            assert rel.get("TargetMode", "Internal").lower() != "external", (part, rel.attrib)
            rel_type = rel.get("Type", "").rsplit("/", 1)[-1]
            assert rel_type not in {"hyperlink", "externalLink", "externalLinkPath"}, (
                part,
                rel.attrib,
            )

    workbook = ET.fromstring(book.raw_parts["xl/workbook.xml"])
    assert workbook.find("m:externalReferences", _M) is None
    assert not [name for name in book.names if name.startswith("xl/externalLinks/")]
    assert not [name for name in book.names if name.endswith("vbaProject.bin")]
    content_types = book.raw_parts["[Content_Types].xml"].decode("utf-8")
    assert "macroEnabled" not in content_types
    assert "vbaProject" not in content_types

    joined = "\n".join(book.strings)
    for text in (bad_title, bad_name, bad_note, bad_url, bad_markup, "=1+2", "=cmd|' /C calc'!A0", "@SUM(A1)"):
        assert text in joined, text

    assert _string(book.cell("Summary", "A1")) == bad_title
    assert _string(book.cell("Summary", "B2")) == "=1+1"
    assert _string(book.cell("Profiles", "A2")) == bad_name
    assert _string(book.cell("Profiles", "C2")) == "=1+1"
    assert _string(book.cell("Profiles", "E2")) == "=1+1"
    assert _string(book.cell("Timings", "D2")) == "=1+1"
    assert _string(book.cell("SPD", "F2")) == "=1+1"
    assert _string(book.cell("SPD", "H2")) == "=1+1"


def test_headers_are_bold_and_column_widths_are_capped(tmp_path):
    book = _Workbook(export_xlsx(_sample_data("en"), tmp_path / "format.xlsx"))
    styles = ET.fromstring(book.raw_parts["xl/styles.xml"])
    xfs = styles.find("m:cellXfs", _M).findall("m:xf", _M)
    fonts = styles.find("m:fonts", _M).findall("m:font", _M)
    for sheet, ref in (
        ("Summary", "A1"),
        ("Summary", "A2"),
        ("Profiles", "A1"),
        ("Timings", "A1"),
        ("SPD", "A1"),
        ("Notes", "A1"),
    ):
        cell = book.cell(sheet, ref)
        font = fonts[int(xfs[cell["style"]].get("fontId", "0"))]
        assert font.find("m:b", _M) is not None, (sheet, ref)

    long_data = ReportData(
        language="en",
        title="T",
        extra_notes=["N" * 5000],
        plans=[
            {
                "name": "P" * 500,
                "tier": "Safe",
                "frequency_mts": 6000,
                "timings": {"tCL": 30, "tRCD": "R" * 500},
            }
        ],
    )
    long_book = _Workbook(export_xlsx(long_data, tmp_path / "widths.xlsx"))
    limits = {"Summary": 61, "Profiles": 56, "Timings": 56, "SPD": 56, "Notes": 101}
    for sheet, limit in limits.items():
        cols = long_book.sheets[sheet]["cols"]
        assert cols, sheet
        assert all(0 < width <= limit for width in cols.values()), (sheet, cols)
        assert max(cols.values()) > 20, (sheet, cols)
    assert long_book.sheets["Profiles"]["freeze"] == (1, 1)
    assert long_book.sheets["Timings"]["freeze"] == (1, 1)

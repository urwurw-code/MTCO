from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

from mtco.core.errors import SpdReadError
from mtco.memory_optimizer import MemoryOptimizer
from mtco.report_generator import build_report_html, export_report
from mtco.gui.reporting import build_calculation_report, make_print_document
from mtco.spd_decoder import decode_spd
from mtco.spd_reader import export_spd_dumps, save_spd_bin, suggest_spd_dump_name
from mtco.timing_engine import CalculatorRequest
from spd_factory import make_ddr4_spd, make_ddr5_spd


def _result(ctx):
    request = CalculatorRequest(
        memory_type="DDR5", frequency_mts=6000, ic_id="hynix_a_die_16gb_ddr5",
        dimm_count=2, ranks_per_dimm=1, vendor="Intel",
        cpu_name="12th Gen Intel(R) Core(TM) i7-12700KF", chipset="Intel B760",
        channels=2, goal="gaming", language="ru",
    )
    return MemoryOptimizer(ctx.calculator).optimize(
        request, allow_exceed_target=False, target_frequency_mts=6000,
    )


def test_calculation_report_inputs_plans_pdf_and_print_pipeline(app_context, qapp, tmp_path):
    from PySide6.QtPrintSupport import QPrinter

    result = _result(app_context)
    data = build_calculation_report(
        language="ru", mode="optimizer", request=result.request, plans=result.plans,
        baseline=result.baseline, allow_extreme_above_target=False,
        manual_overrides={"Safe": {"tCL": 16}},
    )
    assert data.inputs["mode"] == "optimizer"
    assert data.inputs["memory_type"] == "DDR5"
    assert data.inputs["target_frequency_mts"] == 6000
    assert data.inputs["allow_extreme_above_target"] is False
    assert "Safe: tCL=16" in data.inputs["manual_overrides"]
    assert len(data.plans) == 4 and data.baseline is not None

    html = build_report_html(data)
    for expected in (
        "Исходные данные расчёта",
        "Целевая частота, MT/s",
        "Цель оптимизации",
        "Повышение производительности в играх",
        "Ручные правки таймингов",
        "Safe: tCL=16",
        "Предлагаемые профили таймингов",
    ):
        assert expected in html

    report_pdf = export_report(data, tmp_path / "calculation.pdf")
    assert report_pdf.read_bytes().startswith(b"%PDF")
    assert report_pdf.stat().st_size > 5000

    # The Print button uses QTextDocument -> QPrinter.  Rendering to a PDF
    # printer exercises the same path without opening the modal printer UI.
    document = make_print_document(data)
    printer = QPrinter(QPrinter.PrinterMode.HighResolution)
    printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
    print_pdf = tmp_path / "print_preview.pdf"
    printer.setOutputFileName(str(print_pdf))
    document.print_(printer)
    blob = print_pdf.read_bytes()
    assert blob.startswith(b"%PDF") and len(blob) > 5000
    document.deleteLater()


def test_calculation_report_english_and_calculator_mode(app_context):
    result = _result(app_context)
    data = build_calculation_report(
        language="en", mode="calculator", request=result.request,
        plans=result.plans[:1], baseline=result.baseline,
        manual_overrides={"Balanced": {"tRCD": 36}},
    )
    html = build_report_html(data)
    assert "Calculation inputs" in html
    assert "Timing calculator" in html
    assert "Optimization goal" in html
    assert "Gaming performance" in html
    assert "Manual timing edits" in html
    assert "Balanced: tRCD=36" in html


def test_print_self_check_cli_writes_qt_pdf(tmp_path):
    """The hidden CLI flag exercises the packaged Qt print/PDF pipeline."""
    root = Path(__file__).resolve().parents[1]
    output = tmp_path / "print-check.pdf"
    env = os.environ.copy()
    env["PYTHONPATH"] = str(root / "src") + os.pathsep + env.get("PYTHONPATH", "")
    env["QT_QPA_PLATFORM"] = "offscreen"
    if sys.platform == "win32":
        env.setdefault("QT_QPA_FONTDIR", os.path.join(env.get("WINDIR", r"C:\Windows"), "Fonts"))
    completed = subprocess.run(
        [sys.executable, "-m", "mtco", "--print-check", str(output)],
        cwd=str(root), env=env, capture_output=True, timeout=90,
    )
    assert completed.returncode == 0, completed.stderr.decode(errors="replace")
    blob = output.read_bytes()
    assert blob.startswith(b"%PDF") and len(blob) > 1500


def test_spd_batch_dump_zip_preserves_raw_bytes_and_manifest(tmp_path):
    ddr5 = decode_spd(make_ddr5_spd())
    ddr4 = decode_spd(make_ddr4_spd())
    ddr5.serial_number = 'A/B:C*D?E"F<G>H|I'  # must not escape into a path
    ddr4.serial_number = ddr5.serial_number  # duplicate serials must stay unique

    safe_name = suggest_spd_dump_name(ddr5, 0)
    assert safe_name.endswith(".bin") and "DDR5" in safe_name
    assert not any(char in safe_name for char in '<>:"/\\|?*')

    path = export_spd_dumps([ddr5, ddr4], tmp_path / "dumps.zip")
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        assert "manifest.json" in names and "README.txt" in names
        manifest = json.loads(archive.read("manifest.json").decode("utf-8"))
        assert manifest["schema"] == "mtco.spd-dumps/1"
        assert len(manifest["modules"]) == 2
        files = [entry["file"] for entry in manifest["modules"]]
        assert len(set(files)) == 2
        for module, entry in zip((ddr5, ddr4), manifest["modules"]):
            raw = archive.read(entry["file"])
            assert raw == module.raw
            assert entry["size"] == len(module.raw)
            assert entry["sha256"] == hashlib.sha256(raw).hexdigest()
            assert entry["memory_type"] == module.memory_type
            assert entry["file"] in names


def test_single_spd_dump_roundtrip_and_errors(tmp_path):
    module = decode_spd(make_ddr5_spd())
    path = save_spd_bin(module, tmp_path / "one.bin")
    assert path.read_bytes() == module.raw
    with pytest.raises(SpdReadError):
        export_spd_dumps([], tmp_path / "empty.zip")

    from mtco.spd_decoder.models import SpdModule

    with pytest.raises(SpdReadError):
        save_spd_bin(SpdModule(), tmp_path / "missing.bin")
    with pytest.raises(SpdReadError):
        export_spd_dumps([SpdModule()], tmp_path / "empty.zip")

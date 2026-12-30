"""Full vs compact report rendering (HTML/PDF/print)."""

from __future__ import annotations

from mtco.gui.reporting import make_print_document
from mtco.report_generator import ReportData, build_report_html, export_report


def _data() -> ReportData:
    plan = {
        "name": "Daily profile", "tier": "balanced", "memory_type": "DDR5",
        "frequency_mts": 6000, "cas_latency_ns": 10.0, "bandwidth_gbs": 96.0,
        "risk": "low", "risk_score": 20, "platform_label": "AM5", "ic_label": "Hynix A-die",
        "gear": "Gear 1", "voltages": {"VDDQ": 1.35},
        "timings": {"tCL": 30, "tRCD": 38, "tRP": 38, "tRAS": 96, "tRRD_S": 8, "tRFC": 500, "tREFI": 12000},
        "warnings": ["Test warning"],
    }
    spd = [{
        "module_manufacturer": "TestVendor", "part_number": "TM5-32G", "memory_type": "DDR5",
        "capacity_gb": 32, "serial_number": "SECRETSERIAL", "rank_count": 2,
        "crc_checks": [{"label": "CRC", "status": "ok"}],
        "profiles": [{"kind": "EXPO", "name": "EXPO 1", "frequency_mts": 6000, "timings": {"tCL": 30}, "voltages": {"VDDQ": 1.35}}],
    }]
    return ReportData(
        language="ru", title="Test report", plans=[plan], spd=spd,
        hardware={"cpu": {"vendor": "AMD", "name": "Test CPU"}, "motherboard": {"vendor": "Test", "model": "Board"}},
        extra_notes=["Note one"],
    )


def test_html_full_contains_spd_and_all_timings_compact_does_not():
    data = _data()
    full = build_report_html(data, mode="full")
    compact = build_report_html(data, mode="compact")
    assert "SPD-модули" in full and "TM5-32G" in full and "tRRD_S" in full and "Test warning" in full
    assert "SPD-модули" not in compact and "TM5-32G" not in compact
    assert "tCL" in compact and "tRCD" in compact and "tRP" in compact and "tRAS" in compact
    assert "tRRD_S" not in compact
    assert "Краткий отчёт" in compact and "Test report" in compact
    assert "<script" not in compact.lower()


def test_compact_and_full_pdf_and_print_document(tmp_path, qapp):
    data = _data()
    full = export_report(data, tmp_path / "full.pdf", mode="full")
    compact = export_report(data, tmp_path / "compact.pdf", mode="compact")
    assert full.read_bytes().startswith(b"%PDF") and compact.read_bytes().startswith(b"%PDF")
    assert compact.stat().st_size <= full.stat().st_size
    html_compact = export_report(data, tmp_path / "compact.html", mode="compact")
    assert "Краткий отчёт" in html_compact.read_text(encoding="utf-8")
    full_doc = make_print_document(data, mode="full")
    compact_doc = make_print_document(data, mode="compact")
    assert "SPD-модули" in full_doc.toHtml()
    assert "Краткий отчёт" in compact_doc.toHtml()
    full_doc.deleteLater()
    compact_doc.deleteLater()

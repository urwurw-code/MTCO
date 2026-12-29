from __future__ import annotations

import sys
from pathlib import Path

import pytest

from mtco.core.i18n import set_language
from mtco.core.models import OptimizationGoal, VariantTier
from mtco.core.settings import SettingsService
from mtco.hardware_detection import HardwareDetectionService
from mtco.hardware_detection.service import manual_snapshot
from mtco.live_memory_reader.generic import SmbiosMemoryAdapter
from mtco.memory_optimizer import MemoryOptimizer
from mtco.report_generator import ReportData, build_report_html, export_report
from mtco.spd_decoder import decode_spd
from mtco.timing_engine import CalculatorRequest
from spd_factory import make_ddr5_spd


RAW_WMI = {
    "computer": [{"Manufacturer": "ASRock", "Model": "B760M PG Riptide", "TotalPhysicalMemory": 51365613568}],
    "baseboard": [{"Manufacturer": "ASRock", "Product": "B760M PG Riptide", "Version": "", "SerialNumber": "TEST"}],
    "bios": [{"Manufacturer": "American Megatrends", "SMBIOSBIOSVersion": "15.02", "Version": "ALASKA", "ReleaseDate": "2026-06-26T00:00:00"}],
    "processors": [{"Name": "12th Gen Intel(R) Core(TM) i7-12700KF", "Manufacturer": "GenuineIntel", "NumberOfCores": 12, "NumberOfLogicalProcessors": 20}],
    "memory": [
        {"DeviceLocator": "Controller0-ChannelA-DIMM1", "BankLabel": "BANK 0", "Capacity": 25769803776, "Speed": 6667, "ConfiguredClockSpeed": 6667, "ConfiguredVoltage": 1400, "SMBIOSMemoryType": 34, "MemoryType": 0, "FormFactor": 8, "DataWidth": 64, "TotalWidth": 64, "Manufacturer": "0x0B92", "PartNumber": "     ", "SerialNumber": "0000FF1F"},
        {"DeviceLocator": "Controller1-ChannelA-DIMM1", "BankLabel": "BANK 0", "Capacity": 25769803776, "Speed": 6667, "ConfiguredClockSpeed": 6667, "ConfiguredVoltage": 1400, "SMBIOSMemoryType": 34, "MemoryType": 0, "FormFactor": 8, "DataWidth": 64, "TotalWidth": 64, "Manufacturer": "0x0B92", "PartNumber": "     ", "SerialNumber": "0000FDCB"},
    ],
    "memory_array": [{"MemoryDevices": 4, "MaxCapacity": 134217728, "Use": 3}],
    "os": [{"Caption": "Microsoft Windows 11 Pro", "Version": "10.0.26300", "BuildNumber": "26300"}],
}
REGISTRY = {"Identifier": "Intel64 Family 6 Model 151 Stepping 2", "VendorIdentifier": "GenuineIntel", "ProcessorNameString": "12th Gen Intel(R) Core(TM) i7-12700KF"}


def _manual_payload(memory_type="DDR5"):
    if memory_type == "DDR5":
        cpu_vendor, cpu_name, board_vendor, board_model, chipset, frequency = (
            "AMD", "AMD Ryzen 7 7800X3D", "ASUS", "ROG STRIX B650E-E GAMING WIFI", "AMD B650E", 6000,
        )
    else:
        cpu_vendor, cpu_name, board_vendor, board_model, chipset, frequency = (
            "Intel", "Intel Core i7-13700K", "ASUS", "TUF GAMING Z790-PLUS D4", "Intel Z790", 3600,
        )
    return {
        "cpu_vendor": cpu_vendor, "cpu_name": cpu_name,
        "board_vendor": board_vendor, "board_model": board_model,
        "chipset": chipset, "memory_type": memory_type,
        "dimm_count": 2, "total_slots": 4, "ranks_per_dimm": 2, "frequency_mts": frequency,
        "capacity_per_dimm_gib": 32, "module_manufacturer": "TestManufacturer", "part_number": "TEST-PART", "topology": "1DPC",
    }


def test_hardware_detector_from_captured_cim_shape(app_context):
    ctx = app_context
    service = HardwareDetectionService(ctx.board_db, ctx.settings._repo if hasattr(ctx.settings, "_repo") else None)
    snap = service._build_snapshot(RAW_WMI, REGISTRY)
    assert snap.cpu.vendor == "Intel" and snap.cpu.model == 0x97 and snap.cpu.family == 6 and snap.cpu.stepping == 2
    assert snap.cpu.generation.startswith("12th Gen") and snap.cpu.platform == "LGA1700"
    assert snap.cpu.memory_types_supported == ["DDR4", "DDR5"]
    assert snap.cpu.max_memory_speed_mts == 4800
    assert snap.motherboard.vendor == "ASRock" and snap.motherboard.model == "B760M PG Riptide"
    assert snap.motherboard.chipset == "Intel B760" and snap.motherboard.chipset_source == "Motherboard database (model match)"
    assert snap.motherboard.dimm_slots == 4 and snap.used_slots == 2
    assert snap.memory_type.value == "DDR5" and snap.total_memory_gib == 48.0
    assert [m.channel for m in snap.modules] == ["Controller 0 · Channel A", "Controller 1 · Channel A"]
    assert snap.channels_populated == 2 and snap.topology.startswith("1DPC")
    assert snap.modules[0].manufacturer == "Kingbank" and snap.modules[0].configured_speed_mts == 6667
    assert snap.platform_profile_id == "intel-lga1700-ddr5"
    assert snap.warnings == []
    # Fallback live reader must never fill timings with guessed values.
    live = SmbiosMemoryAdapter().read(snap)
    assert live.adapter == "smbios" and live.clock.effective_mts == 6667 and live.clock.gear == "Unavailable"
    assert all(t.value is None for t in live.timings)
    assert "ConfiguredClockSpeed" in live.clock.source


def test_hardware_detector_unknown_board_and_manual_snapshot(app_context):
    ctx = app_context
    raw = {key: (value[:] if isinstance(value, list) else value) for key, value in RAW_WMI.items()}
    raw["baseboard"] = [{"Manufacturer": "UnknownVendor", "Product": "Mystery X99 Board", "Version": "", "SerialNumber": ""}]
    raw["bios"] = [{"SMBIOSBIOSVersion": "1.0", "Version": "x", "ReleaseDate": "/Date(1782422400000)/"}]
    service = HardwareDetectionService(ctx.board_db)
    snap = service._build_snapshot(raw, REGISTRY)
    assert snap.motherboard.chipset == ""  # X99 is not in the supported desktop pattern set
    assert snap.motherboard.chipset_confidence == "unknown"
    assert any("Чипсет не определён" in w for w in snap.warnings)
    assert snap.platform_profile_id == "intel-lga1700-ddr5"
    assert snap.motherboard.bios_date.startswith("2026-") or snap.motherboard.bios_date.startswith("/Date")
    manual = manual_snapshot(_manual_payload("DDR4"), ctx.board_db)
    assert manual.manual_entry is True and manual.memory_type.value == "DDR4" and len(manual.modules) == 2
    assert all(m.source == "Manual user input" and m.rank == 2 for m in manual.modules)
    assert manual.platform_profile_id == "intel-lga1700-ddr4"
    assert manual.channels_populated == 2 and manual.topology.startswith("1DPC")


def _report_data(app_context):
    ctx = app_context
    hw = manual_snapshot(_manual_payload("DDR5"), ctx.board_db)
    assert hw.platform_profile_id == "amd-am5"
    live = SmbiosMemoryAdapter().read(hw)
    spd = decode_spd(make_ddr5_spd(), source="hardware", slot=1, smbus_address=0x51)
    request = CalculatorRequest(
        memory_type="DDR5", frequency_mts=6000, ic_id="hynix_a_die_16gb_ddr5",
        dimm_count=2, ranks_per_dimm=2, vendor="Intel", cpu_name="Intel Core i7-13700K",
        chipset="Intel B760", goal=OptimizationGoal.GAMING.value,
    )
    result = MemoryOptimizer(ctx.calculator).optimize(request, allow_exceed_target=False)
    return ReportData(
        language="ru", title="Отчёт <test> & проверка",
        hardware=hw.to_dict(), live=live.to_dict(), spd=[spd.to_dict()],
        plans=[p.to_dict() for p in result.plans], baseline=result.baseline.to_dict(),
        extra_notes=["Примечание <b>не HTML</b>"],
    ), result


def test_html_report_is_self_contained_and_escaped(app_context, tmp_path: Path):
    data, _ = _report_data(app_context)
    html = build_report_html(data)
    assert "<!DOCTYPE html>" in html and "Отчёт &lt;test&gt; &amp; проверка" in html
    assert "<test>" not in html and "<b>не HTML</b>" not in html
    assert "не результаты стресс-тестов" in html and "Never" not in html
    assert "Lv1" not in html
    assert "TEST XMP 6000" in html and "Kingbank" not in html
    assert "http://" not in html and "https://" not in html  # no external resources
    assert "Оценка CAS latency" in html or "Оценка CAS latency" in html or "CAS latency" in html
    path = tmp_path / "report.html"
    assert export_report(data, path) == path
    assert path.exists() and path.stat().st_size > 5000


def test_pdf_report_exists_and_has_pdf_header(app_context, tmp_path: Path):
    pytest.importorskip("reportlab")
    data, _ = _report_data(app_context)
    path = export_report(data, tmp_path / "report.pdf")
    blob = path.read_bytes()
    assert blob.startswith(b"%PDF") and path.stat().st_size > 5000
    # ReportLab compresses streams, so only structural markers are checked.
    assert b"%%EOF" in blob[-2048:]
    with pytest.raises(Exception):
        export_report(data, tmp_path / "report.docx")


def test_gui_smoke_all_pages_language_and_theme(app_context, qapp):
    from PySide6.QtWidgets import QApplication
    from mtco.gui.main_window import MainWindow
    from mtco.gui.theme import apply_theme

    ctx = app_context
    ctx.settings.set("language", "ru")
    ctx.settings.set("theme", "dark")
    set_language("ru")
    apply_theme(qapp, "dark")
    window = MainWindow(ctx, auto_scan=False)
    window.show()
    qapp.processEvents()
    hw = manual_snapshot(_manual_payload("DDR5"), ctx.board_db)
    hw.warnings.append("Тестовое предупреждение")
    live = SmbiosMemoryAdapter().read(hw)
    spd = decode_spd(make_ddr5_spd(), source="hardware", slot=1, smbus_address=0x51)
    spd.temperature_c = 35.5
    state = window.state
    state.hardware = hw
    state.live = live
    state.spd_modules = [spd]
    state.spd_meta = {"adapter": "test", "errors": [], "controller_identity": "test"}
    state.initial_scan_done = True
    state.spd_error = ""
    state.hardware_changed.emit()
    state.live_changed.emit()
    state.spd_changed.emit()
    state.scan_changed.emit()
    qapp.processEvents()
    # Pages calculate their own models from shared state.
    assert window.pages["optimizer"].result is not None and len(window.pages["optimizer"].result.plans) == 4
    assert window.pages["calculator"].plans and window.pages["calculator"].baseline is not None
    for tier, view in window.pages["calculator"].views.items():
        assert view["table"].rowCount() > 10
        assert view["cards"]["freq"].value_label.text().endswith("MT/s")
    for tier, view in window.pages["optimizer"].views.items():
        assert view["table"].rowCount() > 10
        assert view["cards"]["freq"].value_label.text().endswith("MT/s")
    assert window.pages["optimizer"].print_btn.isEnabled()
    assert window.pages["optimizer"].pdf_btn.isEnabled()
    assert window.pages["calculator"].print_btn.isEnabled()
    assert window.pages["calculator"].pdf_btn.isEnabled()
    # Save plans through the real profile service and verify Profiles page.
    req = CalculatorRequest(memory_type="DDR5", frequency_mts=6000, ic_id="hynix_a_die_16gb_ddr5", dimm_count=2, ranks_per_dimm=2, vendor="Intel", cpu_name="Intel Core i7-13700K", chipset="Intel B760", goal="gaming")
    result = MemoryOptimizer(ctx.calculator).optimize(req, allow_exceed_target=False)
    for plan in result.plans[:2]:
        ctx.profiles.save_plan(plan, hw, name="UI " + plan.tier, source="optimizer")
    ctx.profiles.save_plan(result.plans[2], hw, name="UI third", source="optimizer")
    state.profiles_changed.emit()
    qapp.processEvents()
    profile_page = window.pages["profiles"]
    assert profile_page.table.rowCount() == 3
    assert profile_page.report_print_btn.isEnabled()
    profile_page.table.selectRow(0)
    qapp.processEvents()
    assert "UI " in profile_page.plan_view.toHtml()
    # Select two rows for comparison.
    from PySide6.QtCore import QItemSelectionModel
    profile_page.table.clearSelection()
    profile_page.table.selectionModel().select(profile_page.table.model().index(0, 0), QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows)
    profile_page.table.selectionModel().select(profile_page.table.model().index(1, 0), QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows)
    profile_page._selection_changed()
    assert profile_page.compare_table.rowCount() > 10
    # Visit every page and call its show hook.
    for key in window.page_order:
        window.navigate(key)
        qapp.processEvents()
        window.pages[key].on_show()
        qapp.processEvents()
    # SPD page decoded profiles and hex view.
    spd_page = window.pages["spd"]
    assert spd_page.module_combo.count() == 1 and spd_page.profiles_table.rowCount() >= 3
    assert "0000" in spd_page.hex_view.toPlainText()
    assert spd_page.save_btn.isEnabled() and spd_page.save_all_btn.isEnabled()
    # IC database and board database selections.
    assert window.pages["ics"].table.rowCount() >= 6
    assert window.pages["boards"].table.rowCount() >= 5
    # Stability page must show all six tools and no active process.
    stability_page = window.pages["stability"]
    assert stability_page.tool_combo.count() == 6 and stability_page.active_run_id is None
    # Language switch rebuilds pages and keeps state/data.
    window.navigate("dashboard")
    window._toggle_language()
    qapp.processEvents()
    assert ctx.language == "en" and window.title_label.text() == "System dashboard"
    assert window.pages["optimizer"].result is not None and window.pages["optimizer"].result.plans
    assert window.pages["spd"].module_combo.count() == 1
    assert window.pages["profiles"].table.rowCount() == 3
    # Theme switch.
    window._toggle_theme()
    qapp.processEvents()
    assert ctx.settings.get("theme") == "light"
    for key in window.page_order:
        window.navigate(key)
        qapp.processEvents()
    # English optimizer language flows into plans.
    opt = window.pages["optimizer"]
    assert any("DRAM IC" in n for n in opt.result.notes)
    advice = opt.result.plans[0].stability_advice.lower()
    assert "passes" in advice or "validation" in advice or "extended test" in advice
    # Restore defaults for other tests.
    window._toggle_language()
    window._toggle_theme()
    qapp.processEvents()
    window.close()
    set_language("ru")


def test_gui_settings_and_manual_dialog_construct(app_context, qapp):
    from mtco.gui.dialogs import BoardDialog, ICDialog, ManualHardwareDialog, RecordResultDialog
    from mtco.gui.pages.settings import SettingsPage
    from mtco.gui.state import AppState
    from mtco.gui.workers import TaskRunner

    state = AppState(app_context)
    runner = TaskRunner()
    page = SettingsPage(state, runner)
    page.dll_edit.setText("")
    page._check_status()
    assert "PawnIO" in page.driver_label.text()
    assert page.language_combo.count() == 2 and page.theme.count() == 2

    manual = ManualHardwareDialog(None, None)
    manual.cpu_name.setText("Intel Core i7-13700K")
    manual.board_model.setText("B760M PG Riptide")
    payload = manual.payload()
    assert payload["cpu_name"] == "Intel Core i7-13700K" and payload["memory_type"] in {"DDR3", "DDR4", "DDR5"}
    manual.deleteLater()
    ic = ICDialog(None, None, app_context.ic_db)
    assert ic.timing_table.rowCount() >= 20
    ic.deleteLater()
    board = BoardDialog(None, None)
    board.vendor.setText("TestVendor")
    board.model.setText("TestModel")
    board.id_edit.setText("test-model")
    board.mem_ddr5.setChecked(True)
    board.topology.setText("4 slots")
    board.sources.setPlainText("unit test")
    board._try_accept()
    assert board.result_board is not None and board.result_board.memory_types == ["DDR5"]
    board.deleteLater()
    record = next(iter(app_context.profiles.list()), None)
    dialog = RecordResultDialog(None, profiles=app_context.profiles.list(), tools=app_context.stability.tools())
    result = dialog.result_payload()
    assert result["tool_id"] == "memtest86" and result["passed"] is True
    dialog.deleteLater()

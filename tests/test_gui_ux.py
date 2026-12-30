"""GUI UX integration: shortcuts, high contrast, profile filters/verification."""

from __future__ import annotations

from pathlib import Path

from mtco.core.i18n import set_language
from mtco.core.models import (
    Confidence, CpuInfo, HardwareSnapshot, HardwareSnapshot as Hardware, LiveMemorySnapshot,
    MemoryClockInfo, MemoryModuleInfo, TimingPlan, TimingReadValue,
)
from mtco.gui.theme import apply_theme, stylesheet, tokens
from mtco.timing_engine.definitions import TIMING_BY_KEY


def test_high_contrast_and_font_scale_stylesheet():
    normal = stylesheet("dark")
    high = stylesheet("dark", "high", 100)
    scaled = stylesheet("dark", "normal", 125)
    assert "#38bdf8" in normal and "#ffd60a" in high
    assert "font-size: 18pt" in normal and "font-size: 22.50pt" in scaled
    assert tokens("light", "high")["text"] == "#000000"
    assert tokens("dark", "high")["bg"] == "#000000"


def test_theme_applies_contrast_and_scale(app_context, qapp):
    apply_theme(qapp, "light", contrast="high", font_scale=125)
    assert qapp.styleSheet()
    assert "#0033cc" in qapp.styleSheet()
    normal = stylesheet("light", "normal", 100)
    apply_theme(qapp, "dark", contrast="normal", font_scale=100)
    assert qapp.styleSheet() == normal.replace("#", "#") or "font-size: 10pt" in qapp.styleSheet()
    apply_theme(qapp, "dark")


def test_main_window_shortcuts_and_navigation(app_context, qapp):
    from mtco.gui.main_window import MainWindow

    window = MainWindow(app_context, auto_scan=False)
    try:
        assert len(window._shortcuts) >= 12
        window._navigate_index(0)
        assert window._current_key == window.page_order[0]
        window.show()
        qapp.processEvents()
        window._navigate_index(window.page_order.index("profiles"))
        qapp.processEvents()
        window._focus_search()
        assert window.pages["profiles"].search_edit.hasFocus()
        window._navigate_index(window.page_order.index("catalog"))
        qapp.processEvents()
        window._focus_search()
        assert window.pages["catalog"].cpu_search.hasFocus()
        assert window._current_key == "catalog"
    finally:
        window._force_quit = True
        window.close()


def _hw() -> Hardware:
    return Hardware(
        cpu=CpuInfo(vendor="Intel", name="Test CPU", family=6, model=0x97, platform="LGA1700",
                    memory_types_supported=["DDR5"], memory_channels=2),
        modules=[MemoryModuleInfo(
            index=0, locator="DIMM 0", memory_type="DDR5", configured_speed_mts=6000,
            capacity_gib=24,
        )],
        total_memory_gib=24, used_slots=1, channels_populated=1, topology="1DPC",
    )


def _plan(name: str, frequency: int = 6000) -> TimingPlan:
    return TimingPlan(
        name=name, memory_type="DDR5", frequency_mts=frequency, gear="Gear 1",
        timings={"tCL": 30, "tRCD": 38, "tRP": 38, "tRAS": 96},
        voltages={"VDDQ": 1.35}, risk="low",
    )


def _matching_live() -> LiveMemorySnapshot:
    live = LiveMemorySnapshot(
        clock=MemoryClockInfo(
            effective_mts=6000, memory_type="DDR5", gear="Gear 1", gear_source="test",
            command_rate="2T", source="test live", confidence="high",
        ),
        adapter="test-live", adapter_source="test adapter",
    )
    for key, value in {"tCL": 30, "tRCD": 38, "tRP": 38, "tRAS": 96}.items():
        spec = TIMING_BY_KEY[key]
        live.timings.append(TimingReadValue(
            key=key, label=spec.label_ru, group=spec.group.value, value=value,
            source="test live", confidence="high",
        ))
    return live


def test_profiles_filters_verification_bios_guide_and_xlsx(app_context, qapp, tmp_path):
    from mtco.gui.pages.profiles import ProfilesPage
    from mtco.gui.state import AppState
    from mtco.gui.workers import TaskRunner
    from mtco.report_generator.excel import export_xlsx

    ctx = app_context
    ctx.settings.set("language", "ru")
    set_language("ru")
    hardware = _hw()
    first = ctx.profiles.save_plan(_plan("First profile"), hardware, name="First profile")
    second = ctx.profiles.save_plan(_plan("Second profile", 5600), hardware, name="Second profile")
    state = AppState(ctx)
    state.hardware = hardware
    state.live = _matching_live()
    page = ProfilesPage(state, TaskRunner())
    page.show()
    qapp.processEvents()
    assert page.table.rowCount() == 2
    page.table.selectRow(0)
    qapp.processEvents()
    assert page._current_record().id in {first.id, second.id}

    # favorites and search filter, with the filter persisted in settings.
    ctx.profiles.update_meta(first.id, is_favorite=True)
    page.refresh()
    qapp.processEvents()
    page.favorites_only.setChecked(True)
    assert page.table.rowCount() == 1
    assert page._current_record().id == first.id
    assert ctx.settings.get("profiles_favorites_only") is True
    page.search_edit.setText("no-such-profile")
    assert page.table.rowCount() == 0
    page.search_edit.setText("")
    page.favorites_only.setChecked(False)
    page.refresh()
    qapp.processEvents()
    assert page.table.rowCount() == 2

    # verify the first profile against matching live timings.
    first_record = ctx.profiles.get(first.id)
    page.table.selectRow(next(i for i, r in enumerate(page._records) if r.id == first.id))
    qapp.processEvents()
    page._verify_plan()
    assert page.verify_result is not None
    assert page.verify_result.status == "match"
    assert page.verify_table.rowCount() >= 5
    assert "Совпадает" in page.verify_table.item(0, 3).text() or "Match" in page.verify_table.item(0, 3).text()

    # BIOS guide HTML is self-contained and exports to HTML and PDF.
    guide = page.build_bios_guide_html(first_record)
    assert "BIOS" in guide and "First profile" in guide and "<script" not in guide.lower()
    out_html = page.export_bios_guide_file(first_record, tmp_path / "guide.html", "html")
    out_pdf = page.export_bios_guide_file(first_record, tmp_path / "guide.pdf", "pdf")
    assert out_html.is_file() and "BIOS" in out_html.read_text(encoding="utf-8")
    assert out_pdf.read_bytes().startswith(b"%PDF")

    # data for XLSX includes the selected profiles and live snapshot.
    data = page._build_report_data([first_record])
    workbook = export_xlsx(data, tmp_path / "report.xlsx")
    assert workbook.is_file() and workbook.read_bytes().startswith(b"PK")
    assert ctx.settings.get("profiles_search") is not None
    page.close()


def test_profiles_verify_without_live_marks_unavailable(app_context, qapp):
    from mtco.gui.pages.profiles import ProfilesPage
    from mtco.gui.state import AppState
    from mtco.gui.workers import TaskRunner

    hardware = _hw()
    record = app_context.profiles.save_plan(_plan("No live"), hardware, name="No live")
    state = AppState(app_context)
    state.hardware = hardware
    state.live = None
    page = ProfilesPage(state, TaskRunner())
    page.table.selectRow(0)
    page._verify_plan()
    assert page.verify_result is not None
    assert page.verify_result.status == "unavailable"
    assert all(row.status in {"unavailable", "not_supported"} for row in page.verify_result.rows)
    page.close()

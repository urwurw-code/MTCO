"""SPD page: library tab and kit/QVL cross-reference hints."""

from __future__ import annotations

from spd_factory import make_ddr5_spd

from mtco.core.i18n import set_language
from mtco.core.models import CpuInfo, HardwareSnapshot, MemoryModuleInfo, MotherboardInfo
from mtco.spd_decoder import decode_spd


def test_spd_page_catalog_hints_and_library_tab(app_context, qapp):
    from mtco.gui.pages.spd_reader import SpdReaderPage
    from mtco.gui.state import AppState
    from mtco.gui.workers import TaskRunner

    ctx = app_context
    ctx.settings.set("language", "ru")
    set_language("ru")
    module = decode_spd(make_ddr5_spd(), source="hardware", slot=0, smbus_address=0x50)
    module.part_number = "AX5U6000C3016G-DCLARWH"
    module.module_manufacturer = "ADATA"
    hardware = HardwareSnapshot(
        cpu=CpuInfo(vendor="Intel", name="Test CPU", platform="LGA1700", memory_types_supported=["DDR5"]),
        motherboard=MotherboardInfo(vendor="ASUS", model="ROG STRIX B650-A GAMING WIFI"),
        modules=[MemoryModuleInfo(index=0, locator="DIMM 0", memory_type="DDR5", configured_speed_mts=6000)],
        total_memory_gib=32, used_slots=1, channels_populated=1, topology="1DPC",
    )
    state = AppState(ctx)
    state.hardware = hardware
    page = SpdReaderPage(state, TaskRunner())
    hints = page._catalog_hints_html(module)
    assert "ADATA" in hints and "XPG Lancer" in hints and "6000" in hints
    assert "QVL" in hints and "ROG STRIX B650-A" in hints and "AX5U6000C3016G-DCLARWH" in hints

    state.spd_modules = [module]
    page.refresh()
    assert "Совпадение в каталоге комплектов" in page.summary.toHtml()
    assert "AX5U6000C3016G-DCLARWH" in page.summary.toHtml()

    # The local library displays auto-saved dumps and stays passwordless/local.
    entry = ctx.spd_library.save_module(module)
    page._refresh_library()
    assert entry is not None and page.library_table.rowCount() == 1
    assert page.library_export_btn.isEnabled() and page.library_load_btn.isEnabled()
    page.library_search.setText("no-such-dump")
    assert page.library_table.rowCount() == 0
    page.library_search.setText("ADATA")
    assert page.library_table.rowCount() == 1
    page.close()


def test_spd_page_without_board_explains_qvl_limitation(app_context, qapp):
    from mtco.gui.pages.spd_reader import SpdReaderPage
    from mtco.gui.state import AppState
    from mtco.gui.workers import TaskRunner

    module = decode_spd(make_ddr5_spd(), source="hardware")
    module.part_number = "UNKNOWN-PART-XYZ"
    state = AppState(app_context)
    page = SpdReaderPage(state, TaskRunner())
    hints = page._catalog_hints_html(module)
    assert "Каталог комплектов" in hints
    assert "QVL" in hints and "не определена" in hints
    assert "ASUS ROG" in hints
    page.close()

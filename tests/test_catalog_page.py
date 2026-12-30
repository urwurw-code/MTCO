"""Tests for the hardware catalog page and its kit/QVL dialogs.

The bundled kit/QVL seed files may be empty or absent, so every editable
record used here is created through the repositories in the isolated
``app_context`` fixture.  Tests never open modal file dialogs: the file
helpers are exercised with ``tmp_path`` and dialogs are driven through
``payload`` / ``_try_accept`` with valid input.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from mtco.core.i18n import set_language
from mtco.gui.pages.catalog import CatalogPage
from mtco.gui.state import AppState
from mtco.gui.workers import TaskRunner
from mtco.memory_kits import MemoryKit, validate_kit
from mtco.qvl import QvlRecord, validate_qvl


@pytest.fixture(autouse=True)
def _force_russian_language(app_context):
    app_context.settings.set("language", "ru")
    set_language("ru")
    yield
    set_language("ru")


def _make_page(ctx):
    state = AppState(ctx)
    runner = TaskRunner()
    return state, runner, CatalogPage(state, runner)


def _ensure_cpu(ctx) -> None:
    """Add a synthetic CPU when the bundled CPU seed is empty or absent."""
    if ctx.cpu_db.all():
        return
    from mtco.cpu_database import CpuCatalogEntry

    ctx.cpu_db._seed.append(CpuCatalogEntry(
        id="ut-cpu-0001",
        vendor="UT CPU Vendor",
        name="UT CPU Model 9000",
        match_regex="UT CPU Model",
        family="UT Family",
        platform="UT-SOCKET",
        memory_types=["DDR5"],
        memory_channels=2,
        max_memory_mts={"DDR5": 6000},
        cores=8,
        threads=16,
        release_year=2025,
        notes_ru="Примечание CPU",
        notes_en="CPU note",
        sources=["https://example.invalid/ut-cpu"],
        data_confidence="medium",
    ))


def _ensure_boards(ctx, count: int = 2) -> list:
    """Return at least ``count`` boards, creating user boards if the seed is empty."""
    from mtco.motherboard_database import MotherboardRecord

    boards = list(ctx.board_db.all())
    for index in range(len(boards), count):
        number = index + 1
        ctx.board_db.upsert(MotherboardRecord(
            id=f"ut-board-{number}",
            vendor=f"UT BoardVendor{number}",
            model=f"UT-BOARD-{number}",
            chipset="UT Chipset",
            memory_types=["DDR5"],
            dimm_slots=4,
            ranks_per_channel_max=2,
            platform_profile="",
            notes_ru="",
            notes_en="",
            bios_notes="",
            sources=["https://example.invalid/ut-board"],
        ))
        boards = list(ctx.board_db.all())
    return boards


def _make_kit(kit_id: str, **overrides: Any) -> MemoryKit:
    values: dict[str, Any] = {
        "id": kit_id,
        "vendor": "UT Vendor",
        "family": "UT Family",
        "part_number": kit_id.upper(),
        "memory_type": "DDR5",
        "kit_capacity_gb": 32.0,
        "module_capacity_gb": 16.0,
        "module_count": 2,
        "rated_mts": 6000,
        "timings": {"tCL": 30, "tRCD": 38, "tRP": 38, "tRAS": 96},
        "voltage_v": 1.35,
        "profile": "EXPO",
        "rank_per_module": 1,
        "ecc": False,
        "ic_vendor": "UT IC",
        "ic_family": "UT Die",
        "ic_confidence": "medium",
        "notes_ru": "Тестовое примечание по комплекту",
        "notes_en": "Test kit note",
        "sources": ["https://example.invalid/ut-kit"],
        "user_defined": True,
    }
    values.update(overrides)
    return MemoryKit(**values)


def _make_qvl(record_id: str, board_id: str, **overrides: Any) -> QvlRecord:
    values: dict[str, Any] = {
        "id": record_id,
        "board_id": board_id,
        "vendor": "UT Modules",
        "part_number": record_id.upper(),
        "configuration": "2 x 24 GB",
        "rated_mts": 6800,
        "kit_id": "",
        "source": "https://example.invalid/ut-qvl",
        "notes_ru": "Тестовое примечание QVL",
        "notes_en": "Test QVL note",
        "user_defined": True,
    }
    values.update(overrides)
    return QvlRecord(**values)


def test_catalog_page_tabs_tables_and_empty_states(app_context, qapp):
    from PySide6.QtWidgets import QTabWidget

    ctx = app_context
    _ensure_cpu(ctx)
    _ensure_boards(ctx)
    state, runner, page = _make_page(ctx)
    page.resize(1480, 940)
    qapp.processEvents()

    assert page.page_key == "catalog"
    assert page.title_ru == "Каталог оборудования"
    assert page.title_en == "Hardware catalog"
    assert page.subtitle_ru and page.subtitle_en
    assert isinstance(page.tabs, QTabWidget)
    assert page.tabs.count() == 3
    assert [page.tabs.tabText(index) for index in range(3)] == ["CPU", "Комплекты памяти", "QVL"]
    assert page.cpu_table.columnCount() == 8
    assert page.kits_table.columnCount() == 9
    assert page.qvl_table.columnCount() == 7
    assert page.kits_type_filter.itemText(0) == "Все типы"
    assert [page.kits_type_filter.itemData(index) for index in range(1, 4)] == ["DDR5", "DDR4", "DDR3"]
    assert page.qvl_board_filter.itemText(0) == "Все платы"
    assert page.qvl_board_filter.count() == len(ctx.board_db.all()) + 1

    cpu_total = len(ctx.cpu_db.all())
    assert page.cpu_table.rowCount() == cpu_total
    assert page.cpu_detail.toPlainText().strip()
    first_cpu = page._cpu_filtered[0]
    assert page.cpu_table.item(0, 0).text() == first_cpu.vendor
    assert page.cpu_table.item(0, 1).text() == first_cpu.name

    # CPU search covers vendor/name/platform/family; a miss clears the table.
    page.cpu_search.setText("zzzz-no-such-cpu")
    qapp.processEvents()
    assert page.cpu_table.rowCount() == 0
    assert "Ничего не найдено" in page.cpu_detail.toPlainText()
    page.cpu_search.setText(first_cpu.family.lower())
    qapp.processEvents()
    assert first_cpu.id in {entry.id for entry in page._cpu_filtered}
    page.cpu_search.setText("")
    qapp.processEvents()
    assert page.cpu_table.rowCount() == cpu_total

    # Empty kit/QVL seeds and an empty user DB: the page must not crash.
    ctx.kit_db._seed.clear()
    ctx.qvl_db._seed.clear()
    page.refresh()
    qapp.processEvents()
    assert page.kits_table.rowCount() == 0
    assert page.qvl_table.rowCount() == 0
    assert "пуст" in page.kits_detail.toPlainText().lower()
    assert "QVL-каталог пуст" in page.qvl_detail.toPlainText()
    assert not page.kits_edit_btn.isEnabled() and not page.kits_delete_btn.isEnabled()
    assert not page.qvl_edit_btn.isEnabled() and not page.qvl_delete_btn.isEnabled()
    assert page.kits_add_btn.isEnabled() and page.qvl_add_btn.isEnabled()

    # Empty CPU database.
    ctx.cpu_db._seed.clear()
    page.refresh_cpu()
    assert page.cpu_table.rowCount() == 0
    assert "Каталог CPU пуст" in page.cpu_detail.toPlainText()


def test_kit_tab_search_type_filter_details_and_signal_refresh(app_context, qapp):
    ctx = app_context
    first = _make_kit(
        "ut-kit-ddr5", vendor="ZetaVendor", family="UtFamily",
        part_number="UT-DDR5-32G", memory_type="DDR5", ic_vendor="UtUniqueIC",
    )
    second = _make_kit(
        "ut-kit-ddr4", vendor="AlphaVendor", family="OtherFamily",
        part_number="UT-DDR4-16G", memory_type="DDR4", kit_capacity_gb=16.0,
        module_capacity_gb=8.0, rated_mts=3600, timings={"CL": 18, "tRCD": 22},
        ic_vendor="AnotherIC",
    )
    ctx.kit_db.upsert(first)
    ctx.kit_db.upsert(second)
    state, runner, page = _make_page(ctx)

    ids = [kit.id for kit in page._kits_filtered]
    assert {"ut-kit-ddr5", "ut-kit-ddr4"} <= set(ids)
    assert page.kits_table.rowCount() == len(ctx.kit_db.all())

    # Memory-type filter.
    page.kits_type_filter.setCurrentIndex(page.kits_type_filter.findData("DDR4"))
    qapp.processEvents()
    assert page._kits_filtered
    assert all(kit.memory_type == "DDR4" for kit in page._kits_filtered)
    assert "ut-kit-ddr4" in {kit.id for kit in page._kits_filtered}
    assert "ut-kit-ddr5" not in {kit.id for kit in page._kits_filtered}
    assert page.kits_table.rowCount() == len(page._kits_filtered)

    # Search by IC vendor.
    page.kits_type_filter.setCurrentIndex(0)
    page.kits_search.setText("UtUniqueIC")
    qapp.processEvents()
    assert [kit.id for kit in page._kits_filtered] == ["ut-kit-ddr5"]
    assert page.kits_table.rowCount() == 1
    detail = page.kits_detail.toPlainText()
    assert "ZetaVendor" in detail and "UT-DDR5-32G" in detail and "UtFamily" in detail
    assert "IC-гипотеза" in detail and "UtUniqueIC" in detail and "Средняя" in detail
    assert "Тестовое примечание по комплекту" in detail
    assert "https://example.invalid/ut-kit" in detail
    row = 0
    assert page.kits_table.item(row, 4).text() == "32"  # kit capacity, GB
    assert page.kits_table.item(row, 6).text() == "6000"
    assert page.kits_table.item(row, 7).text() == "30"  # tCL
    assert page.kits_table.item(row, 8).text() == "1.35"

    page.kits_search.setText("no-such-kit-zzz")
    qapp.processEvents()
    assert page.kits_table.rowCount() == 0
    assert "Ничего не найдено" in page.kits_detail.toPlainText()
    assert not page.kits_edit_btn.isEnabled() and not page.kits_delete_btn.isEnabled()

    # Searching by part number and clearing.
    page.kits_search.setText("UT-DDR4-16G")
    qapp.processEvents()
    assert [kit.id for kit in page._kits_filtered] == ["ut-kit-ddr4"]
    page.kits_search.setText("")
    qapp.processEvents()

    # A user record inserted elsewhere and announced via the shared signal is
    # picked up by the page.
    before = page.kits_table.rowCount()
    third = _make_kit("ut-kit-third", vendor="BetaVendor", part_number="UT-THIRD")
    ctx.kit_db.upsert(third)
    state.databases_changed.emit()
    qapp.processEvents()
    assert page.kits_table.rowCount() == before + 1
    assert "ut-kit-third" in {kit.id for kit in page._kits_filtered}

    # Selecting a row updates the detail panel.
    row = next(index for index, kit in enumerate(page._kits_filtered) if kit.id == "ut-kit-ddr4")
    page.kits_table.selectRow(row)
    qapp.processEvents()
    detail = page.kits_detail.toPlainText()
    assert "AlphaVendor" in detail and "UT-DDR4-16G" in detail
    assert "18" in detail  # CL from the timings dict


def test_kit_dialog_payload_validation_and_save(app_context, qapp):
    from mtco.gui.catalog_dialogs import KitDialog

    ctx = app_context
    state, runner, page = _make_page(ctx)
    initial = len(ctx.kit_db.all())
    emitted: list[bool] = []
    state.databases_changed.connect(lambda: emitted.append(True))

    dialog = KitDialog(None, None, kit_db=ctx.kit_db)
    dialog.populate(None)
    payload = dialog.payload()
    assert payload["id"] == "" and payload["vendor"] == "" and payload["part_number"] == ""
    assert payload["memory_type"] == "DDR5"
    assert payload["module_count"] == 2 and payload["kit_capacity_gb"] == 32.0
    assert payload["module_capacity_gb"] == 16.0
    assert payload["timings"] == {}
    assert payload["voltage_v"] is None and payload["rank_per_module"] is None
    assert payload["ic_confidence"] == "unknown"
    assert payload["user_defined"] is True
    with pytest.raises(ValueError):
        dialog.parse_timings("tCL=abc")
    assert dialog.parse_timings("tCL=30; tRCD:38, tRP=38\n tRAS=96") == {
        "tCL": 30, "tRCD": 38, "tRP": 38, "tRAS": 96,
    }

    dialog.vendor.setText("TestVendor")
    dialog.family.setText("TestFamily")
    dialog.part_number.setText("DLG-KIT-32G")
    dialog.kit_capacity.setValue(64.0)
    assert dialog.payload()["module_capacity_gb"] == 32.0  # auto-synced from 64 / 2
    dialog.kit_capacity.setValue(32.0)
    dialog.module_count.setValue(2)
    assert dialog.payload()["module_capacity_gb"] == 16.0
    dialog.rated_mts.setValue(6000)
    dialog.timings_edit.setText("tCL=30, tRCD=38, tRP=38, tRAS=96")
    dialog.voltage.setValue(1.35)
    dialog.profile.setText("EXPO")
    dialog.rank_per_module.setValue(1)
    dialog.ic_vendor.setText("TestIC")
    dialog.ic_family.setText("TestDie")
    dialog.sources.setPlainText("https://example.invalid/dlg-kit\nsecond source")
    dialog.notes_ru.setPlainText("Примечание диалога")
    payload = dialog.payload()
    assert payload["kit_capacity_gb"] == 32.0 and payload["module_capacity_gb"] == 16.0
    assert payload["rated_mts"] == 6000 and payload["voltage_v"] == pytest.approx(1.35)
    assert payload["timings"]["tCL"] == 30 and payload["timings"]["tRAS"] == 96
    assert payload["sources"] == ["https://example.invalid/dlg-kit", "second source"]
    assert payload["ic_vendor"] == "TestIC" and payload["ic_family"] == "TestDie"
    assert payload["profile"] == "EXPO" and payload["rank_per_module"] == 1

    dialog._try_accept()
    assert dialog.result_kit is not None
    result = dialog.result_kit
    assert result.id == "testvendor-dlg-kit-32g"
    assert dialog.id_edit.text() == result.id
    assert result.user_defined is True and result.vendor == "TestVendor"
    assert result.module_count == 2 and result.module_capacity_gb == 16.0
    assert result.timings == {"tCL": 30, "tRCD": 38, "tRP": 38, "tRAS": 96}
    assert result.sources == ["https://example.invalid/dlg-kit", "second source"]
    assert validate_kit(result) == []

    # populate() round-trips every editable field.
    reopened = KitDialog(None, result, kit_db=ctx.kit_db)
    roundtrip = reopened.payload()
    assert roundtrip["id"] == result.id
    assert roundtrip["vendor"] == result.vendor and roundtrip["family"] == result.family
    assert roundtrip["kit_capacity_gb"] == result.kit_capacity_gb
    assert roundtrip["module_capacity_gb"] == result.module_capacity_gb
    assert roundtrip["module_count"] == result.module_count
    assert roundtrip["rated_mts"] == result.rated_mts
    assert roundtrip["timings"] == result.timings
    assert roundtrip["voltage_v"] == pytest.approx(result.voltage_v)
    assert roundtrip["sources"] == result.sources
    assert roundtrip["ic_confidence"] == result.ic_confidence
    reopened.populate(None)
    reset = reopened.payload()
    assert reset["id"] == "" and reset["vendor"] == "" and reset["notes_ru"] == ""
    assert reset["memory_type"] == "DDR5" and reset["module_count"] == 2

    # Saving through the page inserts the record, refreshes and emits.
    page._save_kit(result)
    qapp.processEvents()
    stored = ctx.kit_db.get(result.id)
    assert stored is not None and stored.user_defined is True
    assert len(ctx.kit_db.all()) == initial + 1
    assert emitted, "databases_changed must be emitted after saving a kit"
    assert result.id in {kit.id for kit in page._kits_filtered}
    assert page.kits_banner.text()


def test_kit_seed_copy_delete_and_import_export(app_context, qapp, tmp_path, monkeypatch):
    ctx = app_context
    seed = _make_kit(
        "ut-seed-kit-0001", vendor="UT SeedVendor", part_number="UT-SEED-KIT",
        sources=["https://example.invalid/seed-kit"], user_defined=False,
    )
    ctx.kit_db._seed.append(seed)
    user = _make_kit("ut-kit-user-0001", vendor="UT UserVendor", part_number="UT-USER-KIT")
    ctx.kit_db.upsert(user)
    state, runner, page = _make_page(ctx)

    # Editing a bundled kit yields a user copy with a new _user ID.
    row = next(index for index, kit in enumerate(page._kits_filtered) if kit.id == seed.id)
    page.kits_table.selectRow(row)
    qapp.processEvents()
    working = page._kit_for_edit(page._kits_filtered[row])
    assert working.id == "ut-seed-kit-0001_user"
    assert working.user_defined is True
    assert working.vendor == seed.vendor and working.part_number == seed.part_number
    assert working.timings == seed.timings and working.sources == seed.sources
    page._save_kit(working)
    qapp.processEvents()
    saved = ctx.kit_db.get(working.id)
    assert saved is not None and saved.user_defined is True
    assert seed.id in {kit.id for kit in ctx.kit_db.all()}
    assert len(ctx.kit_db.all()) >= 3

    # A second copy gets a unique ID that still carries the _user marker.
    second = page._kit_for_edit(ctx.kit_db.get(seed.id))
    assert second.id == "ut-seed-kit-0001_user2"
    assert second.user_defined is True

    # Bundled records cannot be deleted via the repository...
    with pytest.raises(ValueError):
        ctx.kit_db.delete(seed.id)

    # ...and the page refuses with an explanation instead of deleting.
    info_calls: list[tuple] = []
    monkeypatch.setattr(page, "_confirm", lambda *args, **kwargs: True)
    monkeypatch.setattr(page, "info", lambda *args, **kwargs: info_calls.append(args))
    page.refresh_kits()
    row = next(index for index, kit in enumerate(page._kits_filtered) if kit.id == seed.id)
    page.kits_table.selectRow(row)
    qapp.processEvents()
    page._delete_kit()
    assert info_calls and ctx.kit_db.get(seed.id) is not None

    # The user copy can be deleted through the page.
    row = next(index for index, kit in enumerate(page._kits_filtered) if kit.id == working.id)
    page.kits_table.selectRow(row)
    qapp.processEvents()
    page._delete_kit()
    assert ctx.kit_db.get(working.id) is None
    assert ctx.kit_db.get(seed.id) is not None
    assert ctx.kit_db.get(user.id) is not None

    # Export writes UTF-8 JSON from export_payload().
    page.refresh_kits()
    export_path = tmp_path / "kits-export.json"
    count = page.export_kits_file(export_path)
    assert count == len(ctx.kit_db.all())
    text = export_path.read_text(encoding="utf-8")
    exported = json.loads(text)
    assert exported["schema"] == "mtco.memory-kits/1"
    assert {item["id"] for item in exported["records"]} >= {seed.id, user.id}
    assert "Тестовое примечание по комплекту" in text  # ensure_ascii=False, UTF-8

    # Import accepts an object with records and refreshes the table.
    incoming = _make_kit(
        "ut-kit-imported-0001", vendor="ИмпортВендор", part_number="UT-IMPORTED",
        notes_ru="Привет из импорта",
    )
    import_path = tmp_path / "kits-import.json"
    import_path.write_text(
        json.dumps({"records": [incoming.to_dict()]}, ensure_ascii=False), encoding="utf-8",
    )
    page.kits_search.setText("")
    page.kits_type_filter.setCurrentIndex(0)
    imported = page.import_kits_file(import_path)
    assert imported == 1
    stored = ctx.kit_db.get("ut-kit-imported-0001")
    assert stored is not None and stored.user_defined is True and stored.vendor == "ИмпортВендор"
    assert "ut-kit-imported-0001" in {kit.id for kit in page._kits_filtered}

    # The repository maps an imported bundled ID to a new _user record.
    seed_payload = tmp_path / "kits-seed-import.json"
    seed_payload.write_text(
        json.dumps({"records": [seed.to_dict()]}, ensure_ascii=False), encoding="utf-8",
    )
    assert page.import_kits_file(seed_payload) == 1
    assert ctx.kit_db.get(seed.id + "_user") is not None
    assert ctx.kit_db.get(seed.id) is not None

    # Invalid payloads raise ValueError (handlers turn them into error dialogs).
    bad = tmp_path / "kits-bad.json"
    bad.write_text(json.dumps([1, 2, 3]), encoding="utf-8")
    with pytest.raises(ValueError):
        page.import_kits_file(bad)
    missing_records = tmp_path / "kits-no-records.json"
    missing_records.write_text(json.dumps({"schema": "mtco.memory-kits/1"}), encoding="utf-8")
    with pytest.raises(ValueError):
        page.import_kits_file(missing_records)


def test_qvl_tab_filters_detail_and_dialog(app_context, qapp):
    from mtco.gui.catalog_dialogs import QvlDialog

    ctx = app_context
    boards = _ensure_boards(ctx)
    assert len(boards) >= 2
    board, other_board = boards[0], boards[1]

    kit = _make_kit("ut-qvl-kit-0001", vendor="UT KitVendor", part_number="UT-QVL-KIT")
    ctx.kit_db.upsert(kit)
    record = _make_qvl(
        "ut-qvl-0001", board.id, vendor="UT Modules", part_number="UT-QVL-MOD-6800",
        configuration="2 x 24 GB", rated_mts=6800, kit_id=kit.id,
        source="https://example.invalid/qvl-record",
        notes_ru="QVL примечание", notes_en="QVL note",
    )
    ctx.qvl_db.upsert(record)
    state, runner, page = _make_page(ctx)

    assert page.qvl_board_filter.itemText(0) == "Все платы"
    board_items = {page.qvl_board_filter.itemData(index) for index in range(page.qvl_board_filter.count())}
    assert {"", board.id, other_board.id} <= board_items
    assert record.id in {item.id for item in page._qvl_filtered}

    row = next(index for index, item in enumerate(page._qvl_filtered) if item.id == record.id)
    page.qvl_table.selectRow(row)
    qapp.processEvents()
    detail = page.qvl_detail.toPlainText()
    assert "UT Modules" in detail and "UT-QVL-MOD-6800" in detail
    assert "2 x 24 GB" in detail and "6800 MT/s" in detail
    assert "UT KitVendor" in detail and "https://example.invalid/qvl-record" in detail
    assert "QVL примечание" in detail
    assert page.qvl_table.item(row, 1).text() == "UT Modules"
    assert page.qvl_table.item(row, 3).text() == "2 x 24 GB"
    assert page.qvl_table.item(row, 4).text() == "6800"
    assert page.qvl_table.item(row, 5).text() == kit.id

    # Search by source and by part number.
    page.qvl_search.setText("example.invalid/qvl-record")
    qapp.processEvents()
    assert record.id in {item.id for item in page._qvl_filtered}
    assert all("example.invalid/qvl-record" in item.source for item in page._qvl_filtered)
    page.qvl_search.setText("ut-qvl-mod-6800")
    qapp.processEvents()
    assert [item.id for item in page._qvl_filtered] == [record.id]
    page.qvl_search.setText("no-such-qvl-zzz")
    qapp.processEvents()
    assert page.qvl_table.rowCount() == 0
    assert "Ничего не найдено" in page.qvl_detail.toPlainText()
    page.qvl_search.setText("")
    qapp.processEvents()

    # Board filter.
    page.qvl_board_filter.setCurrentIndex(page.qvl_board_filter.findData(board.id))
    qapp.processEvents()
    assert page._qvl_filtered and all(item.board_id == board.id for item in page._qvl_filtered)
    assert record.id in {item.id for item in page._qvl_filtered}
    page.qvl_board_filter.setCurrentIndex(0)
    qapp.processEvents()

    # A board without any QVL records produces an empty-state detail.
    record_boards = {item.board_id for item in ctx.qvl_db.all()}
    empty_board = next((item for item in boards if item.id not in record_boards), None)
    if empty_board is not None:
        page.qvl_board_filter.setCurrentIndex(page.qvl_board_filter.findData(empty_board.id))
        qapp.processEvents()
        assert page.qvl_table.rowCount() == 0
        assert "Ничего не найдено" in page.qvl_detail.toPlainText()
        page.qvl_board_filter.setCurrentIndex(0)
        qapp.processEvents()

    # Dialog: board from the reference DB, kit optional, auto ID, round-trip.
    dialog = QvlDialog(None, None, qvl_db=ctx.qvl_db, board_db=ctx.board_db, kit_db=ctx.kit_db)
    assert dialog.board_combo.count() == len(boards) + 1
    assert dialog.board_combo.itemText(0) == "— выберите плату —"
    dialog.board_combo.setCurrentIndex(dialog.board_combo.findData(board.id))
    kit_index = dialog.kit_combo.findData(kit.id)
    assert kit_index >= 0
    dialog.kit_combo.setCurrentIndex(kit_index)
    payload = dialog.payload()
    assert payload["board_id"] == board.id and payload["kit_id"] == kit.id
    assert payload["vendor"] == kit.vendor and payload["part_number"] == kit.part_number
    assert payload["configuration"] == "2 x 16 GB"
    assert payload["rated_mts"] == 6000
    dialog.vendor.setText("UT DialogVendor")
    dialog.part_number.setText("UT-DLG-7000")
    dialog.configuration.setText("2 x 16 GB")
    dialog.rated_mts.setValue(7000)
    dialog.source.setText("https://example.invalid/qvl-dialog")
    dialog.notes_ru.setPlainText("Диалог QVL")
    assert dialog.kit_combo.currentData() == kit.id
    dialog._try_accept()
    assert dialog.result_record is not None
    candidate = dialog.result_record
    assert candidate.id.startswith("qvl-") and candidate.id.endswith("-ut-dlg-7000")
    assert dialog.id_edit.text() == candidate.id
    assert candidate.user_defined is True and candidate.kit_id == kit.id
    assert candidate.vendor == "UT DialogVendor" and candidate.rated_mts == 7000
    assert validate_qvl(candidate) == []

    # A record without a linked kit is valid as well.
    plain = QvlDialog(None, None, qvl_db=ctx.qvl_db, board_db=ctx.board_db, kit_db=ctx.kit_db)
    plain.board_combo.setCurrentIndex(plain.board_combo.findData(other_board.id))
    plain.vendor.setText("UT PlainVendor")
    plain.part_number.setText("UT-PLAIN-1")
    plain.source.setText("https://example.invalid/qvl-plain")
    plain._try_accept()
    assert plain.result_record is not None and plain.result_record.kit_id == ""
    assert plain.result_record.board_id == other_board.id
    assert validate_qvl(plain.result_record) == []

    # Dialogs also construct without databases (empty-state forms).
    empty = QvlDialog(None, None)
    assert empty.board_combo.count() == 1 and empty.kit_combo.count() == 1
    assert empty.payload()["board_id"] == "" and empty.payload()["kit_id"] == ""

    reopened = QvlDialog(
        None, candidate, qvl_db=ctx.qvl_db, board_db=ctx.board_db, kit_db=ctx.kit_db,
    )
    roundtrip = reopened.payload()
    assert roundtrip["id"] == candidate.id and roundtrip["board_id"] == candidate.board_id
    assert roundtrip["kit_id"] == candidate.kit_id and roundtrip["source"] == candidate.source
    assert roundtrip["configuration"] == candidate.configuration
    assert roundtrip["rated_mts"] == candidate.rated_mts
    assert roundtrip["notes_ru"] == candidate.notes_ru
    reopened.populate(None)
    reset = reopened.payload()
    assert reset["id"] == "" and reset["board_id"] == "" and reset["kit_id"] == ""

    # Saving through the page inserts, refreshes and emits.
    emitted: list[bool] = []
    state.databases_changed.connect(lambda: emitted.append(True))
    page._save_qvl(candidate)
    qapp.processEvents()
    assert ctx.qvl_db.get(candidate.id) is not None
    assert emitted, "databases_changed must be emitted after saving a QVL record"
    assert candidate.id in {item.id for item in page._qvl_filtered}
    assert page.qvl_banner.text()
    page._save_qvl(plain.result_record)
    assert ctx.qvl_db.get(plain.result_record.id) is not None


def test_qvl_seed_copy_delete_and_import_export(app_context, qapp, tmp_path, monkeypatch):
    ctx = app_context
    board = _ensure_boards(ctx, 1)[0]
    seed = _make_qvl(
        "ut-seed-qvl-0001", board.id, vendor="UT SeedVendor", part_number="UT-SEED-QVL",
        source="https://example.invalid/seed-qvl", user_defined=False,
    )
    ctx.qvl_db._seed.append(seed)
    other = _make_qvl(
        "ut-qvl-other-0001", board.id, vendor="UT OtherVendor", part_number="UT-OTHER-QVL",
        source="https://example.invalid/other-qvl",
    )
    ctx.qvl_db.upsert(other)
    state, runner, page = _make_page(ctx)

    row = next(index for index, item in enumerate(page._qvl_filtered) if item.id == seed.id)
    page.qvl_table.selectRow(row)
    qapp.processEvents()
    working = page._qvl_for_edit(page._qvl_filtered[row])
    assert working.id == "ut-seed-qvl-0001_user"
    assert working.user_defined is True
    assert working.board_id == seed.board_id and working.vendor == seed.vendor
    assert working.source == seed.source and working.notes_ru == seed.notes_ru
    page._save_qvl(working)
    qapp.processEvents()
    assert ctx.qvl_db.get(working.id) is not None
    assert seed.id in {item.id for item in ctx.qvl_db.all()}
    second = page._qvl_for_edit(ctx.qvl_db.get(seed.id))
    assert second.id == "ut-seed-qvl-0001_user2"
    assert second.user_defined is True
    with pytest.raises(ValueError):
        ctx.qvl_db.delete(seed.id)

    # Deleting a bundled record is refused by the page; a user record is removed.
    info_calls: list[tuple] = []
    monkeypatch.setattr(page, "_confirm", lambda *args, **kwargs: True)
    monkeypatch.setattr(page, "info", lambda *args, **kwargs: info_calls.append(args))
    page.refresh_qvl()
    row = next(index for index, item in enumerate(page._qvl_filtered) if item.id == seed.id)
    page.qvl_table.selectRow(row)
    qapp.processEvents()
    page._delete_qvl()
    assert info_calls and ctx.qvl_db.get(seed.id) is not None
    row = next(index for index, item in enumerate(page._qvl_filtered) if item.id == other.id)
    page.qvl_table.selectRow(row)
    qapp.processEvents()
    page._delete_qvl()
    assert ctx.qvl_db.get(other.id) is None
    assert ctx.qvl_db.get(seed.id) is not None

    # Export.
    page.refresh_qvl()
    export_path = tmp_path / "qvl-export.json"
    count = page.export_qvl_file(export_path)
    assert count == len(ctx.qvl_db.all())
    text = export_path.read_text(encoding="utf-8")
    exported = json.loads(text)
    assert exported["schema"] == "mtco.qvl/1"
    assert {item["id"] for item in exported["records"]} >= {seed.id, working.id}
    assert "Тестовое примечание QVL" in text  # ensure_ascii=False, UTF-8

    # Import.
    incoming = _make_qvl(
        "ut-qvl-imported-0001", board.id, vendor="ИмпортМодули",
        part_number="UT-IMPORTED-QVL", source="https://example.invalid/imported-qvl",
    )
    import_path = tmp_path / "qvl-import.json"
    import_path.write_text(
        json.dumps({"records": [incoming.to_dict()]}, ensure_ascii=False), encoding="utf-8",
    )
    page.qvl_search.setText("")
    page.qvl_board_filter.setCurrentIndex(0)
    assert page.import_qvl_file(import_path) == 1
    stored = ctx.qvl_db.get("ut-qvl-imported-0001")
    assert stored is not None and stored.user_defined is True and stored.vendor == "ИмпортМодули"
    assert "ut-qvl-imported-0001" in {item.id for item in page._qvl_filtered}

    seed_payload = tmp_path / "qvl-seed-import.json"
    seed_payload.write_text(
        json.dumps({"records": [seed.to_dict()]}, ensure_ascii=False), encoding="utf-8",
    )
    assert page.import_qvl_file(seed_payload) == 1
    assert ctx.qvl_db.get(seed.id + "_user") is not None
    assert ctx.qvl_db.get(seed.id) is not None

    bad = tmp_path / "qvl-bad.json"
    bad.write_text(json.dumps({"records": "not-a-list"}), encoding="utf-8")
    with pytest.raises(ValueError):
        page.import_qvl_file(bad)

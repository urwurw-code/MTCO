"""Hardware catalog page: CPU reference, memory kits and QVL records."""

from __future__ import annotations

import copy
import html
import json
import re
from pathlib import Path
from typing import Any, Iterable, Sequence

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTabWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from mtco.cpu_database import CpuCatalogEntry
from mtco.gui.catalog_dialogs import KitDialog, QvlDialog
from mtco.gui.formatting import confidence_label, fmt
from mtco.gui.pages.base import BasePage
from mtco.gui.state import AppState
from mtco.gui.widgets import Banner, fill_table, make_table, small_label
from mtco.gui.workers import TaskRunner
from mtco.memory_kits import MemoryKit, validate_kit
from mtco.qvl import QvlRecord, validate_qvl

_URL_PATTERN = re.compile(r"^https?://", re.IGNORECASE)
_DETAIL_STYLE = "QTextBrowser { border: 1px solid palette(mid); border-radius: 8px; padding: 12px; }"


class CatalogPage(BasePage):
    """Read-only CPU catalog plus editable memory kits and QVL records.

    Bundled kits/QVL records are never overwritten or deleted from the GUI:
    editing one opens a user copy with a new ``_user`` ID, exactly like the
    other database pages.  Every successful change emits
    ``state.databases_changed``.
    """

    page_key = "catalog"
    title_ru = "Каталог оборудования"
    title_en = "Hardware catalog"
    subtitle_ru = "Справочник CPU, комплектов памяти и QVL: поиск, фильтры и локальные пользовательские записи"
    subtitle_en = "CPU reference, memory kits and QVL: search, filters and local user records"

    def __init__(self, state: AppState, runner: TaskRunner, parent: QWidget | None = None) -> None:
        super().__init__(state, runner, parent)
        self._cpu_filtered: list[CpuCatalogEntry] = []
        self._kits_filtered: list[MemoryKit] = []
        self._qvl_filtered: list[QvlRecord] = []
        self._qvl_board_labels: dict[str, str] = {}
        self._qvl_board_items: list[tuple[str, str]] = []

        self.tabs = QTabWidget()
        self.cpu_tab = self._build_cpu_tab()
        self.kits_tab = self._build_kits_tab()
        self.qvl_tab = self._build_qvl_tab()
        self.tabs.addTab(self.cpu_tab, "CPU")
        self.tabs.addTab(self.kits_tab, self.t("Комплекты памяти", "Memory kits"))
        self.tabs.addTab(self.qvl_tab, "QVL")
        self.root.addWidget(self.tabs, 1)

        self.state.databases_changed.connect(self.refresh)
        self.refresh()

    # ------------------------------------------------------------ tab builders
    def _build_cpu_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)

        top = QHBoxLayout()
        self.cpu_search = QLineEdit()
        self.cpu_search.setClearButtonEnabled(True)
        self.cpu_search.setPlaceholderText(self.t(
            "Поиск по вендору, имени, платформе, семейству…",
            "Search vendor, name, platform, family…",
        ))
        self.cpu_search.textChanged.connect(lambda _text="": self.refresh_cpu())
        self.cpu_hint = small_label("")
        top.addWidget(self.cpu_search, 1)
        top.addWidget(self.cpu_hint)
        layout.addLayout(top)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        self.cpu_table = make_table(
            [
                self.t("Вендор", "Vendor"),
                self.t("Модель", "Model"),
                self.t("Платформа", "Platform"),
                self.t("Память", "Memory"),
                self.t("Каналы", "Channels"),
                self.t("Макс. JEDEC, MT/s", "Max JEDEC, MT/s"),
                self.t("Ядра / потоки", "Cores / threads"),
                self.t("Год", "Year"),
            ],
            min_height=420,
        )
        self.cpu_table.itemSelectionChanged.connect(self._show_cpu_selected)
        splitter.addWidget(self.cpu_table)
        self.cpu_detail = QTextBrowser()
        self.cpu_detail.setStyleSheet(_DETAIL_STYLE)
        self.cpu_detail.setOpenExternalLinks(True)
        splitter.addWidget(self.cpu_detail)
        splitter.setSizes([840, 400])
        layout.addWidget(splitter, 1)
        return tab

    def _build_kits_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)

        top = QHBoxLayout()
        self.kits_search = QLineEdit()
        self.kits_search.setClearButtonEnabled(True)
        self.kits_search.setPlaceholderText(self.t(
            "Поиск по вендору, семейству, part number, IC…",
            "Search vendor, family, part number, IC…",
        ))
        self.kits_search.textChanged.connect(lambda _text="": self.refresh_kits())
        self.kits_type_filter = QComboBox()
        self.kits_type_filter.addItem(self.t("Все типы", "All types"), "")
        for memory_type in ("DDR5", "DDR4", "DDR3"):
            self.kits_type_filter.addItem(memory_type, memory_type)
        self.kits_type_filter.currentIndexChanged.connect(lambda _index=0: self.refresh_kits())
        self.kits_count_label = small_label("")
        top.addWidget(self.kits_search, 1)
        top.addWidget(self.kits_type_filter)
        top.addWidget(self.kits_count_label)
        layout.addLayout(top)

        buttons = QHBoxLayout()
        self.kits_add_btn = QPushButton(self.t("Добавить…", "Add…"))
        self.kits_add_btn.setProperty("variant", "primary")
        self.kits_add_btn.clicked.connect(self._add_kit)
        self.kits_edit_btn = QPushButton(self.t("Изменить / копировать…", "Edit / copy…"))
        self.kits_edit_btn.clicked.connect(self._edit_kit)
        self.kits_delete_btn = QPushButton(self.t("Удалить", "Delete"))
        self.kits_delete_btn.setProperty("variant", "danger")
        self.kits_delete_btn.clicked.connect(self._delete_kit)
        self.kits_import_btn = QPushButton(self.t("Импорт JSON…", "Import JSON…"))
        self.kits_import_btn.clicked.connect(self._import_kits)
        self.kits_export_btn = QPushButton(self.t("Экспорт JSON…", "Export JSON…"))
        self.kits_export_btn.clicked.connect(self._export_kits)
        buttons.addWidget(self.kits_add_btn)
        buttons.addWidget(self.kits_edit_btn)
        buttons.addWidget(self.kits_delete_btn)
        buttons.addStretch(1)
        buttons.addWidget(self.kits_import_btn)
        buttons.addWidget(self.kits_export_btn)
        layout.addLayout(buttons)

        self.kits_banner = Banner(self.t(
            "Встроенные комплекты защищены от перезаписи: при редактировании создаётся пользовательская копия с новым ID. Все изменения хранятся только локально.",
            "Bundled kits are protected from overwriting: editing creates a user copy with a new ID. All changes are stored locally only.",
        ), "info")
        layout.addWidget(self.kits_banner)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        self.kits_table = make_table(
            [
                self.t("Вендор", "Vendor"),
                self.t("Семейство", "Family"),
                self.t("Part Number", "Part Number"),
                self.t("Тип", "Type"),
                self.t("Комплект, GB", "Kit, GB"),
                self.t("Модулей", "Modules"),
                "MT/s",
                "CL",
                self.t("Напряжение, В", "Voltage, V"),
            ],
            min_height=420,
        )
        self.kits_table.itemSelectionChanged.connect(self._show_kit_selected)
        splitter.addWidget(self.kits_table)
        self.kits_detail = QTextBrowser()
        self.kits_detail.setStyleSheet(_DETAIL_STYLE)
        self.kits_detail.setOpenExternalLinks(True)
        splitter.addWidget(self.kits_detail)
        splitter.setSizes([820, 420])
        layout.addWidget(splitter, 1)
        return tab

    def _build_qvl_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)

        top = QHBoxLayout()
        top.addWidget(small_label(self.t("Материнская плата:", "Motherboard:")))
        self.qvl_board_filter = QComboBox()
        self.qvl_board_filter.setMinimumWidth(280)
        self.qvl_board_filter.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.qvl_board_filter.setMinimumContentsLength(28)
        self.qvl_board_filter.currentIndexChanged.connect(lambda _index=0: self.refresh_qvl())
        self.qvl_search = QLineEdit()
        self.qvl_search.setClearButtonEnabled(True)
        self.qvl_search.setPlaceholderText(self.t(
            "Поиск по вендору, part number, конфигурации, kit ID, источнику…",
            "Search vendor, part number, configuration, kit ID, source…",
        ))
        self.qvl_search.textChanged.connect(lambda _text="": self.refresh_qvl())
        self.qvl_count_label = small_label("")
        top.addWidget(self.qvl_board_filter)
        top.addWidget(self.qvl_search, 1)
        top.addWidget(self.qvl_count_label)
        layout.addLayout(top)

        buttons = QHBoxLayout()
        self.qvl_add_btn = QPushButton(self.t("Добавить…", "Add…"))
        self.qvl_add_btn.setProperty("variant", "primary")
        self.qvl_add_btn.clicked.connect(self._add_qvl)
        self.qvl_edit_btn = QPushButton(self.t("Изменить / копировать…", "Edit / copy…"))
        self.qvl_edit_btn.clicked.connect(self._edit_qvl)
        self.qvl_delete_btn = QPushButton(self.t("Удалить", "Delete"))
        self.qvl_delete_btn.setProperty("variant", "danger")
        self.qvl_delete_btn.clicked.connect(self._delete_qvl)
        self.qvl_import_btn = QPushButton(self.t("Импорт JSON…", "Import JSON…"))
        self.qvl_import_btn.clicked.connect(self._import_qvl)
        self.qvl_export_btn = QPushButton(self.t("Экспорт JSON…", "Export JSON…"))
        self.qvl_export_btn.clicked.connect(self._export_qvl)
        buttons.addWidget(self.qvl_add_btn)
        buttons.addWidget(self.qvl_edit_btn)
        buttons.addWidget(self.qvl_delete_btn)
        buttons.addStretch(1)
        buttons.addWidget(self.qvl_import_btn)
        buttons.addWidget(self.qvl_export_btn)
        layout.addLayout(buttons)

        self.qvl_banner = Banner(self.t(
            "QVL-запись — это ссылка на официальный список совместимости платы, а не гарантия работы на данной частоте. Встроенные записи при редактировании копируются в пользовательские; источник обязателен.",
            "A QVL record links to an official board compatibility list and is not a guarantee at a given frequency. Editing a bundled record creates a user copy; a source is required.",
        ), "info")
        layout.addWidget(self.qvl_banner)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        self.qvl_table = make_table(
            [
                self.t("Плата", "Board"),
                self.t("Вендор модуля", "Module vendor"),
                "Part Number",
                self.t("Конфигурация", "Configuration"),
                "MT/s",
                "kit_id",
                self.t("Источник", "Source"),
            ],
            min_height=420,
        )
        self.qvl_table.itemSelectionChanged.connect(self._show_qvl_selected)
        splitter.addWidget(self.qvl_table)
        self.qvl_detail = QTextBrowser()
        self.qvl_detail.setStyleSheet(_DETAIL_STYLE)
        self.qvl_detail.setOpenExternalLinks(True)
        splitter.addWidget(self.qvl_detail)
        splitter.setSizes([840, 400])
        layout.addWidget(splitter, 1)
        return tab

    # --------------------------------------------------------------- lifecycle
    def on_show(self) -> None:
        self.refresh()

    def refresh(self) -> None:
        """Reload all three catalogs, preserving the current rows when possible."""
        self.refresh_cpu()
        self.refresh_kits()
        self.refresh_qvl()

    # --------------------------------------------------------------------- CPU
    def _selected_cpu(self) -> CpuCatalogEntry | None:
        row = self.cpu_table.currentRow()
        if 0 <= row < len(self._cpu_filtered):
            return self._cpu_filtered[row]
        return None

    def refresh_cpu(self, select_id: str | None = None) -> None:
        previous = select_id if select_id is not None else (
            self._cpu_filtered[self.cpu_table.currentRow()].id
            if 0 <= self.cpu_table.currentRow() < len(self._cpu_filtered) else None
        )
        entries = list(self.ctx.cpu_db.all())
        query = self.cpu_search.text().strip().lower()
        filtered: list[CpuCatalogEntry] = []
        for entry in entries:
            haystack = " ".join([entry.vendor, entry.name, entry.platform, entry.family]).lower()
            if query and query not in haystack:
                continue
            filtered.append(entry)
        self._cpu_filtered = filtered
        rows = [
            (
                entry.vendor, entry.name, entry.platform or "—",
                ", ".join(entry.memory_types) or "—", fmt(entry.memory_channels),
                self._cpu_jedec(entry), self._cpu_cores(entry), fmt(entry.release_year),
            )
            for entry in filtered
        ]
        self.cpu_table.blockSignals(True)
        try:
            fill_table(self.cpu_table, rows, empty_text="—")
            if filtered:
                target = next((i for i, entry in enumerate(filtered) if entry.id == previous), 0)
                self.cpu_table.selectRow(target)
            else:
                self.cpu_table.clearSelection()
        finally:
            self.cpu_table.blockSignals(False)
        self.cpu_hint.setText(self.t(
            f"Показано {len(filtered)} из {len(entries)}",
            f"Showing {len(filtered)} of {len(entries)}",
        ))
        if filtered:
            self._show_cpu_selected()
        elif not entries:
            self._set_empty_detail(
                self.cpu_detail,
                self.t(
                    "Каталог CPU пуст: справочные данные не загружены.",
                    "The CPU catalog is empty: reference data is not available.",
                ),
            )
        elif query:
            self._set_empty_detail(
                self.cpu_detail,
                self.t("Ничего не найдено. Измените поисковый запрос.", "Nothing found. Adjust the search query."),
            )
        else:
            self._set_empty_detail(
                self.cpu_detail,
                self.t("Нет записей для отображения.", "No records to display."),
            )

    @staticmethod
    def _cpu_jedec(entry: CpuCatalogEntry) -> str:
        parts = [
            f"{memory_type} {int(mts)}"
            for memory_type, mts in sorted((entry.max_memory_mts or {}).items())
            if mts
        ]
        return " · ".join(parts) or "—"

    @staticmethod
    def _cpu_cores(entry: CpuCatalogEntry) -> str:
        if entry.cores is None and entry.threads is None:
            return "—"
        return f"{fmt(entry.cores)} / {fmt(entry.threads)}"

    def _show_cpu_selected(self) -> None:
        entry = self._selected_cpu()
        if entry is None:
            return
        fields = [
            (self.t("Вендор", "Vendor"), entry.vendor or "—"),
            (self.t("Платформа", "Platform"), entry.platform or "—"),
            (self.t("Семейство", "Family"), entry.family or "—"),
            (self.t("Типы памяти", "Memory types"), ", ".join(entry.memory_types) or "—"),
            (self.t("Каналы памяти", "Memory channels"), fmt(entry.memory_channels)),
            (self.t("Макс. JEDEC", "Max JEDEC"), self._cpu_jedec(entry)),
            (self.t("Ядра / потоки", "Cores / threads"), self._cpu_cores(entry)),
            (self.t("Год выпуска", "Release year"), fmt(entry.release_year)),
            (self.t("Достоверность данных", "Data confidence"), confidence_label(entry.data_confidence, self.language)),
            (self.t("ID записи", "Record ID"), entry.id or "—"),
        ]
        self._render_detail(
            self.cpu_detail,
            title=entry.name or entry.vendor or entry.id,
            subtitle=self.t("Справочник CPU · только чтение", "CPU reference · read-only"),
            fields=fields,
            notes=[(self.t("Примечание", "Notes"), entry.notes(self.language))],
            sources=entry.sources,
        )

    # -------------------------------------------------------------------- kits
    def _selected_kit(self) -> MemoryKit | None:
        row = self.kits_table.currentRow()
        if 0 <= row < len(self._kits_filtered):
            return self._kits_filtered[row]
        return None

    def _selected_kit_id(self) -> str | None:
        kit = self._selected_kit()
        return kit.id if kit is not None else None

    @staticmethod
    def _kit_cl(kit: MemoryKit) -> str:
        timings = {str(key).lower(): value for key, value in (kit.timings or {}).items()}
        value = timings.get("cl", timings.get("tcl"))
        return str(value) if value not in (None, "") else "—"

    def refresh_kits(self, select_id: str | None = None) -> None:
        previous = select_id if select_id is not None else self._selected_kit_id()
        query = self.kits_search.text().strip().lower()
        type_filter = self.kits_type_filter.currentData() or ""
        all_kits = list(self.ctx.kit_db.all())
        filtered: list[MemoryKit] = []
        for kit in all_kits:
            haystack = " ".join([
                kit.vendor, kit.family, kit.part_number, kit.ic_vendor, kit.ic_family,
            ]).lower()
            if query and query not in haystack:
                continue
            if type_filter and kit.memory_type != type_filter:
                continue
            filtered.append(kit)
        self._kits_filtered = filtered
        rows = [
            (
                kit.vendor, kit.family, kit.part_number, kit.memory_type,
                f"{kit.kit_capacity_gb:g}", str(kit.module_count),
                str(kit.rated_mts) if kit.rated_mts else "—",
                self._kit_cl(kit), fmt(kit.voltage_v),
            )
            for kit in filtered
        ]
        self.kits_table.blockSignals(True)
        try:
            fill_table(self.kits_table, rows, empty_text="—")
            if filtered:
                target = next((i for i, kit in enumerate(filtered) if kit.id == previous), 0)
                self.kits_table.selectRow(target)
            else:
                self.kits_table.clearSelection()
        finally:
            self.kits_table.blockSignals(False)

        self.kits_count_label.setText(self.t(
            f"Показано {len(filtered)} из {len(all_kits)}",
            f"Showing {len(filtered)} of {len(all_kits)}",
        ))
        self.kits_edit_btn.setEnabled(bool(filtered))
        self.kits_delete_btn.setEnabled(bool(filtered))
        if filtered:
            self._show_kit_selected()
        elif not all_kits:
            self._set_empty_detail(
                self.kits_detail,
                self.t(
                    "Каталог комплектов памяти пуст. Нажмите «Добавить…» или «Импорт JSON…».",
                    "The memory kit catalog is empty. Use “Add…” or “Import JSON…”.",
                ),
            )
        else:
            self._set_empty_detail(
                self.kits_detail,
                self.t(
                    "Ничего не найдено. Измените поисковый запрос или фильтр типа памяти.",
                    "Nothing found. Adjust the search query or memory-type filter.",
                ),
            )

    def _show_kit_selected(self) -> None:
        kit = self._selected_kit()
        if kit is None:
            return
        badge = self._record_badge(kit.user_defined)
        title = f"{kit.vendor} {kit.part_number}".strip() or kit.family or kit.id
        subtitle = " · ".join(
            part for part in (kit.family, kit.memory_type, f"{kit.kit_capacity_gb:g} GB") if part
        )
        ic = " ".join(part for part in (kit.ic_vendor, kit.ic_family) if part).strip()
        fields = [
            (self.t("ID записи", "Record ID"), kit.id or "—"),
            (self.t("Производитель", "Vendor"), kit.vendor or "—"),
            (self.t("Семейство", "Family"), kit.family or "—"),
            (self.t("Part Number", "Part Number"), kit.part_number or "—"),
            (self.t("Тип памяти", "Memory type"), kit.memory_type or "—"),
            (self.t("Объём комплекта", "Kit capacity"), f"{kit.kit_capacity_gb:g} GB"),
            (self.t("Модули", "Modules"), f"{kit.module_count} × {kit.module_capacity_gb:g} GB"),
            (self.t("Рейтинговая частота", "Rated speed"), f"{kit.rated_mts} MT/s" if kit.rated_mts else "—"),
            (self.t("Тайминги", "Timings"), ", ".join(
                f"{key}={value}" for key, value in (kit.timings or {}).items()
            ) or "—"),
            (self.t("Напряжение", "Voltage"), f"{kit.voltage_v:.2f} V" if kit.voltage_v else "—"),
            (self.t("Профиль", "Profile"), kit.profile or "—"),
            (self.t("Ранги на модуль", "Ranks per module"), fmt(kit.rank_per_module)),
            (self.t("ECC", "ECC"), self._yes_no(kit.ecc)),
            (self.t("IC-гипотеза", "IC hypothesis"), ic or "—"),
            (self.t("Уверенность в IC", "IC confidence"), confidence_label(kit.ic_confidence, self.language)),
            (self.t("Запись", "Record"), badge),
        ]
        if kit.updated_at:
            fields.append((self.t("Обновлено", "Updated"), kit.updated_at))
        self._render_detail(
            self.kits_detail,
            title=title,
            subtitle=subtitle,
            fields=fields,
            notes=[(self.t("Примечание", "Notes"), kit.notes(self.language))],
            sources=kit.sources,
        )

    def _add_kit(self) -> None:
        dialog = KitDialog(self, None, kit_db=self.ctx.kit_db)
        if dialog.exec() == KitDialog.DialogCode.Accepted and dialog.result_kit is not None:
            self._save_kit(dialog.result_kit)

    def _edit_kit(self) -> None:
        kit = self._selected_kit()
        if kit is None:
            return
        dialog = KitDialog(self, self._kit_for_edit(kit), kit_db=self.ctx.kit_db)
        if dialog.exec() == KitDialog.DialogCode.Accepted and dialog.result_kit is not None:
            self._save_kit(dialog.result_kit)

    def _kit_for_edit(self, kit: MemoryKit) -> MemoryKit:
        """Return an editable working copy; bundled records get a new ``_user`` ID."""
        working = copy.deepcopy(kit)
        if not kit.user_defined:
            existing_ids = (item.id for item in self.ctx.kit_db.all())
            working.id = self._copy_id(kit.id, existing_ids)
            working.user_defined = True
        return working

    def _save_kit(self, kit: MemoryKit) -> None:
        errors = validate_kit(kit)
        if errors:
            self.show_error(
                self.t("Проверьте запись комплекта", "Check the memory kit record"),
                "\n".join("• " + error for error in errors),
            )
            return
        existing = self.ctx.kit_db.get(kit.id)
        if existing is not None and not existing.user_defined:
            self.show_error(
                self.t("Недопустимый ID", "Invalid ID"),
                self.t(
                    "Нельзя перезаписать встроенную запись. Измените ID (например, добавьте _user).",
                    "Bundled records cannot be overwritten. Change the ID (e.g. add _user).",
                ),
            )
            return
        try:
            self.ctx.kit_db.upsert(kit)
        except Exception as exc:
            self.show_error(self.t("Ошибка базы комплектов", "Memory kit database error"), str(exc))
            return
        self.kits_banner.show_message(self.t(
            "Запись комплекта сохранена. Изменения доступны сразу.",
            "Memory kit record saved. The change is available immediately.",
        ), "ok")
        self.state.databases_changed.emit()
        self.refresh_kits(select_id=kit.id)

    def _delete_kit(self) -> None:
        kit = self._selected_kit()
        if kit is None:
            return
        if not kit.user_defined:
            self.info(
                self.t("Встроенная запись", "Bundled record"),
                self.t(
                    "Встроенные комплекты нельзя удалить напрямую. Создайте пользовательскую копию кнопкой «Изменить / копировать…».",
                    "Bundled kits cannot be deleted directly. Create a user copy with “Edit / copy…”.",
                ),
            )
            return
        if not self._confirm(
            self.t("Удалить запись?", "Delete record?"),
            self.t(
                f"Удалить пользовательский комплект {kit.vendor} {kit.part_number}?",
                f"Delete user kit {kit.vendor} {kit.part_number}?",
            ),
        ):
            return
        try:
            self.ctx.kit_db.delete(kit.id)
        except Exception as exc:
            self.show_error(self.t("Ошибка удаления", "Delete error"), str(exc))
            return
        self.kits_banner.show_message(
            self.t("Запись комплекта удалена.", "Memory kit record deleted."), "ok",
        )
        self.state.databases_changed.emit()
        self.refresh_kits()

    def _export_kits(self) -> None:
        path = self.get_save_path(
            self.t("Экспорт каталога комплектов памяти", "Export memory kit catalog"),
            "mtco_memory_kits.json",
            "JSON (*.json)",
        )
        if not path:
            return
        if not path.lower().endswith(".json"):
            path += ".json"
        try:
            count = self.export_kits_file(path)
        except Exception as exc:
            self.show_error(self.t("Ошибка экспорта", "Export error"), str(exc))
            return
        self.info(
            self.t("Экспорт завершён", "Export complete"),
            self.t(
                f"Экспортировано записей: {count}.\nФайл: {path}",
                f"Records exported: {count}.\nFile: {path}",
            ),
        )

    def _import_kits(self) -> None:
        path = self.get_open_path(
            self.t("Импорт каталога комплектов памяти", "Import memory kit catalog"),
            "JSON (*.json)",
        )
        if not path:
            return
        try:
            count = self.import_kits_file(path)
        except json.JSONDecodeError as exc:
            self.show_error(
                self.t("Ошибка импорта", "Import error"),
                self.t("Файл не является корректным JSON: ", "The file is not valid JSON: ") + str(exc),
            )
            return
        except ValueError as exc:
            self.show_error(
                self.t("Ошибка импорта", "Import error"),
                self.t("Неверный формат файла импорта: ", "Invalid import file format: ") + str(exc),
            )
            return
        except Exception as exc:
            self.show_error(self.t("Ошибка импорта", "Import error"), str(exc))
            return
        self.info(
            self.t("Импорт завершён", "Import complete"),
            self.t(
                f"Импортировано записей: {count}. Записи с ID встроенных комплектов сохраняются как пользовательские с суффиксом _user.",
                f"Imported records: {count}. Records with bundled kit IDs are saved as user records with a _user suffix.",
            ),
        )

    def export_kits_file(self, path: str | Path) -> int:
        """Write the full kit catalog (bundled + user) as UTF-8 JSON.

        Returns the number of exported records.  Raises on I/O errors; the
        caller is responsible for showing the error dialog.
        """
        payload = self.ctx.kit_db.export_payload()
        Path(path).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        records = payload.get("records") if isinstance(payload, dict) else None
        return len(records) if isinstance(records, list) else 0

    def import_kits_file(self, path: str | Path) -> int:
        """Import a ``{"records": [...]}`` JSON file; refreshes the page on success."""
        payload = json.loads(Path(path).read_text(encoding="utf-8-sig"))
        count = self.ctx.kit_db.import_payload(payload)
        self.state.databases_changed.emit()
        self.refresh_kits()
        return count

    # --------------------------------------------------------------------- QVL
    def _selected_qvl(self) -> QvlRecord | None:
        row = self.qvl_table.currentRow()
        if 0 <= row < len(self._qvl_filtered):
            return self._qvl_filtered[row]
        return None

    def _selected_qvl_id(self) -> str | None:
        record = self._selected_qvl()
        return record.id if record is not None else None

    def _qvl_board_label(self, board_id: str) -> str:
        if not board_id:
            return "—"
        label = self._qvl_board_labels.get(board_id)
        if label:
            return label
        return f"{board_id} " + self.t("(нет в справочнике)", "(not in board database)")

    def _refresh_qvl_board_filter(self) -> None:
        """Rebuild the board filter only when the board reference list changed."""
        board_items = [
            (f"{board.vendor} {board.model}".strip() or board.id, board.id)
            for board in self.ctx.board_db.all()
        ]
        if board_items == self._qvl_board_items and self.qvl_board_filter.count() > 0:
            return
        current = self.qvl_board_filter.currentData() or ""
        self._qvl_board_items = board_items
        self.qvl_board_filter.blockSignals(True)
        try:
            self.qvl_board_filter.clear()
            self.qvl_board_filter.addItem(self.t("Все платы", "All boards"), "")
            for label, board_id in board_items:
                self.qvl_board_filter.addItem(label, board_id)
            index = self.qvl_board_filter.findData(current)
            self.qvl_board_filter.setCurrentIndex(index if index >= 0 else 0)
        finally:
            self.qvl_board_filter.blockSignals(False)

    def refresh_qvl(self, select_id: str | None = None) -> None:
        previous = select_id if select_id is not None else self._selected_qvl_id()
        self._refresh_qvl_board_filter()
        boards = list(self.ctx.board_db.all())
        self._qvl_board_labels = {
            board.id: (f"{board.vendor} {board.model}".strip() or board.id) for board in boards
        }
        board_filter = self.qvl_board_filter.currentData() or ""
        query = self.qvl_search.text().strip().lower()
        all_records = list(self.ctx.qvl_db.all())
        filtered: list[QvlRecord] = []
        for record in all_records:
            if board_filter and record.board_id != board_filter:
                continue
            haystack = " ".join([
                record.vendor, record.part_number, record.configuration,
                record.kit_id, record.source,
            ]).lower()
            if query and query not in haystack:
                continue
            filtered.append(record)
        self._qvl_filtered = filtered
        rows = [
            (
                self._qvl_board_label(record.board_id),
                record.vendor,
                record.part_number,
                record.configuration or "—",
                str(record.rated_mts) if record.rated_mts else "—",
                record.kit_id or "—",
                record.source or "—",
            )
            for record in filtered
        ]
        self.qvl_table.blockSignals(True)
        try:
            fill_table(self.qvl_table, rows, empty_text="—")
            if filtered:
                target = next((i for i, record in enumerate(filtered) if record.id == previous), 0)
                self.qvl_table.selectRow(target)
                # Keep a long QVL URL column readable; the full URL remains in
                # the cell tooltip and in the detail panel.
                self.qvl_table.setColumnWidth(self.qvl_table.columnCount() - 1, 260)
            else:
                self.qvl_table.clearSelection()
        finally:
            self.qvl_table.blockSignals(False)

        self.qvl_count_label.setText(self.t(
            f"Показано {len(filtered)} из {len(all_records)}",
            f"Showing {len(filtered)} of {len(all_records)}",
        ))
        self.qvl_edit_btn.setEnabled(bool(filtered))
        self.qvl_delete_btn.setEnabled(bool(filtered))
        if filtered:
            self._show_qvl_selected()
        elif not all_records:
            self._set_empty_detail(
                self.qvl_detail,
                self.t(
                    "QVL-каталог пуст. Нажмите «Добавить…» или «Импорт JSON…».",
                    "The QVL catalog is empty. Use “Add…” or “Import JSON…”.",
                ),
            )
        else:
            self._set_empty_detail(
                self.qvl_detail,
                self.t(
                    "Ничего не найдено. Измените поисковый запрос или фильтр по материнской плате.",
                    "Nothing found. Adjust the search query or motherboard filter.",
                ),
            )

    def _show_qvl_selected(self) -> None:
        record = self._selected_qvl()
        if record is None:
            return
        badge = self._record_badge(record.user_defined)
        title = f"{record.vendor} {record.part_number}".strip() or record.id
        subtitle = " · ".join(part for part in (badge, record.configuration) if part)
        kit = self.ctx.kit_db.get(record.kit_id) if record.kit_id else None
        kit_text = f"{kit.label()} ({kit.id})" if kit is not None else (record.kit_id or "—")
        fields = [
            (self.t("ID записи", "Record ID"), record.id or "—"),
            (self.t("Материнская плата", "Motherboard"), self._qvl_board_label(record.board_id)),
            (self.t("ID платы", "Board ID"), record.board_id or "—"),
            (self.t("Вендор модуля", "Module vendor"), record.vendor or "—"),
            (self.t("Part Number", "Part Number"), record.part_number or "—"),
            (self.t("Конфигурация", "Configuration"), record.configuration or "—"),
            (self.t("Рейтинговая частота", "Rated speed"), f"{record.rated_mts} MT/s" if record.rated_mts else "—"),
            (self.t("Связанный комплект", "Linked kit"), kit_text),
            (self.t("Источник", "Source"), record.source or "—"),
            (self.t("Запись", "Record"), badge),
        ]
        if record.updated_at:
            fields.append((self.t("Обновлено", "Updated"), record.updated_at))
        self._render_detail(
            self.qvl_detail,
            title=title,
            subtitle=subtitle,
            fields=fields,
            notes=[(self.t("Примечание", "Notes"), self._qvl_notes(record))],
            sources=[record.source] if record.source else [],
        )

    def _qvl_notes(self, record: QvlRecord) -> str:
        if str(self.language).lower().startswith("en") and record.notes_en:
            return record.notes_en
        return record.notes_ru or record.notes_en

    def _add_qvl(self) -> None:
        dialog = QvlDialog(
            self, None, qvl_db=self.ctx.qvl_db, board_db=self.ctx.board_db, kit_db=self.ctx.kit_db,
        )
        if dialog.exec() == QvlDialog.DialogCode.Accepted and dialog.result_record is not None:
            self._save_qvl(dialog.result_record)

    def _edit_qvl(self) -> None:
        record = self._selected_qvl()
        if record is None:
            return
        dialog = QvlDialog(
            self,
            self._qvl_for_edit(record),
            qvl_db=self.ctx.qvl_db,
            board_db=self.ctx.board_db,
            kit_db=self.ctx.kit_db,
        )
        if dialog.exec() == QvlDialog.DialogCode.Accepted and dialog.result_record is not None:
            self._save_qvl(dialog.result_record)

    def _qvl_for_edit(self, record: QvlRecord) -> QvlRecord:
        """Return an editable working copy; bundled records get a new ``_user`` ID."""
        working = copy.deepcopy(record)
        if not record.user_defined:
            existing_ids = (item.id for item in self.ctx.qvl_db.all())
            working.id = self._copy_id(record.id, existing_ids)
            working.user_defined = True
        return working

    def _save_qvl(self, record: QvlRecord) -> None:
        errors = validate_qvl(record)
        if errors:
            self.show_error(
                self.t("Проверьте QVL-запись", "Check the QVL record"),
                "\n".join("• " + error for error in errors),
            )
            return
        existing = self.ctx.qvl_db.get(record.id)
        if existing is not None and not existing.user_defined:
            self.show_error(
                self.t("Недопустимый ID", "Invalid ID"),
                self.t(
                    "Нельзя перезаписать встроенную QVL-запись. Измените ID (например, добавьте _user).",
                    "Bundled QVL records cannot be overwritten. Change the ID (e.g. add _user).",
                ),
            )
            return
        try:
            self.ctx.qvl_db.upsert(record)
        except Exception as exc:
            self.show_error(self.t("Ошибка базы QVL", "QVL database error"), str(exc))
            return
        self.qvl_banner.show_message(self.t(
            "QVL-запись сохранена. Изменения доступны сразу.",
            "QVL record saved. The change is available immediately.",
        ), "ok")
        self.state.databases_changed.emit()
        self.refresh_qvl(select_id=record.id)

    def _delete_qvl(self) -> None:
        record = self._selected_qvl()
        if record is None:
            return
        if not record.user_defined:
            self.info(
                self.t("Встроенная запись", "Bundled record"),
                self.t(
                    "Встроенные QVL-записи нельзя удалить напрямую. Создайте пользовательскую копию кнопкой «Изменить / копировать…».",
                    "Bundled QVL records cannot be deleted directly. Create a user copy with “Edit / copy…”.",
                ),
            )
            return
        if not self._confirm(
            self.t("Удалить запись?", "Delete record?"),
            self.t(
                f"Удалить пользовательскую QVL-запись {record.vendor} {record.part_number}?",
                f"Delete user QVL record {record.vendor} {record.part_number}?",
            ),
        ):
            return
        try:
            self.ctx.qvl_db.delete(record.id)
        except Exception as exc:
            self.show_error(self.t("Ошибка удаления", "Delete error"), str(exc))
            return
        self.qvl_banner.show_message(
            self.t("QVL-запись удалена.", "QVL record deleted."), "ok",
        )
        self.state.databases_changed.emit()
        self.refresh_qvl()

    def _export_qvl(self) -> None:
        path = self.get_save_path(
            self.t("Экспорт каталога QVL", "Export QVL catalog"),
            "mtco_qvl.json",
            "JSON (*.json)",
        )
        if not path:
            return
        if not path.lower().endswith(".json"):
            path += ".json"
        try:
            count = self.export_qvl_file(path)
        except Exception as exc:
            self.show_error(self.t("Ошибка экспорта", "Export error"), str(exc))
            return
        self.info(
            self.t("Экспорт завершён", "Export complete"),
            self.t(
                f"Экспортировано записей: {count}.\nФайл: {path}",
                f"Records exported: {count}.\nFile: {path}",
            ),
        )

    def _import_qvl(self) -> None:
        path = self.get_open_path(
            self.t("Импорт каталога QVL", "Import QVL catalog"),
            "JSON (*.json)",
        )
        if not path:
            return
        try:
            count = self.import_qvl_file(path)
        except json.JSONDecodeError as exc:
            self.show_error(
                self.t("Ошибка импорта", "Import error"),
                self.t("Файл не является корректным JSON: ", "The file is not valid JSON: ") + str(exc),
            )
            return
        except ValueError as exc:
            self.show_error(
                self.t("Ошибка импорта", "Import error"),
                self.t("Неверный формат файла импорта: ", "Invalid import file format: ") + str(exc),
            )
            return
        except Exception as exc:
            self.show_error(self.t("Ошибка импорта", "Import error"), str(exc))
            return
        self.info(
            self.t("Импорт завершён", "Import complete"),
            self.t(
                f"Импортировано записей: {count}. Записи с ID встроенных QVL сохраняются как пользовательские с суффиксом _user.",
                f"Imported records: {count}. Records with bundled QVL IDs are saved as user records with a _user suffix.",
            ),
        )

    def export_qvl_file(self, path: str | Path) -> int:
        """Write the full QVL catalog (bundled + user) as UTF-8 JSON."""
        payload = self.ctx.qvl_db.export_payload()
        Path(path).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        records = payload.get("records") if isinstance(payload, dict) else None
        return len(records) if isinstance(records, list) else 0

    def import_qvl_file(self, path: str | Path) -> int:
        """Import a ``{"records": [...]}`` JSON file; refreshes the page on success."""
        payload = json.loads(Path(path).read_text(encoding="utf-8-sig"))
        count = self.ctx.qvl_db.import_payload(payload)
        self.state.databases_changed.emit()
        self.refresh_qvl()
        return count

    # ----------------------------------------------------------------- helpers
    def _confirm(self, title: str, message: str) -> bool:
        """Ask for destructive-action confirmation (overridable in tests)."""
        return (
            QMessageBox.question(self, title, message) == QMessageBox.StandardButton.Yes
        )

    @staticmethod
    def _copy_id(source_id: str, existing_ids: Iterable[str]) -> str:
        """Return a fresh ``_user`` ID for a copy of a bundled record."""
        existing = {str(item) for item in existing_ids if item}
        base = f"{source_id}_user"
        if base not in existing:
            return base
        index = 2
        while f"{base}{index}" in existing:
            index += 1
        return f"{base}{index}"

    @staticmethod
    def _set_empty_detail(browser: QTextBrowser, text: str) -> None:
        browser.setHtml("<p>" + html.escape(text) + "</p>")

    def _yes_no(self, value: bool) -> str:
        if self.language == "en":
            return "yes" if value else "no"
        return "да" if value else "нет"

    def _record_badge(self, user_defined: bool) -> str:
        return (
            self.t("Пользовательская запись", "User record")
            if user_defined else self.t("Встроенная запись", "Bundled record")
        )

    def _source_items(self, sources: Iterable[str]) -> str:
        items: list[str] = []
        for source in sources or []:
            text = str(source or "").strip()
            if not text:
                continue
            safe = html.escape(text)
            if _URL_PATTERN.match(text):
                href = html.escape(text, quote=True)
                items.append(f"<li><a href=\"{href}\">{safe}</a></li>")
            else:
                items.append(f"<li>{safe}</li>")
        if not items:
            items.append(f"<li>{html.escape(self.t('не указаны', 'not specified'))}</li>")
        return "".join(items)

    def _render_detail(
        self,
        browser: QTextBrowser,
        *,
        title: str,
        subtitle: str,
        fields: Sequence[tuple[str, str]],
        notes: Sequence[tuple[str, str]] = (),
        sources: Iterable[str] = (),
    ) -> None:
        def esc(value: Any) -> str:
            return html.escape(fmt(value))

        rows = "".join(
            "<tr><th style='text-align:left;padding:3px 12px 3px 0;vertical-align:top;'>"
            f"{esc(label)}</th><td style='padding:3px 0;'>{esc(value)}</td></tr>"
            for label, value in fields
        )
        parts = [f"<h3 style='margin-top:0;'>{esc(title)}</h3>"]
        if subtitle:
            parts.append(f"<p style='margin:0 0 8px;opacity:.7;'>{html.escape(subtitle)}</p>")
        parts.append(f"<table style='border-collapse:collapse;'>{rows}</table>")
        for label, text in notes:
            if str(text or "").strip():
                parts.append(f"<p><b>{esc(label)}:</b> {esc(text)}</p>")
        parts.append(
            f"<p><b>{html.escape(self.t('Источники', 'Sources'))}:</b></p>"
            f"<ul>{self._source_items(sources)}</ul>"
        )
        browser.setHtml("".join(parts))

"""IC Database page: browse, filter, add/edit user DRAM IC records."""

from __future__ import annotations

import copy
import html
import json
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTableWidgetItem,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from mtco.core.models import Confidence
from mtco.dram_database import DramIC
from mtco.dram_database.repository import REFERENCE_KEYS
from mtco.gui.dialogs import ICDialog
from mtco.gui.formatting import confidence_label, confidence_tone, fmt
from mtco.gui.i18n import lt
from mtco.gui.pages.base import BasePage
from mtco.gui.state import AppState
from mtco.gui.widgets import Banner, Card, fill_table, make_table, small_label
from mtco.gui.workers import TaskRunner


class IcDatabasePage(BasePage):
    page_key = "ics"
    title_ru = "База DRAM-чипов"
    title_en = "DRAM IC database"
    subtitle_ru = "Расширяемая локальная база: встроенные ориентиры + пользовательские записи. Определение кристалла никогда не делается только по бренду модуля."
    subtitle_en = "Extensible local database: bundled planning baselines plus user records. A die is never identified from the module brand alone."

    def __init__(self, state: AppState, runner: TaskRunner, parent: QWidget | None = None) -> None:
        super().__init__(state, runner, parent)
        top = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText(self.t("Поиск по производителю, семейству, маркировке…", "Search vendor, family, marking…"))
        self.search.textChanged.connect(self.refresh)
        self.type_filter = QComboBox()
        self.type_filter.addItem(self.t("Все типы", "All types"), "")
        for mt in ("DDR4", "DDR5", "DDR3"):
            self.type_filter.addItem(mt, mt)
        self.type_filter.currentIndexChanged.connect(self.refresh)
        self.add_btn = QPushButton(self.t("Добавить IC…", "Add IC…"))
        self.add_btn.setProperty("variant", "primary")
        self.add_btn.clicked.connect(self._add)
        self.edit_btn = QPushButton(self.t("Изменить / копировать…", "Edit / copy…"))
        self.edit_btn.clicked.connect(self._edit)
        self.delete_btn = QPushButton(self.t("Удалить", "Delete"))
        self.delete_btn.setProperty("variant", "danger")
        self.delete_btn.clicked.connect(self._delete)
        self.import_btn = QPushButton(self.t("Импорт JSON…", "Import JSON…"))
        self.import_btn.clicked.connect(self._import)
        self.export_btn = QPushButton(self.t("Экспорт JSON…", "Export JSON…"))
        self.export_btn.clicked.connect(self._export)
        top.addWidget(self.search, 1)
        top.addWidget(self.type_filter)
        for button in (self.add_btn, self.edit_btn, self.delete_btn, self.import_btn, self.export_btn):
            top.addWidget(button)
        self.root.addLayout(top)
        self.banner = Banner(self.t("Показаны ориентиры для планирования, а не гарантированные пределы. Пользовательские записи хранятся только локально.", "These are planning baselines, not guaranteed limits. User records stay local."), "info")
        self.root.addWidget(self.banner)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        self.table = make_table(
            [self.t("Производитель", "Vendor"), self.t("Семейство", "Family"), self.t("Тип", "Type"),
             self.t("Плотность, Gb", "Density, Gb"), self.t("Организация", "Organisation"), self.t("Ревизия", "Revision"),
             self.t("Источник", "Source"), self.t("Достоверность", "Confidence")],
            min_height=400,
        )
        self.table.itemSelectionChanged.connect(self._show_selected)
        left_layout.addWidget(self.table)
        splitter.addWidget(left)

        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        self.detail = QTextBrowser()
        self.detail.setStyleSheet("QTextBrowser { border: 1px solid palette(mid); border-radius: 8px; padding: 12px; }")
        self.detail.setOpenExternalLinks(True)
        right_layout.addWidget(self.detail, 2)
        self.timing_table = make_table([self.t("Тайминг", "Timing"), self.t("Опорное значение, такты", "Reference, cycles")], min_height=300)
        right_layout.addWidget(self.timing_table, 1)
        splitter.addWidget(right)
        splitter.setSizes([760, 480])
        self.root.addWidget(splitter, 1)
        self._filtered: list[DramIC] = []
        self.refresh()

    def on_show(self) -> None:
        self.refresh()

    def refresh(self) -> None:
        query = self.search.text().strip().lower()
        type_filter = self.type_filter.currentData() or ""
        items = []
        for ic in self.ctx.ic_db.all():
            haystack = " ".join([ic.vendor, ic.family, ic.marking, ic.revision, ic.memory_type]).lower()
            if query and query not in haystack:
                continue
            if type_filter and ic.memory_type != type_filter:
                continue
            items.append(ic)
        self._filtered = items
        rows = []
        for ic in items:
            rows.append((
                ic.vendor, ic.family, ic.memory_type, f"{ic.density_gb:g}", ic.die_organization, ic.revision,
                self.t("Пользовательская", "User") if ic.user_defined else self.t("Встроенная", "Bundled"),
                confidence_label(ic.data_confidence, self.language),
            ))
        fill_table(self.table, rows, empty_text="")
        self.table.resizeColumnsToContents()
        if items:
            self.table.selectRow(0)
        else:
            self.detail.setHtml("<p>" + html.escape(self.t("Ничего не найдено.", "Nothing found.")) + "</p>")
            self.timing_table.setRowCount(0)

    def _selected(self) -> DramIC | None:
        row = self.table.currentRow()
        if 0 <= row < len(self._filtered):
            return self._filtered[row]
        return None

    def _show_selected(self) -> None:
        ic = self._selected()
        if ic is None:
            return
        def esc(value) -> str:
            return html.escape(fmt(value))
        badge = self.t("Пользовательская запись", "User record") if ic.user_defined else self.t("Встроенная запись", "Bundled record")
        rows = [
            (self.t("Производитель / семейство", "Vendor / family"), f"{ic.vendor} {ic.family}"),
            (self.t("Маркировка", "Marking"), ic.marking or "—"),
            (self.t("Ревизия", "Revision"), ic.revision or "—"),
            (self.t("Техпроцесс", "Process"), f"{ic.process_nm} нм" if ic.process_nm else "не указан"),
            (self.t("Тип / плотность / организация", "Type / density / organisation"), f"{ic.memory_type} · {ic.density_gb:g} Gb · {ic.die_organization}"),
            (self.t("Ранги", "Ranks"), ", ".join(map(str, ic.ranks_supported))),
            (self.t("Достоверность данных", "Data confidence"), f"{confidence_label(ic.data_confidence, self.language)} · {self.t('это не измерение', 'not a measurement')}"),
            (self.t("Напряжения, В", "Voltages, V"), f"stock {ic.voltage.stock_v:.2f} · reference {ic.voltage.reference_v:.2f} · OC {ic.voltage.oc_min_v:.2f}–{ic.voltage.oc_max_v:.2f} · warn {ic.voltage.warn_v:.2f}"),
            (self.t("Опорная частота", "Reference frequency"), f"{ic.reference_mts} MT/s"),
            (self.t("tRFC1 / tRFC2 / tRFCSB, нс", "tRFC1 / tRFC2 / tRFCSB, ns"), f"{fmt(ic.tRFC_ns)} / {fmt(ic.tRFC2_ns)} / {fmt(ic.tRFCSB_ns)}"),
            (self.t("Sweet-spot частоты", "Sweet-spot frequencies"), ", ".join(map(str, ic.sweet_spot_mts)) or "—"),
            (self.t("Рекомендуемый / максимальный диапазон", "Recommended / maximum range"), f"{ic.max_recommended_mts} / {ic.max_frequency_mts} MT/s"),
            (self.t("Запись", "Record"), f"{badge} · ID {ic.id}"),
        ]
        html_rows = "".join(f"<tr><th style='text-align:left;padding:3px 12px 3px 0;vertical-align:top;'>{esc(k)}</th><td style='padding:3px 0;'>{esc(v)}</td></tr>" for k, v in rows)
        notes = []
        if ic.notes_ru:
            notes.append(f"<p><b>{esc(self.t('Примечание', 'Notes'))}:</b> {esc(ic.notes_ru)}</p>")
        if ic.overclocking_notes_ru:
            notes.append(f"<p><b>{esc(self.t('Особенности разгона', 'Overclocking notes'))}:</b> {esc(ic.overclocking_notes_ru)}</p>")
        sources = "".join(f"<li>{esc(s)}</li>" for s in ic.sources) or "<li>—</li>"
        self.detail.setHtml(f"<h3 style='margin-top:0;'>{esc(ic.vendor)} {esc(ic.family)}</h3><table style='border-collapse:collapse;'>{html_rows}</table>{''.join(notes)}<p><b>{esc(self.t('Источники', 'Sources'))}:</b></p><ul>{sources}</ul>")
        fill_table(self.timing_table, [(key, ic.reference.get(key, "—")) for key in REFERENCE_KEYS if key in ic.reference], empty_text="")
        self.timing_table.resizeColumnsToContents()

    def _add(self) -> None:
        dialog = ICDialog(self, None, self.ctx.ic_db)
        if dialog.exec() == ICDialog.DialogCode.Accepted and dialog.result_ic is not None:
            self._save_ic(dialog.result_ic)

    def _edit(self) -> None:
        ic = self._selected()
        if ic is None:
            return
        working = copy.deepcopy(ic)
        if not ic.user_defined:
            working.id = f"{ic.id}_user"
            working.user_defined = True
            working.family = ic.family + " (user copy)"
        dialog = ICDialog(self, working, self.ctx.ic_db)
        if dialog.exec() == ICDialog.DialogCode.Accepted and dialog.result_ic is not None:
            self._save_ic(dialog.result_ic)

    def _save_ic(self, ic: DramIC) -> None:
        try:
            self.ctx.ic_db.upsert(ic)
        except Exception as exc:
            self.show_error(self.t("Ошибка базы IC", "IC database error"), str(exc))
            return
        self.banner.show_message(self.t("Запись DRAM IC сохранена. Калькулятор и оптимизатор увидят её сразу.", "DRAM IC record saved. Calculator and optimizer can use it immediately."), "ok")
        self.state.databases_changed.emit()
        self.refresh()

    def _delete(self) -> None:
        ic = self._selected()
        if ic is None:
            return
        if not ic.user_defined:
            self.info(self.t("Встроенная запись", "Bundled record"), self.t("Встроенные записи нельзя удалить; можно создать пользовательскую копию с другим ID.", "Bundled records cannot be deleted; create a user copy with a different ID."))
            return
        if QMessageBox.question(self, self.t("Удалить запись?", "Delete record?"), self.t(f"Удалить пользовательскую запись {ic.id}? Профили, использующие её, останутся, но при пересчёте будет выбрана универсальная база.", f"Delete user record {ic.id}? Profiles that used it remain, but recalculation will fall back to the generic baseline.")) != QMessageBox.StandardButton.Yes:
            return
        try:
            self.ctx.ic_db.delete(ic.id)
        except Exception as exc:
            self.show_error(self.t("Ошибка удаления", "Delete error"), str(exc))
            return
        self.state.databases_changed.emit()
        self.refresh()

    def _export(self) -> None:
        path = self.get_save_path(self.t("Экспорт базы IC", "Export IC database"), "mtco_dram_ics.json", "JSON (*.json)")
        if not path:
            return
        try:
            Path(path).write_text(json.dumps(self.ctx.ic_db.export_payload(), ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception as exc:
            self.show_error(self.t("Ошибка экспорта", "Export error"), str(exc))
            return
        self.info(self.t("Экспорт завершён", "Export complete"), self.t("База DRAM IC сохранена:\n", "DRAM IC database saved:\n") + path)

    def _import(self) -> None:
        path = self.get_open_path(self.t("Импорт базы IC", "Import IC database"), "JSON (*.json)")
        if not path:
            return
        try:
            payload = json.loads(Path(path).read_text(encoding="utf-8-sig"))
            count = self.ctx.ic_db.import_payload(payload)
        except Exception as exc:
            self.show_error(self.t("Ошибка импорта", "Import error"), str(exc))
            return
        self.state.databases_changed.emit()
        self.refresh()
        self.info(self.t("Импорт завершён", "Import complete"), self.t(f"Импортировано записей: {count}. Записи с ID встроенных получили суффикс _user и не перезаписывают встроенные.", f"Imported records: {count}. Records with bundled IDs received a _user suffix and do not overwrite bundled entries."))

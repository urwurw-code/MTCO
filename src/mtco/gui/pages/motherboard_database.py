"""Motherboard Database page: browse and manage board compatibility records."""

from __future__ import annotations

import copy
import html
import json
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from mtco.gui.dialogs import BoardDialog
from mtco.gui.formatting import fmt
from mtco.gui.i18n import lt
from mtco.gui.pages.base import BasePage
from mtco.gui.state import AppState
from mtco.gui.widgets import Banner, fill_table, make_table
from mtco.gui.workers import TaskRunner
from mtco.motherboard_database import MotherboardRecord


class MotherboardDatabasePage(BasePage):
    page_key = "boards"
    title_ru = "База материнских плат"
    title_en = "Motherboard database"
    subtitle_ru = "Совместимость, топология слотов, ссылка на профиль платформы и пользовательские платы"
    subtitle_en = "Compatibility, slot topology, platform-profile linkage and user-defined boards"

    def __init__(self, state: AppState, runner: TaskRunner, parent: QWidget | None = None) -> None:
        super().__init__(state, runner, parent)
        top = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText(self.t("Поиск по производителю, модели, чипсету…", "Search vendor, model, chipset…"))
        self.search.textChanged.connect(self.refresh)
        self.memory_filter = QComboBox()
        self.memory_filter.addItem(self.t("Все типы памяти", "All memory types"), "")
        for mt in ("DDR3", "DDR4", "DDR5"):
            self.memory_filter.addItem(mt, mt)
        self.memory_filter.currentIndexChanged.connect(self.refresh)
        self.add_btn = QPushButton(self.t("Добавить плату…", "Add board…"))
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
        top.addWidget(self.memory_filter)
        for button in (self.add_btn, self.edit_btn, self.delete_btn, self.import_btn, self.export_btn):
            top.addWidget(button)
        self.root.addLayout(top)
        self.banner = Banner(self.t("Запись платы — это ориентир по топологии и возможностям BIOS, а не гарантия частоты. Реальные пределы зависят от экземпляра CPU, памяти, версии BIOS и разводки.", "Board records describe topology/BIOS guidance, not a frequency guarantee. Real limits depend on the CPU, DIMMs, BIOS version and PCB layout."), "info")
        self.root.addWidget(self.banner)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        self.table = make_table(
            [self.t("Производитель", "Vendor"), self.t("Модель", "Model"), self.t("Чипсет", "Chipset"),
             self.t("Память", "Memory"), self.t("Слоты DIMM", "DIMM slots"), self.t("Профиль платформы", "Platform profile"),
             self.t("Источник", "Source")],
            min_height=420,
        )
        self.table.itemSelectionChanged.connect(self._show_selected)
        splitter.addWidget(self.table)
        self.detail = QTextBrowser()
        self.detail.setOpenExternalLinks(True)
        splitter.addWidget(self.detail)
        splitter.setSizes([760, 480])
        self.root.addWidget(splitter, 1)
        self._filtered: list[MotherboardRecord] = []
        self.refresh()

    def on_show(self) -> None:
        self.refresh()

    def refresh(self) -> None:
        query = self.search.text().strip().lower()
        mfilter = self.memory_filter.currentData() or ""
        items = []
        for board in self.ctx.board_db.all():
            haystack = " ".join([board.vendor, board.model, board.chipset]).lower()
            if query and query not in haystack:
                continue
            if mfilter and mfilter not in board.memory_types:
                continue
            items.append(board)
        self._filtered = items
        rows = []
        for board in items:
            rows.append((
                board.vendor, board.model, board.chipset or "—", ", ".join(board.memory_types) or "—",
                fmt(board.dimm_slots), board.platform_profile or "—",
                self.t("Пользовательская", "User") if board.user_defined else self.t("Встроенная", "Bundled"),
            ))
        fill_table(self.table, rows, empty_text="")
        if items:
            self.table.selectRow(0)
        else:
            self.detail.setHtml("<p>" + html.escape(self.t("Ничего не найдено.", "Nothing found.")) + "</p>")

    def _selected(self) -> MotherboardRecord | None:
        row = self.table.currentRow()
        return self._filtered[row] if 0 <= row < len(self._filtered) else None

    def _show_selected(self) -> None:
        board = self._selected()
        if board is None:
            return
        def esc(value) -> str:
            return html.escape(fmt(value))
        fields = [
            (self.t("Производитель / модель", "Vendor / model"), f"{board.vendor} {board.model}"),
            (self.t("Чипсет", "Chipset"), board.chipset or "—"),
            (self.t("Типы памяти", "Memory types"), ", ".join(board.memory_types) or "—"),
            (self.t("Слоты DIMM", "DIMM slots"), fmt(board.dimm_slots)),
            (self.t("Макс. рангов на канал", "Max ranks per channel"), fmt(board.ranks_per_channel_max)),
            (self.t("Профиль платформы", "Platform profile"), board.platform_profile or "—"),
            (self.t("Топология", "Topology"), board.topology or "—"),
            (self.t("Запись", "Record"), (self.t("Пользовательская", "User") if board.user_defined else self.t("Встроенная", "Bundled")) + f" · ID {board.id}"),
        ]
        rows = "".join(f"<tr><th style='text-align:left;padding:3px 12px 3px 0;vertical-align:top;'>{esc(k)}</th><td style='padding:3px 0;'>{esc(v)}</td></tr>" for k, v in fields)
        notes = []
        if board.notes_ru:
            notes.append(f"<p><b>{esc(self.t('Примечание', 'Notes'))}:</b> {esc(board.notes_ru)}</p>")
        if board.bios_notes:
            notes.append(f"<p><b>{esc(self.t('BIOS', 'BIOS'))}:</b> {esc(board.bios_notes)}</p>")
        sources = "".join(f"<li>{esc(s)}</li>" for s in board.sources) or "<li>—</li>"
        self.detail.setHtml(f"<h3 style='margin-top:0;'>{esc(board.vendor)} {esc(board.model)}</h3><table style='border-collapse:collapse;'>{rows}</table>{''.join(notes)}<p><b>{esc(self.t('Источники', 'Sources'))}:</b></p><ul>{sources}</ul>")

    def _add(self) -> None:
        dialog = BoardDialog(self, None)
        if dialog.exec() == BoardDialog.DialogCode.Accepted and dialog.result_board is not None:
            self._save_board(dialog.result_board)

    def _edit(self) -> None:
        board = self._selected()
        if board is None:
            return
        working = copy.deepcopy(board)
        if not board.user_defined:
            working.id = f"{board.id}_user"
            working.user_defined = True
            working.model = board.model + " (user copy)"
        dialog = BoardDialog(self, working)
        if dialog.exec() == BoardDialog.DialogCode.Accepted and dialog.result_board is not None:
            self._save_board(dialog.result_board)

    def _save_board(self, board: MotherboardRecord) -> None:
        if any(seed.id == board.id for seed in self.ctx.board_db._seed):
            self.show_error(self.t("Недопустимый ID", "Invalid ID"), self.t("Нельзя перезаписать встроенную запись. Измените ID (например, добавьте _user).", "Bundled records cannot be overwritten. Change the ID (e.g. add _user)."))
            return
        existing = self.ctx.board_db.get(board.id)
        if existing is not None and (existing.user_defined is False):
            self.show_error(self.t("Недопустимый ID", "Invalid ID"), self.t("ID совпадает со встроенной записью.", "The ID matches a bundled record."))
            return
        try:
            self.ctx.board_db.upsert(board)
        except Exception as exc:
            self.show_error(self.t("Ошибка базы плат", "Board database error"), str(exc))
            return
        self.banner.show_message(self.t("Запись материнской платы сохранена.", "Motherboard record saved."), "ok")
        self.state.databases_changed.emit()
        self.refresh()

    def _delete(self) -> None:
        board = self._selected()
        if board is None:
            return
        if not board.user_defined:
            self.info(self.t("Встроенная запись", "Bundled record"), self.t("Встроенные записи плат нельзя удалить; создайте пользовательскую копию с другим ID.", "Bundled board records cannot be deleted; create a user copy with a different ID."))
            return
        if QMessageBox.question(self, self.t("Удалить плату?", "Delete board?"), self.t(f"Удалить пользовательскую запись {board.vendor} {board.model}?", f"Delete user record {board.vendor} {board.model}?")) != QMessageBox.StandardButton.Yes:
            return
        try:
            self.ctx.board_db.delete(board.id)
        except Exception as exc:
            self.show_error(self.t("Ошибка удаления", "Delete error"), str(exc))
            return
        self.state.databases_changed.emit()
        self.refresh()

    def _export(self) -> None:
        path = self.get_save_path(self.t("Экспорт базы плат", "Export motherboard database"), "mtco_motherboards.json", "JSON (*.json)")
        if not path:
            return
        try:
            Path(path).write_text(json.dumps(self.ctx.board_db.export_payload(), ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception as exc:
            self.show_error(self.t("Ошибка экспорта", "Export error"), str(exc))
            return
        self.info(self.t("Экспорт завершён", "Export complete"), self.t("База плат сохранена:\n", "Motherboard database saved:\n") + path)

    def _import(self) -> None:
        path = self.get_open_path(self.t("Импорт базы плат", "Import motherboard database"), "JSON (*.json)")
        if not path:
            return
        try:
            payload = json.loads(Path(path).read_text(encoding="utf-8-sig"))
            count = self.ctx.board_db.import_payload(payload)
        except Exception as exc:
            self.show_error(self.t("Ошибка импорта", "Import error"), str(exc))
            return
        self.state.databases_changed.emit()
        self.refresh()
        self.info(self.t("Импорт завершён", "Import complete"), self.t(f"Импортировано записей: {count}.", f"Imported records: {count}."))

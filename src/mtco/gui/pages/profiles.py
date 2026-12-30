"""Profiles page: library, import/export, comparison, history and report export."""

from __future__ import annotations

import html
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTabWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from mtco.core.models import RiskLevel, TestStatus, TimingGroup
from mtco.gui.formatting import confidence_label, fmt, risk_label, risk_tone, status_label, status_tone
from mtco.gui.i18n import lt
from mtco.gui.pages.base import BasePage
from mtco.gui.state import AppState
from mtco.gui.widgets import Banner, fill_table, make_table
from mtco.gui.workers import TaskRunner
from mtco.guides import build_bios_guide_html
from mtco.report_generator import ReportData, export_report
from mtco.report_generator.excel import export_xlsx
from mtco.timing_engine.definitions import GROUP_ORDER, TIMING_BY_KEY
from mtco.verification import compare_plan_to_live


class ProfilesPage(BasePage):
    page_key = "profiles"
    title_ru = "Профили"
    title_en = "Profiles"
    subtitle_ru = "Сохранённые варианты, импорт/экспорт, сравнение и отчёты. Профиль — это план, а не применённая настройка BIOS"
    subtitle_en = "Saved variants, import/export, comparison and reports. A profile is a plan, not an applied BIOS setting"

    def __init__(self, state: AppState, runner: TaskRunner, parent: QWidget | None = None) -> None:
        super().__init__(state, runner, parent)
        self._records = []
        self._all_records = []
        self.verify_result = None
        self._verify_record_id = ""
        first_row = QHBoxLayout()
        self.import_btn = QPushButton(self.t("Импорт JSON…", "Import JSON…"))
        self.import_btn.clicked.connect(self._import)
        self.export_selected_btn = QPushButton(self.t("Экспорт выбранных JSON…", "Export selected JSON…"))
        self.export_selected_btn.clicked.connect(self._export_selected)
        self.export_all_btn = QPushButton(self.t("Экспорт всех JSON…", "Export all JSON…"))
        self.export_all_btn.clicked.connect(self._export_all)
        self.csv_btn = QPushButton(self.t("Экспорт CSV…", "Export CSV…"))
        self.csv_btn.clicked.connect(self._export_csv)
        self.delete_btn = QPushButton(self.t("Удалить", "Delete"))
        self.delete_btn.setProperty("variant", "danger")
        self.delete_btn.clicked.connect(self._delete)
        for button in (self.import_btn, self.export_selected_btn, self.export_all_btn, self.csv_btn, self.delete_btn):
            first_row.addWidget(button)
        first_row.addStretch(1)
        self.root.addLayout(first_row)

        second_row = QHBoxLayout()
        self.report_html_btn = QPushButton(self.t("Отчёт HTML…", "Report HTML…"))
        self.report_html_btn.clicked.connect(lambda: self._export_report("html"))
        self.report_pdf_btn = QPushButton(self.t("Отчёт PDF…", "Report PDF…"))
        self.report_pdf_btn.clicked.connect(lambda: self._export_report("pdf"))
        self.xlsx_btn = QPushButton(self.t("Отчёт XLSX…", "Report XLSX…"))
        self.xlsx_btn.clicked.connect(lambda: self._export_report("xlsx"))
        self.report_print_btn = QPushButton(self.t("Печать…", "Print…"))
        self.report_print_btn.clicked.connect(self._print_report)
        self.bios_guide_btn = QPushButton(self.t("Инструкция BIOS…", "BIOS guide…"))
        self.bios_guide_btn.clicked.connect(self._bios_guide_dialog)
        self.verify_btn = QPushButton(self.t("Сверить с Live", "Compare with Live"))
        self.verify_btn.clicked.connect(self._verify_plan)
        second_row.addWidget(QLabel(self.t("Вариант отчёта:", "Report variant:")))
        self.report_mode_combo = QComboBox()
        self.report_mode_combo.addItem(self.t("Полный — все тайминги и SPD", "Full — every timing and SPD"), "full")
        self.report_mode_combo.addItem(self.t("Краткий — первичные и ключевые", "Compact — primary and key timings"), "compact")
        self.report_mode_combo.setToolTip(self.t(
            "Влияет на HTML, PDF и печать. XLSX всегда содержит полные листы Summary/Profiles/Timings/SPD/Notes.",
            "Applies to HTML, PDF and printing. XLSX always contains all sheets Summary/Profiles/Timings/SPD/Notes.",
        ))
        saved_mode = str(self.ctx.settings.get("profiles_report_mode", "full") or "full")
        mode_index = self.report_mode_combo.findData(saved_mode)
        if mode_index >= 0:
            self.report_mode_combo.setCurrentIndex(mode_index)
        self.report_mode_combo.currentIndexChanged.connect(self._report_mode_changed)
        second_row.addWidget(self.report_mode_combo)
        for button in (self.report_html_btn, self.report_pdf_btn, self.xlsx_btn, self.report_print_btn,
                       self.bios_guide_btn, self.verify_btn):
            second_row.addWidget(button)
        second_row.addStretch(1)
        self.root.addLayout(second_row)

        filters = QHBoxLayout()
        self.search_edit = QLineEdit(str(self.ctx.settings.get("profiles_search", "") or ""))
        self.search_edit.setPlaceholderText(self.t(
            "Поиск по имени, тегам, IC, платформе, источнику…",
            "Search by name, tags, IC, platform, source…",
        ))
        self.search_edit.textChanged.connect(self._filters_changed)
        self.favorites_only = QCheckBox(self.t("Только избранные", "Favorites only"))
        self.favorites_only.setChecked(bool(self.ctx.settings.get("profiles_favorites_only", False)))
        self.favorites_only.toggled.connect(self._filters_changed)
        filters.addWidget(QLabel(self.t("Фильтр:", "Filter:")))
        filters.addWidget(self.search_edit, 1)
        filters.addWidget(self.favorites_only)
        self.root.addLayout(filters)
        self.banner = Banner(self.t(
            "Профиль — это рекомендация/расчёт. MTCO не записывает BIOS и не применяет настройки автоматически. Статус «Пройден» означает лишь зафиксированное свидетельство теста, а не гарантию стабильности.",
            "A profile is a recommendation/estimate. MTCO does not write BIOS or apply settings automatically. “Passed” only reflects recorded test evidence, not a stability guarantee.",
        ), "info")
        self.root.addWidget(self.banner)
        splitter = QSplitter(Qt.Orientation.Horizontal)
        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        self.table = make_table(
            [self.t("★", "★"), self.t("Название", "Name"), self.t("Вариант", "Variant"), self.t("Тип", "Type"), self.t("MT/s", "MT/s"),
             self.t("Риск", "Risk"), self.t("Статус", "Status"), self.t("Обновлён", "Updated"), self.t("Источник", "Source")],
            min_height=360,
        )
        self.table.setSelectionMode(self.table.SelectionMode.ExtendedSelection)
        self.table.itemSelectionChanged.connect(self._selection_changed)
        left_layout.addWidget(self.table)
        splitter.addWidget(left)

        right = QTabWidget()
        self.plan_view = QTextBrowser()
        self.plan_view.setOpenExternalLinks(False)
        right.addTab(self.plan_view, self.t("План", "Plan"))
        self.compare_view = QWidget()
        compare_layout = QVBoxLayout(self.compare_view)
        compare_layout.setContentsMargins(10, 10, 10, 10)
        self.compare_hint = QLabel(self.t("Выберите два профиля в таблице (Ctrl+клик), чтобы увидеть различия.", "Select two profiles in the table (Ctrl+click) to see differences."))
        self.compare_hint.setObjectName("Small")
        self.compare_hint.setWordWrap(True)
        compare_layout.addWidget(self.compare_hint)
        self.compare_table = make_table([self.t("Параметр", "Parameter"), self.t("A", "A"), self.t("B", "B"), self.t("Совпадает", "Same")], min_height=260)
        compare_layout.addWidget(self.compare_table, 1)
        right.addTab(self.compare_view, self.t("Сравнение", "Compare"))
        self.verify_view = QWidget()
        verify_layout = QVBoxLayout(self.verify_view)
        verify_layout.setContentsMargins(10, 10, 10, 10)
        self.verify_hint = QLabel(self.t(
            "Выберите сохранённый профиль и нажмите «Сверить с Live» после перезагрузки. "
            "Сверка сопоставляет план с текущими live-таймингами; SMBIOS и недоступные поля помечаются как «недоступно».",
            "Select a saved profile and click “Compare with Live” after reboot. The comparison checks the plan against current live timings; SMBIOS and unavailable fields are marked unavailable.",
        ))
        self.verify_hint.setObjectName("Small")
        self.verify_hint.setWordWrap(True)
        verify_layout.addWidget(self.verify_hint)
        self.verify_summary = QLabel("")
        self.verify_summary.setWordWrap(True)
        verify_layout.addWidget(self.verify_summary)
        self.verify_table = make_table([
            self.t("Параметр", "Parameter"), self.t("План", "Plan"), self.t("Факт (Live)", "Actual (Live)"),
            self.t("Статус", "Status"), self.t("Примечание", "Note"),
        ], min_height=260)
        verify_layout.addWidget(self.verify_table, 1)
        self.verify_notes = QLabel("")
        self.verify_notes.setObjectName("Small")
        self.verify_notes.setWordWrap(True)
        verify_layout.addWidget(self.verify_notes)
        right.addTab(self.verify_view, self.t("Сверка с Live", "Live check"))
        self.history_table = make_table([self.t("Время", "Time"), self.t("Действие", "Action"), self.t("Детали", "Details")], min_height=260)
        right.addTab(self.history_table, self.t("История", "History"))
        meta_page = QWidget()
        meta_layout = QFormLayout(meta_page)
        self.name_edit = QLineEdit()
        self.status_combo = QComboBox()
        for status in TestStatus:
            self.status_combo.addItem(status_label(status.value, self.language), status.value)
        self.tags_edit = QLineEdit()
        self.notes_edit = QPlainTextEdit()
        self.favorite_check = QCheckBox(self.t("Избранный профиль", "Favorite profile"))
        self.save_meta_btn = QPushButton(self.t("Сохранить метаданные", "Save metadata"))
        self.save_meta_btn.setProperty("variant", "primary")
        self.save_meta_btn.clicked.connect(self._save_meta)
        meta_layout.addRow(self.t("Название", "Name"), self.name_edit)
        meta_layout.addRow(self.t("Статус", "Status"), self.status_combo)
        meta_layout.addRow("", self.favorite_check)
        meta_layout.addRow(self.t("Теги (через запятую)", "Tags (comma-separated)"), self.tags_edit)
        meta_layout.addRow(self.t("Заметки", "Notes"), self.notes_edit)
        meta_layout.addRow("", self.save_meta_btn)
        meta_layout.addRow(QLabel(self.t("Статус можно менять вручную; для PASS/FAIL предпочтительно фиксировать результат через Stability Test с указанием свидетельства.", "Status can be changed manually; for PASS/FAIL prefer recording a result through Stability Test with evidence.")))
        right.addTab(meta_page, self.t("Метаданные", "Metadata"))
        splitter.addWidget(right)
        splitter.setSizes([700, 560])
        self.root.addWidget(splitter, 1)
        self.state.profiles_changed.connect(self.refresh)
        self.refresh()

    def on_show(self) -> None:
        self.refresh()

    def refresh(self) -> None:
        selected_ids = [r.id for r in self._selected_records()]
        self._all_records = self.ctx.profiles.list()
        query = self.search_edit.text().strip().lower()
        only_favorites = self.favorites_only.isChecked()
        self._records = []
        for record in self._all_records:
            plan = record.plan or {}
            if only_favorites and not record.is_favorite:
                continue
            haystack = " ".join([
                record.name, " ".join(record.tags), record.source, record.notes,
                str(plan.get("tier", "")), str(plan.get("memory_type", "")),
                str(plan.get("ic_label", "")), str(plan.get("platform_label", "")),
            ]).lower()
            if query and query not in haystack:
                continue
            self._records.append(record)
        rows = []
        for record in self._records:
            plan = record.plan or {}
            rows.append((
                "★" if record.is_favorite else "", record.name, plan.get("tier", "—"), plan.get("memory_type", "—"), plan.get("frequency_mts", "—"),
                risk_label(str(plan.get("risk", "")), self.language), status_label(record.status, self.language),
                (record.updated_at or "").replace("T", " ")[:16], record.source,
            ))
        fill_table(self.table, rows, empty_text="")
        self.table.blockSignals(True)
        self.table.clearSelection()
        for row, record in enumerate(self._records):
            if record.id in selected_ids:
                self.table.selectRow(row)
        self.table.blockSignals(False)
        if not self._records:
            if self._all_records:
                message = self.t("Нет профилей, соответствующих фильтру. Измените поиск или снимите «Только избранные».", "No profiles match the filter. Change the search or turn off “Favorites only”.")
            else:
                message = self.t("Профилей пока нет. Сохраните вариант в Timing Calculator или Memory Optimizer.", "No profiles yet. Save a variant in Timing Calculator or Memory Optimizer.")
            self.plan_view.setHtml("<p>" + html.escape(message) + "</p>")
            self.compare_table.setRowCount(0)
            self.history_table.setRowCount(0)
            self._clear_verification()
        else:
            if self.table.currentRow() < 0:
                self.table.selectRow(0)
            self._selection_changed()
        has = bool(self._records)
        for button in (self.export_selected_btn, self.export_all_btn, self.csv_btn, self.report_html_btn,
                       self.report_pdf_btn, self.xlsx_btn, self.report_print_btn, self.delete_btn,
                       self.bios_guide_btn, self.verify_btn):
            button.setEnabled(has)

    def _filters_changed(self) -> None:
        self.ctx.settings.set("profiles_search", self.search_edit.text())
        self.ctx.settings.set("profiles_favorites_only", bool(self.favorites_only.isChecked()))
        self.refresh()

    def _report_mode_changed(self) -> None:
        self.ctx.settings.set("profiles_report_mode", str(self.report_mode_combo.currentData() or "full"))

    def _selected_records(self):
        rows = sorted({index.row() for index in self.table.selectionModel().selectedRows()}) if self.table.selectionModel() else []
        return [self._records[row] for row in rows if 0 <= row < len(self._records)]

    def _current_record(self):
        selected = self._selected_records()
        if selected:
            return selected[0]
        row = self.table.currentRow()
        return self._records[row] if 0 <= row < len(self._records) else None

    def _selection_changed(self) -> None:
        record = self._current_record()
        if record is None:
            return
        self.plan_view.setHtml(self._plan_html(record))
        history = self.ctx.profiles.history(record.id, 100)
        fill_table(self.history_table, [((h.get("ts") or "").replace("T", " ")[:19], h.get("action"), h.get("details")) for h in history], empty_text="")
        self.name_edit.setText(record.name)
        idx = self.status_combo.findData(record.status)
        if idx >= 0:
            self.status_combo.setCurrentIndex(idx)
        self.tags_edit.setText(", ".join(record.tags))
        self.notes_edit.setPlainText(record.notes)
        self.favorite_check.setChecked(bool(record.is_favorite))
        if self._verify_record_id and self._verify_record_id != record.id:
            self._clear_verification()
        selected = self._selected_records()
        if len(selected) >= 2:
            left, right = selected[0], selected[1]
            rows = self.ctx.profiles.compare(left, right)
            fill_table(self.compare_table, [(row["parameter"], fmt(row["left"]), fmt(row["right"]), self.t("да", "yes") if row["same"] else self.t("нет", "no")) for row in rows])
            self.compare_hint.setText(self.t("Сравнение: ", "Comparison: ") + f"«{left.name}» ↔ «{right.name}». " + self.t("Latency/ПСП — расчётные оценки, не тесты.", "Latency/BW are estimates, not benchmarks."))
        else:
            self.compare_table.setRowCount(0)
            self.compare_hint.setText(self.t("Выберите два профиля в таблице (Ctrl+клик), чтобы увидеть различия.", "Select two profiles in the table (Ctrl+click) to see differences."))

    def _plan_html(self, record) -> str:
        plan = record.plan or {}
        def esc(value) -> str:
            return html.escape(fmt(value))
        timings = plan.get("timings") or {}
        rows = []
        for group in GROUP_ORDER:
            for spec in TIMING_BY_KEY.values():
                if spec.group is group and spec.key in timings:
                    label = spec.label_en if self.language == "en" else spec.label_ru
                    rows.append(f"<tr><td style='padding:3px 14px 3px 0;'>{esc(label)}</td><td style='padding:3px 0;'>{esc(timings[spec.key])}</td><td style='padding:3px 0 3px 18px;opacity:.65;'>{esc((spec.help_en if self.language == 'en' else spec.help_ru))}</td></tr>")
        for key, value in timings.items():
            if key not in TIMING_BY_KEY:
                rows.append(f"<tr><td>{esc(key)}</td><td>{esc(value)}</td><td></td></tr>")
        voltages = ", ".join(f"{k}={v} V" for k, v in (plan.get("voltages") or {}).items()) or "—"
        header = f"<h2 style='margin:0 0 4px;'>{esc(record.name)}</h2><p style='margin:0 0 12px;opacity:.7;'>{esc(plan.get('memory_type'))} · {esc(plan.get('frequency_mts'))} MT/s · {esc(plan.get('tier'))} · {esc(plan.get('goal'))}</p>"
        facts = [
            (self.t("Риск", "Risk"), f"{risk_label(str(plan.get('risk', '')), self.language)} ({fmt(plan.get('risk_score'))}/100)"),
            (self.t("Оценка CAS latency", "Estimated CAS latency"), f"{fmt(plan.get('cas_latency_ns'))} ns"),
            (self.t("Теоретическая ПСП", "Theoretical bandwidth"), f"{fmt(plan.get('bandwidth_gbs'))} GB/s"),
            (self.t("Прирост относительно референса", "Gain vs baseline"), f"latency {fmt(plan.get('latency_gain_pct'))}% · bandwidth {fmt(plan.get('bandwidth_gain_pct'))}%"),
            (self.t("DRAM IC", "DRAM IC"), f"{fmt(plan.get('ic_label'))} ({fmt(plan.get('ic_confidence'))})"),
            (self.t("Платформа", "Platform"), fmt(plan.get("platform_label"))),
            (self.t("Gear", "Gear"), fmt(plan.get("gear"))),
            (self.t("FCLK / UCLK", "FCLK / UCLK"), f"{fmt(plan.get('fclk_mhz'))} MHz · {fmt(plan.get('uclk_mode'))}"),
            (self.t("Напряжения", "Voltages"), voltages),
            (self.t("Проверка стабильности", "Stability validation"), fmt(plan.get("stability_advice") or "обязательна")),
            (self.t("Статус профиля", "Profile status"), f"{status_label(record.status, self.language)} · {self.t('записан', 'recorded')} {record.updated_at}"),
        ]
        facts_html = "".join(f"<tr><th style='text-align:left;padding:3px 14px 3px 0;vertical-align:top;'>{esc(k)}</th><td style='padding:3px 0;'>{esc(v)}</td></tr>" for k, v in facts)
        timings_html = "".join(rows)
        warnings = "".join(f"<li>{esc(w)}</li>" for w in (plan.get("warnings") or []))
        validation = "".join(f"<li>{esc(w)}</li>" for w in (plan.get("validation") or []))
        notes = "".join(f"<li>{esc(w)}</li>" for w in (plan.get("notes") or []))
        user_notes = f"<p><b>{esc(self.t('Заметки пользователя', 'User notes'))}:</b> {esc(record.notes)}</p>" if record.notes else ""
        return (
            header + f"<table style='border-collapse:collapse;'>{facts_html}</table>"
            + f"<h3>{esc(self.t('Тайминги', 'Timings'))}</h3><table style='border-collapse:collapse;'>{timings_html}</table>"
            + (f"<div style='margin-top:10px;'><b>{esc(self.t('Предупреждения', 'Warnings'))}</b><ul>{warnings}</ul></div>" if warnings else "")
            + (f"<div style='margin-top:10px;'><b>Validation</b><ul>{validation}</ul></div>" if validation else "")
            + (f"<h3>{esc(self.t('Примечания', 'Notes'))}</h3><ul>{notes}</ul>" if notes else "")
            + user_notes
        )

    # ---------------------------------------------------------------- actions
    def _sync_profile_state(self) -> None:
        self.refresh()
        self.state.profiles_changed.emit()

    def _import(self) -> None:
        path = self.get_open_path(self.t("Импорт профиля/сборника", "Import profile/bundle"), "JSON (*.json)")
        if not path:
            return
        try:
            count = self.ctx.profiles.import_bundle_json(path)
        except Exception as exc:
            self.show_error(self.t("Ошибка импорта", "Import error"), str(exc))
            return
        self._sync_profile_state()
        self.info(self.t("Импорт завершён", "Import complete"), self.t(f"Импортировано профилей: {count}. Все импортированные профили получили новые ID и статус «не тестировался».", f"Profiles imported: {count}. All imported profiles received new IDs and status 'untested'."))

    def _export_selected(self) -> None:
        selected = self._selected_records()
        if not selected:
            self.info(self.t("Ничего не выбрано", "Nothing selected"), self.t("Выберите один или несколько профилей.", "Select one or more profiles."))
            return
        if len(selected) == 1:
            path = self.get_save_path(self.t("Экспорт профиля", "Export profile"), f"{selected[0].name}.json".replace(" ", "_"), "JSON (*.json)")
            if not path:
                return
            try:
                self.ctx.profiles.export_json(selected[0].id, path)
            except Exception as exc:
                self.show_error(self.t("Ошибка экспорта", "Export error"), str(exc))
                return
        else:
            path = self.get_save_path(self.t("Экспорт профилей", "Export profiles"), "mtco_profiles.json", "JSON (*.json)")
            if not path:
                return
            try:
                self.ctx.profiles.export_profiles_json(path, [r.id for r in selected])
            except Exception as exc:
                self.show_error(self.t("Ошибка экспорта", "Export error"), str(exc))
                return
        self.info(self.t("Экспорт завершён", "Export complete"), self.t("Файл сохранён:\n", "File saved:\n") + path)

    def _export_all(self) -> None:
        path = self.get_save_path(self.t("Экспорт всех профилей", "Export all profiles"), "mtco_profiles.json", "JSON (*.json)")
        if not path:
            return
        try:
            self.ctx.profiles.export_profiles_json(path)
        except Exception as exc:
            self.show_error(self.t("Ошибка экспорта", "Export error"), str(exc))
            return
        self.info(self.t("Экспорт завершён", "Export complete"), path)

    def _export_csv(self) -> None:
        selected = self._selected_records()
        path = self.get_save_path(self.t("Экспорт CSV", "Export CSV"), "mtco_profiles.csv", "CSV (*.csv)")
        if not path:
            return
        try:
            self.ctx.profiles.export_csv(path, [r.id for r in selected] if selected else None)
        except Exception as exc:
            self.show_error(self.t("Ошибка экспорта", "Export error"), str(exc))
            return
        self.info(self.t("Экспорт завершён", "Export complete"), self.t("CSV сохранён (UTF-8 BOM для Excel):\n", "CSV saved (UTF-8 BOM for Excel):\n") + path)

    def _report_records(self):
        selected = self._selected_records()
        return selected if selected else ([self._current_record()] if self._current_record() else [])

    def _build_report_data(self, records) -> ReportData:
        hardware = self.state.hardware.to_dict() if self.state.hardware is not None else (records[0].hardware or {})
        live = self.state.live.to_dict() if self.state.live is not None else {}
        spd = [module.to_dict() for module in self.state.spd_modules]
        plans = [record.plan for record in records]
        baseline = None
        if self.state.last_optimization is not None and self.state.last_optimization.baseline is not None:
            baseline = self.state.last_optimization.baseline.to_dict()
        notes = [
            self.t("Отчёт включает выбранные профили. Расчётные значения не являются результатами тестов.", "The report includes the selected profiles. Calculated values are not test results."),
            self.t("SPD и Live-данные включены в том виде, в каком они были получены в текущей сессии.", "SPD and Live data are included as captured in the current session."),
        ]
        if len(records) > 1:
            try:
                diff_rows = self.ctx.profiles.compare(records[0], records[1])
                changed = [str(row.get("parameter")) for row in diff_rows if not row.get("same")]
                if changed:
                    notes.append(self.t(
                        f"Сравнительный отчёт: «{records[0].name}» и «{records[1].name}» различаются по полям — " + ", ".join(changed[:12]) + ".",
                        f"Comparison: “{records[0].name}” and “{records[1].name}” differ in — " + ", ".join(changed[:12]) + ".",
                    ))
            except Exception:
                pass
        return ReportData(
            language=self.language, title=self.t("Отчёт Memory Timing Calculator & Optimizer", "Memory Timing Calculator & Optimizer report"),
            hardware=hardware, live=live, spd=spd, plans=plans, baseline=baseline, extra_notes=notes,
        )

    def _export_report(self, kind: str) -> None:
        records = self._report_records()
        if not records:
            self.info(self.t("Нет профиля", "No profile"), self.t("Выберите профиль, для которого нужен отчёт.", "Select a profile to report on."))
            return
        ext = kind if kind in {"html", "pdf", "xlsx"} else "pdf"
        file_filter = {
            "html": "HTML (*.html)", "pdf": "PDF (*.pdf)", "xlsx": "Excel (*.xlsx)",
        }[ext]
        path = self.get_save_path(self.t("Сохранить отчёт", "Save report"), f"mtco_report.{ext}", file_filter)
        if not path:
            return
        if not path.lower().endswith("." + ext):
            path += "." + ext
        data = self._build_report_data(records)
        mode = str(self.report_mode_combo.currentData() or "full")
        try:
            result_path = export_xlsx(data, path) if ext == "xlsx" else export_report(data, path, mode=mode)
        except Exception as exc:
            self.show_error(self.t("Ошибка формирования отчёта", "Report error"), str(exc))
            return
        self.info(self.t("Отчёт сохранён", "Report saved"), self.t("Файл отчёта:\n", "Report file:\n") + str(result_path))

    def _print_report(self) -> None:
        records = self._report_records()
        if not records:
            self.info(self.t("Нет профиля", "No profile"), self.t("Выберите профиль, для которого нужен отчёт.", "Select a profile to report on."))
            return
        self.preview_report_print(
            self._build_report_data(records),
            mode=str(self.report_mode_combo.currentData() or "full"),
        )

    # ------------------------------------------------------- Live verification
    def _clear_verification(self) -> None:
        self.verify_result = None
        self._verify_record_id = ""
        self.verify_summary.setText("")
        self.verify_table.setRowCount(0)
        self.verify_notes.setText("")

    def _verify_plan(self) -> None:
        record = self._current_record()
        if record is None:
            self.info(self.t("Нет профиля", "No profile"), self.t("Выберите профиль для сверки.", "Select a profile to check."))
            return
        try:
            result = compare_plan_to_live(
                record.plan, self.state.live, hardware=self.state.hardware, language=self.language,
            )
        except Exception as exc:
            self.show_error(self.t("Ошибка сверки", "Verification error"), str(exc))
            return
        self.verify_result = result
        self._verify_record_id = record.id
        labels = {
            "match": self.t("Совпадает", "Match"),
            "mismatch": self.t("Расхождение", "Mismatch"),
            "unavailable": self.t("Недоступно", "Unavailable"),
            "not_supported": self.t("Не поддерживается", "Not supported"),
        }
        rows = []
        for row in result.rows:
            label = row.label_en if self.language == "en" else row.label_ru
            note = row.note_en if self.language == "en" else row.note_ru
            rows.append((label, fmt(row.planned), fmt(row.actual), labels.get(row.status, row.status), note))
        fill_table(
            self.verify_table, rows,
            empty_text=self.t("Нет полей для сверки в этом профиле.", "No fields to compare in this profile."),
        )
        self.verify_summary.setText(result.summary(self.language))
        notes = result.notes_en if self.language == "en" else result.notes_ru
        adapter = ""
        if self.state.live is not None:
            adapter = f"{self.state.live.adapter} · {self.state.live.adapter_source}"
        self.verify_notes.setText(
            (self.t("Live-источник: ", "Live source: ") + adapter + "\n" if adapter else "")
            + "\n".join("• " + note for note in notes)
        )

    # ---------------------------------------------------------- BIOS guide
    def build_bios_guide_html(self, record=None) -> str:
        record = record or self._current_record()
        if record is None:
            return ""
        hardware = self.state.hardware.to_dict() if self.state.hardware is not None else None
        return build_bios_guide_html(
            record, hardware=hardware, live=self.state.live, language=self.language,
        )

    @staticmethod
    def _bios_guide_document(html_text: str, parent=None):
        from PySide6.QtGui import QFont, QTextDocument

        document = QTextDocument(parent)
        document.setDocumentMargin(12)
        font = QFont("Segoe UI")
        font.setPointSize(9)
        document.setDefaultFont(font)
        document.setHtml(html_text)
        return document

    def export_bios_guide_file(self, record, path: str | Path, kind: str = "html") -> Path:
        """Write the BIOS guide as HTML or PDF without opening a dialog."""
        destination = Path(path)
        destination.parent.mkdir(parents=True, exist_ok=True)
        html_text = self.build_bios_guide_html(record)
        if not html_text:
            raise ValueError("No profile selected for the BIOS guide")
        if kind == "html":
            destination.write_text(html_text, encoding="utf-8")
            return destination
        if kind != "pdf":
            raise ValueError(f"Unsupported BIOS guide format: {kind}")
        from PySide6.QtGui import QPageSize
        from PySide6.QtPrintSupport import QPrinter

        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
        printer.setOutputFileName(str(destination))
        printer.setDocName("MTCO BIOS guide")
        printer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
        document = self._bios_guide_document(html_text)
        document.print_(printer)
        document.deleteLater()
        return destination

    def _bios_guide_dialog(self) -> None:
        record = self._current_record()
        if record is None:
            self.info(self.t("Нет профиля", "No profile"), self.t("Выберите профиль для инструкции BIOS.", "Select a profile for the BIOS guide."))
            return
        try:
            html_text = self.build_bios_guide_html(record)
        except Exception as exc:
            self.show_error(self.t("Ошибка инструкции", "Guide error"), str(exc))
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(self.t("Инструкция по вводу настроек в BIOS", "BIOS setup guide"))
        dialog.resize(980, 780)
        layout = QVBoxLayout(dialog)
        browser = QTextBrowser()
        browser.setOpenExternalLinks(False)
        browser.setHtml(html_text)
        layout.addWidget(browser, 1)
        buttons = QHBoxLayout()
        save_html = QPushButton(self.t("Сохранить HTML…", "Save HTML…"))
        save_pdf = QPushButton(self.t("Сохранить PDF…", "Save PDF…"))
        print_btn = QPushButton(self.t("Печать…", "Print…"))
        close_btn = QPushButton(self.t("Закрыть", "Close"))

        def save(kind: str) -> None:
            ext = "html" if kind == "html" else "pdf"
            path = self.get_save_path(
                self.t("Сохранить инструкцию BIOS", "Save BIOS guide"),
                f"mtco_bios_guide.{ext}",
                "HTML (*.html)" if ext == "html" else "PDF (*.pdf)",
            )
            if not path:
                return
            if not path.lower().endswith("." + ext):
                path += "." + ext
            try:
                saved = self.export_bios_guide_file(record, path, ext)
            except Exception as exc:
                self.show_error(self.t("Ошибка сохранения", "Save error"), str(exc))
                return
            self.info(self.t("Инструкция сохранена", "Guide saved"), self.t("Файл:\n", "File:\n") + str(saved))

        def print_guide() -> None:
            from PySide6.QtGui import QPageSize
            from PySide6.QtPrintSupport import QPrinter, QPrintPreviewDialog

            printer = QPrinter(QPrinter.PrinterMode.HighResolution)
            printer.setDocName("MTCO BIOS guide")
            printer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
            preview = QPrintPreviewDialog(printer, dialog)
            preview.setWindowTitle(self.t("Предпросмотр печати", "Print preview"))
            document = self._bios_guide_document(html_text, dialog)
            preview.paintRequested.connect(document.print_)
            preview.exec()
            document.deleteLater()

        save_html.clicked.connect(lambda: save("html"))
        save_pdf.clicked.connect(lambda: save("pdf"))
        print_btn.clicked.connect(print_guide)
        close_btn.clicked.connect(dialog.accept)
        for button in (save_html, save_pdf, print_btn):
            buttons.addWidget(button)
        buttons.addStretch(1)
        buttons.addWidget(close_btn)
        layout.addLayout(buttons)
        dialog.exec()

    def _delete(self) -> None:
        selected = self._selected_records()
        if not selected:
            return
        if QMessageBox.question(self, self.t("Удалить профили?", "Delete profiles?"), self.t(f"Удалить выбранных профилей: {len(selected)}? История этих профилей также будет удалена. Это действие нельзя отменить.", f"Delete selected profiles: {len(selected)}? Their history will also be removed. This cannot be undone.")) != QMessageBox.StandardButton.Yes:
            return
        for record in selected:
            self.ctx.profiles.delete(record.id)
        self._sync_profile_state()

    def _save_meta(self) -> None:
        record = self._current_record()
        if record is None:
            return
        name = self.name_edit.text().strip()
        if not name:
            self.show_error(self.t("Пустое имя", "Empty name"), self.t("Имя профиля не может быть пустым.", "Profile name cannot be empty."))
            return
        tags = [tag.strip() for tag in self.tags_edit.text().split(",") if tag.strip()]
        try:
            self.ctx.profiles.update_meta(
                record.id, name=name, notes=self.notes_edit.toPlainText(), tags=tags,
                status=str(self.status_combo.currentData()),
                is_favorite=bool(self.favorite_check.isChecked()),
            )
        except Exception as exc:
            self.show_error(self.t("Ошибка сохранения", "Save error"), str(exc))
            return
        self._sync_profile_state()
        self.banner.show_message(self.t("Метаданные профиля сохранены.", "Profile metadata saved."), "ok")

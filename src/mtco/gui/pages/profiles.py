"""Profiles page: library, import/export, comparison, history and report export."""

from __future__ import annotations

import html
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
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
from mtco.report_generator import ReportData, export_report
from mtco.timing_engine.definitions import GROUP_ORDER, TIMING_BY_KEY


class ProfilesPage(BasePage):
    page_key = "profiles"
    title_ru = "Профили"
    title_en = "Profiles"
    subtitle_ru = "Сохранённые варианты, импорт/экспорт, сравнение и отчёты. Профиль — это план, а не применённая настройка BIOS"
    subtitle_en = "Saved variants, import/export, comparison and reports. A profile is a plan, not an applied BIOS setting"

    def __init__(self, state: AppState, runner: TaskRunner, parent: QWidget | None = None) -> None:
        super().__init__(state, runner, parent)
        self._records = []
        top = QHBoxLayout()
        self.import_btn = QPushButton(self.t("Импорт JSON…", "Import JSON…"))
        self.import_btn.clicked.connect(self._import)
        self.export_selected_btn = QPushButton(self.t("Экспорт выбранных JSON…", "Export selected JSON…"))
        self.export_selected_btn.clicked.connect(self._export_selected)
        self.export_all_btn = QPushButton(self.t("Экспорт всех JSON…", "Export all JSON…"))
        self.export_all_btn.clicked.connect(self._export_all)
        self.csv_btn = QPushButton(self.t("Экспорт CSV…", "Export CSV…"))
        self.csv_btn.clicked.connect(self._export_csv)
        self.report_html_btn = QPushButton(self.t("Отчёт HTML…", "Report HTML…"))
        self.report_html_btn.clicked.connect(lambda: self._export_report("html"))
        self.report_pdf_btn = QPushButton(self.t("Отчёт PDF…", "Report PDF…"))
        self.report_pdf_btn.clicked.connect(lambda: self._export_report("pdf"))
        self.report_print_btn = QPushButton(self.t("Печать…", "Print…"))
        self.report_print_btn.clicked.connect(self._print_report)
        self.delete_btn = QPushButton(self.t("Удалить", "Delete"))
        self.delete_btn.setProperty("variant", "danger")
        self.delete_btn.clicked.connect(self._delete)
        for button in (self.import_btn, self.export_selected_btn, self.export_all_btn, self.csv_btn, self.report_html_btn, self.report_pdf_btn, self.report_print_btn, self.delete_btn):
            top.addWidget(button)
        top.addStretch(1)
        self.root.addLayout(top)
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
            [self.t("Название", "Name"), self.t("Вариант", "Variant"), self.t("Тип", "Type"), self.t("MT/s", "MT/s"),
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
        self.save_meta_btn = QPushButton(self.t("Сохранить метаданные", "Save metadata"))
        self.save_meta_btn.setProperty("variant", "primary")
        self.save_meta_btn.clicked.connect(self._save_meta)
        meta_layout.addRow(self.t("Название", "Name"), self.name_edit)
        meta_layout.addRow(self.t("Статус", "Status"), self.status_combo)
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
        self._records = self.ctx.profiles.list()
        rows = []
        for record in self._records:
            plan = record.plan or {}
            rows.append((
                record.name, plan.get("tier", "—"), plan.get("memory_type", "—"), plan.get("frequency_mts", "—"),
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
            self.plan_view.setHtml("<p>" + html.escape(self.t("Профилей пока нет. Сохраните вариант в Timing Calculator или Memory Optimizer.", "No profiles yet. Save a variant in Timing Calculator or Memory Optimizer.")) + "</p>")
            self.compare_table.setRowCount(0)
            self.history_table.setRowCount(0)
        else:
            if self.table.currentRow() < 0:
                self.table.selectRow(0)
            self._selection_changed()
        has = bool(self._records)
        for button in (self.export_selected_btn, self.export_all_btn, self.csv_btn, self.report_html_btn, self.report_pdf_btn, self.report_print_btn, self.delete_btn):
            button.setEnabled(has)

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
        return ReportData(
            language=self.language, title=self.t("Отчёт Memory Timing Calculator & Optimizer", "Memory Timing Calculator & Optimizer report"),
            hardware=hardware, live=live, spd=spd, plans=plans, baseline=baseline, extra_notes=notes,
        )

    def _export_report(self, kind: str) -> None:
        records = self._report_records()
        if not records:
            self.info(self.t("Нет профиля", "No profile"), self.t("Выберите профиль, для которого нужен отчёт.", "Select a profile to report on."))
            return
        ext = "html" if kind == "html" else "pdf"
        path = self.get_save_path(self.t("Сохранить отчёт", "Save report"), f"mtco_report.{ext}", "HTML (*.html)" if kind == "html" else "PDF (*.pdf)")
        if not path:
            return
        data = self._build_report_data(records)
        try:
            result_path = export_report(data, path)
        except Exception as exc:
            self.show_error(self.t("Ошибка формирования отчёта", "Report error"), str(exc))
            return
        self.info(self.t("Отчёт сохранён", "Report saved"), self.t("Файл отчёта:\n", "Report file:\n") + str(result_path))

    def _print_report(self) -> None:
        records = self._report_records()
        if not records:
            self.info(self.t("Нет профиля", "No profile"), self.t("Выберите профиль, для которого нужен отчёт.", "Select a profile to report on."))
            return
        self.preview_report_print(self._build_report_data(records))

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
            self.ctx.profiles.update_meta(record.id, name=name, notes=self.notes_edit.toPlainText(), tags=tags, status=str(self.status_combo.currentData()))
        except Exception as exc:
            self.show_error(self.t("Ошибка сохранения", "Save error"), str(exc))
            return
        self._sync_profile_state()
        self.banner.show_message(self.t("Метаданные профиля сохранены.", "Profile metadata saved."), "ok")

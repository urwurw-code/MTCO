"""Stability Test page: tool discovery, launch/poll, evidence capture."""

from __future__ import annotations

import time
from pathlib import Path

from PySide6.QtCore import QTimer, QUrl, Qt
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSplitter,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from mtco.core.models import utc_now
from mtco.gui.dialogs import RecordResultDialog
from mtco.gui.formatting import fmt, status_label, status_tone
from mtco.gui.i18n import lt
from mtco.gui.pages.base import BasePage
from mtco.gui.state import AppState
from mtco.gui.widgets import Banner, Card, fill_table, make_table
from mtco.gui.workers import TaskRunner
from mtco.stability_testing import STABILITY_WARNINGS
from mtco.stability_testing.adapters import ADAPTER_BY_ID


class StabilityPage(BasePage):
    page_key = "stability"
    title_ru = "Стабильность"
    title_en = "Stability"
    subtitle_ru = "Запуск установленных инструментов, сбор логов и осторожная фиксация результата без ложных PASS"
    subtitle_en = "Launch installed tools, collect logs and record results conservatively without false PASSes"

    def __init__(self, state: AppState, runner: TaskRunner, parent: QWidget | None = None) -> None:
        super().__init__(state, runner, parent)
        self.ctx.stability._data_dir = self.ctx.paths.root
        self.tools: list[dict] = []
        self.active_run_id: str | None = None
        self._launching = False
        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self._poll)

        warning = Banner("\n".join("• " + w for w in STABILITY_WARNINGS), "warn")
        self.root.addWidget(warning)
        self.banner = Banner("", "info")
        self.root.addWidget(self.banner)

        self.control_card = Card(self.t("Запуск и управление", "Launch and control"))
        self.control_card.body.addWidget(QLabel(self.t("Инструмент", "Tool")))
        self.tool_combo = QComboBox()
        self.tool_combo.currentIndexChanged.connect(self._tool_changed)
        self.control_card.body.addWidget(self.tool_combo)
        self.tool_info = QLabel("")
        self.tool_info.setObjectName("Small")
        self.tool_info.setWordWrap(True)
        self.control_card.body.addWidget(self.tool_info)
        path_row = QHBoxLayout()
        self.path_edit = QLineEdit()
        self.path_edit.setPlaceholderText(self.t("Путь к исполняемому файлу инструмента (если не найден автоматически)", "Path to the tool executable (if not auto-detected)"))
        browse = QPushButton(self.t("Обзор…", "Browse…"))
        browse.clicked.connect(self._browse_tool)
        save_path = QPushButton(self.t("Запомнить путь", "Remember path"))
        save_path.clicked.connect(self._remember_path)
        path_row.addWidget(self.path_edit, 1)
        path_row.addWidget(browse)
        path_row.addWidget(save_path)
        self.control_card.body.addLayout(path_row)
        args_row = QHBoxLayout()
        args_row.addWidget(QLabel(self.t("Аргументы (необязательно):", "Arguments (optional):")))
        self.args_edit = QLineEdit()
        self.args_edit.setPlaceholderText(self.t("Передаются только если вы уверены в синтаксисе конкретной версии инструмента", "Passed only if you are sure of this tool version's syntax"))
        args_row.addWidget(self.args_edit, 1)
        self.control_card.body.addLayout(args_row)
        profile_row = QHBoxLayout()
        profile_row.addWidget(QLabel(self.t("Профиль для привязки:", "Profile to associate:")))
        self.profile_combo = QComboBox()
        profile_row.addWidget(self.profile_combo, 1)
        self.launch_btn = QPushButton(self.t("Запустить инструмент", "Launch tool"))
        self.launch_btn.setProperty("variant", "primary")
        self.launch_btn.clicked.connect(self._launch)
        self.record_btn = QPushButton(self.t("Зафиксировать результат вручную (PASS/FAIL)…", "Record result manually (PASS/FAIL)…"))
        self.record_btn.clicked.connect(self._record_result)
        self.open_log_btn = QPushButton(self.t("Открыть лог/отчёт", "Open log/report"))
        self.open_log_btn.clicked.connect(self._open_log)
        profile_row.addWidget(self.launch_btn)
        profile_row.addWidget(self.record_btn)
        profile_row.addWidget(self.open_log_btn)
        self.control_card.body.addLayout(profile_row)
        self.status_label = QLabel("")
        self.status_label.setObjectName("Small")
        self.status_label.setWordWrap(True)
        self.control_card.body.addWidget(self.status_label)
        self.root.addWidget(self.control_card)

        splitter = QSplitter(Qt.Orientation.Vertical)
        self.runs_table = make_table(
            [self.t("Начало", "Started"), self.t("Инструмент", "Tool"), self.t("Профиль", "Profile"), self.t("Статус", "Status"),
             self.t("Код выхода", "Exit code"), self.t("Ошибок", "Errors"), self.t("WHEA / температура", "WHEA / temperature"),
             self.t("Свидетельство / источник", "Evidence / source"), self.t("Путь к логу", "Log path")],
            min_height=220,
        )
        self.runs_table.itemSelectionChanged.connect(self._show_run)
        splitter.addWidget(self.runs_table)
        self.detail = QTextBrowser()
        self.detail.setStyleSheet("QTextBrowser { border: 1px solid palette(mid); border-radius: 8px; padding: 10px; }")
        splitter.addWidget(self.detail)
        splitter.setSizes([300, 180])
        self.root.addWidget(splitter, 1)

        self._runs = []
        self.refresh()
        self._reattach_running()
        self.state.profiles_changed.connect(self._refresh_profiles)
        self.state.hardware_changed.connect(self._reattach_running)

    def on_show(self) -> None:
        self._refresh_profiles()
        self._refresh_runs()
        self._reattach_running()

    def _reattach_running(self) -> None:
        if self.active_run_id is not None:
            return
        running = self.ctx.stability.running_ids()
        if running:
            self.active_run_id = running[0]
            self.timer.start()
            self._update_active_status()

    def refresh(self) -> None:
        current_tool = self.tool_combo.currentData()
        self.tools = self.ctx.stability.tools()
        self.tool_combo.blockSignals(True)
        self.tool_combo.clear()
        for tool in self.tools:
            suffix = "" if tool["available"] or not tool["can_launch"] else self.t(" (не найден)", " (not found)")
            self.tool_combo.addItem(tool["name"] + suffix, tool["id"])
        idx = self.tool_combo.findData(current_tool)
        self.tool_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self.tool_combo.blockSignals(False)
        self._tool_changed()
        self._refresh_profiles()
        self._refresh_runs()

    def _refresh_profiles(self) -> None:
        current = self.profile_combo.currentData()
        self.profile_combo.blockSignals(True)
        self.profile_combo.clear()
        self.profile_combo.addItem(self.t("Без привязки", "Not associated"), "")
        for record in self.ctx.profiles.list():
            self.profile_combo.addItem(f"{record.name} [{record.plan.get('frequency_mts', '?')} MT/s · {status_label(record.status, self.language)}]", record.id)
        idx = self.profile_combo.findData(current)
        self.profile_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self.profile_combo.blockSignals(False)

    def _tool(self) -> dict | None:
        tool_id = self.tool_combo.currentData()
        return next((t for t in self.tools if t["id"] == tool_id), None)

    def _tool_changed(self) -> None:
        tool = self._tool()
        if tool is None:
            return
        adapter = ADAPTER_BY_ID.get(tool["id"])
        self.path_edit.setText(tool.get("configured_path") or tool.get("detected_path") or "")
        self.path_edit.setEnabled(bool(tool["can_launch"]))
        self.args_edit.setEnabled(bool(tool["can_launch"]))
        self.launch_btn.setEnabled(bool(tool["can_launch"]) and not self._launching)
        self.tool_info.setText((tool.get("description") or "") + " " + (tool.get("note") or ""))
        if not tool["can_launch"]:
            self.status_label.setText(self.t("Этот инструмент загрузочный: запуск из Windows не поддерживается. Используйте «Зафиксировать результат вручную» после отчёта MemTest86.", "This tool is bootable: launching from Windows is not supported. Use “Record result manually” after the MemTest86 report."))
        elif self.active_run_id is None:
            self.status_label.setText("")

    def _browse_tool(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, self.t("Выберите исполняемый файл", "Select executable"), "", self.t("Программы (*.exe);;Все файлы (*.*)", "Programs (*.exe);;All files (*.*)"))
        if path:
            self.path_edit.setText(path)

    def _remember_path(self) -> None:
        tool = self._tool()
        if tool is None:
            return
        self.ctx.stability.set_configured_path(tool["id"], self.path_edit.text().strip())
        self.banner.show_message(self.t("Путь к инструменту сохранён в настройках.", "Tool path saved in settings."), "ok")
        self.refresh()

    def _profile_id(self) -> str:
        return str(self.profile_combo.currentData() or "")

    def _launch(self) -> None:
        tool = self._tool()
        if tool is None:
            return
        if self.active_run_id is not None:
            self.banner.show_message(self.t("Уже выполняется другой тест; дождитесь его завершения или зафиксируйте результат вручную.", "Another test is still running; wait for it to finish or record a manual result."), "warn")
            return
        self._launching = True
        self.launch_btn.setEnabled(False)
        tool_id = tool["id"]
        exe_path = self.path_edit.text().strip()
        arguments = self.args_edit.text().strip()
        profile_id = self._profile_id()
        self.runner.submit(
            self.ctx.stability.launch, tool_id, profile_id=profile_id, exe_path=exe_path, arguments=arguments,
            on_result=self._launch_finished,
            on_error=self._launch_failed,
            on_finished=self._launch_done,
        )

    def _launch_finished(self, run) -> None:
        self.active_run_id = run.id
        self._refresh_runs()
        self.timer.start()
        self.banner.show_message(self.t("Инструмент запущен. Выберите тест памяти в его окне (если он интерактивный). MTCO не применяет никаких настроек.", "Tool launched. Select the memory test in its window if interactive. MTCO does not apply any settings."), "info")
        self._update_active_status()

    def _launch_failed(self, error: str) -> None:
        self.show_error(self.t("Не удалось запустить тест", "Could not launch the test"), error)
        self._refresh_runs()

    def _launch_done(self) -> None:
        self._launching = False
        tool = self._tool()
        self.launch_btn.setEnabled(bool(tool and tool["can_launch"]))

    def _update_active_status(self) -> None:
        if self.active_run_id is None:
            return
        meta = self.ctx.stability._run_meta.get(self.active_run_id, {})
        started = float(meta.get("started_ts", time.time()))
        elapsed = int(time.time() - started)
        run = self.ctx.test_repo.get(self.active_run_id)
        name = run.tool if run else self.t("инструмент", "tool")
        self.status_label.setText(self.t("Выполняется: ", "Running: ") + f"{name} — {elapsed} {self.t('с', 's')}. " + self.t("Процесс работает; не выключайте питание. Статус в таблице обновится после завершения.", "Process is running; do not cut power. The table status updates when it exits."))

    def _poll(self) -> None:
        if self.active_run_id is None:
            self.timer.stop()
            return
        still_running, exit_code = self.ctx.stability.poll(self.active_run_id)
        if still_running:
            self._update_active_status()
            return
        run_id = self.active_run_id
        self.active_run_id = None
        self.timer.stop()
        self.status_label.setText(self.t("Процесс завершён. Собираю логи (в фоне)…", "Process exited. Collecting logs (background)…"))
        self.runner.submit(
            self.ctx.stability.finalize, run_id, exit_code,
            on_result=self._finalized,
            on_error=self._finalize_failed,
            on_finished=self._launch_done,
        )

    def _finalized(self, run) -> None:
        self._refresh_runs()
        self._refresh_profiles()
        self.state.profiles_changed.emit()
        if run.status == "passed":
            message = self.t("Тест завершён. Внимание: PASS не выставлен автоматически без проверяемого парсера; подтвердите результат вручную по отчёту.", "Test finished. Note: PASS is not assigned automatically without a verified parser; confirm the result manually from the report.")
            tone = "info"
        elif run.status == "failed":
            message = self.t(f"Тест завершён со статусом FAILED (код выхода: {fmt(run.exit_code)}; ошибок по свидетельству: {fmt(run.errors)}). Верните предыдущий стабильный профиль в BIOS и повторите проверку.", f"Test finished as FAILED (exit code: {fmt(run.exit_code)}; evidence errors: {fmt(run.errors)}). Restore the previous stable BIOS profile and retest.")
            tone = "bad"
        else:
            message = self.t("Процесс завершён, но PASS автоматически не подтверждён: просмотрите отчёт инструмента и используйте «Зафиксировать результат вручную».", "Process exited, but PASS was not confirmed automatically: review the tool report and use “Record result manually”.")
            tone = "warn"
        metrics = []
        if run.whea_errors is not None:
            metrics.append(f"WHEA-Logger: {run.whea_errors}")
        if run.max_cpu_temp_c is not None:
            metrics.append(f"CPU/ACPI max {run.max_cpu_temp_c:g} °C")
        if run.max_spd_temp_c is not None:
            metrics.append(f"SPD hub max {run.max_spd_temp_c:g} °C")
        if run.monitor_samples:
            metrics.append(self.t(f"температурных проб: {run.monitor_samples}", f"temperature samples: {run.monitor_samples}"))
        if metrics:
            message += " " + "; ".join(metrics) + "."
        self.status_label.setText(message)
        self.banner.show_message(message, tone)

    def _finalize_failed(self, error: str) -> None:
        self.show_error(self.t("Ошибка обработки результата", "Result processing error"), error)
        self._refresh_runs()

    def _refresh_runs(self) -> None:
        self._runs = self.ctx.test_repo.list()
        rows = []
        for run in self._runs:
            started = (run.started_at or "").replace("T", " ")[:19]
            source = run.error_count_source or "—"
            monitor = []
            if run.whea_errors is not None:
                monitor.append(f"{self.t('WHEA', 'WHEA')} {run.whea_errors}")
            temps = [value for value in (run.max_cpu_temp_c, run.max_spd_temp_c) if value is not None]
            if temps:
                monitor.append(f"{max(temps):g} °C")
            if run.monitor_samples:
                monitor.append(f"×{run.monitor_samples}")
            rows.append((
                started, run.tool, run.profile_name or "—", status_label(run.status, self.language),
                fmt(run.exit_code), fmt(run.errors), ", ".join(monitor) or "—",
                f"{source}: {run.evidence or run.notes}", run.log_path or "—",
            ))
        fill_table(self.runs_table, rows, tone_column=3, tone_map=status_tone, empty_text="")
        if self._runs:
            self.runs_table.selectRow(0)
            self._show_run()
        else:
            self.detail.setHtml("<p>" + self.t("Запусков тестов ещё не было. Установите инструмент, укажите путь и запустите его; либо зафиксируйте результат внешнего теста вручную.", "No test runs yet. Install a tool, point to its executable and launch it; or record an external test result manually.") + "</p>")

    def _selected_run(self):
        row = self.runs_table.currentRow()
        return self._runs[row] if 0 <= row < len(self._runs) else None

    def _show_run(self) -> None:
        run = self._selected_run()
        if run is None:
            return
        def esc(value) -> str:
            import html
            return html.escape(str(value if value is not None else "—"))
        parts = [
            f"<h3 style='margin-top:0;'>{esc(run.tool)} — {esc(status_label(run.status, self.language))}</h3>",
            f"<p><b>ID:</b> {esc(run.id)} · <b>{self.t('Профиль', 'Profile')}:</b> {esc(run.profile_name or '—')}</p>",
            f"<p><b>{self.t('Команда', 'Command')}:</b> <code>{esc(run.command or '—')}</code></p>",
            f"<p><b>{self.t('Начало / завершение', 'Started / finished')}:</b> {esc(run.started_at or '—')} / {esc(run.finished_at or '—')}</p>",
            f"<p><b>{self.t('Код выхода / ошибок', 'Exit code / errors')}:</b> {esc(fmt(run.exit_code))} / {esc(fmt(run.errors))} ({esc(run.error_count_source or '—')})</p>",
            f"<p><b>{self.t('Свидетельство', 'Evidence')}:</b> {esc(run.evidence or '—')}</p>",
            f"<p><b>{self.t('WHEA / температура', 'WHEA / temperature')}:</b> "
            f"WHEA={esc(fmt(run.whea_errors))}, CPU/ACPI={esc(fmt(run.max_cpu_temp_c))} °C, "
            f"SPD={esc(fmt(run.max_spd_temp_c))} °C, {self.t('проб', 'samples')}={esc(fmt(run.monitor_samples))}, "
            f"{self.t('длительность', 'duration')}={esc(fmt(run.duration_s))} {self.t('с', 's')}</p>",
            f"<p><b>{self.t('Файл метрик', 'Metrics file')}:</b> {esc(run.monitor_path or '—')}</p>",
            f"<p><b>{self.t('Примечания', 'Notes')}:</b> {esc(run.notes or '—')}</p>",
            f"<p><b>{self.t('Лог', 'Log')}:</b> {esc(run.log_path or '—')}</p>",
            f"<p style='opacity:.7;'>{self.t('Статус PASS — это ваша фиксация по отчёту инструмента; MTCO не гарантирует отсутствие скрытых ошибок. FAILED по коду выхода или эвристике лога также требует проверки человеком.', 'PASS is your confirmation based on the tool report; MTCO does not guarantee that no hidden errors exist. FAILED from exit code or log heuristics also needs human review.')}</p>",
        ]
        self.detail.setHtml("".join(parts))

    def _record_result(self) -> None:
        tool = self._tool()
        dialog = RecordResultDialog(
            self, profiles=self.ctx.profiles.list(), tools=self.tools,
            default_tool=(tool["id"] if tool else "memtest86"), default_profile=self._profile_id(),
        )
        if dialog.exec() != RecordResultDialog.DialogCode.Accepted:
            return
        payload = dialog.result_payload()
        if payload["passed"] and not payload["evidence_path"]:
            from PySide6.QtWidgets import QMessageBox
            answer = QMessageBox.question(self, self.t("Нет файла отчёта", "No report file"), self.t("Вы не указали путь к отчёту/логу. Всё равно зафиксировать PASS как ваше подтверждение?", "You did not specify a report/log path. Record PASS anyway as your confirmation?"))
            if answer != QMessageBox.StandardButton.Yes:
                return
        try:
            run = self.ctx.stability.record_external(
                payload["tool_id"], profile_id=payload["profile_id"], passed=payload["passed"],
                errors=payload["errors"], evidence_path=payload["evidence_path"], notes=payload["notes"],
            )
        except Exception as exc:
            self.show_error(self.t("Ошибка фиксации", "Record error"), str(exc))
            return
        self._refresh_profiles()
        self._refresh_runs()
        self.state.profiles_changed.emit()
        self.banner.show_message(self.t("Результат зафиксирован как подтверждённый пользователем. Это не автоматический PASS.", "Result recorded as user-confirmed. This is not an automatic PASS."), "ok")

    def _open_log(self) -> None:
        run = self._selected_run()
        if run is None or not run.log_path:
            self.info(self.t("Лог не найден", "No log"), self.t("У выбранного запуска нет пути к существующему логу/отчёту.", "The selected run has no existing log/report path."))
            return
        path = Path(run.log_path)
        if not path.exists():
            self.info(self.t("Файл не найден", "File not found"), run.log_path)
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

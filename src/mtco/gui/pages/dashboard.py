"""Dashboard: system summary, live clocks and quick actions."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from mtco.gui.formatting import confidence_label, fmt, risk_label
from mtco.gui.pages.base import BasePage
from mtco.gui.state import AppState
from mtco.gui.theme import tokens
from mtco.gui.widgets import Banner, BarChart, Card, StatCard, section_title, small_label
from mtco.gui.i18n import lt
from mtco.gui.workers import TaskRunner


class DashboardPage(BasePage):
    page_key = "dashboard"
    title_ru = "Обзор системы"
    title_en = "System dashboard"
    subtitle_ru = "Оборудование, текущие параметры памяти и быстрый переход к расчёту таймингов"
    subtitle_en = "Hardware, current memory parameters and a shortcut to timing calculation"

    def __init__(self, state: AppState, runner: TaskRunner, parent: QWidget | None = None) -> None:
        super().__init__(state, runner, parent)
        self._cards: dict[str, StatCard] = {}
        top = QHBoxLayout()
        top.setSpacing(12)
        for key, title in (
            ("cpu", "Процессор"), ("board", "Материнская плата"), ("memory", "Память"),
            ("live", "Текущая частота"),
        ):
            card = StatCard(self.t(title, {"Процессор": "Processor", "Материнская плата": "Motherboard", "Память": "Memory", "Текущая частота": "Current frequency"}[title]))
            self._cards[key] = card
            top.addWidget(card, 1)
        self.root.addLayout(top)

        self.banner = Banner("", "info")
        self.root.addWidget(self.banner)

        middle = QHBoxLayout()
        middle.setSpacing(12)
        self.summary_card = Card(self.t("Система и топология памяти", "System and memory topology"))
        self.summary_label = QLabel("")
        self.summary_label.setWordWrap(True)
        self.summary_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.summary_card.body.addWidget(self.summary_label)
        self.summary_card.body.addSpacing(4)
        self.spd_summary = QLabel("")
        self.spd_summary.setWordWrap(True)
        self.spd_summary.setObjectName("Muted")
        self.summary_card.body.addWidget(self.spd_summary)
        middle.addWidget(self.summary_card, 3)

        self.mode_card = Card(self.t("Режим контроллера памяти", "Memory controller mode"))
        self.mode_label = QLabel("")
        self.mode_label.setWordWrap(True)
        self.mode_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.mode_card.body.addWidget(self.mode_label)
        self.mode_card.body.addSpacing(4)
        self.source_label = QLabel("")
        self.source_label.setWordWrap(True)
        self.source_label.setObjectName("Small")
        self.mode_card.body.addWidget(self.source_label)
        middle.addWidget(self.mode_card, 2)
        self.root.addLayout(middle)

        charts = QHBoxLayout()
        charts.setSpacing(12)
        self.timing_chart = BarChart(self.t("Текущие тайминги (Live), такты", "Current timings (Live), cycles"), "T", value_fmt="{:.0f}")
        self.spd_chart = BarChart(self.t("Профили SPD: частота, MT/s", "SPD profiles: frequency, MT/s"), "MT/s", value_fmt="{:.0f}")
        charts.addWidget(self.timing_chart, 1)
        charts.addWidget(self.spd_chart, 1)
        self.root.addLayout(charts, 1)

        actions = QHBoxLayout()
        self.refresh_btn = QPushButton(self.t("Обновить оборудование и Live", "Refresh hardware and Live"))
        self.refresh_btn.setProperty("variant", "primary")
        self.refresh_btn.clicked.connect(lambda: self.window().refresh_all())
        self.spd_btn = QPushButton(self.t("Прочитать SPD", "Read SPD"))
        self.spd_btn.clicked.connect(lambda: self.window().read_spd_async())
        self.opt_btn = QPushButton(self.t("Перейти к оптимизатору", "Open Memory Optimizer"))
        self.opt_btn.clicked.connect(lambda: self.window().navigate("optimizer"))
        self.details_btn = QPushButton(self.t("Подробные данные", "Detailed data"))
        self.details_btn.clicked.connect(lambda: self.window().navigate("memory"))
        for button in (self.refresh_btn, self.spd_btn, self.opt_btn, self.details_btn):
            actions.addWidget(button)
        actions.addStretch(1)
        self.root.addLayout(actions)
        self.scan_label = QLabel("")
        self.scan_label.setObjectName("Small")
        self.scan_label.setWordWrap(True)
        self.root.addWidget(self.scan_label)

        self.state.hardware_changed.connect(self.refresh)
        self.state.live_changed.connect(self.refresh)
        self.state.spd_changed.connect(self.refresh)
        self.state.scan_changed.connect(self.refresh)
        self.refresh()

    def on_show(self) -> None:
        self.refresh()

    def refresh(self) -> None:
        hw = self.state.hardware
        live = self.state.live
        if self.state.scanning:
            self.scan_label.setText(self.t("Выполняется фоновое сканирование: ", "Background scan in progress: ") + (self.state.scan_stage or "…"))
        elif self.state.scan_error:
            self.scan_label.setText(self.t("Сканирование завершилось с замечаниями: ", "Scan finished with notes: ") + self.state.scan_error)
        else:
            self.scan_label.setText(self.t("Данные обновляются в фоновом режиме; интерфейс остаётся отзывчивым при недоступных аппаратных интерфейсах.", "Data refresh runs in the background; the UI stays responsive when hardware interfaces are unavailable."))
        self.refresh_btn.setEnabled(not self.state.scanning)
        self.spd_btn.setEnabled(not self.state.scanning)
        if hw is None:
            self._cards["cpu"].set("—", self.t("Ожидание данных", "Waiting for data"))
            self._cards["board"].set("—", "")
            self._cards["memory"].set("—", "")
            self._cards["live"].set("—", "")
            self.summary_label.setText(self.t("Данные ещё не получены. Нажмите «Обновить оборудование и Live».", "No data yet. Press “Refresh hardware and Live”."))
            self.mode_label.setText("—")
            self.source_label.setText("")
            self.spd_summary.setText("")
            self.timing_chart.set_data([])
            self.spd_chart.set_data([])
            self.banner.show_message(self.t("Аппаратные интерфейсы могут быть недоступны без прав администратора, драйвера PawnIO или в виртуальной машине. В этом случае используйте ручной ввод оборудования и импорт SPD BIN.", "Hardware interfaces may be unavailable without administrator rights, the PawnIO driver or inside a VM. Use manual hardware entry and SPD BIN import in that case."), "info")
            return

        cpu, mb = hw.cpu, hw.motherboard
        self._cards["cpu"].set(cpu.name, f"{cpu.generation} · {cpu.platform or self.t('платформа не определена', 'platform unknown')}")
        self._cards["board"].set(f"{mb.vendor} {mb.model}", f"{mb.chipset or '—'} · BIOS {mb.bios_version or '—'}")
        total = hw.total_memory_gib
        self._cards["memory"].set(
            f"{total:g} {self.t('ГиБ', 'GiB')}" if total else "—",
            f"{hw.memory_type.value} · {hw.used_slots} {self.t('мод.', 'DIMMs')} · {hw.channels_populated} {self.t('кан.', 'ch.')} · {hw.topology.split(',')[0] if hw.topology else '—'}",
        )
        if live is not None:
            self._cards["live"].set(
                f"{fmt(live.clock.effective_mts, '—')} MT/s",
                f"DCLK {fmt(live.clock.dclk_mhz, '—')} {self.t('МГц', 'MHz')} · {live.clock.gear or live.clock.uclk_mode or '—'}",
            )
        else:
            self._cards["live"].set("—", self.t("Live-данные не получены", "No Live data"))

        summary_lines = [
            f"<b>{self.t('Платформа', 'Platform')}:</b> {hw.platform_profile_label or self.t('не распознана', 'not recognised')}",
            f"<b>{self.t('Топология', 'Topology')}:</b> {hw.topology or '—'}",
            f"<b>IMC:</b> {cpu.imc or '—'}",
            f"<b>{self.t('Слоты', 'Modules')}:</b> {hw.used_slots} / {mb.dimm_slots or '—'} · {self.t('каналов', 'channels')}: {hw.channels_populated}",
        ]
        summary_lines.append(
            f"<b>{self.t('Чипсет', 'Chipset')}:</b> {mb.chipset or '—'} · {confidence_label(mb.chipset_confidence, self.language)} ({mb.chipset_source})"
        )
        if hw.manual_entry:
            summary_lines.append(f"<b>{self.t('Источник', 'Source')}:</b> {self.t('ручной ввод пользователя', 'manual user input')}")
        self.summary_label.setText("<br>".join(summary_lines))
        self.spd_summary.setText(self._spd_summary_text(hw))

        if live:
            mode_lines = [
                f"<b>{self.t('Gear', 'Gear')}:</b> {live.clock.gear or '—'}",
                f"<b>FCLK:</b> {fmt(live.clock.fclk_mhz)} · <b>UCLK:</b> {live.clock.uclk_mhz or '—'}",
                f"<b>{self.t('Режим', 'Mode')}:</b> {live.clock.uclk_mode or '—'}",
                f"<b>Command Rate:</b> {live.clock.command_rate or '—'}",
                f"<b>{self.t('Адаптер', 'Adapter')}:</b> {live.adapter}",
            ]
            self.mode_label.setText("<br>".join(mode_lines))
            self.source_label.setText(
                f"{self.t('Источник', 'Source')}: {live.clock.source}. "
                f"{self.t('Достоверность', 'Confidence')}: {confidence_label(live.clock.confidence, self.language)}. "
                + (self.t("Это не является измерением реального времени, если источник — только SMBIOS.", "This is not a real-time measurement when the source is SMBIOS only.") if live.adapter == "smbios" else "")
            )
        else:
            self.mode_label.setText("—")
            self.source_label.setText("")
        self.timing_chart.set_data(self._timing_chart_data())
        self.spd_chart.set_data(self._spd_chart_data())

        messages: list[str] = []
        if hw.warnings:
            messages.extend(hw.warnings[:2])
        if live and live.notes:
            messages.extend(live.notes[:2])
        if self.state.spd_error:
            messages.append(self.t("SPD не прочитан: ", "SPD not read: ") + self.state.spd_error)
        if messages:
            self.banner.show_message(" • ".join(messages), "warn" if (not live or live.adapter == "smbios" or self.state.spd_error) else "info")
        elif live is None:
            self.banner.show_message(self.t("Live-чтение ещё не выполнялось.", "Live reading has not run yet."), "info")
        else:
            self.banner.clear()

    def _spd_summary_text(self, hw) -> str:
        hw_spd = self.state.hardware_spd()
        loaded = len(self.state.spd_modules) - len(hw_spd)
        if not self.state.spd_modules:
            text = self.t("SPD: данных нет. Нажмите «Прочитать SPD» (нужны PawnIO и права администратора) или откройте BIN на вкладке SPD Reader.", "SPD: no data. Press “Read SPD” (PawnIO and administrator rights required) or open a BIN file on the SPD Reader tab.")
            return text
        parts: list[str] = []
        if hw_spd:
            first = hw_spd[0]
            parts.append(
                f"{self.t('SPD с оборудования', 'Hardware SPD')}: {len(hw_spd)} × {first.module_manufacturer} {first.memory_type} "
                f"{first.capacity_gb:g} GB, DRAM {first.dram_manufacturer or '—'}"
                + (f", {self.t('t°', 'temp')} {first.temperature_c:g} °C" if first.temperature_c is not None else "")
            )
            names = [p.name for p in first.profiles if p.kind in ("XMP", "EXPO")]
            if names:
                parts.append(f"{self.t('Профили', 'Profiles')}: {', '.join(names[:3])}")
            parts.append(self.t("DRAM-чип по бренду модуля не определяется; выберите его вручную в IC Database для точного расчёта.", "The DRAM die is not identified from the module brand; choose it manually in IC Database for a specific calculation."))
        if loaded:
            parts.append(self.t(f"Загружено BIN-файлов: {loaded}", f"Loaded BIN files: {loaded}"))
        return " ".join(parts)

    def _timing_chart_data(self) -> list[tuple[str, float | None, str]]:
        live = self.state.live
        if not live:
            return []
        data = []
        for key in ("tCL", "tRCD", "tRP", "tRAS"):
            reading = live.timing(key)
            data.append((key, float(reading.value) if reading and reading.value is not None else None, ""))
        return data

    def _spd_chart_data(self) -> list[tuple[str, float | None, str]]:
        modules = self.state.hardware_spd() or self.state.spd_modules[:1]
        if not modules:
            return []
        profile_list = modules[0].profiles
        if not profile_list:
            return []
        data: list[tuple[str, float | None, str]] = []
        for index, profile in enumerate(profile_list[:8]):
            label = profile.name if len(profile.name) <= 22 else profile.name[:21] + "…"
            data.append((f"{label}", float(profile.frequency_mts) if profile.frequency_mts else None, ""))
        return data

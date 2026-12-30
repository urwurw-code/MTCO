"""Memory Optimizer page: goal-driven Safe/Balanced/Performance/Extreme proposals."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QSplitter,
    QTabWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from mtco.core.models import OptimizationGoal, TimingPlan, VariantTier
from mtco.core.platforms import load_platforms
from mtco.gui.formatting import fmt, risk_label, risk_tone
from mtco.gui.i18n import lt
from mtco.gui.pages.base import BasePage
from mtco.gui.reporting import build_calculation_report, report_filename
from mtco.gui.state import AppState
from mtco.gui.theme import risk_color, tokens
from mtco.gui.widgets import Banner, BarChart, Card, StatCard, make_table
from mtco.gui.workers import TaskRunner
from mtco.memory_optimizer import MemoryOptimizer, OptimizationResult
from mtco.timing_engine import CalculatorRequest
from mtco.timing_engine.definitions import TIMING_BY_KEY
from mtco.timing_engine.tables import TIER_LABELS, valid_frequency_range

TIERS = (VariantTier.SAFE, VariantTier.BALANCED, VariantTier.PERFORMANCE, VariantTier.EXTREME)


class OptimizerPage(BasePage):
    page_key = "optimizer"
    title_ru = "Оптимизатор памяти"
    title_en = "Memory optimizer"
    subtitle_ru = "Четыре варианта настроек под выбранную цель: частота, тайминги, напряжения, оценка задержки/ПСП, риск и требования к проверке"
    subtitle_en = "Four proposals for the chosen goal: frequency, timings, voltages, latency/bandwidth estimates, risk and validation requirements"

    def __init__(self, state: AppState, runner: TaskRunner, parent: QWidget | None = None) -> None:
        super().__init__(state, runner, parent)
        self.optimizer: MemoryOptimizer = self.ctx.optimizer
        self.result: OptimizationResult | None = None
        self.views: dict[str, dict[str, Any]] = {}
        self._loading = False
        self._filling = False

        splitter = QSplitter(Qt.Orientation.Horizontal)
        left_scroll = QScrollArea()
        left_scroll.setWidgetResizable(True)
        left_scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.form_card = Card(self.t("Цель и исходные данные", "Goal and starting point"))
        form = QFormLayout()
        form.setSpacing(8)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows)
        self.goal = QComboBox()
        for goal in OptimizationGoal:
            self.goal.addItem(self._goal_label(goal.value), goal.value)
        self.frequency = QSpinBox()
        self.frequency.setRange(800, 12000)
        self.frequency.setSingleStep(100)
        self.frequency.setSuffix(" MT/s")
        self.frequency.setValue(6000)
        self.ic_combo = QComboBox()
        self.platform_combo = QComboBox()
        self.dimm_count = QSpinBox()
        self.dimm_count.setRange(1, 8)
        self.dimm_count.setValue(2)
        self.ranks = QSpinBox()
        self.ranks.setRange(1, 8)
        self.ranks.setValue(1)
        self.channels = QComboBox()
        self.channels.addItem(self.t("Авто (по платформе)", "Auto (by platform)"), 0)
        for value in (1, 2, 4, 8):
            self.channels.addItem(str(value), value)
        self.gear = QComboBox()
        self.gear.addItem(self.t("Авто", "Auto"), "")
        for gear in ("Gear 1 (1:1)", "Gear 2 (1:2)", "Gear 4 (1:4)"):
            self.gear.addItem(gear, gear)
        self.fclk = QSpinBox()
        self.fclk.setRange(0, 4000)
        self.fclk.setSingleStep(50)
        self.fclk.setSuffix(" MHz")
        self.fclk.setSpecialValueText(self.t("Авто", "Auto"))
        self.allow_exceed = QCheckBox(self.t("Extreme выше цели (следующий шаг)", "Extreme above target (next step)"))
        self.allow_exceed.setChecked(False)
        self.hardware_label = QLabel("")
        self.hardware_label.setObjectName("Small")
        self.hardware_label.setWordWrap(True)
        for combo in (self.ic_combo, self.platform_combo, self.goal, self.channels, self.gear):
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            combo.setMinimumContentsLength(8)
        for label_ru, label_en, widget in [
            ("Цель оптимизации", "Optimization goal", self.goal), ("Целевая частота", "Target frequency", self.frequency),
            ("DRAM IC", "DRAM IC", self.ic_combo), ("Платформа / IMC", "Platform / IMC", self.platform_combo),
            ("Модулей", "DIMMs", self.dimm_count), ("Рангов на модуль", "Ranks per DIMM", self.ranks),
            ("Каналы", "Channels", self.channels), ("Gear (Intel)", "Gear (Intel)", self.gear), ("FCLK (AMD)", "FCLK (AMD)", self.fclk),
        ]:
            form.addRow(self.t(label_ru, label_en), widget)
        form.addRow("", self.allow_exceed)
        self.form_card.body.addLayout(form)
        self.form_card.body.addWidget(self.hardware_label)
        hint = QLabel(self.t(
            "Напряжения и тайминги — рекомендации для ручного ввода в BIOS. Extreme может повышать напряжения в пределах базы IC; "
            "не подтверждённые вашей платой/охлаждением значения не следует применять.",
            "Voltages and timings are recommendations for manual BIOS entry. Extreme may raise voltages within the IC database envelope; "
            "do not apply values your board/cooling cannot sustain.",
        ))
        hint.setObjectName("Small")
        hint.setWordWrap(True)
        self.form_card.body.addWidget(hint)
        self.optimize_btn = QPushButton(self.t("Подобрать настройки", "Optimize"))
        self.optimize_btn.setProperty("variant", "primary")
        self.optimize_btn.clicked.connect(self.optimize)
        self.sync_btn = QPushButton(self.t("Из оборудования", "From hardware"))
        self.sync_btn.clicked.connect(self._sync_clicked)
        row = QHBoxLayout()
        row.addWidget(self.optimize_btn)
        row.addWidget(self.sync_btn)
        self.form_card.body.addLayout(row)
        self.form_card.body.addStretch(1)
        left_scroll.setWidget(self.form_card)
        left_scroll.setMinimumWidth(385)
        splitter.addWidget(left_scroll)

        right_content = QWidget()
        right_layout = QVBoxLayout(right_content)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(8)
        title_row = QHBoxLayout()
        heading = QLabel(self.t("Предложения оптимизатора", "Optimizer proposals"))
        heading.setObjectName("SectionTitle")
        title_row.addWidget(heading)
        title_row.addStretch(1)
        self.print_btn = QPushButton(self.t("Печать…", "Print…"))
        self.print_btn.setToolTip(self.t("Предпросмотр и печать текущей оптимизации", "Preview and print the current optimization"))
        self.print_btn.clicked.connect(self._print_report)
        self.print_btn.setEnabled(False)
        title_row.addWidget(self.print_btn)
        self.pdf_btn = QPushButton("PDF…")
        self.pdf_btn.setToolTip(self.t("Сохранить текущую оптимизацию в PDF", "Save the current optimization as PDF"))
        self.pdf_btn.clicked.connect(self._save_report_pdf)
        self.pdf_btn.setEnabled(False)
        title_row.addWidget(self.pdf_btn)
        right_layout.addLayout(title_row)
        self.baseline_label = QLabel("")
        self.baseline_label.setObjectName("Small")
        self.baseline_label.setWordWrap(True)
        right_layout.addWidget(self.baseline_label)
        self.banner = Banner("", "bad")
        right_layout.addWidget(self.banner)
        charts_row = QHBoxLayout()
        charts_row.setSpacing(10)
        self.latency_chart = BarChart(self.t("Оценка CAS latency, нс", "Estimated CAS latency, ns"), "ns", value_fmt="{:.2f}")
        self.bw_chart = BarChart(self.t("Теоретическая ПСП, ГБ/с", "Theoretical bandwidth, GB/s"), "GB/s", value_fmt="{:.1f}")
        self.risk_chart = BarChart(self.t("Оценка риска, 0–100", "Risk score, 0–100"), "", value_fmt="{:.0f}")
        charts_row.addWidget(self.latency_chart, 1)
        charts_row.addWidget(self.bw_chart, 1)
        charts_row.addWidget(self.risk_chart, 1)
        right_layout.addLayout(charts_row)
        self.tabs = QTabWidget()
        for tier in TIERS:
            self.tabs.addTab(self._build_tier_page(tier), self._tier_label(tier))
        right_layout.addWidget(self.tabs, 1)
        self.footnote = QLabel("")
        self.footnote.setObjectName("Small")
        self.footnote.setWordWrap(True)
        right_layout.addWidget(self.footnote)
        self.right_scroll = QScrollArea()
        self.right_scroll.setWidgetResizable(True)
        self.right_scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.right_scroll.setWidget(right_content)
        splitter.addWidget(self.right_scroll)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([390, 850])
        self.root.addWidget(splitter, 1)

        self.goal.currentIndexChanged.connect(self._on_input_changed)
        self.ic_combo.currentIndexChanged.connect(self._on_input_changed)
        self.platform_combo.currentIndexChanged.connect(self._on_input_changed)
        self.state.hardware_changed.connect(self._on_hardware_changed)
        self.state.databases_changed.connect(self._on_databases_changed)
        self._reload_ic_combo()
        self._reload_platform_combo()
        self._sync_inputs_from_hardware()
        self.optimize()

    def _tier_label(self, tier: VariantTier) -> str:
        return TIER_LABELS[tier][1 if self.language == "en" else 0]

    def _goal_label(self, goal: str) -> str:
        mapping = {
            "max_performance": ("Максимальная производительность", "Maximum performance"),
            "min_latency": ("Минимальная задержка", "Minimum latency"),
            "max_bandwidth": ("Максимальная пропускная способность", "Maximum bandwidth"),
            "balanced": ("Баланс производительности и стабильности", "Balanced performance and stability"),
            "gaming": ("Повышение производительности в играх", "Gaming performance"),
            "workload": ("Оптимизация для рабочих нагрузок", "Workload optimisation"),
        }
        ru, en = mapping.get(goal, (goal, goal))
        return self.t(ru, en)

    def _group_label(self, value: str) -> str:
        mapping = {"Primary": ("Первичные", "Primary"), "Secondary": ("Вторичные", "Secondary"), "Tertiary": ("Третичные", "Tertiary"), "Extra": ("Доп.", "Extra")}
        ru, en = mapping.get(value, (value, value))
        return self.t(ru, en)

    def _reload_ic_combo(self, select_id: str | None = None) -> None:
        current = select_id if select_id is not None else self.ic_combo.currentData()
        mtype = self._current_memory_type()
        self.ic_combo.blockSignals(True)
        self.ic_combo.clear()
        self.ic_combo.addItem(self.t("Универсальная JEDEC-база (IC не выбран)", "Generic JEDEC baseline (no IC)"), "")
        for ic in self.ctx.ic_db.by_type(mtype):
            self.ic_combo.addItem(f"{ic.vendor} {ic.family} · {ic.density_gb:g}Gb · {ic.data_confidence}", ic.id)
        idx = self.ic_combo.findData(current or "")
        self.ic_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self.ic_combo.blockSignals(False)

    def _reload_platform_combo(self, select_id: str | None = None) -> None:
        current = select_id if select_id is not None else self.platform_combo.currentData()
        mtype = self._current_memory_type()
        self.platform_combo.blockSignals(True)
        self.platform_combo.clear()
        self.platform_combo.addItem(self.t("Авто (по CPU/плате/типу памяти)", "Auto (from CPU/board/memory type)"), "")
        for profile in load_platforms():
            if mtype in profile.memory_types:
                self.platform_combo.addItem(profile.label_en if self.language == "en" else profile.label_ru, profile.id)
        idx = self.platform_combo.findData(current or "")
        self.platform_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self.platform_combo.blockSignals(False)

    def _current_memory_type(self) -> str:
        hw = self.state.hardware
        if hw is not None and hw.memory_type.value != "Unknown":
            return hw.memory_type.value
        live = self.state.live
        if live is not None and live.clock.memory_type in {"DDR4", "DDR5", "DDR3"}:
            return live.clock.memory_type
        return "DDR5"

    def _on_input_changed(self) -> None:
        if not self._loading:
            self.optimize()

    def _on_hardware_changed(self) -> None:
        if self.state.scanning:
            return
        self._reload_ic_combo(select_id="")
        self._sync_inputs_from_hardware()
        self.optimize()

    def _on_databases_changed(self) -> None:
        self._reload_ic_combo()
        self._reload_platform_combo()
        self.optimize()

    def _sync_clicked(self) -> None:
        self._reload_ic_combo(select_id="")
        self._sync_inputs_from_hardware()
        self.optimize()

    def _sync_inputs_from_hardware(self) -> None:
        req = self.state.base_request(language=self.language)
        self._loading = True
        try:
            self._reload_ic_combo(select_id="")
            self._reload_platform_combo(select_id=req.platform_profile_id)
            low, high = valid_frequency_range(req.memory_type)
            self.frequency.setRange(low, high)
            self.frequency.setValue(max(low, min(high, int(req.frequency_mts))))
            self.dimm_count.setValue(int(req.dimm_count))
            self.ranks.setValue(int(req.ranks_per_dimm))
            self.channels.setCurrentIndex(0)
            self.gear.setCurrentIndex(0)
            self.fclk.setValue(0)
            self.allow_exceed.setChecked(False)
            idx = self.goal.findData(OptimizationGoal.BALANCED.value)
            if idx >= 0:
                self.goal.setCurrentIndex(idx)
        finally:
            self._loading = False
        hw = self.state.hardware
        live = self.state.live
        if hw:
            text = f"{hw.cpu.vendor} {hw.cpu.name} · {hw.motherboard.vendor} {hw.motherboard.model} · {hw.memory_type.value} · {hw.used_slots} {self.t('мод.', 'DIMMs')}"
            if live and live.clock.effective_mts:
                text += f" · Live {live.clock.effective_mts} MT/s"
            self.hardware_label.setText(text)
        else:
            self.hardware_label.setText(self.t("Оборудование ещё не определено — используются значения по умолчанию.", "Hardware not detected yet — defaults are used."))

    def _build_request(self) -> CalculatorRequest:
        hw = self.state.hardware
        return CalculatorRequest(
            memory_type=self._current_memory_type(),
            frequency_mts=int(self.frequency.value()),
            ic_id=str(self.ic_combo.currentData() or ""),
            dimm_count=int(self.dimm_count.value()),
            ranks_per_dimm=int(self.ranks.value()),
            vendor=hw.cpu.vendor if hw else "",
            cpu_name=hw.cpu.name if hw else "",
            chipset=hw.motherboard.chipset if hw else "",
            platform_profile_id=str(self.platform_combo.currentData() or ""),
            channels=int(self.channels.currentData() or 0) or None,
            gear=str(self.gear.currentData() or ""),
            fclk_mhz=int(self.fclk.value()) or None,
            goal=str(self.goal.currentData() or OptimizationGoal.BALANCED.value),
            language=self.language,
        )

    def optimize(self) -> None:
        if self._loading:
            return
        try:
            request = self._build_request()
            result = self.optimizer.optimize(
                request, allow_exceed_target=self.allow_exceed.isChecked(), target_frequency_mts=int(self.frequency.value()),
            )
        except Exception as exc:
            self.banner.show_message(str(exc), "bad")
            return
        self.result = result
        self.state.last_optimization = result
        self.state.last_optimization_request = request
        self.print_btn.setEnabled(True)
        self.pdf_btn.setEnabled(True)
        self.state.optimization_changed.emit()
        if result.baseline is not None:
            base = result.baseline
            self.baseline_label.setText(
                self.t("Исходный референс", "Baseline reference") + f": {base.frequency_mts} MT/s · tCL={base.timings.get('tCL')} · "
                f"CAS≈{fmt(base.cas_latency_ns)} {self.t('нс', 'ns')} · {self.t('теор. ПСП', 'theoretical BW')} {fmt(base.bandwidth_gbs)} {self.t('ГБ/с', 'GB/s')} · "
                + self.t("прирост ниже — оценка относительно него, не результат теста.", "gains below are estimates relative to it, not test results.")
            )
        self.banner.clear()
        for tier in TIERS:
            plan = next((p for p in result.plans if p.tier == tier.value), None)
            if plan is not None:
                self._fill_view(tier, plan)
        plans = result.plans
        theme = self.ctx.settings.theme()
        self.latency_chart.set_data([(self._tier_label(VariantTier(p.tier)), p.cas_latency_ns, risk_color("low" if p.risk == "low" else p.risk, theme)) for p in plans])
        self.bw_chart.set_data([(self._tier_label(VariantTier(p.tier)), p.bandwidth_gbs, tokens(theme)["info"]) for p in plans])
        self.risk_chart.set_data([(self._tier_label(VariantTier(p.tier)), float(p.risk_score), risk_color(p.risk, theme)) for p in plans])
        self.footnote.setText(" ".join("• " + n for n in result.notes))
        self.right_scroll.verticalScrollBar().setValue(0)

    def _build_tier_page(self, tier: VariantTier) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(8)
        top = QHBoxLayout()
        top.setSpacing(10)
        cards: dict[str, StatCard] = {}
        for key, ru, en in (
            ("freq", "Частота", "Frequency"), ("timings", "Первичные тайминги", "Primary timings"),
            ("perf", "CAS latency (оценка)", "CAS latency (est.)"), ("gain", "Прирост latency / ПСП", "Latency / BW gain"),
            ("risk", "Риск", "Risk"),
        ):
            card = StatCard(self.t(ru, en), compact=True)
            cards[key] = card
            top.addWidget(card, 1)
        layout.addLayout(top)
        assumptions = QLabel("")
        assumptions.setObjectName("Small")
        assumptions.setWordWrap(True)
        layout.addWidget(assumptions)
        warning = Banner("", "warn")
        layout.addWidget(warning)
        advice = QLabel("")
        advice.setObjectName("Small")
        advice.setWordWrap(True)
        layout.addWidget(advice)
        table = make_table([self.t("Параметр", "Parameter"), self.t("Значение", "Value"), self.t("Группа", "Group")], stretch_last=False, editable=False, min_height=260)
        layout.addWidget(table, 1)
        notes = QLabel("")
        notes.setObjectName("Small")
        notes.setWordWrap(True)
        layout.addWidget(notes)
        save_row = QHBoxLayout()
        save_row.addStretch(1)
        save_btn = QPushButton(self.t("Сохранить этот вариант…", "Save this variant…"))
        save_btn.setProperty("variant", "primary")
        save_btn.clicked.connect(lambda _=False, t=tier: self._save_variant(t))
        save_row.addWidget(save_btn)
        layout.addLayout(save_row)
        self.views[tier.value] = {"page": page, "cards": cards, "assumptions": assumptions, "warning": warning, "advice": advice, "table": table, "notes": notes, "save": save_btn, "tier": tier}
        return page

    def _fill_view(self, tier: VariantTier, plan: TimingPlan) -> None:
        view = self.views.get(tier.value)
        if view is None:
            return
        cards = view["cards"]
        cards["freq"].set(f"{plan.frequency_mts} MT/s", self._tier_label(tier))
        timings_summary = "-".join(str(plan.timings.get(k, "—")) for k in ("tCL", "tRCD", "tRP", "tRAS"))
        cards["timings"].set(timings_summary, f"CR {plan.timings.get('CommandRate', '—')}")
        cards["perf"].set(f"{fmt(plan.cas_latency_ns)} {self.t('нс', 'ns')}", f"{self.t('ПСП', 'BW')} {fmt(plan.bandwidth_gbs)} {self.t('ГБ/с', 'GB/s')} · {self.t('оценка', 'estimate')}")
        if plan.latency_gain_pct is None and plan.bandwidth_gain_pct is None:
            cards["gain"].set("—", "")
        else:
            cards["gain"].set(
                f"{plan.latency_gain_pct:+.1f}% / {plan.bandwidth_gain_pct:+.1f}%",
                self.t("latency / ПСП · оценка к референсу", "latency / BW · estimate vs baseline"),
            )
        cards["risk"].set(risk_label(plan.risk, self.language), f"{plan.risk_score}/100 · {self.t('оценка, не гарантия', 'estimate, not a guarantee')}")
        cards["risk"].set_tone(risk_tone(plan.risk))
        pieces = [f"{self.t('Платформа', 'Platform')}: {plan.platform_label}"]
        if plan.gear:
            pieces.append(f"Gear: {plan.gear}")
        if plan.fclk_mhz or plan.uclk_mode:
            pieces.append(f"FCLK: {fmt(plan.fclk_mhz)} MHz; {plan.uclk_mode or '—'}")
        pieces.append(f"IC: {plan.ic_label} ({plan.ic_confidence})")
        if plan.voltages:
            pieces.append(self.t("Напряжения", "Voltages") + ": " + ", ".join(f"{k}={v:.2f} V" for k, v in plan.voltages.items()))
        pieces.append(f"{self.t('Модулей/рангов', 'DIMMs/ranks')}: {plan.dimm_count}/{plan.ranks_per_dimm}")
        view["assumptions"].setText(" · ".join(pieces))
        if plan.warnings:
            view["warning"].show_message("\n".join("• " + w for w in plan.warnings), "warn")
        else:
            view["warning"].clear()
        view["advice"].setText(self.t("Проверка стабильности: ", "Stability validation: ") + (plan.stability_advice or "—"))
        for note in plan.notes:
            pass
        table = view["table"]
        theme = tokens(self.ctx.settings.theme())
        group_colors = {"Primary": QColor(theme["accent"]), "Secondary": QColor(theme["info"]), "Tertiary": QColor(theme["muted"])}
        rows: list[tuple[str, Any, str]] = []
        timings = plan.timings or {}
        for key, value in timings.items():
            spec = TIMING_BY_KEY.get(key)
            group_value = spec.group.value if spec else "Secondary"
            label = (spec.label_en if self.language == "en" else spec.label_ru) if spec else key
            rows.append((key, value, group_value))
        table.setRowCount(len(rows))
        self._filling = True
        try:
            for r, (key, value, group_value) in enumerate(rows):
                spec = TIMING_BY_KEY.get(key)
                help_text = (spec.help_en if self.language == "en" else spec.help_ru) if spec else ""
                color = group_colors.get(group_value, QColor(theme["text"]))
                for c, text in enumerate((key, value, self._group_label(group_value))):
                    item = QTableWidgetItem(str(text))
                    item.setForeground(color)
                    if help_text:
                        item.setToolTip(help_text)
                    table.setItem(r, c, item)
            table.resizeColumnsToContents()
            table.setColumnWidth(0, 118)
            table.setColumnWidth(2, 110)
            header = table.horizontalHeader()
            from PySide6.QtWidgets import QHeaderView
            header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        finally:
            self._filling = False
        notes = list(plan.notes or []) + (list(self.result.notes) if self.result else [])
        view["notes"].setText(" ".join("• " + n for n in notes))
        view["save"].setEnabled(not plan.validation)
        view["save"].setToolTip("\n".join(plan.validation) if plan.validation else self.t("Сохранить профиль с этим планом", "Save a profile with this plan"))

    def _save_variant(self, tier: VariantTier) -> None:
        if self.result is None:
            return
        plan = next((p for p in self.result.plans if p.tier == tier.value), None)
        if plan is None:
            return
        if plan.validation:
            self.show_error(self.t("Ошибки валидации", "Validation errors"), "\n".join("• " + v for v in plan.validation))
            return
        name = self.ask_text(self.t("Сохранить профиль", "Save profile"), self.t("Название профиля:", "Profile name:"), plan.name)
        if not name:
            return
        try:
            record = self.ctx.profiles.save_plan(plan, self.state.hardware, name=name.strip(), source="optimizer")
        except Exception as exc:
            self.show_error(self.t("Ошибка сохранения", "Save error"), str(exc))
            return
        self.state.profiles_changed.emit()
        self.info(self.t("Профиль сохранён", "Profile saved"), self.t("Профиль сохранён во вкладке Profiles. Статус — «не тестировался»; выполните проверку стабильности перед повседневным использованием.", "Profile saved on the Profiles tab. Status is 'untested'; validate stability before daily use.") + f"\nID: {record.id}")

    # ------------------------------------------------------------ print/PDF
    def _report_data(self):
        if self.result is None:
            return None
        request = self.result.request or self.state.last_optimization_request
        return build_calculation_report(
            language=self.language,
            mode="optimizer",
            hardware=self.state.hardware,
            live=self.state.live,
            request=request,
            plans=self.result.plans,
            baseline=self.result.baseline,
            allow_extreme_above_target=self.result.allow_exceed_target,
        )

    def _save_report_pdf(self) -> None:
        data = self._report_data()
        if data is None:
            self.info(self.t("Нет результата", "No result"), self.t("Сначала выполните подбор настроек.", "Run the optimizer first."))
            return
        self.save_report_pdf(data, report_filename("mtco_memory_optimization", "pdf"))

    def _print_report(self) -> None:
        data = self._report_data()
        if data is None:
            self.info(self.t("Нет результата", "No result"), self.t("Сначала выполните подбор настроек.", "Run the optimizer first."))
            return
        self.preview_report_print(data)

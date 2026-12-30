"""Timing Calculator page with editable timings and four tier variants."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QComboBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QSplitter,
    QTabWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from mtco.core.models import MemoryType, OptimizationGoal, TimingPlan, VariantTier
from mtco.core.platforms import load_platforms
from mtco.gui.formatting import fmt, risk_label, risk_tone
from mtco.gui.i18n import lt
from mtco.gui.pages.base import BasePage
from mtco.gui.reporting import build_calculation_report, report_filename
from mtco.gui.state import AppState
from mtco.gui.theme import risk_color, tokens
from mtco.gui.widgets import Banner, Card, StatCard, fill_table, make_table
from mtco.gui.workers import TaskRunner
from mtco.timing_calculator import TimingCalculator
from mtco.timing_engine import CalculatorRequest
from mtco.timing_engine.definitions import TIMING_BY_KEY
from mtco.timing_engine.tables import TIER_LABELS, valid_frequency_range

TIERS = (VariantTier.SAFE, VariantTier.BALANCED, VariantTier.PERFORMANCE, VariantTier.EXTREME)


class TimingCalculatorPage(BasePage):
    page_key = "calculator"
    title_ru = "Калькулятор таймингов"
    title_en = "Timing calculator"
    subtitle_ru = "Расчёт первичных, вторичных и третичных таймингов с ручной правкой каждого применимого параметра"
    subtitle_en = "Primary, secondary and tertiary timing calculation with manual editing of every applicable parameter"

    def __init__(self, state: AppState, runner: TaskRunner, parent: QWidget | None = None) -> None:
        super().__init__(state, runner, parent)
        self.calculator = self.ctx.calculator
        self.overrides: dict[str, dict[str, Any]] = {tier.value: {} for tier in TIERS}
        self.plans: dict[str, TimingPlan] = {}
        self.baseline: TimingPlan | None = None
        self.views: dict[str, dict[str, Any]] = {}
        self._filling = False
        self._loading_inputs = False

        splitter = QSplitter(Qt.Orientation.Horizontal)
        left_scroll = QScrollArea()
        left_scroll.setWidgetResizable(True)
        left_scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.form_card = Card(self.t("Параметры расчёта", "Calculation inputs"))
        form = QFormLayout()
        form.setSpacing(8)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows)
        self.memory_type = QComboBox()
        self.memory_type.addItems(["DDR5", "DDR4", "DDR3"])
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
            self.channels.addItem(f"{value}", value)
        self.goal = QComboBox()
        for goal in OptimizationGoal:
            self.goal.addItem(self._goal_label(goal.value), goal.value)
        self.gear = QComboBox()
        self.gear.addItem(self.t("Авто", "Auto"), "")
        for gear in ("Gear 1 (1:1)", "Gear 2 (1:2)", "Gear 4 (1:4)"):
            self.gear.addItem(gear, gear)
        self.fclk = QSpinBox()
        self.fclk.setRange(0, 4000)
        self.fclk.setSingleStep(50)
        self.fclk.setSuffix(" MHz")
        self.fclk.setSpecialValueText(self.t("Авто", "Auto"))
        self.fclk.setToolTip(self.t("FCLK задаётся вручную только для AMD; для Intel игнорируется. 0 = авто.", "FCLK is manual for AMD only and ignored on Intel. 0 = auto."))
        self.hardware_label = QLabel("")
        self.hardware_label.setObjectName("Small")
        self.hardware_label.setWordWrap(True)
        for combo in (self.ic_combo, self.platform_combo, self.goal, self.memory_type, self.channels, self.gear):
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            combo.setMinimumContentsLength(8)
        for label_ru, label_en, widget in [
            ("Тип памяти", "Memory type", self.memory_type), ("Частота (эффективная)", "Effective frequency", self.frequency),
            ("DRAM IC", "DRAM IC", self.ic_combo), ("Платформа / IMC", "Platform / IMC", self.platform_combo),
            ("Модулей", "DIMMs", self.dimm_count), ("Рангов на модуль", "Ranks per DIMM", self.ranks),
            ("Каналы", "Channels", self.channels), ("Цель оптимизации", "Optimization goal", self.goal),
            ("Gear (Intel)", "Gear (Intel)", self.gear), ("FCLK (AMD)", "FCLK (AMD)", self.fclk),
        ]:
            form.addRow(self.t(label_ru, label_en), widget)
        self.form_card.body.addLayout(form)
        self.form_card.body.addWidget(self.hardware_label)
        hint = QLabel(self.t(
            "DRAM IC не определяется автоматически: в SPD обычно есть только производитель DRAM, но не семейство/ревизия кристалла. "
            "Выберите IC вручную или оставьте универсальную JEDEC-базу.",
            "DRAM IC is not auto-identified: SPD usually names the DRAM vendor but not the die family/revision. "
            "Choose the IC manually or keep the generic JEDEC-oriented baseline.",
        ))
        hint.setObjectName("Small")
        hint.setWordWrap(True)
        self.form_card.body.addWidget(hint)
        buttons = QHBoxLayout()
        self.calc_btn = QPushButton(self.t("Рассчитать", "Calculate"))
        self.calc_btn.setProperty("variant", "primary")
        self.calc_btn.clicked.connect(self.calculate)
        self.reset_btn = QPushButton(self.t("Сбросить правки", "Reset edits"))
        self.reset_btn.clicked.connect(self._reset_overrides)
        self.sync_btn = QPushButton(self.t("Из оборудования", "From hardware"))
        self.sync_btn.clicked.connect(self._sync_clicked)
        buttons.addWidget(self.calc_btn)
        buttons.addWidget(self.reset_btn)
        buttons.addWidget(self.sync_btn)
        self.form_card.body.addLayout(buttons)
        self.form_card.body.addStretch(1)
        left_scroll.setWidget(self.form_card)
        left_scroll.setMinimumWidth(385)
        splitter.addWidget(left_scroll)

        right_content = QWidget()
        right_layout = QVBoxLayout(right_content)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(10)
        header = QHBoxLayout()
        self.heading = QLabel(self.t("Результаты расчёта", "Calculation results"))
        self.heading.setObjectName("SectionTitle")
        header.addWidget(self.heading)
        header.addStretch(1)
        self.print_btn = QPushButton(self.t("Печать…", "Print…"))
        self.print_btn.setToolTip(self.t("Предпросмотр и печать текущего расчёта", "Preview and print the current calculation"))
        self.print_btn.clicked.connect(self._print_report)
        self.print_btn.setEnabled(False)
        header.addWidget(self.print_btn)
        self.pdf_btn = QPushButton("PDF…")
        self.pdf_btn.setToolTip(self.t("Сохранить текущий расчёт в PDF", "Save the current calculation as PDF"))
        self.pdf_btn.clicked.connect(self._save_report_pdf)
        self.pdf_btn.setEnabled(False)
        header.addWidget(self.pdf_btn)
        self.save_btn = QPushButton(self.t("Сохранить выбранный вариант…", "Save selected variant…"))
        self.save_btn.setProperty("variant", "primary")
        self.save_btn.clicked.connect(self._save_current)
        header.addWidget(self.save_btn)
        right_layout.addLayout(header)
        self.baseline_label = QLabel("")
        self.baseline_label.setObjectName("Small")
        self.baseline_label.setWordWrap(True)
        right_layout.addWidget(self.baseline_label)
        self.banner = Banner("", "bad")
        right_layout.addWidget(self.banner)
        self.tabs = QTabWidget()
        self.tabs.currentChanged.connect(self._on_tab_changed)
        for tier in TIERS:
            page = self._build_tier_page(tier)
            self.tabs.addTab(page, self._tier_label(tier))
        right_layout.addWidget(self.tabs, 1)
        self.right_scroll = QScrollArea()
        self.right_scroll.setWidgetResizable(True)
        self.right_scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.right_scroll.setWidget(right_content)
        splitter.addWidget(self.right_scroll)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([390, 850])
        self.root.addWidget(splitter, 1)

        self.memory_type.currentIndexChanged.connect(self._on_type_changed)
        self.goal.currentIndexChanged.connect(self._on_goal_changed)
        self.ic_combo.currentIndexChanged.connect(self._on_ic_changed)
        self.platform_combo.currentIndexChanged.connect(self._on_platform_changed)
        self.state.hardware_changed.connect(self._on_hardware_changed)
        self.state.databases_changed.connect(self._reload_dynamic_combos)
        self._reload_ic_combo()
        self._reload_platform_combo()
        self._sync_inputs_from_hardware()
        self.calculate()

    # --------------------------------------------------------------- labels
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
        mapping = {"Primary": ("Первичные", "Primary"), "Secondary": ("Вторичные", "Secondary"), "Tertiary": ("Третичные", "Tertiary")}
        ru, en = mapping.get(value, (value, value))
        return self.t(ru, en)

    # ---------------------------------------------------------- combo updates
    def _reload_ic_combo(self, select_id: str | None = None) -> None:
        current = select_id if select_id is not None else self.ic_combo.currentData()
        mtype = self.memory_type.currentText()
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
        mtype = self.memory_type.currentText()
        self.platform_combo.blockSignals(True)
        self.platform_combo.clear()
        self.platform_combo.addItem(self.t("Авто (по CPU/плате/типу памяти)", "Auto (from CPU/board/memory type)"), "")
        for profile in load_platforms():
            if mtype in profile.memory_types:
                self.platform_combo.addItem(profile.label_en if self.language == "en" else profile.label_ru, profile.id)
        idx = self.platform_combo.findData(current or "")
        self.platform_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self.platform_combo.blockSignals(False)

    def _reload_dynamic_combos(self) -> None:
        self._reload_ic_combo()
        self._reload_platform_combo()
        self.calculate()

    def _on_type_changed(self) -> None:
        if self._loading_inputs:
            return
        mtype = self.memory_type.currentText()
        low, high = valid_frequency_range(mtype)
        self.frequency.setRange(low, high)
        if self.frequency.value() < low or self.frequency.value() > high:
            self.frequency.setValue({"DDR3": 1600, "DDR4": 3600, "DDR5": 6000}.get(mtype, 6000))
        self._reload_ic_combo(select_id="")
        self._reload_platform_combo()
        self.overrides = {tier.value: {} for tier in TIERS}
        self.calculate()

    def _on_goal_changed(self) -> None:
        if self._loading_inputs:
            return
        # Goals change risk/recommendations; manual overrides remain valid.
        self.calculate()

    def _on_ic_changed(self) -> None:
        if self._loading_inputs:
            return
        self.overrides = {tier.value: {} for tier in TIERS}
        self.calculate()

    def _on_platform_changed(self) -> None:
        if self._loading_inputs:
            return
        self.calculate()

    def _on_hardware_changed(self) -> None:
        if self.state.scanning:
            return
        self._sync_inputs_from_hardware()
        self.calculate()

    def _sync_clicked(self) -> None:
        self._sync_inputs_from_hardware()
        self.calculate()

    def _sync_inputs_from_hardware(self) -> None:
        req = self.state.base_request(language=self.language)
        self._loading_inputs = True
        try:
            idx = self.memory_type.findText(req.memory_type)
            if idx >= 0:
                self.memory_type.setCurrentIndex(idx)
            self._reload_ic_combo(select_id="")
            self._reload_platform_combo(select_id=req.platform_profile_id)
            self.frequency.setRange(*valid_frequency_range(req.memory_type))
            self.frequency.setValue(max(self.frequency.minimum(), min(self.frequency.maximum(), int(req.frequency_mts))))
            self.dimm_count.setValue(int(req.dimm_count))
            self.ranks.setValue(int(req.ranks_per_dimm))
            self.channels.setCurrentIndex(0)
            self.gear.setCurrentIndex(0)
            self.fclk.setValue(0)
            idx = self.goal.findData(OptimizationGoal.BALANCED.value)
            if idx >= 0:
                self.goal.setCurrentIndex(idx)
        finally:
            self._loading_inputs = False
        self.overrides = {tier.value: {} for tier in TIERS}
        hw = self.state.hardware
        live = self.state.live
        if hw:
            text = f"{hw.cpu.vendor} {hw.cpu.name} · {hw.motherboard.vendor} {hw.motherboard.model} · {hw.memory_type.value} · {hw.used_slots} {self.t('мод.', 'DIMMs')}"
            if live and live.clock.effective_mts:
                text += f" · Live {live.clock.effective_mts} MT/s"
            self.hardware_label.setText(text)
        else:
            self.hardware_label.setText(self.t("Оборудование ещё не определено — используются значения по умолчанию.", "Hardware not detected yet — defaults are used."))

    # ------------------------------------------------------------- requests
    def _build_request(self, tier: VariantTier) -> CalculatorRequest:
        hw = self.state.hardware
        fclk = int(self.fclk.value()) or None
        channels = int(self.channels.currentData() or 0) or None
        return CalculatorRequest(
            memory_type=self.memory_type.currentText(),
            frequency_mts=int(self.frequency.value()),
            ic_id=str(self.ic_combo.currentData() or ""),
            dimm_count=int(self.dimm_count.value()),
            ranks_per_dimm=int(self.ranks.value()),
            vendor=hw.cpu.vendor if hw else "",
            cpu_name=hw.cpu.name if hw else "",
            chipset=hw.motherboard.chipset if hw else "",
            platform_profile_id=str(self.platform_combo.currentData() or ""),
            channels=channels,
            gear=str(self.gear.currentData() or ""),
            fclk_mhz=fclk,
            goal=str(self.goal.currentData() or OptimizationGoal.BALANCED.value),
            overrides=dict(self.overrides.get(tier.value, {})),
            language=self.language,
        )

    # ------------------------------------------------------------ calculation
    def calculate(self) -> None:
        if self._loading_inputs:
            return
        base_req = self._build_request(VariantTier.BALANCED)
        base_req.overrides = {}
        try:
            baseline = self.calculator.baseline(base_req)
            plans: dict[str, TimingPlan] = {}
            errors: list[str] = []
            for tier in TIERS:
                req = self._build_request(tier)
                try:
                    plan = self.calculator.calculate(req, tier)
                except Exception as exc:
                    errors.append(f"{self._tier_label(tier)}: {exc}")
                    continue
                plans[tier.value] = self.calculator.compare(plan, baseline)
            self.baseline = baseline
            self.plans = plans
            self.baseline_label.setText(
                self.t("Исходный референс", "Baseline reference") + f": {self._tier_label(VariantTier.BASELINE) if False else self.t('референс выбранного IC/JEDEC', 'selected IC/JEDEC reference')} · "
                f"{baseline.frequency_mts} MT/s · tCL={baseline.timings.get('tCL')} · "
                f"CAS≈{fmt(baseline.cas_latency_ns)} {self.t('нс', 'ns')} · {self.t('теор. ПСП', 'theoretical BW')} {fmt(baseline.bandwidth_gbs)} {self.t('ГБ/с', 'GB/s')}. "
                + self.t("Оценки прироста считаются относительно него.", "Gain estimates are relative to it.")
            )
            if errors:
                self.banner.show_message(" • ".join(errors), "bad")
            else:
                self.banner.clear()
            for tier in TIERS:
                view = self.views.get(tier.value)
                if view is None:
                    continue
                plan = plans.get(tier.value)
                if plan is not None:
                    self._fill_view(tier, plan)
                else:
                    view["table"].setRowCount(0)
            self.save_btn.setEnabled(bool(plans))
            self.print_btn.setEnabled(bool(plans))
            self.pdf_btn.setEnabled(bool(plans))
            self.right_scroll.verticalScrollBar().setValue(0)
        except Exception as exc:
            self.banner.show_message(str(exc), "bad")

    def _build_tier_page(self, tier: VariantTier) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)
        cards_row = QHBoxLayout()
        cards_row.setSpacing(10)
        cards: dict[str, StatCard] = {}
        for key, ru, en in (
            ("freq", "Частота", "Frequency"), ("cas", "CAS latency (оценка)", "CAS latency (est.)"),
            ("bw", "Теоретическая ПСП", "Theoretical bandwidth"), ("risk", "Риск", "Risk"), ("gain", "Оценка прироста", "Estimated gain"),
        ):
            card = StatCard(self.t(ru, en), compact=True)
            cards[key] = card
            cards_row.addWidget(card, 1)
        layout.addLayout(cards_row)
        table = make_table(
            [self.t("Параметр", "Parameter"), self.t("Значение", "Value"), self.t("Группа", "Group"), self.t("Подсказка", "Help")],
            stretch_last=True, editable=True, min_height=420,
        )
        table.itemChanged.connect(self._on_item_changed)
        layout.addWidget(table, 1)
        warning = Banner("", "warn")
        validation = Banner("", "bad")
        advice = QLabel("")
        advice.setObjectName("Small")
        advice.setWordWrap(True)
        notes = QLabel("")
        notes.setObjectName("Small")
        notes.setWordWrap(True)
        layout.addWidget(warning)
        layout.addWidget(validation)
        layout.addWidget(advice)
        layout.addWidget(notes)
        view = {"page": page, "cards": cards, "table": table, "warning": warning, "validation": validation, "advice": advice, "notes": notes, "tier": tier}
        self.views[tier.value] = view
        return page

    def _fill_view(self, tier: VariantTier, plan: TimingPlan) -> None:
        view = self.views.get(tier.value)
        if view is None:
            return
        self._filling = True
        try:
            cards = view["cards"]
            cards["freq"].set(f"{plan.frequency_mts} MT/s", self._tier_label(tier))
            cards["cas"].set(f"{fmt(plan.cas_latency_ns)} {self.t('нс', 'ns')}", self.t("tCL × tCK; оценка", "tCL × tCK; estimate"))
            cards["bw"].set(f"{fmt(plan.bandwidth_gbs)} {self.t('ГБ/с', 'GB/s')}", self.t("теоретический пик, не тест", "theoretical peak, not a benchmark"))
            cards["risk"].set(risk_label(plan.risk, self.language), f"{plan.risk_score}/100 · {self.t('оценка, не гарантия', 'estimate, not a guarantee')}")
            cards["risk"].set_tone(risk_tone(plan.risk))
            if plan.latency_gain_pct is None and plan.bandwidth_gain_pct is None:
                cards["gain"].set("—", "")
            else:
                lat = "—" if plan.latency_gain_pct is None else f"{plan.latency_gain_pct:+.1f}%"
                bw = "—" if plan.bandwidth_gain_pct is None else f"{plan.bandwidth_gain_pct:+.1f}%"
                cards["gain"].set(f"{lat} / {bw}", self.t("latency / ПСП; оценка к референсу", "latency / BW; vs reference"))
            table = view["table"]
            timings = plan.timings or {}
            rows: list[dict[str, Any]] = []
            for key, value in timings.items():
                spec = TIMING_BY_KEY.get(key)
                group_value = spec.group.value if spec else "Secondary"
                help_text = (spec.help_en if self.language == "en" else spec.help_ru) if spec else self.t("Дополнительное поле — не входит в канонический набор.", "Extra field — outside the canonical set.")
                rows.append({"key": key, "value": value, "group": self._group_label(group_value), "help": help_text, "group_raw": group_value})
            table.setRowCount(len(rows))
            theme = tokens(self.language if False else self.ctx.settings.theme())
            group_colors = {"Primary": QColor(theme["accent"]), "Secondary": QColor(theme["info"]), "Tertiary": QColor(theme["muted"])}
            for r, row in enumerate(rows):
                key_item = QTableWidgetItem(row["key"])
                key_item.setFlags(key_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                key_item.setForeground(group_colors.get(row["group_raw"], QColor(theme["text"])))
                value_item = QTableWidgetItem(str(row["value"]))
                value_item.setForeground(group_colors.get(row["group_raw"], QColor(theme["text"])))
                value_item.setToolTip(self.t("Дважды щёлкните, чтобы изменить значение вручную. Изменение применяется к текущему варианту.", "Double-click to edit manually. The change applies to this variant."))
                group_item = QTableWidgetItem(row["group"])
                group_item.setFlags(group_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                help_item = QTableWidgetItem(row["help"])
                help_item.setFlags(help_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                help_item.setToolTip(row["help"])
                table.setItem(r, 0, key_item)
                table.setItem(r, 1, value_item)
                table.setItem(r, 2, group_item)
                table.setItem(r, 3, help_item)
            table.resizeColumnsToContents()
            table.setColumnWidth(1, 90)
            table.setColumnWidth(2, 105)
            for column in (0,):
                table.setColumnWidth(column, 104)
            from PySide6.QtWidgets import QHeaderView
            table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
            warning = view["warning"]
            if plan.warnings:
                warning.show_message("\n".join("• " + w for w in plan.warnings), "warn")
            else:
                warning.clear()
            validation = view["validation"]
            if plan.validation:
                validation.show_message(self.t("Проверка вручную изменённых значений: ", "Validation of manually edited values: ") + " ".join("• " + v for v in plan.validation), "bad")
            else:
                validation.clear()
            view["advice"].setText(self.t("Проверка стабильности: ", "Stability validation: ") + (plan.stability_advice or "—"))
            view["notes"].setText(" ".join("• " + n for n in plan.notes))
        finally:
            self._filling = False

    def _on_tab_changed(self, index: int) -> None:
        # Nothing to recalc; placeholder for future per-tab focus behaviour.
        pass

    def _on_item_changed(self, item: QTableWidgetItem) -> None:
        if self._filling or item.column() != 1:
            return
        index = self.tabs.currentIndex()
        if not 0 <= index < len(TIERS):
            return
        tier = TIERS[index]
        table = self.views[tier.value]["table"]
        key_item = table.item(item.row(), 0)
        if key_item is None:
            return
        key = key_item.text()
        new_value = item.text().strip()
        if key == "CommandRate":
            value: Any = new_value.upper()
            if value not in {"1N", "2N", "3N", "N:1"}:
                QMessageBox.warning(self, self.t("Недопустимое значение", "Invalid value"), self.t("Command Rate должен быть 1N, 2N, 3N или N:1.", "Command Rate must be 1N, 2N, 3N or N:1."))
                self._fill_view(tier, self.plans[tier.value])
                return
        else:
            try:
                value = int(new_value)
                if value <= 0:
                    raise ValueError
            except ValueError:
                QMessageBox.warning(self, self.t("Недопустимое значение", "Invalid value"), self.t(f"{key}: введите положительное целое число.", f"{key}: enter a positive integer."))
                self._fill_view(tier, self.plans[tier.value])
                return
        previous = dict(self.overrides[tier.value])
        self.overrides[tier.value][key] = value
        try:
            req = self._build_request(tier)
            plan = self.calculator.calculate(req, tier)
            if self.baseline is not None:
                plan = self.calculator.compare(plan, self.baseline)
            self.plans[tier.value] = plan
            self._fill_view(tier, plan)
        except Exception as exc:
            self.overrides[tier.value] = previous
            QMessageBox.warning(self, self.t("Ошибка пересчёта", "Recalculation error"), str(exc))
            if tier.value in self.plans:
                self._fill_view(tier, self.plans[tier.value])

    def _reset_overrides(self) -> None:
        self.overrides = {tier.value: {} for tier in TIERS}
        self.calculate()

    def _save_current(self) -> None:
        index = self.tabs.currentIndex()
        if not 0 <= index < len(TIERS):
            return
        tier = TIERS[index]
        plan = self.plans.get(tier.value)
        if plan is None:
            return
        if plan.validation:
            QMessageBox.warning(self, self.t("Есть ошибки проверки", "Validation errors"), self.t("Исправьте ошибки в таблице таймингов перед сохранением:\n", "Fix the timing validation errors before saving:\n") + "\n".join("• " + v for v in plan.validation))
            return
        name = self.ask_text(self.t("Сохранить профиль", "Save profile"), self.t("Название профиля:", "Profile name:"), plan.name)
        if not name:
            return
        try:
            record = self.ctx.profiles.save_plan(plan, self.state.hardware, name=name.strip(), source="calculator")
        except Exception as exc:
            self.show_error(self.t("Ошибка сохранения", "Save error"), str(exc))
            return
        self.state.profiles_changed.emit()
        self.info(self.t("Профиль сохранён", "Profile saved"), self.t("Профиль сохранён во вкладке Profiles. Проверка стабильности не проводилась; статус — «не тестировался».", "Profile saved on the Profiles tab. No stability test has been run; status is 'untested'.") + f"\nID: {record.id}")

    # ------------------------------------------------------------ print/PDF
    def _report_data(self):
        plans = [self.plans[tier.value] for tier in TIERS if tier.value in self.plans]
        if not plans:
            return None
        request = self._build_request(VariantTier.BALANCED)
        request.overrides = {}
        return build_calculation_report(
            language=self.language,
            mode="calculator",
            hardware=self.state.hardware,
            live=self.state.live,
            request=request,
            plans=plans,
            baseline=self.baseline,
            manual_overrides={tier.value: dict(self.overrides.get(tier.value, {})) for tier in TIERS},
        )

    def _save_report_pdf(self) -> None:
        data = self._report_data()
        if data is None:
            self.info(self.t("Нет расчёта", "No calculation"), self.t("Сначала выполните расчёт.", "Calculate first."))
            return
        self.save_report_pdf(data, report_filename("mtco_timing_calculation", "pdf"))

    def _print_report(self) -> None:
        data = self._report_data()
        if data is None:
            self.info(self.t("Нет расчёта", "No calculation"), self.t("Сначала выполните расчёт.", "Calculate first."))
            return
        self.preview_report_print(data)

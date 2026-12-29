"""Forms used by pages: manual hardware, DRAM IC, motherboard and test result."""

from __future__ import annotations

from datetime import date
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from mtco.core.models import HardwareSnapshot, MemoryType, ProfileRecord
from mtco.core.platforms import load_platforms
from mtco.dram_database import DramIC, DramICDatabase, ICVoltage, validate_ic
from mtco.dram_database.repository import REFERENCE_KEYS
from mtco.gui.i18n import lt
from mtco.gui.theme import tokens
from mtco.gui.widgets import make_table
from mtco.motherboard_database import MotherboardDatabase, MotherboardRecord
from mtco.motherboard_database.repository import validate_board
from mtco.stability_testing.adapters import ADAPTERS
from mtco.timing_engine.tables import GENERIC_REFERENCE


def _dialog_buttons(dialog: QDialog) -> QDialogButtonBox:
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
    buttons.button(QDialogButtonBox.StandardButton.Ok).setText(lt("Сохранить", "Save"))
    buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(lt("Отмена", "Cancel"))
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    return buttons


def _scroll_form(widget: QWidget) -> QScrollArea:
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QScrollArea.Shape.NoFrame)
    scroll.setWidget(widget)
    return scroll


def _spin(minimum: float, maximum: float, value: float, decimals: int = 0, step: float = 1.0, suffix: str = "") -> QDoubleSpinBox | QSpinBox:
    if decimals:
        box = QDoubleSpinBox()
        box.setDecimals(decimals)
        box.setSingleStep(step)
        box.setRange(minimum, maximum)
        box.setValue(value)
    else:
        box = QSpinBox()
        box.setRange(int(minimum), int(maximum))
        box.setSingleStep(int(step))
        box.setValue(int(value))
    if suffix:
        box.setSuffix(suffix)
    return box


class ManualHardwareDialog(QDialog):
    def __init__(self, parent: QWidget | None = None, snapshot: HardwareSnapshot | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(lt("Ручной ввод оборудования", "Manual hardware entry"))
        self.setMinimumWidth(560)
        self._snapshot = snapshot
        content = QWidget()
        form = QFormLayout(content)
        form.setSpacing(9)
        hw = snapshot
        self.cpu_vendor = QComboBox()
        self.cpu_vendor.addItems(["Intel", "AMD", "Other"])
        self.cpu_name = QLineEdit(hw.cpu.name if hw and hw.cpu.name != "Unknown CPU" else "")
        self.cpu_name.setPlaceholderText(lt("Например: Intel Core i7-12700KF", "e.g. Intel Core i7-12700KF"))
        self.board_vendor = QLineEdit(hw.motherboard.vendor if hw and hw.motherboard.vendor != "Unknown" else "")
        self.board_model = QLineEdit(hw.motherboard.model if hw and hw.motherboard.model != "Unknown board" else "")
        self.board_model.setPlaceholderText(lt("Например: B760M PG Riptide", "e.g. B760M PG Riptide"))
        self.chipset = QLineEdit(hw.motherboard.chipset if hw else "")
        self.chipset.setPlaceholderText(lt("Например: Intel B760 / AMD B650 (необязательно)", "e.g. Intel B760 / AMD B650 (optional)"))
        self.memory_type = QComboBox()
        self.memory_type.addItems(["DDR4", "DDR5", "DDR3"])
        if hw:
            idx = self.memory_type.findText(hw.memory_type.value)
            if idx >= 0:
                self.memory_type.setCurrentIndex(idx)
        self.dimm_count = _spin(1, 8, len(hw.modules) if hw and hw.modules else 2)
        self.total_slots = _spin(1, 16, (hw.motherboard.dimm_slots if hw and hw.motherboard.dimm_slots else 4))
        self.ranks = _spin(1, 8, 1)
        self.frequency = _spin(800, 12000, 6000, step=100, suffix=" MT/s")
        if hw and hw.modules:
            speed = next((m.configured_speed_mts or m.rated_speed_mts for m in hw.modules if m.configured_speed_mts or m.rated_speed_mts), None)
            if speed:
                self.frequency.setValue(int(speed))
            ranks = [m.rank for m in hw.modules if m.rank]
            if ranks:
                self.ranks.setValue(max(ranks))
        self.capacity = _spin(1, 256, 16, decimals=1, step=1, suffix=" GiB")
        if hw and hw.modules:
            self.capacity.setValue(float(max(m.capacity_gib for m in hw.modules) or 16))
        self.module_manufacturer = QLineEdit(hw.modules[0].manufacturer if hw and hw.modules else "")
        self.part_number = QLineEdit(hw.modules[0].part_number if hw and hw.modules else "")
        self.topology = QLineEdit("")
        self.topology.setPlaceholderText(lt("Необязательно: 1DPC / 2DPC, особенности платы", "Optional: 1DPC / 2DPC, board notes"))
        form.addRow(lt("Производитель CPU", "CPU vendor"), self.cpu_vendor)
        form.addRow(lt("Модель CPU", "CPU model"), self.cpu_name)
        form.addRow(lt("Производитель платы", "Board vendor"), self.board_vendor)
        form.addRow(lt("Модель платы", "Board model"), self.board_model)
        form.addRow(lt("Чипсет", "Chipset"), self.chipset)
        form.addRow(lt("Тип памяти", "Memory type"), self.memory_type)
        form.addRow(lt("Количество модулей", "DIMM count"), self.dimm_count)
        form.addRow(lt("Всего слотов DIMM", "Total DIMM slots"), self.total_slots)
        form.addRow(lt("Рангов на модуль", "Ranks per DIMM"), self.ranks)
        form.addRow(lt("Частота памяти", "Memory frequency"), self.frequency)
        form.addRow(lt("Объём одного модуля", "Capacity per DIMM"), self.capacity)
        form.addRow(lt("Производитель модулей", "Module manufacturer"), self.module_manufacturer)
        form.addRow(lt("Part Number", "Part Number"), self.part_number)
        form.addRow(lt("Топология / примечание", "Topology / notes"), self.topology)
        layout = QVBoxLayout(self)
        note = QLabel(lt(
            "Ручные данные всегда помечаются как введённые пользователем и не выдаются за автоопределение. "
            "После сохранения можно вернуться к автоопределению в Memory Info.",
            "Manual data are always marked as user-entered and never presented as auto-detected. "
            "You can return to auto-detection in Memory Info.",
        ))
        note.setWordWrap(True)
        note.setObjectName("Muted")
        layout.addWidget(note)
        layout.addWidget(_scroll_form(content), 1)
        layout.addWidget(_dialog_buttons(self))
        if hw:
            idx = self.cpu_vendor.findText(hw.cpu.vendor)
            if idx >= 0:
                self.cpu_vendor.setCurrentIndex(idx)

    def payload(self) -> dict[str, Any]:
        return {
            "cpu_vendor": self.cpu_vendor.currentText(),
            "cpu_name": self.cpu_name.text().strip(),
            "board_vendor": self.board_vendor.text().strip(),
            "board_model": self.board_model.text().strip(),
            "chipset": self.chipset.text().strip(),
            "memory_type": self.memory_type.currentText(),
            "dimm_count": int(self.dimm_count.value()),
            "total_slots": int(self.total_slots.value()),
            "ranks_per_dimm": int(self.ranks.value()),
            "frequency_mts": int(self.frequency.value()),
            "capacity_per_dimm_gib": float(self.capacity.value()),
            "module_manufacturer": self.module_manufacturer.text().strip(),
            "part_number": self.part_number.text().strip(),
            "topology": self.topology.text().strip(),
        }

    def accept(self) -> None:
        if not self.cpu_name.text().strip():
            QMessageBox.warning(self, self.windowTitle(), lt("Укажите модель CPU.", "Enter a CPU model."))
            return
        if not self.board_model.text().strip():
            QMessageBox.warning(self, self.windowTitle(), lt("Укажите модель материнской платы.", "Enter a motherboard model."))
            return
        super().accept()


class ICDialog(QDialog):
    def __init__(self, parent: QWidget | None = None, ic: DramIC | None = None, database: DramICDatabase | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(lt("Запись DRAM IC", "DRAM IC record"))
        self.setMinimumSize(760, 760)
        self.database = database
        self.editing = ic
        self.result_ic: DramIC | None = None
        self._new_defaults = ic is None

        tabs = QTabWidget()
        basic = QWidget()
        form = QFormLayout(basic)
        self.id_edit = QLineEdit(ic.id if ic else "")
        self.id_edit.setPlaceholderText("vendor_family_density")
        self.id_edit.setEnabled(ic is None or bool(ic and ic.user_defined and not any(s.id == ic.id for s in (database._seed if database else []))))
        self.vendor = QLineEdit(ic.vendor if ic else "")
        self.family = QLineEdit(ic.family if ic else "")
        self.marking = QLineEdit(ic.marking if ic else "")
        self.revision = QLineEdit(ic.revision if ic else "")
        self.memory_type = QComboBox()
        self.memory_type.addItems(["DDR4", "DDR5", "DDR3"])
        if ic:
            self.memory_type.setCurrentText(ic.memory_type)
        self.density = _spin(1, 128, ic.density_gb if ic else 16, suffix=" Gb")
        self.die_org = QComboBox()
        self.die_org.addItems(["x4", "x8", "x16", "x32"])
        if ic:
            idx = self.die_org.findText(ic.die_organization)
            if idx >= 0:
                self.die_org.setCurrentIndex(idx)
        self.process = _spin(0, 100, ic.process_nm if ic and ic.process_nm else 0, suffix=" нм")
        self.process.setSpecialValueText("—")
        self.ranks = QLineEdit(", ".join(str(r) for r in ic.ranks_supported) if ic else "1, 2")
        self.confidence = QComboBox()
        self.confidence.addItems(["low", "medium", "high"])
        if ic:
            self.confidence.setCurrentText(ic.data_confidence)
        self.referenced_mts = _spin(800, 12000, ic.reference_mts if ic else 3200, step=100, suffix=" MT/s")
        self.tfc = _spin(10, 2000, ic.tRFC_ns if ic else 350, decimals=1, step=5, suffix=" ns")
        self.tfc2 = _spin(0, 2000, ic.tRFC2_ns if ic and ic.tRFC2_ns else 0, decimals=1, step=5, suffix=" ns")
        self.tfcsb = _spin(0, 2000, ic.tRFCSB_ns if ic and ic.tRFCSB_ns else 0, decimals=1, step=5, suffix=" ns")
        self.tfc2.setSpecialValueText("—")
        self.tfcsb.setSpecialValueText("—")
        self.sweet = QLineEdit(", ".join(str(s) for s in ic.sweet_spot_mts) if ic else "3200, 3600")
        self.max_rec = _spin(800, 14000, ic.max_recommended_mts if ic else 3600, step=100, suffix=" MT/s")
        self.max_freq = _spin(800, 14000, ic.max_frequency_mts if ic else 4000, step=100, suffix=" MT/s")
        for label_ru, label_en, widget in [
            ("ID записи", "Record ID", self.id_edit), ("Производитель", "Vendor", self.vendor),
            ("Семейство", "Family", self.family), ("Маркировка", "Marking", self.marking),
            ("Ревизия / die", "Revision / die", self.revision), ("Тип памяти", "Memory type", self.memory_type),
            ("Плотность кристалла", "Die density", self.density), ("Организация", "Organization", self.die_org),
            ("Техпроцесс (если известен)", "Process (if known)", self.process), ("Поддерживаемые ранги", "Supported ranks", self.ranks),
            ("Достоверность данных", "Data confidence", self.confidence), ("Опорная частота", "Reference frequency", self.referenced_mts),
            ("tRFC1, нс", "tRFC1, ns", self.tfc), ("tRFC2, нс", "tRFC2, ns", self.tfc2), ("tRFCSB, нс", "tRFCSB, ns", self.tfcsb),
            ("Sweet-spot частоты", "Sweet-spot frequencies", self.sweet), ("Макс. рекомендуемая", "Max recommended", self.max_rec),
            ("Макс. граница (риск)", "Max bound (risk)", self.max_freq),
        ]:
            form.addRow(lt(label_ru, label_en), widget)
        form.addRow(lt("Примечание", "Note"), QLabel(lt("Sweet-spot и максимумы — ориентиры планирования, а не гарантия для каждого образца.", "Sweet spots and maximums are planning aids, not a guarantee for every sample.")))
        tabs.addTab(_scroll_form(basic), lt("Основное", "Basics"))

        voltage_page = QWidget()
        vform = QFormLayout(voltage_page)
        volts = ic.voltage if ic else ICVoltage()
        self.v_stock = _spin(0.5, 2.5, volts.stock_v, decimals=2, step=0.01, suffix=" V")
        self.v_ref = _spin(0.5, 2.5, volts.reference_v, decimals=2, step=0.01, suffix=" V")
        self.v_min = _spin(0.5, 2.5, volts.oc_min_v, decimals=2, step=0.01, suffix=" V")
        self.v_max = _spin(0.5, 2.5, volts.oc_max_v, decimals=2, step=0.01, suffix=" V")
        self.v_warn = _spin(0.5, 2.5, volts.warn_v, decimals=2, step=0.01, suffix=" V")
        vform.addRow(lt("JEDEC / stock", "JEDEC / stock"), self.v_stock)
        vform.addRow(lt("Опорное (reference)", "Reference"), self.v_ref)
        vform.addRow(lt("Мин. для разгона", "Min OC voltage"), self.v_min)
        vform.addRow(lt("Макс. рекомендуемое", "Max recommended"), self.v_max)
        vform.addRow(lt("Порог предупреждения", "Warning threshold"), self.v_warn)
        vform.addRow(QLabel(lt("Значения — для планирования; не превышайте документацию производителя кристалла/модуля.", "Planning values only; never exceed the IC/module vendor documentation.")))
        tabs.addTab(_scroll_form(voltage_page), lt("Напряжения", "Voltages"))

        timings_page = QWidget()
        tlayout = QVBoxLayout(timings_page)
        tlayout.addWidget(QLabel(lt("Опорные тайминги в тактах при опорной частоте. Пустые ячейки допустимы; tCL, tRCD, tRP, tRAS обязательны.", "Reference timings in cycles at the reference frequency. Empty cells are allowed; tCL, tRCD, tRP, tRAS are required.")))
        self.timing_table = make_table([lt("Параметр", "Parameter"), lt("Такты", "Cycles")], stretch_last=True, editable=True, min_height=460)
        defaults = (GENERIC_REFERENCE.get(self.memory_type.currentText(), {}).get("timings") or {}) if ic is None else (ic.reference or {})
        self.timing_table.setRowCount(len(REFERENCE_KEYS))
        for row, key in enumerate(REFERENCE_KEYS):
            item = QTableWidgetItem(key)
            item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.timing_table.setItem(row, 0, item)
            value_item = QTableWidgetItem(str(defaults.get(key, "")))
            if key in ("tCL", "tRCD", "tRP", "tRAS"):
                value_item.setToolTip(lt("Обязательное поле", "Required field"))
            self.timing_table.setItem(row, 1, value_item)
        tlayout.addWidget(self.timing_table)
        tabs.addTab(timings_page, lt("Тайминги", "Timings"))

        text_page = QWidget()
        tform = QFormLayout(text_page)
        self.notes_ru = QPlainTextEdit(ic.notes_ru if ic else "")
        self.notes_en = QPlainTextEdit(ic.notes_en if ic else "")
        self.oc_ru = QPlainTextEdit(ic.overclocking_notes_ru if ic else "")
        self.oc_en = QPlainTextEdit(ic.overclocking_notes_en if ic else "")
        self.sources_edit = QPlainTextEdit("\n".join(ic.sources) if ic else "")
        for label_ru, label_en, widget in [
            ("Примечание (RU)", "Notes (RU)", self.notes_ru), ("Примечание (EN)", "Notes (EN)", self.notes_en),
            ("Особенности разгона (RU)", "Overclocking notes (RU)", self.oc_ru), ("Особенности разгона (EN)", "Overclocking notes (EN)", self.oc_en),
            ("Источники (по одному в строке)", "Sources (one per line)", self.sources_edit),
        ]:
            form.addRow(lt(label_ru, label_en), widget)
        tabs.addTab(_scroll_form(text_page), lt("Текст и источники", "Text and sources"))

        layout = QVBoxLayout(self)
        layout.addWidget(tabs, 1)
        buttons = _dialog_buttons(self)
        buttons.accepted.disconnect()
        buttons.accepted.connect(self._try_accept)
        layout.addWidget(buttons)

    def _try_accept(self) -> None:
        try:
            reference = {}
            for row, key in enumerate(REFERENCE_KEYS):
                text = (self.timing_table.item(row, 1).text() if self.timing_table.item(row, 1) else "").strip()
                if text:
                    reference[key] = int(text)
            ranks = []
            for part in self.ranks.text().replace(";", ",").split(","):
                if part.strip():
                    ranks.append(int(part.strip()))
            sweet = []
            for part in self.sweet.text().replace(";", ",").split(","):
                if part.strip():
                    sweet.append(int(part.strip()))
            sources = [line.strip() for line in self.sources_edit.toPlainText().splitlines() if line.strip()]
            payload = {
                "id": self.id_edit.text().strip(),
                "vendor": self.vendor.text().strip(),
                "family": self.family.text().strip(),
                "marking": self.marking.text().strip(),
                "revision": self.revision.text().strip(),
                "process_nm": int(self.process.value()) or None,
                "memory_type": self.memory_type.currentText(),
                "density_gb": int(self.density.value()),
                "die_organization": self.die_org.currentText(),
                "ranks_supported": ranks or [1],
                "voltage": {
                    "stock_v": float(self.v_stock.value()), "reference_v": float(self.v_ref.value()),
                    "oc_min_v": float(self.v_min.value()), "oc_max_v": float(self.v_max.value()), "warn_v": float(self.v_warn.value()),
                },
                "reference_mts": int(self.referenced_mts.value()),
                "reference": reference,
                "tRFC_ns": float(self.tfc.value()),
                "tRFC2_ns": float(self.tfc2.value()) or None,
                "tRFCSB_ns": float(self.tfcsb.value()) or None,
                "sweet_spot_mts": sweet,
                "max_recommended_mts": int(self.max_rec.value()),
                "max_frequency_mts": int(self.max_freq.value()),
                "overclocking_notes_ru": self.oc_ru.toPlainText().strip(),
                "overclocking_notes_en": self.oc_en.toPlainText().strip(),
                "notes_ru": self.notes_ru.toPlainText().strip(),
                "notes_en": self.notes_en.toPlainText().strip(),
                "sources": sources,
                "data_confidence": self.confidence.currentText(),
            }
            candidate = DramIC.from_dict(payload, user_defined=True)
        except (TypeError, ValueError) as exc:
            QMessageBox.warning(self, self.windowTitle(), lt("Проверьте числовые поля: ", "Check numeric fields: ") + str(exc))
            return
        errors = validate_ic(candidate)
        if errors:
            QMessageBox.warning(self, self.windowTitle(), "\n".join("• " + e for e in errors))
            return
        if self.database is not None:
            existing = self.database.get(candidate.id)
            if existing is not None and (self.editing is None or existing.id != self.editing.id):
                QMessageBox.warning(self, self.windowTitle(), lt("Запись с таким ID уже существует. Укажите другой ID.", "A record with this ID already exists. Choose another ID."))
                return
            if any(s.id == candidate.id for s in self.database._seed):
                QMessageBox.warning(self, self.windowTitle(), lt("Нельзя перезаписать встроенную запись. Измените ID (например, добавьте _user).", "Bundled records cannot be overwritten. Change the ID (e.g. add _user)."))
                return
        self.result_ic = candidate
        self.accept()


class BoardDialog(QDialog):
    def __init__(self, parent: QWidget | None = None, board: MotherboardRecord | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(lt("Запись материнской платы", "Motherboard record"))
        self.setMinimumSize(600, 620)
        self.board = board
        self.result_board: MotherboardRecord | None = None
        content = QWidget()
        form = QFormLayout(content)
        self.id_edit = QLineEdit(board.id if board else "")
        self.id_edit.setPlaceholderText("vendor-model-slug")
        self.vendor = QLineEdit(board.vendor if board else "")
        self.model = QLineEdit(board.model if board else "")
        self.chipset = QLineEdit(board.chipset if board else "")
        self.mem_ddr3 = QCheckBox("DDR3")
        self.mem_ddr4 = QCheckBox("DDR4")
        self.mem_ddr5 = QCheckBox("DDR5")
        if board:
            self.mem_ddr3.setChecked("DDR3" in board.memory_types)
            self.mem_ddr4.setChecked("DDR4" in board.memory_types)
            self.mem_ddr5.setChecked("DDR5" in board.memory_types)
        mem_row = QWidget()
        mem_layout = QHBoxLayout(mem_row)
        mem_layout.setContentsMargins(0, 0, 0, 0)
        for box in (self.mem_ddr3, self.mem_ddr4, self.mem_ddr5):
            mem_layout.addWidget(box)
        mem_layout.addStretch(1)
        self.dimm_slots = _spin(0, 32, board.dimm_slots if board and board.dimm_slots else 4)
        self.dimm_slots.setSpecialValueText("—")
        self.ranks = _spin(0, 16, board.ranks_per_channel_max if board and board.ranks_per_channel_max else 0)
        self.ranks.setSpecialValueText("—")
        self.platform = QComboBox()
        self.platform.addItem(lt("Авто (по оборудованию)", "Auto (by hardware)"), "")
        for profile in load_platforms():
            self.platform.addItem(profile.label_ru if lt("", "x") == "" else profile.label_en, profile.id)
        if board and board.platform_profile:
            idx = self.platform.findData(board.platform_profile)
            if idx >= 0:
                self.platform.setCurrentIndex(idx)
        self.topology = QLineEdit(board.topology if board else "")
        self.topology.setPlaceholderText(lt("Например: 4 слота, 2 DIMM/канал, daisy-chain", "e.g. 4 slots, 2 DIMM/channel, daisy-chain"))
        self.notes_ru = QPlainTextEdit(board.notes_ru if board else "")
        self.notes_en = QPlainTextEdit(board.notes_en if board else "")
        self.bios_notes = QPlainTextEdit(board.bios_notes if board else "")
        self.sources = QPlainTextEdit("\n".join(board.sources) if board else "")
        for label_ru, label_en, widget in [
            ("ID записи", "Record ID", self.id_edit), ("Производитель", "Vendor", self.vendor), ("Модель", "Model", self.model),
            ("Чипсет", "Chipset", self.chipset), ("Поддерживаемая память", "Supported memory", mem_row),
            ("Слоты DIMM", "DIMM slots", self.dimm_slots), ("Макс. рангов на канал", "Max ranks per channel", self.ranks),
            ("Профиль платформы", "Platform profile", self.platform), ("Топология", "Topology", self.topology),
            ("Примечания (RU)", "Notes (RU)", self.notes_ru), ("Примечания (EN)", "Notes (EN)", self.notes_en),
            ("Заметки о BIOS", "BIOS notes", self.bios_notes), ("Источники (по одному в строке)", "Sources (one per line)", self.sources),
        ]:
            form.addRow(lt(label_ru, label_en), widget)
        layout = QVBoxLayout(self)
        layout.addWidget(_scroll_form(content), 1)
        buttons = _dialog_buttons(self)
        buttons.accepted.disconnect()
        buttons.accepted.connect(self._try_accept)
        layout.addWidget(buttons)

    def _try_accept(self) -> None:
        mem_types = [name for box, name in ((self.mem_ddr3, "DDR3"), (self.mem_ddr4, "DDR4"), (self.mem_ddr5, "DDR5")) if box.isChecked()]
        board = MotherboardRecord(
            id=self.id_edit.text().strip(), vendor=self.vendor.text().strip(), model=self.model.text().strip(),
            chipset=self.chipset.text().strip(), memory_types=mem_types,
            dimm_slots=int(self.dimm_slots.value()) or None, ranks_per_channel_max=int(self.ranks.value()) or None,
            topology=self.topology.text().strip(), platform_profile=self.platform.currentData(),
            notes_ru=self.notes_ru.toPlainText().strip(), notes_en=self.notes_en.toPlainText().strip(),
            bios_notes=self.bios_notes.toPlainText().strip(),
            sources=[line.strip() for line in self.sources.toPlainText().splitlines() if line.strip()],
            user_defined=True,
        )
        errors = validate_board(board)
        if errors:
            QMessageBox.warning(self, self.windowTitle(), "\n".join("• " + e for e in errors))
            return
        self.result_board = board
        self.accept()


class RecordResultDialog(QDialog):
    def __init__(self, parent: QWidget | None = None, *, profiles: list[ProfileRecord], tools: list[dict[str, Any]], default_tool: str = "memtest86", default_profile: str = "") -> None:
        super().__init__(parent)
        self.setWindowTitle(lt("Зафиксировать результат теста", "Record test result"))
        self.setMinimumWidth(580)
        content = QWidget()
        form = QFormLayout(content)
        self.tool = QComboBox()
        for tool in tools:
            self.tool.addItem(tool["name"], tool["id"])
        idx = self.tool.findData(default_tool)
        if idx >= 0:
            self.tool.setCurrentIndex(idx)
        self.profile = QComboBox()
        self.profile.addItem(lt("Без привязки к профилю", "Not linked to a profile"), "")
        for record in profiles:
            self.profile.addItem(f"{record.name} [{record.plan.get('frequency_mts', '?')} MT/s]", record.id)
        idx = self.profile.findData(default_profile)
        if idx >= 0:
            self.profile.setCurrentIndex(idx)
        self.status = QComboBox()
        self.status.addItem(lt("Пройден (PASS) — по отчёту инструмента", "Passed (PASS) — per tool report"), "passed")
        self.status.addItem(lt("Ошибки (FAIL)", "Failed (FAIL)"), "failed")
        self.errors = QLineEdit()
        self.errors.setPlaceholderText(lt("Необязательно; оставьте пустым, если число ошибок не записано", "Optional; leave empty if error count was not recorded"))
        evidence_row = QWidget()
        evidence_layout = QHBoxLayout(evidence_row)
        evidence_layout.setContentsMargins(0, 0, 0, 0)
        self.evidence = QLineEdit()
        self.evidence.setPlaceholderText(lt("Путь к отчёту/логу (HTML, TXT, скриншот и т. п.)", "Path to report/log (HTML, TXT, screenshot, etc.)"))
        browse = QPushButton(lt("Обзор…", "Browse…"))
        browse.clicked.connect(self._browse)
        evidence_layout.addWidget(self.evidence, 1)
        evidence_layout.addWidget(browse)
        self.notes = QPlainTextEdit()
        self.notes.setPlaceholderText(lt("Что именно проверялось, длительность, температура, число проходов…", "What was tested, duration, temperature, passes…"))
        form.addRow(lt("Инструмент", "Tool"), self.tool)
        form.addRow(lt("Профиль", "Profile"), self.profile)
        form.addRow(lt("Результат", "Result"), self.status)
        form.addRow(lt("Число ошибок", "Error count"), self.errors)
        form.addRow(lt("Свидетельство (отчёт/лог)", "Evidence (report/log)"), evidence_row)
        form.addRow(lt("Примечания", "Notes"), self.notes)
        layout = QVBoxLayout(self)
        warning = QLabel(lt(
            "PASS выставляется только по вашему подтверждению после просмотра отчёта инструмента. MTCO не запускал этот тест автоматически (для загрузочных/интерактивных инструментов) и не гарантирует стабильность.",
            "PASS is recorded only after you confirm that you reviewed the tool's report. MTCO did not run this test automatically (bootable/interactive tools) and does not guarantee stability.",
        ))
        warning.setWordWrap(True)
        warning.setObjectName("Banner")
        layout.addWidget(warning)
        layout.addWidget(_scroll_form(content), 1)
        layout.addWidget(_dialog_buttons(self))

    def _browse(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, lt("Выберите отчёт или лог", "Select report or log"), "", lt("Все файлы (*.*)", "All files (*.*)"))
        if path:
            self.evidence.setText(path)

    def result_payload(self) -> dict[str, Any]:
        errors_text = self.errors.text().strip()
        errors: int | None
        if errors_text:
            try:
                errors = max(0, int(errors_text))
            except ValueError:
                errors = None
        else:
            errors = None
        return {
            "tool_id": self.tool.currentData(),
            "profile_id": self.profile.currentData() or "",
            "passed": self.status.currentData() == "passed",
            "errors": errors,
            "evidence_path": self.evidence.text().strip(),
            "notes": self.notes.toPlainText().strip(),
        }

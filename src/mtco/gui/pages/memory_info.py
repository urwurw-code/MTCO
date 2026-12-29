"""Memory Info: CPU, motherboard, modules and manual hardware entry."""

from __future__ import annotations

import json

from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from mtco.core.models import utc_now
from mtco.gui.dialogs import ManualHardwareDialog
from mtco.gui.formatting import confidence_label, fmt
from mtco.gui.i18n import lt
from mtco.gui.pages.base import BasePage
from mtco.gui.state import AppState
from mtco.gui.widgets import Banner, Card, fill_table, make_table, section_title, small_label
from mtco.gui.workers import TaskRunner
from mtco.hardware_detection.service import manual_snapshot
from mtco.live_memory_reader.generic import SmbiosMemoryAdapter


class MemoryInfoPage(BasePage):
    page_key = "memory"
    title_ru = "Память и оборудование"
    title_en = "Memory & hardware"
    subtitle_ru = "Что именно Windows сообщает о CPU, плате и модулях — с указанием источника и достоверности"
    subtitle_en = "What Windows reports about the CPU, board and modules — with source and confidence"

    def __init__(self, state: AppState, runner: TaskRunner, parent: QWidget | None = None) -> None:
        super().__init__(state, runner, parent)
        self.banner = Banner("", "info")
        self.root.addWidget(self.banner)
        buttons = QHBoxLayout()
        refresh = QPushButton(self.t("Обновить автоопределение", "Refresh auto-detection"))
        refresh.setProperty("variant", "primary")
        refresh.clicked.connect(lambda: self.window().refresh_all())
        manual = QPushButton(self.t("Ввести оборудование вручную…", "Enter hardware manually…"))
        manual.clicked.connect(self._manual_entry)
        auto = QPushButton(self.t("Вернуться к автоопределению", "Return to auto-detection"))
        auto.clicked.connect(self._return_auto)
        spd = QPushButton(self.t("SPD Reader →", "SPD Reader →"))
        spd.clicked.connect(lambda: self.window().navigate("spd"))
        for button in (refresh, manual, auto, spd):
            buttons.addWidget(button)
        buttons.addStretch(1)
        self.root.addLayout(buttons)

        top = QHBoxLayout()
        top.setSpacing(12)
        self.cpu_table = make_table([self.t("Поле", "Field"), self.t("Значение", "Value")], min_height=250)
        cpu_card = Card(self.t("Процессор", "Processor"))
        cpu_card.body.addWidget(self.cpu_table)
        top.addWidget(cpu_card, 1)
        self.board_table = make_table([self.t("Поле", "Field"), self.t("Значение", "Value")], min_height=250)
        board_card = Card(self.t("Материнская плата и BIOS", "Motherboard and BIOS"))
        board_card.body.addWidget(self.board_table)
        top.addWidget(board_card, 1)
        self.root.addLayout(top)

        self.module_card = Card(self.t("Установленные модули (SMBIOS)", "Installed modules (SMBIOS)"))
        self.module_table = make_table(
            [self.t("Слот", "Slot"), self.t("ГиБ", "GiB"), self.t("Тип", "Type"), self.t("Текущая, MT/s", "Configured, MT/s"),
             self.t("Паспортная, MT/s", "Rated, MT/s"), self.t("Канал", "Channel"), self.t("Производитель", "Manufacturer"),
             self.t("Part Number", "Part Number"), self.t("Серийный №", "Serial"), "Rank", "x", self.t("Источник", "Source")],
            min_height=150,
        )
        self.module_card.body.addWidget(self.module_table)
        self.root.addWidget(self.module_card, 1)

        self.notes_card = Card(self.t("Примечания и ограничения", "Notes and limitations"))
        self.notes_label = QLabel("")
        self.notes_label.setWordWrap(True)
        self.notes_label.setObjectName("Muted")
        self.notes_card.body.addWidget(self.notes_label)
        self.root.addWidget(self.notes_card)
        for signal in (self.state.hardware_changed, self.state.scan_changed):
            signal.connect(self.refresh)
        self.refresh()

    def on_show(self) -> None:
        self.refresh()

    def refresh(self) -> None:
        hw = self.state.hardware
        if hw is None:
            self.banner.show_message(self.t("Данных оборудования пока нет. Нажмите «Обновить автоопределение».", "No hardware data yet. Press “Refresh auto-detection”."), "info")
            for table in (self.cpu_table, self.board_table, self.module_table):
                table.setRowCount(0)
            self.notes_label.setText("")
            return
        cpu, mb = hw.cpu, hw.motherboard
        cpu_rows = [
            (self.t("Производитель", "Vendor"), cpu.vendor),
            (self.t("Модель", "Name"), cpu.name),
            (self.t("Поколение", "Generation"), cpu.generation),
            (self.t("Family / Model / Stepping", "Family / Model / Stepping"), f"{fmt(cpu.family)} / {fmt(cpu.model)} / {fmt(cpu.stepping)}"),
            (self.t("Ядра / потоки", "Cores / threads"), f"{fmt(cpu.cores)} / {fmt(cpu.threads)}"),
            (self.t("Платформа / сокет", "Platform / socket"), f"{cpu.platform or '—'} / {cpu.socket or '—'}"),
            (self.t("Контроллер памяти (IMC)", "Memory controller (IMC)"), cpu.imc or "—"),
            (self.t("Поддерживаемые типы памяти", "Supported memory types"), ", ".join(cpu.memory_types_supported) or "—"),
            (self.t("JEDEC-ориентир частоты CPU", "CPU JEDEC frequency reference"), f"{cpu.max_memory_speed_mts or '—'} MT/s"),
            (self.t("Источник", "Source"), f"{cpu.source} · {confidence_label(cpu.confidence, self.language)}"),
        ]
        fill_table(self.cpu_table, [(k, fmt(v)) for k, v in cpu_rows])
        board_rows = [
            (self.t("Производитель", "Vendor"), mb.vendor),
            (self.t("Модель", "Model"), mb.model),
            (self.t("Версия платы", "Board revision"), mb.version or "—"),
            (self.t("Чипсет", "Chipset"), mb.chipset or "—"),
            (self.t("Источник чипсета", "Chipset source"), f"{mb.chipset_source} · {confidence_label(mb.chipset_confidence, self.language)}"),
            (self.t("Версия BIOS", "BIOS version"), mb.bios_version or "—"),
            (self.t("Дата BIOS", "BIOS date"), mb.bios_date or "—"),
            (self.t("Слотов DIMM", "DIMM slots"), fmt(mb.dimm_slots)),
            (self.t("Занято / всего", "Populated / total"), f"{hw.used_slots} / {fmt(mb.dimm_slots)}"),
            (self.t("Поддерживаемые типы", "Supported types"), ", ".join(mb.supported_memory_types) or "—"),
            (self.t("Топология", "Topology"), hw.topology or "—"),
            (self.t("Профиль платформы", "Platform profile"), hw.platform_profile_label or "—"),
            (self.t("Источник", "Source"), mb.source),
        ]
        fill_table(self.board_table, [(k, fmt(v)) for k, v in board_rows])
        rows = []
        for module in hw.modules:
            rows.append((
                module.locator, f"{module.capacity_gib:g}", module.memory_type, fmt(module.configured_speed_mts),
                fmt(module.rated_speed_mts), module.channel or "—", module.manufacturer or "—", module.part_number or "—",
                module.serial_number or "—", fmt(module.rank), fmt(module.device_width), module.source,
            ))
        fill_table(self.module_table, rows)
        notes = []
        if mb.topology_notes:
            notes.append(mb.topology_notes)
        if mb.notes:
            notes.append(mb.notes)
        if hw.manual_entry:
            notes.append(self.t("Все данные на этой странице введены вручную и помечены как ручной ввод.", "All data on this page are user-entered and marked as manual input."))
        notes.append(self.t("ConfiguredClockSpeed — значение, сообщённое прошивкой Windows; это не обязательно текущая частота в момент чтения. Manufacturer/Part Number/Serial могут быть пустыми или закодированными, если производитель не заполнил SMBIOS.", "ConfiguredClockSpeed is reported by Windows firmware and is not necessarily the live frequency at read time. Manufacturer/Part Number/Serial may be blank or encoded if the vendor did not populate SMBIOS."))
        self.notes_label.setText("\n".join("• " + n for n in notes))
        if hw.warnings:
            self.banner.show_message(" • ".join(hw.warnings[:4]), "warn")
        elif self.state.scanning:
            self.banner.show_message(self.t("Идёт фоновое сканирование…", "Background scan in progress…"), "info")
        else:
            self.banner.clear()

    def _manual_entry(self) -> None:
        dialog = ManualHardwareDialog(self, self.state.hardware)
        if dialog.exec() != ManualHardwareDialog.DialogCode.Accepted:
            return
        payload = dialog.payload()
        self.ctx.settings.set("manual_hardware", json.dumps(payload, ensure_ascii=False))
        snapshot = manual_snapshot(payload, self.ctx.board_db)
        snapshot.warnings.append(self.t("Используются данные ручного ввода оборудования.", "Manual hardware input is in use."))
        self.state.hardware = snapshot
        self.state.live = SmbiosMemoryAdapter().read(snapshot)
        self.state.spd_modules = [m for m in self.state.spd_modules if not m.source.startswith("PawnIO SMBus")]
        self.state.spd_meta = {}
        self.state.spd_error = self.t("Для ручного оборудования SPD автоматически не читался.", "SPD was not read automatically for manual hardware.")
        self.state.hardware_changed.emit()
        self.state.live_changed.emit()
        self.state.spd_changed.emit()
        self.banner.show_message(self.t("Оборудование сохранено как ручной ввод. Автоопределение отключено до нажатия «Вернуться к автоопределению».", "Hardware saved as manual input. Auto-detection is disabled until “Return to auto-detection” is pressed."), "ok")

    def _return_auto(self) -> None:
        self.ctx.settings.set("manual_hardware", "")
        self.window().refresh_all()

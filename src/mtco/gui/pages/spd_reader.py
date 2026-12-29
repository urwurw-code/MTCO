"""SPD Reader: hardware read, BIN import/export, decoding, profiles and comparison."""

from __future__ import annotations

import html
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QTabWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from mtco.gui.formatting import confidence_label, fmt
from mtco.gui.i18n import lt
from mtco.gui.pages.base import BasePage
from mtco.gui.state import AppState
from mtco.gui.widgets import Banner, Card, fill_table, hexdump, make_table, small_label
from mtco.gui.workers import TaskRunner
from mtco.spd_decoder import decode_spd
from mtco.spd_decoder.decoder import compare_spd, load_spd_file
from mtco.spd_reader import export_spd_dumps, save_spd_bin, suggest_spd_dump_name


class SpdReaderPage(BasePage):
    page_key = "spd"
    title_ru = "SPD Reader"
    title_en = "SPD Reader"
    subtitle_ru = "Чтение SPD через PawnIO SMBus, разбор JEDEC/XMP/EXPO, дамп BIN и сравнение модулей"
    subtitle_en = "SPD over PawnIO SMBus, JEDEC/XMP/EXPO decoding, BIN dump and module comparison"

    def __init__(self, state: AppState, runner: TaskRunner, parent: QWidget | None = None) -> None:
        super().__init__(state, runner, parent)
        buttons = QHBoxLayout()
        self.read_btn = QPushButton(self.t("Прочитать SPD из установленной памяти", "Read SPD from installed memory"))
        self.read_btn.setProperty("variant", "primary")
        self.read_btn.clicked.connect(lambda: self.window().read_spd_async())
        self.open_btn = QPushButton(self.t("Открыть BIN…", "Open BIN…"))
        self.open_btn.clicked.connect(self._open_bin)
        self.save_btn = QPushButton(self.t("Сохранить дамп SPD…", "Save SPD dump…"))
        self.save_btn.setToolTip(self.t(
            "Сохранить исходные байты выбранного SPD без изменений",
            "Save the selected SPD bytes unmodified",
        ))
        self.save_btn.clicked.connect(self._save_bin)
        self.save_all_btn = QPushButton(self.t("Все дампы в ZIP…", "All dumps (ZIP)…"))
        self.save_all_btn.setToolTip(self.t(
            "Сохранить исходные дампы всех модулей и manifest.json с SHA-256",
            "Save raw dumps of all modules plus manifest.json with SHA-256 hashes",
        ))
        self.save_all_btn.clicked.connect(self._save_all_bins)
        for button in (self.read_btn, self.open_btn, self.save_btn, self.save_all_btn):
            buttons.addWidget(button)
        buttons.addStretch(1)
        buttons.addWidget(QLabel(self.t("Модуль:", "Module:")))
        self.module_combo = QComboBox()
        self.module_combo.setMinimumWidth(280)
        self.module_combo.currentIndexChanged.connect(self._show_selected)
        buttons.addWidget(self.module_combo)
        self.root.addLayout(buttons)
        self.banner = Banner("", "info")
        self.root.addWidget(self.banner)

        self.tabs = QTabWidget()
        self.summary = QTextBrowser()
        self.summary.setOpenExternalLinks(False)
        self.summary.setStyleSheet("QTextBrowser { border: none; background: transparent; }")
        self.tabs.addTab(self.summary, self.t("Обзор", "Summary"))

        self.profiles_table = make_table(
            [self.t("Тип", "Kind"), self.t("Имя", "Name"), self.t("Версия", "Version"), "MT/s",
             self.t("Тайминги (такты)", "Timings (cycles)"), self.t("Напряжения", "Voltages"), self.t("Примечания / CRC", "Notes / CRC")],
            min_height=260,
        )
        self.tabs.addTab(self.profiles_table, self.t("Профили", "Profiles"))
        self.fields_table = make_table(["Offset", self.t("Поле", "Field"), self.t("Значение", "Value"), "Raw"], min_height=300)
        self.tabs.addTab(self.fields_table, self.t("Поля", "Fields"))
        self.hex_view = QPlainTextEdit()
        self.hex_view.setReadOnly(True)
        mono = QFont("Cascadia Mono")
        mono.setStyleHint(QFont.StyleHint.Monospace)
        mono.setFamilies(["Cascadia Mono", "Consolas", "Courier New"])
        self.hex_view.setFont(mono)
        self.tabs.addTab(self.hex_view, "HEX")
        compare_widget = QWidget()
        compare_layout = QVBoxLayout(compare_widget)
        compare_layout.setContentsMargins(10, 10, 10, 10)
        compare_top = QHBoxLayout()
        compare_top.addWidget(QLabel(self.t("Сравнить выбранный модуль с:", "Compare selected module with:")))
        self.compare_combo = QComboBox()
        self.compare_combo.currentIndexChanged.connect(self._refresh_compare)
        compare_top.addWidget(self.compare_combo, 1)
        compare_layout.addLayout(compare_top)
        self.compare_table = make_table([self.t("Поле", "Field"), self.t("Выбранный", "Selected"), self.t("Второй", "Other"), self.t("Совпадает", "Same")], min_height=260)
        compare_layout.addWidget(self.compare_table)
        self.tabs.addTab(compare_widget, self.t("Сравнение", "Compare"))
        self.root.addWidget(self.tabs, 1)
        self.meta_label = small_label("")
        self.root.addWidget(self.meta_label)

        self.state.spd_changed.connect(self.refresh)
        self.state.scan_changed.connect(self.refresh)
        self.refresh()

    def on_show(self) -> None:
        self.refresh()

    def refresh(self) -> None:
        modules = self.state.spd_modules
        previous = self.module_combo.currentIndex()
        self.module_combo.blockSignals(True)
        self.module_combo.clear()
        for index, module in enumerate(modules):
            label = self._module_label(module, index)
            self.module_combo.addItem(label, index)
        if modules and 0 <= previous < len(modules):
            self.module_combo.setCurrentIndex(previous)
        self.module_combo.blockSignals(False)
        self.compare_combo.blockSignals(True)
        self.compare_combo.clear()
        self.compare_combo.addItem(self.t("— не выбрано —", "— none —"), -1)
        for index, module in enumerate(modules):
            self.compare_combo.addItem(self._module_label(module, index), index)
        self.compare_combo.blockSignals(False)
        self.read_btn.setEnabled(not self.state.scanning)
        if not modules:
            self.summary.setHtml(
                f"<p>{html.escape(self.t('SPD ещё не прочитан. Нажмите «Прочитать SPD из установленной памяти» или откройте сохранённый BIN-файл.', 'SPD has not been read yet. Press “Read SPD from installed memory” or open a saved BIN file.'))}</p>"
            )
            self.fields_table.setRowCount(0)
            self.profiles_table.setRowCount(0)
            self.hex_view.setPlainText("")
            self.compare_table.setRowCount(0)
            self.save_btn.setEnabled(False)
            self.save_all_btn.setEnabled(False)
            self._show_banner()
            return
        self.save_btn.setEnabled(True)
        self.save_all_btn.setEnabled(True)
        self._show_selected()
        self._refresh_compare()
        self._show_banner()

    def _show_banner(self) -> None:
        if self.state.scanning:
            self.banner.show_message(self.t("Выполняется чтение SPD… Это может занять несколько секунд; GUI не блокируется.", "Reading SPD… This may take a few seconds; the GUI stays responsive."), "info")
        elif self.state.spd_error:
            self.banner.show_message(self.t("SPD: ", "SPD: ") + self.state.spd_error, "warn")
        else:
            errors = (self.state.spd_meta or {}).get("errors") or []
            if errors:
                self.banner.show_message(self.t("Замечания при чтении SPD: ", "SPD read notes: ") + " • ".join(errors[:3]), "warn")
            else:
                self.banner.clear()

    @staticmethod
    def _module_label(module, index: int) -> str:
        if module.smbus_address is not None:
            prefix = f"SPD 0x{module.smbus_address:02X}"
        else:
            prefix = Path(module.file_path).name if module.file_path else f"SPD #{index + 1}"
        ident = " ".join(part for part in (module.module_manufacturer, module.part_number) if part)
        return f"{prefix} · {module.memory_type} · {ident or '—'} · {module.capacity_gb:g} GB"

    def _current(self):
        index = self.module_combo.currentIndex()
        return self.module_combo.itemData(index) if index >= 0 else None

    def _show_selected(self) -> None:
        modules = self.state.spd_modules
        index = self._current()
        if index is None or not (0 <= int(index) < len(modules)):
            return
        index = int(index)
        module = modules[index]
        self.summary.setHtml(self._summary_html(module))
        fill_table(self.profiles_table, [
            (
                p.kind, p.name, p.version or "—", p.frequency_mts,
                ", ".join(f"{k}={v}" for k, v in p.timings.items()),
                ", ".join(f"{k}={v}" for k, v in p.voltages.items()) or "—",
                ("CRC " + ("OK" if p.checksum_ok else "не OK") + ". " if p.checksum_ok is not None else "") + " ".join(p.notes),
            )
            for p in module.profiles
        ] or [(self.t("Нет профилей", "No profiles"), "", "", "", "", "", "")])
        fill_table(self.fields_table, [(f["offset"], f["label"], f["value"], f.get("raw", "")) for f in module.raw_fields])
        self.hex_view.setPlainText(hexdump(module.raw))
        meta = self.state.spd_meta or {}
        meta_parts = []
        if module.source.startswith("PawnIO SMBus"):
            meta_parts.append(f"{meta.get('adapter', module.source)}; {meta.get('controller_identity', '')}")
        if module.file_path:
            meta_parts.append(module.file_path)
        if module.temperature_c is not None:
            meta_parts.append(self.t(f"Температура SPD hub: {module.temperature_c:g} °C", f"SPD hub temperature: {module.temperature_c:g} °C"))
        self.meta_label.setText(" · ".join(meta_parts))

    def _summary_html(self, module) -> str:
        def esc(value) -> str:
            return html.escape(fmt(value))
        title = f"{module.module_manufacturer} {module.part_number or ''}".strip() or self.t("SPD-модуль", "SPD module")
        rows = [
            (self.t("Тип / ревизия SPD", "Type / SPD revision"), f"{module.memory_type} / {module.spd_revision or '—'}"),
            (self.t("Тип модуля", "Module type"), module.module_type),
            (self.t("Объём", "Capacity"), f"{module.capacity_gb:g} GB ({module.capacity_gib:g} GiB)"),
            (self.t("Ранги / организация", "Ranks / organisation"), f"{fmt(module.rank_count)}R × x{fmt(module.device_width)} · шина {fmt(module.bus_width)}-bit · каналов {fmt(module.channels)}"),
            (self.t("DRAM-производитель", "DRAM manufacturer"), f"{module.dram_manufacturer or '—'} ({module.dram_manufacturer_id or '—'})"),
            (self.t("DRAM stepping / ревизия", "DRAM stepping / revision"), f"{module.dram_stepping or '—'} {('(' + module.dram_revision + ')') if module.dram_revision else ''}".strip()),
            (self.t("Модуль: производитель / ID", "Module manufacturer / ID"), f"{module.module_manufacturer or '—'} ({module.module_manufacturer_id or '—'})"),
            (self.t("Part Number / ревизия", "Part Number / revision"), f"{module.part_number or '—'} / {module.module_revision or '—'}"),
            (self.t("Серийный номер / дата", "Serial / manufacturing date"), f"{module.serial_number or '—'} / {module.manufacturing_date or '—'}"),
            (self.t("tCKmin / tCKmax", "tCKmin / tCKmax"), f"{fmt(module.tck_min_ps)} ps / {fmt(module.tck_max_ps)} ps"),
            (self.t("Пакет / кристаллы", "Package / dies"), f"{module.package_type} · {module.bank_groups or '—'} BG · {fmt(module.density_gb)} Gb/die"),
            (self.t("Поддерживаемые CAS", "Supported CAS"), ", ".join(map(str, module.cas_supported)) or "—"),
            (self.t("Термодатчик / температура", "Thermal sensor / temperature"), f"{self.t('есть', 'present') if module.thermal_sensor else self.t('нет данных', 'no data')} / {fmt(module.temperature_c, '—')} °C"),
            (self.t("XMP / EXPO", "XMP / EXPO"), f"XMP {module.xmp_version or '—'} · EXPO {module.expo_version or '—'} · профилей: {len(module.xmp_profiles)}/{len(module.expo_profiles)}"),
            (self.t("CRC", "CRC"), "; ".join(f"{c.get('label')}: {c.get('status')}" for c in module.crc_checks) or "—"),
            (self.t("Источник / достоверность", "Source / confidence"), f"{module.source} · {confidence_label(module.confidence, self.language)}"),
        ]
        html_rows = "".join(f"<tr><th style='text-align:left;padding:4px 14px 4px 0;vertical-align:top;'>{esc(k)}</th><td style='padding:4px 0;'>{esc(v)}</td></tr>" for k, v in rows)
        warnings = ""
        if module.warnings:
            warnings = "<div style='margin-top:12px;padding:10px 12px;border-left:3px solid #f59e0b;'><b>" + esc(self.t("Предупреждения", "Warnings")) + "</b><ul>" + "".join(f"<li>{esc(w)}</li>" for w in module.warnings) + "</ul></div>"
        note = esc(self.t(
            "Значения XMP/EXPO — профили производителя из SPD. XMP/EXPO не являются частью JEDEC; названия профилей могут быть нестандартными. Производитель DRAM не доказывает конкретный кристалл.",
            "XMP/EXPO values are vendor profiles stored in SPD. XMP/EXPO are not JEDEC; profile names may be non-standard. The DRAM manufacturer does not identify a specific die.",
        ))
        return f"<h2 style='margin:0 0 4px;'>{esc(title)}</h2><p style='margin:0 0 12px;opacity:.65;'>{esc(module.memory_type)} · {esc(module.size)} {esc(self.t('байт', 'bytes'))}</p><table style='border-collapse:collapse;'>{html_rows}</table>{warnings}<p style='margin-top:14px;opacity:.65;font-size:9pt;'>{note}</p>"

    def _refresh_compare(self) -> None:
        modules = self.state.spd_modules
        left_index = self._current()
        right_index = self.compare_combo.currentData()
        if left_index is None or right_index is None or right_index == -1 or left_index == right_index:
            self.compare_table.setRowCount(0)
            return
        left_index, right_index = int(left_index), int(right_index)
        if not (0 <= left_index < len(modules) and 0 <= right_index < len(modules)):
            return
        rows = compare_spd(modules[left_index], modules[right_index])
        fill_table(self.compare_table, [(row["field"], fmt(row["left"]), fmt(row["right"]), self.t("да", "yes") if row["same"] else self.t("нет", "no")) for row in rows])

    def _open_bin(self) -> None:
        path = self.get_open_path(self.t("Открыть SPD BIN", "Open SPD BIN"), self.t("SPD BIN (*.bin *.spd *.rom);;Все файлы (*.*)", "SPD BIN (*.bin *.spd *.rom);;All files (*.*)"))
        if not path:
            return
        try:
            module = load_spd_file(path)
        except Exception as exc:
            self.show_error(self.t("Ошибка SPD", "SPD error"), str(exc))
            return
        self.state.add_loaded_spd(module)
        self.state.spd_modules = self.state.spd_modules
        self.state.spd_changed.emit()
        self.module_combo.setCurrentIndex(len(self.state.spd_modules) - 1)
        self.module_combo.setCurrentIndex(self.module_combo.count() - 1)

    def _save_bin(self) -> None:
        index = self._current()
        if index is None:
            return
        index = int(index)
        module = self.state.spd_modules[index]
        default = suggest_spd_dump_name(module, index)
        path = self.get_save_path(self.t("Сохранить дамп SPD", "Save SPD dump"), default, "BIN (*.bin);;All files (*.*)")
        if not path:
            return
        if not path.lower().endswith(".bin"):
            path += ".bin"
        try:
            saved = save_spd_bin(module, path)
        except Exception as exc:
            self.show_error(self.t("Ошибка сохранения", "Save error"), str(exc))
            return
        self.info(self.t("SPD сохранён", "SPD saved"), self.t("Оригинальные байты SPD без изменений сохранены в:\n", "Original SPD bytes were saved unmodified to:\n") + str(saved))

    def _save_all_bins(self) -> None:
        modules = list(self.state.spd_modules)
        if not modules:
            return
        default = f"mtco_spd_dumps_{datetime.now():%Y%m%d_%H%M}.zip"
        path = self.get_save_path(self.t("Сохранить все дампы SPD", "Save all SPD dumps"), default, "ZIP (*.zip);;All files (*.*)")
        if not path:
            return
        if not path.lower().endswith(".zip"):
            path += ".zip"
        try:
            saved = export_spd_dumps(modules, path)
        except Exception as exc:
            self.show_error(self.t("Ошибка сохранения", "Save error"), str(exc))
            return
        self.info(
            self.t("Дампы SPD сохранены", "SPD dumps saved"),
            self.t(
                f"Сохранено модулей: {len(modules)}. Исходные байты и manifest.json с SHA-256:\n",
                f"Modules saved: {len(modules)}. Raw bytes and manifest.json with SHA-256:\n",
            ) + str(saved),
        )

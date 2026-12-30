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
    QLineEdit,
    QMessageBox,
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
        self.compare_widget = compare_widget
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

        library_widget = QWidget()
        library_layout = QVBoxLayout(library_widget)
        library_layout.setContentsMargins(10, 10, 10, 10)
        library_top = QHBoxLayout()
        self.library_search = QLineEdit()
        self.library_search.setPlaceholderText(self.t(
            "Поиск по модулю, part number, серийному номеру, ошибке…",
            "Search by module, part number, serial, error…",
        ))
        self.library_search.textChanged.connect(self._refresh_library)
        library_top.addWidget(self.library_search, 1)
        self.library_load_btn = QPushButton(self.t("Загрузить в анализ", "Load for analysis"))
        self.library_load_btn.clicked.connect(self._library_load)
        self.library_compare_btn = QPushButton(self.t("Сравнить с текущим", "Compare with current"))
        self.library_compare_btn.clicked.connect(self._library_compare)
        self.library_export_btn = QPushButton(self.t("Экспорт ZIP…", "Export ZIP…"))
        self.library_export_btn.clicked.connect(self._library_export)
        self.library_delete_btn = QPushButton(self.t("Удалить", "Delete"))
        self.library_delete_btn.clicked.connect(self._library_delete)
        for button in (self.library_load_btn, self.library_compare_btn, self.library_export_btn, self.library_delete_btn):
            library_top.addWidget(button)
        library_layout.addLayout(library_top)
        self.library_table = make_table(
            [self.t("Дата", "Date"), self.t("Тип", "Type"), self.t("Модуль / Part", "Module / Part"),
             self.t("CRC / ошибка", "CRC / error"), self.t("Байт", "Bytes"), self.t("SHA-256", "SHA-256"), "BIN"],
            min_height=260,
        )
        self.library_table.itemSelectionChanged.connect(self._library_selection_changed)
        library_layout.addWidget(self.library_table)
        self.library_hint = QLabel("")
        self.library_hint.setObjectName("Small")
        self.library_hint.setWordWrap(True)
        library_layout.addWidget(self.library_hint)
        self.tabs.addTab(library_widget, self.t("Библиотека", "Library"))
        self._library_entries = []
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
        self._refresh_library()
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
        hints = self._catalog_hints_html(module)
        return f"<h2 style='margin:0 0 4px;'>{esc(title)}</h2><p style='margin:0 0 12px;opacity:.65;'>{esc(module.memory_type)} · {esc(module.size)} {esc(self.t('байт', 'bytes'))}</p><table style='border-collapse:collapse;'>{html_rows}</table>{warnings}{hints}<p style='margin-top:14px;opacity:.65;font-size:9pt;'>{note}</p>"

    def _catalog_hints_html(self, module) -> str:
        """Cross-reference SPD part number with local kit catalog and board QVL."""
        part_number = str(getattr(module, "part_number", "") or "").strip()
        if not part_number:
            return ""
        blocks: list[str] = []
        try:
            kit = self.ctx.kit_db.find_by_part_number(part_number)
        except Exception:
            kit = None
        if kit is not None:
            timings = ", ".join(f"{key}={value}" for key, value in kit.timings.items())
            ic = f"{kit.ic_vendor} {kit.ic_family}".strip() or "—"
            kit_text = (
                f"{kit.vendor} {kit.family} · {kit.memory_type} {kit.kit_capacity_gb:g} GB "
                f"({kit.module_count} × {kit.module_capacity_gb:g} GB) · {kit.rated_mts} MT/s · {kit.profile or '—'}"
                + (f" · {timings}" if timings else "")
                + (f" · {kit.voltage_v:g} V" if kit.voltage_v is not None else "")
                + f" · IC: {ic} ({confidence_label(kit.ic_confidence, self.language)})"
            )
            blocks.append(
                "<div style='margin-top:12px;padding:8px 12px;border-left:3px solid #38bdf8;'>"
                f"<b>{html.escape(self.t('Совпадение в каталоге комплектов', 'Match in the memory kit catalog'))}</b>"
                f"<div>{html.escape(kit_text)}</div>"
                f"<div style='opacity:.7;font-size:9pt;'>{html.escape(kit.notes(self.language))}</div></div>"
            )
        else:
            blocks.append(
                "<div style='margin-top:12px;padding:8px 12px;border-left:3px solid #64748b;'>"
                f"<b>{html.escape(self.t('Каталог комплектов', 'Memory kit catalog'))}</b>: "
                + html.escape(self.t(
                    "точного совпадения part number нет — SPD-бренд/part нельзя гарантированно сопоставить с розничным комплектом.",
                    "no exact part-number match — the SPD brand/part cannot be reliably mapped to a retail kit.",
                )) + "</div>"
            )
        # Board QVL cross-check (local curated subset only).
        hardware = self.state.hardware
        board = None
        if hardware is not None:
            try:
                board = self.ctx.board_db.match(
                    hardware.motherboard.vendor, hardware.motherboard.model,
                    hardware.memory_type.value if hardware.modules else None,
                )
            except Exception:
                board = None
        qvl_rows = []
        if board is not None:
            try:
                qvl_rows = self.ctx.qvl_db.matches_board(board.id, part_number)
            except Exception:
                qvl_rows = []
            if qvl_rows:
                items = "".join(
                    f"<li>{html.escape(record.vendor)} · {html.escape(record.part_number)} · "
                    f"{html.escape(record.configuration or '—')} · {record.rated_mts} MT/s"
                    f" — {html.escape(record.notes_en if self.language == 'en' and record.notes_en else record.notes_ru)}</li>"
                    for record in qvl_rows[:5]
                )
                blocks.append(
                    "<div style='margin-top:10px;padding:8px 12px;border-left:3px solid #34d399;'>"
                    f"<b>{html.escape(self.t('Совпадение в локальной выборке QVL', 'Match in the local QVL subset'))}</b>"
                    f"<div>{html.escape(self.t('Плата', 'Board'))}: {html.escape(board.vendor)} {html.escape(board.model)}</div>"
                    + (f"<ul>{items}</ul>" if items else "")
                    + "</div>"
                )
            else:
                blocks.append(
                    "<div style='margin-top:10px;padding:8px 12px;border-left:3px solid #64748b;'>"
                    f"<b>{html.escape(self.t('QVL', 'QVL'))}</b>: "
                    + html.escape(self.t(
                        f"для платы {board.vendor} {board.model} в локальной выборке совпадений part number нет. "
                        "Это не значит, что модуль не поддерживается: выборка неполная, проверяйте официальный QVL производителя платы.",
                        f"no part-number match for board {board.vendor} {board.model} in the local subset. "
                        "This does not mean the module is unsupported: the subset is incomplete; check the board vendor's official QVL.",
                    )) + "</div>"
                )
        else:
            blocks.append(
                "<div style='margin-top:10px;padding:8px 12px;border-left:3px solid #64748b;'>"
                f"<b>{html.escape(self.t('QVL', 'QVL'))}</b>: "
                + html.escape(self.t(
                    "плата не определена — QVL-подсказка недоступна. В локальной базе только выборка ASUS ROG QVL.",
                    "board not identified — QVL hint is unavailable. The local database contains only an ASUS ROG QVL subset.",
                )) + "</div>"
            )
        return "".join(blocks)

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

    # ------------------------------------------------------- SPD library tab
    def _refresh_library(self) -> None:
        try:
            entries = self.ctx.spd_library.list()
        except Exception:
            entries = []
        query = self.library_search.text().strip().lower()
        self._library_entries = []
        rows: list[tuple[Any, ...]] = []
        for entry in entries:
            haystack = " ".join([
                entry.memory_type, entry.module_manufacturer, entry.part_number,
                entry.serial_number, entry.crc_status, entry.error, entry.file,
            ]).lower()
            if query and query not in haystack:
                continue
            self._library_entries.append(entry)
            module = " ".join(x for x in (entry.module_manufacturer, entry.part_number) if x) or entry.serial_number or "—"
            status = entry.crc_status if entry.decode_ok else (entry.error or self.t("сырой дамп", "raw dump"))
            rows.append((
                (entry.saved_at or "").replace("T", " ")[:19],
                entry.memory_type if entry.decode_ok else f"RAW · {entry.memory_type}",
                module,
                status or "—",
                entry.size,
                entry.sha256[:16],
                entry.file,
            ))
        fill_table(self.library_table, rows, empty_text="")
        total = len(entries)
        self.library_hint.setText(self.t(
            f"Автосохранённых дампов: {total}. Папка: {self.ctx.paths.spd_dir}. Хранятся исходные байты; декодирование и сравнение выполняются локально.",
            f"Auto-saved dumps: {total}. Folder: {self.ctx.paths.spd_dir}. Raw bytes are stored; decoding and comparison stay local.",
        ))
        has_entries = bool(self._library_entries)
        self.library_export_btn.setEnabled(total > 0)
        self.library_load_btn.setEnabled(has_entries)
        self.library_delete_btn.setEnabled(has_entries)
        self.library_compare_btn.setEnabled(has_entries and bool(self.state.spd_modules))
        if has_entries:
            self.library_table.selectRow(0)
        else:
            self.library_table.clearSelection()

    def _library_selection_changed(self) -> None:
        has = self._selected_library_entry() is not None
        self.library_load_btn.setEnabled(has)
        self.library_delete_btn.setEnabled(has)
        self.library_compare_btn.setEnabled(has and bool(self.state.spd_modules))

    def _selected_library_entry(self):
        row = self.library_table.currentRow()
        if 0 <= row < len(self._library_entries):
            return self._library_entries[row]
        return None

    def _library_load(self) -> None:
        entry = self._selected_library_entry()
        if entry is None:
            return
        try:
            module = self.ctx.spd_library.decode(entry)
        except Exception as exc:
            self.show_error(self.t("Не удалось декодировать дамп", "Could not decode dump"), str(exc))
            return
        module.source = f"SPD library · {entry.id}"
        try:
            module.file_path = str(self.ctx.spd_library.path_for(entry))
        except Exception:
            pass
        self.state.spd_modules.append(module)
        self.state.spd_changed.emit()
        self.module_combo.setCurrentIndex(self.module_combo.count() - 1)

    def _library_compare(self) -> None:
        entry = self._selected_library_entry()
        index = self._current()
        if entry is None or index is None:
            self.info(self.t("Нет данных", "No data"), self.t("Выберите текущий модуль и запись библиотеки.", "Select a current module and a library entry."))
            return
        try:
            loaded = self.ctx.spd_library.decode(entry)
        except Exception as exc:
            self.show_error(self.t("Не удалось декодировать дамп", "Could not decode dump"), str(exc))
            return
        current = self.state.spd_modules[int(index)]
        rows = compare_spd(current, loaded)
        self.compare_combo.blockSignals(True)
        self.compare_combo.setCurrentIndex(0)
        self.compare_combo.blockSignals(False)
        fill_table(self.compare_table, [(
            row["field"], fmt(row["left"]), fmt(row["right"]),
            self.t("да", "yes") if row["same"] else self.t("нет", "no"),
        ) for row in rows])
        self.tabs.setCurrentWidget(self.compare_widget)

    def _library_export(self) -> None:
        default = f"mtco_spd_library_{datetime.now():%Y%m%d_%H%M}.zip"
        path = self.get_save_path(self.t("Экспорт библиотеки SPD", "Export SPD library"), default, "ZIP (*.zip);;All files (*.*)")
        if not path:
            return
        if not path.lower().endswith(".zip"):
            path += ".zip"
        try:
            saved = self.ctx.spd_library.export_zip(path)
        except Exception as exc:
            self.show_error(self.t("Ошибка экспорта", "Export error"), str(exc))
            return
        self.info(self.t("Библиотека экспортирована", "Library exported"), str(saved))

    def _library_delete(self) -> None:
        entry = self._selected_library_entry()
        if entry is None:
            return
        answer = QMessageBox.question(
            self, self.t("Удалить дамп?", "Delete dump?"),
            self.t(f"Удалить запись библиотеки {entry.file}? Файл .bin также будет удалён.",
                   f"Delete library entry {entry.file}? The .bin file will also be removed."),
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.ctx.spd_library.delete(entry.id)
        self._refresh_library()

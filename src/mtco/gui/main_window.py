"""Main window: sidebar navigation, header, background scanning and page hosting."""

from __future__ import annotations

import json
import logging
import os
import time
from typing import Any

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import (
    QColor, QDesktopServices, QFont, QIcon, QKeySequence, QPainter, QPixmap, QShortcut,
)
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from mtco import APP_NAME, __version__
from mtco.core.i18n import set_language
from mtco.core.logging_config import get_logger
from mtco.drivers.pawnio import driver_status, is_admin
from mtco.gui.i18n import lt
from mtco.gui.icons import nav_icon
from mtco.gui.pages.base import BasePage
from mtco.gui.pages.catalog import CatalogPage
from mtco.gui.pages.dashboard import DashboardPage
from mtco.gui.pages.ic_database import IcDatabasePage
from mtco.gui.pages.memory_info import MemoryInfoPage
from mtco.gui.pages.motherboard_database import MotherboardDatabasePage
from mtco.gui.pages.optimizer import OptimizerPage
from mtco.gui.pages.profiles import ProfilesPage
from mtco.gui.pages.settings import SettingsPage
from mtco.gui.pages.spd_reader import SpdReaderPage
from mtco.gui.pages.stability import StabilityPage
from mtco.gui.pages.timing_calculator import TimingCalculatorPage
from mtco.gui.state import AppState
from mtco.gui.theme import apply_theme, risk_color, tokens
from mtco.gui.widgets import Badge
from mtco.gui.workers import TaskRunner
from mtco.live_memory_reader.generic import SmbiosMemoryAdapter
from mtco.spd_reader import SpdReadResult

log = get_logger(__name__)

PAGE_CLASSES: tuple[type[BasePage], ...] = (
    DashboardPage,
    MemoryInfoPage,
    SpdReaderPage,
    IcDatabasePage,
    TimingCalculatorPage,
    OptimizerPage,
    MotherboardDatabasePage,
    StabilityPage,
    ProfilesPage,
    CatalogPage,
    SettingsPage,
)

class MainWindow(QMainWindow):
    def __init__(self, context, *, auto_scan: bool = True) -> None:
        super().__init__()
        self.ctx = context
        self.state = AppState(context)
        self.runner = TaskRunner(self)
        self.pages: dict[str, BasePage] = {}
        self.page_order: list[str] = []
        self._current_key = "dashboard"
        self._scanning_task: int | None = None
        self._spd_task: int | None = None
        self._monitor_task: int | None = None
        self._monitor_last_ts = time.time()
        self._monitor_interval_s = 60
        self._temp_alert_active = False
        self._last_monitor_metrics: dict[str, Any] = {}
        self._force_quit = False
        self.tray: QSystemTrayIcon | None = None
        self._tray_menu = None
        self._monitor_timer = QTimer(self)
        self._monitor_timer.timeout.connect(self._monitor_tick)
        self.setWindowIcon(nav_icon(0, tokens(context.settings.theme())["accent"]))
        self.setWindowTitle(f"{APP_NAME} — {__version__}")
        self.resize(1480, 940)
        self.setMinimumSize(1180, 760)

        central = QWidget()
        central.setObjectName("Root")
        self.setCentralWidget(central)
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self._build_sidebar(root)
        self._build_main(root)
        self._build_pages()
        self._setup_shortcuts()
        self.state.scan_changed.connect(self._update_scan_ui)
        self.state.hardware_changed.connect(self._update_driver_badge)
        self.state.hardware_changed.connect(self._update_tray_tooltip)
        if auto_scan:
            QTimer.singleShot(300, self.refresh_all)
        self._update_scan_ui()
        self._update_driver_badge()
        self._apply_monitoring_preferences()
        self.apply_preferences(language_changed=False)

    # --------------------------------------------------------------- chrome
    def _build_sidebar(self, root: QHBoxLayout) -> None:
        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(238)
        layout = QVBoxLayout(sidebar)
        layout.setContentsMargins(10, 16, 10, 12)
        layout.setSpacing(12)
        brand_row = QHBoxLayout()
        brand_row.setContentsMargins(8, 0, 8, 0)
        mark = QLabel("MT")
        mark.setObjectName("BrandMark")
        mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        mark.setFixedSize(42, 42)
        brand_text = QVBoxLayout()
        brand_text.setSpacing(1)
        name = QLabel("MTCO")
        name.setObjectName("Brand")
        sub = QLabel("Memory Timing Calculator\n& Optimizer")
        sub.setObjectName("BrandSub")
        brand_text.addWidget(name)
        brand_text.addWidget(sub)
        brand_row.addWidget(mark)
        brand_row.addLayout(brand_text, 1)
        layout.addLayout(brand_row)
        self.nav = QListWidget()
        self.nav.setObjectName("Nav")
        self.nav.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.nav.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.nav.currentRowChanged.connect(self._nav_changed)
        from PySide6.QtCore import QSize
        self.nav.setIconSize(QSize(21, 21))
        layout.addWidget(self.nav, 1)
        self.safety_label = QLabel("")
        self.safety_label.setObjectName("Small")
        self.safety_label.setWordWrap(True)
        self.safety_label.setContentsMargins(10, 0, 10, 0)
        layout.addWidget(self.safety_label)
        version = QLabel(f"{__version__} · DDR3 · DDR4 · DDR5")
        version.setObjectName("Small")
        version.setContentsMargins(10, 0, 10, 4)
        layout.addWidget(version)
        root.addWidget(sidebar)

    def _build_main(self, root: QHBoxLayout) -> None:
        main = QWidget()
        main_layout = QVBoxLayout(main)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)
        header = QFrame()
        header.setObjectName("Header")
        hl = QHBoxLayout(header)
        hl.setContentsMargins(24, 14, 20, 14)
        hl.setSpacing(10)
        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        self.title_label = QLabel("")
        self.title_label.setObjectName("PageTitle")
        self.subtitle_label = QLabel("")
        self.subtitle_label.setObjectName("PageSubtitle")
        self.subtitle_label.setWordWrap(True)
        title_box.addWidget(self.title_label)
        title_box.addWidget(self.subtitle_label)
        hl.addLayout(title_box, 1)
        self.scan_badge = Badge(self.t("Готово", "Idle"), "muted")
        self.monitor_badge = Badge(self.t("Монитор —", "Monitor —"), "muted")
        self.monitor_badge.setToolTip(self.t(
            "Фоновый мониторинг выключен. Включите его в Настройках.",
            "Background monitoring is off. Enable it in Settings.",
        ))
        self.driver_badge = Badge("PawnIO", "muted")
        self.lang_btn = QPushButton("EN" if self.ctx.language == "ru" else "RU")
        self.lang_btn.setToolTip(self.t("Переключить язык интерфейса", "Switch interface language"))
        self.lang_btn.setFixedWidth(48)
        self.lang_btn.clicked.connect(self._toggle_language)
        self.theme_btn = QPushButton("☀" if self.ctx.settings.theme() == "dark" else "🌙")
        self.theme_btn.setToolTip(self.t("Переключить тему", "Toggle theme"))
        self.theme_btn.setFixedWidth(46)
        self.theme_btn.clicked.connect(self._toggle_theme)
        self.refresh_btn = QPushButton(self.t("↻ Обновить", "↻ Refresh"))
        self.refresh_btn.setToolTip(self.t("Обновить оборудование, Live-параметры и SPD (F5)", "Refresh hardware, Live data and SPD (F5)"))
        self.refresh_btn.setMinimumWidth(94)
        self.refresh_btn.clicked.connect(self.refresh_all)
        hl.addWidget(self.scan_badge)
        hl.addWidget(self.monitor_badge)
        hl.addWidget(self.driver_badge)
        hl.addWidget(self.refresh_btn)
        hl.addWidget(self.lang_btn)
        hl.addWidget(self.theme_btn)
        main_layout.addWidget(header)
        self.stack = QStackedWidget()
        main_layout.addWidget(self.stack, 1)
        footer = QFrame()
        footer.setObjectName("Footer")
        fl = QHBoxLayout(footer)
        fl.setContentsMargins(24, 5, 20, 5)
        self.footer_label = QLabel(self.t("MTCO не записывает SPD и не меняет BIOS. Настройки вводятся вручную.", "MTCO never writes SPD or modifies BIOS. Settings are entered manually."))
        self.footer_label.setObjectName("Small")
        fl.addWidget(self.footer_label, 1)
        fallback = self.ctx.config.data_dir_fallback
        data_label = QLabel(("⚠ " if fallback else "") + str(self.ctx.paths.root))
        data_label.setObjectName("Small")
        data_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        if fallback:
            data_label.setToolTip(
                "Резервная папка данных: папка по умолчанию недоступна для записи.\n"
                + "\n".join(self.ctx.config.data_dir_warnings)
            )
        fl.addWidget(data_label)
        self.data_path_label = data_label
        main_layout.addWidget(footer)
        root.addWidget(main, 1)

    def t(self, ru: str, en: str) -> str:
        return lt(ru, en)

    # ---------------------------------------------------------------- pages
    def _build_pages(self) -> None:
        current_key = self._current_key
        self.nav.blockSignals(True)
        self.nav.clear()
        while self.stack.count():
            widget = self.stack.widget(0)
            self.stack.removeWidget(widget)
            widget.deleteLater()
        self.pages = {}
        self.page_order = []
        for index, page_cls in enumerate(PAGE_CLASSES):
            page = page_cls(self.state, self.runner)
            self.stack.addWidget(page)
            self.pages[page.page_key] = page
            self.page_order.append(page.page_key)
        self._populate_nav()
        self.nav.blockSignals(False)
        self._select_page(current_key if current_key in self.pages else self.page_order[0], run_show=False)

    def _populate_nav(self) -> None:
        from PySide6.QtCore import QSize
        current_row = self.nav.currentRow()
        self.nav.blockSignals(True)
        self.nav.clear()
        accent = tokens(self.ctx.settings.theme())["accent"]
        for index, page_cls in enumerate(PAGE_CLASSES):
            title = self.t(page_cls.title_ru, page_cls.title_en)
            item = QListWidgetItem(nav_icon(index, accent), title)
            item.setSizeHint(QSize(200, 42))
            self.nav.addItem(item)
        if 0 <= current_row < self.nav.count():
            self.nav.setCurrentRow(current_row)
        self.nav.blockSignals(False)

    def _nav_changed(self, row: int) -> None:
        if 0 <= row < len(self.page_order):
            self._select_page(self.page_order[row])

    def _select_page(self, key: str, *, run_show: bool = True) -> None:
        if key not in self.pages:
            return
        self._current_key = key
        page = self.pages[key]
        self.stack.setCurrentWidget(page)
        row = self.page_order.index(key)
        if self.nav.currentRow() != row:
            self.nav.blockSignals(True)
            self.nav.setCurrentRow(row)
            self.nav.blockSignals(False)
        self.title_label.setText(self.t(page.title_ru, page.title_en))
        self.subtitle_label.setText(self.t(page.subtitle_ru, page.subtitle_en))
        if run_show:
            try:
                page.on_show()
            except Exception:
                log.exception("on_show failed for page %s", key)

    def navigate(self, key: str) -> None:
        self._select_page(key)

    def _setup_shortcuts(self) -> None:
        self._shortcuts: list[QShortcut] = []
        for sequence, callback in (
            (QKeySequence("F5"), self.refresh_all),
            (QKeySequence("Ctrl+F"), self._focus_search),
        ):
            shortcut = QShortcut(sequence, self)
            shortcut.activated.connect(callback)
            self._shortcuts.append(shortcut)
        for number in range(1, 10):
            shortcut = QShortcut(QKeySequence(f"Ctrl+{number}"), self)
            shortcut.activated.connect(lambda index=number - 1: self._navigate_index(index))
            self._shortcuts.append(shortcut)
        shortcut = QShortcut(QKeySequence("Ctrl+0"), self)
        shortcut.activated.connect(lambda: self._navigate_index(9))
        self._shortcuts.append(shortcut)

    def _navigate_index(self, index: int) -> None:
        if 0 <= index < len(self.page_order):
            self.navigate(self.page_order[index])

    def _focus_search(self) -> None:
        page = self.pages.get(self._current_key)
        if page is None:
            return
        names = ["search_edit", "library_search", "cpu_search", "kits_search", "qvl_search", "search"]
        tabs = getattr(page, "tabs", None)
        if tabs is not None:
            current = tabs.currentIndex()
            names = ["cpu_search", "kits_search", "qvl_search"][current:current + 1] or names
        for name in names:
            widget = getattr(page, name, None)
            if widget is not None and hasattr(widget, "setFocus") and widget.isVisible():
                widget.setFocus()
                if hasattr(widget, "selectAll"):
                    widget.selectAll()
                return

    def apply_preferences(self, language_changed: bool = False) -> None:
        app = QApplication.instance()
        if app is not None:
            apply_theme(
                app, self.ctx.settings.theme(),
                contrast=str(self.ctx.settings.get("contrast", "normal") or "normal"),
                font_scale=int(self.ctx.settings.get("font_scale", 100) or 100),
            )
        self.theme_btn.setText("☀" if self.ctx.settings.theme() == "dark" else "🌙")
        self.lang_btn.setText("EN" if self.ctx.language == "ru" else "RU")
        if language_changed:
            with _quiet_nav(self):
                self._build_pages()
        else:
            page = self.pages.get(self._current_key)
            if page is not None:
                self.title_label.setText(self.t(page.title_ru, page.title_en))
                self.subtitle_label.setText(self.t(page.subtitle_ru, page.subtitle_en))
            for widget in self.pages.values():
                widget.update()
            self._populate_nav()
        self.refresh_btn.setText(self.t("↻ Обновить", "↻ Refresh"))
        self.safety_label.setText(self.t("Только чтение и расчёт.\nBIOS и SPD не изменяются.", "Read-only hardware access and calculation.\nBIOS and SPD are never modified."))
        if not self.state.scanning and not self.state.scan_error:
            self.footer_label.setText(self.t(
                "MTCO не записывает SPD и не меняет BIOS. Настройки вводятся вручную.",
                "MTCO never writes SPD or modifies BIOS. Settings are entered manually.",
            ))
        self._update_scan_ui()
        self._update_driver_badge()
        self._apply_monitoring_preferences()

    def _toggle_language(self) -> None:
        new_lang = "en" if self.ctx.language == "ru" else "ru"
        self.ctx.settings.set("language", new_lang)
        set_language(new_lang)
        self.apply_preferences(language_changed=True)

    def _toggle_theme(self) -> None:
        new_theme = "light" if self.ctx.settings.theme() == "dark" else "dark"
        self.ctx.settings.set("theme", new_theme)
        self.apply_preferences(language_changed=False)

    # ------------------------------------------------------------ background
    def _set_scanning(self, scanning: bool, stage: str = "", error: str = "") -> None:
        self.state.scanning = scanning
        self.state.scan_stage = stage
        self.state.scan_error = error
        self.state.scan_changed.emit()

    def _update_scan_ui(self) -> None:
        if self.state.scanning:
            self.scan_badge.set(self.t("Сканирование…", "Scanning…"), "info")
            self.refresh_btn.setEnabled(False)
        elif self.state.scan_error:
            self.scan_badge.set(self.t("С замечаниями", "With notes"), "warn")
            self.refresh_btn.setEnabled(True)
        elif self.state.initial_scan_done:
            self.scan_badge.set(self.t("Данные актуальны", "Up to date"), "ok")
            self.refresh_btn.setEnabled(True)
        else:
            self.scan_badge.set(self.t("Ожидание", "Waiting"), "muted")
            self.refresh_btn.setEnabled(True)

    def _update_driver_badge(self) -> None:
        info = driver_status(str(self.ctx.settings.get("pawnio_dll", "") or ""), str(self.ctx.settings.get("pawnio_modules_dir", "") or ""))
        dll = bool(info.get("dll_found"))
        admin = bool(info.get("admin"))
        if dll and admin:
            self.driver_badge.set("PawnIO ✓ · admin", "ok")
        elif dll:
            self.driver_badge.set("PawnIO ✓ · user", "warn")
        else:
            self.driver_badge.set("PawnIO —", "muted")
        self.driver_badge.setToolTip(str(info.get("hint") or ""))

    def refresh_all(self) -> None:
        if self.state.scanning:
            return
        self._set_scanning(True, self.t("определение оборудования, Live-параметров и SPD…", "hardware, Live data and SPD…"))
        manual = bool(self.ctx.settings.get("manual_hardware"))
        prefer_manual = manual

        def job() -> tuple[Any, Any, SpdReadResult | None, str]:
            hardware = self.ctx.hardware.detect(prefer_manual=prefer_manual)
            live = self.ctx.live_reader.read(hardware)
            spd_result: SpdReadResult | None = None
            spd_error = ""
            if self._spd_readable(hardware):
                try:
                    spd_result = self.ctx.spd_reader.read_all()
                except Exception as exc:
                    spd_error = str(exc)
            else:
                spd_error = self.t(
                    "PawnIO не установлен, программа запущена без прав администратора или используется ручной ввод оборудования. "
                    "SPD не читался; доступны BIN-файлы и ручной ввод.",
                    "PawnIO is not installed, the program is not running as administrator, or manual hardware input is in use. "
                    "SPD was not read; BIN files and manual entry remain available.",
                )
            return hardware, live, spd_result, spd_error

        self._scanning_task = self.runner.submit(job, on_result=self._scan_finished, on_error=self._scan_failed)

    def _spd_readable(self, hardware: Any) -> bool:
        return bool(
            not hardware.manual_entry
            and str(hardware.cpu.vendor) in {"Intel", "AMD"}
            and driver_status(
                str(self.ctx.settings.get("pawnio_dll", "") or ""),
                str(self.ctx.settings.get("pawnio_modules_dir", "") or ""),
            ).get("dll_found")
            and is_admin()
        )

    def _apply_scan_data(self, hardware: Any, live: Any, spd_result: SpdReadResult | None, spd_error: str) -> None:
        self.state.hardware = hardware
        self.state.live = live
        if spd_result is not None:
            self._archive_spd_result(spd_result)
            self.state.replace_hardware_spd(spd_result.modules)
            self.state.spd_meta = {
                "adapter": spd_result.adapter, "controller": spd_result.controller,
                "controller_identity": spd_result.controller_identity, "driver_version": spd_result.driver_version,
                "write_protection": spd_result.write_protection, "duration_ms": spd_result.duration_ms,
                "errors": list(spd_result.errors), "probed": list(spd_result.probed), "admin": spd_result.admin,
            }
            errors = list(spd_result.errors)
            self.state.spd_error = "" if spd_result.modules else ("; ".join(errors[:2]) if errors else "")
        else:
            self.state.replace_hardware_spd([])
            self.state.spd_meta = {}
            self.state.spd_error = spd_error

    def _scan_finished(self, result: Any) -> None:
        hardware, live, spd_result, spd_error = result
        self._apply_scan_data(hardware, live, spd_result, spd_error)
        self.state.initial_scan_done = True
        self.state.scanning = False
        self.state.scan_stage = ""
        self.state.scan_error = ""
        self._scanning_task = None
        self.state.hardware_changed.emit()
        self.state.live_changed.emit()
        self.state.spd_changed.emit()
        self.state.scan_changed.emit()
        self._update_driver_badge()
        self.footer_label.setText(self.t("Данные обновлены. ", "Data refreshed. ") + self.t("MTCO не записывает SPD и не меняет BIOS. Настройки вводятся вручную.", "MTCO never writes SPD or modifies BIOS. Settings are entered manually."))

    def _scan_failed(self, error: str) -> None:
        self._scanning_task = None
        self._set_scanning(False, "", error)
        self.state.initial_scan_done = True
        QMessageBox.warning(self, self.t("Ошибка сканирования", "Scan error"), error)
        self.footer_label.setText(self.t("Сканирование завершилось с ошибкой: ", "Scan failed: ") + error)

    def read_spd_async(self) -> None:
        if self.state.scanning:
            return
        self._set_scanning(True, self.t("чтение SPD через PawnIO SMBus…", "reading SPD via PawnIO SMBus…"))

        def job() -> SpdReadResult:
            return self.ctx.spd_reader.read_all()

        self._spd_task = self.runner.submit(job, on_result=self._spd_finished, on_error=self._spd_failed)

    def _spd_finished(self, result: SpdReadResult) -> None:
        self._spd_task = None
        self._archive_spd_result(result)
        self.state.replace_hardware_spd(result.modules)
        self.state.spd_meta = {
            "adapter": result.adapter, "controller": result.controller,
            "controller_identity": result.controller_identity, "driver_version": result.driver_version,
            "write_protection": result.write_protection, "duration_ms": result.duration_ms,
            "errors": list(result.errors), "probed": list(result.probed), "admin": result.admin,
        }
        errors = list(result.errors)
        self.state.spd_error = "" if result.modules else ("; ".join(errors[:2]) if errors else self.t("SPD-устройства не найдены.", "No SPD devices found."))
        self.state.scanning = False
        self.state.scan_stage = ""
        self.state.scan_error = ""
        self.state.spd_changed.emit()
        self.state.scan_changed.emit()
        self.footer_label.setText(self.t("SPD прочитан. ", "SPD read complete. ") + (f"{len(result.modules)} {self.t('модулей', 'modules')} · {result.controller_identity}" if result.modules else (self.state.spd_error or "")))

    def _spd_failed(self, error: str) -> None:
        self._spd_task = None
        self.state.spd_error = error
        self.state.scanning = False
        self.state.scan_stage = ""
        self.state.spd_changed.emit()
        self.state.scan_changed.emit()
        self.footer_label.setText(self.t("SPD не прочитан: ", "SPD read failed: ") + error)

    def _archive_spd_result(self, result: SpdReadResult) -> None:
        """Persist raw SPD bytes locally; never writes back to EEPROM."""
        if not bool(self.ctx.settings.get("auto_save_spd", True)):
            return
        try:
            for module in result.modules:
                self.ctx.spd_library.save_module(module)
            for raw in getattr(result, "raw_dumps", []) or []:
                if raw.data:
                    self.ctx.spd_library.save_raw(
                        raw.data,
                        memory_type="Unknown",
                        smbus_address=raw.address,
                        slot=raw.slot,
                        source=result.adapter or "PawnIO SMBus",
                        decode_ok=False,
                        error=raw.error,
                        kind="raw_after_error",
                    )
        except Exception:
            log.exception("Could not archive SPD dumps to the local library")

    # ------------------------------------------------------- monitoring / tray
    def _apply_monitoring_preferences(self) -> None:
        enabled = bool(self.ctx.settings.get("monitor_enabled", False))
        try:
            interval = max(15, int(self.ctx.settings.get("monitor_interval_s", 60) or 60))
        except (TypeError, ValueError):
            interval = 60
        self._monitor_interval_s = interval
        self._monitor_timer.setInterval(interval * 1000)
        if enabled and not self._monitor_timer.isActive():
            self._monitor_timer.start()
        elif not enabled and self._monitor_timer.isActive():
            self._monitor_timer.stop()
        tray_requested = bool(self.ctx.settings.get("tray_enabled", False))
        if tray_requested and QSystemTrayIcon.isSystemTrayAvailable():
            self._ensure_tray()
            if self.tray is not None:
                self.tray.show()
                self._update_tray_tooltip()
        elif self.tray is not None:
            self.tray.hide()
        if not enabled:
            self.monitor_badge.set(self.t("Монитор —", "Monitor —"), "muted")
            self.monitor_badge.setToolTip(self.t(
                "Фоновый мониторинг выключен. Включите его в Настройках.",
                "Background monitoring is off. Enable it in Settings.",
            ))
        elif self._monitor_task is None:
            self.monitor_badge.set(self.t("Монитор: %s с", "Monitor: %s s") % interval, "info")
            self.monitor_badge.setToolTip(self.t(
                "Фоновое обновление оборудования, Live-таймингов и SPD каждые %s с. "
                "Журнал: logs/monitor.jsonl.",
                "Background refresh of hardware, Live timings and SPD every %s s. "
                "Log: logs/monitor.jsonl.",
            ) % interval)

    def _ensure_tray(self) -> None:
        if self.tray is not None:
            return
        from PySide6.QtGui import QAction
        from PySide6.QtWidgets import QMenu

        self.tray = QSystemTrayIcon(self.windowIcon(), self)
        menu = QMenu(self)
        show_action = QAction(self.t("Показать MTCO", "Show MTCO"), self)
        show_action.triggered.connect(lambda: self._restore_from_tray())
        refresh_action = QAction(self.t("Обновить сейчас", "Refresh now"), self)
        refresh_action.triggered.connect(lambda: self.refresh_all())
        quit_action = QAction(self.t("Выход", "Quit"), self)
        quit_action.triggered.connect(lambda: self._quit_from_tray())
        menu.addAction(show_action)
        menu.addAction(refresh_action)
        menu.addSeparator()
        menu.addAction(quit_action)
        self._tray_menu = menu
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._tray_activated)
        self.tray.setToolTip(f"{APP_NAME} — {__version__}")

    def _tray_activated(self, reason: Any) -> None:
        from PySide6.QtWidgets import QSystemTrayIcon as _Tray

        if reason in (_Tray.ActivationReason.Trigger, _Tray.ActivationReason.DoubleClick):
            self._restore_from_tray()

    def _restore_from_tray(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _quit_from_tray(self) -> None:
        self._force_quit = True
        self.close()
        if not self.isVisible() and QApplication.instance() is not None:
            QApplication.instance().quit()

    def _update_tray_tooltip(self) -> None:
        if self.tray is None:
            return
        parts = [f"MTCO {__version__}"]
        live = self.state.live
        if live is not None:
            if live.clock.effective_mts:
                parts.append(f"{live.clock.effective_mts} MT/s")
            if live.clock.memory_type and live.clock.memory_type != "Unknown":
                parts.append(str(live.clock.memory_type))
        metrics = self._last_monitor_metrics or {}
        if metrics.get("cpu_temp_c") is not None:
            parts.append(f"CPU {float(metrics['cpu_temp_c']):.0f} °C")
        if metrics.get("spd_temp_c") is not None:
            parts.append(f"SPD {float(metrics['spd_temp_c']):.0f} °C")
        if metrics.get("whea_errors") is not None:
            parts.append(f"WHEA {metrics['whea_errors']}")
        self.tray.setToolTip(" · ".join(parts))

    def _monitor_tick(self) -> None:
        if (
            not bool(self.ctx.settings.get("monitor_enabled", False))
            or self._monitor_task is not None
            or self.state.scanning
        ):
            return
        try:
            if self.ctx.stability.running_ids():
                return  # the stability monitor owns evidence sampling during a run
        except Exception:
            pass
        started_ts = time.time()
        self._monitor_task = self.runner.submit(
            lambda: self._monitor_job(started_ts),
            on_result=self._monitor_finished,
            on_error=self._monitor_failed,
        )

    def _monitor_job(self, started_ts: float) -> dict[str, Any]:
        hardware = self.ctx.hardware.detect(prefer_manual=bool(self.ctx.settings.get("manual_hardware")))
        live = self.ctx.live_reader.read(hardware)
        spd_result: SpdReadResult | None = None
        spd_error = ""
        if self._spd_readable(hardware):
            try:
                spd_result = self.ctx.spd_reader.read_all()
            except Exception as exc:
                spd_error = str(exc)
        else:
            spd_error = self.t(
                "PawnIO/права администратора недоступны или включён ручной ввод: SPD не читался.",
                "PawnIO/administrator rights are unavailable or manual input is active: SPD was not read.",
            )
        evidence = self.ctx.stability.evidence
        cpu_temp: float | None = None
        whea_count: int | None = None
        whea_events: list[dict[str, Any]] = []
        if evidence is not None:
            try:
                cpu_temp = evidence.read_cpu_temp() if hasattr(evidence, "read_cpu_temp") else None
            except Exception as exc:
                log.debug("Monitor CPU temperature failed: %s", exc)
            try:
                whea_count, whea_events = evidence.whea_errors_since(started_ts)
            except Exception as exc:
                log.debug("Monitor WHEA query failed: %s", exc)
                whea_count, whea_events = None, []
        spd_temps = [
            float(module.temperature_c) for module in (spd_result.modules if spd_result else [])
            if getattr(module, "temperature_c", None) is not None
        ]
        return {
            "hardware": hardware, "live": live, "spd_result": spd_result, "spd_error": spd_error,
            "cpu_temp_c": cpu_temp, "spd_temp_c": max(spd_temps) if spd_temps else None,
            "whea_errors": whea_count, "whea_events": list(whea_events or []),
            "started_ts": started_ts,
        }

    def _monitor_finished(self, result: dict[str, Any]) -> None:
        self._monitor_task = None
        self._monitor_last_ts = float(result.get("started_ts") or time.time())
        self._apply_scan_data(
            result["hardware"], result["live"], result.get("spd_result"), str(result.get("spd_error") or ""),
        )
        self.state.initial_scan_done = True
        self.state.scanning = False
        self.state.scan_stage = ""
        self.state.scan_error = ""
        self._last_monitor_metrics = {
            "cpu_temp_c": result.get("cpu_temp_c"),
            "spd_temp_c": result.get("spd_temp_c"),
            "whea_errors": result.get("whea_errors"),
        }
        self._publish_monitor_snapshot(result)
        self.state.hardware_changed.emit()
        self.state.live_changed.emit()
        self.state.spd_changed.emit()
        self.state.scan_changed.emit()
        self._update_driver_badge()
        self._update_tray_tooltip()
        self.footer_label.setText(
            self.t("Фоновый мониторинг: данные обновлены. ", "Background monitoring: data refreshed. ")
            + self.t("MTCO не записывает SPD и не меняет BIOS.", "MTCO never writes SPD or modifies BIOS.")
        )

    def _publish_monitor_snapshot(self, result: dict[str, Any]) -> None:
        """Update badge, tray notification and JSONL log from a monitor result."""
        live = result["live"]
        hardware = result["hardware"]
        cpu_temp = result.get("cpu_temp_c")
        spd_temp = result.get("spd_temp_c")
        whea_count = result.get("whea_errors")
        try:
            cpu_warn = float(self.ctx.settings.get("monitor_cpu_temp_warn_c", 85.0))
        except (TypeError, ValueError):
            cpu_warn = 85.0
        try:
            spd_warn = float(self.ctx.settings.get("monitor_spd_temp_warn_c", 70.0))
        except (TypeError, ValueError):
            spd_warn = 70.0
        high_cpu = cpu_temp is not None and float(cpu_temp) >= cpu_warn
        high_spd = spd_temp is not None and float(spd_temp) >= spd_warn
        whea_bad = whea_count is not None and int(whea_count) > 0
        tone = "warn" if (high_cpu or high_spd or whea_bad) else "ok"
        if bool(self.ctx.settings.get("monitor_enabled", False)):
            self.monitor_badge.set(self.t("Монитор ✓", "Monitor ✓"), tone)
        tooltip_parts = [self.t("Последнее фоновое обновление", "Last background refresh")]
        if live.clock.effective_mts:
            tooltip_parts.append(f"{live.clock.effective_mts} MT/s")
        if live.clock.memory_type and live.clock.memory_type != "Unknown":
            tooltip_parts.append(str(live.clock.memory_type))
        tooltip_parts.append(
            ("CPU " + (f"{float(cpu_temp):.1f} °C" if cpu_temp is not None else "—"))
            + " · SPD " + (f"{float(spd_temp):.1f} °C" if spd_temp is not None else "—")
        )
        tooltip_parts.append("WHEA " + ("—" if whea_count is None else str(whea_count)))
        self.monitor_badge.setToolTip(" · ".join(tooltip_parts))

        alerts: list[str] = []
        if whea_bad:
            alerts.append(self.t(
                f"WHEA-Logger: зафиксировано новых событий — {whea_count}. Проверьте журнал System и стабильность профиля.",
                f"WHEA-Logger: {whea_count} new event(s). Check the System log and profile stability.",
            ))
        if high_cpu or high_spd:
            if not self._temp_alert_active:
                values = []
                if high_cpu:
                    values.append(f"CPU {float(cpu_temp):.1f} °C (порог {cpu_warn:g} °C)")
                if high_spd:
                    values.append(f"SPD {float(spd_temp):.1f} °C (порог {spd_warn:g} °C)")
                alerts.append(self.t("Температура выше порога: ", "Temperature above threshold: ") + "; ".join(values))
        self._temp_alert_active = bool(high_cpu or high_spd)
        if alerts and self.tray is not None and self.tray.isVisible():
            self.tray.showMessage(
                "MTCO", "\n".join(alerts), QSystemTrayIcon.MessageIcon.Warning, 9000,
            )
        spd_result = result.get("spd_result")
        entry = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "effective_mts": live.clock.effective_mts,
            "memory_type": live.clock.memory_type,
            "adapter": live.adapter,
            "cpu_temp_c": cpu_temp,
            "spd_temp_c": spd_temp,
            "whea_errors": whea_count,
            "whea_events": list(result.get("whea_events") or []),
            "spd_modules": len(spd_result.modules) if spd_result else 0,
            "spd_error": result.get("spd_error") or "",
            "hardware_cpu": hardware.cpu.name if hardware is not None else "",
        }
        self._append_monitor_log(entry)

    def _append_monitor_log(self, entry: dict[str, Any]) -> None:
        path = self.ctx.paths.logs.parent / "monitor.jsonl"
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            if path.exists() and path.stat().st_size > 2_000_000:
                backup = path.with_suffix(".jsonl.1")
                try:
                    os.replace(path, backup)
                except OSError:
                    pass
            with path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except OSError as exc:
            log.debug("Could not write monitor.jsonl: %s", exc)

    def _monitor_failed(self, error: str) -> None:
        self._monitor_task = None
        if bool(self.ctx.settings.get("monitor_enabled", False)):
            self.monitor_badge.set(self.t("Монитор: ошибка", "Monitor: error"), "warn")
            self.monitor_badge.setToolTip(error)
        self.footer_label.setText(self.t("Фоновый мониторинг: ошибка — ", "Background monitoring failed: ") + error)

    # ---------------------------------------------------------------- closing
    def closeEvent(self, event) -> None:  # noqa: N802
        if (
            not self._force_quit
            and bool(self.ctx.settings.get("tray_enabled", False))
            and self.tray is not None
            and self.tray.isVisible()
        ):
            event.ignore()
            self.hide()
            return
        running = self.ctx.stability.running_ids()
        if running:
            answer = QMessageBox.question(
                self, self.t("Тесты ещё выполняются", "Tests still running"),
                self.t(
                    "Один или несколько инструментов стабильности ещё работают. Закрыть MTCO? Процессы инструментов продолжат работу, а их статусы останутся «выполняется» до повторного открытия и обработки лога.",
                    "One or more stability tools are still running. Close MTCO? The tool processes will continue and their statuses will remain 'running' until you reopen MTCO and process the log.",
                ),
            )
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
        try:
            self.ctx.close()
        except Exception:
            log.exception("Error while closing database")
        self._monitor_timer.stop()
        if self.tray is not None:
            self.tray.hide()
        event.accept()


class _quiet_nav:
    """Context manager placeholder for future use when rebuilding navigation."""

    def __init__(self, window: MainWindow) -> None:
        self.window = window

    def __enter__(self) -> "_quiet_nav":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        return None

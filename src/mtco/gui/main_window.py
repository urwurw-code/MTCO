"""Main window: sidebar navigation, header, background scanning and page hosting."""

from __future__ import annotations

import logging
from typing import Any

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QFont, QIcon, QPainter, QPixmap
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
        self.state.scan_changed.connect(self._update_scan_ui)
        self.state.hardware_changed.connect(self._update_driver_badge)
        if auto_scan:
            QTimer.singleShot(300, self.refresh_all)
        self._update_scan_ui()
        self._update_driver_badge()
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
        self.refresh_btn.setToolTip(self.t("Обновить оборудование, Live-параметры и SPD", "Refresh hardware, Live data and SPD"))
        self.refresh_btn.setMinimumWidth(94)
        self.refresh_btn.clicked.connect(self.refresh_all)
        hl.addWidget(self.scan_badge)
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

    def apply_preferences(self, language_changed: bool = False) -> None:
        app = QApplication.instance()
        if app is not None:
            apply_theme(app, self.ctx.settings.theme())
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
            can_spd = (
                not hardware.manual_entry
                and str(hardware.cpu.vendor) in {"Intel", "AMD"}
                and driver_status(str(self.ctx.settings.get("pawnio_dll", "") or ""), str(self.ctx.settings.get("pawnio_modules_dir", "") or "")).get("dll_found")
                and is_admin()
            )
            if can_spd:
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

    def _scan_finished(self, result: Any) -> None:
        hardware, live, spd_result, spd_error = result
        self.state.hardware = hardware
        self.state.live = live
        if spd_result is not None:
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

    # ---------------------------------------------------------------- closing
    def closeEvent(self, event) -> None:  # noqa: N802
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
        event.accept()


class _quiet_nav:
    """Context manager placeholder for future use when rebuilding navigation."""

    def __init__(self, window: MainWindow) -> None:
        self.window = window

    def __enter__(self) -> "_quiet_nav":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        return None

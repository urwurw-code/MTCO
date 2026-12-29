"""Settings page: language, theme, PawnIO paths, data locations and about."""

from __future__ import annotations

import platform
import sys

from PySide6 import __version__ as pyside_version
from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from mtco import APP_NAME, __version__
from mtco.core.i18n import set_language
from mtco.drivers.pawnio import driver_status
from mtco.gui.pages.base import BasePage
from mtco.gui.state import AppState
from mtco.gui.widgets import Banner, Card
from mtco.gui.workers import TaskRunner


class SettingsPage(BasePage):
    page_key = "settings"
    title_ru = "Настройки"
    title_en = "Settings"
    subtitle_ru = "Язык, тема, пути к PawnIO, расположение данных и сведения о программе"
    subtitle_en = "Language, theme, PawnIO paths, data locations and application information"

    def __init__(self, state: AppState, runner: TaskRunner, parent: QWidget | None = None) -> None:
        super().__init__(state, runner, parent)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)

        self.banner = Banner("", "ok")
        if self.ctx.config.data_dir_fallback:
            self.banner.show_message(self._fallback_warning(), "warn")
        layout.addWidget(self.banner)
        general = Card(self.t("Интерфейс", "Interface"))
        form = QFormLayout()
        self.language_combo = QComboBox()
        self.language_combo.addItem("Русский", "ru")
        self.language_combo.addItem("English", "en")
        idx = self.language_combo.findData(self.ctx.settings.language())
        if idx >= 0:
            self.language_combo.setCurrentIndex(idx)
        self.theme = QComboBox()
        self.theme.addItem(self.t("Тёмная", "Dark"), "dark")
        self.theme.addItem(self.t("Светлая", "Light"), "light")
        idx = self.theme.findData(self.ctx.settings.theme())
        if idx >= 0:
            self.theme.setCurrentIndex(idx)
        form.addRow(self.t("Язык интерфейса", "Interface language"), self.language_combo)
        form.addRow(self.t("Тема", "Theme"), self.theme)
        general.body.addLayout(form)
        general.body.addWidget(self._small(self.t(
            "Переключение языка перестраивает вкладки; сохранённые профили, оборудование и результаты тестов не теряются. "
            "Несохранённые ручные правки в калькуляторе при смене языка будут потеряны.",
            "Switching the language rebuilds the tabs; saved profiles, hardware data and test results are preserved. "
            "Unsaved manual calculator edits are lost when the language changes.",
        )))
        layout.addWidget(general)

        pawn = Card("PawnIO (необязательный драйвер аппаратного доступа)")
        pform = QFormLayout()
        self.dll_edit = QLineEdit(str(self.ctx.settings.get("pawnio_dll", "") or ""))
        self.dll_edit.setPlaceholderText(r"C:\Program Files\PawnIO\PawnIOLib.dll")
        self.modules_edit = QLineEdit(str(self.ctx.settings.get("pawnio_modules_dir", "") or ""))
        self.modules_edit.setPlaceholderText(self.t("Папка с подписанными .bin модулями PawnIO.Modules", "Folder with signed PawnIO.Modules .bin files"))
        dll_row = QWidget()
        dll_layout = QHBoxLayout(dll_row)
        dll_layout.setContentsMargins(0, 0, 0, 0)
        dll_layout.addWidget(self.dll_edit, 1)
        dll_browse = QPushButton(self.t("Обзор…", "Browse…"))
        dll_browse.clicked.connect(self._browse_dll)
        dll_layout.addWidget(dll_browse)
        mod_row = QWidget()
        mod_layout = QHBoxLayout(mod_row)
        mod_layout.setContentsMargins(0, 0, 0, 0)
        mod_layout.addWidget(self.modules_edit, 1)
        mod_browse = QPushButton(self.t("Обзор…", "Browse…"))
        mod_browse.clicked.connect(self._browse_modules)
        mod_layout.addWidget(mod_browse)
        pform.addRow("PawnIOLib.dll", dll_row)
        pform.addRow(self.t("Папка модулей", "Modules folder"), mod_row)
        pawn.body.addLayout(pform)
        pawn.body.addWidget(self._small(self.t(
            "PawnIO — подписанный драйвер с открытыми модулями (namazso/PawnIO.Modules 0.2.12, LGPL-2.1). "
            "MTCO не устанавливает драйвер сам и никогда не загружает модули, умеющие писать в BIOS/SPD. "
            "Для аппаратного чтения SPD/Live нужны права администратора; без них доступны импорт BIN, ручной ввод и расчёты. "
            "WinRing0 в проекте не используется.",
            "PawnIO is a signed driver with open modules (namazso/PawnIO.Modules 0.2.12, LGPL-2.1). "
            "MTCO does not install the driver itself and never loads modules that can write BIOS/SPD. "
            "Hardware SPD/Live reads require administrator rights; without them BIN import, manual entry and calculations remain available. "
            "WinRing0 is not used by this project.",
        )))
        pawn_buttons = QHBoxLayout()
        self.status_btn = QPushButton(self.t("Проверить доступность", "Check availability"))
        self.status_btn.clicked.connect(self._check_status)
        self.install_btn = QPushButton(self.t("Как установить PawnIO", "How to install PawnIO"))
        self.install_btn.clicked.connect(self._install_help)
        self.site_btn = QPushButton(self.t("Открыть pawnio.eu", "Open pawnio.eu"))
        self.site_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl("https://pawnio.eu/")))
        pawn_buttons.addWidget(self.status_btn)
        pawn_buttons.addWidget(self.install_btn)
        pawn_buttons.addWidget(self.site_btn)
        pawn_buttons.addStretch(1)
        pawn.body.addLayout(pawn_buttons)
        self.driver_label = QLabel("")
        self.driver_label.setObjectName("Small")
        self.driver_label.setWordWrap(True)
        self.driver_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        pawn.body.addWidget(self.driver_label)
        layout.addWidget(pawn)

        save_row = QHBoxLayout()
        self.save_btn = QPushButton(self.t("Сохранить настройки", "Save settings"))
        self.save_btn.setProperty("variant", "primary")
        self.save_btn.clicked.connect(self._save)
        save_row.addWidget(self.save_btn)
        save_row.addStretch(1)
        layout.addLayout(save_row)

        locations = Card(self.t("Данные и журналы", "Data and logs"))
        for label, path in (
            (self.t("Папка данных (SQLite, логи, экспорт SPD)", "Data folder (SQLite, logs, SPD exports)"), str(self.ctx.paths.root)),
            (self.t("База данных", "Database"), str(self.ctx.paths.db_path)),
            (self.t("Журнал приложения", "Application log"), str(self.ctx.paths.logs)),
        ):
            row = QHBoxLayout()
            caption = QLabel(f"<b>{label}:</b> ")
            value = QLabel(path)
            value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            value.setWordWrap(True)
            row.addWidget(caption)
            row.addWidget(value, 1)
            locations.body.addLayout(row)
        loc_buttons = QHBoxLayout()
        open_data = QPushButton(self.t("Открыть папку данных", "Open data folder"))
        open_data.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.ctx.paths.root))))
        open_log = QPushButton(self.t("Открыть последний лог", "Open current log"))
        open_log.clicked.connect(self._open_log)
        loc_buttons.addWidget(open_data)
        loc_buttons.addWidget(open_log)
        loc_buttons.addStretch(1)
        locations.body.addLayout(loc_buttons)
        layout.addWidget(locations)

        about = Card(self.t("О программе", "About"))
        about_text = (
            f"<b>{APP_NAME}</b> · {self.t('версия', 'version')} {__version__}<br>"
            f"Python {platform.python_version()} · PySide6 {pyside_version} · {platform.system()} {platform.release()}<br><br>"
            + self.t(
                "Программа только читает оборудование/SPD и рассчитывает рекомендации. Она не записывает SPD EEPROM, не изменяет BIOS и не применяет настройки памяти автоматически. "
                "Расчётные задержка/ПСП и оценка прироста — не результаты тестирования. Перед вводом настроек в BIOS сохраните резервную копию данных и исходный профиль.",
                "The program only reads hardware/SPD and calculates recommendations. It does not write SPD EEPROM, modify BIOS or apply memory settings automatically. "
                "Estimated latency/bandwidth and gain figures are not test results. Back up data and the original profile before entering settings in BIOS.",
            )
            + "<br><br>"
            + self.t("Сторонние компоненты: PySide6 (LGPL-3.0), psutil (BSD-3-Clause), reportlab (BSD), подписанные модули PawnIO.Modules (LGPL-2.1). ", "Third-party components: PySide6 (LGPL-3.0), psutil (BSD-3-Clause), reportlab (BSD), signed PawnIO.Modules blobs (LGPL-2.1). ")
            + ("<a href='https://github.com/namazso/PawnIO.Modules'>PawnIO.Modules</a>")
        )
        about_label = QLabel(about_text)
        about_label.setTextFormat(Qt.TextFormat.RichText)
        about_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        about_label.setOpenExternalLinks(True)
        about_label.setWordWrap(True)
        about.body.addWidget(about_label)
        layout.addWidget(about)
        layout.addStretch(1)
        scroll.setWidget(content)
        self.root.addWidget(scroll, 1)
        self._check_status()

    def _fallback_warning(self) -> str:
        root = self.ctx.paths.root
        details = "; ".join(self.ctx.config.data_dir_warnings)
        if self.ctx.language == "en":
            return (
                f"The default data folder is not writable, so MTCO uses a fallback folder: {root}. "
                f"Attempt details: {details}. To choose a specific folder, launch MTCO with --data-dir or set MTCO_DATA_DIR."
            )
        return (
            f"Папка данных по умолчанию недоступна для записи, поэтому MTCO использует резервную папку: {root}. "
            f"Подробности попыток: {details}. Чтобы выбрать папку явно, запустите MTCO с --data-dir или задайте MTCO_DATA_DIR."
        )

    @staticmethod
    def _small(text: str) -> QLabel:
        label = QLabel(text)
        label.setObjectName("Small")
        label.setWordWrap(True)
        return label

    def _browse_dll(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, self.t("Выберите PawnIOLib.dll", "Select PawnIOLib.dll"), "", "DLL (*.dll);;All files (*.*)")
        if path:
            self.dll_edit.setText(path)

    def _browse_modules(self) -> None:
        path = QFileDialog.getExistingDirectory(self, self.t("Выберите папку модулей PawnIO", "Select PawnIO modules folder"))
        if path:
            self.modules_edit.setText(path)

    def _check_status(self) -> None:
        info = driver_status(self.dll_edit.text().strip(), self.modules_edit.text().strip())
        modules = info.get("modules") or {}
        present = [name.replace(".bin", "") for name, ok in modules.items() if ok]
        missing = [name.replace(".bin", "") for name, ok in modules.items() if not ok]
        lines = [
            f"{self.t('Платформа', 'Platform')}: {info.get('platform')} · {self.t('администратор', 'administrator')}: {self.t('да', 'yes') if info.get('admin') else self.t('нет', 'no')}",
            f"PawnIOLib.dll: {info.get('dll') or self.t('не найден', 'not found')}",
            f"{self.t('Модули найдены', 'Modules found')}: {', '.join(present) or '—'}" + (f" · {self.t('нет', 'missing')}: {', '.join(missing)}" if missing else ""),
            info.get("hint", ""),
        ]
        self.driver_label.setText("\n".join(line for line in lines if line))

    def _install_help(self) -> None:
        text = self.t(
            "1. Скачайте и установите официальный подписанный PawnIO 2.2.0 с https://pawnio.eu/ (или GitHub namazso/PawnIO.Setup).\n"
            "2. Скачайте официальный release namazso/PawnIO.Modules (в этой сборке проверена версия 0.2.12).\n"
            "3. Укажите здесь папку с .bin-модулями (SmbusI801.bin, SmbusPIIX4.bin, IntelMCHBAR.bin и др.) или оставьте встроенные модули.\n"
            "4. Перезапустите MTCO от имени администратора.\n\n"
            "Без PawnIO программа полностью работает с BIN-файлами SPD, ручным вводом оборудования, калькулятором, оптимизатором, профилями и отчётами.",
            "1. Download and install the official signed PawnIO 2.2.0 from https://pawnio.eu/ (or GitHub namazso/PawnIO.Setup).\n"
            "2. Download the official namazso/PawnIO.Modules release (version 0.2.12 is tested by this build).\n"
            "3. Point this page at the folder with .bin modules (SmbusI801.bin, SmbusPIIX4.bin, IntelMCHBAR.bin, etc.) or keep the bundled modules.\n"
            "4. Restart MTCO as administrator.\n\n"
            "Without PawnIO, the app still works fully with SPD BIN files, manual hardware entry, the calculator, optimizer, profiles and reports.",
        )
        QMessageBox.information(self, self.t("Установка PawnIO", "PawnIO installation"), text)

    def _save(self) -> None:
        old_language = self.ctx.language
        new_language = self.language_combo.currentData()
        new_theme = self.theme.currentData()
        self.ctx.settings.set("language", new_language)
        self.ctx.settings.set("theme", new_theme)
        self.ctx.settings.set("pawnio_dll", self.dll_edit.text().strip())
        self.ctx.settings.set("pawnio_modules_dir", self.modules_edit.text().strip())
        set_language(new_language)
        self.ctx.refresh_driver_settings()
        language_changed = old_language != new_language
        if not language_changed:
            self._check_status()
            if self.ctx.config.data_dir_fallback:
                self.banner.show_message(self._fallback_warning(), "warn")
            else:
                self.banner.show_message(self.t("Настройки сохранены.", "Settings saved."), "ok")
        self.window().apply_preferences(language_changed=language_changed)

    def _open_log(self) -> None:
        path = self.ctx.paths.logs
        if not path.exists():
            self.info(self.t("Лог не найден", "Log not found"), str(path))
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

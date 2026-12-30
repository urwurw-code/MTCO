"""Settings page: language, theme, PawnIO paths, data locations and about."""

from __future__ import annotations

import platform
import sys
from datetime import datetime

from PySide6 import __version__ as pyside_version
from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QComboBox,
    QCheckBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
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
from mtco.maintenance import (
    backup_database,
    build_diagnostic_bundle,
    request_restore,
    validate_backup,
)
from mtco.update_checker import check_for_updates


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
        self.contrast = QComboBox()
        self.contrast.addItem(self.t("Обычный", "Normal"), "normal")
        self.contrast.addItem(self.t("Высокий", "High"), "high")
        idx = self.contrast.findData(str(self.ctx.settings.get("contrast", "normal") or "normal"))
        if idx >= 0:
            self.contrast.setCurrentIndex(idx)
        self.font_scale = QSpinBox()
        self.font_scale.setRange(85, 150)
        self.font_scale.setSingleStep(5)
        self.font_scale.setSuffix(" %")
        self.font_scale.setValue(int(self.ctx.settings.get("font_scale", 100) or 100))
        form.addRow(self.t("Язык интерфейса", "Interface language"), self.language_combo)
        form.addRow(self.t("Тема", "Theme"), self.theme)
        form.addRow(self.t("Контраст", "Contrast"), self.contrast)
        form.addRow(self.t("Масштаб шрифта", "Font scale"), self.font_scale)
        general.body.addLayout(form)
        general.body.addWidget(self._small(self.t(
            "Переключение языка перестраивает вкладки; сохранённые профили, оборудование и результаты тестов не теряются. "
            "Несохранённые ручные правки в калькуляторе при смене языка будут потеряны.",
            "Switching the language rebuilds the tabs; saved profiles, hardware data and test results are preserved. "
            "Unsaved manual calculator edits are lost when the language changes.",
        )))
        general.body.addWidget(self._small(self.t(
            "Горячие клавиши: F5 — обновить данные, Ctrl+F — перейти к поиску текущей страницы, Ctrl+1…9 и Ctrl+0 — переключение разделов. "
            "Высокий контраст и масштаб шрифта применяются сразу после сохранения настроек.",
            "Shortcuts: F5 refreshes data, Ctrl+F focuses the current page's search, Ctrl+1…9 and Ctrl+0 switch sections. "
            "High contrast and font scale apply immediately after saving settings.",
        )))
        layout.addWidget(general)

        monitor = Card(self.t("Мониторинг и системный трей", "Monitoring and system tray"))
        mform = QFormLayout()
        self.monitor_check = QCheckBox(self.t(
            "Периодически обновлять оборудование, Live-тайминги и SPD в фоне",
            "Periodically refresh hardware, Live timings and SPD in the background",
        ))
        self.monitor_check.setChecked(bool(self.ctx.settings.get("monitor_enabled", False)))
        self.monitor_check.setToolTip(self.t(
            "Интервал задаётся ниже. Чтение идёт в фоновом потоке; без PawnIO/прав администратора используются SMBIOS и доступные BIN-данные. "
            "Во время запущенного теста стабильности автоматический опрос приостанавливается.",
            "The interval is set below. Reading runs in a worker thread; without PawnIO/administrator rights SMBIOS and available BIN data are used. "
            "Automatic polling pauses while a stability test is running.",
        ))
        self.monitor_interval_spin = QSpinBox()
        self.monitor_interval_spin.setRange(15, 3600)
        self.monitor_interval_spin.setSingleStep(15)
        self.monitor_interval_spin.setSuffix(self.t(" с", " s"))
        self.monitor_interval_spin.setValue(int(self.ctx.settings.get("monitor_interval_s", 60) or 60))
        self.tray_check = QCheckBox(self.t(
            "Показывать значок в системном трее и уведомления",
            "Show a system tray icon and notifications",
        ))
        self.tray_check.setChecked(bool(self.ctx.settings.get("tray_enabled", False)))
        self.tray_check.setToolTip(self.t(
            "Если трей включён, закрытие окна сворачивает MTCO в трей; полностью выйти можно через меню трея «Выход». "
            "Уведомления появляются при событиях WHEA и превышении порогов температуры.",
            "When the tray is enabled, closing the window minimizes MTCO to the tray; use the tray menu “Quit” to exit completely. "
            "Notifications appear on WHEA events and when temperature thresholds are exceeded.",
        ))
        self.cpu_warn_spin = QSpinBox()
        self.cpu_warn_spin.setRange(40, 115)
        self.cpu_warn_spin.setSuffix(" °C")
        self.cpu_warn_spin.setValue(int(round(float(self.ctx.settings.get("monitor_cpu_temp_warn_c", 85.0)))))
        self.spd_warn_spin = QSpinBox()
        self.spd_warn_spin.setRange(30, 110)
        self.spd_warn_spin.setSuffix(" °C")
        self.spd_warn_spin.setValue(int(round(float(self.ctx.settings.get("monitor_spd_temp_warn_c", 70.0)))))
        self.auto_save_spd_check = QCheckBox(self.t(
            "Автоматически сохранять прочитанные SPD в локальную библиотеку",
            "Automatically save read SPD dumps to the local library",
        ))
        self.auto_save_spd_check.setChecked(bool(self.ctx.settings.get("auto_save_spd", True)))
        self.auto_save_spd_check.setToolTip(self.t(
            "Сырые байты SPD сохраняются только локально с SHA-256; в SPD EEPROM ничего не записывается. "
            "Сырой дамп с ошибкой CRC также сохраняется для диагностики.",
            "Raw SPD bytes are stored locally with SHA-256; nothing is written to SPD EEPROM. "
            "Raw dumps with a CRC error are also preserved for diagnostics.",
        ))
        mform.addRow(self.monitor_check)
        mform.addRow(self.t("Интервал мониторинга", "Monitoring interval"), self.monitor_interval_spin)
        mform.addRow(self.t("Предупреждение по CPU/ACPI, °C", "CPU/ACPI warning, °C"), self.cpu_warn_spin)
        mform.addRow(self.t("Предупреждение по SPD, °C", "SPD warning, °C"), self.spd_warn_spin)
        mform.addRow(self.tray_check)
        mform.addRow(self.auto_save_spd_check)
        monitor.body.addLayout(mform)
        monitor.body.addWidget(self._small(self.t(
            "Мониторинг — удобная телеметрия, а не замена стресс-тесту. WHEA-события читаются из журнала System (Microsoft-Windows-WHEA-Logger), "
            "температура CPU — из доступных ACPI thermal zones (датчик может отсутствовать), температура SPD — из SPD5 hub. "
            "Журнал мониторинга: logs/monitor.jsonl.",
            "Monitoring is convenience telemetry, not a replacement for a stress test. WHEA events are read from the System log (Microsoft-Windows-WHEA-Logger), "
            "CPU temperature from available ACPI thermal zones (the sensor may be absent), and SPD temperature from the SPD5 hub. "
            "Monitoring log: logs/monitor.jsonl.",
        )))
        layout.addWidget(monitor)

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
        self.amd_live_check = QCheckBox(self.t(
            "AMD UMC: экспериментальное чтение live-таймингов (не проверено на реальном AM4/AM5)",
            "AMD UMC: experimental live timing read (not validated on real AM4/AM5)",
        ))
        self.amd_live_check.setChecked(bool(self.ctx.settings.get("amd_live_experimental", False)))
        self.amd_live_check.setToolTip(self.t(
            "По умолчанию выключено. Разрешено только для настольных AM4/AM5 (family 0x17/0x19/0x1A, DDR4/DDR5), "
            "не для APU/мобильных/Threadripper/EPYC. Чтение идёт только через подписанный PawnIO AMDFamily17.bin "
            "(ioctl_read_smn, allowlist UMC, мьютекс PCI). Значения помечаются как unverified с низкой достоверностью; "
            "не используйте их как единственное основание для изменения BIOS.",
            "Off by default. Only desktop AM4/AM5 (family 0x17/0x19/0x1A, DDR4/DDR5), not APU/mobile/Threadripper/EPYC. "
            "Reads go only through the signed PawnIO AMDFamily17.bin (ioctl_read_smn, UMC allowlist, PCI mutex). "
            "Values are marked unverified with low confidence; do not use them as the sole basis for BIOS changes.",
        ))
        pawn.body.addWidget(self.amd_live_check)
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

        maintenance = Card(self.t("Обслуживание данных", "Data maintenance"))
        maintenance.body.addWidget(self._small(self.t(
            "Резервная копия создаётся через SQLite backup API и проверяется PRAGMA integrity_check. "
            "Восстановление применяется при следующем запуске: текущая база сохраняется в backups/before_restore_*.db, "
            "затем подменяется проверенной копией. Это защищает от восстановления повреждённого файла.",
            "Backups use the SQLite backup API and are verified with PRAGMA integrity_check. "
            "A restore is applied on the next start: the current database is saved to backups/before_restore_*.db, "
            "then replaced by the validated copy. This avoids restoring a damaged file.",
        )))
        maintenance_buttons = QHBoxLayout()
        self.backup_btn = QPushButton(self.t("Создать резервную копию БД…", "Back up database…"))
        self.backup_btn.clicked.connect(self._backup_database)
        self.restore_btn = QPushButton(self.t("Восстановить из копии…", "Restore from backup…"))
        self.restore_btn.clicked.connect(self._restore_database)
        self.diagnostics_btn = QPushButton(self.t("Диагностический ZIP…", "Diagnostic bundle…"))
        self.diagnostics_btn.setToolTip(self.t(
            "Собирает версию, журналы, целостность БД и модулей PawnIO. Серийные номера, имена пользователя Windows "
            "и токены редактируются. Сырые SPD-дампы и файл БД в архив не включаются.",
            "Collects version, logs, database and PawnIO module integrity. Serial numbers, Windows user names and tokens are redacted. "
            "Raw SPD dumps and the database file are not included.",
        ))
        self.diagnostics_btn.clicked.connect(self._create_diagnostics)
        self.backups_dir_btn = QPushButton(self.t("Открыть папку копий", "Open backups folder"))
        self.backups_dir_btn.clicked.connect(self._open_backups_dir)
        for button in (self.backup_btn, self.restore_btn, self.diagnostics_btn, self.backups_dir_btn):
            maintenance_buttons.addWidget(button)
        maintenance_buttons.addStretch(1)
        maintenance.body.addLayout(maintenance_buttons)
        layout.addWidget(maintenance)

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

        updates = Card(self.t("Обновления", "Updates"))
        updates.body.addWidget(self._small(self.t(
            "Проверка выполняется через публичный GitHub Releases API и только сообщает о доступной версии и ссылке на релиз. "
            "MTCO не скачивает и не устанавливает обновления автоматически: код подписи пока не настроен, поэтому файл нужно "
            "скачать вручную и сверить SHA-256 с опубликованным значением.",
            "The check uses the public GitHub Releases API and only reports the latest version and release link. "
            "MTCO neither downloads nor installs updates automatically: code signing is not configured yet, so download "
            "the file manually and compare its SHA-256 with the published value.",
        )))
        update_buttons = QHBoxLayout()
        self.update_btn = QPushButton(self.t("Проверить обновления", "Check for updates"))
        self.update_btn.clicked.connect(self._check_updates)
        self.update_open_btn = QPushButton(self.t("Открыть релиз…", "Open release…"))
        self.update_open_btn.setEnabled(False)
        self.update_open_btn.clicked.connect(self._open_release)
        update_buttons.addWidget(self.update_btn)
        update_buttons.addWidget(self.update_open_btn)
        update_buttons.addStretch(1)
        updates.body.addLayout(update_buttons)
        self.update_status = QLabel(self.t("Проверка ещё не выполнялась.", "No update check performed yet."))
        self.update_status.setObjectName("Small")
        self.update_status.setWordWrap(True)
        self.update_status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        updates.body.addWidget(self.update_status)
        self._release_url = ""
        layout.addWidget(updates)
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
        integrity = info.get("module_integrity") or {}
        bad = [name for name, ok in integrity.items() if not ok]
        if integrity:
            if bad:
                lines.append(
                    self.t("Целостность модулей PawnIO: НЕ СОВПАДАЕТ SHA-256 — ", "PawnIO module integrity: SHA-256 MISMATCH — ")
                    + ", ".join(bad)
                    + self.t(". Будут использованы проверенные встроенные копии 0.2.12 или чтение остановится.", ". Verified bundled 0.2.12 copies will be used, or reading will stop.")
                )
            else:
                lines.append(
                    self.t("Целостность модулей PawnIO: SHA-256 совпадает с allowlist релиза ", "PawnIO module integrity: SHA-256 matches allowlist release ")
                    + str(info.get("module_allowlist_release") or "0.2.12")
                )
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
        self.ctx.settings.set("contrast", self.contrast.currentData())
        self.ctx.settings.set("font_scale", int(self.font_scale.value()))
        self.ctx.settings.set("pawnio_dll", self.dll_edit.text().strip())
        self.ctx.settings.set("pawnio_modules_dir", self.modules_edit.text().strip())
        self.ctx.settings.set("amd_live_experimental", bool(self.amd_live_check.isChecked()))
        self.ctx.settings.set("monitor_enabled", bool(self.monitor_check.isChecked()))
        self.ctx.settings.set("monitor_interval_s", int(self.monitor_interval_spin.value()))
        self.ctx.settings.set("monitor_cpu_temp_warn_c", float(self.cpu_warn_spin.value()))
        self.ctx.settings.set("monitor_spd_temp_warn_c", float(self.spd_warn_spin.value()))
        self.ctx.settings.set("tray_enabled", bool(self.tray_check.isChecked()))
        self.ctx.settings.set("auto_save_spd", bool(self.auto_save_spd_check.isChecked()))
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

    # ------------------------------------------------------ data maintenance
    def _backups_dir(self):
        path = self.ctx.paths.root / "backups"
        try:
            path.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        return path

    def _open_backups_dir(self) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._backups_dir())))

    def _backup_database(self) -> None:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        default = self._backups_dir() / f"mtco_backup_{stamp}.db"
        path = self.get_save_path(self.t("Сохранить резервную копию БД", "Save database backup"), str(default), "SQLite (*.db);;All files (*.*)")
        if not path:
            return
        if not path.lower().endswith(".db"):
            path += ".db"
        try:
            info = backup_database(self.ctx.paths.db_path, path)
            checked = validate_backup(info)
        except Exception as exc:
            self.show_error(self.t("Ошибка резервного копирования", "Backup error"), str(exc))
            return
        counts = checked.get("counts") or {}
        self.info(
            self.t("Резервная копия создана", "Backup created"),
            self.t("Файл проверен (integrity_check = ok):\n", "File verified (integrity_check = ok):\n") + str(info)
            + "\n"
            + self.t("Профилей: ", "Profiles: ") + str(counts.get("profiles", "?")),
        )

    def _restore_database(self) -> None:
        path = self.get_open_path(self.t("Выбрать резервную копию БД", "Select database backup"), "SQLite (*.db);;All files (*.*)")
        if not path:
            return
        try:
            checked = validate_backup(path)
        except Exception as exc:
            self.show_error(self.t("Некорректная резервная копия", "Invalid backup"), str(exc))
            return
        counts = checked.get("counts") or {}
        answer = QMessageBox.question(
            self, self.t("Восстановить базу данных?", "Restore database?"),
            self.t(
                "Будет поставлено в очередь восстановление из файла:\n%s\n\nПрофилей в копии: %s, тестов: %s.\n"
                "Текущая база будет заменена при следующем запуске MTCO; перед заменой автоматически создаётся резервная копия. "
                "Несохранённые изменения после последней копии будут потеряны. Применить восстановление при следующем запуске?",
                "A restore will be queued from:\n%s\n\nProfiles in backup: %s, test runs: %s.\n"
                "The current database will be replaced on the next MTCO start; a safety backup is created first. "
                "Changes made after this backup will be lost. Apply the restore on next start?",
            ) % (path, counts.get("profiles", "?"), counts.get("test_runs", "?")),
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            request_restore(path, self.ctx.paths.db_path, self.ctx.paths.root)
        except Exception as exc:
            self.show_error(self.t("Ошибка восстановления", "Restore error"), str(exc))
            return
        self.info(
            self.t("Восстановление запланировано", "Restore queued"),
            self.t(
                "Копия проверена и поставлена в очередь. Закройте и снова запустите MTCO — база будет восстановлена до открытия. "
                "Перед заменой текущая база сохраняется в папке backups.",
                "The backup is validated and queued. Close and restart MTCO — the database will be restored before it is opened. "
                "The current database is saved to the backups folder first.",
            ),
        )

    def _create_diagnostics(self) -> None:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        default = self.ctx.paths.export_dir / f"mtco_diagnostics_{stamp}.zip"
        try:
            default.parent.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        path = self.get_save_path(self.t("Сохранить диагностический архив", "Save diagnostic bundle"), str(default), "ZIP (*.zip)")
        if not path:
            return
        if not path.lower().endswith(".zip"):
            path += ".zip"
        state = getattr(self.window(), "state", None)
        try:
            saved = build_diagnostic_bundle(
                path, self.ctx,
                hardware=getattr(state, "hardware", None),
                live=getattr(state, "live", None),
                spd=getattr(state, "spd_modules", None),
            )
        except Exception as exc:
            self.show_error(self.t("Ошибка диагностики", "Diagnostic error"), str(exc))
            return
        self.info(
            self.t("Диагностика сохранена", "Diagnostics saved"),
            self.t("Архив с отредактированными серийными номерами:\n", "Bundle with redacted serial numbers:\n") + str(saved),
        )

    # ------------------------------------------------------------ updates
    def _check_updates(self) -> None:
        self.update_btn.setEnabled(False)
        self.update_status.setText(self.t("Проверка GitHub Releases…", "Checking GitHub Releases…"))
        self.update_open_btn.setEnabled(False)

        def job():
            return check_for_updates()

        self.runner.submit(job, on_result=self._updates_checked, on_error=self._updates_failed)

    def _updates_checked(self, info) -> None:
        self.update_btn.setEnabled(True)
        self._release_url = info.release_url
        self.update_open_btn.setEnabled(bool(info.release_url))
        if info.update_available:
            text = self.t(
                f"Доступна версия {info.latest_version} (установлена {info.current_version}). "
                "Скачайте релиз вручную и проверьте SHA-256; автоматическая установка не выполняется.",
                f"Version {info.latest_version} is available (installed: {info.current_version}). "
                "Download the release manually and verify its SHA-256; automatic installation is not performed.",
            )
            self.update_status.setText(text)
            self.info(self.t("Доступно обновление", "Update available"), text)
        elif info.latest_version == info.current_version:
            text = self.t(
                f"Установлена последняя известная версия ({info.current_version}).",
                f"The latest known version is installed ({info.current_version}).",
            )
            self.update_status.setText(text)
        else:
            text = self.t(
                f"Последний релиз на GitHub — {info.latest_version}, установлена {info.current_version}. "
                "Возможно, вы используете более новую локальную сборку.",
                f"The latest GitHub release is {info.latest_version}; the installed version is {info.current_version}. "
                "You may be running a newer local build.",
            )
            self.update_status.setText(text)

    def _updates_failed(self, error: str) -> None:
        self.update_btn.setEnabled(True)
        self.update_status.setText(self.t("Не удалось проверить обновления: ", "Update check failed: ") + error)
        self.update_open_btn.setEnabled(False)

    def _open_release(self) -> None:
        if self._release_url:
            QDesktopServices.openUrl(QUrl(self._release_url))

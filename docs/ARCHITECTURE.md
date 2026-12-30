# Архитектура MTCO 0.3.0

## 1. Границы и поток данных

Ядро не зависит от Qt. GUI вызывает сервисы через `AppContext` и получает модели из `core/models.py`; длительные операции (CIM/WMI, PawnIO SMBus/SMN, Intel MCHBAR, сбор логов, запуск инструментов, импорт/экспорт) выполняются в `QThreadPool` (`gui/workers.py`), результат доставляется в GUI-поток через queued signal.

Три независимых источника данных:

1. **SPD Reader** — паспорт модуля: JEDEC, XMP/EXPO, производитель, организация, серийные данные; локальная библиотека сырых дампов.
2. **Live Memory Reader** — то, что реально записано в контроллере: SMBIOS (частота, заявленная BIOS), Intel MCHBAR или экспериментальный AMD UMC. Источник, достоверность и raw-регистры хранятся у значений.
3. **Timing Calculator / Optimizer** — расчётные рекомендации на основе IC-базы, платформы, топологии, цели и ограничений; никогда не смешиваются с измеренными значениями.

Поток: `HardwareSnapshot` → `SpdModule` → `LiveMemorySnapshot` → `CalculatorRequest` → `TimingPlan` → `ProfileRecord` → отчёт/BIOS-инструкция/сверка с Live. `verify.compare_plan_to_live` и `report_generator` работают с обычными dataclass/словарями.

## 2. Модули

| Модуль | Ответственность |
|---|---|
| `core` | dataclass-модели (`HardwareSnapshot`, `TimingPlan`, `TestRun`, `ProfileRecord`...), единицы, платформенные профили (`platforms.json` c `channels`), настройки, i18n, логирование, ошибки |
| `hardware_detection` | PowerShell CIM/WMI-запрос, реестр CPU, сборка снимка, ручной ввод, разрешение платформенного профиля |
| `cpu_detection` | разбор `Identifier`, классификация Intel (family 6 models) / AMD Ryzen/Threadripper, поколение, сокет, типы памяти, IMC, JEDEC-ориентир; обогащение из `cpu_database` |
| `cpu_database` | 40 CPU: regex, платформа/сокет, каналы, типы памяти, JEDEC, источники |
| `motherboard_detection` | SMBIOS-плата/BIOS, матчинг базы плат, вывод чипсета (включая X58/X79/X99/X299/X399/TRX40/WRX80/TRX50/WRX90) |
| `motherboard_database` | 105 плат (seed + пользовательские), матчинг, топология, привязка к платформе |
| `memory_detection` | `Win32_PhysicalMemory`, JEDEC ID → производитель, каналы, 1DPC/2DPC |
| `memory_kits` / `qvl` | каталог розничных комплектов (31) и QVL (51 строка); seed + пользовательские записи; матчинг по part number/плате |
| `spd_reader` | `PawnIOSmbus`, DDR5 MR11 PROC_CALL/fallback, DDR4 EE1004, DDR3 256 байт, температуры SPD5 hub; `SpdLibrary` (SHA-256 дедупликация, raw-on-error), экспорт одного/ZIP |
| `spd_decoder` | DDR3/DDR4/DDR5, JEP106, CRC-16/XMODEM, XMP2/XMP3/EXPO; `SpdModule`/`SpdProfile`; сравнение |
| `dram_database` | seed `data/dram_ics.json` (31) + пользовательские в SQLite; валидация, импорт/экспорт |
| `timing_engine` | `TIMING_SPECS`, таблицы, `_effective_channels`, `TimingEngine.compute`, `validate_timings`; многоканальность и 2DPC по каналам |
| `timing_calculator` | `variants`, `baseline`, `compare`, `with_comparison` |
| `memory_optimizer` | частоты по уровням в пределах платформы/IC, четыре плана, оценка прироста |
| `live_memory_reader` | `SmbiosMemoryAdapter`, `IntelMchbarAdapter`, `AmdUmcAdapter` (experimental/read-only, gated), сервис выбора/fallback |
| `stability_testing` | адаптеры инструментов, запуск, анализ логов, фоновый мониторинг температур/WHEA, консервативные статусы, свидетельства |
| `verification` | сравнение сохранённого плана с Live: frequency/Gear/CR/тайминги, статусы match/mismatch/unavailable/not_supported |
| `guides` | самодостаточная BIOS-инструкция HTML/PDF/печать |
| `profile_manager` | CRUD, история, JSON/CSV, сравнение, избранное |
| `report_generator` | HTML (inline CSS, full/compact), PDF (ReportLab + Unicode TTF), XLSX (xlsxwriter), исходные данные расчёта; печать через `QTextDocument → QPrinter` |
| `maintenance` | SQLite backup API и проверка, отложенный restore с safety copy, redacted diagnostics ZIP, CLI |
| `database` | SQLite schema v2, репозитории (включая `user_memory_kits`, `user_qvl`, `profiles.is_favorite`), WAL |
| `drivers` | ctypes-клиент PawnIO, SMBus-обёртка/мьютекс, SHA-256 allowlist модулей, `PawnIOSmn` (read-only, PCI mutex, allowlist) |
| `gui` | тема/контраст/масштаб, i18n, виджеты/графики, диалоги, **11 страниц**, MainWindow, TaskRunner, мониторинг/трей, горячие клавиши |
| `update_checker` | чтение публичного GitHub Releases API; без автоскачивания/автоустановки |

## 3. Ключевые решения

- **Без ORM и тяжёлых зависимостей.** SQLite через `sqlite3`, dataclass-модели, JSON. Контракты совместимы с JSON-словарями.
- **Провенанс.** У `MemoryModuleInfo` — `source`/`confidence`; у `TimingReadValue` — `source`, `confidence`, `raw_register`, `note`; у `TimingPlan` — `ic_confidence`, `risk`, `warnings`, `validation`; у `TestRun` — `whea_errors/whea_events/max_cpu_temp_c/max_spd_temp_c/monitor_samples/duration_s/monitor_path/error_count_source`. SMBIOS-fallback создаёт тайминги со значением `None` и источником «Unavailable».
- **SPD-безопасность.** Сначала только READ_BYTE_DATA для идентификации (DDR5 hub MR0 = 0x51, DDR4 0x23, DDR3 0x92). Только после идентификации DDR5 выполняется переключение страниц; для DDR4 — псевдоустройство EE1004 0x36/0x37; запись в EEPROM данных отсутствует. Неудачный CRC сохраняет сырые байты и отклоняет декодирование.
- **AMD UMC experimental.** `PawnIOSmn.read_smn` проверяет allowlist, наличие удерживаемого мьютекса `Global\Access_PCI`; `ioctl_read_smn` — единственная вызываемая функция. `AmdUmcAdapter` проверяет вендора/семейство/платформу/тип памяти/P-state/APU-гейты, читает активные UMC и валидирует частоту/тайминги; всё помечается unverified/low. Включение — `amd_live_experimental` (по умолчанию False). Ошибки гейтов и чтения fallback-ятся в SMBIOS с примечанием.
- **Калькулятор.** Опорный профиль IC → масштабирование → множители уровня/цели → топологические поправки → жёсткие зависимости → ручные overrides → валидация → риск/предупреждения. Эффективные каналы: явный `request.channels` или `min(platform.channels, dimm_count)`; 2DPC-поправка только когда DIMM > каналов. Оценки latency/ПСП помечены как оценки.
- **Оптимизатор.** Safe/Balanced/Performance/Extreme в пределах платформы/IC; Extreme выше цели — только при явном `allow_exceed_target`; для неизвестного IC напряжения не растут.
- **Фоновая работа.** CIM/WMI, SMBus, MCHBAR/SMN, мониторинг, экспорт XLSX/PDF и запуск инструментов не выполняются в GUI-потоке. SQLite сериализован блокировкой; запись статусов — после возврата в GUI, кроме `finalize`, который может вызываться из TaskRunner (единый connection, ограничение отмечено в коде). GUI-монитор запускается только по настройке `monitor_enabled`, а во время Stability Test приостанавливается.
- **Стабильность и WHEA.** На время запуска инструмента фоновый поток собирает ACPI/SPD температуры; `finalize` останавливает монитор, агрегирует температуры и запрашивает WHEA с момента старта. Ненулевой WHEA → FAILED, если пользователь не задал статус явно; WHEA `None` → «недоступно». `TemperatureSample`/`StabilityEvidenceCollector` инжектируемы; в тестах по умолчанию `NullEvidenceCollector`.
- **Отложенный restore.** Приложение держит БД открытой, поэтому `request_restore` валидирует копию и пишет `restore_pending.json`; `AppContext.create` вызывает `apply_pending_restore` до `Database(...)`. Перед заменой создаётся safety copy; старые WAL/SHM удаляются; при ошибке запрос перемещается в `restore_pending.failed-*.json`, БД не меняется. `pending_restore_path` — в каталоге данных.
- **Диагностика.** `build_diagnostic_bundle` собирает JSON/логи в ZIP; рекурсивно удаляет serial-поля, редактирует известные серийные номера, пути `C:\Users\<name>`, токены; не включает БД, raw SPD и бинарники драйвера. Источник истины для обезличивания — `redact_text` + `_redact_mapping`.
- **Отчёты.** HTML self-contained, всё экранируется; `mode="compact"` опускает SPD и не-ключевые тайминги, `full` сохраняет прежний вывод. PDF — ReportLab (Arial/Segoe UI/Calibri, fallback DejaVu/Liberation), XLSX — xlsxwriter без формул/URL/макросов. Печать использует тот же HTML в `QTextDocument`; в `ProfilesPage` есть полный/краткий режим, сохраняемый в `profiles_report_mode`.
- **Тема/доступность.** `tokens(theme, contrast)` и `stylesheet(..., font_scale)` генерируют dark/light и high-contrast палитры; масштаб применяется регэкспом к `font-size: Npt`. `MainWindow.apply_preferences` перечитывает `theme/contrast/font_scale`.
- **Папка данных и устойчивый запуск.** `core/config.py` выбирает первый каталог, где реально удалось создать/записать/удалить пробный файл и подпапки `logs`/`exports`/`spd`; проверяются `MTCO_DATA_DIR`/`--data-dir`, `%LOCALAPPDATA%`, `%APPDATA%`, `%USERPROFILE%`, `MTCO-data` рядом с EXE, `%TEMP%\MTCO`. Проба не использует `tempfile.mkstemp` (риск перебора имён при отказе на Windows). Логи перепривязываются к новому файлу при повторном `setup_logging` в том же процессе.
- **Локализация.** Статический UI/отчёты/планы — RU/EN; динамические примечания аппаратных адаптеров частично русские (отмечено в ограничениях).

## 4. Схема SQLite (schema v2)

- `profiles`: id, name, timestamps, status, source, notes, plan_json, hardware_json, tags_json, **is_favorite** (миграция `ALTER TABLE` при открытии v1).
- `profile_history`: id, profile_id, ts, action, details.
- `test_runs`: id, profile_id, created_at, status, payload (JSON включает WHEA/температуры/монитор).
- `user_dram_ics`, `user_motherboards`, **`user_memory_kits`**, **`user_qvl`**: id, payload, timestamps.
- `settings`: key/value; `schema_meta`: schema_version=2.

`JsonCollectionRepository` принимает только четыре известных пользовательских таблицы. Импорт всегда создаёт новые id профилей; коллизии id пользовательских записей со встроенными получают суффикс `_user` (при коллизии — `_user2`); seed-записи не перезаписываются.

## 5. Расширение

- **DRAM IC**: `data/dram_ics.json` или GUI; поля — `reference_mts`, `reference`, `tRFC_ns/tRFC2_ns/tRFCSB_ns`, напряжения, sweet-spot, границы, источники.
- **Платформа**: `data/platforms.json` (CPU/chipset regex, типы памяти, safe/typical/extreme, **channels**, 2DPC delta, Gear/UCLK/FCLK).
- **Плата/CPU/комплект/QVL**: соответствующие seed JSON или GUI; для CPU — regex, источники; для комплекта — `validate_kit`; для QVL — существующие board/kit id.
- **Адаптер live**: реализовать `LiveMemoryAdapter.read()` и подключить в `LiveMemoryReaderService` (для нового семейства AMD — расширить гейты только после проверки на стенде).
- **Инструмент стабильности**: `ToolAdapter` в `stability_testing/adapters.py`; для автоматического PASS нужен проверяемый структурированный парсер.
- **Проверки**: `python -m pytest -q`; новые базы/адаптеры должны проходить `tests/test_database_coverage.py`, `tests/test_amd_live.py`, `tests/test_maintenance.py` и GUI-smoke.

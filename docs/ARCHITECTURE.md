# Архитектура MTCO

## 1. Границы и поток данных

Ядро не зависит от Qt. GUI вызывает сервисы через `AppContext` и получает модели из `core/models.py`; длительные операции (CIM/WMI, PawnIO SMBus, MCHBAR, сбор логов, запуск инструментов) выполняются в `QThreadPool` (`gui/workers.py`), результат доставляется в GUI-поток через queued signal.

Три независимых источника данных:

1. **SPD Reader** — паспорт модуля: JEDEC, XMP/EXPO, производитель, организация, серийные данные.
2. **Live Memory Reader** — то, что реально записано в контроллере/прошивке: SMBIOS (частота, заявленная BIOS) или Intel MCHBAR (регистры контроллера). Источник и достоверность хранятся у каждого значения.
3. **Timing Calculator / Optimizer** — расчётные рекомендации на основе IC-базы, платформы, топологии, цели и ограничений; никогда не смешиваются с измеренными значениями.

Снимок оборудования (`HardwareSnapshot`) → SPD-модули (`SpdModule`) → Live-снимок (`LiveMemorySnapshot`) → запрос калькулятора (`CalculatorRequest`) → `TimingPlan` → профиль (`ProfileRecord`) → отчёт.

## 2. Модули

| Модуль | Ответственность |
|---|---|
| `core` | dataclass-модели (`HardwareSnapshot`, `TimingPlan`, `SpdProfile`, `TestRun`...), единицы, платформенные профили (`platforms.json`), настройки, i18n, логирование, ошибки |
| `hardware_detection` | PowerShell CIM/WMI-запрос в дочернем процессе, реестр CPU, сборка снимка, ручной ввод, разрешение платформенного профиля |
| `cpu_detection` | разбор `Identifier`, классификация Intel (family 6 models) / AMD Ryzen, поколение, сокет, типы памяти, IMC, JEDEC-ориентир |
| `motherboard_detection` | SMBIOS-плата/BIOS, матчинг базы плат, вывод чипсета из модели (низкая достоверность), даты BIOS |
| `memory_detection` | `Win32_PhysicalMemory`, JEDEC ID → имя производителя, каналы с учётом `ControllerN`, 1DPC/2DPC |
| `spd_reader` | `PawnIOSmbus`, чтение DDR5 страниц через MR11 PROC_CALL (или volatile write на AMD/Nuvoton/без защиты), DDR4 page-select EE1004, DDR3 256 байт, температуры SPD5 hub; сохранение одного SPD и ZIP всех дампов с `manifest.json`/SHA-256 |
| `spd_decoder` | независимые декодеры DDR3/DDR4/DDR5; JEP106, CRC-16/XMODEM, XMP2/XMP3/EXPO; `SpdModule`/`SpdProfile`; сравнение |
| `dram_database` | seed-записи в `data/dram_ics.json` + пользовательские в SQLite; валидация, импорт/экспорт |
| `motherboard_database` | seed `data/motherboards.json` + пользовательские записи; матчинг по вендору/модели |
| `timing_engine` | `TIMING_SPECS` (применимость, подсказки), таблицы уровней/целей/полов, `TimingEngine.compute`, `validate_timings` |
| `timing_calculator` | `variants`, `baseline`, `compare`, `with_comparison` |
| `memory_optimizer` | выбор частот по уровням в пределах платформы/IC, расчёт четырёх планов, оценка прироста |
| `live_memory_reader` | `SmbiosMemoryAdapter`, `IntelMchbarAdapter`, `AmdUmcAdapter` (заглушка), сервис выбора и fallback |
| `stability_testing` | метаданные инструментов, обнаружение, запуск, опрос процесса, анализ логов, консервативные статусы |
| `profile_manager` | CRUD профилей, история, JSON/CSV, сравнение |
| `report_generator` | HTML (inline CSS), PDF (ReportLab + Unicode TTF), исходные данные расчёта; печать текущих расчётов/профилей через `QTextDocument → QPrinter` (`gui/reporting.py`, `QtPrintSupport`) |
| `database` | SQLite-схема, репозитории, WAL, потокобезопасные чтения |
| `drivers` | минимальный ctypes-клиент PawnIO (`PawnIOLib.dll`), SMBus-обёртка и общий мьютекс SMBus |
| `gui` | тема, i18n-хелперы, виджеты/графики (QPainter), диалоги, 10 страниц, MainWindow, TaskRunner |

## 3. Ключевые решения

- **Без ORM и тяжёлых зависимостей.** SQLite через стандартный `sqlite3`, dataclass-модели, сериализация JSON. Это упрощает перенос вычислительного ядра на Rust/C++: контракты — dataclass-схемы и JSON-совместимые словари.
- **Провенанс.** У каждого `MemoryModuleInfo` есть `source`/`confidence`, у `TimingReadValue` — `source`, `confidence`, `raw_register`, `note`; у `TimingPlan` — `ic_confidence`, `risk`, `warnings`, `validation`. SMBIOS-fallback создаёт тайминги со значением `None` и источником «Unavailable».
- **SPD-безопасность.** Сначала только READ_BYTE_DATA для идентификации (DDR5 hub MR0 = 0x51, DDR4 0x23, DDR3 0x92). Только после идентификации DDR5 выполняется переключение страниц; для DDR4 используется псевдоустройство EE1004 0x36/0x37; запись в EEPROM данных отсутствует.
- **Калькулятор.** Опорный профиль IC → масштабирование → множители уровня/цели → топологические поправки → жёсткие зависимости → ручные overrides → валидация → риск/предупреждения. Оценки latency/ПСП помечены как оценки.
- **Оптимизатор.** Частоты: Safe ≤ min(цель, safe-ориентир платформы, safe IC); Balanced ≤ min(цель, typical, max_recommended IC); Performance ≤ min(цель, extreme, max_recommended IC); Extreme = следующая sweet-spot/шаг выше цели в пределах extreme платформы и max_frequency IC, только при явном `allow_exceed_target`. Для неизвестного IC Performance/Extreme не выше цели (если не разрешено) и напряжения не растут.
- **Фоновая работа.** CIM/WMI, SMBus и MCHBAR не выполняются в GUI-потоке. SQLite открыт с `check_same_thread=False` и сериализован блокировкой для чтения из воркеров; запись статусов тестов выполняется после возврата в GUI-поток (кроме `finalize`, который может вызываться из TaskRunner — для него репозитории используют единый connection; это ограничение задокументировано в коде).
- **Отчёты.** HTML самодостаточен (без внешних ресурсов), всё динамическое содержимое экранируется. PDF-шрифт берётся из Windows (Arial/Segoe UI/Calibri), иначе DejaVu/Liberation; при отсутствии Unicode TTF выдаётся понятная ошибка.
- **Печать и PDF расчётов.** Калькулятор и оптимизатор передают в `ReportData` текущие `TimingPlan`/baseline и блок `inputs` (тип памяти, цель, частота, IC, платформа, топология, ручные правки). PDF строится тем же ReportLab-генератором, что и отчёт профилей; печать открывает `QPrintPreviewDialog` с системным диалогом принтера (A4), используя тот же самодостаточный HTML в `QTextDocument`. Расчётные значения в печатной форме явно помечены как оценки.
- **Папка данных и устойчивый запуск.** `core/config.py` выбирает первый каталог, в котором реально удалось создать, записать и удалить пробный файл и создать подпапки `logs`/`exports`/`spd`. Порядок: явное переопределение (`MTCO_DATA_DIR`/`--data-dir`), `%LOCALAPPDATA%\MTCO`, `%APPDATA%\MTCO`, `%USERPROFILE%\MTCO`, `MTCO-data` рядом с EXE, `%TEMP%\MTCO`. Резервный выбор не скрывается: путь показывается в футере и Settings, предупреждение с причинами — в Settings, запись — в `logs\mtco.log`. Если не подходит ни один путь, выводится диалог со списком проверенных путей и подсказками `--data-dir`/`MTCO_DATA_DIR`. Проба записи намеренно не использует `tempfile.mkstemp`: на Windows при отказе доступа он может перебирать миллиарды имён, если `os.access(..., W_OK)` ошибочно возвращает True. Это защищает запуск от `WinError 5` при создании каталога в профиле, не ослабляя права доступа и не требуя администратора для обычной работы.

## 4. Схема SQLite

`profiles` (id, name, timestamps, status, source, notes, plan_json, hardware_json, tags_json), `profile_history` (id, profile_id, ts, action, details), `test_runs` (id, profile_id, created_at, status, payload), `user_dram_ics` / `user_motherboards` (id, payload, timestamps), `settings` (key, value), `schema_meta`.

Импорт всегда создаёт новые id профилей; коллизии id пользовательских IC/плат со встроенными записями получают суффикс `_user`; встроенные seed-записи не перезаписываются.

## 5. Расширение

- **DRAM IC**: добавить запись в `data/dram_ics.json` или через GUI; поля — `reference_mts`, `reference` (такты), `tRFC_ns/tRFC2_ns/tRFCSB_ns`, напряжения, sweet-spot, границы, источники.
- **Платформа**: `data/platforms.json` (CPU/chipset regex, типы памяти, safe/typical/extreme частоты, Gear/UCLK/FCLK).
- **Плата**: `data/motherboards.json` или GUI.
- **Адаптер live**: реализовать `LiveMemoryAdapter.read()` и подключить в `LiveMemoryReaderService`. Для AMD UMC потребуется проверенная карта регистров по семействам; текущая заглушка сделана намеренно.
- **Инструмент стабильности**: добавить `ToolAdapter` в `stability_testing/adapters.py`; для PASS желательно реализовать проверяемый структурированный парсер и тогда включать `auto_pass_supported`.

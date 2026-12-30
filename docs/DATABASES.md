# Базы оборудования MTCO 0.3.0

Программа поставляется с локальными seed-базами; пользовательские записи хранятся в SQLite (schema v2) и не перезаписывают встроенные. Все базы — **курируемые выборки**, а не полные каталоги производителей.

## Сводка

| База | Записей | Состав |
|---|---:|---|
| DRAM IC | **31** | DDR4 — 19, DDR5 — 12; Samsung 7, SK Hynix 9, Micron 10, Nanya 3, CXMT 2 |
| Материнские платы | **105** | ASUS 33, MSI 26, ASRock 23, Gigabyte 23; 84 настольные + 21 HEDT |
| Профили платформ | **24** | 21 конкретный (15 настольных/старых + 9 HEDT/многоканальных) + 3 универсальных DDR3/DDR4/DDR5 |
| CPU | **40** | Intel 21, AMD 19; LGA1700/LGA1851/LGA1200/HEDT Intel/AM4/AM5/Threadripper |
| Комплекты памяти | **31** | 9 производителей; DDR5 25, DDR4 6; EXPO 14, XMP 3.0 10, XMP 2.0 6, JEDEC 1 |
| QVL | **51** | 51 строка ASUS ROG QVL для 6 плат из публичного Memory QVL API |

Файлы: [`dram_ics.json`](../src/mtco/data/dram_ics.json), [`motherboards.json`](../src/mtco/data/motherboards.json), [`platforms.json`](../src/mtco/data/platforms.json), [`cpus.json`](../src/mtco/data/cpus.json), [`memory_kits.json`](../src/mtco/data/memory_kits.json), [`qvl.json`](../src/mtco/data/qvl.json), [`pawnio_sha256.json`](../src/mtco/data/pawnio_sha256.json).

## DRAM IC

В 0.2.0 добавлено 24 записи (15 DDR4, 9 DDR5); всего 31. Все новые записи имеют `data_confidence = "low"`; в имевшихся семи три имеют `medium`; итого 28 `low` и 3 `medium`.

Семейства и ревизии:

- **Samsung (7):** B-die 8 Gb DDR4; C-die 8 Gb; D-die 8 Gb; A-die 16 Gb DDR4; S-die 16 Gb DDR5; B-die 16 Gb DDR5; B-die 24 Gb DDR5.
- **SK Hynix (9):** CJR 8 Gb, MFR 8 Gb, AFR 8 Gb, DJR 8 Gb, JJR 8 Gb, MJR 16 Gb DDR4; A-die/M-die 16 Gb и M-die 24 Gb DDR5.
- **Micron (10):** E-die 8 Gb, B-die 16 Gb, Rev B/D/F 8 Gb и Rev E 16 Gb DDR4; A-die 16 Gb, Rev D/G 16 Gb и Rev B 24 Gb DDR5.
- **Nanya (3):** B-die/C-die 8 Gb DDR4; A-die 16 Gb DDR5 (ревизия в источнике с оговоркой).
- **CXMT (2):** A-die 8 Gb DDR4; A-die 16 Gb DDR5 (маркировка публично не подтверждена).

Правила данных:

- `reference`, `sweet_spot_mts`, `max_recommended_mts`, `max_frequency_mts` и пределы напряжений — **ориентиры для планирования**, не datasheet-гарантии. Для DDR4 8/16 Gb tRFC1/tRFC2 — 350/192.5 и 550/302.5 нс; DDR5 16/24 Gb — 295/160/130 и 410/220/190 нс.
- `process_nm` у новых записей не заполнен; производитель DRAM в SPD не определяет ревизию/кристалл — IC выбирается вручную.
- Запись **Samsung 8Gb E-die** не включена: публичные подтверждения её существования противоречивы.

Основные источники: JEDEC JESD79-4/JESD79-5, [MemTestHelper DDR4 OC Guide](https://github.com/integralfx/MemTestHelper/blob/21fed9518d4f526f80a92294424815ebb8c90229/DDR4%20OC%20Guide.md), [igorslab reference configs](https://www.igorslab.de/en/basics-how-we-test-memory-kits-from-now-on-reference-configs-with-all-current-ddr5-ics-and-ddr4-g1-in-synthetics-and-no-games/), страницы Micron, TechInsights, TechPowerUp, HardwareLUXX. Полные URL — в `sources` каждой записи.

## Материнские платы

В 0.2.0 было 84 платы; в 0.3.0 добавлена 21 HEDT-плата (ASUS 9, ASRock 5, Gigabyte 4, MSI 3). Итоговое покрытие по платформам:

| Платформа | Записей |
|---|---:|
| Intel LGA1851, DDR5 | 13 |
| Intel LGA1700, DDR5 | 12 |
| Intel LGA1700, DDR4 | 9 |
| Intel LGA1200, DDR4 | 11 |
| Intel LGA1151, DDR4 | 9 |
| Intel LGA1150, DDR3 | 2 |
| Intel LGA1155, DDR3 | 1 |
| AMD AM5, DDR5 | 16 |
| AMD AM4, DDR4 | 11 |
| Intel LGA1366, DDR3 (HEDT) | 2 |
| Intel LGA2011, DDR3 (HEDT) | 2 |
| Intel LGA2011-3, DDR4 (HEDT) | 3 |
| Intel LGA2066, DDR4 (HEDT) | 3 |
| AMD TR4, DDR4 (HEDT) | 2 |
| AMD sTRX4, DDR4 (HEDT) | 2 |
| AMD sWRX8, DDR4 (HEDT) | 3 |
| AMD sTR5, DDR5 (HEDT) | 2 |
| AMD sWRX90, DDR5 (HEDT) | 2 |

HEDT-платы: ASUS P6X58D-E, Rampage III Extreme, Rampage IV Extreme, X99-DELUXE II, ROG RAMPAGE VI EXTREME OMEGA, ROG ZENITH EXTREME, ROG ZENITH II EXTREME ALPHA, Pro WS WRX80E-SAGE SE WIFI, Pro WS WRX90E-SAGE SE; ASRock X99 Taichi, X299 Creator, WRX80 Creator, TRX50 WS, WRX90 WS EVO; Gigabyte GA-X79-UD5, X399 AORUS XTREME, TRX40 AORUS MASTER, TRX50 AERO D; MSI X99A SLI PLUS, MEG X299 CREATION, WS WRX80. Модель ASUS Pro WS TRX50-SAGE WIFI исключена из-за расхождения официальных материалов ASUS по числу DIMM (4 против 8); MSI WS WRX90 не найдена, вместо неё включена существующая WS WRX80.

Проверялись по официальным страницам/руководствам: **чипсет, тип памяти, число DIMM-слотов, платформенный профиль**. Для 21 HEDT-платы `ranks_per_channel_max = null`: официальные спецификации не давали единого проверяемого значения; причина указана в `notes_ru/notes_en`. `topology` для остальных выведена из числа слотов/каналов и не является дословной цитатой. Частоты, QVL и поведение BIOS не обещаются.

## Профили платформ и многоканальность

- Настольные/старые (15): LGA1851, LGA1700 DDR4/DDR5, LGA1200, LGA1151, LGA1150, LGA1155, LGA1156, AM5, AM4, AM3+, FM2+ и универсальные DDR3/DDR4/DDR5.
- HEDT (9): LGA1366 DDR3 (3 канала), LGA2011 DDR3 (4), LGA2011-3 DDR4 (4), LGA2066 DDR4 (4), TR4 DDR4 (4), sTRX4 DDR4 (4), sWRX8 DDR4 (8), sTR5 DDR5 (4), sWRX90 DDR5 (8).
- В `PlatformProfile` добавлено поле `channels` (по умолчанию 2). `frequency_limits(memory_type, dimm_count, channels)` применяет `two_dpc_delta_mts`, только когда DIMM больше числа каналов. Движок использует эффективное число каналов: явное `request.channels` или `min(platform.channels, dimm_count)`; предупреждения и топологические поправки также учитывают каналы.
- Частотные «safe / typical / extreme» и 2DPC-поправки — **планировочные ориентиры**. HEDT-платформы — приближённые envelopes, не измеренные пределы; реальное обучение зависит от CPU, платы, BIOS и числа рангов на канал.

## CPU-каталог

40 записей: Intel 21 (LGA1700 8, LGA1851 5, LGA1200 4, HEDT Intel 4), AMD 19 (AM4 6, AM5 6, Threadripper 7). Для каждой записи: вендор, имя, regex, семейство, платформа/сокет, типы памяти, число каналов, JEDEC-ориентир, ядра/потоки, год, заметки и официальные источники Intel ARK / AMD product pages. CPU-каталог обогащает `classify_cpu`: заполняет сокет/платформу/каналы/типы памяти и максимальную JEDEC-частоту, если детектор их не определил; семейство берётся из каталога только для неклассифицированных CPU. Regex покрывает встречающиеся коммерческие суффиксы (X3D, XT, X, F, K и др.); модели вне каталога классифицируются прежними правилами.

## Комплекты памяти и QVL

- **Комплекты (31):** G.Skill 5, Corsair 4, Kingston 4, Crucial 3, Patriot 3, TeamGroup 3, ADATA 3, KLEVV 3, Lexar 3. DDR5 25, DDR4 6. Профили: EXPO 14, XMP 3.0 10, XMP 2.0 6, JEDEC 1. Тайминги в основном первичные (`tCL/tRCD/tRP`, часто `tRAS`), встречаются `tRFC`; `rank_per_module` заполняется не всегда. `ic_confidence`: medium 27, unknown 4; `ic_vendor/ic_family` — гипотеза, не гарантия кристалла. 28 из 31 комплектов подтверждены в официальном ASUS QVL (по данным исследования), остальные — по страницам производителя/магазинов.
- **QVL (51):** `asus-rog-strix-z890-a-gaming-wifi` 20, `asus-rog-strix-b650-a-gaming-wifi` 10, `asus-rog-strix-z790-a-gaming-wifi-ii` 9, `asus-rog-strix-b650e-e-gaming-wifi` 7, `asus-rog-strix-b550-f-gaming-wifi` 4, `asus-rog-strix-z590-e-gaming-wifi` 1. Источник — публичный Memory QVL API ASUS; номера могут содержать версию/ревизию (например, «CMD16GX4M2B3600C18 Ver4.31»), что отмечено в заметках. `kit_id` связывает строку с комплектом, если совпадение подтверждено.
- В интерфейсе каталог доступен на странице «Каталог оборудования» (CPU / Комплекты памяти / QVL); пользовательские записи комплектов/QVL редактируются и импортируются, seed-записи защищены от перезаписи и удаления. SPD Reader сопоставляет part number модуля с каталогом комплектов и локальной выборкой QVL для определённой платы.

**Границы:** отсутствие совпадения в QVL не означает несовместимость — выборка неполная (только 6 плат ASUS ROG). Конкретный кристалл IC, ревизии модулей и поведение на другой плате не гарантируются. Для официальной совместимости проверяйте QVL производителя платы и версию BIOS.

## Как расширять и проверять

1. Добавляйте/исправляйте записи в seed JSON или через GUI (пользовательские записи хранятся в SQLite).
2. Для IC обязательны `id`, производитель/семейство, тип и плотность, первичные тайминги, `tRFC_ns > 0`, положительные напряжения и непустой `sources`.
3. Для плат обязательны производитель/модель, тип памяти, `sources`; `platform_profile` должен ссылаться на существующий профиль.
4. Для комплектов обязательны `id`, вендор, семейство, part number, тип, ёмкости, число модулей, rated MT/s; для QVL — плата, вендор/part number модуля и источник.
5. Проверка: `python -m pytest -q` (включая `tests/test_database_coverage.py`, `tests/test_catalog_page.py`) и GUI-страницы каталога/баз.
6. Импорт пользовательских записей, совпадающих по `id` со встроенными, создаёт запись с суффиксом `_user` (при коллизии — `_user2`); seed-записи не перезаписываются.

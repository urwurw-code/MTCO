# Базы оборудования MTCO 0.2.0

Программа поставляется с локальными seed-базами; пользовательские записи хранятся в SQLite и не перезаписывают встроенные.

## Сводка

| База | Записей | Состав |
|---|---:|---|
| DRAM IC | **31** | DDR4 — 19, DDR5 — 12; Samsung 7, SK Hynix 9, Micron 10, Nanya 3, CXMT 2 |
| Материнские платы | **84** | ASUS 24, MSI 23, Gigabyte 19, ASRock 18; 4 слота DIMM — 76, 2 слота — 8; DDR5 — 41, DDR4 — 40, DDR3 — 3 |
| Профили платформ | **15** | 12 аппаратных + 3 универсальных DDR3/DDR4/DDR5 |

Файлы: [`dram_ics.json`](../src/mtco/data/dram_ics.json), [`motherboards.json`](../src/mtco/data/motherboards.json), [`platforms.json`](../src/mtco/data/platforms.json).

## DRAM IC

В 0.2.0 добавлено **24** записи (15 DDR4, 9 DDR5); всего 31. Все новые записи имеют `data_confidence = "low"`. В существующих семи записях три имеют `medium`; итого 28 `low` и 3 `medium`.

Семейства и ревизии:

- **Samsung (7):** B-die 8 Gb DDR4; C-die 8 Gb; D-die 8 Gb; A-die 16 Gb DDR4; S-die 16 Gb DDR5; B-die 16 Gb DDR5; B-die 24 Gb DDR5.
- **SK Hynix (9):** CJR 8 Gb, MFR 8 Gb, AFR 8 Gb, DJR 8 Gb, JJR 8 Gb, MJR 16 Gb DDR4; A-die/M-die 16 Gb и M-die 24 Gb DDR5.
- **Micron (10):** E-die 8 Gb, B-die 16 Gb, Rev B/D/F 8 Gb и Rev E 16 Gb DDR4; A-die 16 Gb, Rev D/G 16 Gb и Rev B 24 Gb DDR5.
- **Nanya (3):** B-die/C-die 8 Gb DDR4; A-die 16 Gb DDR5 (название ревизии в публичном источнике указано с оговоркой «A-die(?)»).
- **CXMT (2):** A-die 8 Gb DDR4; A-die 16 Gb DDR5 (точная IC-маркировка публично не подтверждена).

Правила данных:

- `reference` (частоты/тайминги), `sweet_spot_mts`, `max_recommended_mts`, `max_frequency_mts` и пределы напряжений — **ориентиры для планирования**, а не datasheet-гарантии и не измеренные пределы. Для DDR4 8/16 Gb tRFC1/tRFC2 взяты как 350/192.5 и 550/302.5 нс; для DDR5 16/24 Gb — 295/160/130 и 410/220/190 нс.
- `process_nm` у новых записей не заполнен: надёжного техпроцесса именно ревизии не было.
- Производитель DRAM в SPD не определяет ревизию/кристалл; конкретный IC пользователь выбирает вручную.
- Запись **Samsung 8Gb E-die** не включена: публичные подтверждения её существования противоречивы (E-die в открытых списках фигурирует как 4 Gb). Лучше пропустить спорную запись, чем показывать её как факт.

Основные источники: JEDEC JESD79-4/JESD79-5 (плотностные классы tRFC), [MemTestHelper DDR4 OC Guide](https://github.com/integralfx/MemTestHelper/blob/21fed9518d4f526f80a92294424815ebb8c90229/DDR4%20OC%20Guide.md), [igorslab reference configs](https://www.igorslab.de/en/basics-how-we-test-memory-kits-from-now-on-reference-configs-with-all-current-ddr5-ics-and-ddr4-g1-in-synthetics-and-no-games/), страницы продуктов Micron, TechInsights, TechPowerUp, HardwareLUXX и datasheet-каталоги. Полные URL — в `sources` каждой записи.

## Материнские платы

В 0.2.0 добавлено **79** плат (было 5). Покрытие:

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

Проверялись по официальным страницам спецификаций/руководствам производителей: **чипсет, тип памяти и число DIMM-слотов**. `ranks_per_channel_max` и `topology` выведены из числа слотов/каналов (для 4 слотов — 4 ранга на канал, для 2 — 2), а не являются дословной цитатой. Частоты, QVL и поведение конкретной версии BIOS не обещаются.

Прямой `web_fetch` части сайтов ASUS/MSI/Gigabyte возвращал 403/редирект, ASRock — JS-рендер; это отражено в методике исследования, а финальные поля сверялись по индексированным официальным руководствам и страницам спецификаций. URL источников сохранены в `sources` каждой записи.

Ограничение охвата: включены только **двухканальные** потребительские платы. HEDT/многоканальные (LGA2011-3/X99, LGA2066/X299, TR4/X399, sTRX4/TRX40, sWRX8/WRX80, sTR5 и WRX90) намеренно не включены: текущий расчётный движок MTCO ориентирован на 1–2 канала, и для них понадобилась бы отдельная модель топологии.

## Профили платформ

Добавлены: `intel-lga1851-ddr5` (Core Ultra 200S, Gear 2/Gear 4), `intel-lga1150-ddr3`, `intel-lga1155-ddr3`, `intel-lga1156-ddr3`, `amd-am3plus-ddr3`, `amd-fm2plus-ddr3`. Ранее были: LGA1700 DDR4/DDR5, LGA1200, LGA1151, AM4, AM5 и три универсальных профиля.

Частотные «safe / typical / extreme» и поправка `two_dpc_delta_mts` — **планировочные ориентиры**, а не гарантия для любого CPU/платы. Для LGA1851 ориентиры опираются на публичные материалы Intel Core Ultra 200S и JEDEC DDR5 (Gear 2/Gear 4 подтверждены документацией Intel); для старых платформ — на JEDEC и общепринятую практику. Частотные пределы и привязка CPU подбираются эвристиками `cpu_detection`/`match_platform`; для старых или нетиповых систем корректнее выбрать платформу и CPU вручную.

## Как расширять

1. Добавляйте/исправляйте записи в seed JSON или через GUI (пользовательские записи хранятся в SQLite).
2. Для IC обязательны `id`, производитель/семейство, тип и плотность, первичные тайминги, `tRFC_ns > 0`, положительные напряжения и непустой `sources`.
3. Для плат обязательны производитель/модель, тип памяти, `sources`; `platform_profile` должен ссылаться на существующий профиль.
4. Проверка: `python -m pytest -q` (в частности `tests/test_database_coverage.py`) и GUI-страницы «База DRAM-чипов» / «База материнских плат».

Импорт пользовательских IC/плат, совпадающих по `id` со встроенными, создаёт запись с суффиксом `_user`; встроенные seed-записи не перезаписываются.

# Поддержка оборудования (0.3.0)

## Матрица источников

| Платформа | SPD hardware | Live тайминги | Частота / режим | Примечание |
|---|---|---|---|---|
| Intel Core 12–14 gen (LGA1700, family 6 models 0x97/0x9A/0xB7/0xBA/0xBF) | DDR4/DDR5 через SMBus (на тестовой машине проверен DDR5) | `IntelMCHBAR` (read-only) | MCHBAR: DCLK, Gear, Command Rate; SMBIOS fallback | Проверено на i7-12700KF, B760, DDR5; карта регистров не сверялась с CPU-Z |
| Intel других поколений, включая HEDT | да, если позволяет контроллер/BIOS | нет в 0.3.0 | SMBIOS | Моделируются LGA1851, LGA1200, LGA1151, LGA1150, LGA1155, LGA1156, LGA1366, LGA2011, LGA2011-3, LGA2066 и универсальные; для HEDT — 3/4 канала |
| AMD AM4/AM5 | да, через `SmbusPIIX4` (не проверено на реальном AMD в этой сборке) | **экспериментально, выкл. по умолчанию:** `AmdUmcAdapter` через `AMDFamily17.bin` | SMBIOS + экспериментальный UMC только за переключателем | Гейты: desktop AM4/AM5, family 0x17/0x19/0x1A, DDR4/DDR5, P0, без APU/мобильных/Threadripper/EPYC; **не проверено на железе** |
| AMD HEDT (TR4/sTRX4/sWRX8/sTR5/sWRX90) | да, через SMBus (не проверено) | нет | SMBIOS; FCLK/UCLK — рекомендации | Моделируются 4/8 каналов; платформы и платы — в каталоге; live-адаптер не разрешён гейтом |
| Виртуальные машины | обычно недоступно | недоступно | SMBIOS | Ручной ввод + импорт BIN |

## Базы оборудования

В 0.3.0 встроено 31 семейство/ревизия DRAM IC (DDR4/DDR5), **105** материнских плат ASUS/MSI/Gigabyte/ASRock (84 настольных + 21 HEDT), **24** профиля платформ, **40** CPU, **31** комплект памяти и **51** строка QVL. Платы охватывают LGA1851/1700/1200/1151/1150/1155, LGA1366/2011/2011-3/2066, AM5/AM4, TR4/sTRX4/sWRX8/sTR5/sWRX90. Наличие платы в базе задаёт ориентир по чипсету/типам памяти/слотам, а не гарантию частоты или совместимости конкретных модулей. Источники и оговорки — в [DATABASES.md](DATABASES.md).

CPU-каталог (`cpus.json`) обогащает классификацию: платформа/сокет, каналы, типы памяти, JEDEC-ориентир. Для 21 HEDT-платы `ranks_per_channel_max` не указан (`null`) из-за отсутствия единого проверяемого значения в официальных источниках.

## PawnIO: модули и целостность

Проверенный релиз — namazso/PawnIO.Modules **0.2.12**. Встроены: `SmbusI801.bin`, `SmbusPIIX4.bin`, `SmbusNCT6793.bin`, `IntelMCHBAR.bin`, `IntelMSR.bin`, `AMDFamily17.bin`. SHA-256 всех шести модулей зафиксированы в `src/mtco/data/pawnio_sha256.json` и сверяются перед загрузкой. Если пользовательский модуль не совпадает по хешу, используется проверенная встроенная копия (при её наличии); иначе загрузка блокируется. Драйвер PawnIO устанавливается отдельно, MTCO его не устанавливает.

## PawnIO SMBus

Порядок определения: `SmbusI801.bin` → `SmbusPIIX4.bin` (port 0, затем 1) → `SmbusNCT6793.bin`. Используются `ioctl_identity`, `ioctl_write_protection`, `ioctl_smbus_xfer`; для PIIX4 — `ioctl_piix4_port_sel`. Транзакции выполняются под общим мьютексом `Global\Access_SMBUS.HTP.Method` (если его удаётся открыть), чтобы не конфликтовать с HWiNFO/LibreHardwareMonitor/OpenRGB.

Протоколы:

- `READ_BYTE_DATA` (2) — идентификация и побайтное чтение SPD5 NVM/DDR4/DDR3;
- `I2C_SMBUS_I2C_BLOCK_DATA` (8) — DDR4/DDR3 окна по 32 байта;
- `I2C_SMBUS_PROC_CALL` (4) — установка страницы DDR5 через MR11 (адрес 0x50+slot);
- SMBus BYTE write (1) на псевдоустройство 0x36/0x37 — выбор страницы EE1004 для DDR4;
- SMBus BYTE write (2, direction 0) в MR11 SPD5 hub — только как fallback на AMD/Nuvoton или когда контроллер явно сообщает, что SPD write protection выключена.

**Записей в EEPROM данных SPD нет.** Page-select — волатильная операция выбора страницы, необходимая для чтения; она не меняет содержимое SPD EEPROM. Подробнее — [SAFETY.md](SAFETY.md).

Адресация DDR5: страницы по 128 байт, 8 страниц; после выбора страницы NVM читается командами `0x80|offset`. Проверяются сигнатуры `byte0=0x30`, `byte2=0x12` и CRC-16/XMODEM по байтам 0–509 (хранится в 510–511). При несовпадении CRC байты сохраняются как сырой дамп и для диагностики, и в локальной библиотеке, но декодирование отклоняется. Температура читается из MR49/MR50 (Знаковое 11-битное поле, шаг 0.25 °C, сдвиг 2 бита).

Адресация DDR4: страницы по 256 байт, выбор через EE1004 (0x36 — стр. 0, 0x37 — стр. 1); если переключение недоступно, читается только первое 256-байтное окно с предупреждением. Первые 353 байта нужны для производителя/part number, 512 байт — для XMP 2.0. CRC блока 0–125 и блока 128–253 (при наличии). DDR4/DDR3 через реальный SMBus в 0.3.0 не проверялись на модулях.

Адресация DDR3: 256 байт, direct-offset, CRC по 0–116 или 0–125 (по биту 7 байта 0).

## Intel MCHBAR live adapter

Модуль: `IntelMCHBAR.bin` (PawnIO.Modules 0.2.12), только чтения `ioctl_read_dword` / `ioctl_read_qword` / `ioctl_get_mchbar_addr`.

Карта (Intel 12th Gen Core datasheet Vol. 2; 13–14 gen используют те же поля):

| Поле | Регистр | Смещение/биты |
|---|---|---|
| DDR type | `MAD_INTER_CHANNEL` | 0xD800 bits 2:0 (0 DDR4, 1 DDR5) |
| Gear | `MC_BIOS_DATA` | 0x5E04 bits 13:12 (0 Gear1, 1 Gear2, 2 Gear4) |
| QCLK reference | `MC_BIOS_DATA` | bits 11:8 (0 = 133.333 МГц, 1 = 100 МГц) |
| QCLK ratio | `SA_PERF_STATUS` | 0x5918 bits 9:2 |
| DCLK, МГц | — | ratio × ref × gear factor × 0.5 |
| Ring, МГц | `SA_PERF_STATUS` | bits 31:24 × 100 |
| Command Rate | `SC_GS_CFG` | channel base + 0x088 bits 4:3 |
| tCL / tCWL | `TC_ODT` | channel base + 0x070 bits 22:16 / 31:24 |
| tRCD / tRP / tRAS / tRDPRE / tWRPRE | `TC_PRE` (64-bit) | +0x000 bits 58:51 / 7:0 / 50:42 / 19:13 / 41:32 |
| tFAW / tRRD_L / tRRD_S | `TC_ACT` | +0x008 bits 8:0 / 14:9 / 21:15 |
| tRFC / tREFI | `TC_RFTP` | +0x43C bits 30:18 / 17:0 |
| tRDRD_sg/dg/dr/dd | `TC_RDRD` | +0x00C bits 6:0 / 14:8 / 23:16 / 31:24 |
| tRDWR_sg/dg/dr/dd | `TC_RDWR` | +0x010 bits 7:0 / 15:8 / 23:16 / 31:24 |
| tWRRD_sg/dg/dr/dd | `TC_WRRD` | +0x014 bits 8:0 / 17:9 / 24:18 / 31:25 |
| tWRWR_sg/dg/dr/dd | `TC_WRWR` | +0x018 bits 6:0 / 14:8 / 22:16 / 31:24 |
| tCKE / tXP / tXPDLL | `TC_PWRDN` | +0x050 bits 6:0 / 13:7 / 20:14 |
| tXSDLL | `TC_SRFTP` | +0x440 bits 12:0 |
| tXSR | `TC_SREXITTP` (64-bit) | +0x4C0 bits 12:0 |

Каналы: `MC0-A 0xE000`, `MC0-B 0xE800`, `MC1-A 0x1E000`, `MC1-B 0x1E800`; базовые поля — 64-битные `TC_PRE`/`TC_SREXITTP` (`size=8`), остальные 32-битные. На проверенной плате ASRock B760M регистры всех четырёх баз читались зеркально; заполненные каналы (`MC0-A`, `MC1-A`) выбраны по SMBIOS `DeviceLocator` вида `Controller0-ChannelA-DIMM1`. Если соответствие по локаторам невозможно, берётся число каналов по числу модулей и выводится предупреждение.

QCLK ratio может меняться между запусками, что подтверждает живое чтение, а не кэш SMBIOS. `ConfiguredClockSpeed` SMBIOS используется только как перекрёстная проверка. Достоверность значений — «средняя»: карта не сверялась с CPU-Z/HWiNFO на этом CPU. Если значение из регистра не совпадает с SMBIOS по частоте, показывается аппаратное значение и предупреждение.

## AMD UMC: экспериментальный read-only адаптер

`AmdUmcAdapter` использует подписанный `AMDFamily17.bin` и только `ioctl_read_smn` (запись SMN/MSR/UMC отсутствует). Включается настройкой `amd_live_experimental` (по умолчанию **False**).

Гейты (fail closed):

- CPU AMD, family `0x17`/`0x19`/`0x1A`, платформа настольная `AM4`/`AM5`, память DDR4/DDR5;
- исключены Threadripper/EPYC/Athlon, APU/мобильные (суффиксы G/GE/GT/H/HX/HS/U, mobile/laptop/APU), несоответствие серии Ryzen платформе;
- активный DDR5 memory P-state должен быть P0; при другом — отказ;
- тип DRAM из `0x50100` (DDR4=0, DDR5=1) обязан совпадать с SMBIOS;
- активный UMC определяется по `0x50DF0[19]==0` и включённому CS; UMC0…UMC11 перебираются, но показывается первый активный с пометкой;
- адреса SMN ограничены allowlist: `0x50000+i*0x100000` + offsets `0x0000–0x001C`, `0x0100`, `0x012C`, `0x0200–0x02E3`, `0x0D6C`, `0x0DF0`;
- чтения выполняются под мьютексом `Global\Access_PCI`; без мьютекса чтение запрещено;
- sanity-проверки: sentinel `0`/`0xFFFFFFFF`, диапазоны частоты (JEDEC-валидатор), tCL/tRCD/tRP/tRAS/tRC/tRFC/tREFI, `tRAS ≥ tRCDRD`, `|tRC−(tRAS+tRP)| ≤ 2`.

Карта (offsets от базы UMC; подробности и источники — в исследовательском отчёте/коде):

| Поле | Offset / биты |
|---|---|
| Clock / Cmd2T / GDM | DDR4: `0x50200[6:0]` ratio (MEMCLK = ratio/3×100 МГц), bit10 Cmd2T, bit11 GDM; DDR5: `0x50200[15:0]` MEMCLK МГц, bit17 Cmd2T, bit18 GDM |
| tCL / tRAS / tRCDRD / tRCDWR | `0x50204[5:0]` / `[14:8]` / `[21:16]` / `[29:24]` |
| tRC / tRP | `0x50208[7:0]` / `[21:16]` |
| tRRD_S / tRRD_L / tRTP | `0x5020C[4:0]` / `[12:8]` / `[28:24]` |
| tFAW | `0x50210[7:0]` (DDR5), `[6:0]` (DDR4) |
| tCWL / tWTR_S / tWTR_L | `0x50214[5:0]` / `[12:8]` / `[22:16]` |
| tWR | `0x50218[7:0]` |
| tRDRD_DD/SD/SC/SCL | `0x50220[3:0]` / `[11:8]` / `[19:16]` / `[29:24]` |
| tWRWR_DD/SD/SC/SCL | `0x50224[3:0]` / `[11:8]` / `[19:16]` / `[29:24]` |
| tRDWR / tWRRD | DDR4 `0x50228[12:8]`, DDR5 `[13:8]` / `[3:0]` |
| tREFI | `0x50230[15:0]` |
| tCKE | `0x50254[28:24]` (DDR4; для DDR5 не применяется) |
| tRFC / tRFC2 | `0x50260+4*CS`: DDR4 `[10:0]`/`[21:11]`, DDR5 `[15:0]`/`[31:16]` |
| tRFCsb | DDR5 `0x502C0+4*CS[10:0]` |
| DramType | `0x50100[2:0]` (0 DDR4, 1 DDR5; прочие коды отклоняются) |
| Memory P-state | `0x50D6C[2:0]` — активный memory P-state (DDR5) |

`tRCD = tRCDRD`; `tRCDWR` и `tCWL` показываются как дополнительные поля. `tCCD_L`/`tCCD_S` намеренно `None`: декодирование AGESA-зависимо и не проверено. Значения помечаются `low` confidence / unverified. **На реальном AMD-оборудовании адаптер не проверялся**; в 0.3.0 доступны только unit-тесты с синтетическими регистрами и инъекцией отказов.

## Мониторинг, WHEA и стабильность

- Stability Test: на время запуска инструмента фоновый поток снимает ACPI thermal zones (PowerShell/CIM), SPD5 hub temperature (через SPD reader) и WHEA-Logger события из System журнала; пишет `test-<id>.metrics.jsonl`. При недоступности WHEA возвращается `None` (отображается «недоступно»), а не ноль.
- Автоматический статус: FAILED при WHEA > 0, если пользователь не выставил статус явно; чистый выход без ручного подтверждения → ABORTED. FAILED/PASS по ручному подтверждению сохраняется, но свидетельства остаются в записи.
- GUI-мониторинг (опция): периодический фоновый опрос, `logs/monitor.jsonl`, уведомления трея по WHEA/порогам, бейдж «Монитор». Во время Stability Test GUI-опрос приостановлен. Без PawnIO/прав администратора используется SMBIOS; SPD-температура недоступна.
- Инструменты стабильности не поставляются. Поиск: сохранённый путь → `PATH` → `Program Files`/`Program Files (x86)`/`%LOCALAPPDATA%\Programs` → `Downloads`/`Desktop`/`Documents` (на один уровень вложенности). Аргументы командной строки не угадываются. MemTest86 — загрузочный, только ручная фиксация результата.

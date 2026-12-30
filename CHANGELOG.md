# Changelog

## 0.3.0 — 2026-12-30

### Added

- **Hardware catalog page** (11th page): read-only CPU catalog (40 CPUs with official Intel ARK/AMD sources), editable memory kit catalog (31 retail kits) and board QVL (51 ASUS ROG rows for 6 boards); bundled records are protected, user copies use `_user` IDs; import/export JSON.
- **CPU catalog and multi-channel platform support**: CPU catalog enriches socket/platform/channels/memory types/JEDEC; platform profiles grew 15 → 24 with LGA1366/LGA2011/LGA2011-3/LGA2066/TR4/sTRX4/sWRX8/sTR5/sWRX90 (3/4/8 channels); engine uses effective channels and 2DPC only beyond channel count. Motherboards 84 → 105.
- **SPD library**: local auto-saved raw dumps with SHA-256 dedupe, search, load, compare, export ZIP, delete; raw dumps are preserved on CRC/decode errors. SPD page tab plus kit/QVL cross-reference hints.
- **Stability evidence**: background ACPI thermal-zone + SPD5 hub temperature samples, WHEA-Logger query, metrics JSONL, max temperatures/WHEA fields in test history; new WHEA events auto-fail a run unless the user explicitly set a status. Unavailable WHEA is reported as unknown, not zero.
- **Post-reboot verification**: `mtco.verification.compare_plan_to_live` and Profiles tab compare frequency/Gear/Command Rate/timings with Live data; unavailable values are explicit.
- **BIOS setup guide**: self-contained printable HTML/PDF with seven manual steps, timings, voltages, warnings and safety notes.
- **Excel reports**: `xlsxwriter` export with Summary/Profiles/Timings/SPD/Notes sheets; full/compact HTML/PDF/print report modes; multi-profile comparison note.
- **Profiles UX**: favorites with ★, search, favorites-only filter persisted in settings, XLSX export button, BIOS guide button, Live comparison tab.
- **Monitoring and tray**: opt-in periodic background refresh, monitor badge, `logs/monitor.jsonl`, WHEA/temperature tray notifications, close-to-tray, monitor thresholds and interval in Settings.
- **Maintenance**: SQLite backup API backups with integrity validation, deferred validated restore on next start with safety copy, redacted diagnostic ZIP, and `python -m mtco.maintenance` CLI.
- **PawnIO integrity and AMD experimental support**: official PawnIO.Modules 0.2.12 `AMDFamily17.bin` bundled; SHA-256 allowlist checked before loading (fallback to verified bundled copy or fail closed). Experimental read-only AMD UMC adapter gated by `amd_live_experimental` (default off): AMD desktop AM4/AM5 only, family 0x17/0x19/0x1A, DDR4/DDR5, no APU/mobile/Threadripper/EPYC, active P-state P0, UMC address allowlist, PCI mutex, sanity checks, low-confidence/unverified source labels.
- **UX**: F5 refresh, Ctrl+F page search, Ctrl+1…9/Ctrl+0 navigation; high-contrast theme; font scale 85–150 %; update status check for the latest public GitHub release (manual download only).
- **CI/packaging**: GitHub Actions workflow for Windows tests; Inno Setup draft; xlsxwriter runtime dependency; monitor/stability tests and broader GUI tests (131 collected; locally 130 passed, 1 skipped due to offscreen tray unavailability).

### Changed

- Version 0.3.0; database schema v2 adds `user_memory_kits`, `user_qvl` and `profiles.is_favorite` with migration.
- Logging file handler is rebound when another data directory is opened in the same process (improves embedded/test behaviour).
- Report generator accepts `mode="full"|"compact"` without breaking existing full-report callers.
- Tests now use a NullEvidenceCollector by default so synthetic tests never call PowerShell/WHEA.

### Known limits / not done

- AMD UMC has **not** been validated on real AMD hardware (environment has only Intel DDR5); experimental and disabled by default. DDR4/DDR3 hardware SPD reads and HEDT real-hardware validation also remain untested.
- QVL is a curated 51-row ASUS ROG subset; kit timings are mostly primary only; CPU/kits/QVL/boards are curated subsets, not exhaustive catalogs.
- No code-signing certificate is available: binaries/installer are unsigned. No automatic updater/downloader is shipped; only manual release check.
- GitHub Actions workflow requires `workflow` token scope to publish; local test suite is the validation source for this release.

## 0.2.0 — 2026-12-30

### Added

- Printing and PDF export for current timing-calculator and optimizer results (A4 print preview via `QPrintPreviewDialog` and ReportLab PDF).
- Calculation inputs section in reports: memory type, target frequency, IC, platform, DIMM/rank topology, goal, Gear/FCLK and manual timing edits.
- Explicit SPD dump export: single-module `.bin` and batch ZIP of all dumps with `manifest.json` (SHA-256, addresses, serials, memory type) and README.
- Hidden `--print-check <file>` QA flag to exercise the packaged Qt print → PDF pipeline.
- Hardware database expansion:
  - DRAM IC: 7 → 31 records (DDR4 19, DDR5 12; Samsung, SK Hynix, Micron, Nanya, CXMT).
  - Motherboards: 5 → 84 records (ASUS 24, MSI 23, Gigabyte 19, ASRock 18).
  - Platform profiles: 9 → 15 (LGA1851, LGA1150/1155/1156, AM3+, FM2+ added).
- `docs/DATABASES.md` with coverage, methodology, sources and limitations.
- 53 tests, including report/print pipeline, SPD dump archive and database coverage checks.

### Changed

- Version bumped to 0.2.0.
- README quick-start and test instructions use repository-relative paths.
- Report generator renders localized calculation inputs in HTML and PDF.
- Fixed data-directory fallback for restricted packaged environments (single non-looping write probe, full `logs`/`exports`/`spd` layout validation).
- Windows distribution now includes documentation and screenshots; build includes `QtPrintSupport`.

## 0.1.0 — 2026-12-29

### Added

- Initial public Windows release: hardware detection, SPD reader/decoder, Intel MCHBAR live timings, DRAM IC and motherboard databases, timing calculator, memory optimizer, profiles, stability-test adapters, reports, 10-tab PySide6 GUI, RU/EN and dark/light themes.
- PawnIO SMBus read-only SPD access with bundled signed modules and license notices.
- PyInstaller one-folder Windows build and initial 34-test suite.

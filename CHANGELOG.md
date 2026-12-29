# Changelog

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

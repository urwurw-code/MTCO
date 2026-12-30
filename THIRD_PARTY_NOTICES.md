# Third-party notices

MTCO source code is licensed under the MIT License (see `LICENSE`).

## PawnIO.Modules 0.2.12 (signed binaries)

The following official signed modules are bundled unmodified in `src/mtco/data/pawnio/`:
`SmbusI801.bin`, `SmbusPIIX4.bin`, `SmbusNCT6793.bin`, `IntelMCHBAR.bin`, `IntelMSR.bin`, `AMDFamily17.bin`.

- Project: https://github.com/namazso/PawnIO.Modules (release `0.2.12`)
- License: GNU Lesser General Public License v2.1 or later (module sources include LGPL-2.1-or-later headers; `COPYING` is included as `src/mtco/data/licenses/LGPL-2.1-PawnIO-Modules.txt`)
- Source availability: the corresponding module sources (`.p` files) are published in the upstream repository at the same release tag.
- Bundled binaries are unmodified copies from the official release archive `release_0_2_12.zip` (SHA-256 verified during preparation: `09698897ce19b92f1043a2e322cfcf0b1fe823e0b576971b178a65244fb0af9d`).
- `AMDFamily17.bin` (10,652 bytes) SHA-256: `dae74615761b78bdf064dfb3e136252ddcc6fc727d88f14738d0e5800d427a91`; MTCO invokes only `ioctl_read_smn` through its read-only wrapper. The SHA-256 allowlist shipped in `src/mtco/data/pawnio_sha256.json` covers all six modules.

The PawnIO kernel driver and `PawnIOLib.dll` are **not** bundled. They are installed separately by the user from the official PawnIO project:

- https://pawnio.eu/ and https://github.com/namazso/PawnIO.Setup
- PawnIO driver/PawnIOLib are distributed under their own licenses (GPL-2.0 with the PawnIO linking exception; see upstream).

This project loads the modules through PawnIO's documented device IOCTL interface, not through the Pawn VM API. No WinRing0 binaries or code are included.

## Python libraries

- **PySide6 / Qt for Python** — LGPL-3.0 (Qt components under their respective licenses). Installed via pip; not vendored in this repository.
- **psutil** — BSD-3-Clause.
- **reportlab** — BSD-style license.
- **xlsxwriter** — BSD-2-Clause; used for native `.xlsx` report export (installed via pip, not vendored).
- **pytest, pytest-qt** — MIT (development only).
- **PyInstaller** — GPL-2.0 with the Bootloader Exception (build tool only).

## Reference documentation and open-source projects consulted

No source code from these projects is included in the runtime; layout facts and hardware behaviour were cross-checked against them and vendor documentation:

- JEDEC DDR3/DDR4/DDR5 SPD/device standards (JESD21-C, JESD400-5, JESD300-5, JESD79-4/5) — proprietary documents; only publicly documented field layouts and timing concepts are used.
- Intel 12th/13th/14th Generation Core datasheets Vol. 2 (MCHBAR register descriptions) and Intel 700-series PCH documentation.
- RAMSPDToolkit (Mozilla Public License 2.0) — DDR5 SPD page handling and CRC/section offsets were cross-checked.
- LibreHardwareMonitor (Mozilla Public License 2.0) — general SPD/live-reader architecture and PawnIO migration reference.
- edlf/DDRXMPEditor, integralfx/DDR4XMPEditor, kubuniuuu's editor (open-source SPD editors) — XMP 2.0/3.0 and EXPO byte layouts were cross-checked.
- Linux kernel `ee1004` / `i2c-i801` / `spd5118` documentation — EE1004 page selection, i801 SMBus behaviour and SPD5118 register map.
- remittor/pyhwinfo JEP106 table — manufacturer ID lookups were cross-checked.
- i2c-tools `decode-dimms` — DDR3/DDR4 SPD field definitions were cross-checked.
- MAUS project (GPL-3.0) — public documentation of the Intel MCHBAR register catalogue and open hardware-monitoring practice was used as a cross-check; the implementation in MTCO is independent and does not include MAUS source code.
- AMD PPR documents (publicly available processor reference material), ZenStates-Core, ZenTimings, `zensmu`, and memtest86plus — cross-checks for the experimental AMD UMC register map and safety gates. The MTCO implementation in `live_memory_reader/amd.py` is independent; any code reuse would require an explicit license review. AMD live values have not been validated by MTCO on real AMD hardware.

## Stability tools

TestMem5, Karhu RAM Test, y-cruncher, HCI MemTest, OCCT and MemTest86 are third-party products, not bundled. Only their names and generic discovery metadata are referenced. Users must obtain them from their respective authors under their own licenses.

## Trademarks

Intel, Core, AMD, Ryzen, DDR3/DDR4/DDR5, Windows are trademarks of their respective owners. This project is not affiliated with or endorsed by any of them.

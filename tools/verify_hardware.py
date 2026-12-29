"""Local, read-only verification of hardware, SPD and Live readers.

Run as administrator on Windows with PawnIO installed for hardware reads.
Without PawnIO/administrator rights the script still reports what SMBIOS can
provide and clearly lists unavailable sources.  It never writes SPD or BIOS.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


def main() -> int:
    from mtco.app_context import AppContext
    from mtco.core.platforms import get_platform
    from mtco.hardware_detection.service import manual_snapshot

    ctx = AppContext.create()
    try:
        print("== Hardware ==")
        hw = ctx.hardware.detect()
        print("CPU:", hw.cpu.vendor, hw.cpu.name, "family/model/stepping:", hw.cpu.family, hw.cpu.model, hw.cpu.stepping)
        print("Generation/platform/IMC:", hw.cpu.generation, "/", hw.cpu.platform, "/", hw.cpu.imc)
        print("Board:", hw.motherboard.vendor, hw.motherboard.model, "chipset:", hw.motherboard.chipset, "source:", hw.motherboard.chipset_source, hw.motherboard.chipset_confidence)
        print("BIOS:", hw.motherboard.bios_version, hw.motherboard.bios_date)
        print("Topology:", hw.topology, "| channels:", hw.channels_populated, "| profile:", hw.platform_profile_id)
        for m in hw.modules:
            print(" DIMM:", m.locator, "|", m.capacity_gib, "GiB |", m.memory_type, "|", m.configured_speed_mts, "MT/s |", m.manufacturer, "| channel:", m.channel)
        print("Warnings:", hw.warnings)

        print("\n== Live Memory Reader ==")
        live = ctx.live_reader.read(hw)
        print("Adapter:", live.adapter, "|", live.adapter_source)
        print("Clock:", live.clock.effective_mts, "MT/s | DCLK", live.clock.dclk_mhz, "MHz |", live.clock.memory_type, "|", live.clock.gear, "| CR", live.clock.command_rate, "| source:", live.clock.source, "| confidence:", live.clock.confidence)
        print("Raw:", live.raw_registers)
        available = [t for t in live.timings if t.value is not None]
        print("Timings available:", len(available), "/", len(live.timings))
        for t in live.timings:
            if t.key in {"tCL", "tRCD", "tRP", "tRAS", "tRFC", "tREFI", "tFAW", "tRRD_S", "tRRD_L", "tCWL", "tRDPRE", "tWRPRE"}:
                print(f" {t.key}={t.value} ({t.source}; {t.confidence}) {t.raw_register}")
        for n in live.notes:
            print(" note:", n)

        print("\n== SPD Reader ==")
        try:
            result = ctx.spd_reader.read_all()
            print("Adapter:", result.adapter, "|", result.controller_identity, "| protection:", result.write_protection, "| duration_ms:", result.duration_ms)
            print("Errors:", result.errors)
            for m in result.modules:
                print(f" SPD 0x{m.smbus_address:02X}: {m.memory_type} | {m.module_manufacturer} | {m.part_number or '(no part number)'} | {m.capacity_gb} GB | ranks {m.rank_count} | DRAM {m.dram_manufacturer} {m.dram_stepping or ''} | temp {m.temperature_c} C")
                print("   XMP/EXPO:", m.xmp_version or "—", m.expo_version or "—", "| CRC:", [c["status"] for c in m.crc_checks])
                for p in m.profiles:
                    print("   ", p.kind, p.name, p.frequency_mts, p.timings, p.voltages)
        except Exception as exc:
            print("SPD hardware read unavailable:", exc)

        print("\n== Optimizer on detected target ==")
        if hw.modules or live.clock.effective_mts:
            base = manual_snapshot(
                {
                    "cpu_vendor": hw.cpu.vendor, "cpu_name": hw.cpu.name,
                    "board_vendor": hw.motherboard.vendor, "board_model": hw.motherboard.model,
                    "chipset": hw.motherboard.chipset, "memory_type": hw.memory_type.value if hw.memory_type.value != "Unknown" else "DDR5",
                    "dimm_count": max(1, len(hw.modules)), "total_slots": hw.motherboard.dimm_slots or len(hw.modules),
                    "ranks_per_dimm": 1, "frequency_mts": live.clock.effective_mts or 6000, "capacity_per_dimm_gib": 16,
                },
                ctx.board_db,
            )
            from mtco.memory_optimizer import MemoryOptimizer
            from mtco.timing_engine import CalculatorRequest

            req = CalculatorRequest(
                memory_type=base.memory_type.value if base.memory_type.value != "Unknown" else "DDR5",
                frequency_mts=int(live.clock.effective_mts or 6000),
                dimm_count=max(1, len(hw.modules)), ranks_per_dimm=1,
                vendor=hw.cpu.vendor, cpu_name=hw.cpu.name, chipset=hw.motherboard.chipset,
                platform_profile_id=hw.platform_profile_id, goal="balanced",
            )
            result = MemoryOptimizer(ctx.calculator).optimize(req, allow_exceed_target=False)
            for p in result.plans:
                print(f" {p.tier:12s} {p.frequency_mts} MT/s tCL={p.timings.get('tCL')} risk={p.risk}({p.risk_score}) valid={len(p.validation)}")
        print("\nVerification is read-only. No SPD/BIOS settings were written.")
        return 0
    finally:
        ctx.close()


if __name__ == "__main__":
    raise SystemExit(main())

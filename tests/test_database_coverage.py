from __future__ import annotations

from collections import Counter

from mtco.core.platforms import load_platforms, match_platform
from mtco.dram_database.repository import validate_ic
from mtco.motherboard_database.repository import validate_board


def test_bundled_hardware_coverage_is_large_and_consistent(app_context):
    platforms = load_platforms()
    boards = app_context.board_db.all()
    ics = app_context.ic_db.all()

    assert len(platforms) >= 15
    assert len(boards) >= 84
    assert len(ics) >= 31

    # No duplicate identifiers; every record passes its own schema validation.
    assert len({p.id for p in platforms}) == len(platforms)
    assert len({b.id for b in boards}) == len(boards)
    assert len({ic.id for ic in ics}) == len(ics)
    assert all(validate_board(board) == [] for board in boards)
    assert all(validate_ic(ic) == [] for ic in ics)

    # Every board points to a real platform profile that accepts its memory.
    platform_ids = {p.id for p in platforms}
    for board in boards:
        assert board.platform_profile in platform_ids, board.id
        profile = next(p for p in platforms if p.id == board.platform_profile)
        assert set(board.memory_types).issubset(set(profile.memory_types)), board.id
        assert board.sources

    # Profiles carry sources and monotonic planning envelopes.
    for profile in platforms:
        assert profile.sources, profile.id
        for memory_type in profile.memory_types:
            safe = profile.safe_freq.get(memory_type, 0)
            typical = profile.typical_freq.get(memory_type, safe)
            extreme = profile.extreme_freq.get(memory_type, typical)
            assert 0 < safe <= typical <= extreme, (profile.id, memory_type)

    vendors = Counter(board.vendor for board in boards)
    assert set(vendors) == {"ASUS", "MSI", "Gigabyte", "ASRock"}
    assert min(vendors.values()) >= 17
    socket_mix = Counter(board.platform_profile for board in boards)
    for profile_id in (
        "intel-lga1851-ddr5", "intel-lga1700-ddr5", "intel-lga1700-ddr4",
        "intel-lga1200-ddr4", "intel-lga1151-ddr4", "intel-lga1150-ddr3",
        "intel-lga1155-ddr3", "amd-am5", "amd-am4",
    ):
        assert socket_mix[profile_id] >= 1, profile_id


def test_new_platform_profiles_match_representative_systems():
    cases = [
        ("Intel", "Intel(R) Core(TM) Ultra 7 265K", "Intel Z890", "DDR5", "intel-lga1851-ddr5"),
        ("Intel", "4th Gen Intel(R) Core(TM) i7-4770K", "Intel Z87", "DDR3", "intel-lga1150-ddr3"),
        ("Intel", "3rd Gen Intel(R) Core(TM) i7-3770K", "Intel Z77", "DDR3", "intel-lga1155-ddr3"),
        ("Intel", "Intel(R) Core(TM) i5-750", "Intel P55", "DDR3", "intel-lga1156-ddr3"),
        ("AMD", "AMD FX-8350 Eight-Core Processor", "AMD 990FX", "DDR3", "amd-am3plus-ddr3"),
        ("AMD", "AMD A10-7850K APU with Radeon R7 Graphics", "AMD A88X", "DDR3", "amd-fm2plus-ddr3"),
    ]
    for vendor, cpu, chipset, memory_type, expected in cases:
        profile = match_platform(vendor, cpu, chipset, memory_type)
        assert profile is not None and profile.id == expected, (cpu, profile.id if profile else None)


def test_new_board_records_match_smbios_style_names(app_context):
    db = app_context.board_db
    cases = [
        ("ASUS", "ROG STRIX Z890-A GAMING WIFI", "DDR5", "asus-rog-strix-z890-a-gaming-wifi"),
        ("MSI", "PRO B760M-A WIFI", "DDR5", "msi-pro-b760m-a-wifi"),
        ("Gigabyte", "B650 AORUS ELITE AX", "DDR5", "gigabyte-b650-aorus-elite-ax"),
        ("ASRock", "Z890 Taichi", "DDR5", "asrock-z890-taichi"),
        ("ASUS", "ROG STRIX B550-F GAMING (WI-FI)", "DDR4", "asus-rog-strix-b550-f-gaming-wifi"),
    ]
    for vendor, model, memory_type, expected in cases:
        board = db.match(vendor, model, memory_type)
        assert board is not None, model
        assert board.id == expected, (model, board.id)
        assert board.chipset and board.dimm_slots

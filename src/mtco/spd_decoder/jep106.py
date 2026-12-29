"""JEDEC JEP106 manufacturer IDs relevant to memory modules and DRAM."""

from __future__ import annotations

# canonical key = (continuation_count << 8) | (last_code & 0x7F)
JEP106: dict[int, str] = {
    0x002C: "Micron",
    0x002D: "SK Hynix",
    0x004E: "Samsung",
    0x006C: "Micronas",
    0x0118: "Kingston",
    0x021E: "Corsair",
    0x027E: "Elpida",
    0x030B: "Nanya",
    0x044B: "ADATA",
    0x044D: "G.Skill",
    0x046F: "Team Group",
    0x051B: "Crucial",
    0x059B: "Crucial (alt. bank)",
    0x0712: "HT Micron",
    0x0746: "Gloway International (HK)",
    0x0813: "Gloway",
    0x094D: "Shenzhen Longsys Electronics",
    0x0968: "Kimtigo Semiconductor",
    0x0B12: "Kingbank",
    0x0B5E: "HANA Micron",
    0x0198: "Kingston (legacy raw id)",
    0x0498: "Patriot Memory",
    0x034E: "Ramaxel Technology",
    0x04CD: "G.Skill (alternate)",
}


def strip_parity_byte(value: int) -> int:
    return int(value) & 0x7F


def decode_id(byte1: int, byte2: int) -> int:
    """Return canonical (continuation << 8) | seven-bit code."""
    return (strip_parity_byte(byte1) << 8) | strip_parity_byte(byte2)


def manufacturer_name(key: int | str, fallback: str = "") -> str:
    if isinstance(key, str):
        text = key.strip().lower()
        if not text:
            return fallback
        try:
            value = int(text, 16) if text.startswith("0x") else int(text)
        except ValueError:
            return fallback
    else:
        value = int(key)
    # A raw 16-bit SMBIOS/JEP106 value already has the parity bits in place.
    canonical = ((value >> 8) & 0x7F) << 8 | (value & 0x7F)
    for candidate in (value, canonical):
        name = JEP106.get(candidate)
        if name:
            return name
    return fallback


def manufacturer_id_text(byte1: int, byte2: int) -> str:
    return f"0x{decode_id(byte1, byte2) & 0xFFFF:04X}"


def manufacturer_from_bytes(byte1: int, byte2: int) -> str:
    key = decode_id(byte1, byte2)
    name = JEP106.get(key)
    return name if name else f"Неизвестный производитель ({manufacturer_id_text(byte1, byte2)})"

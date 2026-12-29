"""Models returned by SPD decoders."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from mtco.core.models import utc_now


@dataclass(slots=True)
class SpdProfile:
    name: str
    kind: str  # JEDEC | XMP | EXPO
    index: int
    version: str = ""
    frequency_mts: int = 0
    timings: dict[str, int] = field(default_factory=dict)
    voltages: dict[str, float] = field(default_factory=dict)
    command_rate: str = ""
    cas_latencies: list[int] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    source_offsets: dict[str, str] = field(default_factory=dict)
    checksum_ok: bool | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class SpdModule:
    raw: bytes = field(default=b"", repr=False)
    size: int = 0
    memory_type: str = "Unknown"
    spd_revision: str = ""
    module_type: str = ""
    module_type_code: int = 0
    module_manufacturer_id: str = ""
    module_manufacturer: str = ""
    manufacturing_location: str = ""
    manufacturing_date: str = ""
    serial_number: str = ""
    part_number: str = ""
    module_revision: str = ""
    dram_manufacturer_id: str = ""
    dram_manufacturer: str = ""
    dram_stepping: str = ""
    dram_revision: str = ""
    capacity_gb: float = 0.0
    capacity_gib: float = 0.0
    rank_count: int | None = None
    rank_mix: str = ""
    device_width: int | None = None
    bus_width: int | None = None
    bus_width_extension: int = 0
    channels: int | None = None
    nominal_voltage_v: float | None = None
    tck_min_ps: float | None = None
    tck_max_ps: float | None = None
    cas_supported: list[int] = field(default_factory=list)
    profiles: list[SpdProfile] = field(default_factory=list)
    crc_checks: list[dict[str, Any]] = field(default_factory=list)
    raw_fields: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    thermal_sensor: bool = False
    temperature_c: float | None = None
    xmp_version: str = ""
    expo_version: str = ""
    package_type: str = ""
    bank_groups: int | None = None
    banks_per_group: int | None = None
    row_bits: int | None = None
    column_bits: int | None = None
    density_gb: float | None = None
    source: str = "file"
    slot: int | None = None
    file_path: str = ""
    smbus_address: int | None = None
    decoded_at: str = field(default_factory=utc_now)
    confidence: str = "medium"

    @property
    def jedec_profiles(self) -> list[SpdProfile]:
        return [p for p in self.profiles if p.kind == "JEDEC"]

    @property
    def xmp_profiles(self) -> list[SpdProfile]:
        return [p for p in self.profiles if p.kind == "XMP"]

    @property
    def expo_profiles(self) -> list[SpdProfile]:
        return [p for p in self.profiles if p.kind == "EXPO"]

    @property
    def base_profile(self) -> SpdProfile | None:
        profiles = self.jedec_profiles
        return profiles[0] if profiles else None

    def to_dict(self, include_raw: bool = True) -> dict[str, Any]:
        data = asdict(self)
        data.pop("raw", None)
        data["profiles"] = [p.to_dict() for p in self.profiles]
        if include_raw:
            data["spd_hex"] = self.raw.hex()
        data["jedec_profiles"] = [p.to_dict() for p in self.jedec_profiles]
        data["xmp_profiles"] = [p.to_dict() for p in self.xmp_profiles]
        data["expo_profiles"] = [p.to_dict() for p in self.expo_profiles]
        return data

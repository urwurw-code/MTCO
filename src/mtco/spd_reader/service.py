"""Read SPD EEPROM contents from installed DIMMs through PawnIO SMBus.

Safety model
------------
* SPD contents are only ever *read*.
* DDR3/DDR4 are identified by a read-only READ_BYTE_DATA command before any
  page selection.  For DDR4, pages are selected through the EE1004 page-select
  pseudo-devices at I2C 0x36/0x37, never by writing the SPD EEPROM itself.
* For DDR5, the module is first identified as an SPD5 hub (MR0 == 0x51).
  Page selection uses the SPD5 hub's volatile MR11 register, normally via
  SMBus PROC_CALL (Intel write-protected path).  A normal byte write to MR11
  is used only on AMD/Nuvoton buses or when the controller explicitly reports
  that SPD write protection is disabled.
* No code path issues an SMBus write to a DDR3/DDR4 SPD data address.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
import zipfile
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from mtco import APP_NAME, __version__
from mtco.core.errors import DriverUnavailableError, HardwareProbeError, SpdReadError, SpdReadErrorWithData
from mtco.core.logging_config import get_logger
from mtco.core.models import utc_now
from mtco.core.settings import SettingsService
from mtco.drivers.pawnio import PawnIOError, PawnIOSmbus
from mtco.spd_decoder import decode_spd
from mtco.spd_decoder.common import crc16_xmodem, u16
from mtco.spd_decoder.models import SpdModule

log = get_logger(__name__)

SPD_BASE_ADDRESS = 0x50
SPD_SLOT_COUNT = 8
SPD5_HUB_ID = 0x51
SPD5_MR11 = 0x0B
SPD5_PAGE_SIZE = 128
SPD5_PAGES = 8


@dataclass(slots=True)
class RawSpdDump:
    """Bytes read from an SPD address even when decode/CRC validation failed."""

    slot: int
    address: int
    data: bytes = field(default=b"", repr=False)
    error: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "slot": self.slot,
            "address": f"0x{self.address:02X}",
            "size": len(self.data),
            "sha256": hashlib.sha256(self.data).hexdigest() if self.data else "",
            "error": self.error,
        }


@dataclass(slots=True)
class SpdReadResult:
    modules: list[SpdModule] = field(default_factory=list)
    raw_dumps: list[RawSpdDump] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    adapter: str = ""
    controller: str = ""
    controller_identity: str = ""
    driver_version: str = ""
    write_protection: bool | None = None
    scanned_at: str = field(default_factory=utc_now)
    duration_ms: int = 0
    probed: list[dict[str, Any]] = field(default_factory=list)
    admin: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "modules": [m.to_dict() for m in self.modules],
            "raw_dumps": [item.to_dict() for item in self.raw_dumps],
            "errors": list(self.errors),
            "adapter": self.adapter,
            "controller": self.controller,
            "controller_identity": self.controller_identity,
            "driver_version": self.driver_version,
            "write_protection": self.write_protection,
            "scanned_at": self.scanned_at,
            "duration_ms": self.duration_ms,
            "probed": self.probed,
            "admin": self.admin,
        }


class SpdReaderService:
    def __init__(self, settings: SettingsService | None = None) -> None:
        self.settings = settings
        self._paths: dict[str, str] = {"dll": "", "modules": ""}
        if settings is not None:
            self._paths["dll"] = str(settings.get("pawnio_dll", "") or "")
            self._paths["modules"] = str(settings.get("pawnio_modules_dir", "") or "")

    def read_all(self) -> SpdReadResult:
        started = time.perf_counter()
        result = SpdReadResult()
        from mtco.drivers.pawnio import is_admin

        result.admin = is_admin()
        smbus = PawnIOSmbus(dll_path=self._paths["dll"], modules_dir=self._paths["modules"])
        try:
            smbus.open()
        except DriverUnavailableError as exc:
            raise DriverUnavailableError(str(exc)) from exc
        try:
            result.adapter = f"PawnIO SMBus / {smbus.controller}"
            result.controller = smbus.controller
            result.controller_identity = smbus.identity.describe() if smbus.identity else ""
            result.write_protection = smbus.write_protection
            result.driver_version = smbus.client.version if smbus.client else ""
            for offset in range(SPD_SLOT_COUNT):
                address = SPD_BASE_ADDRESS + offset
                probe: dict[str, Any] = {"address": f"0x{address:02X}", "slot": offset}
                try:
                    module = self._read_address(smbus, address, offset, result)
                    if module is not None:
                        result.modules.append(module)
                        probe.update({"present": True, "memory_type": module.memory_type, "part_number": module.part_number, "size": module.size})
                    else:
                        probe.update({"present": False, "reason": "no SPD signature"})
                except Exception as exc:
                    raw = getattr(exc, "raw", b"")
                    if raw:
                        result.raw_dumps.append(RawSpdDump(slot=offset, address=address, data=bytes(raw), error=str(exc)))
                    message = f"0x{address:02X}: {exc}"
                    result.errors.append(message)
                    probe.update({"present": False, "reason": str(exc)})
                    log.warning("SPD read at %s failed: %s", hex(address), exc)
                result.probed.append(probe)
        finally:
            smbus.close()
            result.duration_ms = int((time.perf_counter() - started) * 1000)
        if not result.modules and not result.errors:
            result.errors.append("SPD-устройства не найдены по адресам 0x50–0x57. Возможные причины: SMBus занят BIOS, неверная таблица адресов или контроллер не поддерживается.")
        return result

    def _read_address(self, smbus: PawnIOSmbus, address: int, slot: int, result: SpdReadResult) -> SpdModule | None:
        # Read-only identification first; this is critical because the DDR5
        # page-select transaction must never be sent to a DDR3/DDR4 EEPROM.
        first = smbus.try_read_byte_data(address, 0x00)
        if first is None:
            return None
        if first == SPD5_HUB_ID:
            data, temperature = self._read_ddr5(smbus, address)
            module = self._decode_or_carry(data, slot, address)
            module.temperature_c = temperature
            module.thermal_sensor = temperature is not None
            module.source = f"PawnIO SMBus {result.controller}"
            module.raw_fields.insert(0, {"offset": "live", "label": "SPD5 hub MR0", "value": "0x51 (SPD5118-совместимый hub)", "raw": ""})
            return module
        if first == 0x23:
            data = self._read_ddr4(smbus, address, result)
            module = self._decode_or_carry(data, slot, address)
            if len(data) < 512:
                module.warnings.append("Прочитана только страница 0 (256 байт): производитель/part number и XMP могут быть недоступны.")
            module.raw_fields.insert(0, {"offset": "live", "label": "SPD byte 0", "value": "0x23 (DDR4)", "raw": ""})
            return module
        if first == 0x92:
            data = self._read_plain_bytes(smbus, address, 256)
            module = self._decode_or_carry(data, slot, address)
            module.raw_fields.insert(0, {"offset": "live", "label": "SPD byte 0", "value": "0x92 (DDR3)", "raw": ""})
            return module
        if first in (0x30, 0x51, 0xFF):
            # Some SPD5 hubs return an aliased value when read before page reset.
            # Never issue a page-select call unless MR0 explicitly identified a hub.
            return None
        return None

    @staticmethod
    def _decode_or_carry(data: bytes, slot: int, address: int) -> SpdModule:
        try:
            return decode_spd(data, source="hardware", slot=slot, smbus_address=address)
        except Exception as exc:
            raise SpdReadErrorWithData(
                f"SPD прочитан ({len(data)} байт), но декодирование не удалось: {exc}",
                raw=bytes(data),
            ) from exc

    # --------------------------------------------------------------- DDR5 path
    def _select_ddr5_page(self, smbus: PawnIOSmbus, address: int, page: int) -> bool:
        try:
            smbus.proc_call(address, SPD5_MR11, page & 0x07)
            return True
        except PawnIOError as exc:
            log.debug("DDR5 PROC_CALL page select failed at 0x%02X: %s", address, exc)
        allow_write = smbus.controller.startswith("amd") or smbus.controller.startswith("nuvoton") or smbus.write_protection is False
        if allow_write:
            try:
                smbus._write_byte_data_ddr5_page(address, page & 0x07)  # volatile MR11 only
                return True
            except PawnIOError as exc:
                log.warning("DDR5 MR11 page write failed at 0x%02X: %s", address, exc)
        return False

    def _read_ddr5(self, smbus: PawnIOSmbus, address: int) -> tuple[bytes, float | None]:
        with smbus.lock():
            if not self._select_ddr5_page(smbus, address, 0):
                raise SpdReadError(
                    "SPD5 hub найден, но переключение страниц недоступно (SPD write protection / контроллер). "
                    "Чтение остановлено, чтобы не выдать неполный или неверный дамп."
                )
            b0 = smbus.try_read_byte_data(address, 0x80)
            b2 = smbus.try_read_byte_data(address, 0x82)
            if b0 != 0x30 or b2 != 0x12:
                raise SpdReadError(
                    f"SPD5 hub ответил, но сигнатура NVM не совпала (byte0={b0}, byte2={b2}); "
                    "возможно, страница не переключилась."
                )
            data = bytearray()
            for page in range(SPD5_PAGES):
                if page and not self._select_ddr5_page(smbus, address, page):
                    raise SpdReadError(f"Не удалось выбрать страницу {page} SPD5; дамп неполный.")
                for offset in range(SPD5_PAGE_SIZE):
                    value = smbus.try_read_byte_data(address, 0x80 | offset)
                    if value is None:
                        raise SpdReadError(f"Ошибка чтения SPD5 на странице {page}, смещение 0x{offset:02X}.")
                    data.append(value)
            # Restore page 0 and read the hub temperature sensor registers.
            self._select_ddr5_page(smbus, address, 0)
            temperature: float | None = None
            try:
                low = smbus.read_byte_data(address, 0x31)  # MR49
                high = smbus.read_byte_data(address, 0x32)  # MR50
                raw = (low | (high << 8)) >> 2
                if raw & 0x400:
                    raw -= 0x800
                temp = raw / 4.0
                if -40.0 <= temp <= 125.0:
                    temperature = round(temp, 2)
            except PawnIOError:
                temperature = None
        if len(data) != 1024:
            raise SpdReadError(f"Получено {len(data)} байт SPD5 вместо 1024")
        stored = u16(data, 510)
        calculated = crc16_xmodem(data[:510])
        if stored != calculated:
            raise SpdReadErrorWithData(
                f"CRC DDR5 не совпал (в SPD 0x{stored:04X}, расчёт 0x{calculated:04X}); дамп сохранён как сырой, но декодирование отклонено.",
                raw=bytes(data),
            )
        return bytes(data), temperature

    # --------------------------------------------------------------- DDR4 path
    def _read_ddr4(self, smbus: PawnIOSmbus, address: int, result: SpdReadResult) -> bytes:
        with smbus.lock():
            data = self._read_ddr4_window(smbus, address, 0)
            if len(data) >= 2 and data[0] != 0x23:
                raise SpdReadError("Страница 0 DDR4 вернула неожиданную сигнатуру.")
            # EE1004 page selection: write a command byte to pseudo-device
            # 0x36 (page 0) / 0x37 (page 1).  These are not SPD EEPROM addresses.
            try:
                smbus._xfer([0x37, 0, 0x00, 1, 0])  # SMBus BYTE write to EE1004 page-select
                upper = self._read_ddr4_window(smbus, address, 0)
                if len(upper) >= 1 and upper[0] == 0x23:
                    data += upper
                else:
                    result.errors.append(f"0x{address:02X}: страница 1 DDR4 не подтвердила сигнатуру; прочитаны только 256 байт.")
                # Restore page 0 for other software.
                try:
                    smbus._xfer([0x36, 0, 0x00, 1, 0])
                except PawnIOError:
                    pass
            except PawnIOError as exc:
                result.errors.append(
                    f"0x{address:02X}: переключение страниц EE1004 недоступно ({exc}); прочитаны только 256 байт."
                )
        return data

    def _read_ddr4_window(self, smbus: PawnIOSmbus, address: int, page: int) -> bytes:
        data = bytearray()
        try:
            for offset in range(0, 256, 32):
                data.extend(smbus.i2c_block_read(address, offset, 32))
            return bytes(data)
        except (PawnIOError, ValueError) as exc:
            log.debug("I2C block read failed at 0x%02X, falling back to byte reads: %s", address, exc)
        data.clear()
        for offset in range(256):
            data.append(smbus.read_byte_data(address, offset))
        return bytes(data)

    # --------------------------------------------------------------- DDR3 path
    def _read_plain_bytes(self, smbus: PawnIOSmbus, address: int, size: int) -> bytes:
        with smbus.lock():
            data = bytearray()
            try:
                for offset in range(0, size, 32):
                    data.extend(smbus.i2c_block_read(address, offset, 32))
                return bytes(data)
            except (PawnIOError, ValueError):
                pass
            data.clear()
            for offset in range(size):
                data.append(smbus.read_byte_data(address, offset))
            return bytes(data)


def save_spd_bin(module: SpdModule, destination: str | Path) -> Path:
    """Save the raw SPD bytes without modification."""
    if not module.raw:
        raise SpdReadError("В объекте SPD нет исходных байт для сохранения.")
    path = Path(destination)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(module.raw)
    return path


def suggest_spd_dump_name(module: SpdModule, index: int = 0) -> str:
    """Suggest a safe, descriptive ``.bin`` filename for one SPD dump."""
    ident = module.serial_number or module.part_number or module.module_manufacturer or "module"
    parts = ["SPD", module.memory_type or "Unknown", ident]
    if module.smbus_address is not None:
        parts.append(f"0x{module.smbus_address:02X}")
    elif module.slot is not None:
        parts.append(f"slot{module.slot + 1}")
    raw = "_".join(parts)
    clean = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "-", raw)
    clean = re.sub(r"\s+", "_", clean).strip(" ._")
    clean = clean[:110].rstrip(" ._")
    return f"{clean or f'SPD_{index + 1}'}.bin"


def _spd_dump_manifest(modules: list[SpdModule]) -> dict[str, Any]:
    dumped: list[dict[str, Any]] = []
    # A stable, unique zip member name independent of possibly duplicate serials.
    used: set[str] = set()
    for index, module in enumerate(modules):
        name = suggest_spd_dump_name(module, index)
        candidate = f"{index + 1:02d}_{name}"
        stem, suffix = candidate[:-4], ".bin"
        counter = 2
        while candidate.lower() in used:
            candidate = f"{stem}_{counter}{suffix}"
            counter += 1
        used.add(candidate.lower())
        dumped.append(
            {
                "file": candidate,
                "sha256": hashlib.sha256(module.raw).hexdigest(),
                "size": len(module.raw),
                "memory_type": module.memory_type,
                "module_manufacturer": module.module_manufacturer,
                "part_number": module.part_number,
                "serial_number": module.serial_number,
                "capacity_gb": module.capacity_gb,
                "smbus_address": module.smbus_address,
                "slot": module.slot,
                "source": module.source,
                "crc_checks": list(module.crc_checks),
            }
        )
    return {
        "schema": "mtco.spd-dumps/1",
        "application": APP_NAME,
        "version": __version__,
        "exported_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "modules": dumped,
    }


def export_spd_dumps(modules: list[SpdModule], destination: str | Path) -> Path:
    """Save raw SPD dumps for all modules into one ZIP with a manifest.

    The ``.bin`` members are byte-for-byte copies of ``SpdModule.raw``.  The
    manifest records SHA-256 hashes and the non-secret identification data
    needed to match a dump to a slot/module.  It never changes SPD contents.
    """
    usable = [module for module in modules if module.raw]
    if not usable:
        raise SpdReadError("Нет SPD-модулей с исходными байтами для сохранения.")
    path = Path(destination)
    path.parent.mkdir(parents=True, exist_ok=True)
    manifest = _spd_dump_manifest(usable)
    readme = (
        f"{APP_NAME} {__version__} — raw SPD dumps\r\n\r\n"
        "The .bin files are unmodified SPD bytes read/imported by MTCO.\r\n"
        "Use the SPD Reader in MTCO to decode them again. SHA-256 hashes are in manifest.json.\r\n"
        "The archive is a backup of SPD contents; MTCO never writes those bytes back.\r\n"
    )
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for module, entry in zip(usable, manifest["modules"]):
            archive.writestr(entry["file"], module.raw)
        archive.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
        archive.writestr("README.txt", readme)
    return path

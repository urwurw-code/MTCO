"""Minimal safe ctypes client for the signed PawnIO driver.

PawnIO is an optional, separately installed kernel driver.  The application
only loads read-only or narrowly scoped modules from the official
``namazso/PawnIO.Modules`` release.  This module never installs a driver and
never exposes an arbitrary port-I/O or MSR-write method.
"""

from __future__ import annotations

import ctypes
import hashlib
import json
import os
import sys
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator

from mtco.core.config import package_data_dir
from mtco.core.errors import DriverUnavailableError, HardwareProbeError
from mtco.core.logging_config import get_logger

log = get_logger(__name__)

SMBUS_MUTEX_NAME = r"Global\Access_SMBUS.HTP.Method"
PCI_MUTEX_NAME = r"Global\Access_PCI"


def is_admin() -> bool:
    if sys.platform != "win32":
        return False
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:  # pragma: no cover - defensive
        return False


def pawnio_dll_candidates(settings_dll: str = "") -> list[Path]:
    candidates: list[Path] = []
    env = os.environ.get("MTCO_PAWNIO_DLL")
    if env:
        candidates.append(Path(env))
    if settings_dll:
        candidates.append(Path(settings_dll))
    if sys.platform == "win32":
        for env_name in ("ProgramFiles", "ProgramFiles(x86)"):
            root = os.environ.get(env_name)
            if root:
                candidates.append(Path(root) / "PawnIO" / "PawnIOLib.dll")
        system_root = os.environ.get("SystemRoot", r"C:\Windows")
        candidates.append(Path(system_root) / "System32" / "PawnIOLib.dll")
    candidates.append(package_data_dir() / "pawnio" / "PawnIOLib.dll")
    # de-duplicate while preserving order
    seen: set[str] = set()
    result: list[Path] = []
    for candidate in candidates:
        key = str(candidate).lower()
        if key not in seen:
            seen.add(key)
            result.append(candidate)
    return result


def find_pawnio_dll(settings_dll: str = "") -> Path | None:
    for candidate in pawnio_dll_candidates(settings_dll):
        if candidate.is_file():
            return candidate
    return None


def pawnio_module_candidates(settings_dir: str = "") -> list[Path]:
    candidates: list[Path] = []
    env = os.environ.get("MTCO_PAWNIO_MODULES")
    if env:
        candidates.append(Path(env))
    if settings_dir:
        candidates.append(Path(settings_dir))
    if sys.platform == "win32":
        for env_name in ("ProgramFiles", "ProgramFiles(x86)"):
            root = os.environ.get(env_name)
            if root:
                candidates.append(Path(root) / "PawnIO" / "modules")
                candidates.append(Path(root) / "PawnIO")
    candidates.append(package_data_dir() / "pawnio")
    candidates.append(Path(__file__).resolve().parents[3] / "vendor" / "pawnio" / "modules")
    seen: set[str] = set()
    result: list[Path] = []
    for candidate in candidates:
        key = str(candidate).lower()
        if key not in seen:
            seen.add(key)
            result.append(candidate)
    return result


def find_pawnio_module(filename: str, settings_dir: str = "") -> Path | None:
    for directory in pawnio_module_candidates(settings_dir):
        candidate = directory / filename
        if candidate.is_file():
            return candidate
    return None


def module_hash_allowlist() -> dict[str, str]:
    """SHA-256 allowlist shipped with MTCO for the known read-only modules."""
    path = package_data_dir() / "pawnio_sha256.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        modules = data.get("modules") if isinstance(data, dict) else None
        return {str(name): str(digest).lower() for name, digest in (modules or {}).items()}
    except (OSError, ValueError, TypeError) as exc:
        log.warning("PawnIO module hash allowlist unavailable: %s", exc)
        return {}


def verify_module_file(path: Path, filename: str = "") -> tuple[bool, str]:
    """Return (trusted, actual_sha256) for a module file."""
    actual = hashlib.sha256(path.read_bytes()).hexdigest().lower()
    expected = module_hash_allowlist().get(filename or path.name)
    return (expected is None or actual == expected), actual


def _hr_text(hr: int) -> str:
    code = int(hr) & 0xFFFFFFFF
    win32 = code & 0xFFFF
    if win32:
        try:
            return f"0x{code:08X} ({ctypes.FormatError(win32)})"
        except Exception:
            pass
    return f"0x{code:08X}"


@dataclass(frozen=True)
class ControllerIdentity:
    name: str
    io_base: int
    pci_ids: int

    @property
    def vendor_id(self) -> int:
        return self.pci_ids & 0xFFFF

    @property
    def device_id(self) -> int:
        return (self.pci_ids >> 16) & 0xFFFF

    @property
    def subsystem_vendor_id(self) -> int:
        return (self.pci_ids >> 32) & 0xFFFF

    @property
    def subsystem_device_id(self) -> int:
        return (self.pci_ids >> 48) & 0xFFFF

    def describe(self) -> str:
        return (
            f"{self.name} [PCI {self.vendor_id:04X}:{self.device_id:04X}, "
            f"subsystem {self.subsystem_vendor_id:04X}:{self.subsystem_device_id:04X}, IO 0x{self.io_base:X}]"
        )


class PawnIOClient:
    """One opened PawnIO handle with one loaded module."""

    def __init__(
        self,
        module_filename: str,
        *,
        dll_path: str = "",
        modules_dir: str = "",
    ) -> None:
        self.module_filename = module_filename
        self._settings_dll = dll_path
        self._settings_modules = modules_dir
        self._lib: Any = None
        self._handle: Any = None
        self.dll_path: Path | None = None
        self.module_path: Path | None = None
        self.version: str = ""

    @property
    def is_open(self) -> bool:
        return bool(self._handle)

    @staticmethod
    def is_available(settings_dll: str = "") -> bool:
        return sys.platform == "win32" and find_pawnio_dll(settings_dll) is not None

    def open(self) -> "PawnIOClient":
        if sys.platform != "win32":
            raise DriverUnavailableError("PawnIO доступен только в Windows.")
        if self._handle:
            return self
        dll_path = find_pawnio_dll(self._settings_dll)
        if dll_path is None:
            raise DriverUnavailableError(
                "PawnIOLib.dll не найден. Установите подписанный драйвер PawnIO с https://pawnio.eu/ "
                "или укажите путь к PawnIOLib.dll в Settings."
            )
        module_path = find_pawnio_module(self.module_filename, self._settings_modules)
        if module_path is None:
            raise DriverUnavailableError(
                f"Модуль PawnIO {self.module_filename} не найден. "
                "Скачайте официальный release namazso/PawnIO.Modules и укажите папку модулей в Settings."
            )
        blob = module_path.read_bytes()
        trusted, actual = verify_module_file(module_path, self.module_filename)
        if not trusted:
            expected = module_hash_allowlist().get(self.module_filename, "")
            bundled = package_data_dir() / "pawnio" / self.module_filename
            if bundled.is_file():
                bundled_blob = bundled.read_bytes()
                if hashlib.sha256(bundled_blob).hexdigest().lower() == expected:
                    log.warning(
                        "PawnIO module %s hash mismatch (%s); using the verified bundled 0.2.12 copy",
                        self.module_filename, actual,
                    )
                    module_path = bundled
                    blob = bundled_blob
                    trusted = True
            if not trusted:
                raise DriverUnavailableError(
                    f"Нарушена целостность модуля PawnIO {self.module_filename}: SHA-256 {actual} "
                    f"не совпадает с ожидаемым {expected or '—'}. Замените папку модулей официальным "
                    "релизом namazso/PawnIO.Modules 0.2.12."
                )
        try:
            lib = ctypes.WinDLL(str(dll_path), use_last_error=True)
        except OSError as exc:
            raise DriverUnavailableError(f"Не удалось загрузить PawnIOLib.dll: {exc}") from exc
        self._configure(lib)
        version = ctypes.c_ulong()
        hr = lib.pawnio_version(ctypes.byref(version))
        if hr != 0:
            raise DriverUnavailableError(f"PawnIOLib.dll не отвечает: {_hr_text(hr)}")
        self.version = f"{(version.value >> 16) & 0xFF}.{(version.value >> 8) & 0xFF}.{version.value & 0xFF}"
        handle = ctypes.c_void_p()
        hr = lib.pawnio_open(ctypes.byref(handle))
        if hr != 0:
            if (int(hr) & 0xFFFFFFFF) == 0x80070005:
                raise DriverUnavailableError(
                    "PawnIO отказано в доступе. Запустите программу от имени администратора; "
                    "драйвер PawnIO должен быть установлен."
                )
            raise DriverUnavailableError(
                f"Не удалось открыть устройство PawnIO ({_hr_text(hr)}). "
                "Проверьте, что драйвер установлен и запущен, а программа запущена от администратора."
            )
        buffer = ctypes.create_string_buffer(blob)
        hr = lib.pawnio_load(handle, ctypes.cast(buffer, ctypes.c_void_p), len(blob))
        if hr != 0:
            try:
                lib.pawnio_close(handle)
            except Exception:
                pass
            raise DriverUnavailableError(
                f"Модуль {self.module_filename} отклонён драйвером ({_hr_text(hr)}). "
                "Возможно, он не поддерживает этот чипсет/процессор или версия модуля несовместима."
            )
        self._lib, self._handle = lib, handle
        self.dll_path, self.module_path = dll_path, module_path
        return self

    @staticmethod
    def _configure(lib: Any) -> None:
        lib.pawnio_version.argtypes = [ctypes.POINTER(ctypes.c_ulong)]
        lib.pawnio_version.restype = ctypes.c_long
        lib.pawnio_open.argtypes = [ctypes.POINTER(ctypes.c_void_p)]
        lib.pawnio_open.restype = ctypes.c_long
        lib.pawnio_load.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t]
        lib.pawnio_load.restype = ctypes.c_long
        lib.pawnio_execute.argtypes = [
            ctypes.c_void_p, ctypes.c_char_p,
            ctypes.POINTER(ctypes.c_uint64), ctypes.c_size_t,
            ctypes.POINTER(ctypes.c_uint64), ctypes.c_size_t,
            ctypes.POINTER(ctypes.c_size_t),
        ]
        lib.pawnio_execute.restype = ctypes.c_long
        lib.pawnio_close.argtypes = [ctypes.c_void_p]
        lib.pawnio_close.restype = ctypes.c_long

    def execute(self, function: str, inputs: list[int] | tuple[int, ...], out_count: int) -> list[int]:
        """Execute a module function, raising on a non-zero HRESULT."""
        if not self._handle or self._lib is None:
            raise PawnIOError("PawnIO handle is not open")
        in_values = list(inputs) if inputs else [0]
        in_array = (ctypes.c_uint64 * len(in_values))(*[int(v) & 0xFFFFFFFFFFFFFFFF for v in in_values])
        out_array = (ctypes.c_uint64 * max(1, out_count))()
        returned = ctypes.c_size_t()
        hr = self._lib.pawnio_execute(
            self._handle, function.encode("ascii"), in_array, len(in_values),
            out_array, max(1, out_count), ctypes.byref(returned),
        )
        if hr != 0:
            raise PawnIOError(f"{function}: {_hr_text(hr)}")
        return [int(out_array[i]) for i in range(min(returned.value, out_count))]

    def close(self) -> None:
        if self._handle and self._lib is not None:
            try:
                self._lib.pawnio_close(self._handle)
            except Exception:
                pass
        self._handle = None
        self._lib = None

    def __enter__(self) -> "PawnIOClient":
        return self.open()

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()


class PawnIOError(HardwareProbeError):
    """A PawnIO ioctl/module execution failed."""


class SmbusError(PawnIOError):
    """An SMBus transaction failed or returned an invalid response."""


class SmnError(PawnIOError):
    """An SMN transaction failed or an address was outside the allowlist."""


class PawnIOSmbus:
    """SMBus controller abstraction over PawnIO's i801/PIIX4/NCT6793 modules."""

    def __init__(self, *, dll_path: str = "", modules_dir: str = "") -> None:
        self._settings_dll = dll_path
        self._settings_modules = modules_dir
        self.client: PawnIOClient | None = None
        self.identity: ControllerIdentity | None = None
        self.controller: str = ""
        self.write_protection: bool | None = None
        self.mutex_handle: Any = None
        self._mutex_acquired = False

    @property
    def is_open(self) -> bool:
        return self.client is not None and self.client.is_open

    def open(self) -> "PawnIOSmbus":
        if self.is_open:
            return self
        candidates: list[tuple[str, str, int | None]] = [
            ("intel-i801", "SmbusI801.bin", None),
            ("amd-piix4", "SmbusPIIX4.bin", 0),
            ("amd-piix4-port1", "SmbusPIIX4.bin", 1),
            ("nuvoton-nct6793", "SmbusNCT6793.bin", None),
        ]
        errors: list[str] = []
        for controller, module, port in candidates:
            if find_pawnio_module(module, self._settings_modules) is None:
                continue
            client = PawnIOClient(module, dll_path=self._settings_dll, modules_dir=self._settings_modules)
            try:
                client.open()
                if port is not None:
                    client.execute("ioctl_piix4_port_sel", [port], 1)
                out = client.execute("ioctl_identity", [0], 3)
                if len(out) < 3:
                    raise SmbusError("ioctl_identity вернул неполный ответ")
                name = bytes((out[0] >> (8 * i)) & 0xFF for i in range(8)).split(b"\x00", 1)[0].decode("ascii", "replace")
                identity = ControllerIdentity(name=name or module, io_base=out[1], pci_ids=out[2])
            except Exception as exc:
                errors.append(f"{module}: {exc}")
                client.close()
                continue
            self.client, self.identity, self.controller = client, identity, controller
            try:
                protection = client.execute("ioctl_write_protection", [0], 1)
                self.write_protection = bool(protection and (protection[0] & 1))
            except Exception:
                self.write_protection = None
            log.info("PawnIO SMBus ready: %s (%s), SPD write protection=%s", identity.describe(), controller, self.write_protection)
            return self
        if not errors:
            raise DriverUnavailableError(
                "Модули SMBus PawnIO не найдены. Установите официальный release namazso/PawnIO.Modules "
                "и укажите папку модулей в Settings."
            )
        raise DriverUnavailableError(
            "Ни один модуль SMBus PawnIO не смог инициализироваться. "
            + " | ".join(errors[:3])
        )

    def close(self) -> None:
        self._release_mutex(force=True)
        if self.client is not None:
            self.client.close()
        self.client = None
        self.identity = None
        self.controller = ""

    def __enter__(self) -> "PawnIOSmbus":
        return self.open()

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()

    # ------------------------------------------------------------------ mutex
    def _ensure_mutex(self) -> None:
        if self.mutex_handle or sys.platform != "win32":
            return
        try:
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
            kernel32.CreateMutexW.restype = ctypes.c_void_p
            self.mutex_handle = kernel32.CreateMutexW(None, False, SMBUS_MUTEX_NAME)
        except Exception as exc:
            log.debug("Shared SMBus mutex unavailable: %s", exc)
            self.mutex_handle = None

    @contextmanager
    def lock(self) -> Iterator[None]:
        """Serialise a whole transaction sequence against other PawnIO SMBus users."""
        self._ensure_mutex()
        acquired = False
        if self.mutex_handle:
            try:
                kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
                kernel32.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
                kernel32.WaitForSingleObject.restype = ctypes.c_uint32
                kernel32.ReleaseMutex.argtypes = [ctypes.c_void_p]
                result = kernel32.WaitForSingleObject(self.mutex_handle, 5000)
                acquired = result in (0x00000000, 0x00000080)  # object / abandoned
                self._mutex_acquired = acquired
            except Exception as exc:
                log.debug("WaitForSingleObject failed: %s", exc)
        try:
            yield
        finally:
            if acquired:
                self._release_mutex()

    def _release_mutex(self, force: bool = False) -> None:
        if self._mutex_acquired and self.mutex_handle and sys.platform == "win32":
            try:
                kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
                kernel32.ReleaseMutex.argtypes = [ctypes.c_void_p]
                kernel32.ReleaseMutex(self.mutex_handle)
            except Exception:
                pass
        self._mutex_acquired = False

    # ------------------------------------------------------------ SMBus calls
    def _xfer(self, values: list[int], out_count: int = 5) -> list[int]:
        if not self.is_open:
            raise SmbusError("SMBus не открыт")
        assert self.client is not None
        return self.client.execute("ioctl_smbus_xfer", values, out_count)

    def read_byte_data(self, address: int, command: int) -> int:
        """SMBus READ_BYTE_DATA; returns None on NACK via :meth:`try_read_byte_data`."""
        out = self._xfer([address & 0x7F, 1, command & 0xFF, 2, 0])
        if not out:
            raise SmbusError("Пустой ответ SMBus READ_BYTE_DATA")
        return out[0] & 0xFF

    def try_read_byte_data(self, address: int, command: int) -> int | None:
        try:
            return self.read_byte_data(address, command)
        except PawnIOError:
            return None

    def read_word_data(self, address: int, command: int) -> int:
        out = self._xfer([address & 0x7F, 1, command & 0xFF, 3, 0])
        if not out:
            raise SmbusError("Пустой ответ SMBus READ_WORD_DATA")
        return out[0] & 0xFFFF

    def proc_call(self, address: int, command: int, value: int) -> int:
        out = self._xfer([address & 0x7F, 1, command & 0xFF, 4, value & 0xFFFF])
        return (out[0] & 0xFFFF) if out else 0

    def _write_byte_data_ddr5_page(self, address: int, page: int) -> None:
        # Writes ONLY the volatile page-pointer register MR11 of an SPD5 hub.
        # Never called for DDR3/DDR4 SPD EEPROM addresses.
        self._xfer([address & 0x7F, 0, 0x0B, 2, page & 0x07])

    def i2c_block_read(self, address: int, command: int, length: int) -> bytes:
        """SMBus I2C block read, chunked to the 32-byte SMBus maximum."""
        if not 1 <= length <= 32:
            raise ValueError("I2C block read length must be 1..32")
        out = self._xfer([address & 0x7F, 1, command & 0xFF, 8, length])
        if not out:
            raise SmbusError("Пустой ответ SMBus I2C block read")
        returned = int(out[0]) & 0xFF
        # PawnIO packs the returned i2c_smbus_data bytes into out[1..4] (little-endian).
        packed = b"".join(int(value).to_bytes(8, "little") for value in out[1:5])
        data = packed[: min(returned, len(packed))]
        if len(data) < length:
            raise SmbusError(f"I2C block read вернул {len(data)} из {length} байт")
        return data[:length]


# UMC SMN blocks: UMCi = 0x50000 + i*0x100000.  Only documented UMC fields
# are reachable; ioctl_read_smn itself accepts any SMN address, so the
# allowlist is enforced here instead of trusting the kernel module.
UMC_SMN_BASE = 0x50000
UMC_SMN_STRIDE = 0x100000
UMC_SMN_MAX_CONTROLLERS = 12
_UMC_ALLOWED_RANGES = (
    (0x0000, 0x001C),  # CS enable registers for CS0..3 (primary/secondary)
    (0x0100, 0x0100),  # DramType / ECC
    (0x012C, 0x012C),  # refresh control (informational)
    (0x0200, 0x02E3),  # UMC timing block
    (0x0D6C, 0x0D6C),  # active memory P-state (DDR5)
    (0x0DF0, 0x0DF0),  # DdrMaxRate / channel state
)


def is_allowed_umc_smn(address: int) -> bool:
    value = int(address)
    for index in range(UMC_SMN_MAX_CONTROLLERS):
        base = UMC_SMN_BASE + index * UMC_SMN_STRIDE
        if base <= value < base + 0x1000:
            sub = value - base
            return any(low <= sub <= high for low, high in _UMC_ALLOWED_RANGES)
    return False


class PawnIOSmn:
    """Read-only SMN access through the signed AMDFamily17 module.

    The module's ``ioctl_read_smn`` is the only function ever invoked.  The
    public helper deliberately has no SMN-write or MSR-write method.
    """

    MODULE_FILENAME = "AMDFamily17.bin"

    def __init__(self, *, dll_path: str = "", modules_dir: str = "") -> None:
        self._settings_dll = dll_path
        self._settings_modules = modules_dir
        self.client: PawnIOClient | None = None
        self.mutex_handle: Any = None
        self._mutex_acquired = False

    @property
    def is_open(self) -> bool:
        return self.client is not None and self.client.is_open

    def open(self) -> "PawnIOSmn":
        if sys.platform != "win32":
            raise DriverUnavailableError("PawnIO доступен только в Windows.")
        if self.client is None:
            client = PawnIOClient(
                self.MODULE_FILENAME, dll_path=self._settings_dll, modules_dir=self._settings_modules,
            )
            client.open()
            self.client = client
        return self

    def close(self) -> None:
        self._release_mutex(force=True)
        if self.client is not None:
            self.client.close()
        self.client = None

    def __enter__(self) -> "PawnIOSmn":
        return self.open()

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()

    def _ensure_mutex(self) -> None:
        if self.mutex_handle or sys.platform != "win32":
            return
        try:
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
            kernel32.CreateMutexW.restype = ctypes.c_void_p
            self.mutex_handle = kernel32.CreateMutexW(None, False, PCI_MUTEX_NAME)
        except Exception as exc:
            log.debug("Shared PCI mutex unavailable: %s", exc)
            self.mutex_handle = None

    @contextmanager
    def lock(self) -> Iterator[None]:
        self._ensure_mutex()
        if not self.mutex_handle:
            raise SmnError(
                "Не удалось открыть общий мьютекс PCI (Global\\Access_PCI); чтение SMN остановлено."
            )
        acquired = False
        try:
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
            kernel32.WaitForSingleObject.restype = ctypes.c_uint32
            kernel32.ReleaseMutex.argtypes = [ctypes.c_void_p]
            result = kernel32.WaitForSingleObject(self.mutex_handle, 5000)
            acquired = result in (0x00000000, 0x00000080)
            self._mutex_acquired = acquired
        except Exception as exc:
            log.debug("WaitForSingleObject (PCI mutex) failed: %s", exc)
        if not acquired:
            raise SmnError(
                "Не удалось получить мьютекс PCI (Global\\Access_PCI) за 5 с; чтение SMN остановлено."
            )
        try:
            yield
        finally:
            if acquired:
                self._release_mutex()

    def _release_mutex(self, force: bool = False) -> None:
        if self._mutex_acquired and self.mutex_handle and sys.platform == "win32":
            try:
                kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
                kernel32.ReleaseMutex.argtypes = [ctypes.c_void_p]
                kernel32.ReleaseMutex(self.mutex_handle)
            except Exception:
                pass
        self._mutex_acquired = False

    def read_smn(self, address: int) -> int:
        """Read one allowlisted UMC SMN dword (never arbitrary SMN)."""
        if not is_allowed_umc_smn(address):
            raise SmnError(f"SMN-адрес 0x{int(address):X} вне разрешённого UMC-блока MTCO.")
        if not self._mutex_acquired:
            raise SmnError("Чтение SMN запрещено без удерживаемого мьютекса Global\\Access_PCI.")
        if self.client is None or not self.client.is_open:
            raise SmnError("SMN не открыт")
        values = self.client.execute("ioctl_read_smn", [int(address)], 1)
        if len(values) != 1:
            raise SmnError(f"ioctl_read_smn вернул {len(values)} значений вместо 1")
        return int(values[0]) & 0xFFFFFFFF


def driver_status(settings_dll: str = "", modules_dir: str = "") -> dict[str, Any]:
    """Read-only availability summary for the GUI."""
    dll = find_pawnio_dll(settings_dll)
    names = (
        "SmbusI801.bin", "SmbusPIIX4.bin", "SmbusNCT6793.bin", "IntelMCHBAR.bin",
        "IntelMSR.bin", "AMDFamily17.bin",
    )
    modules: dict[str, bool] = {}
    integrity: dict[str, bool] = {}
    for name in names:
        path = find_pawnio_module(name, modules_dir)
        modules[name] = path is not None
        if path is not None:
            try:
                integrity[name] = verify_module_file(path, name)[0]
            except OSError:
                integrity[name] = False
    return {
        "platform": sys.platform,
        "admin": is_admin(),
        "dll": str(dll) if dll else "",
        "dll_found": dll is not None,
        "modules": modules,
        "module_integrity": integrity,
        "module_allowlist_release": "0.2.12",
        "version": "",
        "hint": (
            "PawnIO установлен. Для чтения SPD/live-таймингов запустите программу от имени администратора."
            if dll and sys.platform == "win32" and not is_admin()
            else ("PawnIO установлен." if dll else "PawnIO не установлен: аппаратное чтение SPD недоступно, но импорт BIN/расчёты работают.")
        ),
    }

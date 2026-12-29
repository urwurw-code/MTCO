"""Windows hardware probes via CIM/WMI (PowerShell) and the CPU registry key."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from typing import Any

from mtco.core.logging_config import get_logger

log = get_logger(__name__)

_CIM_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
try { [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false) } catch {}
$result = [ordered]@{}
$result['computer'] = @(Get-CimInstance Win32_ComputerSystem | Select-Object Manufacturer, Model, TotalPhysicalMemory)
$result['baseboard'] = @(Get-CimInstance Win32_BaseBoard | Select-Object Manufacturer, Product, Version, SerialNumber)
$result['bios'] = @(Get-CimInstance Win32_BIOS | Select-Object Manufacturer, SMBIOSBIOSVersion, Version, ReleaseDate)
$result['processors'] = @(Get-CimInstance Win32_Processor | Select-Object Name, Manufacturer, NumberOfCores, NumberOfLogicalProcessors, MaxClockSpeed)
$result['memory'] = @(Get-CimInstance Win32_PhysicalMemory | Select-Object DeviceLocator, BankLabel, Capacity, Speed, ConfiguredClockSpeed, ConfiguredVoltage, SMBIOSMemoryType, MemoryType, FormFactor, DataWidth, TotalWidth, Manufacturer, PartNumber, SerialNumber, MinVoltage, MaxVoltage)
$result['memory_array'] = @(Get-CimInstance Win32_PhysicalMemoryArray | Select-Object MemoryDevices, MaxCapacity, Use)
$result['os'] = @(Get-CimInstance Win32_OperatingSystem | Select-Object Caption, Version, BuildNumber)
$result | ConvertTo-Json -Depth 6 -Compress
"""


def _powershell() -> str:
    for candidate in ("powershell.exe", "powershell", "pwsh.exe", "pwsh"):
        path = shutil.which(candidate)
        if path:
            return path
    if sys.platform == "win32":
        system_root = os.environ.get("SystemRoot", r"C:\Windows")
        candidate = os.path.join(system_root, "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
        if os.path.exists(candidate):
            return candidate
    raise FileNotFoundError("PowerShell не найден; CIM/WMI-опрос недоступен")


def query_windows_hardware(timeout: float = 40.0) -> dict[str, Any]:
    """Run read-only CIM queries in a child PowerShell process.

    A child process is intentional: slow or broken WMI providers cannot block
    the GUI thread and are bounded by ``timeout``.  No hardware settings are
    changed by this script.
    """
    if sys.platform != "win32":
        raise RuntimeError("CIM/WMI доступен только в Windows")
    executable = _powershell()
    startupinfo = None
    creationflags = 0
    if hasattr(subprocess, "STARTUPINFO"):
        startupinfo = subprocess.STARTUPINFO()
        startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        completed = subprocess.run(
            [executable, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", _CIM_SCRIPT],
            capture_output=True,
            text=True,
            encoding="utf-8-sig",
            errors="replace",
            timeout=timeout,
            startupinfo=startupinfo,
            creationflags=creationflags,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise TimeoutError("Опрос CIM/WMI не уложился в отведённое время") from exc
    except OSError as exc:
        raise RuntimeError(f"Не удалось запустить PowerShell: {exc}") from exc
    if completed.returncode != 0:
        message = (completed.stderr or completed.stdout or "").strip()
        # PowerShell 5 can print harmless progress/CLIXML noise before the error.
        tail = message[-600:]
        raise RuntimeError(f"CIM/WMI опрос завершился с кодом {completed.returncode}: {tail}")
    text = (completed.stdout or "").strip()
    if not text:
        raise RuntimeError("CIM/WMI вернул пустой ответ")
    # Be tolerant of a leading BOM or warning line.
    start = text.find("{")
    if start > 0:
        text = text[start:]
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise RuntimeError(f"Не удалось разобрать JSON от CIM/WMI: {text[:200]}") from exc
    return data if isinstance(data, dict) else {}


def read_cpu_registry() -> dict[str, Any]:
    """Read CPU identification values from the registry (Windows only)."""
    if sys.platform != "win32":
        return {}
    try:
        import winreg  # type: ignore[import-not-found]
    except ImportError:
        return {}
    values = ("ProcessorNameString", "VendorIdentifier", "Identifier", "FeatureSet", "~MHz", "Update Revision", "Previous Update Revision")
    result: dict[str, Any] = {}
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
            for name in values:
                try:
                    value, _kind = winreg.QueryValueEx(key, name)
                except OSError:
                    continue
                if isinstance(value, bytes):
                    value = value.hex()
                result[name] = value
    except OSError as exc:
        log.debug("CPU registry read failed: %s", exc)
    return result


def first_row(data: dict[str, Any] | None, key: str) -> dict[str, Any]:
    if not data:
        return {}
    value = data.get(key)
    if isinstance(value, list):
        return value[0] if value and isinstance(value[0], dict) else {}
    if isinstance(value, dict):
        return value
    return {}


def rows(data: dict[str, Any] | None, key: str) -> list[dict[str, Any]]:
    if not data:
        return []
    value = data.get(key)
    if isinstance(value, list):
        return [item for item in value if isinstance(item, dict)]
    if isinstance(value, dict):
        return [value]
    return []

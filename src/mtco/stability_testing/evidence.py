"""Background evidence collection for stability runs.

Collects optional ACPI thermal-zone temperatures, SPD hub temperatures and
WHEA-Logger events.  Everything is read-only; failures simply mean that a
metric is unavailable and are never converted into a false PASS.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from dataclasses import asdict, dataclass
from typing import Any, Callable

from mtco.core.logging_config import get_logger

log = get_logger(__name__)


@dataclass(slots=True)
class TemperatureSample:
    ts: float
    iso: str
    cpu_c: float | None = None
    spd_c: float | None = None
    note: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _powershell() -> str:
    for name in ("powershell.exe", "powershell", "pwsh.exe", "pwsh"):
        found = shutil.which(name)
        if found:
            return found
    if sys.platform == "win32":
        candidate = os.path.join(
            os.environ.get("SystemRoot", r"C:\Windows"),
            "System32", "WindowsPowerShell", "v1.0", "powershell.exe",
        )
        if os.path.exists(candidate):
            return candidate
    raise FileNotFoundError("PowerShell не найден")


def _run_ps(script: str, timeout: float = 20.0) -> str:
    if sys.platform != "win32":
        raise RuntimeError("Windows-only probe")
    startupinfo = None
    flags = 0
    if hasattr(subprocess, "STARTUPINFO"):
        startupinfo = subprocess.STARTUPINFO()
        startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        flags |= getattr(subprocess, "CREATE_NO_WINDOW", 0)
    completed = subprocess.run(
        [_powershell(), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", script],
        capture_output=True, text=True, encoding="utf-8-sig", errors="replace",
        timeout=timeout, startupinfo=startupinfo, creationflags=flags, check=False,
    )
    if completed.returncode != 0:
        raise RuntimeError((completed.stderr or completed.stdout or "").strip()[-400:])
    return (completed.stdout or "").strip()


def _parse_json(text: str) -> Any:
    start = text.find("{")
    if start < 0:
        raise ValueError("PowerShell output contains no JSON object")
    return json.loads(text[start:])


class StabilityEvidenceCollector:
    """Read-only temperature/WHEA evidence provider with injectable SPD source."""

    def __init__(
        self,
        spd_temp_provider: Callable[[], float | None] | None = None,
        *,
        provide_whea: bool = True,
        provide_acpi_temp: bool = True,
    ) -> None:
        self._spd_temp_provider = spd_temp_provider
        self.provide_whea = bool(provide_whea)
        self.provide_acpi_temp = bool(provide_acpi_temp)

    # ----------------------------------------------------------- temperatures
    def _read_cpu_temp(self) -> float | None:
        if not self.provide_acpi_temp:
            return None
        script = (
            "$ErrorActionPreference='SilentlyContinue';"
            "$values=@(Get-CimInstance -Namespace root/wmi -ClassName MSAcpi_ThermalZoneTemperature "
            "-ErrorAction SilentlyContinue | ForEach-Object { ([double]$_.CurrentTemperature / 10.0) - 273.15 });"
            "if($values.Count -eq 0){ '{\"cpu_c\":null}' } else { "
            "$max=($values | Measure-Object -Maximum).Maximum; "
            "@{cpu_c=[math]::Round($max,2)} | ConvertTo-Json -Compress }"
        )
        try:
            data = _parse_json(_run_ps(script, timeout=15.0))
            value = data.get("cpu_c") if isinstance(data, dict) else None
            return float(value) if value is not None else None
        except Exception as exc:
            log.debug("ACPI temperature probe unavailable: %s", exc)
            return None

    def _read_spd_temp(self) -> float | None:
        if self._spd_temp_provider is None:
            return None
        try:
            value = self._spd_temp_provider()
            return float(value) if value is not None else None
        except Exception as exc:
            log.debug("SPD temperature sampling unavailable: %s", exc)
            return None

    def read_cpu_temp(self) -> float | None:
        """Public read-only ACPI thermal-zone probe used by the GUI monitor."""
        return self._read_cpu_temp()

    def sample_temperatures(self) -> TemperatureSample:
        cpu = self._read_cpu_temp()
        spd = self._read_spd_temp()
        notes: list[str] = []
        if self.provide_acpi_temp and cpu is None:
            notes.append("ACPI thermal zone unavailable")
        if self._spd_temp_provider is not None and spd is None:
            notes.append("SPD hub temperature unavailable")
        return TemperatureSample(
            ts=time.time(),
            iso=time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            cpu_c=cpu, spd_c=spd, note="; ".join(notes),
        )

    # ---------------------------------------------------------------- WHEA
    def whea_errors_since(self, started_ts: float) -> tuple[int | None, list[dict[str, Any]]]:
        """Return (count, events) for WHEA-Logger since ``started_ts``.

        ``count=None`` means the event log could not be queried; callers must
        show that as unavailable instead of reporting zero.
        """
        if not self.provide_whea:
            return None, []
        script = (
            "$ErrorActionPreference='SilentlyContinue';"
            f"$start=[DateTimeOffset]::FromUnixTimeSeconds({int(started_ts)}).LocalDateTime;"
            "$ok=$true; $events=@(); try { $events=@(Get-WinEvent -FilterHashtable @{"
            "LogName='System';ProviderName='Microsoft-Windows-WHEA-Logger';StartTime=$start"
            "} -ErrorAction Stop) } catch { "
            "if($_.FullyQualifiedErrorId -notmatch 'NoMatchingEventsFound' -and "
            "$_.Exception.Message -notmatch 'No events were found'){ $ok=$false } };"
            "$items=@($events | Select-Object -First 20 | ForEach-Object { @{ "
            "time=$_.TimeCreated.ToString('o'); id=$_.Id; level=$_.LevelDisplayName; "
            "message=(($_.Message -replace '\\s+',' ').Substring(0,[math]::Min(300,(($_.Message -replace '\\s+',' ').Length)))) } });"
            "if(-not $ok){ '{\"count\":null,\"events\":[]}' } else { "
            "@{count=$events.Count; events=$items} | ConvertTo-Json -Depth 5 -Compress }"
        )
        try:
            data = _parse_json(_run_ps(script, timeout=20.0))
            if not isinstance(data, dict):
                return None, []
            events = data.get("events") or []
            if isinstance(events, dict):
                events = [events]
            raw_count = data.get("count")
            if raw_count is None:
                return None, []
            return int(raw_count), list(events)
        except Exception as exc:
            log.debug("WHEA event probe unavailable: %s", exc)
            return None, []


class NullEvidenceCollector:
    """Test/CLI collector that deliberately reports no environmental evidence."""

    provide_whea = False
    provide_acpi_temp = False

    def sample_temperatures(self) -> TemperatureSample:
        return TemperatureSample(ts=time.time(), iso=time.strftime("%Y-%m-%dT%H:%M:%S%z"), note="disabled")

    def read_cpu_temp(self) -> float | None:
        return None

    def whea_errors_since(self, started_ts: float) -> tuple[int | None, list[dict[str, Any]]]:
        return None, []

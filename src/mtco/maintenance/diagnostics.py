"""Create a privacy-aware diagnostic ZIP bundle for bug reports.

The bundle contains application/platform metadata, selected settings, PawnIO
module integrity status, database integrity/counts, catalog counts, optional
hardware/live summaries and recent logs.  It never includes the database file,
SPD raw dumps or credentials.  Serial numbers and Windows user-profile names
are redacted from every text artifact.
"""

from __future__ import annotations

import json
import os
import platform
import re
import sys
import zipfile
from pathlib import Path
from typing import Any

from mtco import APP_NAME, __version__
from mtco.core.logging_config import get_logger
from mtco.core.models import utc_now

log = get_logger(__name__)

_SCHEMA = "mtco.diagnostics/1"
_USER_PATH_RE = re.compile(r"([A-Za-z]:\\Users\\)([^\\\s\"']+)", re.IGNORECASE)
_TOKEN_RE = re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{12,}\b|\bgithub_pat_[A-Za-z0-9_]{20,}\b")
_SERIAL_JSON_RE = re.compile(r'(?i)("serial(?:_number|number)?"\s*:\s*")([^"]*)(")')
_SERIAL_TEXT_RE = re.compile(r"(?i)\b(Serial(?:Number| Number)?\s*[:=]\s*)([^\s,;\"']{3,})")


def redact_text(text: str, serials: list[str] | tuple[str, ...] = ()) -> str:
    """Remove known serial numbers, user-profile names and common tokens."""
    result = str(text or "")
    for serial in sorted({str(item) for item in serials if item and len(str(item).strip()) >= 3}, key=len, reverse=True):
        result = result.replace(serial, "[REDACTED-SERIAL]")
    result = _SERIAL_JSON_RE.sub(r"\1[REDACTED-SERIAL]\3", result)
    result = _SERIAL_TEXT_RE.sub(r"\1[REDACTED-SERIAL]", result)
    result = _USER_PATH_RE.sub(r"\1<user>", result)
    result = _TOKEN_RE.sub("[REDACTED-TOKEN]", result)
    return result


def _collect_serials(value: Any, output: set[str], depth: int = 0) -> None:
    if depth > 6 or value is None:
        return
    if isinstance(value, dict):
        for key, item in value.items():
            if "serial" in str(key).lower() and isinstance(item, (str, int)):
                text = str(item).strip()
                if len(text) >= 3:
                    output.add(text)
            else:
                _collect_serials(item, output, depth + 1)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _collect_serials(item, output, depth + 1)
    else:
        serial = getattr(value, "serial_number", None)
        if serial:
            _collect_serials({"serial_number": serial}, output, depth + 1)


def _redact_mapping(value: Any, serials: set[str]) -> Any:
    """Recursively redact sensitive keys in structured diagnostics data."""
    if isinstance(value, dict):
        cleaned = {}
        for key, item in value.items():
            lower = str(key).lower()
            if "serial" in lower and isinstance(item, (str, int)):
                cleaned[key] = "[REDACTED-SERIAL]" if str(item) else ""
            elif lower in {"raw", "raw_bytes", "raw_fields"}:
                continue
            else:
                cleaned[key] = _redact_mapping(item, serials)
        return cleaned
    if isinstance(value, list):
        return [_redact_mapping(item, serials) for item in value]
    if isinstance(value, str):
        cleaned = redact_text(value, sorted(serials))
        # Do not leak user names through an absolute path value.
        return cleaned
    return value


def _to_mapping(value: Any) -> dict[str, Any]:
    if value is None:
        return {}
    if hasattr(value, "to_dict"):
        try:
            return dict(value.to_dict())
        except Exception:
            return {}
    if isinstance(value, dict):
        return dict(value)
    return {}


def _read_tail(path: Path, limit: int = 2_000_000, max_lines: int | None = None) -> str:
    try:
        if not path.is_file():
            return ""
        data = path.read_bytes()
        if len(data) > limit:
            data = data[-limit:]
        text = data.decode("utf-8", errors="replace")
        if max_lines is not None:
            text = "\n".join(text.splitlines()[-max_lines:])
        return text
    except OSError:
        return ""


def _driver_info(context: Any) -> dict[str, Any]:
    try:
        from mtco.drivers.pawnio import driver_status

        settings = context.settings
        return driver_status(
            str(settings.get("pawnio_dll", "") or ""),
            str(settings.get("pawnio_modules_dir", "") or ""),
        )
    except Exception as exc:
        return {"error": str(exc)}


def _database_info(context: Any) -> dict[str, Any]:
    info: dict[str, Any] = {}
    try:
        info["path"] = str(context.paths.db_path)
        rows = context.db.query("PRAGMA integrity_check")
        info["integrity"] = [str(row[0]) for row in rows[:5]]
        info["profiles"] = int(context.db.query("SELECT COUNT(*) AS n FROM profiles")[0]["n"])
        info["test_runs"] = int(context.db.query("SELECT COUNT(*) AS n FROM test_runs")[0]["n"])
        meta = context.db.query("SELECT value FROM schema_meta WHERE key='schema_version'")
        info["schema_version"] = str(meta[0]["value"]) if meta else ""
        backups = Path(context.paths.root) / "backups"
        info["backup_count"] = len(list(backups.glob("*.db"))) if backups.is_dir() else 0
        pending = Path(context.paths.root) / "restore_pending.json"
        info["restore_pending"] = pending.exists()
    except Exception as exc:
        info["error"] = str(exc)
    return info


def _catalog_counts(context: Any) -> dict[str, int]:
    counts: dict[str, int] = {}
    for label, attr in (
        ("motherboards", "board_db"), ("memory_kits", "kit_db"), ("qvl", "qvl_db"), ("cpus", "cpu_db"),
    ):
        db = getattr(context, attr, None)
        if db is not None and hasattr(db, "all"):
            try:
                counts[label] = len(db.all())
            except Exception:
                counts[label] = 0
    try:
        from mtco.core.platforms import load_platforms

        counts["platforms"] = len(load_platforms())
    except Exception:
        counts["platforms"] = 0
    return counts


def _selected_settings(context: Any) -> dict[str, Any]:
    keys = (
        "language", "theme", "driver_preference", "monitor_enabled", "monitor_interval_s",
        "monitor_cpu_temp_warn_c", "monitor_spd_temp_warn_c", "tray_enabled", "auto_save_spd",
        "amd_live_experimental",
    )
    result: dict[str, Any] = {}
    for key in keys:
        try:
            result[key] = context.settings.get(key)
        except Exception:
            pass
    return result


def _spd_summary(spd: Any) -> list[dict[str, Any]]:
    modules = []
    if isinstance(spd, dict):
        spd = [spd]
    for module in spd or []:
        data = _to_mapping(module)
        if not data:
            continue
        modules.append({
            "memory_type": data.get("memory_type"),
            "module_manufacturer": data.get("module_manufacturer"),
            "part_number": data.get("part_number"),
            "capacity_gb": data.get("capacity_gb"),
            "slot": data.get("slot"),
            "smbus_address": data.get("smbus_address"),
            "temperature_c": data.get("temperature_c"),
            "confidence": data.get("confidence"),
            "crc_checks": data.get("crc_checks") or [],
        })
    return modules


def build_diagnostic_bundle(
    destination: str | Path,
    context: Any = None,
    *,
    hardware: Any = None,
    live: Any = None,
    spd: Any = None,
    extra_serials: list[str] | tuple[str, ...] = (),
) -> Path:
    """Write a diagnostic ZIP and return its path."""
    target = Path(destination)
    target.parent.mkdir(parents=True, exist_ok=True)
    serials: set[str] = {str(item) for item in extra_serials if item}
    hardware_data = _to_mapping(hardware)
    live_data = _to_mapping(live)
    _collect_serials(hardware_data, serials)
    _collect_serials(live_data, serials)
    if isinstance(spd, dict):
        _collect_serials(spd, serials)
    elif spd:
        for module in spd:
            _collect_serials(_to_mapping(module), serials)
    diagnostics: dict[str, Any] = {
        "schema": _SCHEMA,
        "generated_at": utc_now(),
        "app": {
            "name": APP_NAME,
            "version": __version__,
            "frozen": bool(getattr(sys, "frozen", False)),
            "executable": redact_text(sys.executable, sorted(serials)),
        },
        "environment": {
            "python": sys.version,
            "platform": platform.platform(),
            "machine": platform.machine(),
            "processor": platform.processor(),
        },
        "data_root": redact_text(str(context.paths.root), sorted(serials)) if context is not None else "",
        "settings": _selected_settings(context) if context is not None else {},
        "driver": _driver_info(context) if context is not None else {},
        "database": _database_info(context) if context is not None else {},
        "catalog_counts": _catalog_counts(context) if context is not None else {},
        "hardware": _redact_mapping(hardware_data, serials),
        "live": _redact_mapping(live_data, serials),
        "spd": _redact_mapping(_spd_summary(spd), serials),
    }
    app_log = _read_tail(context.paths.logs, 2_000_000) if context is not None else ""
    monitor_log = ""
    if context is not None:
        monitor_log = _read_tail(Path(context.paths.logs).parent / "monitor.jsonl", 500_000, max_lines=500)
    diagnostics_text = redact_text(json.dumps(diagnostics, ensure_ascii=False, indent=2), sorted(serials))
    system_info = redact_text(
        f"{APP_NAME} {__version__}\n"
        f"Python: {sys.version}\nPlatform: {platform.platform()}\n"
        f"Frozen: {bool(getattr(sys, 'frozen', False))}\n"
        f"Generated: {diagnostics['generated_at']}\n",
        sorted(serials),
    )
    readme = (
        "MTCO diagnostics bundle\r\n"
        "Contents: diagnostics.json, system-info.txt, logs/application.log, logs/monitor.jsonl (if present).\r\n"
        "No database file, SPD raw dump, driver binary or credentials are included.\r\n"
        "Serial numbers, Windows user-profile names and common access tokens are redacted.\r\n"
        "Review the archive before sharing it publicly.\r\n"
    )
    temp = target.with_name(target.name + ".tmp")
    try:
        with zipfile.ZipFile(temp, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("diagnostics.json", diagnostics_text)
            archive.writestr("system-info.txt", system_info)
            archive.writestr("README.txt", readme)
            if app_log:
                archive.writestr("logs/application.log", redact_text(app_log, sorted(serials)))
            if monitor_log:
                archive.writestr("logs/monitor.jsonl", redact_text(monitor_log, sorted(serials)))
        os.replace(temp, target)
    except OSError:
        try:
            temp.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    return target

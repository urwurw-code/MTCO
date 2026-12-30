"""Tests for background monitoring, monitor log and tray integration."""

from __future__ import annotations

import json
import time

import pytest

from mtco.core.models import (
    CpuInfo, HardwareSnapshot, LiveMemorySnapshot, MemoryClockInfo, MemoryModuleInfo,
)
from mtco.core.logging_config import get_logger


class FakeMonitorEvidence:
    def __init__(self, cpu=55.0, whea=0):
        self.cpu = cpu
        self.whea = whea
        self.whea_calls = 0

    def read_cpu_temp(self):
        return self.cpu

    def whea_errors_since(self, started_ts):
        self.whea_calls += 1
        events = [{"id": 19, "level": "Error"}] if self.whea else []
        return self.whea, events


def _hardware():
    return HardwareSnapshot(
        cpu=CpuInfo(vendor="Intel", name="Test CPU", family=6, model=0x97, platform="LGA1700",
                    memory_types_supported=["DDR5"], memory_channels=2),
        modules=[MemoryModuleInfo(index=0, locator="DIMM 0", memory_type="DDR5", configured_speed_mts=6000,
                                  capacity_gib=24, total_width=64, data_width=64)],
        total_memory_gib=24, used_slots=1, channels_populated=1, topology="1DPC",
    )


def test_monitor_job_and_finished_updates_state_metrics_and_jsonl(app_context, qapp, monkeypatch):
    from mtco.gui.main_window import MainWindow

    ctx = app_context
    ctx.settings.set("monitor_enabled", True)
    ctx.settings.set("monitor_interval_s", 15)
    ctx.settings.set("tray_enabled", False)
    hw = _hardware()
    live = LiveMemorySnapshot(
        clock=MemoryClockInfo(effective_mts=6000, memory_type="DDR5"),
        adapter="smbios-test", adapter_source="test fallback",
    )
    monkeypatch.setattr(ctx.hardware, "detect", lambda prefer_manual=False: hw)
    monkeypatch.setattr(ctx.live_reader, "read", lambda hardware: live)
    window = MainWindow(ctx, auto_scan=False)
    window.show()
    qapp.processEvents()
    assert window._monitor_timer.isActive()
    assert window._monitor_timer.interval() == 15000
    window._spd_readable = lambda hardware: False
    ctx.stability.evidence = FakeMonitorEvidence(cpu=55.0, whea=0)
    result = window._monitor_job(time.time() - 1)
    assert result["hardware"] is hw and result["live"] is live
    assert window._monitor_job(time.time() - 1)["whea_errors"] == 0
    window._monitor_finished(result)
    assert window.state.hardware is hw and window.state.live is live
    assert window.state.initial_scan_done is True
    assert window._last_monitor_metrics["cpu_temp_c"] == 55.0
    assert window.monitor_badge.text() == "Монитор ✓"
    assert "CPU 55" in window.monitor_badge.toolTip() or "WHEA 0" in window.monitor_badge.toolTip()

    log_path = ctx.paths.logs.parent / "monitor.jsonl"
    lines = [json.loads(line) for line in log_path.read_text(encoding="utf-8").splitlines() if line]
    assert lines and lines[-1]["effective_mts"] == 6000
    assert lines[-1]["whea_errors"] == 0 and lines[-1]["cpu_temp_c"] == 55.0
    assert lines[-1]["hardware_cpu"] == "Test CPU"
    assert window._monitor_timer.isActive()
    window._force_quit = True
    window.close()
    qapp.processEvents()
    assert not window._monitor_timer.isActive()


def test_monitor_warning_metrics_and_disable(app_context, qapp, monkeypatch):
    from mtco.gui.main_window import MainWindow

    ctx = app_context
    ctx.settings.set("monitor_enabled", True)
    ctx.settings.set("monitor_interval_s", 30)
    ctx.settings.set("monitor_cpu_temp_warn_c", 80.0)
    ctx.settings.set("monitor_spd_temp_warn_c", 65.0)
    ctx.settings.set("tray_enabled", False)
    hw = _hardware()
    live = LiveMemorySnapshot(clock=MemoryClockInfo(effective_mts=4800, memory_type="DDR5"), adapter="test")
    monkeypatch.setattr(ctx.hardware, "detect", lambda prefer_manual=False: hw)
    monkeypatch.setattr(ctx.live_reader, "read", lambda hardware: live)
    window = MainWindow(ctx, auto_scan=False)
    window._spd_readable = lambda hardware: False
    window._spd_result = None
    window._apply_monitoring_preferences()
    assert window._monitor_timer.isActive()
    ctx.stability.evidence = FakeMonitorEvidence(cpu=90.0, whea=2)
    result = window._monitor_job(time.time() - 1)
    window._publish_monitor_snapshot(result)
    assert "WHEA 2" in window.monitor_badge.toolTip()
    assert "CPU 90" in window.monitor_badge.toolTip()
    entry = json.loads((ctx.paths.logs.parent / "monitor.jsonl").read_text(encoding="utf-8").splitlines()[-1])
    assert entry["whea_errors"] == 2 and entry["whea_events"][0]["id"] == 19
    assert entry["effective_mts"] == 4800

    ctx.settings.set("monitor_enabled", False)
    window._apply_monitoring_preferences()
    assert not window._monitor_timer.isActive()
    assert window.monitor_badge.text() == "Монитор —"
    window._force_quit = True
    window.close()
    qapp.processEvents()


def test_tray_menu_when_available(app_context, qapp):
    from PySide6.QtWidgets import QSystemTrayIcon
    from mtco.gui.main_window import MainWindow

    if not QSystemTrayIcon.isSystemTrayAvailable():
        pytest.skip("System tray is not available in this environment")
    app_context.settings.set("tray_enabled", True)
    window = MainWindow(app_context, auto_scan=False)
    window._apply_monitoring_preferences()
    assert window.tray is not None and window.tray.isVisible()
    assert window._tray_menu is not None and len(window._tray_menu.actions()) >= 3
    window._force_quit = True
    window.close()
    qapp.processEvents()

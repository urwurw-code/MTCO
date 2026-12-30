"""Tests for stability evidence: WHEA, temperatures and monitor metrics."""

from __future__ import annotations

import json
import time
from pathlib import Path

from mtco.core.models import TestRun, utc_now
from mtco.stability_testing.evidence import (
    NullEvidenceCollector,
    StabilityEvidenceCollector,
    TemperatureSample,
    _run_ps,
)


def test_null_evidence_never_claims_whea_zero():
    collector = NullEvidenceCollector()
    count, events = collector.whea_errors_since(time.time())
    assert count is None and events == []
    sample = collector.sample_temperatures()
    assert sample.cpu_c is None and sample.spd_c is None
    assert "disabled" in sample.note


def test_whea_probe_failure_is_unavailable_not_zero(monkeypatch):
    import mtco.stability_testing.evidence as evidence_module

    def fail(*args, **kwargs):
        raise RuntimeError("PowerShell unavailable")

    monkeypatch.setattr(evidence_module, "_run_ps", fail)
    collector = StabilityEvidenceCollector(provide_acpi_temp=False, provide_whea=True)
    assert collector.whea_errors_since(time.time()) == (None, [])
    sample = collector.sample_temperatures()
    assert sample.cpu_c is None
    assert "unavailable" in sample.note.lower() or sample.note == ""


def test_whea_probe_parses_count_and_events(monkeypatch):
    import mtco.stability_testing.evidence as evidence_module

    seen: list[str] = []

    def fake_run(script: str, timeout: float = 20.0) -> str:
        seen.append(script)
        assert "Microsoft-Windows-WHEA-Logger" in script
        assert "NoMatchingEventsFound" in script
        return '{"count": 2, "events": [{"id": 19, "level": "Error"}]}'

    monkeypatch.setattr(evidence_module, "_run_ps", fake_run)
    collector = StabilityEvidenceCollector(provide_acpi_temp=False, provide_whea=True)
    count, events = collector.whea_errors_since(time.time() - 60)
    assert count == 2 and events[0]["id"] == 19
    assert seen

    monkeypatch.setattr(evidence_module, "_run_ps", lambda *a, **k: '{"count": 0, "events": []}')
    assert collector.whea_errors_since(time.time()) == (0, [])

    monkeypatch.setattr(evidence_module, "_run_ps", lambda *a, **k: '{"count": null, "events": []}')
    assert collector.whea_errors_since(time.time()) == (None, [])


def test_evidence_sample_temperature_provider_injection():
    collector = StabilityEvidenceCollector(
        lambda: 41.5, provide_acpi_temp=False, provide_whea=False,
    )
    sample = collector.sample_temperatures()
    assert sample.spd_c == 41.5 and sample.cpu_c is None
    assert "ACPI" not in sample.note  # ACPI probe explicitly disabled

    def boom():
        raise OSError("SPD bus busy")

    collector = StabilityEvidenceCollector(boom, provide_acpi_temp=False, provide_whea=False)
    sample = collector.sample_temperatures()
    assert sample.spd_c is None and "SPD hub temperature unavailable" in sample.note


class FakeEvidence:
    def __init__(self, *, whea_count=0, whea_events=None, temperatures=None):
        self.whea_count = whea_count
        self.whea_events = whea_events or []
        self.temperatures = list(temperatures or [])
        self.index = 0
        self.calls = 0

    def sample_temperatures(self):
        self.calls += 1
        index = min(self.index, len(self.temperatures) - 1) if self.temperatures else -1
        self.index += 1
        if index < 0:
            return TemperatureSample(ts=time.time(), iso="now", note="no sample")
        cpu, spd = self.temperatures[index]
        return TemperatureSample(ts=time.time(), iso="now", cpu_c=cpu, spd_c=spd)

    def whea_errors_since(self, started_ts):
        return self.whea_count, list(self.whea_events)


class FakeProcess:
    def __init__(self):
        self.running = True

    def poll(self):
        return None if self.running else 0


def _running_run(service) -> tuple[TestRun, float]:
    started = time.time()
    run = service.tests.save(TestRun(
        tool="Test tool", status="running", started_at=utc_now(), notes="auto test",
    ))
    service._run_meta[run.id] = {
        "adapter": None, "cwd": None, "started_ts": started, "run_obj": run,
    }
    return run, started


def test_finalize_whea_auto_fails_unless_manual_status(app_context):
    service = app_context.stability
    service.evidence = FakeEvidence(whea_count=3, whea_events=[{"id": 19, "level": "Error"}])
    run, _ = _running_run(service)
    result = service.finalize(run.id, 0, manual_errors=0)
    assert result.status == "failed"
    assert result.whea_errors == 3 and len(result.whea_events) == 1
    assert "WHEA-Logger: 3" in result.evidence
    assert "WHEA" in result.notes

    service.evidence = FakeEvidence(whea_count=2)
    run, _ = _running_run(service)
    manual = service.finalize(run.id, 0, manual_status="passed")
    assert manual.status == "passed"  # explicit user assertion is preserved
    assert manual.whea_errors == 2

    service.evidence = FakeEvidence(whea_count=None)
    run, _ = _running_run(service)
    unknown = service.finalize(run.id, 0, manual_errors=0)
    assert unknown.status == "aborted"  # no false pass; WHEA unavailable is honest
    assert unknown.whea_errors is None
    assert "WHEA-Logger: недоступно" in unknown.evidence

    service.evidence = FakeEvidence(whea_count=0)
    run, _ = _running_run(service)
    clean = service.finalize(run.id, 0, manual_errors=0)
    assert clean.status == "aborted" and clean.whea_errors == 0


def test_monitor_samples_temperatures_and_writes_metrics(app_context, tmp_path):
    service = app_context.stability
    service.evidence = FakeEvidence(temperatures=[(50 + i, 38 + i) for i in range(20)])
    service.monitor_interval_s = 0.02
    service.monitor_start_delay_s = 0.01
    run, _ = _running_run(service)
    proc = FakeProcess()
    log_dir = tmp_path / "logs"
    service._start_monitor(run.id, proc, log_dir)
    meta = service._run_meta[run.id]
    for _ in range(200):
        if len(meta.get("samples") or []) >= 2:
            break
        time.sleep(0.01)
    assert len(meta["samples"]) >= 2
    proc.running = False
    result = service.finalize(run.id, 0, manual_errors=0)
    assert result.monitor_samples >= 2
    assert result.max_cpu_temp_c is not None and result.max_cpu_temp_c >= 51
    assert result.max_spd_temp_c is not None and result.max_spd_temp_c >= 39
    assert result.monitor_path and Path(result.monitor_path).is_file()
    assert result.duration_s is not None and result.duration_s >= 0
    lines = [json.loads(line) for line in Path(result.monitor_path).read_text(encoding="utf-8").splitlines() if line]
    assert len(lines) == result.monitor_samples
    assert {"ts", "iso", "cpu_c", "spd_c"} <= set(lines[0])
    assert "температурных проб" in result.evidence
    assert "ACPI thermal zone max" in result.evidence
    assert "SPD hub max" in result.evidence

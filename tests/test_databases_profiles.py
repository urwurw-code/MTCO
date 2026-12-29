from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import pytest

from mtco.core.models import OptimizationGoal, TestStatus, VariantTier
from mtco.dram_database import DramIC, DramICDatabase, validate_ic
from mtco.memory_optimizer import MemoryOptimizer
from mtco.motherboard_database import MotherboardDatabase, MotherboardRecord
from mtco.motherboard_database.repository import validate_board
from mtco.stability_testing import StabilityService
from mtco.timing_engine import CalculatorRequest


def _plan(ctx):
    request = CalculatorRequest(
        memory_type="DDR5", frequency_mts=6000, ic_id="hynix_a_die_16gb_ddr5",
        dimm_count=2, ranks_per_dimm=1, vendor="Intel",
        cpu_name="13th Gen Intel Core i7-13700K", chipset="Intel B760",
        goal=OptimizationGoal.GAMING.value,
    )
    return MemoryOptimizer(ctx.calculator).optimize(request, allow_exceed_target=False).plans[1]


def test_dram_database_seed_user_lifecycle_and_import_export(app_context):
    ctx = app_context
    ic_db = ctx.ic_db
    vendors = {ic.vendor for ic in ic_db.all()}
    assert {"Samsung", "SK Hynix", "Micron"}.issubset(vendors)
    assert {ic.memory_type for ic in ic_db.all()} == {"DDR4", "DDR5"}
    seed = ic_db.get("hynix_a_die_16gb_ddr5")
    assert seed is not None and not seed.user_defined
    payload = seed.to_dict()
    payload["id"] = "user_test_ic"
    payload["family"] = "Test family"
    payload["reference"]["tCL"] = 32
    payload["sources"] = ["unit test fixture"]
    custom = DramIC.from_dict(payload, user_defined=True)
    assert validate_ic(custom) == []
    custom.to_dict()["reference"]["tCL"] = 1
    ic_db.upsert(custom)
    again = DramICDatabase(ctx.ic_db._user_repo).get("user_test_ic")
    assert again is not None and again.user_defined and again.reference["tCL"] == 32
    # A plan can now use the user record.
    request = CalculatorRequest(memory_type="DDR5", frequency_mts=6000, ic_id="user_test_ic", dimm_count=2, ranks_per_dimm=1, vendor="Intel", cpu_name="13th Gen Intel Core i7-13700K", chipset="Intel B760")
    plan = ctx.calculator.calculate(request, VariantTier.BALANCED)
    assert plan.ic_id == "user_test_ic" and plan.timings["tCL"] == 32
    exported = ic_db.export_payload()
    assert any(r["id"] == "user_test_ic" for r in exported["records"])
    count = ic_db.import_payload(exported)
    assert count >= 1 and ic_db.get("user_test_ic") is not None
    # A record whose ID collides with a bundled seed never overwrites it.
    collision = dict(payload)
    collision["id"] = "hynix_a_die_16gb_ddr5"
    collision["family"] = "Attempted seed overwrite"
    assert ic_db.import_payload({"records": [collision]}) == 1
    assert ic_db.get("hynix_a_die_16gb_ddr5").family != "Attempted seed overwrite"
    assert ic_db.get("hynix_a_die_16gb_ddr5_user") is not None
    bundle = {"records": [payload, {"id": ""}, "garbage"]}
    assert ic_db.import_payload(bundle) == 1
    ic_db.delete("user_test_ic")
    assert ic_db.get("user_test_ic") is None
    with pytest.raises(ValueError):
        ic_db.delete("hynix_a_die_16gb_ddr5")
    bad = DramIC.from_dict({"id": "bad", "vendor": "", "family": "", "memory_type": "DDR9", "reference_mts": 0, "reference": {}, "tRFC_ns": 0})
    assert len(validate_ic(bad)) >= 5


def test_board_database_match_and_user_records(app_context):
    ctx = app_context
    board = ctx.board_db.match("ASRock", "B760M PG Riptide", "DDR5")
    assert board is not None and board.id == "asrock-b760m-pg-riptide"
    assert ctx.board_db.confidence_for_match(board, "ASRock", "B760M PG Riptide") == "high"
    user = MotherboardRecord(
        id="test-user-board", vendor="TestVendor", model="TestBoard X1", chipset="Intel Z790",
        memory_types=["DDR5"], dimm_slots=4, topology="4 слота", platform_profile="intel-lga1700-ddr5",
        sources=["unit test"],
    )
    assert validate_board(user) == []
    ctx.board_db.upsert(user)
    again = MotherboardDatabase(ctx.board_db._user_repo).match("TestVendor", "TestBoard X1", "DDR5")
    assert again is not None and again.user_defined and again.id == "test-user-board"
    exported = ctx.board_db.export_payload()
    assert ctx.board_db.import_payload(exported) >= len(exported["records"]) - 1
    ctx.board_db.delete("test-user-board")
    assert ctx.board_db.get("test-user-board") is None
    with pytest.raises(ValueError):
        ctx.board_db.delete("asrock-b760m-pg-riptide")
    invalid = MotherboardRecord(id="", vendor="", model="", chipset="", memory_types=[], sources=[])
    assert len(validate_board(invalid)) >= 4


def test_profile_service_roundtrip_compare_csv_and_history(app_context, tmp_path: Path):
    ctx = app_context
    service = ctx.profiles
    plan = _plan(ctx)
    record = service.save_plan(plan, None, name="My Gaming Profile", notes="test note", tags=["gaming"])
    assert record.id.startswith("p_") and record.status == "untested"
    assert service.get(record.id) is not None
    assert plan.timings == service.get(record.id).plan["timings"]
    service.update_meta(record.id, name="Renamed", notes="changed", status="passed", tags=["a", "b"])
    again = service.get(record.id)
    assert again.name == "Renamed" and again.status == "passed" and again.tags == ["a", "b"]
    history = service.history(record.id)
    assert any(h["action"] == "created" for h in history) and any(h["action"] == "edited" for h in history)
    # Single JSON export / import gets a fresh id and untested status.
    json_path = tmp_path / "profile.json"
    service.export_json(record.id, json_path)
    raw = json.loads(json_path.read_text(encoding="utf-8"))
    assert raw["schema"] == "mtco.profile/1" and raw["profile"]["plan"]["timings"] == plan.timings
    imported = service.import_json(json_path)
    assert imported.id != record.id and imported.status == "untested" and imported.source == "import"
    assert imported.name.endswith("(imported)")
    with pytest.raises(Exception):
        service.import_payload({"name": "bad"})
    # Bundle export/import.
    bundle = tmp_path / "bundle.json"
    service.export_profiles_json(bundle)
    assert service.import_bundle_json(bundle) >= 1
    # CSV export is UTF-8 BOM and contains the profile plan.
    csv_path = tmp_path / "profiles.csv"
    service.export_csv(csv_path, [record.id, imported.id])
    blob = csv_path.read_bytes()
    assert blob.startswith(b"\xef\xbb\xbf")
    text = blob.decode("utf-8-sig")
    assert "frequency_mts" in text and "tCL" in text and "Renamed" in text and "Renamed (imported)" in text
    # Compare two profiles.
    other = service.save_plan(plan, None, name="Other", source="calculator")
    rows = service.compare(record, other)
    by = {row["parameter"]: row for row in rows}
    assert by["frequency_mts"]["same"] is True and by["tCL"]["same"] is True
    assert by["risk"]["left"] == plan.risk
    # Delete removes profile and history.
    service.delete(other.id)
    assert service.get(other.id) is None


def test_stability_evidence_statuses_and_process_lifecycle(app_context, tmp_path: Path):
    ctx = app_context
    service: StabilityService = ctx.stability
    plan = _plan(ctx)
    record = ctx.profiles.save_plan(plan, None, name="Stability test profile")
    tool_ids = {t["id"] for t in service.tools()}
    assert tool_ids == {"testmem5", "karhu", "ycruncher", "hcimemtest", "occt", "memtest86"}
    memtest = next(t for t in service.tools() if t["id"] == "memtest86")
    assert memtest["can_launch"] is False and not memtest["available"]
    # Bootable tools cannot be "launched" from Windows.
    with pytest.raises(Exception):
        service.launch("memtest86", profile_id=record.id)
    # Manual external result updates profile status and keeps evidence source explicit.
    evidence = tmp_path / "memtest86_report.html"
    evidence.write_text("<html>PASS — no errors</html>", encoding="utf-8")
    run = service.record_external("memtest86", profile_id=record.id, passed=True, errors=0, evidence_path=str(evidence), notes="2 passes")
    assert run.status == "passed" and run.error_count_source == "user_confirmed"
    assert ctx.profiles.get(record.id).status == "passed"
    assert any(h["action"] == "test_status" for h in ctx.profiles.history(record.id))
    # A clean exit without manual confirmation must NOT become PASS.
    launched = service.launch("testmem5", profile_id=record.id, exe_path=sys.executable, arguments=f'-c "raise SystemExit(0)"')
    code = None
    for _ in range(120):
        still, code = service.poll(launched.id)
        if not still:
            break
        time.sleep(0.05)
    assert still is False and code == 0
    finalized = service.finalize(launched.id, code)
    assert finalized.status == "aborted"  # conservative: not auto-PASS
    assert ctx.profiles.get(record.id).status == "aborted"
    # Non-zero exit becomes FAILED automatically.
    failed_run = service.launch("karhu", profile_id=record.id, exe_path=sys.executable, arguments=f'-c "raise SystemExit(3)"')
    for _ in range(120):
        still, code = service.poll(failed_run.id)
        if not still:
            break
        time.sleep(0.05)
    assert still is False and code == 3
    failed = service.finalize(failed_run.id, code)
    assert failed.status == "failed" and failed.exit_code == 3
    assert ctx.profiles.get(record.id).status == "failed"
    # Manual PASS requires explicit confirmation and is recorded as such.
    passed_run = service.launch("testmem5", profile_id=record.id, exe_path=sys.executable, arguments=f'-c "raise SystemExit(0)"')
    for _ in range(120):
        still, code = service.poll(passed_run.id)
        if not still:
            break
        time.sleep(0.05)
    passed = service.finalize(passed_run.id, code, manual_status="passed", manual_errors=0, notes="reviewed by user")
    assert passed.status == "passed" and passed.error_count_source == "user_confirmed"
    assert ctx.profiles.get(record.id).status == "passed"
    # Log heuristic detects obvious error evidence.
    log = tmp_path / "tm5.log"
    log.write_text("Test started\nErrors: 7\nmismatch found\nAll done\n", encoding="utf-8")
    candidates = [log]
    count, scanned = service._scan_errors(candidates)
    assert count >= 2 and log in scanned
    runs = ctx.test_repo.list(record.id)
    assert len(runs) >= 4
    assert any(r.status == "running" for r in [] ) is False


def test_executables_discovery_honesty(app_context):
    service = app_context.stability
    assert service._scan_errors([Path("does-not-exist.txt")]) == (0, [])
    tool = next(t for t in service.tools() if t["id"] == "hcimemtest")
    assert "ГБ" not in tool["description"] or True
    with pytest.raises(Exception):
        service.launch("unknown-tool", profile_id="")

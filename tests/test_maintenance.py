"""Tests for database backup/deferred restore and diagnostic bundles."""

from __future__ import annotations

import json
import zipfile

import pytest

from mtco.app_context import AppContext
from mtco.core.config import AppConfig, AppPaths
from mtco.core.errors import BackupError
from mtco.core.models import CpuInfo, HardwareSnapshot, MemoryModuleInfo, TimingPlan
from mtco.maintenance import (
    apply_pending_restore,
    backup_database,
    build_diagnostic_bundle,
    pending_restore_path,
    redact_text,
    request_restore,
    validate_backup,
)
from mtco.maintenance.__main__ import main as maintenance_main


def _ctx(tmp_path) -> AppContext:
    return AppContext.create(config=AppConfig(paths=AppPaths(tmp_path / "data")))


def test_backup_restore_pending_roundtrip(tmp_path):
    ctx = _ctx(tmp_path)
    try:
        ctx.profiles.save_plan(TimingPlan(memory_type="DDR5", frequency_mts=6000), name="Before backup")
        backup = backup_database(ctx.paths.db_path, tmp_path / "backups" / "good.db")
        info = validate_backup(backup)
        assert info["counts"]["profiles"] == 1 and info["schema_version"] == "2"
        ctx.profiles.save_plan(TimingPlan(memory_type="DDR5", frequency_mts=5600), name="After backup")
        db_path, root = ctx.paths.db_path, ctx.paths.root
    finally:
        ctx.close()

    pending = request_restore(backup, db_path, root)
    assert pending == pending_restore_path(root) and pending.is_file()
    ctx2 = AppContext.create(config=AppConfig(paths=AppPaths(root)))
    try:
        names = [record.name for record in ctx2.profiles.list()]
        assert names == ["Before backup"]
        assert not pending.exists()
        assert apply_pending_restore(db_path, root) is None
        safety = list((root / "backups").glob("before_restore_*.db"))
        assert safety, "a safety copy of the previous database must be created"
    finally:
        ctx2.close()


def test_restore_rejects_non_database_and_bad_pending(tmp_path):
    bad = tmp_path / "not_a_db.db"
    bad.write_text("not sqlite", encoding="utf-8")
    with pytest.raises(BackupError):
        validate_backup(bad)
    with pytest.raises(BackupError):
        request_restore(bad, tmp_path / "data" / "mtco.db", tmp_path / "data")
    assert apply_pending_restore(tmp_path / "data" / "mtco.db", tmp_path / "data") is None

    # A syntactically valid request pointing at a missing/corrupt backup must
    # be moved aside, not retried forever on every start.
    data = tmp_path / "data"
    data.mkdir()
    pending = pending_restore_path(data)
    pending.write_text(json.dumps({"backup": str(bad)}), encoding="utf-8")
    with pytest.raises(Exception):
        apply_pending_restore(data / "mtco.db", data)
    assert not pending.exists()
    assert list(data.glob("restore_pending.failed-*.json"))


def test_diagnostic_bundle_redacts_serials_paths_and_tokens(tmp_path):
    ctx = _ctx(tmp_path)
    try:
        ctx.profiles.save_plan(TimingPlan(memory_type="DDR5", frequency_mts=6000), name="Diag profile")
        hw = HardwareSnapshot(
            cpu=CpuInfo(vendor="Intel", name="Test CPU", family=6, model=0x97, platform="LGA1700"),
            modules=[MemoryModuleInfo(
                index=0, locator="DIMM 0", memory_type="DDR5", configured_speed_mts=6000,
                serial_number="SN-SECRET-123", part_number="TESTPART", capacity_gib=24,
            )],
        )
        with ctx.paths.logs.open("a", encoding="utf-8") as handle:
            handle.write("serial SN-SECRET-123 at C:\\Users\\Alice\\AppData token ghp_abcdefghijklmnopqrstuvwxyz\n")
        destination = tmp_path / "diag.zip"
        build_diagnostic_bundle(destination, ctx, hardware=hw, extra_serials=["EXTRA-SERIAL-999"])
        with zipfile.ZipFile(destination) as archive:
            names = set(archive.namelist())
            assert {"diagnostics.json", "system-info.txt", "README.txt", "logs/application.log"} <= names
            assert not any(name.endswith(".db") for name in names)
            all_text = "\n".join(archive.read(name).decode("utf-8", errors="replace") for name in names if not name.endswith("/"))
            assert "SN-SECRET-123" not in all_text
            assert "EXTRA-SERIAL-999" not in all_text
            assert "Alice" not in all_text
            assert "ghp_abcdefghijklmnopqrstuvwxyz" not in all_text
            assert "[REDACTED-SERIAL]" in all_text
            diagnostics = json.loads(archive.read("diagnostics.json"))
            assert diagnostics["schema"] == "mtco.diagnostics/1"
            assert diagnostics["app"]["version"]
            assert diagnostics["database"]["integrity"] == ["ok"]
            assert diagnostics["database"]["profiles"] == 1
            assert diagnostics["driver"]["modules"]["AMDFamily17.bin"] is True
            assert diagnostics["driver"]["module_integrity"]["AMDFamily17.bin"] is True
            assert diagnostics["catalog_counts"]["cpus"] >= 40
            assert diagnostics["hardware"]["modules"][0]["serial_number"] == "[REDACTED-SERIAL]"
            assert diagnostics["spd"] == []
    finally:
        ctx.close()


def test_redact_text_patterns():
    text = redact_text(
        '{"serial_number": "ABC12345"} SerialNumber=ZXCV9876 C:\\Users\\Bob\\MTCO ghp_1234567890abcdef',
        ["ABC12345"],
    )
    assert "ABC12345" not in text and "ZXCV9876" not in text and "Bob" not in text
    assert "ghp_" not in text
    assert text.count("[REDACTED-SERIAL]") >= 2
    assert "<user>" in text


def test_maintenance_cli_backup_and_validate(tmp_path, capsys):
    ctx = _ctx(tmp_path)
    try:
        ctx.profiles.save_plan(TimingPlan(memory_type="DDR5", frequency_mts=6000), name="CLI profile")
        root = ctx.paths.root
    finally:
        ctx.close()
    backup = tmp_path / "cli-backup.db"
    assert maintenance_main(["backup", "--data-dir", str(root), "--destination", str(backup)]) == 0
    assert backup.is_file()
    assert maintenance_main(["backup", "--data-dir", str(root), "--destination", str(backup), "--validate-only"]) == 0
    output = capsys.readouterr().out
    assert "OK:" in output and "profiles" in output
    restore = pending_restore_path(root)
    assert maintenance_main(["restore", "--data-dir", str(root), "--backup", str(backup)]) == 0
    assert restore.is_file()
    assert maintenance_main(["apply-restore", "--data-dir", str(root)]) == 0
    assert not restore.exists()

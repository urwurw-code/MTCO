"""SQLite backup and safe, deferred restore.

The application keeps the live database open while the GUI is running.  A
restore is therefore validated and written as a pending request; on the next
startup, before the database is opened, ``apply_pending_restore`` swaps the
validated backup in atomically.  A safety copy of the current database is made
first.
"""

from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path
from typing import Any

from mtco.core.errors import BackupError, RestoreError
from mtco.core.logging_config import get_logger
from mtco.core.models import utc_now

log = get_logger(__name__)

PENDING_NAME = "restore_pending.json"
REQUIRED_TABLES = {"profiles", "settings", "schema_meta"}


def _remove_quietly(*paths: Path) -> None:
    for path in paths:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass


def _sqlite_copy(source: Path, destination: Path) -> None:
    """Copy one SQLite database via the online backup API (read-only policy)."""
    source_conn = sqlite3.connect(str(source))
    try:
        destination_conn = sqlite3.connect(str(destination))
        try:
            source_conn.backup(destination_conn)
            check = destination_conn.execute("PRAGMA integrity_check").fetchone()
            if not check or str(check[0]).lower() != "ok":
                raise BackupError(f"Проверка целостности копии не пройдена: {check[0] if check else 'нет результата'}")
        finally:
            destination_conn.close()
    finally:
        source_conn.close()


def backup_database(db_path: str | Path, destination: str | Path) -> Path:
    """Create a consistent SQLite backup using the backup API.

    The destination is written to a sibling temporary file and atomically
    renamed, so an interrupted backup never overwrites a previous good copy.
    """
    source = Path(db_path)
    target = Path(destination)
    if not source.is_file():
        raise BackupError(f"База данных не найдена: {source}")
    if source.resolve() == target.resolve():
        raise BackupError("Нельзя сохранить резервную копию поверх открытой базы данных.")
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_name(target.name + ".tmp")
    _remove_quietly(temp)
    try:
        _sqlite_copy(source, temp)
        os.replace(temp, target)
    except BackupError:
        _remove_quietly(temp)
        raise
    except (OSError, sqlite3.Error) as exc:
        _remove_quietly(temp)
        raise BackupError(f"Не удалось создать резервную копию: {exc}") from exc
    return target


def validate_backup(path: str | Path) -> dict[str, Any]:
    """Validate a backup file and return a small summary or raise BackupError."""
    backup = Path(path)
    if not backup.is_file():
        raise BackupError(f"Файл резервной копии не найден: {backup}")
    try:
        conn = sqlite3.connect(str(backup))
        try:
            check = conn.execute("PRAGMA integrity_check").fetchone()
            if not check or str(check[0]).lower() != "ok":
                raise BackupError(f"Копия повреждена: {check[0] if check else 'integrity_check не дал результата'}")
            tables = {row[0] for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()}
            missing = sorted(REQUIRED_TABLES - tables)
            if missing:
                raise BackupError("Это не база MTCO или в копии отсутствуют таблицы: " + ", ".join(missing))
            schema = ""
            if "schema_meta" in tables:
                row = conn.execute("SELECT value FROM schema_meta WHERE key='schema_version'").fetchone()
                schema = str(row[0]) if row else ""
            counts = {}
            for table in ("profiles", "profile_history", "test_runs"):
                if table in tables:
                    counts[table] = int(conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
            return {"path": str(backup.resolve()), "schema_version": schema, "counts": counts}
        finally:
            conn.close()
    except BackupError:
        raise
    except (OSError, sqlite3.Error) as exc:
        raise BackupError(f"Файл не является корректной базой SQLite: {exc}") from exc


def pending_restore_path(data_dir: str | Path) -> Path:
    return Path(data_dir) / PENDING_NAME


def request_restore(backup_path: str | Path, db_path: str | Path, data_dir: str | Path) -> Path:
    """Validate a backup and write a pending restore request for next startup."""
    backup = Path(backup_path).resolve()
    db = Path(db_path).resolve()
    if backup == db:
        raise RestoreError("Нельзя восстановить базу из неё самой.")
    info = validate_backup(backup)
    request = {
        "schema": "mtco.restore-request/1",
        "requested_at": utc_now(),
        "backup": str(backup),
        "backup_summary": info,
    }
    target = pending_restore_path(data_dir)
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_suffix(".json.tmp")
    temp.write_text(json.dumps(request, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temp, target)
    return target


def apply_pending_restore(db_path: str | Path, data_dir: str | Path) -> Path | None:
    """Apply a pending restore before the live database is opened.

    Returns the restored backup path, or None when no request exists.  On any
    validation/copy failure the request is moved aside and RestoreError is
    raised; the existing database remains untouched (the safety copy and the
    restore swap only happen after the backup is validated).
    """
    pending = pending_restore_path(data_dir)
    if not pending.is_file():
        return None
    db = Path(db_path)
    try:
        request = json.loads(pending.read_text(encoding="utf-8"))
        backup = Path(str(request.get("backup") or ""))
        validate_backup(backup)
        if db.exists():
            safety_dir = Path(data_dir) / "backups"
            safety_dir.mkdir(parents=True, exist_ok=True)
            safety = safety_dir / f"before_restore_{utc_now().replace(':', '-')}.db"
            backup_database(db, safety)
            log.info("Safety copy before restore: %s", safety)
        temp = db.with_name(db.name + ".restore.tmp")
        _remove_quietly(temp)
        _sqlite_copy(backup, temp)
        # Stale WAL/SHM files belong to the old database and must not be
        # replayed against the restored file.
        _remove_quietly(
            Path(str(db) + "-wal"), Path(str(db) + "-shm"),
            Path(str(db) + "-journal"),
        )
        os.replace(temp, db)
        pending.unlink(missing_ok=True)
        log.info("Restored database from validated backup %s", backup)
        return backup
    except Exception as exc:
        try:
            failed = pending.with_name(f"restore_pending.failed-{utc_now().replace(':', '-')}.json")
            os.replace(pending, failed)
        except OSError:
            pass
        if isinstance(exc, RestoreError):
            raise
        raise RestoreError(f"Не удалось применить отложенное восстановление: {exc}") from exc

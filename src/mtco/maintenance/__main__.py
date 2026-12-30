"""Command-line maintenance: backup/restore and diagnostic bundle."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from mtco.core.config import AppConfig, AppPaths, load_config
from mtco.maintenance.backup import (
    apply_pending_restore,
    backup_database,
    request_restore,
    validate_backup,
)
from mtco.maintenance.diagnostics import build_diagnostic_bundle


def _root(explicit: str) -> Path:
    if explicit:
        return Path(explicit).expanduser().resolve()
    return Path(load_config().paths.root).resolve()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m mtco.maintenance")
    sub = parser.add_subparsers(dest="command", required=True)

    backup = sub.add_parser("backup", help="Create a consistent SQLite backup")
    backup.add_argument("--data-dir", default="")
    backup.add_argument("--destination", required=True)
    backup.add_argument("--validate-only", action="store_true")

    restore = sub.add_parser("restore", help="Queue a validated backup to restore on next MTCO start")
    restore.add_argument("--data-dir", default="")
    restore.add_argument("--backup", required=True)

    apply_cmd = sub.add_parser("apply-restore", help="Apply a pending restore now (MTCO must be closed)")
    apply_cmd.add_argument("--data-dir", default="")

    diagnostics = sub.add_parser("diagnostics", help="Create a redacted diagnostic ZIP")
    diagnostics.add_argument("--data-dir", default="")
    diagnostics.add_argument("--destination", required=True)

    args = parser.parse_args(argv)
    root = _root(args.data_dir)
    db_path = root / "mtco.db"
    if args.command == "backup":
        if args.validate_only:
            info = validate_backup(args.destination)
            print(f"OK: {info['path']} schema={info.get('schema_version') or '?'} counts={info.get('counts')}")
            return 0
        saved = backup_database(db_path, args.destination)
        print(f"Backup saved: {saved}")
        return 0
    if args.command == "restore":
        pending = request_restore(args.backup, db_path, root)
        print(f"Restore request saved: {pending}")
        print("Close MTCO if it is open; the backup will be validated and applied on next start.")
        return 0
    if args.command == "apply-restore":
        applied = apply_pending_restore(db_path, root)
        print(f"Restored from: {applied}" if applied else "No pending restore.")
        return 0
    if args.command == "diagnostics":
        from mtco.app_context import AppContext

        context = AppContext.create(config=AppConfig(paths=AppPaths(root)))
        try:
            saved = build_diagnostic_bundle(args.destination, context)
        finally:
            context.close()
        print(f"Diagnostics saved: {saved}")
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())

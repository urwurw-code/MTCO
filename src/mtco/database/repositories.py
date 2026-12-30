"""Repositories built on top of :class:`mtco.database.connection.Database`."""

from __future__ import annotations

import json
import uuid
from typing import Any

from mtco.core.models import ProfileRecord, TestRun, TestStatus, utc_now
from mtco.core.logging_config import get_logger

log = get_logger(__name__)


def new_id(prefix: str = "") -> str:
    return f"{prefix}{uuid.uuid4().hex[:12]}"


class SettingsStore:
    def __init__(self, db: Any) -> None:
        self._db = db

    def get(self, key: str) -> str | None:
        rows = self._db.query("SELECT value FROM settings WHERE key = ?", (key,))
        return str(rows[0]["value"]) if rows else None

    def set(self, key: str, value: str) -> None:
        with self._db.conn:
            self._db.conn.execute(
                "INSERT INTO settings(key, value) VALUES(?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, value),
            )


class JsonCollectionRepository:
    """JSON payload collection for user DRAM ICs and user motherboards."""

    def __init__(self, db: Any, table: str) -> None:
        if table not in {"user_dram_ics", "user_motherboards", "user_memory_kits", "user_qvl"}:
            raise ValueError("Unsupported collection table")
        self._db = db
        self._table = table

    def list_payloads(self) -> list[dict[str, Any]]:
        rows = self._db.query(f"SELECT payload FROM {self._table} ORDER BY updated_at DESC")
        result: list[dict[str, Any]] = []
        for row in rows:
            try:
                payload = json.loads(row["payload"])
                if isinstance(payload, dict):
                    result.append(payload)
            except ValueError:
                log.warning("Malformed JSON in %s", self._table)
        return result

    def get_payload(self, item_id: str) -> dict[str, Any] | None:
        rows = self._db.query(f"SELECT payload FROM {self._table} WHERE id = ?", (item_id,))
        if not rows:
            return None
        try:
            return json.loads(rows[0]["payload"])
        except ValueError:
            return None

    def upsert_payload(self, item_id: str, payload: dict[str, Any]) -> None:
        now = utc_now()
        encoded = json.dumps(payload, ensure_ascii=False)
        with self._db.conn:
            self._db.conn.execute(
                f"INSERT INTO {self._table}(id, payload, created_at, updated_at) VALUES(?, ?, ?, ?) "
                "ON CONFLICT(id) DO UPDATE SET payload = excluded.payload, updated_at = excluded.updated_at",
                (item_id, encoded, now, now),
            )

    def delete(self, item_id: str) -> None:
        with self._db.conn:
            self._db.conn.execute(f"DELETE FROM {self._table} WHERE id = ?", (item_id,))


class ProfileRepository:
    def __init__(self, db: Any) -> None:
        self._db = db

    def list(self) -> list[ProfileRecord]:
        rows = self._db.query("SELECT * FROM profiles ORDER BY updated_at DESC, name ASC")
        return [self._row_to_record(row) for row in rows]

    def get(self, profile_id: str) -> ProfileRecord | None:
        rows = self._db.query("SELECT * FROM profiles WHERE id = ?", (profile_id,))
        return self._row_to_record(rows[0]) if rows else None

    @staticmethod
    def _row_to_record(row: Any) -> ProfileRecord:
        def safe_json(text: str, default: Any) -> Any:
            try:
                return json.loads(text)
            except (TypeError, ValueError):
                return default

        return ProfileRecord(
            id=row["id"],
            name=row["name"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            status=row["status"],
            source=row["source"],
            notes=row["notes"],
            plan=safe_json(row["plan_json"], {}),
            hardware=safe_json(row["hardware_json"], {}),
            tags=safe_json(row["tags_json"], []),
            is_favorite=bool(row["is_favorite"]) if "is_favorite" in row.keys() else False,
        )

    def save(self, record: ProfileRecord, history_action: str = "", history_details: str = "") -> ProfileRecord:
        now = utc_now()
        if not record.id:
            record.id = new_id("p_")
        if not record.created_at:
            record.created_at = now
        record.updated_at = now
        with self._db.conn:
            self._db.conn.execute(
                """
                INSERT INTO profiles(id, name, created_at, updated_at, status, source, notes,
                                     plan_json, hardware_json, tags_json, is_favorite)
                VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    name = excluded.name, updated_at = excluded.updated_at,
                    status = excluded.status, source = excluded.source, notes = excluded.notes,
                    plan_json = excluded.plan_json, hardware_json = excluded.hardware_json,
                    tags_json = excluded.tags_json, is_favorite = excluded.is_favorite
                """,
                (
                    record.id, record.name, record.created_at, record.updated_at, record.status,
                    record.source, record.notes, json.dumps(record.plan, ensure_ascii=False),
                    json.dumps(record.hardware, ensure_ascii=False),
                    json.dumps(record.tags, ensure_ascii=False),
                    1 if record.is_favorite else 0,
                ),
            )
            if history_action:
                self._db.conn.execute(
                    "INSERT INTO profile_history(profile_id, ts, action, details) VALUES(?, ?, ?, ?)",
                    (record.id, now, history_action, history_details),
                )
        return record

    def delete(self, profile_id: str) -> None:
        with self._db.conn:
            self._db.conn.execute("DELETE FROM profiles WHERE id = ?", (profile_id,))
            self._db.conn.execute("DELETE FROM profile_history WHERE profile_id = ?", (profile_id,))

    def set_status(self, profile_id: str, status: str, note: str = "") -> bool:
        record = self.get(profile_id)
        if record is None:
            return False
        record.status = status
        self.save(record, "status", note or status)
        return True

    def add_history(self, profile_id: str, action: str, details: str = "") -> None:
        with self._db.conn:
            self._db.conn.execute(
                "INSERT INTO profile_history(profile_id, ts, action, details) VALUES(?, ?, ?, ?)",
                (profile_id, utc_now(), action, details),
            )

    def history(self, profile_id: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
        if profile_id:
            rows = self._db.query(
                "SELECT * FROM profile_history WHERE profile_id = ? ORDER BY id DESC LIMIT ?",
                (profile_id, limit),
            )
        else:
            rows = self._db.query("SELECT * FROM profile_history ORDER BY id DESC LIMIT ?", (limit,))
        return [dict(row) for row in rows]


class TestRunRepository:
    def __init__(self, db: Any) -> None:
        self._db = db

    def save(self, run: TestRun) -> TestRun:
        if not run.id:
            run.id = new_id("t_")
        with self._db.conn:
            self._db.conn.execute(
                "INSERT INTO test_runs(id, profile_id, created_at, status, payload) VALUES(?, ?, ?, ?, ?) "
                "ON CONFLICT(id) DO UPDATE SET profile_id = excluded.profile_id, status = excluded.status, "
                "payload = excluded.payload",
                (run.id, run.profile_id, run.started_at or utc_now(), run.status, json.dumps(run.to_dict(), ensure_ascii=False)),
            )
        return run

    def list(self, profile_id: str | None = None) -> list[TestRun]:
        if profile_id:
            rows = self._db.query("SELECT payload FROM test_runs WHERE profile_id = ? ORDER BY created_at DESC", (profile_id,))
        else:
            rows = self._db.query("SELECT payload FROM test_runs ORDER BY created_at DESC")
        result: list[TestRun] = []
        for row in rows:
            try:
                payload = json.loads(row["payload"])
                known = set(TestRun.__dataclass_fields__)
                result.append(TestRun(**{k: v for k, v in payload.items() if k in known}))
            except (TypeError, ValueError):
                log.warning("Malformed test run payload skipped")
        return result

    def get(self, run_id: str) -> TestRun | None:
        for run in self.list():
            if run.id == run_id:
                return run
        return None

    def delete(self, run_id: str) -> None:
        with self._db.conn:
            self._db.conn.execute("DELETE FROM test_runs WHERE id = ?", (run_id,))

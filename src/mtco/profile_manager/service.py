"""Profile lifecycle on top of SQLite, with portable JSON import/export."""

from __future__ import annotations

import copy
import csv
import json
from pathlib import Path
from typing import Any

from mtco import APP_NAME, __version__
from mtco.core.errors import ProfileError
from mtco.core.logging_config import get_logger
from mtco.core.models import HardwareSnapshot, ProfileRecord, TestStatus, TimingPlan, utc_now
from mtco.database.repositories import ProfileRepository
from mtco.timing_engine.definitions import TIMING_SPECS

log = get_logger(__name__)

SCHEMA = "mtco.profile/1"


class ProfileService:
    def __init__(self, repository: ProfileRepository) -> None:
        self.repo = repository

    def list(self) -> list[ProfileRecord]:
        return self.repo.list()

    def get(self, profile_id: str) -> ProfileRecord | None:
        return self.repo.get(profile_id)

    def save_plan(
        self,
        plan: TimingPlan,
        hardware: HardwareSnapshot | dict[str, Any] | None = None,
        *,
        name: str = "",
        notes: str = "",
        tags: list[str] | None = None,
        source: str = "calculator",
        profile_id: str = "",
    ) -> ProfileRecord:
        plan_dict = copy.deepcopy(plan.to_dict())
        hardware_dict: dict[str, Any] = {}
        if isinstance(hardware, HardwareSnapshot):
            hardware_dict = hardware.to_dict()
        elif isinstance(hardware, dict):
            hardware_dict = copy.deepcopy(hardware)
        existing = self.repo.get(profile_id) if profile_id else None
        if existing is not None:
            record = existing
            record.plan = plan_dict
            record.hardware = hardware_dict or existing.hardware
            if name:
                record.name = name
            if notes:
                record.notes = notes
            if tags is not None:
                record.tags = list(tags)
            record.source = source
            action = "updated"
        else:
            record = ProfileRecord(
                name=(name or plan.name or "Memory profile").strip(),
                status=TestStatus.UNTESTED.value,
                source=source,
                notes=notes,
                plan=plan_dict,
                hardware=hardware_dict,
                tags=list(tags or []),
            )
            action = "created"
        record = self.repo.save(record, action, f"{plan.tier} / {plan.frequency_mts} MT/s; {action}")
        record.plan["profile_id"] = record.id
        self.repo.save(record)
        return record

    def update_meta(
        self, profile_id: str, *, name: str | None = None, notes: str | None = None,
        tags: list[str] | None = None, status: str | None = None,
        is_favorite: bool | None = None,
    ) -> ProfileRecord:
        record = self.repo.get(profile_id)
        if record is None:
            raise ProfileError("Профиль не найден.")
        if name is not None:
            if not name.strip():
                raise ProfileError("Имя профиля не может быть пустым.")
            record.name = name.strip()
        if notes is not None:
            record.notes = notes
        if tags is not None:
            record.tags = list(tags)
        if status is not None:
            record.status = status
        if is_favorite is not None:
            record.is_favorite = bool(is_favorite)
        record = self.repo.save(record, "edited", "Изменены метаданные профиля.")
        return record

    def delete(self, profile_id: str) -> None:
        self.repo.delete(profile_id)

    def set_status(self, profile_id: str, status: str, note: str = "") -> None:
        if status not in {s.value for s in TestStatus}:
            raise ProfileError(f"Недопустимый статус профиля: {status}")
        if not self.repo.set_status(profile_id, status, note):
            raise ProfileError("Профиль не найден.")

    def history(self, profile_id: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
        return self.repo.history(profile_id, limit)

    # ------------------------------------------------------------ import/export
    def export_payload(self, record: ProfileRecord) -> dict[str, Any]:
        return {
            "schema": SCHEMA,
            "app": APP_NAME,
            "app_version": __version__,
            "exported_at": utc_now(),
            "profile": {
                "id": record.id,
                "name": record.name,
                "created_at": record.created_at,
                "updated_at": record.updated_at,
                "status": record.status,
                "source": record.source,
                "notes": record.notes,
                "plan": copy.deepcopy(record.plan),
                "hardware": copy.deepcopy(record.hardware),
                "tags": list(record.tags),
                "is_favorite": bool(record.is_favorite),
            },
        }

    def export_json(self, profile_id: str, destination: str | Path) -> Path:
        record = self.repo.get(profile_id)
        if record is None:
            raise ProfileError("Профиль не найден.")
        path = Path(destination)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.export_payload(record), ensure_ascii=False, indent=2), encoding="utf-8")
        self.repo.add_history(profile_id, "exported_json", str(path))
        return path

    def import_payload(self, payload: dict[str, Any], *, name_override: str = "") -> ProfileRecord:
        if not isinstance(payload, dict):
            raise ProfileError("Импортируемый JSON должен быть объектом.")
        raw = payload.get("profile") if isinstance(payload.get("profile"), dict) else payload
        if not isinstance(raw, dict):
            raise ProfileError("В JSON нет объекта profile.")
        plan = raw.get("plan")
        if not isinstance(plan, dict) or not plan.get("timings") or not plan.get("memory_type"):
            raise ProfileError("В профиле нет корректного плана таймингов (plan.timings / plan.memory_type).")
        name = (name_override or str(raw.get("name") or "Imported profile")).strip()
        if not name:
            name = "Imported profile"
        # Always create a new id on import so an existing profile is never silently overwritten.
        record = ProfileRecord(
            name=name + " (imported)",
            status=TestStatus.UNTESTED.value,
            source="import",
            notes=str(raw.get("notes") or ""),
            plan=copy.deepcopy(plan),
            hardware=copy.deepcopy(raw.get("hardware") or {}),
            tags=[str(t) for t in (raw.get("tags") or [])],
        )
        record = self.repo.save(record, "imported", f"Импортирован профиль «{name}»; статус сброшен в untested.")
        record.plan["profile_id"] = record.id
        self.repo.save(record)
        return record

    def import_json(self, path: str | Path) -> ProfileRecord:
        file_path = Path(path)
        try:
            payload = json.loads(file_path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as exc:
            raise ProfileError(f"Не удалось прочитать JSON профиля: {exc}") from exc
        return self.import_payload(payload)

    def export_profiles_json(self, destination: str | Path, profile_ids: list[str] | None = None) -> Path:
        records = [self.repo.get(pid) for pid in (profile_ids or [r.id for r in self.repo.list()])]
        existing = [r for r in records if r is not None]
        payload = {
            "schema": "mtco.profiles-bundle/1",
            "app": APP_NAME,
            "app_version": __version__,
            "exported_at": utc_now(),
            "profiles": [self.export_payload(r)["profile"] | {"id": r.id} for r in existing],
        }
        path = Path(destination)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return path

    def import_bundle_json(self, path: str | Path) -> int:
        file_path = Path(path)
        try:
            payload = json.loads(file_path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as exc:
            raise ProfileError(f"Не удалось прочитать JSON: {exc}") from exc
        imported = 0
        if isinstance(payload, dict) and isinstance(payload.get("profiles"), list):
            for item in payload["profiles"]:
                self.import_payload({"profile": item} if "plan" not in item else item)
                imported += 1
        elif isinstance(payload, dict) and isinstance(payload.get("records"), list):
            for item in payload["records"]:
                self.import_payload(item if isinstance(item, dict) else {})
                imported += 1
        else:
            self.import_payload(payload)
            imported = 1
        return imported

    def export_csv(self, destination: str | Path, profile_ids: list[str] | None = None) -> Path:
        records = [self.repo.get(pid) for pid in (profile_ids or [r.id for r in self.repo.list()])]
        existing = [r for r in records if r is not None]
        all_timing_keys: list[str] = []
        for record in existing:
            for key in (record.plan.get("timings") or {}):
                if key not in all_timing_keys:
                    all_timing_keys.append(key)
        # Stable canonical ordering, extras afterwards.
        canonical_order = [spec.key for spec in TIMING_SPECS]
        ordered_keys = [k for k in canonical_order if k in all_timing_keys] + sorted(k for k in all_timing_keys if k not in canonical_order)
        voltage_keys: list[str] = []
        for record in existing:
            for key in (record.plan.get("voltages") or {}):
                if key not in voltage_keys:
                    voltage_keys.append(key)
        columns = [
            "id", "name", "status", "tier", "goal", "memory_type", "frequency_mts",
            "ic_label", "platform_profile", "gear", "fclk_mhz", "uclk_mode",
            "cas_latency_ns_est", "bandwidth_gbs_theoretical", "risk", "risk_score",
            "stability_advice", "notes", "warnings", "created_at", "updated_at",
        ] + ordered_keys + [f"voltage_{k}" for k in sorted(voltage_keys)]
        path = Path(destination)
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", newline="", encoding="utf-8-sig") as handle:
            writer = csv.DictWriter(handle, fieldnames=columns, extrasaction="ignore")
            writer.writeheader()
            for record in existing:
                plan = record.plan
                row: dict[str, Any] = {
                    "id": record.id,
                    "name": record.name,
                    "status": record.status,
                    "tier": plan.get("tier", ""),
                    "goal": plan.get("goal", ""),
                    "memory_type": plan.get("memory_type", ""),
                    "frequency_mts": plan.get("frequency_mts", ""),
                    "ic_label": plan.get("ic_label", ""),
                    "platform_profile": plan.get("platform_profile", ""),
                    "gear": plan.get("gear", ""),
                    "fclk_mhz": plan.get("fclk_mhz") or "",
                    "uclk_mode": plan.get("uclk_mode", ""),
                    "cas_latency_ns_est": plan.get("cas_latency_ns", ""),
                    "bandwidth_gbs_theoretical": plan.get("bandwidth_gbs", ""),
                    "risk": plan.get("risk", ""),
                    "risk_score": plan.get("risk_score", ""),
                    "stability_advice": plan.get("stability_advice", ""),
                    "notes": " | ".join(plan.get("notes") or []),
                    "warnings": " | ".join(plan.get("warnings") or []),
                    "created_at": record.created_at,
                    "updated_at": record.updated_at,
                }
                for key, value in (plan.get("timings") or {}).items():
                    row[key] = value
                for key, value in (plan.get("voltages") or {}).items():
                    row[f"voltage_{key}"] = value
                writer.writerow(row)
        return path

    # ---------------------------------------------------------------- compare
    def compare(self, left: ProfileRecord, right: ProfileRecord) -> list[dict[str, Any]]:
        lp, rp = left.plan or {}, right.plan or {}
        rows: list[dict[str, Any]] = []

        def add(name: str, a: Any, b: Any, unit: str = "") -> None:
            rows.append({"parameter": name, "left": a, "right": b, "unit": unit, "same": a == b})

        add("frequency_mts", lp.get("frequency_mts"), rp.get("frequency_mts"), "MT/s")
        for key in ("tCL", "tRCD", "tRP", "tRAS", "CommandRate"):
            add(key, (lp.get("timings") or {}).get(key), (rp.get("timings") or {}).get(key))
        timing_keys = list((lp.get("timings") or {}).keys()) + [k for k in (rp.get("timings") or {}) if k not in (lp.get("timings") or {})]
        for key in timing_keys:
            if key in {"tCL", "tRCD", "tRP", "tRAS", "CommandRate"}:
                continue
            add(key, (lp.get("timings") or {}).get(key), (rp.get("timings") or {}).get(key))
        voltage_keys = sorted(set((lp.get("voltages") or {}).keys()) | set((rp.get("voltages") or {}).keys()))
        for key in voltage_keys:
            add(f"voltage_{key}", (lp.get("voltages") or {}).get(key), (rp.get("voltages") or {}).get(key), "V")
        add("cas_latency_ns_est", lp.get("cas_latency_ns"), rp.get("cas_latency_ns"), "ns")
        add("bandwidth_gbs_theoretical", lp.get("bandwidth_gbs"), rp.get("bandwidth_gbs"), "GB/s")
        add("risk", lp.get("risk"), rp.get("risk"))
        add("risk_score", lp.get("risk_score"), rp.get("risk_score"))
        return rows

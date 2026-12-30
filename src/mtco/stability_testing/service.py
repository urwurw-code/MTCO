"""Stability test orchestration with conservative, evidence-based statuses.

No test tool is bundled.  Launching a tool never applies any BIOS/memory
settings.  A profile is marked PASS only when the user explicitly confirms a
clean run (or a future adapter gains a verified structured-result parser);
non-zero exit codes and detected error lines mark a run FAILED automatically.
Anything else stays ABORTED/INCONCLUSIVE instead of a false PASS.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

from mtco.core.errors import MtcoError
from mtco.core.logging_config import get_logger
from mtco.core.models import TestRun, TestStatus, utc_now
from mtco.core.settings import SettingsService
from mtco.database.repositories import ProfileRepository, TestRunRepository
from mtco.stability_testing.adapters import ADAPTERS, ADAPTER_BY_ID, ToolAdapter, find_tool_executable

log = get_logger(__name__)

STABILITY_WARNINGS = [
    "Перед разгоном памяти сохраните резервную копию важных данных: нестабильная память может незаметно повредить файлы.",
    "MTCO не изменяет BIOS и не применяет профили. Настройки вводятся вручную в BIOS; после ошибок верните исходный профиль.",
    "Ни один стресс-тест не гарантирует стабильность навсегда: ошибки могут проявиться при нагреве, долгой работе или другом наборе приложений.",
    "Автоматический статус FAILED выставляется при ненулевом коде выхода или найденных в логе признаках ошибок. PASS требует ручного подтверждения по отчёту инструмента.",
]

_ERROR_RE = re.compile(
    r"(?i)(\berrors?\b[^\n]{0,30}\b[1-9]\d*\b|\b[1-9]\d*\s+errors?\b|\bfail(?:ed|ure)?\b|\bmismatch\b|\bcorrupt(?:ion|ed)?\b|\bошибк|\bсбой|\bнесоответств)"
)


class StabilityToolError(MtcoError):
    pass


def _split_arguments(text: str) -> list[str]:
    text = (text or "").strip()
    if not text:
        return []
    try:
        parts = shlex.split(text, posix=False)
    except ValueError as exc:
        raise StabilityToolError(f"Не удалось разобрать аргументы командной строки: {exc}") from exc
    # On Windows shlex with posix=False preserves quote characters; strip a
    # matching outer pair only.
    cleaned: list[str] = []
    for part in parts:
        if len(part) >= 2 and part[0] == part[-1] and part[0] in {'"', "'"}:
            part = part[1:-1]
        cleaned.append(part)
    return cleaned


def _new_log_file(log_dir: Path, run_id: str) -> tuple[Path, Any]:
    log_dir.mkdir(parents=True, exist_ok=True)
    path = log_dir / f"test-{run_id}.out"
    stream = open(path, "w", encoding="utf-8", errors="replace")
    return path, stream


class StabilityService:
    def __init__(
        self,
        settings: SettingsService,
        profiles: ProfileRepository,
        tests: TestRunRepository,
        *,
        data_dir: Path | None = None,
        evidence: Any = None,
        monitor_interval_s: float = 30.0,
        monitor_start_delay_s: float = 8.0,
    ) -> None:
        self.settings = settings
        self.profiles = profiles
        self.tests = tests
        self._data_dir = data_dir
        self._processes: dict[str, subprocess.Popen[bytes]] = {}
        self._run_meta: dict[str, dict[str, Any]] = {}
        self.evidence = evidence
        self.monitor_interval_s = max(0.05, float(monitor_interval_s))
        self.monitor_start_delay_s = max(0.0, float(monitor_start_delay_s))

    # ------------------------------------------------------------- discovery
    def configured_paths(self) -> dict[str, str]:
        raw = self.settings.get("stability_tool_paths", {})
        if isinstance(raw, str):
            try:
                raw = json.loads(raw)
            except ValueError:
                raw = {}
        return {str(k): str(v) for k, v in (raw or {}).items()}

    def set_configured_path(self, tool_id: str, path: str) -> None:
        if tool_id not in ADAPTER_BY_ID:
            raise StabilityToolError(f"Неизвестный инструмент: {tool_id}")
        paths = self.configured_paths()
        if path:
            paths[tool_id] = path
        else:
            paths.pop(tool_id, None)
        self.settings.set("stability_tool_paths", paths)

    def tools(self) -> list[dict[str, Any]]:
        configured = self.configured_paths()
        result: list[dict[str, Any]] = []
        for adapter in ADAPTERS:
            detected = find_tool_executable(adapter, configured.get(adapter.id, ""))
            result.append(
                {
                    "id": adapter.id,
                    "name": adapter.name,
                    "kind": adapter.kind,
                    "can_launch": adapter.can_launch,
                    "detected_path": str(detected) if detected else "",
                    "configured_path": configured.get(adapter.id, ""),
                    "description": adapter.description_ru,
                    "note": adapter.note_ru,
                    "website": adapter.website,
                    "available": bool(detected) if adapter.can_launch else False,
                }
            )
        return result

    # ---------------------------------------------------------------- launch
    def launch(
        self,
        tool_id: str,
        *,
        profile_id: str = "",
        exe_path: str = "",
        arguments: str = "",
    ) -> TestRun:
        adapter = ADAPTER_BY_ID.get(tool_id)
        if adapter is None:
            raise StabilityToolError(f"Неизвестный инструмент: {tool_id}")
        if not adapter.can_launch:
            raise StabilityToolError(
                f"{adapter.name} не запускается из Windows: это загрузочный инструмент. "
                "Запустите его отдельно и зафиксируйте результат вручную."
            )
        configured = self.configured_paths().get(tool_id, "")
        executable = find_tool_executable(adapter, exe_path or configured)
        if executable is None:
            raise StabilityToolError(
                f"Исполняемый файл {adapter.name} не найден. Укажите путь к нему в поле «Путь к инструменту»."
            )
        args = _split_arguments(arguments)
        profile = self.profiles.get(profile_id) if profile_id else None
        if profile_id and profile is None:
            raise StabilityToolError("Выбранный профиль не найден в базе.")
        run = TestRun(
            profile_id=profile_id,
            profile_name=profile.name if profile else "",
            tool=adapter.name,
            tool_path=str(executable),
            status=TestStatus.RUNNING.value,
            started_at=utc_now(),
            command=subprocess.list2cmdline([str(executable), *args]),
            notes="Процесс запущен; ожидание завершения. Пользователь должен выбрать тест памяти в окне инструмента, если он интерактивный.",
        )
        run = self.tests.save(run)
        if self._data_dir is not None:
            log_dir_path = Path(self._data_dir) / "logs"
        else:
            log_dir_path = Path(self.profiles._db.path).parent / "logs" if hasattr(self.profiles, "_db") else Path.cwd() / "logs"
        out_path, stream = _new_log_file(log_dir_path, run.id)
        run.log_path = str(out_path)
        popen_kwargs: dict[str, Any] = {
            "cwd": str(executable.parent),
            "stdout": stream,
            "stderr": subprocess.STDOUT,
            "stdin": subprocess.DEVNULL,
        }
        if os.name == "nt":
            popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        try:
            proc = subprocess.Popen([str(executable), *args], **popen_kwargs)
        except OSError as exc:
            stream.close()
            run.status = TestStatus.ABORTED.value
            run.finished_at = utc_now()
            run.notes = f"Не удалось запустить процесс: {exc}"
            self.tests.save(run)
            raise StabilityToolError(f"Не удалось запустить {adapter.name}: {exc}") from exc
        finally:
            try:
                stream.close()
            except Exception:
                pass
        self._processes[run.id] = proc
        self._run_meta[run.id] = {
            "adapter": adapter,
            "cwd": executable.parent,
            "started_ts": time.time(),
            "profile_id": profile_id,
            "run_obj": run,
        }
        self._start_monitor(run.id, proc, log_dir_path)
        self.tests.save(run)
        return run

    def poll(self, run_id: str) -> tuple[bool, int | None]:
        """Return (still_running, exit_code) for a launched run."""
        proc = self._processes.get(run_id)
        if proc is None:
            run = self.tests.get(run_id)
            return (False, run.exit_code if run else None)
        code = proc.poll()
        return (code is None, code)

    def running_ids(self) -> list[str]:
        return [run_id for run_id, proc in self._processes.items() if proc.poll() is None]

    # ------------------------------------------------------ background monitor
    def _start_monitor(self, run_id: str, proc: subprocess.Popen[bytes], log_dir: Path) -> None:
        if self.evidence is None:
            return
        meta = self._run_meta.get(run_id)
        if meta is None:
            return
        samples: list[dict[str, Any]] = []
        stop = threading.Event()
        metrics_path = log_dir / f"test-{run_id}.metrics.jsonl"
        try:
            metrics_path.parent.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        thread = threading.Thread(
            target=self._monitor_loop,
            args=(proc, stop, samples, metrics_path),
            daemon=True,
            name=f"mtco-stability-monitor-{run_id}",
        )
        meta.update({"samples": samples, "monitor_event": stop, "metrics_path": str(metrics_path), "monitor_thread": thread})
        thread.start()

    def _monitor_loop(
        self, proc: subprocess.Popen[bytes], stop: threading.Event,
        samples: list[dict[str, Any]], metrics_path: Path,
    ) -> None:
        delay = self.monitor_start_delay_s
        while not stop.wait(delay):
            delay = self.monitor_interval_s
            if proc.poll() is not None or self.evidence is None:
                break
            try:
                sample = self.evidence.sample_temperatures()
                item = sample.to_dict() if hasattr(sample, "to_dict") else dict(sample)
            except Exception as exc:  # monitoring must never break the test run
                log.debug("Stability monitor sample failed: %s", exc)
                continue
            samples.append(item)
            try:
                with open(metrics_path, "a", encoding="utf-8") as handle:
                    handle.write(json.dumps(item, ensure_ascii=False) + "\n")
            except OSError:
                pass

    # --------------------------------------------------------------- evidence
    def collect_log_candidates(self, run_id: str) -> list[Path]:
        meta = self._run_meta.get(run_id, {})
        adapter: ToolAdapter | None = meta.get("adapter")
        cwd: Path | None = meta.get("cwd")
        started = float(meta.get("started_ts", 0))
        candidates: list[Path] = []
        run = self.tests.get(run_id)
        if run and run.log_path:
            p = Path(run.log_path)
            if p.is_file():
                candidates.append(p)
        if adapter and cwd and cwd.is_dir():
            try:
                files: list[Path] = []
                for pattern in adapter.log_globs:
                    files.extend(cwd.glob(pattern))
                for p in files:
                    try:
                        if p.is_file() and p.stat().st_mtime >= started - 2:
                            candidates.append(p)
                    except OSError:
                        continue
            except OSError:
                pass
        # Keep unique, newest first, bounded.
        unique: dict[str, Path] = {}
        for p in candidates:
            try:
                key = str(p.resolve()).lower()
            except OSError:
                key = str(p).lower()
            prev = unique.get(key)
            try:
                if prev is None or p.stat().st_mtime > prev.stat().st_mtime:
                    unique[key] = p
            except OSError:
                unique.setdefault(key, p)
        ordered = sorted(unique.values(), key=lambda p: (p.suffix.lower() != ".out",), reverse=False)
        return ordered[:8]

    @staticmethod
    def _scan_errors(paths: list[Path]) -> tuple[int, list[Path]]:
        count = 0
        scanned: list[Path] = []
        for path in paths:
            if path.suffix.lower() in {".exe", ".dll", ".bin", ".sys", ".png", ".jpg", ".zip"}:
                continue
            try:
                size = path.stat().st_size
                if size > 8_000_000:
                    continue
                with open(path, "r", encoding="utf-8", errors="replace") as handle:
                    text = handle.read(2_000_000)
            except OSError:
                continue
            scanned.append(path)
            for line in text.splitlines():
                if len(line) > 400:
                    continue
                if _ERROR_RE.search(line):
                    count += 1
        return count, scanned

    def finalize(
        self,
        run_id: str,
        exit_code: int | None,
        *,
        manual_status: str | None = None,
        manual_errors: int | None = None,
        notes: str = "",
        evidence_path: str = "",
    ) -> TestRun:
        run = self.tests.get(run_id)
        if run is None:
            raise StabilityToolError("Запуск теста не найден.")
        meta = self._run_meta.get(run_id, {})
        candidates = self.collect_log_candidates(run_id)
        if evidence_path:
            extra = Path(evidence_path)
            if extra.is_file():
                candidates.insert(0, extra)
            elif evidence_path.strip():
                notes = (notes + f" Указанный файл отчёта не найден: {evidence_path}.").strip()
        started_ts = meta.get("started_ts")
        stop_event = meta.get("monitor_event")
        if stop_event is not None:
            stop_event.set()
        monitor_thread = meta.get("monitor_thread")
        if monitor_thread is not None:
            monitor_thread.join(timeout=2.0)
        samples = list(meta.get("samples") or [])
        cpu_temps = [float(item["cpu_c"]) for item in samples if item.get("cpu_c") is not None]
        spd_temps = [float(item["spd_c"]) for item in samples if item.get("spd_c") is not None]
        max_cpu_temp = max(cpu_temps) if cpu_temps else None
        max_spd_temp = max(spd_temps) if spd_temps else None
        whea_count: int | None = None
        whea_events: list[dict[str, Any]] = []
        if self.evidence is not None and started_ts:
            try:
                whea_count, whea_events = self.evidence.whea_errors_since(float(started_ts))
            except Exception as exc:
                log.warning("WHEA evidence collection failed: %s", exc)
                whea_count, whea_events = None, []
        scanned: list[Path] = []
        detected = 0
        if manual_errors is None:
            detected, scanned = self._scan_errors(candidates)
            errors = detected
            evidence = f"auto: просканировано файлов: {len(scanned)}; строк-кандидатов с признаками ошибок: {detected}."
            evidence_source = "auto_log_heuristic"
        else:
            errors = int(manual_errors)
            evidence = "user: число ошибок указано пользователем."
            evidence_source = "user_confirmed"
        sanitized_manual = manual_status if manual_status in {TestStatus.PASSED.value, TestStatus.FAILED.value, TestStatus.ABORTED.value} else None
        if sanitized_manual:
            status = sanitized_manual
        elif exit_code not in (None, 0):
            status = TestStatus.FAILED.value
        elif errors > 0:
            status = TestStatus.FAILED.value
        elif whea_count and whea_count > 0:
            status = TestStatus.FAILED.value
        else:
            # Conservative default: a clean exit/no error lines is NOT proof of
            # a clean memory test, especially for interactive tools.
            status = TestStatus.ABORTED.value
        run.status = status
        run.finished_at = utc_now()
        run.exit_code = exit_code
        run.errors = errors
        run.whea_errors = whea_count
        run.whea_events = list(whea_events or [])
        run.max_cpu_temp_c = max_cpu_temp
        run.max_spd_temp_c = max_spd_temp
        run.monitor_samples = len(samples)
        run.duration_s = round(max(0.0, time.time() - float(started_ts)), 2) if started_ts else None
        run.monitor_path = str(meta.get("metrics_path") or "") if samples else ""
        if scanned:
            run.log_path = str(scanned[0])
        elif evidence_path and Path(evidence_path).is_file():
            run.log_path = evidence_path
        monitor_bits: list[str] = []
        if self.evidence is not None:
            monitor_bits.append(
                "WHEA-Logger: " + ("недоступно" if whea_count is None else str(whea_count))
            )
            monitor_bits.append(f"температурных проб: {len(samples)}")
            if max_cpu_temp is not None:
                monitor_bits.append(f"ACPI thermal zone max {max_cpu_temp:g} °C")
            if max_spd_temp is not None:
                monitor_bits.append(f"SPD hub max {max_spd_temp:g} °C")
        ev_all = evidence + (" " + "; ".join(monitor_bits) + "." if monitor_bits else "") + " " + notes
        run.evidence = ev_all.strip()
        run.error_count_source = evidence_source
        if not run.notes:
            run.notes = "Статус выставлен по коду выхода и/или логу; это не гарантия стабильности."
        if whea_count and whea_count > 0:
            run.notes = (run.notes + " Во время теста зафиксированы события WHEA-Logger; проверьте журнал System и предыдущий стабильный профиль.").strip()
        self.tests.save(run)
        self._processes.pop(run_id, None)
        self._run_meta.pop(run_id, None)
        if run.profile_id:
            self._update_profile_status(
                run.profile_id, status, run,
                f"Тест {run.tool} ({run.id}): {status}; ошибок по свидетельству: {errors or 0}; {run.error_count_source}.",
            )
        return run

    def record_external(
        self,
        tool_id: str,
        *,
        profile_id: str = "",
        passed: bool,
        errors: int | None = None,
        evidence_path: str = "",
        notes: str = "",
    ) -> TestRun:
        """Record a result from a bootable tool or an interactive test.

        The caller must explicitly confirm PASS/FAIL; this method only stores
        the user's assertion plus the evidence path/count.
        """
        adapter = ADAPTER_BY_ID.get(tool_id)
        if adapter is None:
            raise StabilityToolError(f"Неизвестный инструмент: {tool_id}")
        profile = self.profiles.get(profile_id) if profile_id else None
        if profile_id and profile is None:
            raise StabilityToolError("Выбранный профиль не найден в базе.")
        run = TestRun(
            profile_id=profile_id,
            profile_name=profile.name if profile else "",
            tool=adapter.name,
            status=TestStatus.PASSED.value if passed else TestStatus.FAILED.value,
            started_at=utc_now(),
            finished_at=utc_now(),
            errors=errors,
            log_path=evidence_path,
            command="",
            notes=notes,
            evidence="user-confirmed result; not produced automatically by MTCO.",
            error_count_source="user_confirmed" if errors is not None else "not_recorded",
        )
        run = self.tests.save(run)
        if profile_id:
            self._update_profile_status(
                profile_id, run.status, run,
                f"Результат пользователя: {adapter.name} ({run.id}) → {run.status}; ошибки: {errors if errors is not None else 'не записаны'}. Подтверждено вручную.",
            )
        return run

    def _update_profile_status(self, profile_id: str, status: str, run: TestRun, note: str) -> None:
        profile = self.profiles.get(profile_id)
        if profile is None:
            return
        profile.status = status
        self.profiles.save(profile, "test_status", note)

    def attach_profile(self, run_id: str, profile_id: str) -> None:
        run = self.tests.get(run_id)
        if run is None:
            return
        run.profile_id = profile_id
        profile = self.profiles.get(profile_id)
        run.profile_name = profile.name if profile else ""
        self.tests.save(run)
        if profile is not None and run.status in {TestStatus.PASSED.value, TestStatus.FAILED.value}:
            self._update_profile_status(profile_id, run.status, run, f"Тест {run.tool} ({run.id}) привязан к профилю: {run.status}.")

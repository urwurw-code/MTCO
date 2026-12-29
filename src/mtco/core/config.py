"""Runtime paths and process-wide configuration.

All writable data (SQLite database, logs, exported profiles) lives under a
single data directory.  Tests and portable runs can override it with the
``MTCO_DATA_DIR`` environment variable or ``--data-dir``.

The preferred location is ``%LOCALAPPDATA%\\MTCO`` on Windows.  Since an
application must still start when that folder is blocked (permissions,
security software, roaming profiles, a file occupying the path, ...), the
data directory is selected from a short list of candidates.  Every candidate
is actually tested for writability before it is accepted, and a fallback is
recorded in the configuration so the UI and the log can tell the user where
the data went.
"""

from __future__ import annotations

import os
import sys
import tempfile
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Sequence

from mtco import APP_NAME, APP_SHORT, __version__
from mtco.core.errors import DataDirectoryError

DATA_SUBDIRS = ("logs", "exports", "spd")


def _absolute(raw: str | os.PathLike[str]) -> Path:
    path = Path(raw).expanduser()
    try:
        return path.resolve()
    except OSError:
        return path.absolute()


def candidate_data_dirs() -> list[Path]:
    """Return writable-data candidates in order of preference.

    An explicit override (environment variable or ``--data-dir``) is tried
    first, but is *not* the only option: if it is unusable the application
    falls back to user-profile locations, a portable folder next to the EXE
    and finally the temporary directory.
    """
    candidates: list[Path] = []

    def add(raw: str | os.PathLike[str] | None) -> None:
        if raw is None or str(raw) == "":
            return
        path = _absolute(raw)
        if path not in candidates:
            candidates.append(path)

    add(os.environ.get("MTCO_DATA_DIR"))
    if sys.platform == "win32":
        local = os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local")
        roaming = os.environ.get("APPDATA") or (Path.home() / "AppData" / "Roaming")
        add(Path(local) / APP_SHORT)
        add(Path(roaming) / APP_SHORT)
        add(Path.home() / APP_SHORT)
    else:
        xdg = os.environ.get("XDG_DATA_HOME")
        if xdg:
            add(Path(xdg) / APP_SHORT)
        add(Path.home() / ".local" / "share" / APP_SHORT)
        add(Path.home() / f".{APP_SHORT.lower()}")
    if getattr(sys, "frozen", False):
        # Portable copy: keep data beside MTCO.exe when that folder is writable.
        add(Path(sys.executable).resolve().parent / f"{APP_SHORT}-data")
    add(Path(tempfile.gettempdir()) / APP_SHORT)
    return candidates


def ensure_writable_dir(path: str | os.PathLike[str]) -> Path:
    """Create *path* and prove that files can be created inside it.

    A successful ``mkdir`` alone is not enough: network/roaming profiles and
    restrictive policies can allow directory creation but reject file writes.
    Exactly one uniquely named probe file is created and removed.  Do *not* use
    ``tempfile.mkstemp`` here: on Windows its internal retry loop treats
    ``PermissionError`` as a name collision when ``os.access(dir, W_OK)`` is
    misleadingly true, retrying up to billions of names and hanging startup.
    """
    target = Path(path)
    target.mkdir(parents=True, exist_ok=True)
    if not target.is_dir():
        raise NotADirectoryError(f"{target} не является папкой")
    probe = target / f".mtco-write-{os.getpid()}-{uuid.uuid4().hex}.tmp"
    try:
        with open(probe, "xb") as handle:
            handle.write(b"mtco")
            handle.flush()
    except OSError:
        try:
            probe.unlink()
        except OSError:
            pass
        raise
    try:
        probe.unlink()
    except OSError:
        # The file was created, so the directory is writable; a leftover
        # probe is harmless and must not turn a working folder into a failure.
        pass
    return target


def prepare_data_dir(path: str | os.PathLike[str]) -> Path:
    """Create the complete data layout and prove that all of it is writable.

    A candidate is accepted only when the root *and* every subdirectory used by
    the application can be created and written to.  On locked-down profiles
    file creation in an existing folder may succeed while creating a new
    subfolder is denied; checking the root alone would accept such a location
    and then fail later during startup.
    """
    root = ensure_writable_dir(path)
    for name in DATA_SUBDIRS:
        ensure_writable_dir(root / name)
    return root


@dataclass(frozen=True)
class DataDirChoice:
    path: Path
    fallback: bool
    warnings: tuple[str, ...] = ()


def select_data_dir(candidates: Sequence[str | os.PathLike[str]] | None = None) -> DataDirChoice:
    """Pick the first writable candidate; raise if none is usable."""
    options = [_absolute(item) for item in (candidates if candidates is not None else candidate_data_dirs())]
    # Keep the first occurrence of each path, preserving priority.
    unique: list[Path] = []
    for item in options:
        if item not in unique:
            unique.append(item)
    warnings: list[str] = []
    for index, option in enumerate(unique):
        try:
            prepare_data_dir(option)
        except OSError as exc:
            warnings.append(f"{option}: {exc}")
            continue
        return DataDirChoice(path=option, fallback=index > 0, warnings=tuple(warnings))
    details = "; ".join(warnings) or "нет доступных кандидатов"
    raise DataDirectoryError(
        "Не удалось найти папку, доступную для записи данных MTCO. Проверены пути: "
        f"{details}. Укажите доступную папку параметром --data-dir \"D:\\MTCO-Data\" "
        "или переменной окружения MTCO_DATA_DIR."
    )


def _default_data_dir() -> Path:
    return select_data_dir().path


def package_data_dir() -> Path:
    """Directory with bundled JSON seeds (works in source and PyInstaller)."""
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidate = Path(meipass) / "mtco" / "data"
        if candidate.exists():
            return candidate
    return Path(__file__).resolve().parents[1] / "data"


@dataclass
class AppPaths:
    root: Path

    @property
    def db_path(self) -> Path:
        return self.root / "mtco.db"

    @property
    def log_dir(self) -> Path:
        return self.root / "logs"

    @property
    def export_dir(self) -> Path:
        return self.root / "exports"

    @property
    def spd_dir(self) -> Path:
        return self.root / "spd"

    @property
    def logs(self) -> Path:
        return self.log_dir / "mtco.log"

    def ensure(self) -> "AppPaths":
        try:
            prepare_data_dir(self.root)
        except OSError as exc:
            raise PermissionError(
                f"Не удалось подготовить папку данных {self.root} (нужны logs, exports, spd): {exc}. "
                "Укажите доступную папку параметром --data-dir или переменной MTCO_DATA_DIR."
            ) from exc
        return self


@dataclass
class AppConfig:
    paths: AppPaths = field(default_factory=lambda: AppPaths(_default_data_dir()))
    version: str = __version__
    app_name: str = APP_NAME
    data_dir_fallback: bool = False
    data_dir_warnings: tuple[str, ...] = ()


def load_config() -> AppConfig:
    choice = select_data_dir()
    return AppConfig(
        paths=AppPaths(choice.path),
        data_dir_fallback=choice.fallback,
        data_dir_warnings=choice.warnings,
    )

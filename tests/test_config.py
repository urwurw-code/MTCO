from __future__ import annotations

from pathlib import Path

import pytest

from mtco.app_context import AppContext
from mtco.core import config as config_module
from mtco.core.config import AppConfig, AppPaths, ensure_writable_dir, load_config, select_data_dir
from mtco.core.errors import DataDirectoryError


def _blocked_file(tmp_path: Path, name: str = "blocked") -> Path:
    path = tmp_path / name
    path.write_text("a file must never be used as a data folder", encoding="utf-8")
    return path


def test_select_data_dir_falls_back_when_preferred_path_is_a_file(tmp_path):
    blocked = _blocked_file(tmp_path)
    usable = tmp_path / "Резервная папка"
    choice = select_data_dir([blocked, usable])
    assert choice.path == usable.resolve()
    assert choice.fallback is True
    assert choice.warnings and str(blocked.resolve()) in choice.warnings[0]
    assert usable.is_dir()
    # The write probe must not be left behind.
    assert list(usable.glob(".mtco-write-*")) == []


def test_select_data_dir_reports_every_unusable_location(tmp_path):
    first = _blocked_file(tmp_path, "first")
    second = _blocked_file(tmp_path, "second")
    with pytest.raises(DataDirectoryError) as info:
        select_data_dir([first, second])
    text = str(info.value)
    assert str(first.resolve()) in text and str(second.resolve()) in text
    assert "--data-dir" in text and "MTCO_DATA_DIR" in text


def test_selection_rejects_candidate_when_subdirectories_cannot_be_created(tmp_path, monkeypatch):
    """A root that accepts files but denies mkdir(logs) is not usable."""
    real = config_module.ensure_writable_dir
    partial = tmp_path / "partial"
    fallback = tmp_path / "fallback"

    def fake(path):
        resolved = Path(path).resolve()
        if resolved == partial.resolve() or partial.resolve() in resolved.parents:
            if resolved.name in config_module.DATA_SUBDIRS:
                raise PermissionError(f"cannot create {resolved.name}")
        return real(path)

    monkeypatch.setattr(config_module, "ensure_writable_dir", fake)
    choice = select_data_dir([partial, fallback])
    assert choice.path == fallback.resolve()
    assert choice.fallback is True
    assert any("logs" in item and str(partial.resolve()) in item for item in choice.warnings)
    for name in config_module.DATA_SUBDIRS:
        assert (fallback / name).is_dir()


def test_load_config_uses_first_writable_candidate(tmp_path, monkeypatch):
    blocked = _blocked_file(tmp_path)
    fallback = tmp_path / "Local AppData" / "MTCO"
    monkeypatch.setenv("MTCO_DATA_DIR", str(blocked))
    monkeypatch.setattr(config_module, "candidate_data_dirs", lambda: [blocked, fallback])
    cfg = load_config()
    assert cfg.paths.root == fallback.resolve()
    assert cfg.data_dir_fallback is True
    assert any(str(blocked.resolve()) in item for item in cfg.data_dir_warnings)


def test_load_config_without_problem_is_not_marked_as_fallback(tmp_path, monkeypatch):
    preferred = tmp_path / "chosen"
    monkeypatch.setenv("MTCO_DATA_DIR", str(preferred))
    monkeypatch.setattr(config_module, "candidate_data_dirs", lambda: [preferred])
    cfg = load_config()
    assert cfg.paths.root == preferred.resolve()
    assert cfg.data_dir_fallback is False and cfg.data_dir_warnings == ()
    cfg.paths.ensure()
    for path in (cfg.paths.root, cfg.paths.log_dir, cfg.paths.export_dir, cfg.paths.spd_dir):
        assert path.is_dir()
    assert not list(preferred.glob(".mtco-write-*"))


def test_app_paths_ensure_has_actionable_error_for_unusable_root(tmp_path):
    blocked = _blocked_file(tmp_path)
    with pytest.raises(PermissionError) as info:
        AppPaths(blocked).ensure()
    assert str(blocked) in str(info.value)
    assert "--data-dir" in str(info.value)


def test_ensure_writable_dir_creates_directories_and_cleans_probe(tmp_path):
    nested = tmp_path / "a" / "b" / "c"
    assert ensure_writable_dir(nested) == nested
    assert nested.is_dir() and list(nested.iterdir()) == []


def test_write_probe_never_calls_mkstemp(tmp_path, monkeypatch):
    """Regression: mkstemp could retry billions of names on denied Windows dirs."""

    def forbidden(*args, **kwargs):
        raise AssertionError("the write probe must not use tempfile.mkstemp")

    monkeypatch.setattr(config_module.tempfile, "mkstemp", forbidden)
    target = ensure_writable_dir(tmp_path / "probe-test")
    assert target.is_dir() and list(target.iterdir()) == []


def test_app_context_starts_with_fallback_config(tmp_path, monkeypatch):
    blocked = _blocked_file(tmp_path)
    fallback = tmp_path / "fallback"
    monkeypatch.setattr(config_module, "candidate_data_dirs", lambda: [blocked, fallback])
    cfg = load_config()
    assert cfg.data_dir_fallback
    context = AppContext.create(config=cfg)
    try:
        assert (fallback / "mtco.db").is_file()
        assert (fallback / "logs" / "mtco.log").is_file()
        assert context.paths.root == fallback.resolve()
        # The database and settings work in the fallback location.
        context.settings.set("language", "en")
        assert context.settings.language() == "en"
    finally:
        context.close()


def test_startup_error_text_explains_data_directory_issue(tmp_path, monkeypatch):
    from mtco.app import _startup_error_text

    monkeypatch.setattr("mtco.app.candidate_data_dirs", lambda: [tmp_path / "one", tmp_path / "two"])
    text = _startup_error_text(PermissionError("Отказано в доступе"))
    assert "Не удалось запустить приложение" in text
    assert str(tmp_path / "one") in text and str(tmp_path / "two") in text
    assert "--data-dir" in text and "MTCO_DATA_DIR" in text
    assert "SPD и BIOS" in text


def test_gui_shows_fallback_location_and_warning(qapp, tmp_path):
    from mtco.core.i18n import set_language
    from mtco.gui.main_window import MainWindow
    from mtco.gui.theme import apply_theme

    cfg = AppConfig(
        paths=AppPaths(tmp_path / "fallback-data"),
        data_dir_fallback=True,
        data_dir_warnings=("C:\\blocked\\MTCO: Отказано в доступе",),
    )
    context = AppContext.create(config=cfg)
    try:
        set_language("ru")
        apply_theme(qapp, "dark")
        window = MainWindow(context, auto_scan=False)
        window.show()
        qapp.processEvents()
        assert window.data_path_label.text().startswith("⚠ ")
        assert str(tmp_path / "fallback-data") in window.data_path_label.text()
        settings_page = window.pages["settings"]
        assert not settings_page.banner.isHidden()
        assert "резервную папку" in settings_page.banner.text()
        window._toggle_language()
        qapp.processEvents()
        settings_page = window.pages["settings"]
        assert not settings_page.banner.isHidden()
        assert "fallback folder" in settings_page.banner.text()
        window.close()
        qapp.processEvents()
    finally:
        context.close()

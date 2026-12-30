"""Shared pytest setup for the MTCO test suite."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if sys.platform == "win32":
    os.environ.setdefault("QT_QPA_FONTDIR", os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"))


@pytest.fixture()
def app_context(tmp_path):
    """Isolated AppContext backed by a temporary SQLite database."""
    from mtco.app_context import AppContext
    from mtco.core.config import AppConfig, AppPaths

    config = AppConfig(paths=AppPaths(tmp_path / "data"))
    context = AppContext.create(config=config)
    # Tests must not spawn Windows event-log/ACPI PowerShell probes for every
    # synthetic process; evidence-specific tests inject their own collector.
    from mtco.stability_testing.evidence import NullEvidenceCollector

    context.stability.evidence = NullEvidenceCollector()
    yield context
    context.close()


@pytest.fixture(scope="session")
def qapp():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    yield app

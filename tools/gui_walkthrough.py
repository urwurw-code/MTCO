"""Offscreen (or on-screen) walkthrough: visit every page and save screenshots.

Usage:
    python tools/gui_walkthrough.py [screenshot-dir]

The helper uses a separate data directory (``E:\\MTCO\\artifacts\\gui_walkthrough``)
by default.  It starts the real MainWindow, waits for the background scan and
then navigates through all pages without changing any BIOS/SPD contents.
"""

from __future__ import annotations

import os
import sys
import time
import traceback
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if sys.platform == "win32" and "QT_QPA_FONTDIR" not in os.environ:
    os.environ["QT_QPA_FONTDIR"] = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("MTCO_DATA_DIR", str(ROOT / "artifacts" / "gui_walkthrough"))

from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication

from mtco.app_context import AppContext
from mtco.core.i18n import set_language
from mtco.gui.main_window import MainWindow
from mtco.gui.theme import apply_theme


def wait(ms: int) -> None:
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def main() -> int:
    out_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "artifacts" / "screens"
    out_dir.mkdir(parents=True, exist_ok=True)
    app = QApplication.instance() or QApplication([])
    ctx = AppContext.create()
    set_language(ctx.language)
    apply_theme(app, ctx.settings.theme())
    window = MainWindow(ctx)
    window.show()
    wait(5000)
    print("scanning:", window.state.scanning, "error:", window.state.scan_error)
    print("hardware:", window.state.hardware.cpu.name if window.state.hardware else None)
    for key in window.page_order:
        try:
            window.navigate(key)
            wait(350)
            pixmap = window.grab()
            path = out_dir / f"{window.ctx.language}_{key}.png"
            pixmap.save(str(path))
            print("page", key, "->", path.name, "errors:", window.state.scan_error)
        except Exception:
            print("PAGE FAILED", key)
            traceback.print_exc()
    # Language switch (rebuilds pages) and theme switch.
    window._toggle_language()
    wait(800)
    window.navigate("dashboard")
    wait(200)
    window.grab().save(str(out_dir / "en_dashboard.png"))
    window._toggle_theme()
    wait(400)
    window.grab().save(str(out_dir / "en_dashboard_light.png"))
    window.navigate("calculator")
    wait(300)
    window.grab().save(str(out_dir / "en_calculator_light.png"))
    window.navigate("optimizer")
    wait(300)
    window.grab().save(str(out_dir / "en_optimizer_light.png"))
    # Switch back to Russian/dark for a clean persistent state.
    window._toggle_language()
    wait(300)
    window._toggle_theme()
    wait(300)
    window.close()
    ctx.close()
    app.quit()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Application entry point for the desktop GUI."""

from __future__ import annotations

import argparse
import os
import sys
import traceback
from typing import Sequence

from mtco import APP_NAME, APP_SHORT, __version__
from mtco.app_context import AppContext
from mtco.core.config import candidate_data_dirs
from mtco.core.errors import DataDirectoryError
from mtco.core.logging_config import get_logger, setup_logging
from mtco.gui.main_window import MainWindow
from mtco.gui.theme import apply_theme, tokens

log = get_logger(__name__)


def make_icon():
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPixmap
    pixmap = QPixmap(128, 128)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setBrush(QColor("#0ea5e9"))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawRoundedRect(8, 8, 112, 112, 26, 26)
    painter.setPen(QColor("#04111f"))
    font = QFont("Segoe UI", 40)
    font.setBold(True)
    painter.setFont(font)
    painter.drawText(pixmap.rect(), Qt.AlignmentFlag.AlignCenter, "MT")
    painter.end()
    return QIcon(pixmap)


def _parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="mtco", description=APP_NAME)
    parser.add_argument("--version", action="store_true", help="print version and exit")
    parser.add_argument("--data-dir", default="", help="override data directory (or set MTCO_DATA_DIR)")
    parser.add_argument("--smoke", type=float, default=0.0, help=argparse.SUPPRESS)
    parser.add_argument("--print-check", default="", help=argparse.SUPPRESS)
    return parser.parse_args(argv)


def _install_excepthook() -> None:
    def hook(exc_type, exc, tb) -> None:
        text = "".join(traceback.format_exception(exc_type, exc, tb))
        log.error("Unhandled exception:\n%s", text)
        try:
            from PySide6.QtWidgets import QApplication, QMessageBox
            if QApplication.instance() is not None:
                QMessageBox.critical(None, "MTCO — ошибка", "Произошла непредвиденная ошибка. Подробности записаны в журнал.\n\n" + str(exc))
        except Exception:
            pass
        sys.__excepthook__(exc_type, exc, tb)

    sys.excepthook = hook


def _startup_error_text(exc: BaseException, log_path: object | None = None) -> str:
    """Build an actionable startup error, including data-directory hints."""
    lines = ["Не удалось запустить приложение:", str(exc), ""]
    if isinstance(exc, (DataDirectoryError, PermissionError, OSError)):
        try:
            candidates = candidate_data_dirs()
        except Exception:
            candidates = []
        if candidates:
            lines.append("Пути, которые программа пробует для данных (по порядку):")
            lines.extend(f"• {path}" for path in candidates)
            lines.append("")
        lines.extend(
            [
                "Что можно сделать:",
                "• Укажите доступную для записи папку: MTCO.exe --data-dir \"D:\\MTCO-Data\"",
                "• Или задайте переменную окружения MTCO_DATA_DIR с таким же путём.",
                "• Проверьте права на папку профиля и блокировки антивирусом/EDR; при необходимости запустите MTCO от имени администратора.",
                "",
                "SPD и BIOS программой не изменяются.",
            ]
        )
    elif log_path:
        lines.append(f"Подробности записаны в журнал: {log_path}")
    else:
        lines.append("Подробности записаны в журнал приложения.")
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    args = _parse_args(argv if argv is not None else sys.argv[1:])
    if args.version:
        print(f"{APP_NAME} {__version__}")
        return 0
    if args.data_dir:
        os.environ["MTCO_DATA_DIR"] = os.path.abspath(args.data_dir)
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("MTCO.MemoryTimingCalculator")
        except Exception:
            pass
    try:
        from PySide6.QtCore import Qt, QTimer
        from PySide6.QtGui import QFont
        from PySide6.QtWidgets import QApplication
    except ImportError as exc:  # pragma: no cover
        print("PySide6 is required for the GUI. Install requirements first: " + str(exc), file=sys.stderr)
        return 2
    app = QApplication.instance() or QApplication(sys.argv[:1] + [])
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_NAME)
    app.setOrganizationName("MTCO")
    app.setApplicationVersion(__version__)
    app.setWindowIcon(make_icon())
    font = QFont("Segoe UI", 10)
    app.setFont(font)
    if args.print_check:
        # Hidden QA hook: exercise the same QTextDocument/QPrinter path used by
        # the Print preview, writing to a PDF file instead of a printer.
        try:
            from PySide6.QtGui import QPageSize
            from PySide6.QtPrintSupport import QPrinter

            from mtco.gui.reporting import make_print_document
            from mtco.report_generator import ReportData

            sample = ReportData(
                language="ru",
                title="MTCO — самопроверка печати",
                extra_notes=["Пробный документ для проверки печатного конвейера. Не является расчётом или отчётом об оборудовании."],
            )
            document = make_print_document(sample)
            printer = QPrinter(QPrinter.PrinterMode.HighResolution)
            printer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
            printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
            printer.setOutputFileName(os.path.abspath(args.print_check))
            document.print_(printer)
            return 0
        except Exception as exc:
            print(f"Print self-check failed: {exc}", file=sys.stderr)
            return 1
    _install_excepthook()
    context = None
    try:
        context = AppContext.create()
        setup_logging(context.paths.logs)
        log.info("Starting %s %s (Python %s)", APP_NAME, __version__, sys.version.split()[0])
        apply_theme(
            app, context.settings.theme(),
            contrast=str(context.settings.get("contrast", "normal") or "normal"),
            font_scale=int(context.settings.get("font_scale", 100) or 100),
        )
        window = MainWindow(context)
        window.setWindowIcon(make_icon())
        window.show()
        if args.smoke > 0:
            QTimer.singleShot(int(args.smoke * 1000), app.quit)
        return int(app.exec())
    except Exception as exc:
        log.exception("Fatal startup error")
        try:
            from PySide6.QtWidgets import QMessageBox
            log_path = context.paths.logs if context is not None else None
            QMessageBox.critical(None, f"{APP_SHORT} — {__version__}", _startup_error_text(exc, log_path))
        except Exception:
            print(f"Startup failed: {exc}", file=sys.stderr)
        return 1
    finally:
        if context is not None:
            try:
                context.close()
            except Exception:
                pass


if __name__ == "__main__":
    raise SystemExit(main())

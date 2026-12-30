"""Base class and shared helpers for pages."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFileDialog, QMessageBox, QVBoxLayout, QWidget

from mtco.gui.i18n import lt
from mtco.gui.state import AppState
from mtco.gui.workers import TaskRunner


class BasePage(QWidget):
    page_key = ""
    title_ru = ""
    title_en = ""
    subtitle_ru = ""
    subtitle_en = ""

    def __init__(self, state: AppState, runner: TaskRunner, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.state = state
        self.ctx = state.ctx
        self.runner = runner
        self.setObjectName("Page")
        self.root = QVBoxLayout(self)
        self.root.setContentsMargins(24, 20, 24, 20)
        self.root.setSpacing(14)

    @property
    def language(self) -> str:
        return self.ctx.language

    def t(self, ru: str, en: str) -> str:
        return lt(ru, en)

    def on_show(self) -> None:
        """Called when this page becomes visible."""

    def show_error(self, title: str, message: str) -> None:
        QMessageBox.warning(self, title, message)

    def info(self, title: str, message: str) -> None:
        QMessageBox.information(self, title, message)

    def ask_text(self, title: str, label: str, default: str = "") -> str | None:
        from PySide6.QtWidgets import QInputDialog
        text, ok = QInputDialog.getText(self, title, label, text=default)
        return text if ok else None

    def get_save_path(self, title: str, default_name: str, file_filter: str) -> str:
        path, _ = QFileDialog.getSaveFileName(self, title, default_name, file_filter)
        return path

    def get_open_path(self, title: str, file_filter: str, directory: str = "") -> str:
        path, _ = QFileDialog.getOpenFileName(self, title, directory, file_filter)
        return path

    def save_report_pdf(self, data: Any, default_name: str) -> str | None:
        """Ask for a filename and export a ReportData object as PDF."""
        from mtco.report_generator import export_report

        path = self.get_save_path(
            self.t("Сохранить отчёт PDF", "Save PDF report"),
            default_name,
            "PDF (*.pdf)",
        )
        if not path:
            return None
        if not path.lower().endswith(".pdf"):
            path += ".pdf"
        try:
            saved = export_report(data, path)
        except Exception as exc:
            self.show_error(self.t("Ошибка формирования PDF", "PDF error"), str(exc))
            return None
        self.info(self.t("PDF сохранён", "PDF saved"), self.t("Файл отчёта:\n", "Report file:\n") + str(saved))
        return str(saved)

    def preview_report_print(self, data: Any, mode: str = "full") -> None:
        """Show a print preview for a ReportData object and let the user print it."""
        from PySide6.QtGui import QPageSize
        from PySide6.QtPrintSupport import QPrinter, QPrintPreviewDialog

        from mtco.gui.reporting import make_print_document

        try:
            document = make_print_document(data, self, mode=mode)
            printer = QPrinter(QPrinter.PrinterMode.HighResolution)
            printer.setDocName(data.title or "MTCO report")
            printer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
            dialog = QPrintPreviewDialog(printer, self)
            dialog.setWindowTitle(self.t("Предпросмотр печати", "Print preview"))
            dialog.paintRequested.connect(document.print_)
            dialog.exec()
            document.deleteLater()
        except Exception as exc:
            self.show_error(self.t("Ошибка печати", "Print error"), str(exc))

    @staticmethod
    def muted(text: str) -> QWidget:
        from PySide6.QtWidgets import QLabel
        label = QLabel(text)
        label.setObjectName("Muted")
        label.setWordWrap(True)
        return label

"""Dark/light theme tokens and Qt stylesheet."""

from __future__ import annotations

import re
from string import Template
from typing import Any

from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

DARK: dict[str, str] = {
    "bg": "#0b1120", "sidebar": "#0f172a", "card": "#111c30", "input": "#0c1628",
    "row_alt": "#0e1829", "border": "#22314a", "text": "#e6eefb", "muted": "#8ea2bc",
    "accent": "#38bdf8", "accent_hover": "#5ccbfb", "accent_fg": "#04111f",
    "ok": "#34d399", "warn": "#fbbf24", "bad": "#f87171", "info": "#60a5fa",
    "selection": "#143a55", "hover": "#18273f", "table_header": "#13213a",
    "button_bg": "#162238", "warn_bg": "#3a2b0c", "warn_border": "#785616", "warn_text": "#fde68a",
    "risk_low": "#34d399", "risk_medium": "#fbbf24", "risk_high": "#fb923c", "risk_critical": "#f87171",
    "badge_bg": "#162238", "badge_fg": "#cbd5e1", "shadow": "#000000",
}

LIGHT: dict[str, str] = {
    "bg": "#eef2f7", "sidebar": "#ffffff", "card": "#ffffff", "input": "#f8fafc",
    "row_alt": "#f6f9fc", "border": "#d6e0ec", "text": "#0f1b2d", "muted": "#5b6b82",
    "accent": "#0369a1", "accent_hover": "#0284c7", "accent_fg": "#ffffff",
    "ok": "#047857", "warn": "#b45309", "bad": "#b91c1c", "info": "#1d4ed8",
    "selection": "#dbeafe", "hover": "#eef6ff", "table_header": "#f1f5f9",
    "button_bg": "#ffffff", "warn_bg": "#fff7ed", "warn_border": "#fdba74", "warn_text": "#7c2d12",
    "risk_low": "#047857", "risk_medium": "#b45309", "risk_high": "#c2410c", "risk_critical": "#b91c1c",
    "badge_bg": "#eef2f7", "badge_fg": "#334155", "shadow": "#64748b",
}

_HIGH_CONTRAST_DARK = {
    "bg": "#000000", "sidebar": "#000000", "card": "#090d12", "input": "#000000",
    "row_alt": "#111821", "border": "#8a9bb0", "text": "#ffffff", "muted": "#d8e2ee",
    "accent": "#ffd60a", "accent_hover": "#ffe45c", "accent_fg": "#000000",
    "ok": "#6dff9b", "warn": "#ffd60a", "bad": "#ff8080", "info": "#8ed6ff",
    "selection": "#35435a", "hover": "#1b2635", "table_header": "#17202c",
    "button_bg": "#111821", "warn_bg": "#2b2300", "warn_border": "#ffd60a", "warn_text": "#fff7c2",
    "risk_low": "#6dff9b", "risk_medium": "#ffd60a", "risk_high": "#ffae57", "risk_critical": "#ff8080",
    "badge_bg": "#111821", "badge_fg": "#ffffff", "shadow": "#000000",
}

_HIGH_CONTRAST_LIGHT = {
    "bg": "#ffffff", "sidebar": "#ffffff", "card": "#ffffff", "input": "#ffffff",
    "row_alt": "#f4f6f8", "border": "#1f2937", "text": "#000000", "muted": "#1f2937",
    "accent": "#0033cc", "accent_hover": "#002299", "accent_fg": "#ffffff",
    "ok": "#005a2b", "warn": "#7a3b00", "bad": "#a40000", "info": "#0033cc",
    "selection": "#b3ceff", "hover": "#dbe8ff", "table_header": "#e5e7eb",
    "button_bg": "#ffffff", "warn_bg": "#fff1cc", "warn_border": "#7a3b00", "warn_text": "#3d1f00",
    "risk_low": "#005a2b", "risk_medium": "#7a3b00", "risk_high": "#9a2f00", "risk_critical": "#a40000",
    "badge_bg": "#f4f6f8", "badge_fg": "#000000", "shadow": "#000000",
}

_TEMPLATE = Template("""
* { font-family: "Segoe UI", "Noto Sans", Arial, sans-serif; font-size: 10pt; color: $text; }
QMainWindow, QWidget#Root, QWidget#Page { background: $bg; }
QFrame#Sidebar { background: $sidebar; border-right: 1px solid $border; }
QFrame#Header { background: $bg; border-bottom: 1px solid $border; }
QFrame#Footer { background: $sidebar; border-top: 1px solid $border; }
QLabel#Brand { font-size: 15pt; font-weight: 800; color: $text; }
QLabel#BrandSub { font-size: 8.5pt; color: $muted; }
QLabel#BrandMark { background: $accent; color: $accent_fg; border-radius: 9px; font-size: 13pt; font-weight: 800; padding: 4px; }
QLabel#PageTitle { font-size: 18pt; font-weight: 800; }
QLabel#PageSubtitle { color: $muted; font-size: 9.5pt; }
QFrame[card="true"] { background: $card; border: 1px solid $border; border-radius: 12px; }
QLabel#CardTitle { color: $muted; font-size: 8.5pt; font-weight: 700; }
QLabel#CardValue { font-size: 17pt; font-weight: 800; }
QLabel#CardHint { color: $muted; font-size: 8.5pt; }
QLabel#Muted { color: $muted; }
QLabel#Small { color: $muted; font-size: 8.5pt; }
QLabel#SectionTitle { font-size: 12pt; font-weight: 800; }
QLabel#SectionHint { color: $muted; font-size: 9pt; }
QLabel#Banner { background: $warn_bg; border: 1px solid $warn_border; border-radius: 8px; padding: 10px 12px; color: $warn_text; }
QLabel#Banner[tone="bad"] { background: $warn_bg; border-color: $bad; color: $warn_text; }
QLabel#Banner[tone="info"] { background: $row_alt; border-color: $border; color: $muted; }
QLabel#Banner[tone="ok"] { background: $row_alt; border-color: $ok; color: $text; }
QLabel#Badge { border-radius: 9px; padding: 3px 9px; font-size: 8.5pt; font-weight: 700; background: $badge_bg; color: $badge_fg; }
QLabel#Badge[tone="ok"] { color: $ok; }
QLabel#Badge[tone="warn"] { color: $warn; }
QLabel#Badge[tone="bad"] { color: $bad; }
QLabel#Badge[tone="info"] { color: $info; }
QLabel#Badge[tone="muted"] { color: $muted; }
QPushButton { background: $button_bg; border: 1px solid $border; border-radius: 8px; padding: 7px 12px; color: $text; font-weight: 600; }
QPushButton:hover { background: $hover; border-color: $accent; }
QPushButton:pressed { background: $selection; }
QPushButton:disabled { color: $muted; background: $input; border-color: $border; }
QPushButton[variant="primary"] { background: $accent; border-color: $accent; color: $accent_fg; }
QPushButton[variant="primary"]:hover { background: $accent_hover; border-color: $accent_hover; }
QPushButton[variant="danger"] { color: $bad; border-color: $bad; background: transparent; }
QPushButton[variant="ghost"] { background: transparent; border-color: transparent; color: $accent; padding: 4px 6px; }
QPushButton[variant="ghost"]:hover { background: $hover; }
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QTextEdit, QPlainTextEdit { background: $input; border: 1px solid $border; border-radius: 7px; padding: 6px 8px; color: $text; selection-background-color: $accent; selection-color: $accent_fg; }
QLineEdit:focus, QSpinBox:focus, QComboBox:focus, QTextEdit:focus, QPlainTextEdit:focus { border-color: $accent; }
QComboBox::drop-down { border: none; width: 22px; }
QAbstractSpinBox::up-button, QAbstractSpinBox::down-button { width: 0px; height: 0px; border: none; padding: 0px; }
QComboBox QAbstractItemView { background: $card; color: $text; border: 1px solid $border; selection-background-color: $selection; }
QTableWidget { background: $card; alternate-background-color: $row_alt; border: 1px solid $border; border-radius: 8px; gridline-color: $border; selection-background-color: $selection; selection-color: $text; }
QTableWidget::item { padding: 5px 7px; }
QTableCornerButton::section { background: $table_header; border: none; }
QHeaderView::section { background: $table_header; color: $muted; border: none; border-bottom: 1px solid $border; padding: 7px 8px; font-weight: 700; font-size: 8.5pt; }
QTabWidget::pane { border: 1px solid $border; border-radius: 10px; background: $card; top: -1px; }
QTabBar::tab { background: transparent; color: $muted; padding: 8px 14px; border: none; border-bottom: 2px solid transparent; font-weight: 700; }
QTabBar::tab:selected { color: $accent; border-bottom: 2px solid $accent; }
QTabBar::tab:hover { color: $text; }
QListWidget#Nav { background: transparent; border: none; outline: none; }
QListWidget#Nav::item { padding: 10px 12px; border-radius: 9px; color: $muted; margin: 2px 8px; font-weight: 600; }
QListWidget#Nav::item:hover { background: $hover; color: $text; }
QListWidget#Nav::item:selected { background: $selection; color: $accent; }
QScrollArea { border: none; background: transparent; }
QScrollArea > QWidget > QWidget { background: transparent; }
QGroupBox { border: 1px solid $border; border-radius: 10px; margin-top: 12px; padding-top: 10px; font-weight: 700; }
QGroupBox::title { subcontrol-origin: margin; left: 12px; padding: 0 5px; color: $muted; }
QCheckBox { spacing: 8px; }
QToolTip { background: $card; color: $text; border: 1px solid $border; padding: 6px; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical { background: $border; min-height: 24px; border-radius: 4px; }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; width: 0; }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 2px; }
QScrollBar::handle:horizontal { background: $border; min-width: 24px; border-radius: 4px; }
QStatusBar { background: $sidebar; border-top: 1px solid $border; color: $muted; }
QSplitter::handle { background: $border; width: 1px; height: 1px; }
QDialog { background: $bg; }
""")


def tokens(theme: str = "dark", contrast: str = "normal") -> dict[str, str]:
    high = str(contrast).lower() in {"high", "hc", "contrast"}
    if str(theme).lower() == "light":
        return dict(_HIGH_CONTRAST_LIGHT if high else LIGHT)
    return dict(_HIGH_CONTRAST_DARK if high else DARK)


def stylesheet(theme: str = "dark", contrast: str = "normal", font_scale: int = 100) -> str:
    text = _TEMPLATE.substitute(tokens(theme, contrast))
    scale = max(0.75, min(1.75, float(font_scale or 100) / 100.0))
    if abs(scale - 1.0) > 1e-6:
        text = re.sub(
            r"font-size:\s*(\d+(?:\.\d+)?)pt",
            lambda match: f"font-size: {float(match.group(1)) * scale:.2f}pt",
            text,
        )
    return text


def risk_color(risk: str, theme: str = "dark") -> str:
    t = tokens(theme)
    return {
        "low": t["risk_low"], "medium": t["risk_medium"], "high": t["risk_high"], "critical": t["risk_critical"],
    }.get(str(risk).lower(), t["muted"])


def apply_theme(app: QApplication, theme: str = "dark", *, contrast: str = "normal", font_scale: int = 100) -> None:
    t = tokens(theme, contrast)
    app.setStyle("Fusion")
    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window, QColor(t["bg"]))
    palette.setColor(QPalette.ColorRole.WindowText, QColor(t["text"]))
    palette.setColor(QPalette.ColorRole.Base, QColor(t["input"]))
    palette.setColor(QPalette.ColorRole.AlternateBase, QColor(t["row_alt"]))
    palette.setColor(QPalette.ColorRole.Text, QColor(t["text"]))
    palette.setColor(QPalette.ColorRole.Button, QColor(t["button_bg"]))
    palette.setColor(QPalette.ColorRole.ButtonText, QColor(t["text"]))
    palette.setColor(QPalette.ColorRole.Highlight, QColor(t["accent"]))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor(t["accent_fg"]))
    palette.setColor(QPalette.ColorRole.ToolTipBase, QColor(t["card"]))
    palette.setColor(QPalette.ColorRole.ToolTipText, QColor(t["text"]))
    app.setPalette(palette)
    app.setStyleSheet(stylesheet(theme, contrast, font_scale))

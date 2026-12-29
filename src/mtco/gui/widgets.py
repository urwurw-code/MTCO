"""Reusable Qt widgets: cards, badges, banners, tables and simple charts."""

from __future__ import annotations

from typing import Any, Callable, Iterable

from PySide6.QtCore import Qt, QSize
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QBrush
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from mtco.gui.i18n import lt
from mtco.gui.theme import risk_color, tokens


def _repolish(widget: QWidget) -> None:
    style = widget.style()
    if style is not None:
        style.unpolish(widget)
        style.polish(widget)
    widget.update()


class Card(QFrame):
    def __init__(self, title: str = "", parent: QWidget | None = None, *, spacing: int = 8, margins: tuple[int, int, int, int] = (16, 14, 16, 14)) -> None:
        super().__init__(parent)
        self.setProperty("card", True)
        self.root = QVBoxLayout(self)
        self.root.setContentsMargins(*margins)
        self.root.setSpacing(spacing)
        self.title_label: QLabel | None = None
        if title:
            self.title_label = QLabel(title)
            self.title_label.setObjectName("SectionTitle")
            self.title_label.setWordWrap(True)
            self.root.addWidget(self.title_label)
        self.body = QVBoxLayout()
        self.body.setContentsMargins(0, 0, 0, 0)
        self.body.setSpacing(spacing)
        self.root.addLayout(self.body)


class StatCard(Card):
    def __init__(self, title: str, value: str = "—", hint: str = "", parent: QWidget | None = None, *, compact: bool = False) -> None:
        super().__init__("", parent, spacing=4, margins=(16, 13, 16, 13))
        self.title_label = QLabel(title)
        self.title_label.setObjectName("CardTitle")
        self.title_label.setWordWrap(True)
        self.value_label = QLabel(value)
        self.value_label.setObjectName("CardValue")
        self.value_label.setWordWrap(True)
        self.hint_label = QLabel(hint)
        self.hint_label.setObjectName("CardHint")
        self.hint_label.setWordWrap(True)
        if compact:
            self.value_label.setWordWrap(False)
            self.value_label.setStyleSheet("font-size: 13pt; font-weight: 800;")
        self.body.addWidget(self.title_label)
        self.body.addWidget(self.value_label)
        self.body.addWidget(self.hint_label)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        self.setMinimumHeight(110 if compact else 98)

    def set(self, value: str, hint: str | None = None) -> None:
        self.value_label.setText(value)
        if hint is not None:
            self.hint_label.setText(hint)

    def set_tone(self, tone: str) -> None:
        color = {
            "ok": tokens("dark")["ok"],  # overwritten below through object name? use palette from app
        }
        # Color via dynamic stylesheet on the value only; the page theme is
        # respected by reading the current application palette.
        from PySide6.QtWidgets import QApplication
        app = QApplication.instance()
        if app is None:
            return
        window = app.palette().windowText().color().name()
        if tone == "ok":
            self.value_label.setStyleSheet("color: #22c55e;")
        elif tone == "warn":
            self.value_label.setStyleSheet("color: #f59e0b;")
        elif tone == "bad":
            self.value_label.setStyleSheet("color: #ef4444;")
        elif tone == "muted":
            self.value_label.setStyleSheet(f"color: {window};")
        else:
            self.value_label.setStyleSheet("")


class Badge(QLabel):
    def __init__(self, text: str = "", tone: str = "muted", parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self.setObjectName("Badge")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Maximum)
        self.set_tone(tone)

    def set_tone(self, tone: str) -> None:
        self.setProperty("tone", tone)
        _repolish(self)

    def set(self, text: str, tone: str | None = None) -> None:
        self.setText(text)
        if tone is not None:
            self.set_tone(tone)


class Banner(QLabel):
    def __init__(self, text: str = "", tone: str = "warn", parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self.setObjectName("Banner")
        self.setWordWrap(True)
        self.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.set_tone(tone)
        self.setVisible(bool(text))

    def set_tone(self, tone: str) -> None:
        self.setProperty("tone", tone)
        _repolish(self)

    def show_message(self, text: str, tone: str = "warn") -> None:
        self.setText(text)
        self.set_tone(tone)
        self.setVisible(bool(text))

    def clear(self) -> None:
        self.setText("")
        self.setVisible(False)


def section_title(text: str, hint: str = "") -> QWidget:
    box = QWidget()
    layout = QVBoxLayout(box)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(2)
    title = QLabel(text)
    title.setObjectName("SectionTitle")
    title.setWordWrap(True)
    layout.addWidget(title)
    if hint:
        hint_label = QLabel(hint)
        hint_label.setObjectName("SectionHint")
        hint_label.setWordWrap(True)
        layout.addWidget(hint_label)
    return box


def small_label(text: str = "") -> QLabel:
    label = QLabel(text)
    label.setObjectName("Small")
    label.setWordWrap(True)
    return label


def make_table(headers: Iterable[str], *, stretch_last: bool = True, editable: bool = False, min_height: int = 160) -> QTableWidget:
    table = QTableWidget()
    headers = list(headers)
    table.setColumnCount(len(headers))
    table.setHorizontalHeaderLabels(headers)
    table.verticalHeader().setVisible(False)
    table.setAlternatingRowColors(True)
    table.setShowGrid(False)
    table.setWordWrap(False)
    table.setEditTriggers(QAbstractItemView.EditTrigger.AllEditTriggers if editable else QAbstractItemView.EditTrigger.NoEditTriggers)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    table.setMinimumHeight(min_height)
    table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
    header = table.horizontalHeader()
    header.setStretchLastSection(stretch_last)
    header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
    header.setMinimumSectionSize(60)
    table.verticalHeader().setDefaultSectionSize(29)
    return table


def fill_table(table: QTableWidget, rows: Iterable[Iterable[Any]], *, tone_column: int | None = None, tone_map: Callable[[Any], str] | None = None, empty_text: str = "—") -> None:
    rows = [list(row) for row in rows]
    table.setRowCount(len(rows))
    for r, row in enumerate(rows):
        for c in range(table.columnCount()):
            value = row[c] if c < len(row) else ""
            text = empty_text if value is None or value == "" else str(value)
            item = QTableWidgetItem(text)
            item.setToolTip(text)
            if c == 0 and isinstance(value, str) and len(text) > 0:
                pass
            if tone_column is not None and c == tone_column and tone_map:
                # Store the tone in UserRole; pages may style foreground later.
                item.setData(Qt.ItemDataRole.UserRole, tone_map(value))
            table.setItem(r, c, item)
    table.resizeColumnsToContents()
    # Cap very wide columns so the table remains usable; the last column can stretch.
    for c in range(max(0, table.columnCount() - 1)):
        if table.columnWidth(c) > 360:
            table.setColumnWidth(c, 360)


def set_row_tones(table: QTableWidget, column: int, tone_map: Callable[[Any], str]) -> None:
    """Apply foreground colors based on previously stored tone map or cell text."""
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    if app is None:
        return
    t = tokens("light" if app.palette().window().color().lightness() > 128 else "dark")
    colors = {"ok": QColor(t["ok"]), "warn": QColor(t["warn"]), "bad": QColor(t["bad"]), "info": QColor(t["info"]), "muted": QColor(t["muted"])}
    for r in range(table.rowCount()):
        item = table.item(r, column)
        if item is None:
            continue
        tone = item.data(Qt.ItemDataRole.UserRole)
        if tone in colors:
            item.setForeground(QBrush(colors[tone]))


class BarChart(QWidget):
    """Simple horizontal bar chart painted with QPainter (no QtCharts dependency)."""

    def __init__(self, title: str = "", unit: str = "", parent: QWidget | None = None, *, value_fmt: str = "{:.2f}") -> None:
        super().__init__(parent)
        self.title = title
        self.unit = unit
        self.value_fmt = value_fmt
        self._data: list[tuple[str, float | None, str]] = []
        self.setMinimumHeight(150)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def set_data(self, data: list[tuple[str, float | None, str]]) -> None:
        self._data = [(str(label), (float(value) if value is not None else None), str(color)) for label, value, color in data]
        self.setMinimumHeight(56 + 34 * max(1, len(self._data)))
        self.updateGeometry()
        self.update()

    def sizeHint(self) -> QSize:
        return QSize(320, 56 + 34 * max(1, len(self._data)))

    def paintEvent(self, event: Any) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        from PySide6.QtWidgets import QApplication
        app = QApplication.instance()
        light = bool(app and app.palette().window().color().lightness() > 128)
        t = tokens("light" if light else "dark")
        text_color = QColor(t["text"])
        muted = QColor(t["muted"])
        track = QColor(t["border"])
        accent = QColor(t["accent"])
        w, h = self.width(), self.height()
        painter.setPen(QPen(text_color))
        title_font = QFont(self.font())
        title_font.setBold(True)
        title_font.setPointSizeF(max(8.5, title_font.pointSizeF()))
        painter.setFont(title_font)
        painter.drawText(4, 20, self.title)
        body_font = QFont(self.font())
        body_font.setBold(False)
        body_font.setPointSizeF(max(8.0, body_font.pointSizeF() - 0.5))
        painter.setFont(body_font)
        metrics = painter.fontMetrics()
        if not self._data:
            painter.setPen(QPen(muted))
            painter.drawText(4, 48, lt("Нет данных для графика", "No data to plot"))
            painter.end()
            return
        numeric = [value for _label, value, _color in self._data if value is not None]
        maximum = max(numeric) if numeric else 1.0
        if maximum <= 0:
            maximum = 1.0
        label_width = min(max(90, max(metrics.horizontalAdvance(label) for label, _v, _c in self._data) + 10), int(w * 0.38))
        value_width = max(58, metrics.horizontalAdvance(self.value_fmt.format(maximum)) + 12)
        bar_left = label_width + 8
        bar_right = max(bar_left + 30, w - value_width - 8)
        top = 34
        row_height = 32
        for index, (label, value, color) in enumerate(self._data):
            y = top + index * row_height
            painter.setPen(QPen(muted))
            elided = metrics.elidedText(label, Qt.TextElideMode.ElideRight, label_width - 4)
            painter.drawText(4, y + 19, elided)
            bar_y = y + 7
            bar_h = 15
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QBrush(track))
            painter.drawRoundedRect(bar_left, bar_y, int(bar_right - bar_left), bar_h, 5, 5)
            if value is not None and maximum > 0:
                width_px = int((bar_right - bar_left) * max(0.0, min(1.0, value / maximum)))
                painter.setBrush(QBrush(QColor(color) if color else accent))
                painter.drawRoundedRect(bar_left, bar_y, max(4, width_px), bar_h, 5, 5)
                painter.setPen(QPen(text_color))
                painter.drawText(bar_right + 6, y + 19, self.value_fmt.format(value) + (f" {self.unit}" if self.unit else ""))
            else:
                painter.setPen(QPen(muted))
                painter.drawText(bar_left + 6, y + 19, lt("Недоступно", "Unavailable"))
        painter.end()


def hexdump(data: bytes, width: int = 16) -> str:
    lines: list[str] = []
    for offset in range(0, len(data), width):
        chunk = data[offset:offset + width]
        hex_part = " ".join(f"{b:02X}" for b in chunk)
        ascii_part = "".join(chr(b) if 0x20 <= b <= 0x7E else "." for b in chunk)
        lines.append(f"{offset:04X}  {hex_part:<{width * 3 - 1}}  {ascii_part}")
    return "\n".join(lines)

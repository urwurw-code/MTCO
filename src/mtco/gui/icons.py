"""Small programmatic line icons for navigation (no external assets)."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap


def nav_icon(index: int, color: str) -> QIcon:
    pixmap = QPixmap(48, 48)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    pen = QPen(QColor(color), 3.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)

    if index == 0:  # dashboard: four tiles
        for x, y in ((9, 9), (27, 9), (9, 27), (27, 27)):
            painter.drawRoundedRect(QRectF(x, y, 12, 12), 3, 3)
    elif index == 1:  # memory: chip
        painter.drawRoundedRect(QRectF(13, 13, 22, 22), 4, 4)
        painter.drawRect(QRectF(19, 19, 10, 10))
        for offset in (18, 24, 30):
            painter.drawLine(offset, 8, offset, 13)
            painter.drawLine(offset, 35, offset, 40)
            painter.drawLine(8, offset, 13, offset)
            painter.drawLine(35, offset, 40, offset)
    elif index == 2:  # SPD: document with lines
        painter.drawRoundedRect(QRectF(12, 8, 24, 32), 4, 4)
        for y in (16, 22, 28, 34):
            painter.drawLine(18, y, 30 if y != 34 else 24, y)
    elif index == 3:  # database: cylinder
        painter.drawEllipse(QRectF(10, 9, 28, 10))
        painter.drawLine(10, 14, 10, 35)
        painter.drawLine(38, 14, 38, 35)
        painter.drawArc(QRectF(10, 29, 28, 10), 180 * 16, 180 * 16)
        painter.drawArc(QRectF(10, 17, 28, 10), 180 * 16, 180 * 16)
    elif index == 4:  # calculator: sigma-like
        painter.drawLine(12, 12, 36, 12)
        painter.drawLine(12, 12, 24, 25)
        painter.drawLine(24, 25, 12, 38)
        painter.drawLine(12, 38, 36, 38)
        painter.drawLine(30, 20, 38, 28)
        painter.drawLine(38, 20, 30, 28)
    elif index == 5:  # optimizer: bolt
        painter.drawLine(28, 7, 15, 26)
        painter.drawLine(15, 26, 25, 26)
        painter.drawLine(25, 26, 20, 41)
        painter.drawLine(20, 41, 34, 21)
        painter.drawLine(34, 21, 24, 21)
        painter.drawLine(24, 21, 28, 7)
    elif index == 6:  # motherboard
        painter.drawRoundedRect(QRectF(9, 9, 30, 30), 4, 4)
        painter.drawRect(QRectF(17, 17, 14, 14))
        for x in (14, 24, 34):
            painter.drawPoint(QPointF(x, 13))
            painter.drawPoint(QPointF(x, 35))
    elif index == 7:  # stability: play in rounded triangle/circle
        painter.drawEllipse(QRectF(9, 9, 30, 30))
        painter.drawLine(21, 17, 32, 24)
        painter.drawLine(32, 24, 21, 31)
        painter.drawLine(21, 31, 21, 17)
    elif index == 8:  # profiles: folder
        painter.drawRoundedRect(QRectF(8, 14, 32, 25), 4, 4)
        painter.drawLine(8, 19, 20, 19)
        painter.drawLine(20, 19, 24, 13)
        painter.drawLine(24, 13, 36, 13)
        painter.drawLine(36, 13, 40, 19)
    elif index == 9:  # catalog: stacked cards/list
        painter.drawRoundedRect(QRectF(11, 8, 26, 9), 2, 2)
        painter.drawRoundedRect(QRectF(11, 20, 26, 9), 2, 2)
        painter.drawRoundedRect(QRectF(11, 32, 26, 9), 2, 2)
        painter.drawLine(17, 12.5, 31, 12.5)
        painter.drawLine(17, 24.5, 31, 24.5)
        painter.drawLine(17, 36.5, 31, 36.5)
    else:  # settings: gear
        painter.drawEllipse(QRectF(15, 15, 18, 18))
        painter.drawEllipse(QRectF(21, 21, 6, 6))
        import math
        for i in range(8):
            angle = i * math.pi / 4
            x1 = 24 + 12 * math.cos(angle)
            y1 = 24 + 12 * math.sin(angle)
            x2 = 24 + 17 * math.cos(angle)
            y2 = 24 + 17 * math.sin(angle)
            painter.drawLine(QPointF(x1, y1), QPointF(x2, y2))
    painter.end()
    return QIcon(pixmap)

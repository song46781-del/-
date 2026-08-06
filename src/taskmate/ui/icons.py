"""아이콘을 코드로 그린다. 외부 파일이 없어 PyInstaller 배포가 단순해진다."""
from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QIcon, QPainter, QPixmap


def _base_pixmap(size: int, background: str) -> QPixmap:
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setBrush(QBrush(QColor(background)))
    painter.setPen(Qt.NoPen)
    painter.drawRoundedRect(QRectF(1, 1, size - 2, size - 2), size * 0.22, size * 0.22)
    painter.end()
    return pixmap


def app_icon(size: int = 64) -> QIcon:
    pixmap = _base_pixmap(size, "#1565c0")
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setPen(QColor("#ffffff"))
    font = QFont()
    font.setBold(True)
    font.setPointSizeF(size * 0.46)
    painter.setFont(font)
    painter.drawText(pixmap.rect(), Qt.AlignCenter, "업")
    painter.end()
    return QIcon(pixmap)


def badge_icon(count: int, urgent: bool = False, size: int = 64) -> QIcon:
    """트레이 아이콘에 미완료 건수를 표시해 창을 열지 않아도 상태가 보이게 한다."""
    background = "#c62828" if urgent else "#1565c0"
    pixmap = _base_pixmap(size, background)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setPen(QColor("#ffffff"))
    font = QFont()
    font.setBold(True)
    text = "99+" if count > 99 else (str(count) if count else "업")
    font.setPointSizeF(size * (0.34 if len(text) > 2 else 0.46))
    painter.setFont(font)
    painter.drawText(pixmap.rect(), Qt.AlignCenter, text)
    painter.end()
    return QIcon(pixmap)

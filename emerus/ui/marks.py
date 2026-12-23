"""Small numbers over everything you can click, so you can say "click 12"."""

from __future__ import annotations

from PySide6.QtCore import QRect, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPainter
from PySide6.QtWidgets import QWidget

from emerus.control.handlers import MARKS_LAST


class _Layer(QWidget):
    """A see-through sheet over one screen. Clicks go through it."""

    def __init__(self, screen, badges: list[tuple[int, int, int]]):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus
                         | Qt.WindowTransparentForInput)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setWindowTitle("Emerus numbers")
        self.setGeometry(screen.geometry())
        self.badges = badges
        self.font_ = QFont("Segoe UI", 9, QFont.Bold)

    def paintEvent(self, _e):  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setFont(self.font_)
        for n, x, y in self.badges:
            box = QRectF(x, y, 10 + 8 * len(str(n)), 18)
            p.setPen(QColor("#ffffff"))
            p.setBrush(QColor("#111111"))
            p.drawRoundedRect(box, 5, 5)
            p.drawText(box, Qt.AlignCenter, str(n))


def place(rects: list[tuple[int, int, int, int]], area: QRect, scale: float) -> list[tuple[int, int, int]]:
    """(number, x, y) inside a screen, for rectangles in real pixels. The screen's corner is in real pixels too."""
    out, taken = [], set()
    for n, (left, top, right, bottom) in enumerate(rects, 1):
        x, y = (left - area.x()) / scale, (top - area.y()) / scale
        if 0 <= x + 1 and x < area.width() and 0 <= y + 1 and y < area.height():
            x, y = min(max(0, int(x)), area.width() - 34), min(max(0, int(y)), area.height() - 18)
            while (x // 14, y // 14) in taken and x < area.width() - 60:
                x += 28
            taken.add((x // 14, y // 14))
            out.append((n, x, y))
    return out


class Marks:
    def __init__(self, control):
        self.control = control
        self.layers: list[_Layer] = []
        self._timer = QTimer()
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)

    def show_marks(self) -> None:
        self.hide()
        rects = [e.rect for e in self.control.marks]
        for screen in QGuiApplication.screens() if rects else []:
            badges = place(rects, screen.geometry(), screen.devicePixelRatio())
            if badges:
                layer = _Layer(screen, badges)
                layer.show()
                self.layers.append(layer)
        self._timer.start(int(MARKS_LAST * 1000))

    def hide(self) -> None:
        self._timer.stop()
        for layer in self.layers:
            layer.close()
            layer.deleteLater()
        self.layers = []

"""The shark around the checklist widget: today's tasks are in its open mouth, and with nothing left it snaps shut.

What's in the mouth is in desktop_widgets.py (JawsWidget).
"""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen

from emerus.ui.art import mascot
from emerus.ui.glass import PianoFrame, paint_piano
from emerus.ui.theme import TEXT, load_fonts

PX = 4  # one pixel of the drawing
ART = 64  # the shark is this many of them wide
HEAD = 38  # the rows of the drawing above its own mouth
TOP = 6  # the empty rows above the head
LIP = (HEAD - TOP) * PX - 4  # where the mouth starts, from the top of the widget
GUMS = 42  # room for a row of teeth, above and below the tasks
TOOTH, TEETH = 6, 10
IVORY, SHADE, GUM = "#f3edff", "#b79bf5", "#8b5cf0"
NOTE = 30  # the line under a closed mouth


class JawsFrame(PianoFrame):
    def __init__(self, radius: float):
        super().__init__(radius)
        self.open = True
        self.count = ""
        self.note = ""

    def _write(self, p: QPainter, r: QRectF, value: str, px: int) -> None:
        f = QFont(load_fonts())
        f.setPixelSize(px)
        f.setWeight(QFont.DemiBold)
        p.setFont(f)
        p.setPen(QColor(TEXT))
        p.drawText(r, Qt.AlignCenter, value)

    def _teeth(self, p: QPainter, y: float, up: bool) -> None:
        left = (self.width() - TEETH * TOOTH * PX) / 2
        for i in range(TEETH):
            tall = 7 - i % 2
            for row in range(tall):
                wide = max(1, round(TOOTH * (1 - row / tall)))
                x = left + (i * TOOTH + (TOOTH - wide) // 2) * PX
                at = y - (row + 1) * PX if up else y + row * PX
                dark = max(1, wide // 3) * PX
                p.fillRect(QRectF(x, at, wide * PX, PX), QColor(IVORY))
                p.fillRect(QRectF(x + wide * PX - dark, at, dark, PX), QColor(SHADE))

    def paintEvent(self, _e):  # noqa: N802
        p = QPainter(self)
        w, h = self.width(), self.height()
        rows = HEAD if self.open else ART
        if self.open:
            mouth = QRectF(0, LIP, w, h - LIP)
            paint_piano(p, mouth, self.radius)
            p.setPen(QPen(QColor(GUM), PX))
            p.drawRoundedRect(mouth.adjusted(2, 2, -2, -2), self.radius - 2, self.radius - 2)
        p.setRenderHint(QPainter.Antialiasing, False)
        face = mascot("Ready", ART)
        if face is not None:
            p.drawImage(QRectF((w - ART * PX) / 2, 0, ART * PX, (rows - TOP) * PX), face, QRectF(0, TOP, ART, rows - TOP))
        if self.open:
            self._teeth(p, LIP + 8, False)
            self._teeth(p, h - 6, True)
        p.setRenderHint(QPainter.Antialiasing)
        if self.open:
            self._write(p, QRectF(0, 64, w, 28), self.count, 18)
        else:
            pill = QRectF(36, h - NOTE, w - 72, NOTE)
            paint_piano(p, pill, NOTE / 2)
            self._write(p, pill, self.note, 13)

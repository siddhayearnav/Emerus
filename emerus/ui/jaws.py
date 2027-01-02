"""The shark around the checklist widget: today's tasks are in its open mouth, and when the last one is eaten it chomps and snaps shut.

What's in the mouth is in desktop_widgets.py (JawsWidget).
"""

from __future__ import annotations

import math
import sys
from random import Random

from PySide6.QtCore import QPointF, QRectF, Qt, QVariantAnimation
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
# The last task: (seconds, how far the mouth is open). Three bites, a big breath, and shut for good.
BITES = ((0, 120), (0.12, 58), (0.36, 104), (0.48, 58), (0.7, 92), (0.8, 58), (1.3, 136), (1.4, 58))
SHUT = BITES[-1][0]


def bite_at(t: float) -> float:
    """How far the mouth is open t seconds into the chomp, 0 once it's shut."""
    for (a, was), (b, will) in zip(BITES, BITES[1:]):
        if t < b:
            k = (t - a) / (b - a)
            return was + (will - was) * k * k * (3 - 2 * k)
    return 0.0


def animations_on() -> bool:
    """Off if "Animation effects" is switched off in Windows."""
    if sys.platform != "win32":
        return True
    import ctypes

    on = ctypes.c_int(1)
    ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(on), 0)  # SPI_GETCLIENTAREAANIMATION
    return bool(on.value)


class JawsFrame(PianoFrame):
    def __init__(self, radius: float):
        super().__init__(radius)
        self.open = True
        self.solid = False  # the gaps around the shark catch the mouse too
        self.count = ""
        self.note = ""
        self.at: float | None = None  # seconds into the chomp, None when it isn't playing
        self.chomp = QVariantAnimation(self)
        self.chomp.setDuration(2200)
        self.chomp.setStartValue(0)
        self.chomp.setEndValue(2200)
        self.chomp.valueChanged.connect(self._step)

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

    def play(self) -> None:
        """Three bites, then the mouth snaps shut."""
        if animations_on():
            self.at = 0.0
            self.chomp.start()

    def stop(self) -> None:
        self.chomp.stop()
        self.at = None

    def _step(self, ms: int) -> None:
        self.at = None if ms >= self.chomp.duration() else ms / 1000
        self.update()

    def _crumbs(self, p: QPainter) -> None:
        for bite, (start, count, speed) in enumerate(((0.12, 9, 190), (0.48, 8, 190), (0.8, 8, 190), (SHUT, 24, 300))):
            t = self.at - start
            if not 0 <= t < 1.3:
                continue
            luck = Random(bite)  # the same crumbs in every frame
            for i in range(count):
                way, push, x = math.pi * luck.uniform(0.08, 0.92), speed * luck.uniform(0.45, 1.2), luck.uniform(-75, 75)
                size, color = luck.choice((PX, PX, 2 * PX)), QColor((IVORY, SHADE, GUM, "#5b2fb8")[i % 4])
                color.setAlphaF(min(1.0, (1.3 - t) * 3))
                at = QPointF(self.width() / 2 + x + math.cos(way) * push * t, LIP + 52 - math.sin(way) * push * t + 520 * t * t)
                p.fillRect(QRectF(round(at.x()), round(at.y()), size, size), color)

    def paintEvent(self, _e):  # noqa: N802
        p = QPainter(self)
        w, h = self.width(), self.height()
        if self.solid:
            # Windows sends the mouse through wherever a window is fully see-through. This can't be seen, but it isn't that.
            p.fillRect(self.rect(), QColor(0, 0, 0, 1))
        mouth = h - LIP if self.open else 0.0
        note = 1.0
        p.save()
        if self.at is not None:
            mouth = bite_at(self.at)
            note = min(1.0, max(0.0, (self.at - SHUT - 0.4) / 0.3))
            since = self.at - SHUT
            if since >= 0:  # it lands hard: a shake and a squash that die out
                flat = 0.09 * math.cos(since * 22) * math.exp(-since * 7)
                shake = 9 * math.sin(since * 70) * max(0.0, 1 - since / 0.45)
                ground = (ART - TOP) * PX
                p.translate(w / 2 + shake, ground)
                p.scale(1 + flat, 1 - flat)
                p.translate(-w / 2, -ground)
        self._shark(p, mouth)
        p.restore()
        if self.at is not None:
            self._crumbs(p)
        if not self.open:
            pill = QRectF(36, h - NOTE, w - 72, NOTE)
            p.setOpacity(note)
            paint_piano(p, pill, NOTE / 2)
            self._write(p, pill, self.note, 13)

    def _shark(self, p: QPainter, mouth: float) -> None:
        """With its mouth open this far, or shut."""
        w, rows = self.width(), HEAD if mouth else ART
        if mouth:
            lips = QRectF(0, LIP, w, mouth)
            paint_piano(p, lips, self.radius)
            p.setPen(QPen(QColor(GUM), PX))
            p.drawRoundedRect(lips.adjusted(2, 2, -2, -2), self.radius - 2, self.radius - 2)
        p.setRenderHint(QPainter.Antialiasing, False)
        face = mascot("Ready", ART)
        if face is not None:
            p.drawImage(QRectF((w - ART * PX) / 2, 0, ART * PX, (rows - TOP) * PX), face, QRectF(0, TOP, ART, rows - TOP))
        if mouth:
            self._teeth(p, LIP + 8, False)
            self._teeth(p, LIP + mouth - 6, True)
        p.setRenderHint(QPainter.Antialiasing)
        if mouth:
            self._write(p, QRectF(0, 64, w, 28), self.count, 18)

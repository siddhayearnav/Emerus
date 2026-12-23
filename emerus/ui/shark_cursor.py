"""The shark as a cursor: while Emerus fills something in on screen, it turns into a small fin that shows each step.

It is only a picture. Your own mouse isn't moved, clicks go straight through the fin, and an email never waits for it:
flush() finishes everything still to be shown. A click in another app waits for it to arrive, a second at most.
"""

from __future__ import annotations

import math
import time
from collections import deque
from dataclasses import dataclass
from functools import lru_cache
from typing import Callable, Optional

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QGuiApplication, QImage, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QWidget

from emerus.ui.theme import load_fonts
from emerus.ui.widgets import Mascot

AURA = "#a16cff"
TURN = 0.55  # seconds for the shark to become the fin, and back
CLICK = 0.32
QUICK_TURN, QUICK_MOVE = 0.28, 0.4  # in other apps, where the real click waits for it
OFF, TURNING, WORKING, BACK = "off", "turning", "working", "back"


@lru_cache(maxsize=4)
def fin_image(px: int) -> QImage:
    """A shark fin leaning like a pointer, its tip in the top left corner. In pixels, like the shark."""
    art = 22
    img = QImage(art, art, QImage.Format_ARGB32_Premultiplied)
    img.fill(Qt.transparent)

    fin = QPainterPath(QPointF(2, 2))
    fin.cubicTo(10, 1.5, 18, 5, 20, 12.5)  # the front edge bulges
    fin.cubicTo(16, 12, 13, 14.5, 12.5, 20)  # where it meets the water
    fin.cubicTo(11, 14, 7.5, 8, 2, 2)  # the back edge curves in

    p = QPainter(img)
    for color, width in (("#ffffff", 3.4), ("#000000", 1.4)):
        p.strokePath(fin, QPen(QColor(color), width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.fillPath(fin, QColor("#000000"))
    p.setClipPath(fin)
    light = QPainterPath(QPointF(3, 2))
    light.cubicTo(10, 2, 17, 5.5, 19.5, 12)
    light.cubicTo(15, 7.5, 9, 4.5, 3, 2)
    p.fillPath(light, QColor("#4a4a52"))  # a shine, so it still looks like a fin
    p.end()
    return img.scaled(px, px, Qt.KeepAspectRatio, Qt.FastTransformation if px % art == 0 else Qt.SmoothTransformation)


def _ease(t: float) -> float:
    t = min(1.0, max(0.0, t))
    return t * t * (3 - 2 * t)


def on_screen(rect: tuple[int, int, int, int]) -> Optional[QPoint]:
    """The middle of a rectangle in real pixels, as Qt counts, or None if it isn't on any screen."""
    x, y = (rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2
    for screen in QGuiApplication.screens():
        g, scale = screen.geometry(), screen.devicePixelRatio()
        at = QPoint(round(g.x() + (x - g.x()) / scale), round(g.y() + (y - g.y()) / scale))
        if g.contains(at):
            return at
    return None


@dataclass
class Step:
    where: Callable[[], Optional[QPoint]]  # on the screen, asked again while moving, so it follows a window
    click: bool = True
    act: Optional[Callable[[float], None]] = None  # called with 0..1, always once with 1
    takes: float = 0.0
    note: str = ""  # a question shown next to the fin from here on


class SharkCursor(QWidget):
    landed = Signal()  # it is the shark again

    FIN = 33
    ROOM = 60  # around the tip
    FRAME_MS = 16

    def __init__(self, clock: Callable[[], float] = time.monotonic):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.NoDropShadowWindowHint
                         | Qt.WindowTransparentForInput | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setWindowTitle("Emerus · Cursor")
        self._clock = clock
        self.phase = OFF
        self.at = QPointF()
        self._steps: deque[Step] = deque()
        self._part, self._since = "", 0.0  # of the step now shown: move, click or act
        self._from = QPointF()
        self._clicked = -9.0
        self._turn, self._slowest = TURN, 0.75
        self.note = ""
        self._picture: Optional[QPixmap] = None  # the shark and its text bar
        self._home = QRect()
        self._middle, self._takes = QPointF(), 1.0  # the way back
        self._ending: Optional[Callable[[], tuple[QPixmap, QRect, QPoint]]] = None
        self._font = QFont(load_fonts())
        self._font.setPixelSize(14)
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.PreciseTimer)
        self._timer.timeout.connect(self.tick)

    @property
    def out(self) -> bool:
        return self.phase != OFF

    # --------------------------------------------------------------- what to show
    def begin(self, picture: QPixmap, home: QRect, middle: QPoint, quick: bool = False) -> None:
        """Turn from the shark into the fin. `picture` is the popup, `home` its place, `middle` the shark's own."""
        self._ending = None
        self._turn, self._slowest = (QUICK_TURN, QUICK_MOVE) if quick else (TURN, 0.75)
        if self.phase in (TURNING, WORKING):
            return
        if self.phase == BACK:  # called again on its way home
            self._go(WORKING)
            return
        self._picture, self._home, self.at = picture, home, QPointF(middle)
        self._go(TURNING)
        self._fit()
        self.show()
        self.raise_()
        self._timer.start(self.FRAME_MS)

    def visit(self, step: Step) -> None:
        if self.phase in (OFF, BACK):
            if step.act:
                step.act(1.0)
            return
        self._ending = None
        self._steps.append(step)
        self._wake()

    def finish(self, home: Callable[[], tuple[QPixmap, QRect, QPoint]]) -> None:
        """Go home and turn back into the shark, once everything before it has been shown."""
        if self.phase in (TURNING, WORKING):
            self._ending = home
            self._wake()

    def flush(self) -> None:
        """Everything still to be shown is done now."""
        steps, self._steps, self._part = list(self._steps), deque(), ""
        for s in steps:
            if s.act:
                s.act(1.0)

    def stop(self) -> None:
        self.flush()
        self._ending, self.phase, self.note = None, OFF, ""
        self._timer.stop()
        self.hide()

    # ---------------------------------------------------------------- moving
    def _wake(self) -> None:
        if not self._timer.isActive():
            self._timer.start(self.FRAME_MS)

    def _go(self, phase: str) -> None:
        self.phase, self._since, self._part = phase, self._clock(), ""

    def tick(self) -> None:
        now = self._clock()
        if self.phase == TURNING and now - self._since >= self._turn:
            self._go(WORKING)
        elif self.phase == WORKING:
            self._work(now)
        elif self.phase == BACK and now - self._since >= self._takes + self._turn:
            self.phase = OFF
            self._timer.stop()
            self.landed.emit()  # the popup shows first, so nothing blinks
            self.hide()
            return
        if self.phase == BACK:
            self.at = self._between(self._from, self._middle, (now - self._since) / self._takes)
        elif self.phase == WORKING and not self._steps and self._ending is None and now - self._clicked > 1:
            self._timer.stop()  # it rests until there is something new, so waiting for you costs nothing
        self._fit()
        self.update()

    def _work(self, now: float) -> None:
        if not self._steps:
            if self._ending is not None and now - self._clicked > 0.6:
                self._picture, self._home, middle = self._ending()
                self._ending, self._from, self._middle = None, QPointF(self.at), QPointF(middle)
                self._takes, self.note = self._time_for(self._from, self._middle), ""
                self._go(BACK)
            return
        s = self._steps[0]
        hurry = 1.0 if len(self._steps) < 5 else 0.5  # never far behind what Emerus is doing
        if not self._part:
            self._part, self._since, self._from = "move", now, QPointF(self.at)
            self.note = ""
        t = now - self._since
        if self._part == "move":
            to = s.where()
            if to is None:
                self._part, self._since = "act", now
                return
            takes = self._time_for(self._from, QPointF(to)) * hurry
            self.at = self._between(self._from, QPointF(to), t / takes)
            if t >= takes:
                self._part, self._since, self.note = "click" if s.click else "act", now, s.note
                if s.click:
                    self._clicked = now
        elif self._part == "click":
            if t >= CLICK * hurry * 0.6:
                self._part, self._since = "act", now
        else:
            takes = s.takes * hurry
            done = t >= takes
            if s.act:
                s.act(1.0 if done else t / takes)
            if done and self._steps and self._steps[0] is s:  # act() may have flushed
                self._steps.popleft()
                self._part = ""

    def _time_for(self, a: QPointF, b: QPointF) -> float:
        return min(self._slowest, 0.16 + math.hypot(b.x() - a.x(), b.y() - a.y()) / 1500)

    @staticmethod
    def _between(a: QPointF, b: QPointF, t: float) -> QPointF:
        """Along a slight curve, as a hand would."""
        t = _ease(t)
        d = b - a
        bend = math.sin(math.pi * t) * 0.10
        return QPointF(a.x() + d.x() * t + d.y() * bend, a.y() + d.y() * t - d.x() * bend)

    # --------------------------------------------------------------- drawing
    def _fit(self) -> None:
        r = QRect(round(self.at.x()) - self.ROOM, round(self.at.y()) - self.ROOM, 2 * self.ROOM, 2 * self.ROOM)
        if self.note:
            r = r.united(self._bubble().toAlignedRect())
        if self._amount()[0] > 0:
            r = r.united(self._home)
        if r != self.geometry():
            self.setGeometry(r)

    def _amount(self) -> tuple[float, float]:
        """(how much it is the shark, how much it is the fin)"""
        t = self._clock() - self._since
        if self.phase == TURNING:
            t = t / self._turn
        elif self.phase == BACK:
            t = 1 - (t - self._takes) / self._turn
        else:
            return 0.0, 1.0 if self.phase == WORKING else 0.0
        return 1 - _ease(t / 0.62), _ease((t - 0.45) / 0.55)

    def _bubble(self) -> QRectF:
        """Under the fin, so it doesn't cover the box it is about, or above it if there's no room."""
        screen = QGuiApplication.screenAt(self.at.toPoint()) or QGuiApplication.primaryScreen()
        area = screen.availableGeometry()
        words = QFontMetrics(self._font).boundingRect(QRect(0, 0, 270, 400), Qt.TextWordWrap, self.note)
        w, h = words.width() + 28, words.height() + 18
        x = max(area.left() + 4, min(self.at.x(), area.right() - w - 4))
        y = self.at.y() + self.FIN + 6
        return QRectF(x, y if y + h <= area.bottom() else self.at.y() - h - 26, w, h)

    def paintEvent(self, _e):  # noqa: N802
        p = QPainter(self)
        p.translate(-self.pos())
        self.paint(p)

    def paint(self, p: QPainter) -> None:
        """Everything, in screen coordinates."""
        now = self._clock()
        shark, fin = self._amount()
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        c = QColor(AURA)
        if self.phase in (TURNING, BACK) and 0 < shark < 1 or 0 < fin < 1:
            both = shark * 0.5 + (1 - fin) * 0.5
            glow = math.sin(math.pi * min(1, max(0, both)))
            p.setPen(Qt.NoPen)
            for r, a in ((46, 26), (32, 44), (20, 80)):  # a soft flash that hides the switch
                c.setAlpha(round(a * glow))
                p.setBrush(c)
                p.drawEllipse(self.at, r * (0.5 + glow / 2), r * (0.5 + glow / 2))
        if shark > 0 and self._picture is not None:
            middle = self.at if self.phase == TURNING else self._middle
            p.save()
            p.setOpacity(min(1.0, shark * 1.5))
            p.translate(middle)
            p.rotate((1 - shark) * -35)
            p.scale(0.12 + 0.88 * shark, 0.12 + 0.88 * shark)
            p.translate(-middle)
            p.drawPixmap(QPointF(self._home.topLeft()), self._picture)
            p.restore()
        since = now - self._clicked
        if 0 <= since < CLICK * 1.6:
            t = since / (CLICK * 1.6)
            c.setAlpha(round(230 * (1 - t)))
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(c, 2.5))
            p.drawEllipse(self.at, 5 + 19 * _ease(t), 5 + 19 * _ease(t))
        if fin > 0:
            size = self.FIN * (1.9 - 0.9 * fin)
            if 0 <= since < CLICK:
                size *= 1 - 0.2 * math.sin(math.pi * since / CLICK)
            scale = p.deviceTransform().m11() or 1.0
            p.setOpacity(fin)
            c.setAlpha(60)
            p.setPen(Qt.NoPen)
            p.setBrush(c)
            p.drawEllipse(self.at + QPointF(size * 0.42, size * 0.42), size * 0.6, size * 0.6)
            p.drawImage(QRectF(self.at.x(), self.at.y(), size, size), fin_image(max(22, round(self.FIN * scale / 22) * 22 * 2)))
            p.setOpacity(1.0)
        if self.note:
            box = self._bubble()
            p.setPen(QPen(QColor(255, 255, 255, 60), 1))
            p.setBrush(QColor(8, 7, 12, 236))
            p.drawRoundedRect(box, 14, 14)
            p.setPen(QColor("#ffffff"))
            p.setFont(self._font)
            p.drawText(box.adjusted(14, 9, -12, -7), Qt.TextWordWrap | Qt.AlignVCenter, self.note)


class CornerShark(QWidget):
    """A small shark in the bottom right corner with a line about work in a window you don't see."""

    SHARK = 44

    def __init__(self):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.NoDropShadowWindowHint
                         | Qt.WindowTransparentForInput | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setWindowTitle("Emerus · Working")
        self._font = QFont(load_fonts())
        self._font.setPixelSize(14)
        self.shark = Mascot(self.SHARK)
        self.shark.setParent(self)
        self.shark.move(0, 0)
        self.shark.set_state("Processing")
        self.line = ""

    def tell(self, line: str, above: Optional[QRect] = None) -> None:
        """`above`: a window that already sits in the corner."""
        self.line = QFontMetrics(self._font).elidedText(line, Qt.ElideRight, 300)
        self.setFixedSize(self.SHARK + 8 + QFontMetrics(self._font).horizontalAdvance(self.line) + 30, self.SHARK)
        area = QGuiApplication.primaryScreen().availableGeometry()
        self.move(area.right() - self.width() - 20, (above.top() - 12 if above else area.bottom() - 20) - self.height())
        self.show()
        self.update()

    def picture(self) -> tuple[QPixmap, QRect, QPoint]:
        return self.grab(), self.geometry(), self.pos() + self.shark.geometry().center()

    def paintEvent(self, _e):  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        box = QRectF(self.SHARK + 6.5, self.height() / 2 - 15.5, self.width() - self.SHARK - 8, 31)
        p.setPen(QPen(QColor(255, 255, 255, 60), 1))
        p.setBrush(QColor(8, 7, 12, 236))
        p.drawRoundedRect(box, 15, 15)
        p.setPen(QColor("#ffffff"))
        p.setFont(self._font)
        p.drawText(box, Qt.AlignCenter, self.line)

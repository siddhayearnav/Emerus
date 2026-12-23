"""Plays a lock-in animation over the whole screen, on top of whatever is there.

The window is see-through and covers the full screen, taskbar included. It never
takes focus, so the app you were in stays the active one. Emerus doesn't look at
or copy the screen: the pixels are simply drawn above it (see lockin_fx.py).

Click anywhere or press Esc to skip. Pick the animation in Features.
"""

from __future__ import annotations

import copy
import logging
import sys
import threading
from typing import Callable

from PySide6.QtCore import QElapsedTimer, QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QCursor, QGuiApplication, QImage, QPainter
from PySide6.QtWidgets import QWidget

from emerus.ui import lockin_fx
from emerus.ui.lockin_fx import DURATION

log = logging.getLogger("emerus.lockin")

STEP = 1000 / 60  # ms between frames
AHEAD = 8  # frames prepared in advance
WORKERS = 2
VEIL = QColor(0, 0, 0, 1)


def _esc_down() -> bool:
    """Is Esc held right now? The window has no keyboard focus, so Windows is asked directly."""
    if sys.platform != "win32":
        return False
    import ctypes

    return bool(ctypes.windll.user32.GetAsyncKeyState(0x1B) & 0x8000)


class _FrameMaker:
    """Draws upcoming frames on background threads, so the interface never waits for them."""

    def __init__(self, get_effect: Callable[[], lockin_fx.Effect]):
        self._get_effect = get_effect
        self._cond = threading.Condition()
        self._frames: dict[int, object] = {}
        self._next = 0
        self._shown = -1  # newest frame number that is due
        self._stop = False
        self._setup = threading.Lock()
        self.failed = False
        for i in range(WORKERS):
            threading.Thread(target=self._run, name=f"emerus-lockin-{i}", daemon=True).start()

    def _run(self) -> None:
        try:
            with self._setup:  # the first thread builds the effect, the others reuse it
                fx = copy.copy(self._get_effect())
            last = int(DURATION / STEP)
            while True:
                with self._cond:
                    while not self._stop and self._next <= last and self._next > self._shown + AHEAD:
                        self._cond.wait(0.5)
                    if self._stop or self._next > last:
                        return
                    k = self._next = max(self._next, self._shown + 1)  # too slow? skip what's already late
                    self._next += 1
                pic = fx.frame(k * STEP)
                with self._cond:
                    self._frames[k] = pic
        except Exception:  # an animation must never take Emerus down
            log.exception("The lock-in animation failed")
            self.failed = True

    def ready(self) -> int:
        with self._cond:
            return len(self._frames)

    def take(self, ms: float):
        """Newest finished frame that is due at `ms`, or None if there's nothing newer."""
        with self._cond:
            self._shown = int(ms / STEP)
            due = [k for k in self._frames if k <= self._shown]
            pic = self._frames[max(due)] if due else None
            for k in due:
                del self._frames[k]
            self._cond.notify_all()
            return pic

    def stop(self) -> None:
        with self._cond:
            self._stop = True
            self._frames.clear()
            self._cond.notify_all()


class LockInIntro(QWidget):
    def __init__(self, on_done: Callable[[], None] = lambda: None,
                 style: Callable[[], str] = lambda: lockin_fx.DEFAULT):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
                         | Qt.WindowDoesNotAcceptFocus | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.on_done = on_done
        self.style_now = style
        self._pic = None
        self._maker: _FrameMaker | None = None
        self._effect: tuple[tuple, lockin_fx.Effect] | None = None
        self._clock = QElapsedTimer()
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.PreciseTimer)
        self._timer.timeout.connect(self._step)
        self._running = False

    # ------------------------------------------------------------ playing
    def _cover_screen(self) -> None:
        screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        self.setGeometry(screen.geometry())  # the whole screen, taskbar included
        self._set_grid(screen.geometry().width(), screen.geometry().height(), screen.devicePixelRatio())

    def _set_grid(self, w: int, h: int, ratio: float) -> None:
        self._ratio = ratio
        self._real = (round(w * ratio), round(h * ratio))
        self._cols, self._rows, self._block = lockin_fx.grid_for(*self._real)

    def _get_effect(self, style: str) -> lockin_fx.Effect:
        key = (style, self._cols, self._rows)
        if self._effect is None or self._effect[0] != key:
            self._effect = (key, lockin_fx.make(*key))
        return self._effect[1]

    def play(self, style: str | None = None) -> None:
        self._halt()
        self._cover_screen()
        name = style or self.style_now()
        self._pic = None
        self._maker = _FrameMaker(lambda: self._get_effect(name))
        self._running = False  # the clock starts once the first frames are ready
        self._clock.start()
        self._timer.start(8)
        self.show()
        self.raise_()

    def render_at(self, ms: int, style: str | None = None) -> None:
        """Jump to a moment (used for screenshots and tests)."""
        self._set_grid(self.width(), self.height(), self.devicePixelRatioF())
        self._pic = self._get_effect(style or self.style_now()).frame(ms)
        self.update()

    def _step(self) -> None:
        t = self._clock.elapsed()
        if self._maker.failed or _esc_down():
            self.finish()
            return
        if not self._running:
            if self._maker.ready() >= 4 or t > 1500:
                self._running = True
                self._clock.start()
            return
        if t >= DURATION:
            self.finish()
            return
        pic = self._maker.take(t)
        if pic is not None:
            self._pic = pic
            self.update()

    def _halt(self) -> None:
        self._timer.stop()
        if self._maker is not None:
            self._maker.stop()
            self._maker = None

    def finish(self) -> None:
        self._halt()
        self._pic = None
        self.hide()
        self.on_done()

    def mousePressEvent(self, _e):  # noqa: N802
        self.finish()

    # ------------------------------------------------------------ drawing
    def paintEvent(self, _e):  # noqa: N802
        p = QPainter(self)
        p.setCompositionMode(QPainter.CompositionMode_Source)
        pic = self._pic
        if pic is not None:
            rows, cols = pic.shape[:2]
            img = QImage(pic.data, cols, rows, cols * 4, QImage.Format_ARGB32_Premultiplied)
            w, h = cols * self._block / self._ratio, rows * self._block / self._ratio
            at = QPointF((self.width() - w) / 2, (self.height() - h) / 2)
            p.drawImage(QRectF(at.x(), at.y(), w, h), img)  # no smoothing: crisp square pixels
        # Windows lets clicks fall through fully clear pixels. A 1/255 veil keeps a
        # click-to-skip from also pressing whatever is underneath.
        p.setCompositionMode(QPainter.CompositionMode_DestinationOver)
        p.fillRect(self.rect(), Qt.GlobalColor.transparent if pic is None else VEIL)
        p.end()

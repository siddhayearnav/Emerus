"""Hides the popup when nothing has happened for a while, however it was opened.

The popup counts its own quiet time instead of relying on a conversation to end:
it may have been opened at launch, from the tray or with the shortcut, and a noisy
room can keep the microphone busy without anyone talking to Emerus.
"""

from __future__ import annotations

import time
from typing import Callable, Optional

from PySide6.QtCore import QObject, QTimer
from PySide6.QtGui import QCursor

ACTIVE = "active"  # start counting again
WAIT = "wait"  # don't hide yet, but don't start again either
TICK_MS = 200
UNSENT_SECONDS = 30  # with a half-typed request in the box
MAX_WAIT = 60  # nothing may hold it open for longer than this


class AutoHide(QObject):
    """`seconds` is the quiet time, `status` says ACTIVE, WAIT or None, `on_hide` hides the popup."""

    def __init__(self, popup, seconds: Callable[[], float], status: Callable[[], Optional[str]],
                 on_hide: Callable[[], None], clock: Callable[[], float] = time.monotonic,
                 cursor: Callable[[], object] = QCursor.pos):
        super().__init__(popup)
        self.popup, self.seconds, self.status, self.on_hide = popup, seconds, status, on_hide
        self._clock, self._cursor = clock, cursor
        self._last = clock()
        self._mouse = cursor()
        popup.activity.connect(self.touch)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.tick)
        self._timer.start(TICK_MS)

    def touch(self) -> None:
        self._last = self._clock()

    def tick(self) -> None:
        if not self.popup.isVisible():
            self.touch()
            return
        mouse, before = self._cursor(), self._mouse
        self._mouse = mouse
        if mouse != before and self.popup.frameGeometry().contains(mouse):
            self.touch()  # moving over it, not just parked there
        status = self.status()
        if status == ACTIVE:
            self.touch()
            return
        quiet = self._clock() - self._last
        limit = float(self.seconds())
        if self.popup.input.text().strip():
            limit = max(limit, UNSENT_SECONDS)
        if quiet >= limit and (status != WAIT or quiet >= MAX_WAIT):
            self.on_hide()

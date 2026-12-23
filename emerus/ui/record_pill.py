"""The small black pill that shows your screen is being recorded: a red dot, the time and a stop button.

Next to them are two switches: laptop sound and your microphone, white while they're being recorded.

It stays on top for as long as the recording runs, and stays out of the video itself. Afterwards it
says for a moment where the video went, with a button that shows it. Drag it out of the way if needed.
"""

from __future__ import annotations

from pathlib import Path
from typing import Callable, Iterable, Optional

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QGuiApplication, QPainter
from PySide6.QtWidgets import QFrame, QHBoxLayout, QVBoxLayout, QWidget

from emerus.screen_recorder import keep_out_of_video, length
from emerus.screen_sound import LAPTOP, MIC
from emerus.ui.icons import set_icon
from emerus.ui.theme import BORDER, CANVAS, MIC_ON, PRESSED, SECONDARY, TEXT, apply_css, controls_css, load_fonts
from emerus.ui.widgets import button, icon_button, text

SHOW_SAVED = 12_000  # ms


class Dot(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedSize(12, 12)
        self.lit = True

    def paintEvent(self, _e):  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(MIC_ON if self.lit else PRESSED))
        p.drawEllipse(QRectF(1, 1, 10, 10))


class RecordPill(QWidget):
    SOUNDS = {LAPTOP: ("Laptop sound", "volume", "volume-off"), MIC: ("Microphone", "mic", "mic-off")}

    def __init__(self, seconds: Callable[[], float], on_stop: Callable[[], None], on_show: Callable[[Optional[Path]], None],
                 on_sound: Callable[[str, bool], None] = lambda _name, _on: None):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus)
        self.seconds, self.path = seconds, None
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setWindowTitle("Emerus recording")
        apply_css(self, controls_css(load_fonts()) + f"QFrame#pill {{ background: {CANVAS}; border: 1px solid {BORDER}; border-radius: 24px; }}")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        frame = QFrame()
        frame.setObjectName("pill")
        frame.setFixedHeight(48)
        outer.addWidget(frame)
        row = QHBoxLayout(frame)
        row.setContentsMargins(16, 0, 8, 0)
        row.setSpacing(10)
        self.dot, self.label = Dot(), text("0:00", "label")
        self.sounds = {name: icon_button(off, title, lambda name=name: on_sound(name, name not in self.sound))
                       for name, (title, _on, off) in self.SOUNDS.items()}
        self.stop = button("Stop", on_stop)
        self.stop.setAccessibleName("Stop recording")
        self.show_it = button("Show", lambda: (on_show(self.path), self.hide()))
        self.shut = icon_button("close", "Close", self.hide)
        for w in (self.dot, self.label, *self.sounds.values(), self.stop, self.show_it, self.shut):
            w.setFocusPolicy(Qt.NoFocus)
            row.addWidget(w)
        self.show_sound(())
        self._drag, self._moved = None, False
        self._tick = QTimer(self)
        self._tick.timeout.connect(self.refresh)
        self._gone = QTimer(self)
        self._gone.setSingleShot(True)
        self._gone.timeout.connect(self.hide)

    def show_sound(self, on: Iterable[str]) -> None:
        """Which of the two is being recorded."""
        self.sound = set(on)
        for name, (title, lit, off) in self.SOUNDS.items():
            is_on, b = name in self.sound, self.sounds[name]
            set_icon(b, lit if is_on else off, TEXT if is_on else SECONDARY)
            says = f"{title} is being recorded. Click to leave it out." if is_on else f"{title} isn't recorded. Click to record it."
            b.setToolTip(says)
            b.setAccessibleName(says)

    def _look(self, recording: bool) -> None:
        for b in self.sounds.values():
            b.setVisible(recording)
            b.setEnabled(True)
        self.dot.setVisible(recording)
        self.stop.setVisible(recording)
        self.stop.setEnabled(True)
        self.show_it.setVisible(not recording)
        self.shut.setVisible(not recording)

    def starting(self) -> None:
        """Not recording yet: it can take Windows a second or two."""
        self._gone.stop()
        self._look(True)
        self.dot.lit = False
        self.label.setText("Starting…")
        self._appear()

    def recording(self) -> None:
        self._gone.stop()
        self._look(True)
        self.dot.lit = True
        self.label.setText("0:00")
        self._appear()
        self._tick.start(500)

    def refresh(self) -> None:
        self.dot.lit = not self.dot.lit
        self.dot.update()
        before = len(self.label.text())
        self.label.setText(length(self.seconds()))
        if len(self.label.text()) != before:
            self._appear()

    def saving(self) -> None:
        self._tick.stop()
        self.label.setText("Saving…")
        for b in (self.stop, *self.sounds.values()):
            b.setEnabled(False)
        self._appear()

    def saved(self, path: Path, seconds: float) -> None:
        self._tick.stop()
        self.path = path
        self._look(False)
        self.label.setText(f"Recording saved, {length(seconds)}")
        self._appear()
        self._gone.start(SHOW_SAVED)

    def over(self) -> None:
        self._tick.stop()
        self.hide()

    def _appear(self) -> None:
        self.adjustSize()
        if not self._moved:
            g = QGuiApplication.primaryScreen().availableGeometry()
            self.move(g.right() - self.width() - 16, g.top() + 16)
        self.show()
        keep_out_of_video(self)

    def mousePressEvent(self, e):  # noqa: N802
        if e.button() == Qt.LeftButton:
            self._drag = e.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, e):  # noqa: N802
        if self._drag is not None:
            self.move(e.globalPosition().toPoint() - self._drag)
            self._moved = True

    def mouseReleaseEvent(self, _e):  # noqa: N802
        self._drag = None

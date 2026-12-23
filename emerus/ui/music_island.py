"""Floating music island: a small black pill at the top of the screen.

It appears only while something is playing or paused, from your music folder
or in the Spotify app (see emerus/music/now_playing.py), and grows a little when
you hover it to show the progress, volume and stop. Scroll over it to change the
volume. Drag it anywhere; it remembers the spot. The arrow hides it while the
music plays on; it comes back from the tray menu, or when you start music again
after stopping it. Switch it off for good in Features. It reads only what the
music player already knows (the song's title and artist), and stores nothing but
its position.
"""

from __future__ import annotations

import time

from PySide6.QtCore import QPoint, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QGuiApplication, QPainter
from PySide6.QtWidgets import QFrame, QHBoxLayout, QVBoxLayout, QWidget

from emerus.ui.icons import set_icon
from emerus.ui.theme import BORDER, CANVAS, SECONDARY, TEXT, apply_css, controls_css, load_fonts
from emerus.ui.widgets import ElidedLabel, divider, icon_button, icon_label, icon_tile, text

WIDTH = 472
GAP = 3.0  # seconds without any song before the music counts as over, not just between songs
LONG_PAUSE = 30.0  # seconds paused before playing again counts as starting music
NOTCH = 120  # one click of a mouse wheel; touchpads send smaller amounts that add up


def _fmt(ms: int) -> str:
    s = max(0, ms // 1000)
    return f"{s // 60}:{s % 60:02d}"


class Track(QWidget):
    """A thin bar that is filled up to `frac`."""

    def __init__(self, color: str):
        super().__init__()
        self.setFixedHeight(16)
        self.frac = 0.0
        self._color = color

    def paintEvent(self, _e):  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        r = QRectF(0, self.height() / 2 - 2, self.width(), 4)
        p.setBrush(QColor(BORDER))
        p.drawRoundedRect(r, 2, 2)
        if self.frac > 0:
            p.setBrush(QColor(self._color))
            p.drawRoundedRect(QRectF(r.left(), r.top(), max(4.0, r.width() * min(1.0, self.frac)), 4), 2, 2)


class VolumeTrack(Track):
    """The volume bar. Click or drag along it to set the volume."""

    clicked = Signal(float)  # where on the bar, 0 to 1

    def _pick(self, e) -> None:
        self.clicked.emit(min(1.0, max(0.0, e.position().x() / self.width())))

    def mousePressEvent(self, e):  # noqa: N802
        if e.button() == Qt.LeftButton:
            self._pick(e)

    def mouseMoveEvent(self, e):  # noqa: N802
        if e.buttons() & Qt.LeftButton:
            self._pick(e)

    def mouseReleaseEvent(self, e):  # noqa: N802
        e.accept()


class MusicIsland(QWidget):
    moved = Signal()  # shown, hidden, moved or resized

    def __init__(self, player, settings):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
                         | Qt.WindowDoesNotAcceptFocus)
        self.player = player
        self.s = settings
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setWindowTitle("Emerus music")
        apply_css(self, controls_css(load_fonts()) + f"""
            QFrame#island {{ background: {CANVAS}; border: 1px solid {BORDER}; border-radius: 28px; }}
            QFrame#tile {{ border: 1px solid {BORDER}; }}
        """)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.frame = QFrame()
        self.frame.setObjectName("island")
        self.frame.setFixedWidth(WIDTH)
        outer.addWidget(self.frame)

        v = QVBoxLayout(self.frame)
        v.setContentsMargins(12, 8, 12, 8)
        v.setSpacing(8)
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(icon_tile("music", 40))
        col = QVBoxLayout()
        col.setSpacing(0)
        col.setContentsMargins(0, 5, 0, 5)
        self.title, self.artist = ElidedLabel(kind="label"), ElidedLabel(kind="caption")
        col.addWidget(self.title)
        col.addWidget(self.artist)
        row.addLayout(col, 1)
        self.b_prev = self._btn("previous", "Previous", lambda: self.player.previous())
        self.b_play = self._btn("pause", "Pause", self._toggle, boxed=True)
        self.b_next = self._btn("next", "Next", lambda: self.player.next())
        self.b_hide = self._btn("hide", "Hide the island (bring it back from the Emerus tray icon)",
                                lambda: self.set_tucked(True))
        for b in (self.b_prev, self.b_play, self.b_next, self.b_hide):
            row.addWidget(b)
        v.addLayout(row)

        # Extra row, shown on hover
        self.more = QWidget()
        mv = QVBoxLayout(self.more)
        mv.setContentsMargins(0, 0, 0, 7)
        mv.setSpacing(8)
        mv.addWidget(divider())
        r2 = QHBoxLayout()
        r2.setContentsMargins(4, 0, 0, 0)
        r2.setSpacing(8)
        self.time, self.total = text("0:00", "caption"), text("0:00", "caption")
        self.bar = Track(TEXT)
        r2.addWidget(self.time)
        r2.addWidget(self.bar, 1)
        r2.addWidget(self.total)
        self.gap = QWidget()  # takes the bar's place when the song's length isn't known
        r2.addWidget(self.gap, 1)
        self.b_down = self._btn("minus", "Volume down", lambda: self.player.change_volume(-0.1))
        self.level = VolumeTrack(SECONDARY)
        self.level.setFixedWidth(64)
        self.level.setToolTip("Volume")
        self.level.clicked.connect(self._set_volume)
        self.vol = text("", "caption")
        self.b_up = self._btn("plus", "Volume up", lambda: self.player.change_volume(0.1))
        r2.addWidget(icon_label("volume"))
        for w in (self.b_down, self.level, self.vol, self.b_up):
            r2.addWidget(w)
        r2.addWidget(self._btn("stop", "Stop the music", lambda: self.player.stop()))
        mv.addLayout(r2)
        v.addWidget(self.more)
        self.more.hide()

        self._drag = None
        self._moved = False
        self._scrolled = 0
        self.tucked = False  # hidden with the arrow button
        self._clock = time.monotonic
        self._quiet = None  # while tucked: (since when nothing plays, whether a song is still paused)
        self._pinned_open = False
        self._leave = QTimer(self)
        self._leave.setSingleShot(True)
        self._leave.setInterval(600)
        self._leave.timeout.connect(lambda: self.set_open(False))
        self.frame.setFocus()  # so no button starts out highlighted
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.refresh)
        self._timer.start(250)

    def _btn(self, icon, tip, slot, boxed=False):
        return icon_button(icon, tip, lambda: (slot(), self.refresh()), boxed)

    def _volume(self) -> float | None:
        """Your own music's volume. Spotify's can't be read: its buttons turn the computer's volume."""
        return None if self.player.active is self.player.spotify else self.player.local.volume

    def _set_volume(self, level: float) -> None:
        now = self._volume()
        if now is not None:
            self.player.change_volume(level - now)
            self.refresh()

    def _toggle(self) -> None:
        if self.player.is_playing():
            self.player.pause()
        else:
            self.player.resume()

    # ------------------------------------------------------------- updates
    def refresh(self) -> None:
        on = bool(self.s.get("widget_music"))
        has = self.player.has_queue()
        if self.tucked:
            self._watch_for_new_music(has)
        if not on or not has or self.tucked:
            if self.isVisible():
                self.hide()
            return
        t = self.player.current()
        playing = self.player.is_playing()
        self.title.setText(t.title if t else "Music")
        self.artist.setText((t.artist or t.album) if t else "")
        self.title.setToolTip(self.title.text())
        set_icon(self.b_play, "pause" if playing else "play")
        self.b_play.setToolTip("Pause" if playing else "Play")
        self.b_play.setAccessibleName(self.b_play.toolTip())
        pos, dur = self.player.progress()
        self.bar.frac = pos / dur if dur else 0.0
        self.bar.update()
        for w in (self.time, self.bar, self.total):  # no length known, so no progress to show
            w.setVisible(bool(dur))
        self.gap.setVisible(not dur)
        self.time.setText(_fmt(pos) if dur else "")
        self.total.setText(_fmt(dur) if dur else "")
        level = self._volume()
        self.level.setVisible(level is not None)
        for b in (self.b_down, self.b_up):
            b.setVisible(level is None)
        self.level.frac = level or 0.0
        self.level.update()
        self.vol.setText(self.player.volume_label if level is None else f"{round(level * 100)}%")
        if not self.isVisible():
            self.adjustSize()
            self._place()
            self.show()

    def set_tucked(self, on: bool) -> None:
        """Hide the island while the music plays on, or bring it back."""
        self.tucked = on
        self._quiet = None
        if on:
            self._leave.stop()
            self.set_open(False)
        self.refresh()

    def _watch_for_new_music(self, has: bool) -> None:
        """Come back when music starts after it was stopped, not at every new song."""
        now = self._clock()
        if not (has and self.player.is_playing()):
            if self._quiet is None or self._quiet[1] != has:
                self._quiet = (now, has)
            return
        if self._quiet is not None:
            since, paused = self._quiet
            self.tucked = now - since < (LONG_PAUSE if paused else GAP)
            self._quiet = None

    def set_open(self, on: bool) -> None:
        if self._pinned_open:
            on = True
        if self.more.isVisible() == on:
            return
        self.more.setVisible(on)
        self.adjustSize()

    def _place(self) -> None:
        pos = self.s.get("music_island_pos")
        if pos and len(pos) == 2:
            self.move(QPoint(int(pos[0]), int(pos[1])))
            return
        g = QGuiApplication.primaryScreen().availableGeometry()
        self.move(QPoint(g.center().x() - self.width() // 2, g.top() + 12))

    def showEvent(self, e):  # noqa: N802
        super().showEvent(e)
        self.moved.emit()

    def hideEvent(self, e):  # noqa: N802
        super().hideEvent(e)
        self.moved.emit()

    def resizeEvent(self, e):  # noqa: N802
        super().resizeEvent(e)
        self.moved.emit()

    def moveEvent(self, e):  # noqa: N802
        super().moveEvent(e)
        self.moved.emit()

    # ------------------------------------------------------------- mouse
    def enterEvent(self, _e):  # noqa: N802
        self._leave.stop()
        self.set_open(True)

    def leaveEvent(self, _e):  # noqa: N802
        self._leave.start()

    def wheelEvent(self, e):  # noqa: N802
        self._scrolled += e.angleDelta().y()
        notches = int(self._scrolled / NOTCH)
        if notches:
            self._scrolled -= notches * NOTCH
            self.player.change_volume(notches * 0.04)
            self.refresh()
        e.accept()

    def mousePressEvent(self, e):  # noqa: N802
        if e.button() == Qt.LeftButton:
            self._drag = e.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, e):  # noqa: N802
        if self._drag is not None:
            self.move(e.globalPosition().toPoint() - self._drag)
            self._moved = True

    def mouseReleaseEvent(self, _e):  # noqa: N802
        if self._drag is not None and self._moved:
            self.s.set("music_island_pos", [self.x(), self.y()])
        self._drag = None
        self._moved = False


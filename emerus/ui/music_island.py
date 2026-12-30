"""Floating music island: a small piano black pill at the top of the screen.

It appears only while something is playing or paused, from your music folder
or in the Spotify app (see emerus/music/now_playing.py), and grows a little when
you hover it to show the progress, volume and stop. Scroll over it to change the
volume. A thin line along the bottom shows how far the song is while it's closed. Drag it anywhere; it remembers the spot. At the left or right side of the
screen it stands upright, and it lies flat again anywhere else. It opens towards the
middle of the screen, so it always fits. The arrow hides it while the
music plays on; it comes back from the tray menu, or when you start music again
after stopping it. Switch it off for good in Features. It reads only what the
music player already knows (the song's title, artist and cover), and stores nothing but
its position and screen edge.
"""

from __future__ import annotations

import time

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import QBoxLayout, QHBoxLayout, QVBoxLayout, QWidget

from emerus.ui import dock
from emerus.ui.glass import PianoFrame, bar_fill, glass_css
from emerus.ui.glass_icons import Cover, cover_image, plain, set_glass_icon
from emerus.ui.theme import apply_css, controls_css, load_fonts
from emerus.ui.widgets import ElidedLabel, divider, icon_button, set_tip, text

WIDTH = 472
UPRIGHT = 58  # its width when it stands upright
PANEL = 236  # what opens next to it then
RADIUS = 28
STAND, LIE = 90, 150  # px from the mouse to the side of the screen where it stands up, and lies down again
GAP = 3.0  # seconds without any song before the music counts as over, not just between songs
LONG_PAUSE = 30.0  # seconds paused before playing again counts as starting music
NOTCH = 120  # one click of a mouse wheel; touchpads send smaller amounts that add up


def _fmt(ms: int) -> str:
    s = max(0, ms // 1000)
    return f"{s // 60}:{s % 60:02d}"


class Track(QWidget):
    """A thin bar that is filled up to `frac`."""

    def __init__(self, knob: bool = False):
        super().__init__()
        self.setFixedHeight(16)
        self.frac = 0.0
        self._knob = knob

    def paintEvent(self, _e):  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        r = QRectF(0, self.height() / 2 - 2, self.width(), 4)
        p.setBrush(QColor(255, 255, 255, 44))
        p.drawRoundedRect(r, 2, 2)
        end = max(4.0, r.width() * min(1.0, self.frac))
        if self.frac > 0:
            p.setBrush(bar_fill(0, end))
            p.drawRoundedRect(QRectF(0, r.top(), end, 4), 2, 2)
        if self._knob:
            p.setBrush(QColor("white"))
            p.drawEllipse(QPointF(min(max(5.0, end), r.width() - 5), self.height() / 2), 5, 5)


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


class IslandFrame(PianoFrame):
    """While the island is closed, a thin line along its bottom shows how far the song is."""

    def __init__(self):
        super().__init__(RADIUS)
        self.frac = 0.0  # 0 shows no line

    def paintEvent(self, e):  # noqa: N802
        super().paintEvent(e)
        if self.frac <= 0:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        y, start, end = self.height() - 4.5, 32.0, self.width() - 32.0
        at = start + (end - start) * min(1.0, self.frac)
        for x, ink in ((end, QColor(255, 255, 255, 38)), (at, QBrush(bar_fill(start, at)))):
            p.setPen(QPen(ink, 2, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QPointF(start, y), QPointF(x, y))


class MusicIsland(QWidget):
    moved = Signal()  # shown, hidden, moved or resized
    settled = Signal()  # it has a new place to rest

    def __init__(self, player, settings):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
                         | Qt.WindowDoesNotAcceptFocus)
        self.player = player
        self.s = settings
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setWindowTitle("Emerus music")
        apply_css(self, controls_css(load_fonts()) + glass_css())
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.frame = IslandFrame()
        outer.addWidget(self.frame)

        # Both boxes turn when the island stands up: see _turn().
        self.box = QBoxLayout(QBoxLayout.TopToBottom, self.frame)
        self.row = QBoxLayout(QBoxLayout.LeftToRight)
        self.row.setSpacing(8)
        self.art = Cover(40)
        self.row.addWidget(self.art)
        self.names = QWidget()
        col = QVBoxLayout(self.names)
        col.setSpacing(0)
        col.setContentsMargins(0, 5, 0, 5)
        self.title, self.artist = ElidedLabel(kind="label"), ElidedLabel(kind="caption")
        col.addWidget(self.title)
        col.addWidget(self.artist)
        col.addStretch(1)
        self.row.addWidget(self.names, 1)
        self.b_prev = self._btn("previous", "Previous", lambda: self.player.previous())
        self.b_play = self._btn("pause", "Pause", self._toggle, boxed=True)
        self.b_next = self._btn("next", "Next", lambda: self.player.next())
        self.b_hide = self._btn("hide", "Hide the island (bring it back from the Emerus tray icon)",
                                lambda: self.set_tucked(True))
        for b in (self.b_prev, self.b_play, self.b_next, self.b_hide):
            self.row.addWidget(b, 0, Qt.AlignCenter)
        self.box.addLayout(self.row)

        # Shown on hover: a row under the island, or a panel next to it when it stands upright
        self.more = QWidget()
        self.more_box = QBoxLayout(QBoxLayout.TopToBottom, self.more)
        self.more_box.setSpacing(8)
        self.line = divider()
        self.more_box.addWidget(self.line)
        self.tools = QBoxLayout(QBoxLayout.LeftToRight)
        self.tools.setSpacing(8)
        r2 = self.bar_row = QHBoxLayout()
        r2.setSpacing(8)
        self.time, self.total = text("0:00", "caption"), text("0:00", "caption")
        self.bar = Track(knob=True)
        r2.addWidget(self.time)
        r2.addWidget(self.bar, 1)
        r2.addWidget(self.total)
        self.gap = QWidget()  # takes the bar's place when the song's length isn't known
        r2.addWidget(self.gap, 1)
        self.tools.addLayout(r2)
        r3 = QHBoxLayout()
        r3.setSpacing(8)
        self.b_down = self._btn("minus", "Volume down", lambda: self.player.change_volume(-0.1))
        self.level = VolumeTrack()
        self.level.setMinimumWidth(64)
        self.level.setToolTip("Volume")
        self.level.clicked.connect(self._set_volume)
        self.vol = text("", "caption")
        self.b_up = self._btn("plus", "Volume up", lambda: self.player.change_volume(0.1))
        r3.addWidget(plain("volume"))
        r3.addWidget(self.b_down)
        r3.addWidget(self.level, 1)
        for w in (self.vol, self.b_up):
            r3.addWidget(w)
        r3.addWidget(self._btn("stop", "Stop the music", lambda: self.player.stop()))
        self.tools.addLayout(r3)
        self.more_box.addLayout(self.tools)
        self.box.addWidget(self.more)
        self.more.hide()

        self._drag = None
        self._moved = False
        self._cover: bytes | None = None  # what self.art shows
        self._edge = dock.TOP  # the screen edge it rests at, or dock.FREE
        self._rest = QRect()  # where it is when it isn't open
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
        self._turn()
        self._settle()
        self._screens = dock.Screens(self._settle, self)

    def _btn(self, icon, tip, slot, boxed=False):
        b = icon_button(icon, tip, lambda: (slot(), self.refresh()), boxed)
        set_glass_icon(b, icon)
        return b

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
        set_tip(self.title, self.title.text())
        cover = self.player.cover()
        if cover is not self._cover:
            self._cover = cover
            self.art.set_picture(cover_image(cover, self.player.active is self.player.spotify))
        set_glass_icon(self.b_play, "pause" if playing else "play")
        self.b_play.setToolTip("Pause" if playing else "Play")
        self.b_play.setAccessibleName(self.b_play.toolTip())
        pos, dur = self.player.progress()
        self.bar.frac = pos / dur if dur else 0.0
        self.bar.update()
        self._show_line()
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
            self._settle()
            self.show()

    def _show_line(self) -> None:
        """Only on the closed, flat island: open it has the full bar, and upright it's too narrow."""
        frac = self.bar.frac if self.more.isHidden() and not self.upright else 0.0
        if frac != self.frame.frac:
            self.frame.frac = frac
            self.frame.update()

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
        self._show_line()
        self._fit()

    # ------------------------------------------------------------ placement
    @property
    def upright(self) -> bool:
        return self._edge in dock.SIDES

    def resting_place(self) -> QRect | None:
        """The part of the screen the desktop widgets leave free for it, also while no music plays."""
        return QRect(self._rest) if self.s.get("widget_music") else None

    def _turn(self) -> None:
        """Lay everything out for the edge it's at. Upright, the song's name moves to the panel."""
        up = self.upright
        across = QBoxLayout.RightToLeft if self._edge == dock.RIGHT else QBoxLayout.LeftToRight
        self.row.setDirection(QBoxLayout.TopToBottom if up else QBoxLayout.LeftToRight)
        # At the bottom the island opens upwards, so its buttons stay under the mouse.
        self.box.setDirection(across if up else
                              QBoxLayout.BottomToTop if self._edge == dock.BOTTOM else QBoxLayout.TopToBottom)
        self.more_box.setDirection(across if up else
                                   QBoxLayout.BottomToTop if self._edge == dock.BOTTOM else QBoxLayout.TopToBottom)
        self.tools.setDirection(QBoxLayout.TopToBottom if up else QBoxLayout.LeftToRight)
        self.box.setContentsMargins(*((8, 12, 8, 12) if up else (12, 8, 12, 8)))
        self.box.setSpacing(8)
        self.line.setObjectName("vdivider" if up else "divider")
        self.line.style().unpolish(self.line)
        self.line.style().polish(self.line)
        self.tools.setStretch(self.tools.indexOf(self.bar_row), 0 if up else 1)
        home, away = (self.tools, self.row) if up else (self.row, self.tools)
        away.removeWidget(self.names)
        if home.indexOf(self.names) < 0:
            home.insertWidget(0 if up else 1, self.names, 1)
        self.more_box.setContentsMargins(*((4, 0, 4, 0) if up else (0, 7, 0, 0) if self._edge == dock.BOTTOM
                                           else (0, 0, 0, 7)))
        self.level.setMaximumWidth(16777215 if up else 64)
        self.more.setFixedWidth(PANEL if up else WIDTH - 24)

    def _size(self) -> QSize:
        """What it needs right now."""
        opened = not self.more.isHidden()
        self.frame.setFixedWidth((UPRIGHT + PANEL + 8 if opened else UPRIGHT) if self.upright else WIDTH)
        self.ensurePolished()
        self.box.invalidate()
        self.layout().invalidate()
        self.layout().activate()
        return self.sizeHint()

    def _fit(self) -> None:
        """Grow or shrink in place, towards the middle of the screen."""
        size = self._size()
        if self._drag is not None:
            self.resize(size)  # where it goes is up to the mouse
            return
        r = QRect(self._rest.topLeft(), size)
        if self._edge == dock.RIGHT:
            r.moveLeft(dock.far_x(self._rest) - size.width())
        if self.upright:
            r.moveTop(self._rest.center().y() - size.height() // 2)
        elif self._edge == dock.BOTTOM:
            r.moveTop(dock.far_y(self._rest) - size.height())
        self.setGeometry(dock.inside(r, dock.screen_for(self._rest).availableGeometry()))

    def _settle(self) -> None:
        """Go to the saved place, or the top middle. Always on a screen that's there, and all of it in sight."""
        if self._drag is not None:
            return
        pos = self.s.get("music_island_pos")
        pos = QPoint(int(pos[0]), int(pos[1])) if pos and len(pos) == 2 else None
        edge = self.s.get("music_island_edge")
        before = QRect(self._rest)
        was_open = not self.more.isHidden()
        self.more.hide()
        if pos is None:
            edge = dock.TOP
        elif edge is None:  # saved before the island could stand upright
            r = QRect(pos, before.size())
            edge = self._edge_at(r, dock.screen_for(r).availableGeometry())
        if edge != self._edge:
            self._edge = edge
            self._turn()
        size = self._size()
        if pos is None:
            area = QGuiApplication.primaryScreen().availableGeometry()
            pos = QPoint(area.center().x() - size.width() // 2, area.y())
        else:
            area = dock.screen_for(QRect(pos, size)).availableGeometry()
        r = QRect(pos, size)
        m = dock.MARGIN
        if edge == dock.LEFT:
            r.moveLeft(area.x() + m)
        elif edge == dock.RIGHT:
            r.moveLeft(dock.far_x(area) - m - size.width())
        elif edge == dock.TOP:
            r.moveTop(area.y() + m)
        elif edge == dock.BOTTOM:
            r.moveTop(dock.far_y(area) - m - size.height())
        self._rest = dock.inside(r, area.adjusted(m, m, -m, -m))
        self.more.setVisible(was_open)
        self._fit()
        if self._rest != before:
            self.settled.emit()

    @staticmethod
    def _edge_at(r: QRect, area: QRect) -> str:
        """Which edge a flat island was dropped at. Its wide ends reach the sides easily, so there it must touch."""
        gaps = dock.edge_gaps(r, area)
        if min(gaps[dock.TOP], gaps[dock.BOTTOM]) <= dock.SNAP:
            return dock.TOP if gaps[dock.TOP] <= gaps[dock.BOTTOM] else dock.BOTTOM
        return next((side for side in dock.SIDES if gaps[side] <= 4), dock.FREE)

    def _drag_edge(self, mouse: QPoint, area: QRect) -> str:
        """Stand up or lie down while it's being dragged, by how near the mouse is to the side."""
        side, away = min((dock.LEFT, mouse.x() - area.x()), (dock.RIGHT, dock.far_x(area) - mouse.x()),
                         key=lambda s: s[1])
        level = min(mouse.y() - area.y(), dock.far_y(area) - mouse.y())  # in a corner, the nearest edge has it
        if away < (LIE if self.upright else STAND) and away < level:
            return side
        return dock.FREE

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
            self._drag = e.globalPosition().toPoint() - self.pos()
            self._moved = False

    def mouseMoveEvent(self, e):  # noqa: N802
        if self._drag is None:
            return
        mouse = e.globalPosition().toPoint()
        self._moved = True
        area = (QGuiApplication.screenAt(mouse) or dock.screen_for(self.geometry())).availableGeometry()
        edge = self._drag_edge(mouse, area)
        if (edge in dock.SIDES) != self.upright or (self.upright and edge != self._edge):
            self._edge = edge
            self._turn()
            size = self._size()
            self._drag = QPoint(size.width() // 2, min(size.height() // 2, 32))  # keep hold of it
            self.resize(size)
        self.move(mouse - self._drag)

    def mouseReleaseEvent(self, e):  # noqa: N802
        if self._drag is None or e.button() != Qt.LeftButton:
            return
        self._drag = None
        if self._moved:
            self._moved = False
            r = self.geometry()
            area = dock.screen_for(r).availableGeometry()
            r = dock.inside(r, area)
            edge = self._edge if self.upright else self._edge_at(r, area)
            self.s.set("music_island_pos", [r.x(), r.y()])
            self.s.set("music_island_edge", edge)
            self._settle()

"""The Emerus popup: the shark at the top middle of the screen, and a glassy black text bar under it.

There is no box around it. The shark's face shows the state, and it gets a purple
aura while Emerus talks. The text bar shows what Emerus says, or what it heard, or
a short hint. A pink dot in the bar means the microphone is open. Once Emerus is
done, the text goes and only the dot stays, unless it asked you something.

Click the shark to mute Emerus: it stops listening and talking until you click
again. Right-click for every option. Drag any part to move the popup. A second bar
to type in shows when you open the popup by hand. Esc sends Emerus to the tray,
where it waits for the wake phrase.
"""

from __future__ import annotations

import math
import time
from functools import lru_cache
from typing import Callable, Optional

import numpy as np
from PySide6.QtCore import QPoint, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QGuiApplication, QImage, QLinearGradient, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QApplication, QHBoxLayout, QLabel, QLineEdit, QVBoxLayout, QWidget

from emerus.ui.art import mascot
from emerus.ui.icons import set_icon
from emerus.ui.theme import CANVAS, MIC_ON, SECONDARY, STATE_LABELS, TEXT, apply_css, controls_css, load_fonts
from emerus.ui.widgets import Mascot, icon_button, set_property, text

IDLE = ("Listening", "Ready")
AFTER_SPEECH = 1.0  # seconds the text stays once Emerus has said it
READ_BASE, READ_PER_CHAR, READ_MAX = 1.2, 0.045, 12.0  # but never less than it takes to read
AURA = "#a16cff"  # the light purple in the shark

# The bar's hint when there is no request or reply. Any other state shows its own detail there.
HINTS = {"Paused": "Muted. Click the shark to unmute."}


@lru_cache(maxsize=4)
def _aura_image(size: int, art: int) -> Optional[QImage]:
    """A soft purple glow in the shark's own shape. `size` is the picture's side and `art` the shark's."""
    shark = mascot("Speaking", art)
    if shark is None:
        return None
    full = QImage(size, size, QImage.Format_Alpha8)
    full.fill(0)
    p = QPainter(full)
    p.drawImage((size - shark.width()) // 2, (size - shark.height()) // 2, shark)
    p.end()
    side = min(size, 128)  # a blur has no detail to lose, so it is made small and enlarged
    small = full.scaled(side, side, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    solid = np.frombuffer(small.constBits(), np.uint8).reshape(side, small.bytesPerLine())[:, :side] / 255.0

    def blur(a, radius):
        kernel = np.ones(2 * radius + 1) / (2 * radius + 1)
        for _ in range(3):  # three box blurs look like a real one
            for axis in (0, 1):
                a = np.apply_along_axis(np.convolve, axis, a, kernel, "same")
        return a

    glow = np.clip(blur(solid, max(1, side // 40)) * 0.8 + blur(solid, max(1, side // 11)) * 1.9, 0, 1)
    edge = np.minimum(np.arange(side), np.arange(side)[::-1]) / (side * 0.12)
    fade = np.clip(edge, 0, 1)
    glow = glow * fade[:, None] * fade[None, :]  # nothing may be left at the edge, or it would show as a box
    c = QColor(AURA)
    out = np.empty((side, side, 4), np.uint8)
    out[..., 0], out[..., 1], out[..., 2], out[..., 3] = c.red(), c.green(), c.blue(), (glow * 255).round()
    img = QImage(out.tobytes(), side, side, side * 4, QImage.Format_RGBA8888).copy()
    return img.convertToFormat(QImage.Format_ARGB32_Premultiplied).scaled(
        size, size, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)


class Aura(QWidget):
    """Holds the shark, and paints the purple aura behind it while Emerus talks.

    It fades in and out and breathes slowly. The timer runs only while there is something to animate.
    """

    FRAME_MS = 33
    FADE = 0.3  # seconds
    BREATH = 1.8

    def __init__(self, shark: Mascot, margin: int, clock: Callable[[], float] = time.monotonic):
        super().__init__()
        self.setFixedSize(shark.width() + 2 * margin, shark.height() + 2 * margin)
        shark.setParent(self)
        shark.move(margin, margin)
        self.shark = shark
        self.level = 0.0  # 0 is off, 1 is fully on
        self._on = False
        self._clock = clock
        self._last = clock()
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)

    def set_on(self, on: bool) -> None:
        self._on = on
        self._sync_timer()

    def _sync_timer(self) -> None:
        if self.isVisible() and (self._on or self.level > 0):
            if not self._timer.isActive():
                self._last = self._clock()
                self._timer.start(self.FRAME_MS)
        else:
            self._timer.stop()
            if not self.isVisible():
                self.level = 0.0

    def showEvent(self, e):  # noqa: N802
        super().showEvent(e)
        self._sync_timer()

    def hideEvent(self, e):  # noqa: N802
        super().hideEvent(e)
        self._sync_timer()

    def _tick(self) -> None:
        now = self._clock()
        step = (now - self._last) / self.FADE
        self._last = now
        self.level = min(1.0, max(0.0, self.level + (step if self._on else -step)))
        self._sync_timer()
        self.update()

    def paintEvent(self, _e):  # noqa: N802
        if self.level <= 0:
            return
        scale = self.devicePixelRatioF()
        img = _aura_image(round(self.width() * scale), round(self.shark.width() * scale))
        if img is None:
            return
        breath = 0.5 + 0.5 * math.sin(self._last * 2 * math.pi / self.BREATH)
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.setOpacity(self.level * (0.7 + 0.3 * breath))
        side = self.width() * (0.93 + 0.07 * breath)
        off = (self.width() - side) / 2
        p.drawImage(QRectF(off, off, side, side), img)


class Glass(QWidget):
    """A rounded bar with a glassy black finish: see-through black, a soft shine on top, a thin light edge."""

    RADIUS = 17.0

    def paintEvent(self, _e):  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        body = QLinearGradient(r.topLeft(), r.bottomLeft())
        body.setColorAt(0, QColor(16, 14, 22, 224))
        body.setColorAt(1, QColor(2, 1, 5, 234))
        edge = QLinearGradient(r.topLeft(), r.bottomLeft())
        edge.setColorAt(0, QColor(255, 255, 255, 84))
        edge.setColorAt(1, QColor(255, 255, 255, 22))
        p.setPen(QPen(edge, 1))
        p.setBrush(body)
        radius = min(self.RADIUS, r.height() / 2)
        p.drawRoundedRect(r, radius, radius)
        top = QRectF(r.x() + 2, r.y() + 1.5, r.width() - 4, min(15.0, r.height() / 2))
        shine = QLinearGradient(top.topLeft(), top.bottomLeft())
        shine.setColorAt(0, QColor(255, 255, 255, 38))
        shine.setColorAt(1, QColor(255, 255, 255, 4))
        p.setPen(Qt.NoPen)
        p.setBrush(shine)
        p.drawRoundedRect(top, top.height() / 2, top.height() / 2)


def _style(font: str) -> str:
    return controls_css(font) + f"""
    QPushButton#send {{ background: {TEXT}; border: 1px solid {TEXT}; border-radius: 15px; padding: 0; }}
    QPushButton#send:hover, QPushButton#send:focus {{ background: {SECONDARY}; }}
    QLabel#micdot {{ background: {MIC_ON}; border-radius: 3px; }}
    QLabel#says[quiet="true"] {{ color: {SECONDARY}; }}
    QLineEdit#ask {{ background: transparent; border: none; padding: 0; placeholder-text-color: {SECONDARY}; }}
    """


class Popup(QWidget):
    mute_clicked = Signal()
    menu_requested = Signal(QPoint)  # where on the screen
    hide_clicked = Signal()
    text_submitted = Signal(str)
    activity = Signal()  # opened, used, or something new to read: it shouldn't hide yet

    WIDTH = 380  # fixed, so the shark never moves sideways. The empty parts are see-through.
    SHARK, GLOW = 96, 52  # the shark, and the room around it for the aura
    TEXT_W = 328  # the widest line in the text bar
    TOP = 18  # from the top of the screen to the shark. The aura may reach past the edge.

    def __init__(self):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setWindowTitle("Emerus")
        apply_css(self, _style(load_fonts()))

        self._state = "Processing"
        self._detail = ""
        self._heard = self._reply = ""
        self._mic = False
        self._paused = False
        self._voice_ok: "bool | None" = None  # None until speech recognition has loaded or failed
        self._component: dict[str, tuple[bool, str]] = {}
        self._user_moved = False
        self._drag = None
        self._pressed_shark = False
        self._press_at = QPoint()
        self.avoid: Callable[[], Optional[QRect]] = lambda: None  # something else at the top middle to stay under
        self._shown_first = False  # the reply on screen is still to be spoken
        self.expanded = False  # the text box is showing
        self.waiting: Callable[[], bool] = lambda: False  # has Emerus asked something you haven't answered?
        self._cleared = False  # done with the last request, so no text until something new
        self._shown_at = 0.0

        self.setFixedWidth(self.WIDTH)
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        self.mascot = Mascot(self.SHARK)
        self.mascot.setCursor(Qt.PointingHandCursor)
        self.aura = Aura(self.mascot, self.GLOW)
        v.addWidget(self.aura, 0, Qt.AlignHCenter)
        v.addSpacing(8 - self.GLOW)  # the bar sits right under the shark, over the aura's lower edge
        v.addWidget(self._build_bar(), 0, Qt.AlignHCenter)
        v.addSpacing(6)
        self.controls = self._build_controls()
        v.addWidget(self.controls, 0, Qt.AlignHCenter)
        self.controls.hide()
        v.addStretch(1)
        self.bar.raise_()

        self._clear_timer = QTimer(self)
        self._clear_timer.setSingleShot(True)
        self._clear_timer.timeout.connect(self._clear_conversation)
        self._done_timer = QTimer(self)
        self._done_timer.setSingleShot(True)
        self._done_timer.timeout.connect(self._done)
        self.set_mic(False)
        self.set_state("Processing", "Starting up…")

    # ---------------------------------------------------------------- builders
    def _build_bar(self) -> QWidget:
        self.bar = Glass()
        h = QHBoxLayout(self.bar)
        h.setContentsMargins(16, 7, 16, 8)
        h.setSpacing(8)
        self.mic_dot = text("", "micdot")
        self.mic_dot.setFixedSize(6, 6)
        self.mic_dot.setToolTip("The microphone is on.")
        self.mic_dot.setAccessibleName("The microphone is on.")
        self.says = text("", "says", wrap=True)
        self.says.setTextFormat(Qt.PlainText)
        self.says.setAlignment(Qt.AlignCenter)
        h.addWidget(self.mic_dot)
        h.addWidget(self.says)
        return self.bar

    def _build_controls(self) -> QWidget:
        box = Glass()
        box.setFixedWidth(self.TEXT_W + 32)
        box.setFixedHeight(36)
        h = QHBoxLayout(box)
        h.setContentsMargins(16, 2, 4, 2)
        h.setSpacing(2)
        self.input = QLineEdit()
        self.input.setObjectName("ask")
        self.input.setPlaceholderText("Type a request")
        self.input.setAccessibleName("Type a request")
        self.input.returnPressed.connect(self._submit)
        self.input.textEdited.connect(lambda _t: self.activity.emit())
        self.input.textChanged.connect(self._typing)
        self.send = icon_button("send", "Send", self._submit)
        self.send.setObjectName("send")
        set_icon(self.send, "send", CANVAS)
        self.send.hide()
        h.addWidget(self.input, 1)
        h.addWidget(self.send)
        return box

    def _typing(self, value: str) -> None:
        self.send.setVisible(bool(value.strip()))

    @staticmethod
    def _fix_height(lbl: QLabel) -> None:
        """Pin a wrapped label's height to what its text needs at its fixed width."""
        lbl.ensurePolished()
        lbl.setMinimumHeight(0)  # or it would never need less than last time
        lbl.setFixedHeight(max(lbl.heightForWidth(lbl.width()), lbl.fontMetrics().height()))

    # ------------------------------------------------------------- behaviour
    def set_expanded(self, on: bool) -> None:
        """Show or hide the text box under the text bar."""
        self.expanded = on
        self.controls.setVisible(on)
        self._refit()

    def _refit(self) -> None:
        self.bar.layout().invalidate()
        self.bar.setFixedSize(self.bar.layout().sizeHint())
        self.layout().invalidate()
        height = max(self.layout().sizeHint().height(), self.aura.height())  # never cut the aura off
        if height != self.height():
            self.setFixedHeight(height)
            self.place()
        self.layout().activate()  # now, or it would be drawn once in the old places

    def _submit(self) -> None:
        t = self.input.text().strip()
        if t:
            self.input.clear()
            self.text_submitted.emit(t)

    def set_state(self, state: str, detail: str = "") -> None:
        if detail:
            self._detail = detail
        if state == "Speaking" and detail and not self._shown_first:
            self._reply = detail  # said without being shown first, like the greeting
        elif self._state == "Speaking" and state != "Speaking":
            self._shown_first = False
        before, self._state = self._state, state
        if state not in IDLE:
            self._done_timer.stop()
            self._cleared = False
        elif before not in IDLE:
            self._clear_soon(AFTER_SPEECH if before == "Speaking" else 0.0)
        self.mascot.set_state(state)
        self.mascot.setAccessibleName(STATE_LABELS.get(state, state))
        self.aura.set_on(state == "Speaking")
        self.mascot.setToolTip("Click to unmute" if state == "Paused" else
                               "Click to mute: Emerus stops listening and talking. Right-click for options.")
        self._render_text()

    def _render_text(self) -> None:
        """What Emerus says, else what it heard, else a hint. Only what Emerus says is bright."""
        said = self._detail if self._state == "Error" else self._reply
        hint = HINTS.get(self._state, self._detail)
        if self._state == "Ready" and self._voice_ok:
            hint = "Right-click the shark and pick Listen now to talk."
        value = said or self._heard or ("" if self._cleared else hint)
        self.says.setText(value)
        set_property(self.says, "quiet", not said)
        self.says.ensurePolished()
        self.says.setFixedWidth(self._text_width(value))
        self._fix_height(self.says)
        self._render_bar()

    def _render_bar(self) -> None:
        """Without any text the bar is just the microphone's dot, or nothing."""
        has_text = bool(self.says.text())
        self.bar.layout().setContentsMargins(*((16, 7, 16, 8) if has_text else (6, 6, 6, 6)))
        self.says.setVisible(has_text)
        self.mic_dot.setVisible(self._mic)
        self.bar.setVisible(self._mic or has_text)
        self._refit()

    def _text_width(self, value: str) -> int:
        """As narrow as it goes without another line, so no line is left with one word."""
        def size(width):
            return self.says.fontMetrics().boundingRect(QRect(0, 0, width, 10_000), Qt.TextWordWrap | Qt.AlignHCenter, value)

        full = size(self.TEXT_W)
        low, high = 0, min(self.TEXT_W, full.width() + 4)
        if full.height() > self.says.fontMetrics().height() * 1.5:
            while high - low > 4:
                mid = (low + high) // 2
                fits = size(mid)
                if fits.height() == full.height() and fits.width() <= mid:
                    high = mid
                else:
                    low = mid
        return min(self.TEXT_W, high + 4)

    def set_mic(self, on: bool) -> None:
        self._mic = on
        self._render_bar()

    def set_paused(self, paused: bool) -> None:
        if paused:
            self._heard = self._reply = ""  # so the bar says it's muted
            self._shown_first = False
            self._render_text()

    def show_heard(self, text: str) -> None:
        self._heard, self._reply = text, ""  # a new request: drop the previous reply
        self._conversation_changed()

    def show_reply(self, text: str) -> None:
        self._reply = text
        self._shown_first = True
        self._conversation_changed()

    def _conversation_changed(self) -> None:
        self._shown_at = time.monotonic()
        self._cleared = False
        self._render_text()
        self.activity.emit()
        self._clear_timer.start(45_000)
        if self._state in IDLE:
            self._clear_soon()

    def _clear_soon(self, at_least: float = 0.0) -> None:
        """Take the text away in `at_least` seconds, or when there has been time to read it."""
        text = self._reply or self._heard
        if text:
            read = min(READ_BASE + READ_PER_CHAR * len(text), READ_MAX)
            left = max(at_least, self._shown_at + read - time.monotonic())
            self._done_timer.start(round(left * 1000))

    def _done(self) -> None:
        if self.waiting():
            self._done_timer.start(500)  # a question stays until it's answered or dropped
        elif self.isVisible():  # what came while it was hidden waits for you to open it
            self._cleared = True
            self._clear_conversation()

    def _clear_conversation(self) -> None:
        # Text on screen is temporary too; it is never saved.
        self._heard = self._reply = ""
        self._render_text()

    def set_component(self, name: str, ok: bool, message: str) -> None:
        self._component[name] = (ok, message)
        if name == "Speech recognition":
            self._voice_ok = ok
            self._render_text()

    def setup_notes(self) -> str:
        """What isn't installed or didn't start, a line each."""
        return "\n".join(f"{name}: {message}" for name, (ok, message) in self._component.items() if not ok)

    # ------------------------------------------------------------- placement
    def place(self) -> None:
        """Top middle of the screen, or just under whatever is already there. Once dragged, it stays put."""
        if self._user_moved:
            screen = (self.screen() or QGuiApplication.primaryScreen()).availableGeometry()
            self.move(self.x(), max(screen.top() - self.GLOW, min(self.y(), screen.bottom() - self.height())))
            return
        screen = QGuiApplication.primaryScreen().availableGeometry()
        at = QRect(screen.center().x() - self.width() // 2, screen.top() + self.TOP - self.GLOW,
                   self.width(), self.height())
        other = self.avoid()
        if other is not None and other.intersects(at):
            at.moveTop(other.bottom() + self.TOP - self.GLOW)
        self.move(at.topLeft())

    def appear(self, focus: bool = True) -> None:
        """Show the popup. With focus=False it appears without taking over the keyboard, and without the text box."""
        if not self.isVisible():
            self._cleared = False
            self._shown_at = time.monotonic()
            self._render_text()
            if self._state in IDLE:
                self._clear_soon()
        self.set_expanded(focus or bool(self.input.text().strip()))
        self.place()
        self.setAttribute(Qt.WA_ShowWithoutActivating, not focus)
        self.show()
        self.raise_()
        self.activity.emit()
        if focus:
            self.activateWindow()
            self.input.setFocus()

    def picture(self) -> tuple[QPixmap, QRect, QPoint]:
        """How it looks, where it is, and the middle of the shark, also while it's hidden."""
        self.place()
        return self.grab(), self.geometry(), self.pos() + self.aura.geometry().center()

    def changeEvent(self, e):  # noqa: N802
        super().changeEvent(e)
        if e.type() == e.Type.ActivationChange and not self.isActiveWindow():
            if self.expanded and not self.input.text().strip():
                self.set_expanded(False)  # you went to another window

    def keyPressEvent(self, e):  # noqa: N802
        if e.key() == Qt.Key_Escape:
            self.hide_clicked.emit()
        else:
            super().keyPressEvent(e)

    def contextMenuEvent(self, e):  # noqa: N802
        self.menu_requested.emit(e.globalPos())

    # Drag the frameless window anywhere. A click on the shark that isn't a drag mutes or unmutes.
    def mousePressEvent(self, e):  # noqa: N802
        if e.button() == Qt.LeftButton:
            self._press_at = e.globalPosition().toPoint()
            self._drag = self._press_at - self.frameGeometry().topLeft()
            self._pressed_shark = self.childAt(self.mapFromGlobal(self._press_at)) is self.mascot

    def mouseMoveEvent(self, e):  # noqa: N802
        if self._drag is not None and e.buttons() & Qt.LeftButton:
            at = e.globalPosition().toPoint()
            if self._pressed_shark:
                if (at - self._press_at).manhattanLength() < QApplication.startDragDistance():
                    return
                self._pressed_shark = False
            self._user_moved = True
            self.move(at - self._drag)

    def mouseReleaseEvent(self, e):  # noqa: N802
        clicked, self._drag, self._pressed_shark = self._pressed_shark, None, False
        if clicked and e.button() == Qt.LeftButton:
            self.mute_clicked.emit()

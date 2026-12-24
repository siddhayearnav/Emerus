"""The reusable pieces from the Emerus UI kit in Figma: switch, mascot, status, rows, cards and buttons."""

from __future__ import annotations

import html
from typing import Callable

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, QVariantAnimation
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractButton,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from emerus.ui.art import has_second_frame, mascot
from emerus.ui.icons import line_pixmap, set_icon
from emerus.ui.theme import (
    BORDER, CONTROL, DISABLED, FOCUS, HOVER, PRESSED, SECONDARY, STATE_COLORS, STATE_LABELS, STRONG_BORDER, SURFACE, TEXT,
)


# ---------------------------------------------------------------- text
def text(value: str = "", kind: str = "body", wrap: bool = False) -> QLabel:
    """A label in one of the type styles: h1, h2, label, body, muted, caption, status, error, chip."""
    lbl = QLabel()
    lbl.setTextFormat(Qt.PlainText)  # a song title with HTML in it must not load a picture from somewhere
    lbl.setText(value)
    lbl.setObjectName(kind)
    lbl.setWordWrap(wrap)
    return lbl


def set_tip(w: QWidget, value: str) -> None:
    """A tooltip that shows these words as they are. Qt would read "<img ...>" in a song title as HTML and load the
    picture, even from another computer."""
    w.setToolTip(f"<qt>{html.escape(value)}</qt>" if "<" in value or "&" in value else value)


class ElidedLabel(QLabel):
    """One line of text that ends in … when it doesn't fit. text() is always the whole text."""

    def __init__(self, value: str = "", kind: str = "body"):
        super().__init__(value)
        self.setObjectName(kind)
        self.setTextFormat(Qt.PlainText)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)

    def minimumSizeHint(self):  # noqa: N802
        return QSize(0, super().minimumSizeHint().height())

    def paintEvent(self, _e):  # noqa: N802
        p = QPainter(self)
        line = self.fontMetrics().elidedText(" ".join(self.text().split()), Qt.ElideRight, self.width())
        p.setPen(self.palette().color(self.foregroundRole()))
        p.drawText(self.rect(), int(self.alignment() | Qt.AlignVCenter), line)


# ---------------------------------------------------------------- live state
class Mascot(QWidget):
    """The Emerus mascot, live: its face shows what Emerus is doing.

    A state with a second drawing swaps between the two, so the jaw moves while
    it speaks and the eyes look around while it works. The timer runs only
    while that is on screen.
    """

    FRAME_MS = {"Speaking": 150}  # time per drawing; other states use SLOW_MS
    SLOW_MS = 450

    def __init__(self, size: int = 64):
        super().__init__()
        self.setFixedSize(size, size)
        self._state = "Listening"
        self._frame = 0
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)

    def set_state(self, state: str) -> None:
        if state == self._state:
            return
        self._state, self._frame = state, 0
        self._sync_timer()
        self.update()

    def _sync_timer(self) -> None:
        if self.isVisible() and has_second_frame(self._state):
            self._timer.start(self.FRAME_MS.get(self._state, self.SLOW_MS))
        else:
            self._timer.stop()

    def showEvent(self, e):  # noqa: N802
        super().showEvent(e)
        self._sync_timer()

    def hideEvent(self, e):  # noqa: N802
        super().hideEvent(e)
        self._timer.stop()

    def _tick(self) -> None:
        self._frame = 1 - self._frame
        self.update()

    def paintEvent(self, _e):  # noqa: N802
        p = QPainter(self)
        scale = self.devicePixelRatioF()
        img = mascot(self._state, int(self.width() * scale), self._frame)
        if img is None:
            return
        img.setDevicePixelRatio(scale)
        # Start on a whole screen pixel, or display scales like 125% would blur the edges.
        at = p.deviceTransform()
        x = at.dx() + (self.width() * scale - img.width()) / 2
        y = at.dy() + (self.height() * scale - img.height()) / 2
        p.drawImage(QPointF((round(x) - at.dx()) / scale, (round(y) - at.dy()) / scale), img)


class StatusIndicator(QWidget):
    """A dot in the state color and the state's name."""

    def __init__(self):
        super().__init__()
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 4, 0, 4)
        h.setSpacing(8)
        self.dot = QLabel()
        self.dot.setFixedSize(8, 8)
        self.label = text("", "status")
        h.addWidget(self.dot)
        h.addWidget(self.label)
        h.addStretch(1)
        self.set_state("Processing")

    def set_state(self, state: str) -> None:
        self.dot.setStyleSheet(f"background: {STATE_COLORS.get(state, TEXT)}; border-radius: 4px;")
        self.label.setText(STATE_LABELS.get(state, state))

    def text(self) -> str:
        return self.label.text()


# ---------------------------------------------------------------- controls
class Toggle(QAbstractButton):
    """On/off switch: white when on. The knob slides over."""

    def __init__(self, checked: bool = False, parent=None):
        super().__init__(parent)
        self._pos = 1.0 if checked else 0.0
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(120)
        self._anim.valueChanged.connect(self._moved)
        self.setCheckable(True)
        self.setChecked(checked)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.TabFocus)
        self.setAttribute(Qt.WA_Hover)
        self.setFixedSize(40, 24)

    def sizeHint(self):  # noqa: N802
        return QSize(40, 24)

    def _moved(self, v) -> None:
        self._pos = float(v)
        self.update()

    def checkStateSet(self):  # noqa: N802  (called whenever it's switched, also from code)
        end = 1.0 if self.isChecked() else 0.0
        self._anim.stop()
        if self.isVisible():
            self._anim.setStartValue(self._pos)
            self._anim.setEndValue(end)
            self._anim.start()
        else:
            self._pos = end
        self.update()

    def nextCheckState(self):  # noqa: N802
        super().nextCheckState()
        self.checkStateSet()

    def paintEvent(self, _e):  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        on = self.isChecked()
        if not self.isEnabled():
            track, line, knob = SURFACE, BORDER, DISABLED if on else STRONG_BORDER
        else:
            track = TEXT if on else (PRESSED if self.isDown() else HOVER if self.underMouse() else CONTROL)
            line, knob = STRONG_BORDER, "#000000" if on else SECONDARY
        if self.hasFocus():
            line = FOCUS
        p.setPen(QPen(QColor(line), 1))
        p.setBrush(QColor(track))
        p.drawRoundedRect(QRectF(0.5, 0.5, 39, 23), 11.5, 11.5)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(knob))
        p.drawEllipse(QRectF(5 + 16 * self._pos, 5, 14, 14))


def set_switch(tg: Toggle, on: bool) -> None:
    """Show a value without reporting it as a click."""
    if tg.isChecked() != on:
        tg.blockSignals(True)
        tg.setChecked(on)
        tg.blockSignals(False)


def button(label: str, slot: Callable | None = None, primary: bool = False, width: int = 0) -> QPushButton:
    b = QPushButton(label)
    if primary:
        b.setObjectName("primary")
    if width:
        b.setMinimumWidth(width)
    b.setFocusPolicy(Qt.TabFocus)  # the white focus outline is for the keyboard, not for clicks
    b.setCursor(Qt.PointingHandCursor)
    if slot is not None:
        b.clicked.connect(lambda _c=False: slot())
    return b


def icon_button(icon: str, tip: str, slot: Callable | None = None, boxed: bool = False, size: int = 32) -> QPushButton:
    b = button("", slot)
    b.setObjectName("iconbox" if boxed else "icon")
    side = size - 2  # inside the border. Set here because the shared style sets a button height too.
    b.setStyleSheet(f"QPushButton {{ min-width: {side}px; max-width: {side}px; min-height: {side}px; max-height: {side}px; }}")
    set_tip(b, tip)
    b.setAccessibleName(tip)
    set_icon(b, icon)
    return b


def set_property(w: QWidget, name: str, value) -> None:
    """Change a property the stylesheet looks at."""
    if w.property(name) != value:
        w.setProperty(name, value)
        w.style().unpolish(w)
        w.style().polish(w)


class NavButton(QAbstractButton):
    """A sidebar item: icon and name, with a marker on the selected one."""

    def __init__(self, icon: str, label: str):
        super().__init__()
        self.icon_name = icon
        self.setText(label)
        self.setAccessibleName(label)
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.TabFocus)
        self.setAttribute(Qt.WA_Hover)
        self.setFixedHeight(40)

    def sizeHint(self):  # noqa: N802
        return QSize(188, 40)

    def paintEvent(self, _e):  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        sel = self.isChecked()
        fill = PRESSED if self.isDown() else HOVER if self.underMouse() else CONTROL if sel else None
        line = FOCUS if self.hasFocus() else BORDER if sel or fill else None
        if fill or line:
            p.setPen(QPen(QColor(line), 1) if line else Qt.NoPen)
            p.setBrush(QColor(fill) if fill else Qt.NoBrush)
            p.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 8, 8)
        if sel:
            p.fillRect(1, 12, 2, 16, QColor(TEXT))
        p.drawPixmap(12, 12, line_pixmap(self.icon_name, TEXT, 16, self.devicePixelRatioF()))
        f = self.font()
        f.setPixelSize(14)
        f.setWeight(f.Weight.DemiBold if sel else f.Weight.Normal)
        p.setFont(f)
        p.setPen(QColor(TEXT))
        p.drawText(self.rect().adjusted(36, 0, -8, 0), Qt.AlignVCenter | Qt.AlignLeft, self.text())


# ---------------------------------------------------------------- containers
def divider(vertical: bool = False) -> QFrame:
    f = QFrame()
    f.setObjectName("vdivider" if vertical else "divider")
    return f


def card(title: str = "", subtitle: str = "", right: QWidget | None = None, spacing: int = 16) -> tuple[QFrame, QVBoxLayout]:
    f = QFrame()
    f.setObjectName("card")
    v = QVBoxLayout(f)
    v.setContentsMargins(16, 16, 16, 16)
    v.setSpacing(spacing)
    if title:
        row = QHBoxLayout()
        t = text(title, "h2")
        t.setMinimumHeight(24)
        row.addWidget(t, 1)
        if right is not None:
            row.addWidget(right)
        v.addLayout(row)
    if subtitle:
        v.addWidget(text(subtitle, "caption", wrap=True))
    return f, v


def icon_label(icon: str, size: int = 16) -> QLabel:
    pic = QLabel()
    pic.setPixmap(line_pixmap(icon, TEXT, size, 3.0))
    pic.setScaledContents(True)
    pic.setFixedSize(size, size)
    return pic


def icon_tile(icon: str, size: int = 32) -> QFrame:
    f = QFrame()
    f.setObjectName("tile")
    f.setFixedSize(size, size)
    h = QHBoxLayout(f)
    h.setContentsMargins(0, 0, 0, 0)
    h.addWidget(icon_label(icon), 0, Qt.AlignCenter)
    return f


def labels(title: str, caption: str = "") -> tuple[QVBoxLayout, QLabel, QLabel]:
    """A row's name with a line of explanation under it."""
    col = QVBoxLayout()
    col.setSpacing(4)
    t, c = text(title, "label", wrap=True), text(caption, "caption", wrap=True)
    col.addStretch(1)
    col.addWidget(t)
    col.addWidget(c)
    col.addStretch(1)
    if not caption:
        c.hide()  # showing it here would open it as a window of its own for a moment
    return col, t, c


def setting_row(v: QVBoxLayout, title: str, caption: str, *controls: QWidget, width: int = 0) -> QLabel:
    """Name on the left, controls on the right, with a line above every row but the first. Returns the caption."""
    if v.property("rows"):
        v.addWidget(divider())
    v.setProperty("rows", True)
    row = QHBoxLayout()
    row.setSpacing(16)
    col, _t, c = labels(title, caption)
    row.addLayout(col, 1)
    for w in controls:
        if width:
            w.setFixedWidth(width)
        row.addWidget(w, 0, Qt.AlignVCenter)
    v.addLayout(row)
    return c


class ListRow(QPushButton):
    """A list item: title, detail and an arrow. Clicking it opens the item."""

    def __init__(self, title: str, detail: str, slot: Callable[[], None], note: str = ""):
        super().__init__()
        self.setObjectName("row")  # 56 px high, set in the stylesheet
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.TabFocus)
        set_tip(self, title)
        self.setAccessibleName(f"{title}. {detail}" + (f". {note}" if note else ""))
        self.clicked.connect(lambda _c=False: slot())
        h = QHBoxLayout(self)
        h.setContentsMargins(13, 10, 13, 10)
        h.setSpacing(8)
        col = QVBoxLayout()
        col.setSpacing(0)
        self.title, self.detail = ElidedLabel(title, "label"), ElidedLabel(detail, "caption")
        col.addWidget(self.title)
        col.addWidget(self.detail)
        h.addLayout(col, 1)
        if note:
            h.addWidget(text(note, "caption"))
        h.addWidget(icon_label("chevron"))
        for w in self.findChildren(QLabel):
            w.setAttribute(Qt.WA_TransparentForMouseEvents)


def item_row(title: str, detail: str, on_delete: Callable[[], None] | None = None, *extra: QWidget) -> QFrame:
    """A list item with its own buttons, and an X to remove it."""
    f = QFrame()
    f.setObjectName("row")
    h = QHBoxLayout(f)
    h.setContentsMargins(12, 9, 11, 9)
    h.setSpacing(8)
    col = QVBoxLayout()
    col.setSpacing(0)
    for value, kind in ((title, "label"), (detail, "caption")):
        lbl = ElidedLabel(value, kind)
        set_tip(lbl, value)
        col.addWidget(lbl)
    h.addLayout(col, 1)
    for w in extra:
        h.addWidget(w)
    if on_delete is not None:
        h.addWidget(icon_button("close", f"Remove {title}", on_delete))
    f.setMinimumHeight(56)
    return f


class Summary(QPushButton):
    """A number for today, on Home. Clicking it opens its page."""

    def __init__(self, slot: Callable[[], None]):
        super().__init__()
        self.setObjectName("row")
        self.setProperty("summary", True)  # 80 px high, set in the stylesheet
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.TabFocus)
        self.clicked.connect(lambda _c=False: slot())
        v = QVBoxLayout(self)
        v.setContentsMargins(13, 12, 13, 12)
        v.setSpacing(4)
        self.title, self.detail = ElidedLabel("", "h2"), ElidedLabel("", "caption")
        v.addStretch(1)
        v.addWidget(self.title)
        v.addWidget(self.detail)
        v.addStretch(1)
        for w in (self.title, self.detail):
            w.setAttribute(Qt.WA_TransparentForMouseEvents)

    def set(self, title: str, detail: str) -> None:
        self.title.setText(title)
        self.detail.setText(detail)
        self.setAccessibleName(f"{title}. {detail}")


class FeatureCard(QFrame):
    """A feature: icon, name, one line about it and its switch. Its options open with the arrow."""

    def __init__(self, icon: str, title: str, caption: str, switch: Toggle):
        super().__init__()
        self.setObjectName("card")
        self.v = QVBoxLayout(self)
        self.v.setContentsMargins(16, 12, 16, 12)
        self.v.setSpacing(16)
        row = QHBoxLayout()
        row.setSpacing(16)
        row.addWidget(icon_tile(icon))
        col, _t, _c = labels(title, caption)
        row.addLayout(col, 1)
        self.arrow = icon_button("expand", f"Show options for {title}", lambda: self.set_open(self.options.isHidden()))
        self.arrow.hide()
        self._name = title
        row.addWidget(self.arrow)
        self.switch = switch
        row.addWidget(switch)
        self.v.addLayout(row)
        self.options = QWidget()
        self.options.hide()
        self.v.addWidget(self.options)

    def body(self, hint: str = "") -> QVBoxLayout:
        """The layout for this feature's options."""
        self.arrow.show()
        v = QVBoxLayout(self.options)
        v.setContentsMargins(0, 0, 0, 4)
        v.setSpacing(12)
        v.addWidget(divider())
        if hint:
            v.addWidget(text(hint, "caption", wrap=True))
        return v

    def set_open(self, on: bool) -> None:
        self.options.setVisible(on)
        set_icon(self.arrow, "collapse" if on else "expand")
        tip = f"{'Hide' if on else 'Show'} options for {self._name}"
        self.arrow.setToolTip(tip)
        self.arrow.setAccessibleName(tip)


def add_row(v: QVBoxLayout, *widgets, stretch: int = -1) -> QHBoxLayout:
    """Widgets side by side. The one at `stretch` takes the spare room; without one, they stay left."""
    row = QHBoxLayout()
    row.setSpacing(8)
    for i, w in enumerate(widgets):
        row.addWidget(w, 1 if i == stretch else 0)
    if stretch < 0:
        row.addStretch(1)
    v.addLayout(row)
    return row


def clear_layout(lay) -> None:
    while lay.count():
        item = lay.takeAt(0)
        w = item.widget()
        if w is not None:
            w.hide()
            w.setParent(None)
            w.deleteLater()
        elif item.layout():
            clear_layout(item.layout())

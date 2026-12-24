"""Lock-in quick-access bar: a movable vertical strip of your chosen websites.

It is shown only while lock-in mode is on. Clicking a site opens it in your
default browser (Emerus itself doesn't connect to it). Sites on your blocked
list can't be opened from here.
"""

from __future__ import annotations

from datetime import datetime
from typing import Callable
from urllib.parse import urlparse

from PySide6.QtCore import QPoint, QRectF, QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QFont, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractButton,
    QFrame,
    QVBoxLayout,
    QWidget,
)

from emerus.focus.siteblock import is_blocked, normalize_site
from emerus.ui.theme import (
    BORDER, CANVAS, CONTROL, HOVER, PRESSED, STRONG_BORDER, TEXT, apply_css, controls_css, load_fonts,
)
from emerus.ui.widgets import clear_layout, divider, icon_button, set_tip, text

def valid_quick_url(url: str) -> str | None:
    """Return a cleaned https/http URL, or None."""
    u = (url or "").strip()
    if not u:
        return None
    if "://" not in u:
        u = "https://" + u
    p = urlparse(u)
    if p.scheme not in ("http", "https") or not normalize_site(p.hostname or ""):
        return None
    return u


class SiteButton(QAbstractButton):
    """The site's first letter on a gray tile, with its name under it."""

    def __init__(self, name: str):
        super().__init__()
        self.name = name
        self.setCursor(Qt.PointingHandCursor)
        set_tip(self, name)
        self.setFixedSize(64, 64)
        self._hover = False

    def sizeHint(self):  # noqa: N802
        return QSize(64, 64)

    def enterEvent(self, _e):  # noqa: N802
        self._hover = True
        self.update()

    def leaveEvent(self, _e):  # noqa: N802
        self._hover = False
        self.update()

    def paintEvent(self, _e):  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(12.5, 2.5, 39, 39)
        p.setPen(QPen(QColor(STRONG_BORDER), 1))
        p.setBrush(QColor(PRESSED if self.isDown() else HOVER if self._hover else CONTROL))
        p.drawRoundedRect(r, 8, 8)
        f = QFont(load_fonts())
        f.setPixelSize(16)
        f.setWeight(QFont.DemiBold)
        p.setFont(f)
        p.setPen(QColor(TEXT))
        p.drawText(r, Qt.AlignCenter, (self.name[:1] or "?").upper())
        f.setPixelSize(12)
        f.setWeight(QFont.Normal)
        p.setFont(f)
        p.setPen(QColor(TEXT))
        label = p.fontMetrics().elidedText(self.name, Qt.ElideRight, 62)
        p.drawText(QRectF(0, 45, 64, 16), Qt.AlignCenter, label)


class FocusBar(QWidget):
    def __init__(self, settings, on_unlock: Callable[[], None], on_add: Callable[[], None],
                 clock: Callable[[], datetime]):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
                         | Qt.WindowDoesNotAcceptFocus)
        self.s = settings
        self.clock = clock
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setWindowTitle("Emerus lock-in")
        apply_css(self, controls_css(load_fonts()) + f"""
            QFrame#bar {{ background: {CANVAS}; border: 1px solid {BORDER}; border-radius: 12px; }}
        """)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.frame = QFrame()
        self.frame.setObjectName("bar")
        self.frame.setFixedWidth(84)
        outer.addWidget(self.frame)

        self.v = QVBoxLayout(self.frame)
        self.v.setContentsMargins(8, 12, 8, 12)
        self.v.setSpacing(8)
        self.frame.setToolTip("Drag to move")
        self.timer_lbl = text("No limit", "label")
        for w in (text("Locked in", "caption"), self.timer_lbl):
            w.setAlignment(Qt.AlignCenter)
            self.v.addWidget(w)
        self.v.addWidget(divider())

        self.sites_box = QVBoxLayout()
        self.sites_box.setSpacing(4)
        self.v.addLayout(self.sites_box)

        self.v.addWidget(divider())
        for icon, tip, slot in (("plus", "Add a quick-access site (opens the Emerus window)", on_add),
                                ("unlock", "Unlock: end lock-in mode", on_unlock)):
            b = icon_button(icon, tip, slot, boxed=True, size=40)
            b.setFocusPolicy(Qt.NoFocus)
            self.v.addWidget(b, 0, Qt.AlignHCenter)

        self.note = text("", "error", wrap=True)
        self.note.setAlignment(Qt.AlignCenter)
        self.note.hide()
        self.v.addWidget(self.note)

        self._drag = None
        self._moved = False
        self._tick = QTimer(self)
        self._tick.timeout.connect(self._update_timer)
        self._tick.start(1000)

    # ------------------------------------------------------------- content
    def rebuild(self) -> None:
        clear_layout(self.sites_box)
        sites = list(self.s.get("lockin_quick_sites") or [])
        for site in sites[:10]:
            b = SiteButton(str(site.get("name", "")))
            b.clicked.connect(lambda _c=False, u=site.get("url", ""): self.open_site(u))
            self.sites_box.addWidget(b, 0, Qt.AlignHCenter)
        if not sites:
            empty = text("Add sites\nwith +", "caption")
            empty.setAlignment(Qt.AlignCenter)
            self.sites_box.addWidget(empty)
        self._update_timer()
        self.adjustSize()

    def open_site(self, url: str) -> None:
        u = valid_quick_url(url)
        if not u:
            return self._flash("Not a web address")
        host = urlparse(u).hostname or ""
        if is_blocked(host, list(self.s.get("lockin_blocked_sites") or [])):
            return self._flash("That site is blocked")
        QDesktopServices.openUrl(QUrl(u))

    def _flash(self, message: str) -> None:
        self.note.setText(message)
        self.note.show()
        self.adjustSize()
        QTimer.singleShot(2500, lambda: (self.note.hide(), self.adjustSize()))

    def _update_timer(self) -> None:
        until = str(self.s.get("lockin_until") or "")
        if until in ("", "on"):
            self.timer_lbl.setText("No limit")
            return
        try:
            left = int((datetime.fromisoformat(until) - self.clock()).total_seconds())
        except ValueError:
            self.timer_lbl.setText("No limit")
            return
        left = max(0, left)
        h, m = divmod(left // 60, 60)
        self.timer_lbl.setText(f"{h}:{m:02d}" if h else f"{m}:{left % 60:02d}")

    # ------------------------------------------------------------- show/move
    def show_bar(self) -> None:
        self.rebuild()
        pos = self.s.get("lockin_bar_pos")
        if pos and len(pos) == 2:
            self.move(QPoint(int(pos[0]), int(pos[1])))
        else:
            g = QGuiApplication.primaryScreen().availableGeometry()
            self.move(QPoint(g.left() + 16, g.center().y() - self.sizeHint().height() // 2))
        self.show()

    def mousePressEvent(self, e):  # noqa: N802
        if e.button() == Qt.LeftButton:
            self._drag = e.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, e):  # noqa: N802
        if self._drag is not None:
            self.move(e.globalPosition().toPoint() - self._drag)
            self._moved = True

    def mouseReleaseEvent(self, _e):  # noqa: N802
        if self._drag is not None and self._moved:
            self.s.set("lockin_bar_pos", [self.x(), self.y()])
        self._drag = None
        self._moved = False

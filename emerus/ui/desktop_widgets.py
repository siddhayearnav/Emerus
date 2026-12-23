"""Optional desktop widgets: small black cards that sit on your desktop.

- Today: one timeline of today's reminders and the deadlines in the next 7 days
  (needs the daily brief feature; deadlines need the deadline tracker).
- Reminders: what's coming up next.
- Deadlines: what's due soon, led by the time left (needs the deadline tracker).

Each one is off until you switch it on in Emerus > Features. They sit below
other windows, can be dragged anywhere, and remember their position. They only
show data Emerus already stores; they add nothing new to the database except
their on/off switch and position.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Callable

from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from emerus.assistant.timeparse import describe
from emerus.storage.db import Database, now_local
from emerus.storage.settings import Settings
from emerus.ui.theme import BORDER, CANVAS, SECONDARY, apply_css, TEXT, controls_css, load_fonts
from emerus.ui.widgets import clear_layout, divider, icon_button, set_property, text

WIDGETS = {
    # key: (title, setting, feature it needs or None)
    "reminders": ("Reminders", "widget_reminders", None),
    "deadlines": ("Deadlines", "widget_deadlines", "feature_deadlines"),
    "today": ("Today", "widget_today", "feature_daily_brief"),
}


def _style(font: str) -> str:
    return controls_css(font) + f"""
    QFrame#w {{ background: {CANVAS}; border: 1px solid {BORDER}; border-radius: 18px; }}
    QLabel#date {{ font-size: 30px; font-weight: 600; }}
    QLabel#when {{ font-size: 14px; color: {SECONDARY}; }}
    QLabel#left {{ font-size: 20px; font-weight: 600; color: {SECONDARY}; }}
    QLabel#when[next="true"], QLabel#left[next="true"] {{ color: {TEXT}; font-weight: 600; }}
    """


def clock(at: datetime) -> str:
    return at.strftime("%I:%M %p").lstrip("0")


def when(at: datetime, now: datetime) -> str:
    """A short time for the left column: 'in 20 min', '6:30 PM', 'Tomorrow', 'Tue' or 'Jan 4'."""
    minutes = (at - now).total_seconds() / 60
    if minutes < 1:
        return "Now"
    if minutes < 60:
        return f"in {round(minutes)} min" if round(minutes) < 60 else "in 1 hour"
    days = (at.date() - now.date()).days
    if days == 0:
        return clock(at)
    if days == 1:
        return "Tomorrow"
    return at.strftime("%a") if days < 7 else f"{at.strftime('%b')} {at.day}"


def left(at: datetime, now: datetime) -> str:
    hours = (at - now).total_seconds() / 3600
    return f"{max(1, round(hours))}h" if hours < 24 else f"{round(hours / 24)}d"


class DesktopWidget(QWidget):
    WIDTH = 280
    TODAY_ROWS, LATER_ROWS = 5, 3

    def __init__(self, key: str, settings: Settings, db: Database, on_close: Callable[[str], None]):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnBottomHint)
        self.key = key
        self.s = settings
        self.db = db
        self.on_close = on_close
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setWindowTitle(f"Emerus {WIDGETS[key][0]}")
        apply_css(self, _style(load_fonts()))

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.frame = QFrame()
        self.frame.setObjectName("w")
        self.frame.setFixedWidth(self.WIDTH)
        outer.addWidget(self.frame)
        v = QVBoxLayout(self.frame)
        v.setContentsMargins(16, 8, 16, 14)
        v.setSpacing(4)
        top = QHBoxLayout()
        self.title = text(WIDGETS[key][0], "captionstrong")
        top.addWidget(self.title, 1)
        close = icon_button("close", "Hide this widget (turn it back on in Emerus > Features)",
                            lambda: self.on_close(self.key))
        close.setFocusPolicy(Qt.NoFocus)
        keep = close.sizePolicy()
        keep.setRetainSizeWhenHidden(True)  # so nothing jumps when it appears
        close.setSizePolicy(keep)
        close.hide()
        self.close_button = close
        top.addWidget(close)
        top.setContentsMargins(0, 0, -8, 0)
        v.addLayout(top)
        self.body = QVBoxLayout()
        self.body.setSpacing(8)
        v.addLayout(self.body)
        self._drag = None

    # The X shows only while the mouse is over the widget.
    def enterEvent(self, e):  # noqa: N802
        self.close_button.show()
        super().enterEvent(e)

    def leaveEvent(self, e):  # noqa: N802
        self.close_button.hide()
        super().leaveEvent(e)

    # ------------------------------------------------------------ content
    def _line(self, value: str, kind: str, width: int) -> QLabel:
        lbl = text(value, kind, wrap=True)
        lbl.setTextFormat(Qt.PlainText)
        lbl.setFixedWidth(width)
        return lbl

    def _row(self, lead: str, title: str, sub: str = "", first: bool = False, big: bool = False) -> None:
        """The time on the left, what it's for on the right. The next thing up is white."""
        h = QHBoxLayout()
        h.setContentsMargins(0, 4, 0, 4)
        h.setSpacing(10)
        lead_width = 48 if big else 70
        t = text(lead, "left" if big else "when")
        t.setFixedWidth(lead_width)
        set_property(t, "next", first)
        h.addWidget(t, 0, Qt.AlignVCenter if big else Qt.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(0)
        width = self.WIDTH - 34 - lead_width - 10
        col.addWidget(self._line(title, "body", width))
        if sub:
            col.addWidget(self._line(sub, "caption", width))
        h.addLayout(col, 1)
        self.body.addLayout(h)

    def _agenda(self, now: datetime) -> None:
        """Reminders and deadlines on one timeline: today, then the next 7 days."""
        self.title.setText(now.strftime("%A"))
        self.body.addWidget(text(f"{now.day} {now.strftime('%b')}", "date"))
        week = now + timedelta(days=7)
        items = [(r.due_at, r.text, False) for r in self.db.pending_reminders() if r.due_at < week]
        if self.s.get("feature_deadlines"):
            items += [(d.due_at, d.title, True) for d in self.db.pending_deadlines() if d.due_at < week]
        items.sort(key=lambda i: i[0])
        today = [i for i in items if i[0].date() <= now.date()]
        later = [i for i in items if i[0].date() > now.date()]
        if not today:
            self._empty("Nothing left today.")
        for group, most in ((today, self.TODAY_ROWS), (later, self.LATER_ROWS)):
            if not group:
                continue
            self.body.addSpacing(4)
            self.body.addWidget(divider())
            for at, name, deadline in group[:most]:
                sub = clock(at) if group is later else (f"{left(at, now)} left" if deadline else "")
                if deadline:
                    sub = f"Deadline, {sub}"
                self._row(when(at, now), name, sub, first=(at, name, deadline) == items[0])
            if len(group) > most:
                self._empty(f"{len(group) - most} more")

    def _empty(self, value: str) -> None:
        self.body.addWidget(text(value, "caption", wrap=True))

    def refresh(self) -> None:
        clear_layout(self.body)
        now = now_local()
        if self.key == "reminders":
            items = self.db.pending_reminders()[:4]
            for i, r in enumerate(items):
                sub = clock(r.due_at) if r.due_at.date() != now.date() else ""
                self._row(when(r.due_at, now), r.text, sub, first=not i)
            if not items:
                self._empty("No upcoming reminders.")
        elif self.key == "deadlines":
            items = self.db.pending_deadlines()[:4]
            for i, d in enumerate(items):
                due = describe(d.due_at, now)
                self._row(left(d.due_at, now), d.title, due[0].upper() + due[1:], first=not i, big=True)
            if not items:
                self._empty("Nothing due. Nice.")
        else:  # today
            self._agenda(now)
        self.frame.adjustSize()
        self.adjustSize()

    # ------------------------------------------------------------ placement
    def place(self, index: int) -> None:
        pos = (self.s.get("widget_positions") or {}).get(self.key)
        screen = QGuiApplication.primaryScreen().availableGeometry()
        if pos and screen.adjusted(-50, -50, 50, 50).contains(QPoint(*pos)):
            self.move(QPoint(*pos))
        else:
            self.move(QPoint(screen.right() - self.WIDTH - 40, screen.top() + 40 + index * 220))

    def mousePressEvent(self, e):  # noqa: N802
        if e.button() == Qt.LeftButton:
            self._drag = e.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, e):  # noqa: N802
        if self._drag is not None and e.buttons() & Qt.LeftButton:
            self.move(e.globalPosition().toPoint() - self._drag)

    def mouseReleaseEvent(self, e):  # noqa: N802
        if self._drag is not None:
            positions = dict(self.s.get("widget_positions") or {})
            positions[self.key] = [self.x(), self.y()]
            self.s.set("widget_positions", positions)
        self._drag = None


class WidgetManager:
    """Shows or hides each desktop widget according to Settings."""

    def __init__(self, settings: Settings, db: Database, on_change: Callable[[], None] = lambda: None):
        self.s = settings
        self.db = db
        self.on_change = on_change
        self.widgets: dict[str, DesktopWidget] = {}
        self.timer = QTimer()
        self.timer.timeout.connect(self.refresh)
        self.timer.start(30_000)

    def allowed(self, key: str) -> bool:
        need = WIDGETS[key][2]
        return need is None or bool(self.s.get(need))

    def _close(self, key: str) -> None:
        self.s.set(WIDGETS[key][1], False)
        self.sync()
        self.on_change()

    def windows(self) -> list:
        return list(self.widgets.values())

    def sync(self) -> None:
        for i, (key, (_t, setting, _need)) in enumerate(WIDGETS.items()):
            want = bool(self.s.get(setting)) and self.allowed(key)
            w = self.widgets.get(key)
            if want:
                if w is None:
                    w = DesktopWidget(key, self.s, self.db, self._close)
                    self.widgets[key] = w
                w.refresh()
                if not w.isVisible():
                    w.place(i)
                    w.show()
            elif w is not None:
                w.hide()

    def refresh(self) -> None:
        for w in self.widgets.values():
            if w.isVisible():
                w.refresh()

    def hide_all(self) -> None:
        for w in self.widgets.values():
            w.hide()

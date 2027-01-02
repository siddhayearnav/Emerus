"""Optional desktop widgets: small piano black cards that sit on your desktop.

- Today: one timeline of today's reminders and the deadlines in the next 7 days
  (needs the daily brief feature; deadlines need the deadline tracker).
- Reminders: what's coming up next.
- Deadlines: what's due soon, led by the time left (needs the deadline tracker).
- Checklist: what's left of today's checklist, in the shark's mouth. Click a task to check it off.

Right-click one to change what's in it (see widget_editor.py).

Each one is off until you switch it on in Emerus > Features. They sit below
other windows, can be dragged anywhere, and remember their position. Near a screen
edge they line up by themselves: stacked on the left and right, side by side at the
top and bottom (see dock.py). They only
show data Emerus already stores; they add nothing new to the database except
their on/off switch, position and screen edge.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Callable

from PySide6.QtCore import QEasingCurve, QPoint, QPropertyAnimation, QRect, Qt, QTimer
from PySide6.QtGui import QFont, QFontMetrics, QGuiApplication, QTextLayout, QTextOption
from PySide6.QtWidgets import QCheckBox, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from emerus.assistant import checklist
from emerus.assistant.timeparse import describe
from emerus.storage.db import Database, now_local
from emerus.storage.settings import Settings
from emerus.ui import dock
from emerus.ui.glass import SOFT, PianoFrame, glass_css
from emerus.ui.glass_icons import set_glass_icon
from emerus.ui.jaws import ART, GUMS, LIP, NOTE, PX, TOP, JawsFrame
from emerus.ui.theme import apply_css, TEXT, controls_css, load_fonts
from emerus.ui.widget_editor import DEADLINE, REMINDER, TASK, WidgetEditor
from emerus.ui.widgets import clear_layout, divider, icon_button, set_property, set_tip, text

WIDGETS = {
    # key: (title, setting, feature it needs or None)
    "reminders": ("Reminders", "widget_reminders", None),
    "deadlines": ("Deadlines", "widget_deadlines", "feature_deadlines"),
    "today": ("Today", "widget_today", "feature_daily_brief"),
    "checklist": ("Checklist", "widget_checklist", None),
}


def _style(font: str) -> str:
    return controls_css(font) + glass_css() + f"""
    QLabel#date {{ font-size: 30px; font-weight: 600; }}
    QLabel#when {{ font-size: 14px; color: {SOFT}; }}
    QLabel#left {{ font-size: 20px; font-weight: 600; color: {SOFT}; }}
    QLabel#when[next="true"], QLabel#left[next="true"] {{ color: {TEXT}; font-weight: 600; }}
    QCheckBox {{ font-size: 15px; font-weight: 600; spacing: 12px; }}
    QCheckBox::indicator {{ width: 15px; height: 15px; border: 1px solid {TEXT}; border-radius: 5px; background: transparent; }}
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


def fit(value: str, width: int, px: int, most: int = 2) -> str:
    """The text broken into lines that fit, ending in … if there's more. Long links break anywhere."""
    font = QFont(load_fonts())
    font.setPixelSize(px)
    value = " ".join(value.split())
    layout = QTextLayout(value, font)
    option = QTextOption()
    option.setWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere)
    layout.setTextOption(option)
    starts = []
    layout.beginLayout()
    while (line := layout.createLine()).isValid():
        line.setLineWidth(width)
        starts.append(line.textStart())
    layout.endLayout()
    starts = starts[:most]
    lines = [value[a:b].rstrip() for a, b in zip(starts, starts[1:])]
    if starts:
        lines.append(QFontMetrics(font).elidedText(value[starts[-1]:], Qt.ElideRight, width))
    return "\n".join(lines)


class DesktopWidget(QWidget):
    WIDTH = 280
    TODAY_ROWS, LATER_ROWS = 5, 3
    FRAME = PianoFrame

    def __init__(self, key: str, settings: Settings, db: Database, on_close: Callable[[str], None],
                 on_drop: Callable[[str], None] = lambda _key: None,
                 on_edit: Callable[[str, tuple[str, int] | None], None] = lambda _key, _item: None):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnBottomHint)
        self.key = key
        self.s = settings
        self.db = db
        self.on_close = on_close
        self.on_drop = on_drop
        self.on_edit = on_edit
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setWindowTitle(f"Emerus {WIDGETS[key][0]}")
        apply_css(self, _style(load_fonts()))

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.frame = self.FRAME(22)
        self.frame.setFixedWidth(self.WIDTH)
        outer.addWidget(self.frame)
        v = QVBoxLayout(self.frame)
        v.setContentsMargins(16, 8, 16, 14)
        v.setSpacing(4)
        top = QHBoxLayout()
        top.setSpacing(8)
        self.title = text(WIDGETS[key][0], "captionstrong")
        top.addWidget(self.title, 1)
        close = icon_button("close", "Hide this widget (turn it back on in Emerus > Features)",
                            lambda: self.on_close(self.key))
        set_glass_icon(close, "close", 14)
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
        self._moved = False
        self.spot = QPoint()  # where it belongs, also while it's still gliding there
        self._glide = QPropertyAnimation(self, b"pos", self)
        self._glide.setDuration(180)
        self._glide.setEasingCurve(QEasingCurve.OutCubic)

    # The X shows only while the mouse is over the widget.
    def enterEvent(self, e):  # noqa: N802
        self.close_button.show()
        super().enterEvent(e)

    def leaveEvent(self, e):  # noqa: N802
        self.close_button.hide()
        super().leaveEvent(e)

    def contextMenuEvent(self, e):  # noqa: N802
        self.on_edit(self.key, self._item_at(e.globalPos()))

    def _item_at(self, at: QPoint) -> tuple[str, int] | None:
        """What's on the line you clicked, as (kind, id)."""
        y = self.frame.mapFromGlobal(at).y()
        for w in self.frame.findChildren(QWidget):
            item = w.property("item")
            if item and w.geometry().top() - 4 <= y <= w.geometry().bottom() + 4:
                return item[0], item[1]
        return None

    # ------------------------------------------------------------ content
    def _line(self, value: str, kind: str, width: int) -> QLabel:
        shown = fit(value, width, 12 if kind == "caption" else 14)
        lbl = text(shown, kind)
        lbl.setTextFormat(Qt.PlainText)
        lbl.setFixedWidth(width)
        if shown.endswith("…"):
            set_tip(lbl, value)
        return lbl

    def _row(self, lead: str, title: str, sub: str = "", first: bool = False, big: bool = False,
             item: tuple[str, int] | None = None) -> None:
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
        for value, kind in ((title, "body"), (sub, "caption")):
            if value:
                line = self._line(value, kind, width)
                line.setProperty("item", item)
                col.addWidget(line)
        h.addLayout(col, 1)
        self.body.addLayout(h)

    def _agenda(self, now: datetime) -> None:
        """Reminders and deadlines on one timeline: today, then the next 7 days."""
        self.title.setText(now.strftime("%A"))
        self.body.addWidget(text(f"{now.day} {now.strftime('%b')}", "date"))
        week = now + timedelta(days=7)
        items = [(r.due_at, r.text, (REMINDER, r.id)) for r in self.db.pending_reminders() if r.due_at < week]
        if self.s.get("feature_deadlines"):
            items += [(d.due_at, d.title, (DEADLINE, d.id)) for d in self.db.pending_deadlines() if d.due_at < week]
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
            for at, name, item in group[:most]:
                deadline = item[0] == DEADLINE
                sub = clock(at) if group is later else (f"{left(at, now)} left" if deadline else "")
                if deadline:
                    sub = f"Deadline, {sub}"
                self._row(when(at, now), name, sub, first=item == items[0][2], item=item)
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
                self._row(when(r.due_at, now), r.text, sub, first=not i, item=(REMINDER, r.id))
            if not items:
                self._empty("No upcoming reminders.")
        elif self.key == "deadlines":
            items = self.db.pending_deadlines()[:4]
            for i, d in enumerate(items):
                due = describe(d.due_at, now)
                self._row(left(d.due_at, now), d.title, due[0].upper() + due[1:], first=not i, big=True, item=(DEADLINE, d.id))
            if not items:
                self._empty("Nothing due. Nice.")
        else:  # today
            self._agenda(now)
        self.frame.adjustSize()
        self.adjustSize()

    # ------------------------------------------------------------ placement
    @property
    def dragging(self) -> bool:
        return self._drag is not None

    def go(self, to: QPoint) -> None:
        """Move there, gliding if it's on screen. Not while it's in your hand."""
        if self.dragging or (to == self.spot and (self.pos() == to or self._glide.state() == self._glide.State.Running)):
            return
        self.spot = to
        self._glide.stop()
        if self.isVisible():
            self._glide.setStartValue(self.pos())
            self._glide.setEndValue(to)
            self._glide.start()
        else:
            self.move(to)

    def mousePressEvent(self, e):  # noqa: N802
        if e.button() == Qt.LeftButton:
            self._glide.stop()
            self._drag = e.globalPosition().toPoint() - self.pos()
            self._moved = False

    def mouseMoveEvent(self, e):  # noqa: N802
        if self._drag is not None and e.buttons() & Qt.LeftButton:
            self.move(e.globalPosition().toPoint() - self._drag)
            self._moved = True

    def mouseReleaseEvent(self, e):  # noqa: N802
        if self._drag is None or e.button() != Qt.LeftButton:
            return
        self._drag = None
        if self._moved:
            self.spot = self.pos()
            self.on_drop(self.key)
        else:
            self.go(self.spot)  # a click may have stopped it halfway


class JawsWidget(DesktopWidget):
    """Today's checklist in the shark's mouth. What you check off gets eaten, and the mouth closes that much."""

    FRAME = JawsFrame
    ROWS, ROW = 6, 36
    CHEW = 1200  # ms a checked task stays, so a wrong click can be undone right there

    def __init__(self, *args, on_toggle: Callable[[], None] = lambda: None, on_eaten: Callable[[], None] = lambda: None):
        super().__init__(*args)
        self.on_toggle = on_toggle
        self._chewing: set[int] = set()
        self._had_food = False
        self._chew = QTimer(self)
        self._chew.setSingleShot(True)
        self._chew.setInterval(self.CHEW)
        self._chew.timeout.connect(lambda: (self._chewing.clear(), self.refresh(), on_eaten()))
        self.title.setText("")
        self.close_button.setObjectName("iconbox")  # there's nothing black behind it here
        self.frame.layout().setContentsMargins(34, 8, 20, 0)
        self.frame.layout().setSpacing(0)
        self.body.setSpacing(0)

    # The shark has see-through gaps, one of them right before the X. They catch the mouse while it's here,
    # so the X doesn't vanish on the way to it.
    def enterEvent(self, e):  # noqa: N802
        self.frame.solid = True
        self.frame.update()
        super().enterEvent(e)

    def leaveEvent(self, e):  # noqa: N802
        self.frame.solid = False
        self.frame.update()
        super().leaveEvent(e)

    def _toggle(self, tid: int, on: bool) -> None:
        self.db.set_checklist_done(tid, now_local().date(), on)
        self._chewing.add(tid)
        self._chew.start()
        self._count()
        self.on_toggle()

    def _count(self) -> list:
        tasks = self.db.checklist(now_local().date())
        done, total, _ = checklist.progress(tasks)
        self.frame.count = f"{done}/{total}" if total else ""
        self.frame.note = f"{done}/{total}. Nothing left to eat."
        self.frame.update()
        return tasks

    def refresh(self) -> None:
        clear_layout(self.body)
        tasks = self._count()
        food = [t for t in tasks if not t.done or t.id in self._chewing]
        hungry = bool(food) or not tasks
        finished = self._had_food and not hungry and self.isVisible()
        self._had_food = bool(food)
        self.frame.open = hungry
        if hungry:
            self.frame.stop()
        elif finished:
            self.frame.play()
        if self.frame.open:
            self.body.addSpacing(LIP + GUMS - 8 - self.close_button.sizeHint().height())
            for t in food[:self.ROWS]:
                box = QCheckBox(fit(t.title, self.WIDTH - 90, 15, most=1).replace("&", "&&"))
                box.setAccessibleName(t.title)
                box.setFocusPolicy(Qt.NoFocus)
                box.setCursor(Qt.PointingHandCursor)
                box.setFixedHeight(self.ROW)
                box.setChecked(t.done)
                box.setProperty("item", (TASK, t.id))
                if box.text().endswith("…"):
                    set_tip(box, t.title)
                box.clicked.connect(lambda on, i=t.id: self._toggle(i, on))
                self.body.addWidget(box)
            if len(food) > self.ROWS:
                self._empty(f"{len(food) - self.ROWS} more")
            if not tasks:
                self._empty("I'm hungry. Say “add reading to my checklist”.")
            self.body.addSpacing(GUMS)
        else:
            self.body.addSpacing((ART - TOP) * PX + NOTE - 8 - self.close_button.sizeHint().height())
        self.frame.adjustSize()
        self.adjustSize()


class WidgetManager:
    """Shows or hides each desktop widget according to Settings, and keeps them lined up."""

    def __init__(self, settings: Settings, db: Database, on_change: Callable[[], None] = lambda: None):
        self.s = settings
        self.db = db
        self.on_change = on_change
        self.widgets: dict[str, DesktopWidget] = {}
        self.avoid: Callable[[], QRect | None] = lambda: None  # the music island's place
        self.editor: WidgetEditor | None = None
        self._screens = dock.Screens(self.arrange)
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

    def edit(self, key: str, item: tuple[str, int] | None = None) -> None:
        """Open the editor for what's in this widget, instead of any that's open."""
        if self.editor is not None:
            self.editor.close()
        w = self.widgets[key]
        self.editor = editor = WidgetEditor(key, WIDGETS[key][0], self.s, self.db, self._edited)
        editor.destroyed.connect(lambda: self._closed(editor))
        editor.open_beside(QRect(w.spot, w.size()), item)

    def _closed(self, editor: WidgetEditor) -> None:
        if self.editor is editor:
            self.editor = None

    def _edited(self) -> None:
        self.refresh()
        self.on_change()

    def windows(self) -> list:
        return list(self.widgets.values())

    def sync(self) -> None:
        coming = []
        for key, (_t, setting, _need) in WIDGETS.items():
            want = bool(self.s.get(setting)) and self.allowed(key)
            w = self.widgets.get(key)
            if want:
                if w is None:
                    args = (key, self.s, self.db, self._close, self._dropped, self.edit)
                    w = JawsWidget(*args, on_toggle=self.on_change, on_eaten=self.arrange) if key == "checklist" else DesktopWidget(*args)
                    self.widgets[key] = w
                w.refresh()
                coming.append(w)
            elif w is not None:
                w.hide()
        self.arrange(coming)
        for w in coming:
            w.show()

    def refresh(self) -> None:
        shown = [w for w in self.widgets.values() if w.isVisible()]
        for w in shown:
            w.refresh()
        self.arrange(shown)  # a longer list may have made one taller

    # ------------------------------------------------------------ placement
    def _place_of(self, w: DesktopWidget) -> tuple[QPoint | None, str]:
        """Where it was dropped, and at which edge. Until you move it, it's on the right."""
        pos = (self.s.get("widget_positions") or {}).get(w.key)
        if not pos:
            return None, dock.RIGHT
        at = QPoint(*pos)
        edge = (self.s.get("widget_edges") or {}).get(w.key)
        if edge is None:  # saved before widgets had edges
            r = QRect(at, w.size())
            edge = dock.nearest_edge(r, dock.screen_for(r).availableGeometry())
        return at, edge

    def arrange(self, shown: list[DesktopWidget] | None = None) -> None:
        if shown is None:
            shown = [w for w in self.widgets.values() if w.isVisible()]
        by_screen: dict = {}
        for w in shown:
            at, edge = self._place_of(w)
            screen = dock.screen_for(QRect(at, w.size())) if at is not None else QGuiApplication.primaryScreen()
            by_screen.setdefault(screen, []).append(dock.Item(w.key, w.size(), edge, at))
        island = self.avoid()
        for screen, items in by_screen.items():
            for key, r in dock.arrange(items, screen.availableGeometry(), [island] if island else []).items():
                self.widgets[key].go(r.topLeft())

    def _dropped(self, key: str) -> None:
        """Remember where everything on that screen is now, so the others keep their order around it."""
        moved = self.widgets[key]
        screen = dock.screen_for(QRect(moved.spot, moved.size()))
        positions, edges = dict(self.s.get("widget_positions") or {}), dict(self.s.get("widget_edges") or {})
        for w in self.widgets.values():
            r = QRect(w.spot, w.size())
            if w is moved:
                edges[w.key] = dock.nearest_edge(r, screen.availableGeometry())
            elif w.isVisible() and dock.screen_for(r) == screen:
                edges[w.key] = self._place_of(w)[1]
            else:
                continue
            positions[w.key] = [w.spot.x(), w.spot.y()]
        self.s.set("widget_positions", positions)
        self.s.set("widget_edges", edges)
        self.arrange()

    def hide_all(self) -> None:
        if self.editor is not None:
            self.editor.close()
        for w in self.widgets.values():
            w.hide()

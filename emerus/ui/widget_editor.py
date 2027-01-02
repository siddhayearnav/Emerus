"""Right-click a desktop widget to change what's in it: rename, move to another time, remove or add.

Nothing is saved until you press Save, so Esc or Cancel leaves everything as it was. What's wrong
is said before anything is saved, so it never saves only half.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Callable, NamedTuple, Optional

from PySide6.QtCore import QDateTime, QPoint, QRect, Qt, QTimer
from PySide6.QtWidgets import QDateTimeEdit, QFrame, QHBoxLayout, QLineEdit, QScrollArea, QVBoxLayout, QWidget

from emerus.assistant import checklist, recurrence
from emerus.assistant.actions import ValidationError, clean_text
from emerus.assistant.features import initial_alerts_sent
from emerus.storage.db import Database, now_local
from emerus.storage.settings import Settings
from emerus.ui import dock
from emerus.ui.glass import PianoFrame, glass_css
from emerus.ui.glass_icons import set_glass_icon
from emerus.ui.theme import STRONG_BORDER, apply_css, controls_css, load_fonts
from emerus.ui.widgets import button, icon_button, text

TASK, REMINDER, DEADLINE = "task", "reminder", "deadline"
HINTS = {TASK: "Task", REMINDER: "What to be reminded about", DEADLINE: "What the deadline is for"}


class Item(NamedTuple):
    kind: str
    id: int
    title: str
    due: Optional[datetime] = None
    repeat: str = ""


def items_of(widget: str, db: Database, settings: Settings, now: datetime) -> list[Item]:
    """Everything a widget is about, also what it has no room for."""
    if widget == "checklist":
        return [Item(TASK, t.id, t.title) for t in db.checklist(now.date())]
    found = []
    if widget != "deadlines":
        found += [Item(REMINDER, r.id, r.text, r.due_at, r.repeat) for r in db.pending_reminders()]
    if widget == "deadlines" or widget == "today" and settings.get("feature_deadlines"):
        found += [Item(DEADLINE, d.id, d.title, d.due_at) for d in db.pending_deadlines()]
    if widget == "today":
        found = [i for i in found if i.due < now + timedelta(days=7)]
    return sorted(found, key=lambda i: i.due)


class WhenEdit(QDateTimeEdit):
    def __init__(self, due: datetime):
        super().__init__(QDateTime(due.year, due.month, due.day, due.hour, due.minute, 0))
        self.setCalendarPopup(True)
        self.setDisplayFormat("ddd d MMM, h:mm AP")
        self.setAccessibleName("When")
        self.setFocusPolicy(Qt.StrongFocus)
        self.first = self.dateTime()

    def wheelEvent(self, e):  # noqa: N802
        if self.hasFocus():
            super().wheelEvent(e)
        else:
            e.ignore()  # you're scrolling the list, not changing a time

    def changed(self) -> bool:
        return self.dateTime() != self.first

    def value(self) -> datetime:
        return self.dateTime().toPython().astimezone()


class EditRow(QWidget):
    """One thing in the widget. `item` is None for one you're adding."""

    def __init__(self, kind: str, item: Optional[Item], remove: Callable[["EditRow"], None]):
        super().__init__()
        self.kind, self.item = kind, item
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(4)
        h = QHBoxLayout()
        h.setSpacing(4)
        self.field = QLineEdit(item.title if item else "")
        self.field.setCursorPosition(0)
        self.field.setPlaceholderText(HINTS[kind])
        self.field.setAccessibleName(HINTS[kind])
        h.addWidget(self.field, 1)
        x = icon_button("close", f"Remove {item.title}" if item else "Remove", lambda: remove(self))
        set_glass_icon(x, "close", 14)
        h.addWidget(x)
        v.addLayout(h)
        self.when: Optional[WhenEdit] = None
        if kind != TASK:
            soon = (now_local() + timedelta(hours=1)).replace(minute=0)
            late = (now_local() + timedelta(days=2)).replace(hour=23, minute=59)
            self.when = WhenEdit(item.due if item else late if kind == DEADLINE else soon)
            under = QHBoxLayout()
            under.setSpacing(10)
            under.addWidget(self.when)
            note = "Deadline" if kind == DEADLINE else recurrence.describe_rule(item.repeat) if item and item.repeat else ""
            under.addWidget(text(note[:1].upper() + note[1:], "caption"), 1)
            under.addSpacing(36)
            v.addLayout(under)


class WidgetEditor(QWidget):
    WIDTH, TALLEST = 380, 400

    def __init__(self, widget: str, title: str, settings: Settings, db: Database, on_saved: Callable[[], None]):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.s, self.db, self.on_saved = settings, db, on_saved
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setWindowTitle(f"Emerus Edit {title}")
        apply_css(self, controls_css(load_fonts()) + glass_css() + f"""
            QScrollArea, QWidget#list {{ background: transparent; border: none; }}
            QLineEdit, QDateTimeEdit {{ background: rgba(255,255,255,18); border-color: {STRONG_BORDER}; }}""")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        frame = PianoFrame(22)
        frame.setFixedWidth(self.WIDTH)
        outer.addWidget(frame)
        v = QVBoxLayout(frame)
        v.setContentsMargins(18, 14, 18, 16)
        v.setSpacing(12)
        v.addWidget(text(f"Edit {title}", "h2"))

        self.list = QWidget()
        self.list.setObjectName("list")
        self.rows_box = QVBoxLayout(self.list)
        self.rows_box.setContentsMargins(0, 0, 0, 0)
        self.rows_box.setSpacing(10)
        self.area = QScrollArea()
        self.area.setWidgetResizable(True)
        self.area.setFrameShape(QFrame.NoFrame)
        self.area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.area.setWidget(self.list)
        self.area.viewport().setAutoFillBackground(False)
        v.addWidget(self.area)
        self.nothing = text("Nothing here yet.", "caption")
        v.addWidget(self.nothing)

        add = QHBoxLayout()
        add.setSpacing(8)
        kinds = {"checklist": [TASK], "reminders": [REMINDER], "deadlines": [DEADLINE]}.get(widget, [REMINDER])
        if widget == "today" and settings.get("feature_deadlines"):
            kinds = [REMINDER, DEADLINE]
        self.adders = {k: button(f"Add {k}", lambda k=k: self.add(k)) for k in kinds}
        for b in self.adders.values():
            add.addWidget(b)
        add.addStretch(1)
        v.addLayout(add)
        self.err = text("", "error", wrap=True)
        self.err.hide()
        v.addWidget(self.err)
        foot = QHBoxLayout()
        foot.setSpacing(8)
        foot.addStretch(1)
        foot.addWidget(button("Cancel", self.close))
        foot.addWidget(button("Save", self.save, primary=True, width=88))
        v.addLayout(foot)

        self.rows: list[EditRow] = []
        self.removed: list[Item] = []
        for item in items_of(widget, db, settings, now_local()):
            self._put(item.kind, item)
        self._drag: Optional[QPoint] = None
        self._beside: Optional[QRect] = None
        self._fit()

    # ------------------------------------------------------------ the list
    def _put(self, kind: str, item: Optional[Item]) -> EditRow:
        row = EditRow(kind, item, self._remove)
        self.rows.append(row)
        self.rows_box.addWidget(row)
        return row

    def add(self, kind: str) -> None:
        row = self._put(kind, None)
        self._fit()
        self.focus(row)

    def _remove(self, row: EditRow) -> None:
        if row.item:
            self.removed.append(row.item)
        self.rows.remove(row)
        self.rows_box.removeWidget(row)
        row.hide()
        row.deleteLater()
        self._fit()

    def focus(self, row: EditRow) -> None:
        row.field.setFocus()
        row.field.selectAll()
        QTimer.singleShot(0, row, lambda: self.area.ensureWidgetVisible(row))  # once it has its place

    def _fit(self) -> None:
        self.nothing.setVisible(not self.rows)
        self.area.setVisible(bool(self.rows))
        self.rows_box.activate()
        self.area.setFixedHeight(min(self.TALLEST, self.rows_box.sizeHint().height()))
        self.layout().activate()
        self.adjustSize()
        self._place()

    # ------------------------------------------------------------ saving
    def _problem(self, message: str, row: EditRow) -> None:
        self.err.setText(message)
        self.err.show()
        self._fit()
        self.focus(row)

    def save(self) -> None:
        now = now_local()
        todo: list[tuple[EditRow, str, Optional[datetime]]] = []  # the time is None if it stays the same
        names: set[str] = set()
        for row in self.rows:
            try:
                name = clean_text(row.field.text(), checklist.MAX_TITLE)
            except ValidationError as e:
                return self._problem(str(e).capitalize() + ".", row)
            if not name:
                if row.item:
                    return self._problem("Type a name, or press the X to remove it.", row)
                continue  # added, but never filled in
            due = None
            if row.kind == TASK:
                same = self.db.checklist_key(name)
                if same in names:
                    return self._problem("That's already on your checklist.", row)
                names.add(same)
            elif row.item is None or row.when.changed():
                due = row.when.value()
                if due <= now:
                    return self._problem("That time is in the past.", row)
            todo.append((row, name, due))

        # A name that voice or the Checklist page added meanwhile can still be in the way.
        renamed = {row.item.id: name for row, name, _ in todo if row.kind == TASK and row.item and name != row.item.title}
        if not self.db.rename_checklist_tasks(renamed, frozenset(i.id for i in self.removed if i.kind == TASK)):
            return self._problem("That's already on your checklist.", next(r for r in self.rows if r.item and r.item.id in renamed))
        for item in self.removed:
            {TASK: self.db.remove_checklist_task, REMINDER: self.db.delete_reminder, DEADLINE: self.db.delete_deadline}[item.kind](item.id)
        for row, name, due in todo:
            self._save_one(row, name, due, now)
        self.close()
        self.on_saved()

    def _save_one(self, row: EditRow, name: str, due: Optional[datetime], now: datetime) -> None:
        item = row.item
        if row.kind == TASK:
            if item is None:
                self.db.add_checklist_task(name)
        elif row.kind == REMINDER:
            if item is None:
                self.db.add_reminder(name, due)
                return
            if name != item.title:
                self.db.rename_reminder(item.id, name)
            if due is not None:
                rule = item.repeat
                if rule and due.weekday() not in recurrence.rule_days(rule):
                    if len(recurrence.rule_days(rule)) == 1:  # every Monday, moved to a Tuesday
                        self.db.set_reminder_repeat(item.id, f"days:{due.weekday()}")
                    else:  # every weekday, moved to a Saturday: it starts on the next matching day
                        due = recurrence.next_occurrence(rule, due.timetz().replace(tzinfo=None), due) or due
                self.db.reschedule_reminder(item.id, due)
        else:
            sent = initial_alerts_sent(due, now, list(self.s.get("deadline_alerts") or [])) if due else frozenset()
            if item is None:
                self.db.add_deadline(name, due, sent)
                return
            if name != item.title:
                self.db.rename_deadline(item.id, name)
            if due is not None:
                self.db.reschedule_deadline(item.id, due, sent)

    # ------------------------------------------------------------ the window
    def open_beside(self, widget: QRect, item: Optional[tuple[str, int]] = None) -> None:
        """Next to the widget, ready to type in what you right-clicked."""
        self._beside = widget
        self._place()
        self.show()
        self.raise_()
        self.activateWindow()
        row = next((r for r in self.rows if r.item and (r.item.kind, r.item.id) == item), None)
        if row:
            self.focus(row)

    def _place(self) -> None:
        if self._beside is None:  # not open yet, or you've dragged it somewhere
            return
        w, room = self._beside, dock.screen_for(self._beside).availableGeometry()
        x = w.left() - self.width() - 10
        if x < room.left():
            x = w.right() + 11
        self.move(max(room.left(), min(x, room.right() - self.width() + 1)),
                  max(room.top(), min(w.top(), room.bottom() - self.height() + 1)))

    def keyPressEvent(self, e):  # noqa: N802
        if e.key() == Qt.Key_Escape:
            self.close()
        elif e.key() in (Qt.Key_Return, Qt.Key_Enter):
            self.save()
        else:
            super().keyPressEvent(e)

    def mousePressEvent(self, e):  # noqa: N802
        if e.button() == Qt.LeftButton:
            self._drag = e.globalPosition().toPoint() - self.pos()

    def mouseMoveEvent(self, e):  # noqa: N802
        if self._drag is not None and e.buttons() & Qt.LeftButton:
            self._beside = None
            self.move(e.globalPosition().toPoint() - self._drag)

    def mouseReleaseEvent(self, _e):  # noqa: N802
        self._drag = None

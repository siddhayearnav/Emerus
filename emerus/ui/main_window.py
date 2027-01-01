"""The main Emerus window: Home, Checklist, Reminders, Deadlines, Focus, Features, Commands, Settings, Privacy.

Built to the "Emerus" design in Figma. The shared pieces are in widgets.py and
the colors and styles in theme.py. The Focus page and the newer features are in
extras.py, the Commands page is in commands_page.py and the Checklist page in checklist_page.py.
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QDateTime, QEvent, Qt, QTime, QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDateTimeEdit,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QStackedWidget,
    QTimeEdit,
    QVBoxLayout,
    QWidget,
)

from emerus import netguard, paths
from emerus.assistant.actions import ValidationError, clean_text
from emerus.assistant import apps as applist
from emerus.assistant import people, recurrence
from emerus.assistant.features import (
    ALERT_LABELS, dnd_active, dnd_status, initial_alerts_sent, lockin_active, lockin_status, parse_brief_time,
)
from emerus.storage.db import Database, now_local
from emerus.storage.settings import Settings
from emerus.ui.app_list import AppListMixin, app_detail
from emerus.ui.calendar_card import CalendarMixin
from emerus.ui.checklist_page import ChecklistMixin
from emerus.ui.commands_page import CommandsMixin
from emerus.ui.control_card import ControlCardMixin
from emerus.ui.extras import REPEAT_CHOICES, ExtrasMixin
from emerus.ui.hotkey import parse_hotkey
from emerus.ui.mail_card import MailCardMixin
from emerus.ui.icons import set_icon
from emerus.ui.theme import (
    BORDER, CANVAS, OUTLINE_PRESETS, SECONDARY, STATE_COLORS, SURFACE, TEXT, apply_css, controls_css,
    dark_title_bar, load_fonts,
)
from emerus.ui.widgets import (
    ListRow, Mascot, NavButton, StatusIndicator, Summary, Toggle, add_row, button, card, clear_layout, divider,
    icon_button, icon_tile, item_row, labels, set_property, set_switch, setting_row, text,
)

FIELD_W = 208


def _style(font: str) -> str:
    return controls_css(font) + f"""
    QMainWindow, QWidget#scrollbody {{ background: {CANVAS}; }}
    QScrollArea {{ background: {CANVAS}; border: none; }}
    QFrame#sidebar {{ background: {SURFACE}; border: none; border-right: 1px solid {BORDER}; }}
    """


def clock(dt: datetime) -> str:
    return dt.strftime("%I:%M %p").lstrip("0")


def when(dt: datetime, now: datetime) -> str:
    """Today · 10:30 AM, or Thu, Dec 24 · 12:00 PM."""
    days = (dt.date() - now.date()).days
    day = {0: "Today", 1: "Tomorrow", -1: "Yesterday"}.get(days, f"{dt.strftime('%a, %b')} {dt.day}")
    return f"{day} · {clock(dt)}"


def time_left(due: datetime, now: datetime) -> str:
    hours = (due - now).total_seconds() / 3600
    if hours <= 0:
        return "Due now"
    return f"{max(1, round(hours))}h left" if hours < 24 else f"{round(hours / 24)}d left"


def group_name(dt: datetime, now: datetime) -> str:
    days = (dt.date() - now.date()).days
    if dt <= now:
        return "Overdue"
    if days < 2:
        return "Tomorrow" if days else "Today"
    return "Later this week" if days < 7 - now.weekday() else "Later"


def plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


@dataclass
class Hooks:
    submit_text: Callable[[str], None]
    toggle_mic: Callable[[], None]
    push_to_talk: Callable[[], None]
    settings_saved: Callable[[], None]
    mic_access: Callable[[bool], None] = lambda _on: None  # the switch on the Privacy page
    open_popup: Callable[[], None] = lambda: None
    widgets_changed: Callable[[], None] = lambda: None
    checklist_changed: Callable[[], None] = lambda: None
    open_dictation: Callable[[], None] = lambda: None
    dnd_changed: Callable[[], None] = lambda: None
    outline_changed: Callable[[str], None] = lambda _c: None
    lockin_start: Callable[[object], None] = lambda _m: None  # minutes or None
    lockin_end: Callable[[], None] = lambda: None
    lockin_sites_changed: Callable[[], None] = lambda: None
    lockin_preview: Callable[[], None] = lambda: None
    plugins: object = None  # emerus.plugins.PluginManager
    search: object = None  # emerus.assistant.filesearch.SearchIndex
    handoff: object = None  # emerus.handoff.HandoffServer
    calendar: object = None  # emerus.calendar.service.CalendarService
    mailer: object = None  # emerus.compose.mailer.Mailer
    reindex: Callable[[bool], None] = lambda _force: None
    handoff_test: Callable[[], None] = lambda: None
    delete_search_index: Callable[[], None] = lambda: None


class MainWindow(AppListMixin, ExtrasMixin, ChecklistMixin, CommandsMixin, CalendarMixin, ControlCardMixin, MailCardMixin, QMainWindow):
    PAGES = ["Home", "Checklist", "Reminders", "Deadlines", "Focus", "Features", "Commands", "Settings", "Privacy"]

    def __init__(self, settings: Settings, db: Database, hooks: Hooks):
        super().__init__()
        self.s = settings
        self.db = db
        self.hooks = hooks
        self.setWindowTitle("Emerus")
        self.resize(980, 640)  # plus the title bar
        self.setMinimumSize(860, 600)
        apply_css(self, _style(load_fonts()))
        self._state, self._detail, self._mic, self._paused = "Processing", "Starting up…", False, False
        self.switches: dict[str, Toggle] = {}  # setting -> its switch

        root = QWidget()
        h = QHBoxLayout(root)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)
        h.addWidget(self._build_sidebar())
        self.stack = QStackedWidget()
        h.addWidget(self.stack, 1)
        self.setCentralWidget(root)
        root.setFocusPolicy(Qt.ClickFocus)  # so no button starts out highlighted, and clicking away leaves a field
        root.setFocus()

        self.pages: dict[str, QWidget] = {}
        builders = {
            "Home": self._page_home, "Checklist": self._page_checklist, "Reminders": self._page_reminders, "Deadlines": self._page_deadlines,
            "Focus": self._page_focus, "Features": self._page_features, "Commands": self._page_commands, "Settings": self._page_settings, "Privacy": self._page_privacy,
        }
        for name in self.PAGES:
            w = self._scroll_page(builders[name])
            self.pages[name] = w
            self.stack.addWidget(w)
        for kind in (QSpinBox, QComboBox, QDateTimeEdit, QTimeEdit):
            for field in self.findChildren(kind):
                field.setFocusPolicy(Qt.StrongFocus)
                field.installEventFilter(self)
        self.go("Home")
        self.set_state(self._state)
        self._render_mic()

        self._refresh_timer = QTimer(self)
        self._refresh_timer.timeout.connect(self._second)
        self._seconds = 0
        self._seen = None  # what the lists showed at the last refresh
        self._refresh_timer.start(1000)

    def eventFilter(self, obj, e):  # noqa: N802
        """Scrolling the page never changes a field you haven't clicked."""
        if e.type() == QEvent.Wheel and isinstance(obj, QWidget) and not obj.hasFocus():
            e.ignore()
            return True
        return super().eventFilter(obj, e)

    def showEvent(self, e):  # noqa: N802
        super().showEvent(e)
        dark_title_bar(self)

    # ----------------------------------------------------------- structure
    def _build_sidebar(self) -> QWidget:
        side = QFrame()
        side.setObjectName("sidebar")
        side.setFixedWidth(221)
        v = QVBoxLayout(side)
        v.setContentsMargins(16, 16, 16, 16)
        v.setSpacing(4)
        brand = QHBoxLayout()
        brand.setContentsMargins(4, 0, 0, 0)
        brand.setSpacing(12)
        logo = Mascot(32)
        logo.set_state("Ready")  # the logo here; the live one is on the Home page
        brand.addWidget(logo)
        brand.addWidget(text("Emerus", "h2"), 1)
        v.addLayout(brand)
        v.addSpacing(8)
        head = text("Workspace", "captionstrong")
        head.setContentsMargins(8, 8, 8, 8)
        v.addWidget(head)
        v.addSpacing(12)
        self.nav = QButtonGroup(self)
        self.nav.setExclusive(True)
        self.nav_buttons: dict[str, NavButton] = {}
        for name in self.PAGES:
            b = NavButton(name.lower(), name)
            b.clicked.connect(lambda _c=False, n=name: self.go(n))
            self.nav.addButton(b)
            self.nav_buttons[name] = b
            v.addWidget(b)
        v.addStretch(1)
        # What's running now: these lines show only while they apply.
        self.side_dnd, self.side_lock, self.side_pomo = (text("", "status", wrap=True) for _ in range(3))
        for w in (self.side_pomo, self.side_lock, self.side_dnd):
            w.hide()
            v.addWidget(w)
        v.addSpacing(4)
        v.addWidget(divider())
        v.addSpacing(4)
        row = QHBoxLayout()
        self.side_state = StatusIndicator()
        self.side_mic = text("", "caption")
        row.addWidget(self.side_state, 1)
        row.addWidget(self.side_mic)
        v.addLayout(row)
        self.side_net = text("Network off · On this PC", "caption", wrap=True)
        v.addWidget(self.side_net)
        return side

    def _scroll_page(self, builder: Callable[[QVBoxLayout], None]) -> QWidget:
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.NoFrame)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        area.setFocusPolicy(Qt.NoFocus)
        body = QWidget()
        body.setObjectName("scrollbody")
        v = QVBoxLayout(body)
        v.setContentsMargins(32, 32, 32, 32)
        v.setSpacing(24)
        builder(v)
        v.addStretch(1)
        area.setWidget(body)
        return area

    def go(self, name: str) -> None:
        self.nav_buttons[name].setChecked(True)
        self.stack.setCurrentWidget(self.pages[name])
        self.refresh()

    def _header(self, v: QVBoxLayout, title: str, sub: str, *actions: QWidget) -> QLabel:
        row = QHBoxLayout()
        row.setSpacing(16)
        col = QVBoxLayout()
        col.setSpacing(4)
        t, s = text(title, "h1"), text(sub, "muted", wrap=True)
        t.setMinimumHeight(32)
        col.addWidget(t)
        col.addWidget(s)
        row.addLayout(col, 1)
        for a in actions:
            row.addWidget(a, 0, Qt.AlignVCenter)
        v.addLayout(row)
        return s

    def _switch(self, key: str) -> Toggle:
        """A switch for an on/off setting. It takes effect right away."""
        tg = Toggle(bool(self.s.get(key)))
        tg.toggled.connect(lambda on: (self.s.set(key, on), self.refresh(), self.hooks.widgets_changed()))
        self.switches[key] = tg
        return tg

    # --------------------------------------------------------------- Home
    def _page_home(self, v: QVBoxLayout) -> None:
        self.home_date = self._header(v, "Home", "")

        c, cv = card("Today’s overview")
        row = QHBoxLayout()
        row.setSpacing(16)
        self.sum_reminders, self.sum_deadlines, self.sum_focus = (
            Summary(lambda n=n: self.go(n)) for n in ("Reminders", "Deadlines", "Focus"))
        for w in (self.sum_reminders, self.sum_deadlines, self.sum_focus):
            row.addWidget(w, 1)
        cv.addLayout(row)
        v.addWidget(c)

        c, cv = card("Up next")
        self.home_next = QVBoxLayout()
        self.home_next.setSpacing(8)
        cv.addLayout(self.home_next)
        v.addWidget(c)

        c, cv = card()
        row = QHBoxLayout()
        row.setSpacing(12)
        self.home_mascot = Mascot()
        row.addWidget(self.home_mascot)
        col, _t, self.home_detail = labels("Ask Emerus", " ")
        row.addLayout(col, 1)
        self.home_talk = button("Talk", self.hooks.push_to_talk)
        self.home_talk.setToolTip("Speak without the wake phrase")
        row.addWidget(self.home_talk)
        row.addWidget(button("Open popup", self.hooks.open_popup, width=120))
        cv.addLayout(row)
        self.home_input = QLineEdit()
        self.home_input.setObjectName("composer")
        self.home_input.setPlaceholderText("Type a request, e.g. remind me to call Maya tomorrow at 9 am")
        self.home_input.returnPressed.connect(self._home_submit)
        self.home_mic = icon_button("mic", "", self.hooks.toggle_mic, boxed=True, size=40)
        send = icon_button("send", "Send", self._home_submit, boxed=True, size=40)
        send.setEnabled(False)
        self.home_input.textChanged.connect(lambda t: send.setEnabled(bool(t.strip())))
        add_row(cv, self.home_input, self.home_mic, send, stretch=0)
        self.home_reply = text("", "body", wrap=True)
        self.home_reply.setTextFormat(Qt.PlainText)
        self.home_reply.hide()
        cv.addWidget(self.home_reply)
        v.addWidget(c)

    def _home_submit(self) -> None:
        t = self.home_input.text().strip()
        if t:
            self.home_input.clear()
            self.hooks.submit_text(t)

    # ------------------------------------------------ Reminders and Deadlines
    def _list_page(self, v: QVBoxLayout, kind: str, sub: str) -> tuple[QVBoxLayout, Callable[[bool], None]]:
        """Header with an Add button, the Upcoming / Completed tabs, a form and the list.
        Returns the form's layout and a function that opens or closes the form."""
        name = kind.capitalize() + "s"
        add = button(f"Add {kind}", lambda: show_form(True), primary=True, width=120)
        self._header(v, name, sub, add)
        tabs = QWidget()
        h = QHBoxLayout(tabs)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(8)
        group = QButtonGroup(self)
        done = None
        for label in ("Upcoming", "Completed"):
            done = button(label, self.refresh, width=120)
            done.setObjectName("tab")
            done.setCheckable(True)
            done.setChecked(label == "Upcoming")
            group.addButton(done)
            h.addWidget(done)
        h.addStretch(1)
        v.addWidget(tabs)
        form, fv = card(f"New {kind}", right=icon_button("close", "Cancel", lambda: show_form(False)))
        form.hide()
        v.addWidget(form)
        lst = QVBoxLayout()
        lst.setSpacing(24)
        v.addLayout(lst)
        self._lists[kind] = {"add": add, "tabs": tabs, "done": done, "form": form, "list": lst}

        def show_form(on: bool) -> None:
            form.setVisible(on)
            self.refresh()
            if on:
                (self.rem_text if kind == "reminder" else self.dl_title).setFocus()

        self._lists[kind]["show_form"] = show_form
        return fv, show_form

    def _page_reminders(self, v: QVBoxLayout) -> None:
        self._lists: dict[str, dict] = {}
        fv, _ = self._list_page(v, "reminder", "Keep track of what you need to do and when.")
        self.rem_text = QLineEdit()
        self.rem_text.setPlaceholderText("What should I remind you about?")
        self.rem_when = self._dt_edit()
        self.rem_repeat = QComboBox()
        for label, rule in REPEAT_CHOICES:
            self.rem_repeat.addItem(label, rule)
        self.rem_text.returnPressed.connect(self._add_reminder)
        fv.addWidget(self.rem_text)
        row = add_row(fv, self.rem_when, self.rem_repeat)
        row.addWidget(button("Add", self._add_reminder, primary=True, width=80))
        self.rem_err = text("", "error")
        self.rem_err.hide()
        fv.addWidget(self.rem_err)
        fv.addWidget(text("Or just say: “remind me to stand up every weekday at 8 am”. Right after, "
                          "“move that to 5pm” or “cancel it” work too.", "caption", wrap=True))

    def _page_deadlines(self, v: QVBoxLayout) -> None:
        fv, _ = self._list_page(v, "deadline", "See what’s due next and plan ahead.")
        self.dl_title = QLineEdit()
        self.dl_title.setPlaceholderText("e.g. Physics assignment")
        self.dl_when = self._dt_edit(days=2, hour=23, minute=59)
        self.dl_title.returnPressed.connect(self._add_deadline)
        fv.addWidget(self.dl_title)
        row = add_row(fv, self.dl_when)
        row.addWidget(button("Add", self._add_deadline, primary=True, width=80))
        self.dl_err = text("", "error")
        self.dl_err.hide()
        fv.addWidget(self.dl_err)
        fv.addWidget(text("Or just say: “Physics assignment due Friday 11:59 PM”. Emerus reminds you ahead of time; "
                          "pick when under Features.", "caption", wrap=True))

    def _empty_state(self, icon: str, title: str, sub: str, action: QPushButton | None = None) -> QFrame:
        c, v = card(spacing=8)
        c.setMinimumHeight(344)
        v.addStretch(1)
        v.addWidget(icon_tile(icon, 40), 0, Qt.AlignHCenter)
        for t in (text(title, "h2"), text(sub, "muted", wrap=True)):
            t.setAlignment(Qt.AlignCenter)
            v.addWidget(t)
        if action is not None:
            v.addSpacing(8)
            v.addWidget(action, 0, Qt.AlignHCenter)
        v.addStretch(1)
        return c

    def _turn_on_deadlines(self) -> None:
        self.s.set("feature_deadlines", True)
        self.refresh()
        self.hooks.widgets_changed()

    def _refresh_list(self, kind: str, now: datetime) -> None:
        p = self._lists[kind]
        clear_layout(p["list"])
        is_rem = kind == "reminder"
        off = not is_rem and not self.s.get("feature_deadlines")
        pending = self.db.pending_reminders() if is_rem else self.db.pending_deadlines()
        done = self.db.completed_reminders() if is_rem else self.db.completed_deadlines()
        some = bool(pending or done) and not off
        p["tabs"].setVisible(some)
        p["add"].setVisible(some)
        if off:
            p["form"].hide()
            p["list"].addWidget(self._empty_state(
                "deadlines", "The deadline tracker is off",
                "Turn it on to save deadlines and get reminders before they’re due.",
                button("Turn on deadline tracker", self._turn_on_deadlines, primary=True)))
            return
        if not some:
            if p["form"].isHidden():
                p["list"].addWidget(self._empty_state(
                    kind + "s", f"No {kind}s yet",
                    "Add a reminder for something you don’t want to forget." if is_rem
                    else "Add an assignment, an exam or anything with a due date.",
                    button(f"Add {kind}", lambda: p["show_form"](True), primary=True, width=120)))
            return
        if p["done"].isChecked():
            groups = {"Completed": done}
        else:
            groups = {}
            for item in pending:
                groups.setdefault(group_name(item.due_at, now), []).append(item)
            if not pending:
                p["list"].addWidget(text(f"No upcoming {kind}s.", "muted"))
        for name, items in groups.items():
            c, v = card(name, right=text(plural(len(items), "item"), "caption"), spacing=8)
            for item in items:
                v.addWidget(self._list_row(kind, item, now, name != "Completed"))
            if name == "Completed":
                v.addWidget(text("Completed items are removed after a day." if items else "Nothing here yet. "
                                 "Completed items stay for a day.", "caption"))
            p["list"].addWidget(c)

    def _list_row(self, kind: str, item, now: datetime, upcoming: bool = True, prefix: str = "") -> ListRow:
        detail = when(item.due_at, now)
        if prefix:
            detail = prefix + detail.replace(" · ", ", ")
        note = ""
        if kind == "reminder":
            name = item.text
            if item.repeat:
                detail += f" · Repeats {recurrence.describe_rule(item.repeat)}"
        else:
            name = item.title
            note = time_left(item.due_at, now) if upcoming else ""
        return ListRow(name, detail, lambda: self._open_item(kind, item), note)

    def _open_item(self, kind: str, item) -> None:
        """Everything about one reminder or deadline, with Delete."""
        d = QDialog(self)
        d.setWindowTitle(kind.capitalize())
        d.setFixedWidth(420)
        dark_title_bar(d)
        v = QVBoxLayout(d)
        v.setContentsMargins(24, 24, 24, 24)
        v.setSpacing(8)
        v.addWidget(text(item.text if kind == "reminder" else item.title, "h2", wrap=True))
        v.addWidget(text(when(item.due_at, now_local()), "muted"))
        if kind == "reminder" and item.repeat:
            v.addWidget(text(f"Repeats {recurrence.describe_rule(item.repeat)}", "muted", wrap=True))
        if kind == "deadline" and item.status == "pending":
            left = [ALERT_LABELS[k] for k in (self.s.get("deadline_alerts") or [])
                    if k in ALERT_LABELS and k not in item.alerts_sent]
            if left:
                v.addWidget(text(f"Alerts {', '.join(left)} before", "muted", wrap=True))
        v.addSpacing(16)
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(button("Delete", d.accept, width=96))
        row.addStretch(1)
        close = button("Close", d.reject, primary=True, width=96)
        close.setDefault(True)
        row.addWidget(close)
        v.addLayout(row)
        if d.exec() == QDialog.Accepted:
            (self.db.delete_reminder if kind == "reminder" else self.db.delete_deadline)(item.id)
            self.refresh()
        d.deleteLater()

    # ------------------------------------------------------------- Features
    def _page_features(self, v: QVBoxLayout) -> None:
        self._header(v, "Features", "Choose what Emerus can do on this PC.")
        self.feature_switches = []
        self.features = QVBoxLayout()
        self.features.setSpacing(8)
        v.addLayout(self.features)

        self._feature("mic", "Voice activation", "Wake Emerus with the wake word. Changes apply after a restart.",
                      "wake_word_enabled")
        self._feature("music", "Music island", "Show playback controls at the top of the desktop.", "widget_music")
        self._feature("reminders", "Desktop reminders", "Show upcoming reminders in a desktop widget.",
                      "widget_reminders")
        self._feature("deadlines", "Deadline widget", "Keep the next deadlines visible on your desktop. "
                      "Needs the deadline tracker.", "widget_deadlines")
        self._feature("sun", "Today widget", "Today’s reminders and this week’s deadlines on your desktop. "
                      "Needs the daily brief.", "widget_today")
        self._feature("checklist", "Checklist widget", "Today’s checklist in the shark’s mouth on your desktop. "
                      "Click a task and it gets eaten.", "widget_checklist")

        b = self._feature("deadlines", "Deadline tracker", "Track due dates and get reminded before them.",
                          "feature_deadlines").body()
        self.alert_boxes: dict[str, QCheckBox] = {}
        current = set(self.s.get("deadline_alerts") or [])
        for key, label in ALERT_LABELS.items():
            cb = QCheckBox(label)
            cb.setChecked(key in current)
            cb.toggled.connect(self._save_alerts)
            self.alert_boxes[key] = cb
        add_row(b, text("Remind me before"), *self.alert_boxes.values()).setSpacing(16)

        b = self._feature("home", "Daily brief", "Once a day: today’s reminders and this week’s deadlines.",
                          "feature_daily_brief").body("You can also say “brief me”.")
        self.brief_time = QTimeEdit()
        t = parse_brief_time(str(self.s.get("daily_brief_time")))
        self.brief_time.setTime(QTime(t.hour, t.minute))
        self.brief_time.setDisplayFormat("h:mm AP")
        self.brief_time.setButtonSymbols(QTimeEdit.NoButtons)
        self.brief_time.timeChanged.connect(lambda q: self.s.set("daily_brief_time", q.toString("HH:mm")))
        self.brief_speak = self._check("Read it out loud", "daily_brief_speak")
        add_row(b, text("Time"), self.brief_time, self.brief_speak).setSpacing(16)

        self._feature_calendar()
        self._feature_compose()

        b = self._feature("arrow", "App launcher", "Say “open Spotify” to open a program you added.",
                          "feature_app_launcher").body(
            "Emerus opens only the programs you add here, exactly as picked, with no extra arguments.")
        self.apps_list = self._sublist(b)
        self._most_used_controls(b)
        self.app_name = QLineEdit()
        self.app_name.setPlaceholderText("Name you’ll say, e.g. Spotify")
        self.app_pick = button("Choose program…", self._add_app)
        add_row(b, self.app_name, self.app_pick, stretch=0)
        self.app_err = self._error(b)

        self._feature_control()

        self._feature("play", "Spotify", "Say “play Blinding Lights on Spotify”. The song name goes to the Spotify app.",
                      "feature_spotify")

        b = self._feature("moon", "Do not disturb", "Hold reminders, alerts and the daily brief while you focus.",
                          "feature_dnd").body(
            "Nothing is lost: they arrive when it ends. Say “do not disturb for 1 hour”.")
        self.dnd_state = text("Off", "label")
        self.dnd_buttons = [button(label, lambda m=m: self._set_dnd(m)) for label, m in
                            (("1 hour", 60), ("2 hours", 120), ("Until I turn it off", None))]
        self.dnd_off = button("Turn off", lambda: self._set_dnd(0))
        add_row(b, self.dnd_state, *self.dnd_buttons, self.dnd_off)
        self.dnd_urgent = self._check("Let urgent deadline alerts through (2 hours or less before)", "dnd_allow_urgent")
        b.addWidget(self.dnd_urgent)

        self._feature_lockin()

        b = self._feature("keyboard", "Dictation pad", "Say “start dictation” and talk: your words go into the pad.",
                          "feature_dictation").body(
            "Say “save as ideas in documents” to save a .txt file. Emerus may save by voice only into these folders:")
        self.dict_folders = self._sublist(b)
        self.dict_add = button("Add folder…", self._add_dict_folder)
        self.dict_open = button("Open the pad", self.hooks.open_dictation, primary=True)
        add_row(b, self.dict_add, self.dict_open)

        self._features_extra()

    def _feature_lockin(self) -> None:
        from emerus.ui.lockin_fx import EFFECTS

        b = self._feature("lock", "Lock-in mode", "Say “Emerus, lock in” to hold alerts and block distractions.",
                          "feature_lockin").body(
            "Holds reminders and alerts like do not disturb, and music keeps playing. Optional: block sites and "
            "music, and get a quick-access bar for the sites you need.")
        self.lock_state = text("Off", "label")
        self.lock_buttons = [button(label, lambda m=m: self.hooks.lockin_start(m), primary=m is None) for label, m in
                             (("Lock in", None), ("1 hour", 60), ("2 hours", 120))]
        self.lock_end = button("Unlock", self.hooks.lockin_end)
        add_row(b, self.lock_state, *self.lock_buttons, self.lock_end)

        b.addWidget(text("Blocked sites while locked in", "label"))
        self.block_list = self._sublist(b)
        self.block_input = QLineEdit()
        self.block_input.setPlaceholderText("e.g. www.instagram.com")
        self.block_input.returnPressed.connect(self._add_blocked)
        self.block_add = button("Block", self._add_blocked)
        add_row(b, self.block_input, self.block_add, stretch=0)
        self.block_err = self._error(b)
        self.lock_music = self._check("Block music while locked in (stops it and won’t let it play)", "lockin_block_music")
        self.lock_intro = self._check("Play a full-screen animation when I lock in", "lockin_intro")
        b.addWidget(self.lock_music)
        b.addWidget(self.lock_intro)
        self.lock_anim = QComboBox()
        for key, fx in EFFECTS.items():
            self.lock_anim.addItem(fx.name, key)
        self.lock_anim.setCurrentIndex(max(0, self.lock_anim.findData(self.s.get("lockin_animation"))))
        self.lock_anim.currentIndexChanged.connect(
            lambda _i: self.s.set("lockin_animation", self.lock_anim.currentData()))
        self.lock_preview = button("Preview", self.hooks.lockin_preview)
        add_row(b, text("Animation"), self.lock_anim, self.lock_preview)

        b.addWidget(text("Quick-access bar (shown only while locked in)", "label"))
        self.quick_list = self._sublist(b)
        self.quick_name = QLineEdit()
        self.quick_name.setPlaceholderText("Name, e.g. Docs")
        self.quick_url = QLineEdit()
        self.quick_url.setPlaceholderText("docs.google.com")
        self.quick_url.returnPressed.connect(self._add_quick)
        self.quick_add = button("Add", self._add_quick)
        add_row(b, self.quick_name, self.quick_url, self.quick_add, stretch=1)
        self.quick_err = self._error(b)

    # ------------------------------------------------------------ builders for options
    def _check(self, label: str, key: str) -> QCheckBox:
        cb = QCheckBox(label)
        cb.setChecked(bool(self.s.get(key)))
        cb.toggled.connect(lambda on: self.s.set(key, on))
        return cb

    @staticmethod
    def _sublist(v: QVBoxLayout) -> QVBoxLayout:
        lay = QVBoxLayout()
        lay.setSpacing(8)
        v.addLayout(lay)
        return lay

    @staticmethod
    def _error(v: QVBoxLayout) -> QLabel:
        lbl = text("", "error", wrap=True)
        lbl.hide()
        v.addWidget(lbl)
        return lbl

    # -------------------------------------------------- app launcher / DND / dictation
    def _add_app(self) -> None:
        start = os.path.expandvars(r"%ProgramData%\Microsoft\Windows\Start Menu\Programs") if sys.platform == "win32" else str(paths.data_dir())
        path, _ = QFileDialog.getOpenFileName(self, "Choose a program or shortcut", start,
                                              "Programs and shortcuts (*.exe *.lnk *.appref-ms)")
        if not path:
            return
        name = self.app_name.text().strip() or Path(path).stem
        err = applist.validate_entry(name, path)
        entries = list(self.s.get("approved_apps") or [])
        if not err and any(e.get("name", "").lower() == name.lower() for e in entries):
            err = f"You already have an app called {name}."
        if err:
            return self._err(self.app_err, err)
        entries.append({"name": name, "path": path})
        self.s.set("approved_apps", entries)
        self.app_name.clear()
        self.app_err.hide()
        self.refresh()

    def _remove_app(self, name: str) -> None:
        self.s.set("approved_apps", [e for e in (self.s.get("approved_apps") or []) if e.get("name") != name])
        self.refresh()

    def _set_dnd(self, minutes) -> None:
        if minutes == 0:
            self.s.set("dnd_until", "")
        elif minutes is None:
            self.s.set("dnd_until", "on")
        else:
            self.s.set("dnd_until", (now_local() + timedelta(minutes=minutes)).replace(microsecond=0).isoformat())
        self.hooks.dnd_changed()
        self.refresh()

    def _add_blocked(self) -> None:
        from emerus.focus.siteblock import normalize_site

        host = normalize_site(self.block_input.text())
        if not host:
            return self._err(self.block_err, "Type a website like instagram.com.")
        sites = list(self.s.get("lockin_blocked_sites") or [])
        if host not in sites:
            sites.append(host)
            self.s.set("lockin_blocked_sites", sites)
        self.block_input.clear()
        self.block_err.hide()
        self.hooks.lockin_sites_changed()
        self.refresh()

    def _remove_blocked(self, host: str) -> None:
        self.s.set("lockin_blocked_sites", [h for h in (self.s.get("lockin_blocked_sites") or []) if h != host])
        self.hooks.lockin_sites_changed()
        self.refresh()

    def _add_quick(self) -> None:
        from urllib.parse import urlparse

        from emerus.focus.siteblock import is_blocked
        from emerus.ui.focus_bar import valid_quick_url

        url = valid_quick_url(self.quick_url.text())
        if not url:
            return self._err(self.quick_err, "Type a web address like docs.google.com.")
        host = urlparse(url).hostname or ""
        if is_blocked(host, list(self.s.get("lockin_blocked_sites") or [])):
            return self._err(self.quick_err, "That site is on your blocked list.")
        name = self.quick_name.text().strip()[:24] or host.split(".")[-2].capitalize()
        sites = list(self.s.get("lockin_quick_sites") or [])
        if len(sites) >= 10:
            return self._err(self.quick_err, "The bar holds up to 10 sites.")
        sites.append({"name": name, "url": url})
        self.s.set("lockin_quick_sites", sites)
        self.quick_name.clear()
        self.quick_url.clear()
        self.quick_err.hide()
        self.hooks.lockin_sites_changed()
        self.refresh()

    def _remove_quick(self, i: int) -> None:
        sites = list(self.s.get("lockin_quick_sites") or [])
        if 0 <= i < len(sites):
            sites.pop(i)
            self.s.set("lockin_quick_sites", sites)
        self.hooks.lockin_sites_changed()
        self.refresh()

    def _add_dict_folder(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Choose a folder Emerus may save notes into")
        if not path:
            return
        folders = list(self.s.get("dictation_folders") or [])
        if path not in folders:
            folders.append(path)
            self.s.set("dictation_folders", folders)
        self.refresh()

    def _remove_dict_folder(self, f: str) -> None:
        self.s.set("dictation_folders", [x for x in (self.s.get("dictation_folders") or []) if x != f])
        self.refresh()

    def _refresh_feature_lists(self, now: datetime) -> None:
        on = bool(self.s.get("feature_app_launcher"))
        clear_layout(self.apps_list)
        for a in applist.load(self.s.get("approved_apps")):
            self.apps_list.addWidget(item_row(a.name, app_detail(a.path), lambda n=a.name: self._remove_app(n)))
        if not self.s.get("approved_apps"):
            self._empty(self.apps_list, "No apps yet. Find the ones you use most, or type a name and choose the program.")
        self.used_find.setEnabled(on and not self._finding_apps)
        self.app_name.setEnabled(on)
        self.app_pick.setEnabled(on)

        d_on = bool(self.s.get("feature_dnd"))
        active = dnd_active(self.s.get, now)
        self.dnd_state.setText(dnd_status(self.s.get, now) if active else "Off")
        for b in self.dnd_buttons:
            b.setEnabled(d_on)
        self.dnd_off.setEnabled(active)
        self.dnd_urgent.setEnabled(d_on)
        self.side_dnd.setVisible(active)
        self.side_dnd.setText(dnd_status(self.s.get, now))

        l_on = bool(self.s.get("feature_lockin"))
        locked = lockin_active(self.s.get, now)
        self.lock_state.setText(lockin_status(self.s.get, now) if locked else "Off")
        for b in self.lock_buttons:
            b.setEnabled(l_on and not locked)
        self.lock_end.setEnabled(locked)
        for w in (self.block_input, self.block_add, self.lock_music, self.lock_intro, self.lock_anim,
                  self.quick_name, self.quick_url, self.quick_add):
            w.setEnabled(l_on)
        clear_layout(self.block_list)
        for h in self.s.get("lockin_blocked_sites") or []:
            self.block_list.addWidget(item_row(h, "and its subdomains", lambda h=h: self._remove_blocked(h)))
        if not self.s.get("lockin_blocked_sites"):
            self._empty(self.block_list, "Nothing blocked yet.")
        clear_layout(self.quick_list)
        for i, q in enumerate(self.s.get("lockin_quick_sites") or []):
            self.quick_list.addWidget(item_row(q.get("name", ""), q.get("url", ""), lambda i=i: self._remove_quick(i)))
        if not self.s.get("lockin_quick_sites"):
            self._empty(self.quick_list, "No quick-access sites yet.")
        self.side_lock.setVisible(locked)
        self.side_lock.setText(lockin_status(self.s.get, now))

        t_on = bool(self.s.get("feature_dictation"))
        clear_layout(self.dict_folders)
        for f in self.s.get("dictation_folders") or []:
            from emerus.assistant.dictation import folder_label

            self.dict_folders.addWidget(item_row(f"Say “in {folder_label(f)}”", os.path.expanduser(f),
                                                 lambda f=f: self._remove_dict_folder(f)))
        if not self.s.get("dictation_folders"):
            self._empty(self.dict_folders, "No folders. Voice saving is off; the Save button still works.")
        self.dict_add.setEnabled(t_on)
        self.dict_open.setEnabled(t_on)

    def _save_alerts(self) -> None:
        self.s.set("deadline_alerts", [k for k, cb in self.alert_boxes.items() if cb.isChecked()])

    # ------------------------------------------------------------- Settings
    def _page_settings(self, v: QVBoxLayout) -> None:
        self._header(v, "Settings", "Manage how Emerus listens and appears on your desktop.")
        v = self._sublist(v)
        v.setSpacing(16)

        c, cv = self._settings_card("Voice")
        self.cfg_wake = QComboBox()
        self.cfg_wake.setEditable(True)
        self.cfg_wake.setEnabled(not paths.INSTALLED)  # it has only one, see audio/wakeword.py
        words = (("Hey Emerus / Emerus", "hey_emerus"), ("Hey Jarvis", "hey_jarvis"), ("Alexa", "alexa"), ("Hey Mycroft", "hey_mycroft"))
        for label, key in words[:1] if paths.INSTALLED else words:
            self.cfg_wake.addItem(label, key)
        cur = self.s.get("wake_word")
        i = self.cfg_wake.findData(cur)
        self.cfg_wake.setCurrentIndex(i) if i >= 0 else self.cfg_wake.setEditText(cur)
        self.cfg_wake.lineEdit().setCursorPosition(0)
        self.cfg_wake.activated.connect(lambda _i: self._save_wake())
        self.cfg_wake.lineEdit().editingFinished.connect(self._save_wake)
        self.note_wake = setting_row(cv, "Wake word", "Phrase used to start listening.", self.cfg_wake, width=FIELD_W)
        self.cfg_mic = QComboBox()
        self.cfg_mic.addItem("System default", None)
        try:
            import sounddevice as sd

            for idx, d in enumerate(sd.query_devices()):
                if d.get("max_input_channels", 0) > 0:
                    self.cfg_mic.addItem(d["name"], idx)
        except Exception:
            pass
        j = self.cfg_mic.findData(self.s.get("input_device"))
        if j >= 0:
            self.cfg_mic.setCurrentIndex(j)
        self.cfg_mic.activated.connect(lambda _i: self._save_voice(
            "input_device", self.cfg_mic.currentData(), self.note_mic))
        self.note_mic = setting_row(cv, "Microphone", "Input device for voice requests.", self.cfg_mic, width=FIELD_W)
        self.cfg_names = QLineEdit(", ".join(people.clean(self.s.get("my_names"))))
        self.cfg_names.setPlaceholderText("Asha Rao, Kabir")
        self.cfg_names.setAccessibleName("Names to spell your way")
        self.cfg_names.editingFinished.connect(self._save_names)
        setting_row(cv, "Names to spell your way", "People you talk about, most used first, with commas between them.", self.cfg_names, width=FIELD_W)
        self.cfg_model = QLineEdit(self.s.get("ollama_model"))
        self.cfg_model.editingFinished.connect(self._save_model)
        self.note_model = setting_row(cv, "Ollama model", "Local model used for assistant replies.", self.cfg_model,
                                      width=FIELD_W)
        v.addWidget(c)

        c, cv = self._settings_card("Popup")
        self.cfg_quiet = QSpinBox()
        self.cfg_quiet.setRange(3, 120)
        self.cfg_quiet.setSuffix(" seconds")
        self.cfg_quiet.setValue(int(self.s.get("conversation_seconds")))
        self.cfg_quiet.valueChanged.connect(lambda n: self.s.set("conversation_seconds", n))
        setting_row(cv, "Hide when quiet", "", self.cfg_quiet, width=FIELD_W)
        self.cfg_hotkey = QLineEdit(self.s.get("hotkey"))
        self.cfg_hotkey.editingFinished.connect(self._save_hotkey)
        self.note_hotkey = setting_row(cv, "Shortcut", "Opens the popup from anywhere.", self.cfg_hotkey, width=FIELD_W)
        setting_row(cv, "Shortcut also starts listening", "Push to talk.", self._switch("hotkey_push_to_talk"))
        setting_row(cv, "Start hidden in the tray", "", self._switch("start_hidden"))
        v.addWidget(c)

        c, cv = self._settings_card("Screen recording")
        setting_row(cv, "Laptop sound", "Record what your laptop plays.", self._switch("record_laptop_sound"))
        setting_row(cv, "Microphone sound", "Record your voice too. You can change both during a recording, on the black pill.", self._switch("record_mic"))
        v.addWidget(c)

        c, cv = self._settings_card("Appearance")
        self.cfg_outline = QComboBox()
        for name, color in OUTLINE_PRESETS.items():
            self.cfg_outline.addItem(name, color)
        self.cfg_outline.addItem("Custom…", "")
        self.cfg_outline.activated.connect(lambda _i: self._pick_outline())
        self.note_outline = setting_row(cv, "Outline color", "", self.cfg_outline, width=FIELD_W)
        self._show_outline()
        v.addWidget(c)

        c, cv = self._settings_card("Music")
        self.note_music = setting_row(cv, "Music folder", " ", button("Choose folder", self._pick_music, width=120))
        self._show_music()
        v.addWidget(c)

    def _save_names(self) -> None:
        names = people.clean(self.cfg_names.text().split(","))
        self.s.set("my_names", names)
        self.cfg_names.setText(", ".join(names))

    @staticmethod
    def _settings_card(title: str) -> tuple[QFrame, QVBoxLayout]:
        c, cv = card(title, spacing=8)
        cv.setContentsMargins(16, 12, 16, 12)
        return c, cv

    @staticmethod
    def _note(lbl: QLabel, message: str, error: bool = False) -> None:
        """The line under a setting: what it does, that it was saved, or what's wrong."""
        lbl.setText(message)
        lbl.setStyleSheet(f"color: {STATE_COLORS['Error']};" if error else "")
        lbl.show()

    def _save_voice(self, key: str, value, note: QLabel) -> None:
        if value != self.s.get(key):
            self.s.set(key, value)
            self._note(note, "Saved. Restart Emerus to use it.")

    def _save_wake(self) -> None:
        typed = self.cfg_wake.currentText().strip()
        i = self.cfg_wake.findText(typed)
        value = self.cfg_wake.itemData(i) if i >= 0 else typed
        if value:
            self._save_voice("wake_word", value, self.note_wake)

    def _save_model(self) -> None:
        model = self.cfg_model.text().strip()
        if not model or "cloud" in model.lower():
            return self._note(self.note_model, "Pick a local model. Cloud models send requests off this PC.", True)
        self._note(self.note_model, "Local model used for assistant replies.")
        self._save_voice("ollama_model", model, self.note_model)

    def _save_hotkey(self) -> None:
        hk = self.cfg_hotkey.text().strip()
        try:
            parse_hotkey(hk)
        except ValueError as e:
            return self._note(self.note_hotkey, str(e), True)
        if hk != self.s.get("hotkey"):
            self.s.set("hotkey", hk)
            self.hooks.settings_saved()
        self._note(self.note_hotkey, "Opens the popup from anywhere.")

    def _set_outline(self, color: str) -> None:
        self.s.set("outline_color", color)
        self.hooks.outline_changed(color)
        self._show_outline()

    def _pick_outline(self) -> None:
        color = self.cfg_outline.currentData()
        if not color:
            from PySide6.QtWidgets import QColorDialog

            c = QColorDialog.getColor(QColor(self.s.get("outline_color")), self, "Outline color")
            color = c.name() if c.isValid() else ""
        if color:
            self._set_outline(color)
        else:
            self._show_outline()

    def _show_outline(self) -> None:
        cur = str(self.s.get("outline_color")).lower()
        i = self.cfg_outline.findData(cur)
        self.cfg_outline.setCurrentIndex(i if i >= 0 else self.cfg_outline.count() - 1)
        self._note(self.note_outline, "The thin line around windows and cards."
                   + (f" Now {cur}." if i < 0 else ""))

    def _pick_music(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Choose your music folder",
                                             self.s.get("music_folder") or os.path.expanduser("~"))
        if d:
            self.s.set("music_folder", d)
            self._show_music()
            self.hooks.settings_saved()

    def _show_music(self) -> None:
        folder = self.s.get("music_folder")
        self._note(self.note_music, (f"{folder}. " if folder else "") + "Emerus reads audio only from this folder.")

    # -------------------------------------------------------------- Privacy
    def _page_privacy(self, v: QVBoxLayout) -> None:
        self._header(v, "Privacy", "Manage microphone access and how Emerus uses your data.")
        c, cv = card("Microphone and network", spacing=8)
        self.priv_mic = Toggle(True)
        self.priv_mic.toggled.connect(self.hooks.mic_access)
        setting_row(cv, "Microphone access", "Allow Emerus to listen when voice activation is enabled.", self.priv_mic)
        self.net_label = setting_row(cv, "Network access", " ", text("Off", "muted"))
        v.addWidget(c)

        c, cv = card("Local data", spacing=8)
        setting_row(cv, "Conversation history", "Audio, transcripts and conversations are never stored.",
                    text("Not kept", "muted"))
        for name, caption, slot in (
            ("Reminders", "Saved on this PC. Finished ones are removed after a day.",
             lambda: self._confirm_delete("reminders", self.db.delete_all_reminders)),
            ("Deadlines", "Saved on this PC, if you use the deadline tracker.",
             lambda: self._confirm_delete("deadlines", self.db.delete_all_deadlines)),
            ("Daily checklist", "Your tasks, and which ones you did each day.",
             lambda: self._confirm_delete("daily tasks", self.db.delete_all_checklist)),
            ("Focus history", "Start, end and length of focus sessions. Nothing else.",
             lambda: self._confirm_delete("focus sessions", self.db.delete_all_focus_sessions)),
            ("Search index", "A list of the files in the folders you chose, if file search is on.", self._delete_index),
        ):
            setting_row(cv, name, caption, button("Delete", slot, width=120))
        path = setting_row(cv, "Data folder", str(paths.db_path()), button("Open folder", self._open_data, width=120))
        path.setTextInteractionFlags(Qt.TextSelectableByMouse)
        v.addWidget(c)

        c, cv = card("Windows permissions")
        cv.addWidget(text("You can also manage microphone access for Emerus in Windows Settings.", "muted", wrap=True))
        v.addWidget(c)

    def _delete_index(self) -> None:
        if QMessageBox.question(self, "Delete search index",
                                "Delete the file search index? Your files aren't touched. If file search is on, "
                                "the index is built again later.") == QMessageBox.Yes:
            self.hooks.delete_search_index()
            self.refresh()

    def _open_data(self) -> None:
        if sys.platform == "win32":
            os.startfile(str(paths.data_dir()))  # Emerus's own data folder only

    def _confirm_delete(self, what: str, fn) -> None:
        if QMessageBox.question(self, f"Delete all {what}", f"Delete every saved {what[:-1]}? This can't be undone.") == QMessageBox.Yes:
            n = fn()
            QMessageBox.information(self, "Deleted", f"Deleted {n} {what}.")
            self.refresh()

    # ------------------------------------------------------------- helpers
    def _dt_edit(self, days: int = 0, hour: int | None = None, minute: int = 0) -> QDateTimeEdit:
        e = QDateTimeEdit()
        e.setCalendarPopup(True)
        e.setDisplayFormat("ddd d MMM, h:mm AP")
        start = now_local() + timedelta(days=days, hours=0 if hour is not None else 1)
        if hour is not None:
            start = start.replace(hour=hour, minute=minute)
        else:
            start = start.replace(minute=0)
        e.setDateTime(QDateTime(start.date(), QTime(start.hour, start.minute)))
        e.setMinimumWidth(200)
        return e

    @staticmethod
    def _to_dt(e: QDateTimeEdit) -> datetime:
        q = e.dateTime()
        d, t = q.date(), q.time()
        return datetime(d.year(), d.month(), d.day(), t.hour(), t.minute()).astimezone()

    def _add_reminder(self) -> None:
        try:
            text = clean_text(self.rem_text.text(), 200)
        except ValidationError as e:
            return self._err(self.rem_err, str(e))
        if not text:
            return self._err(self.rem_err, "Type what to be reminded about.")
        due = self._to_dt(self.rem_when)
        if due <= now_local():
            return self._err(self.rem_err, "That time is in the past.")
        rule = self.rem_repeat.currentData() or ""
        if rule == "weekly":
            rule = f"days:{due.weekday()}"
        if rule and due.weekday() not in recurrence.rule_days(rule):
            # e.g. "every weekday" picked with a Saturday date: start on the next matching day.
            due = recurrence.next_occurrence(rule, due.timetz().replace(tzinfo=None), due)
        self.db.add_reminder(text, due, repeat=rule)
        self.rem_text.clear()
        self.rem_repeat.setCurrentIndex(0)
        self.rem_err.hide()
        self.refresh()

    def _add_deadline(self) -> None:
        try:
            title = clean_text(self.dl_title.text(), 200)
        except ValidationError as e:
            return self._err(self.dl_err, str(e))
        if not title:
            return self._err(self.dl_err, "Type what the deadline is for.")
        due = self._to_dt(self.dl_when)
        now = now_local()
        if due <= now:
            return self._err(self.dl_err, "That time is in the past.")
        labels = list(self.s.get("deadline_alerts") or [])
        self.db.add_deadline(title, due, initial_alerts_sent(due, now, labels))
        self.dl_title.clear()
        self.dl_err.hide()
        self.refresh()

    @staticmethod
    def _err(lbl: QLabel, text: str) -> None:
        lbl.setText(text)
        lbl.show()

    @staticmethod
    def _empty(lay: QVBoxLayout, value: str) -> None:
        lay.addWidget(text(value, "caption", wrap=True))

    # ------------------------------------------------------------- refresh
    def _sync_features(self) -> None:
        for key, tg in self.switches.items():
            set_switch(tg, bool(self.s.get(key)))
        on, brief = bool(self.s.get("feature_deadlines")), bool(self.s.get("feature_daily_brief"))
        for cb in self.alert_boxes.values():
            cb.setEnabled(on)
        self.brief_time.setEnabled(brief)
        self.brief_speak.setEnabled(brief)
        self.switches["widget_deadlines"].setEnabled(on)
        self.switches["widget_today"].setEnabled(brief)

    def _snapshot(self) -> tuple:
        """Everything the pages show, so an unchanged page isn't rebuilt."""
        idx, srv, mgr = self.hooks.search, self.hooks.handoff, self.hooks.plugins
        return (
            now_local().strftime("%Y-%m-%d %H:%M"), repr(self.s.as_dict()),
            repr(self.db.pending_reminders()), repr(self.db.pending_deadlines()), repr(self.db.checklist(now_local().date())),
            repr([(p.file, p.status, p.error) for p in mgr.plugins]) if mgr is not None else "",
            (idx.building, idx.last_built) if idx is not None else None,
            (srv.running, srv.last_seen) if srv is not None else None,
            len(netguard.blocked_attempts()), self._calendar_host(), getattr(self.hooks.calendar, "problem", ""),
        )

    def _second(self) -> None:
        if not self.isVisible():
            return
        self._tick_timer(now_local())
        self._seconds += 1
        if self._seconds % 5 == 0 and self._snapshot() != self._seen:
            self.refresh()

    def refresh(self) -> None:
        now = now_local()
        self._seen = self._snapshot()
        self._sync_features()
        self._refresh_home(now)
        self._refresh_checklist()
        self._refresh_list("reminder", now)
        self._refresh_list("deadline", now)
        self._refresh_feature_lists(now)
        self._refresh_extras(now)
        self._refresh_calendar()
        self._refresh_mail()
        self._refresh_control()
        self._tick_timer(now)

        blocked = netguard.blocked_attempts()
        phone = bool(self.hooks.handoff is not None and getattr(self.hooks.handoff, "running", False))
        online = self._calendar_host()
        mail = self._mail_online()
        self.side_net.setText("Online for calendar and email" if online and mail else "Online to send email only" if mail else
                              "Online for your calendar only" if online else
                              "Network off · Phone on Wi-Fi" if phone else "Network off · On this PC")
        self.net_label.setText(
            (f"On for your calendar{' and to send emails you said yes to' if mail else ' only'}: Emerus connects to {online}"
             f"{' and smtp.gmail.com' if mail else ''} and nowhere else online. Turn it off under Features. "
             if online else
             "On only while an email you said yes to is sent: Emerus connects to smtp.gmail.com and nowhere else online. "
             if mail else
             "Off: Emerus data stays on this PC. It only connects to programs on this PC (Ollama at 127.0.0.1). ")
            + (f"It has blocked {plural(len(blocked), 'outbound attempt')} this session." if blocked
               else "No other outbound connections have been attempted this session." if online
               else "No outbound connections have been attempted this session.")
            + (" Phone handoff is on: Emerus answers your phone's page on your local network only, "
               "and sends it alert text." if phone else "")
        )

    def _refresh_home(self, now: datetime) -> None:
        self.home_date.setText(f"{now.strftime('%A, %B')} {now.day}")
        midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
        today = self.db.reminders_between(now - timedelta(minutes=1), midnight + timedelta(days=1))
        self.sum_reminders.set(plural(len(today), "reminder"),
                               f"Next at {clock(today[0].due_at)}" if today else "Nothing left today")
        tracking = bool(self.s.get("feature_deadlines"))
        soon = [d for d in self.db.pending_deadlines() if d.due_at < now + timedelta(days=7)] if tracking else []
        if soon:
            due = when(soon[0].due_at, now).replace(" · ", ", ")
            detail = "Next " + (due[0].lower() + due[1:] if due.startswith("To") else due)  # today, tomorrow
        else:
            detail = "Nothing due this week" if tracking else "The tracker is off"
        self.sum_deadlines.set(plural(len(soon), "deadline") if tracking else "Deadlines", detail)
        minutes = sum(f.minutes for f in self.db.focus_sessions_between(midnight, midnight + timedelta(days=1)))
        self.sum_focus.set(f"{self._short_minutes(minutes)} focused", "Today’s focus time")

        clear_layout(self.home_next)
        items = [("reminder", r) for r in self.db.pending_reminders()[:5]] + [("deadline", d) for d in soon[:5]]
        items.sort(key=lambda x: x[1].due_at)
        for kind, item in items[:5]:
            self.home_next.addWidget(self._list_row(kind, item, now, prefix=f"{kind.capitalize()} · "))
        if not items:
            self._empty(self.home_next, "Nothing coming up. Say “remind me to…” or add something under Reminders.")

    # ---------------------------------------------------- live assistant state
    def set_state(self, state: str, detail: str = "") -> None:
        self._state = state
        if detail:
            self._detail = detail
        self.home_mascot.set_state(state)
        self.home_detail.setText(self._detail)
        self.side_state.set_state(state)
        self.home_talk.setEnabled(state != "Paused")

    def set_mic(self, on: bool) -> None:
        self._mic = on
        self._render_mic()

    def set_paused(self, paused: bool) -> None:
        self._paused = paused
        self._render_mic()

    def _render_mic(self) -> None:
        if self._paused:
            icon, color, label, tip = "mic-off", TEXT, "", "The microphone is off. Click to turn it on."
        elif self._mic:
            icon, color, label, tip = "mic", TEXT, "Mic on", "The microphone is on. Click to turn it off."
        else:
            icon, color, label, tip = "mic", SECONDARY, "Mic closed", "The microphone is closed right now."
        set_icon(self.home_mic, icon, color)
        set_property(self.home_mic, "active", bool(self._mic and not self._paused))
        self.home_mic.setToolTip(tip)
        self.home_mic.setAccessibleName(tip)
        self.side_mic.setText(label)  # when it's off, the status next to it already says so
        set_switch(self.priv_mic, not self._paused)

    def show_reply(self, reply: str) -> None:
        self.home_reply.setText(reply)
        self.home_reply.show()
        QTimer.singleShot(45_000, self.home_reply.hide)  # never stored
        self.refresh()

    def closeEvent(self, e):  # noqa: N802
        # Closing the window (its X button) keeps Emerus running in the tray.
        # Non-spontaneous closes come from Quit, which must be allowed through.
        if not e.spontaneous():
            return super().closeEvent(e)
        e.ignore()
        self.hide()


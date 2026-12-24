"""Window parts for routines, file search, the focus timer and stats, plugins and phone handoff.

Mixed into MainWindow (emerus/ui/main_window.py) and built from the same pieces (widgets.py).
"""

from __future__ import annotations

import os
import sys
from datetime import datetime, timedelta

from PySide6.QtCore import QRectF, QSize, Qt, QTime
from PySide6.QtGui import QColor, QFont, QPainter
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QSpinBox,
    QTimeEdit,
    QVBoxLayout,
    QWidget,
)

from emerus.assistant import pomodoro, recurrence, routines
from emerus.storage.db import now_local
from emerus.ui.theme import CONTROL, SECONDARY, TEXT
from emerus.ui.widgets import (
    FeatureCard, add_row, button, card, clear_layout, divider, item_row, setting_row, text,
)

REPEAT_CHOICES = [("Doesn't repeat", ""), ("Every day", "daily"), ("Every weekday", "weekdays"),
                  ("Every weekend day", "weekends"), ("Every week on that day", "weekly")]
DAY_CHOICES = [("Every day", "daily"), ("Weekdays", "weekdays"), ("Weekends", "weekends")] + \
              [(f"{d.capitalize()}s", f"days:{i}") for i, d in enumerate(recurrence.WEEKDAYS)]


class FocusChart(QWidget):
    """Seven bars, Monday to Sunday: minutes of focus per day. Today's bar is white."""

    BAR_H, LABEL_W, GAP = 112, 39, 16

    def __init__(self):
        super().__init__()
        self.minutes = [0] * 7
        self.today = -1
        self.setFixedHeight(136)
        self.setMouseTracking(True)

    def sizeHint(self):  # noqa: N802
        return QSize(520, 136)

    def set_data(self, minutes: list[int], today: int) -> None:
        self.minutes, self.today = list(minutes), today
        self.setAccessibleName("Focus this week: " + ", ".join(
            f"{day.capitalize()} {pomodoro.fmt_minutes(m)}" for day, m in zip(recurrence.WEEKDAYS, self.minutes)))
        self.update()

    def top_of_scale(self) -> int:
        """60 minutes, or the next full hour when a day has more."""
        return max(60, -(-max(self.minutes) // 60) * 60)

    def _slot(self) -> float:
        return (self.width() - self.LABEL_W - self.GAP) / 7

    def mouseMoveEvent(self, e):  # noqa: N802
        i = int((e.position().x() - self.LABEL_W - self.GAP) // self._slot())
        self.setToolTip(f"{recurrence.WEEKDAYS[i].capitalize()}: {pomodoro.fmt_minutes(self.minutes[i])}"
                        if 0 <= i < 7 else "")

    def paintEvent(self, _e):  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        f = QFont(self.font())
        f.setPixelSize(12)
        p.setFont(f)
        top = self.top_of_scale()
        p.setPen(QColor(SECONDARY))
        for value, y in ((top, 0), (top // 2, self.BAR_H // 2 - 8), (0, self.BAR_H - 16)):
            p.drawText(QRectF(0, y, self.LABEL_W + self.GAP, 16), Qt.AlignLeft | Qt.AlignVCenter, f"{value} min")
        slot = self._slot()
        for i, m in enumerate(self.minutes):
            x = self.LABEL_W + self.GAP + i * slot
            track = QRectF(x + (slot - 32) / 2, 0, 32, self.BAR_H)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(CONTROL))
            p.drawRoundedRect(track, 8, 8)
            if m:
                h = max(4.0, self.BAR_H * m / top)
                p.setBrush(QColor(TEXT if i == self.today else SECONDARY))
                r = min(8.0, h / 2)
                p.drawRoundedRect(QRectF(track.x(), self.BAR_H - h, 32, h), r, r)
            f.setWeight(QFont.DemiBold if i == self.today else QFont.Normal)
            p.setFont(f)
            p.setPen(QColor(TEXT if i == self.today else SECONDARY))
            p.drawText(QRectF(x, 120, slot, 16), Qt.AlignCenter, recurrence.WEEKDAYS[i][:3].capitalize())
        p.end()


class QrView(QWidget):
    """Draws a QR code for the phone link (needs the optional `qrcode` package)."""

    def __init__(self):
        super().__init__()
        self.matrix: list[list[bool]] = []
        self.setFixedSize(176, 176)

    def set_text(self, text: str) -> bool:
        try:
            import qrcode  # optional

            qr = qrcode.QRCode(border=2, error_correction=qrcode.constants.ERROR_CORRECT_M)
            qr.add_data(text)
            qr.make(fit=True)
            self.matrix = qr.get_matrix()
        except Exception:
            self.matrix = []
        self.setVisible(bool(self.matrix))
        self.update()
        return bool(self.matrix)

    def paintEvent(self, _e):  # noqa: N802
        if not self.matrix:
            return
        p = QPainter(self)
        n = len(self.matrix)
        cell = min(self.width(), self.height()) / n
        p.fillRect(self.rect(), QColor("#ffffff"))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#000000"))
        for y, row in enumerate(self.matrix):
            for x, on in enumerate(row):
                if on:
                    p.drawRect(QRectF(x * cell, y * cell, cell + 0.5, cell + 0.5))
        p.end()


class ExtrasMixin:
    @staticmethod
    def _short_minutes(m: int) -> str:
        """45 min, 1 hr, 1 hr 15 min"""
        h, r = divmod(int(m), 60)
        return " ".join([f"{h} hr"] * bool(h) + [f"{r} min"] * bool(r or not h))

    def _feature(self, icon: str, title: str, caption: str, key: str) -> FeatureCard:
        """A card on the Features page."""
        c = FeatureCard(icon, title, caption, self._switch(key))
        self.features.addWidget(c)
        self.feature_switches.append((title, key, c.switch))  # the right-click menu lists them too
        return c

    # ================================================================= Focus page
    def _page_focus(self, v: QVBoxLayout) -> None:
        self._header(v, "Focus", "Set a timer and review your focus time.")
        self.pomo_state = text("", "caption")
        c, cv = card("Focus session", right=self.pomo_state)
        row = QHBoxLayout()
        row.setSpacing(8)
        col = QVBoxLayout()
        col.setSpacing(4)
        self.pomo_time, self.pomo_note = text("", "h1"), text("", "caption")
        col.addWidget(self.pomo_time)
        col.addWidget(self.pomo_note)
        row.addLayout(col, 1)
        self.pomo_stop = button("Stop", lambda: self.hooks.submit_text("stop the pomodoro"), width=96)
        self.pomo_skip = button("Skip to next", lambda: self.hooks.submit_text("skip the pomodoro phase"), width=120)
        self.pomo_start = button("Start focus", self._start_focus, primary=True, width=120)
        for b in (self.pomo_stop, self.pomo_skip, self.pomo_start):
            row.addWidget(b)
        cv.addLayout(row)
        cv.addWidget(divider())
        rows = self._sublist(cv)
        self.pomo_spins: dict[str, QSpinBox] = {}
        for key, label, lo, hi in (("pomodoro_work", "Session length", 5, 180), ("pomodoro_short", "Short break", 1, 60),
                                   ("pomodoro_long", "Long break", 1, 90), ("pomodoro_rounds", "Sessions", 1, 12)):
            sp = QSpinBox()
            sp.setRange(lo, hi)
            sp.setValue(int(self.s.get(key)))
            sp.setSuffix("" if key == "pomodoro_rounds" else " minutes")
            sp.valueChanged.connect(lambda val, k=key: (self.s.set(k, int(val)), self._tick_timer(now_local())))
            self.pomo_spins[key] = sp
            setting_row(rows, label, "After every fourth session." if key == "pomodoro_long" else "", sp, width=160)
        self.pomo_lock = self._switch("pomodoro_lockin")
        setting_row(rows, "Lock in while focusing", "Needs lock-in mode under Features.", self.pomo_lock)
        v.addWidget(c)

        self.focus_range = text("", "caption")
        c, cv = card("Weekly focus", right=self.focus_range)
        self.focus_total = text("", "body")
        cv.addWidget(self.focus_total)
        self.focus_chart = FocusChart()
        cv.addWidget(self.focus_chart)
        self.focus_text = text("", "caption", wrap=True)
        cv.addWidget(self.focus_text)
        cv.addWidget(divider())
        rows = self._sublist(cv)
        self.pomo_report = self._switch("focus_weekly_report")
        setting_row(rows, "Weekly report", "A summary of your focus time on Monday mornings.", self.pomo_report)
        setting_row(rows, "Focus timer", "You can also say “start a pomodoro” or “focus stats”.",
                    self._switch("feature_pomodoro"))
        v.addWidget(c)

    def _start_focus(self) -> None:
        if not self.s.get("feature_pomodoro"):  # pressing Start is asking for the timer
            self.s.set("feature_pomodoro", True)
            self.refresh()
        self.hooks.submit_text("start a pomodoro")

    def _tick_timer(self, now: datetime) -> None:
        """The countdown on the Focus page and in the sidebar."""
        running = pomodoro.active(self.s.get)
        if running:
            st = pomodoro.state(self.s.get)
            end = pomodoro.ends_at(st)
            secs = max(0, int((end - now).total_seconds())) if end else 0
            self.pomo_time.setText(f"{secs // 60}:{secs % 60:02d}")
            self.pomo_state.setText(pomodoro.PHASE_NAMES.get(st["phase"], ""))
            self.pomo_note.setText(f"Session {st['round']} of {st['rounds']}"
                                   + (f" · Until {end.strftime('%I:%M %p').lstrip('0')}" if end else ""))
            self.side_pomo.setText(pomodoro.short_status(self.s.get, now))
        else:
            work, n = int(self.s.get("pomodoro_work")), int(self.s.get("pomodoro_rounds"))
            self.pomo_time.setText(f"{work}:00")
            self.pomo_state.setText("Ready to start")
            self.pomo_note.setText(f"{'One session' if n == 1 else f'{n} sessions'} · {work} minutes"
                                   + ("" if n == 1 else " each"))
        self.side_pomo.setVisible(running)
        self.pomo_start.setVisible(not running)
        self.pomo_skip.setVisible(running)
        self.pomo_stop.setVisible(running)

    def _refresh_focus(self, now: datetime) -> None:
        self.pomo_report.setEnabled(bool(self.s.get("feature_pomodoro")))
        ws = pomodoro.week_stats(self.db, now)
        prev = pomodoro.week_stats(self.db, now, 1)
        end = ws.start + timedelta(days=6)
        self.focus_range.setText(f"{ws.start.strftime('%b')} {ws.start.day}–"
                                 + (f"{end.strftime('%b')} " if end.month != ws.start.month else "") + str(end.day))
        self.focus_total.setText(f"{self._short_minutes(ws.total)} so far this week" if ws.total
                                 else "No focus time yet this week")
        self.focus_chart.set_data(ws.per_day, now.weekday())
        bits = [f"{ws.sessions} session{'s' if ws.sessions != 1 else ''}",
                f"{ws.pomodoros} with the timer"]
        if prev.total:
            bits.append(f"Last week {self._short_minutes(prev.total)}")
        self.focus_text.setText(" · ".join(bits))
        self.focus_text.setVisible(bool(ws.sessions or prev.total))

    # ============================================================ Features cards
    def _features_extra(self) -> None:
        # ---- routines
        b = self._feature("features", "Routines", "One phrase, several steps. Say “start work mode”.",
                          "feature_routines").body("Steps use Emerus’s built-in phrases, one per line.")
        self.routine_list = self._sublist(b)
        self.routine_name = QLineEdit()
        self.routine_name.setPlaceholderText("Name, e.g. work mode")
        b.addWidget(self.routine_name)
        self.routine_steps = QPlainTextEdit()
        self.routine_steps.setPlaceholderText("One step per line, as you'd say it:\nopen vs code\n"
                                              "lock in for 50 minutes\nplay lofi")
        self.routine_steps.setTabChangesFocus(True)
        self.routine_steps.setFixedHeight(96)
        b.addWidget(self.routine_steps)
        self.routine_sched = QCheckBox("Also run it automatically at")
        self.routine_time = QTimeEdit(QTime(8, 30))
        self.routine_time.setDisplayFormat("h:mm AP")
        self.routine_time.setButtonSymbols(QTimeEdit.NoButtons)
        self.routine_days = QComboBox()
        for label, rule in DAY_CHOICES:
            self.routine_days.addItem(label, rule)
        self.routine_days.setCurrentIndex(1)
        self.routine_add = button("Save routine", self._add_routine, primary=True)
        add_row(b, self.routine_sched, self.routine_time, self.routine_days).addWidget(self.routine_add)
        self.routine_err = self._error(b)

        # ---- file search
        b = self._feature("search", "File and notes search", "Say “find my physics notes from last week”.",
                          "feature_file_search").body(
            "Emerus keeps a small index of the folders below, on this PC only, and can open what it finds.")
        self.search_folders = self._sublist(b)
        self.search_add = button("Add folder…", self._add_search_folder)
        self.search_rebuild = button("Update index now", lambda: self.hooks.reindex(True))
        self.search_status = text("", "caption")
        add_row(b, self.search_add, self.search_rebuild, self.search_status)
        self.search_box = QLineEdit()
        self.search_box.setPlaceholderText("Try it: physics notes from last week")
        self.search_box.returnPressed.connect(self._try_search)
        self.search_go = button("Search", self._try_search)
        add_row(b, self.search_box, self.search_go, stretch=0)
        self.search_results = self._sublist(b)

        self._feature("folder", "File sorting", "Say “clean up my downloads”. It shows what would move and waits for your yes. "
                      "“Put them back” undoes it.", "feature_file_sorting")

        # ---- plugins
        b = self._feature("code", "Plugins", "Small Python files that teach Emerus new phrases.",
                          "feature_plugins").body(
            "Each one runs with the same access as Emerus, so approve only files you wrote or have read. "
            "A changed file needs approving again.")
        self.plugin_list = self._sublist(b)
        self.plugin_open = button("Open plugins folder", self._open_plugins)
        self.plugin_examples = button("Add example plugins", self._add_example_plugins)
        self.plugin_reload = button("Reload", self._reload_plugins)
        add_row(b, self.plugin_open, self.plugin_examples, self.plugin_reload)

        # ---- phone handoff (hidden for now, see emerus/handoff.py AVAILABLE)
        from emerus import handoff as handoff_mod

        if not handoff_mod.AVAILABLE:
            return
        b = self._feature("phone", "Phone handoff", "Show reminders and alerts on your phone, over your own Wi-Fi.",
                          "feature_phone_handoff").body(
            "No cloud and no app: open the link below on your phone and keep the page open. "
            "Not encrypted, so use it on a home network you trust.")
        row = QHBoxLayout()
        row.setSpacing(16)
        self.qr = QrView()
        self.qr.hide()
        row.addWidget(self.qr, 0, Qt.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(8)
        self.handoff_status = text("Off", "chip")
        col.addWidget(self.handoff_status, 0, Qt.AlignLeft)
        self.handoff_url = text("", "body", wrap=True)
        self.handoff_url.setTextFormat(Qt.RichText)
        self.handoff_url.setTextInteractionFlags(Qt.TextSelectableByMouse)
        col.addWidget(self.handoff_url)
        col.addWidget(text("The first time, Windows may ask whether Emerus can use private networks. "
                           "Allow private networks only.", "caption", wrap=True))
        self.handoff_boxes = {}
        for key, label in (("reminders", "Reminders"), ("deadlines", "Deadlines"), ("pomodoro", "Pomodoro"),
                           ("brief", "Daily brief")):
            cb = QCheckBox(label)
            cb.setChecked(bool((self.s.get("handoff_events") or {}).get(key)))
            cb.toggled.connect(self._save_handoff_events)
            self.handoff_boxes[key] = cb
        add_row(col, *self.handoff_boxes.values())
        self.handoff_test = button("Send a test", lambda: self.hooks.handoff_test())
        self.handoff_new = button("New link", self._new_handoff_link)
        self.handoff_new.setToolTip("Makes a new secret link. The old one stops working.")
        add_row(col, self.handoff_test, self.handoff_new)
        row.addLayout(col, 1)
        b.addLayout(row)

    def _reload_plugins(self) -> None:
        if self.hooks.plugins is not None:
            self.hooks.plugins.scan()
        self.refresh()

    # ----------------------------------------------------------- actions
    def _add_routine(self) -> None:
        existing = routines.load(self.s.get("routines"))
        steps = [s for s in self.routine_steps.toPlainText().splitlines() if s.strip()]
        t = self.routine_time.time().toString("HH:mm") if self.routine_sched.isChecked() else ""
        days = self.routine_days.currentData() if t else ""
        pm = (lambda text: self.hooks.plugins.match(text)) if self.hooks.plugins else (lambda _t: None)
        err = routines.validate(self.routine_name.text(), steps, existing, t, days, plugin_match=pm)
        if err:
            return self._err(self.routine_err, err)
        existing.append({"name": routines.clean_name(self.routine_name.text()), "steps": steps,
                         "time": t, "days": days, "last_run": ""})
        self.s.set("routines", existing)
        self.routine_name.clear()
        self.routine_steps.clear()
        self.routine_err.hide()
        self.refresh()

    def _remove_routine(self, name: str) -> None:
        self.s.set("routines", [r for r in routines.load(self.s.get("routines")) if r["name"] != name])
        self.refresh()

    def _add_search_folder(self) -> None:
        from PySide6.QtWidgets import QFileDialog

        path = QFileDialog.getExistingDirectory(self, "Choose a folder Emerus may search")
        if not path:
            return
        folders = list(self.s.get("search_folders") or [])
        if path not in folders:
            folders.append(path)
            self.s.set("search_folders", folders)
        self.hooks.reindex(True)
        self.refresh()

    def _remove_search_folder(self, f: str) -> None:
        self.s.set("search_folders", [x for x in (self.s.get("search_folders") or []) if x != f])
        self.hooks.reindex(True)
        self.refresh()

    def _try_search(self) -> None:
        from emerus.assistant import filesearch

        clear_layout(self.search_results)
        idx = self.hooks.search
        query = self.search_box.text().strip()
        if not query or idx is None:
            return
        now = now_local()
        folders = list(self.s.get("search_folders") or [])
        hits = idx.search(filesearch.parse_query(query, now), folders, limit=8)
        roots = filesearch.approved_roots(folders)
        for h in hits:
            show = button("Show in folder", lambda p=h.path: self._open_found(p, True))
            openers = [] if filesearch.can_open(h.path, folders) else \
                [button("Open", lambda p=h.path: self._open_found(p, False))]
            self.search_results.addWidget(item_row(
                h.name, f"{filesearch.folder_label(h.folder, roots)} · Edited {filesearch.when_label(h.mtime, now)}",
                None, *openers, show))
        if not hits:
            self._empty(self.search_results, "Nothing found." + (" The index is still being built." if idx.building else ""))

    def _open_found(self, path: str, reveal: bool) -> None:
        from pathlib import Path

        from emerus.assistant import filesearch

        folders = list(self.s.get("search_folders") or [])
        if reveal:
            if not filesearch.inside(Path(path), filesearch.approved_roots(folders)):
                return
        elif filesearch.can_open(path, folders):
            return
        try:
            filesearch.open_file(path, reveal)
        except OSError as e:
            QMessageBox.warning(self, "Emerus", f"Couldn't open it: {e}")

    def _open_plugins(self) -> None:
        if self.hooks.plugins is None:
            return
        folder = str(self.hooks.plugins.folder)
        if sys.platform == "win32":
            os.startfile(folder)  # Emerus's own plugins folder only
        else:
            QMessageBox.information(self, "Plugins folder", folder)

    def _add_example_plugins(self) -> None:
        if self.hooks.plugins is None:
            return
        n = self.hooks.plugins.install_examples()
        QMessageBox.information(self, "Example plugins",
                                f"Added {n} example plugin{'s' if n != 1 else ''}. Read them, then approve each one."
                                if n else "The example plugins are already in your plugins folder.")
        self.refresh()

    def _approve_plugin(self, info) -> None:
        msg = (f"Approve “{info.file}”?\n\nA plugin is Python code. It runs inside Emerus with the same access to "
               f"your files as Emerus. Approve it only if you wrote it or have read it.\n\n"
               f"Fingerprint (SHA-256): {info.sha256[:16]}…\nFile: {info.path}")
        if QMessageBox.question(self, "Approve plugin", msg) != QMessageBox.Yes:
            return
        err = self.hooks.plugins.approve(info.file)
        if err:
            QMessageBox.warning(self, "Plugin problem", f"Approved, but it didn't load: {err}")
        self.refresh()

    def _revoke_plugin(self, info) -> None:
        self.hooks.plugins.revoke(info.file)
        self.refresh()

    def _save_handoff_events(self) -> None:
        self.s.set("handoff_events", {k: cb.isChecked() for k, cb in self.handoff_boxes.items()})

    def _new_handoff_link(self) -> None:
        from emerus.handoff import new_token

        self.s.set("handoff_token", new_token())
        self.refresh()

    # ----------------------------------------------------------- refresh
    def _refresh_extras(self, now: datetime) -> None:
        self._refresh_focus(now)

        # routines
        r_on = bool(self.s.get("feature_routines"))
        clear_layout(self.routine_list)
        for r in routines.load(self.s.get("routines")):
            run = button("Run", lambda n=r["name"]: self.hooks.submit_text(f"run {n}"))
            run.setEnabled(r_on)
            self.routine_list.addWidget(item_row(r["name"].capitalize(), routines.describe(r),
                                                 lambda n=r["name"]: self._remove_routine(n), run))
        if not self.s.get("routines"):
            self._empty(self.routine_list, "No routines yet. Give one a name and a few steps below.")
        for w in (self.routine_name, self.routine_steps, self.routine_sched, self.routine_time,
                  self.routine_days, self.routine_add):
            w.setEnabled(r_on)

        # file search
        s_on = bool(self.s.get("feature_file_search"))
        clear_layout(self.search_folders)
        for f in self.s.get("search_folders") or []:
            self.search_folders.addWidget(item_row(os.path.expanduser(f), "and its subfolders",
                                                   lambda f=f: self._remove_search_folder(f)))
        if not self.s.get("search_folders"):
            self._empty(self.search_folders, "No folders. Add one to search it.")
        idx = self.hooks.search
        if not s_on:
            self.search_status.setText("Off. No index is kept.")
        elif idx is not None and idx.building:
            self.search_status.setText("Updating the index…")
        elif idx is not None and idx.last_built:
            self.search_status.setText(f"{idx.count:,} files indexed · Updated "
                                       f"{idx.last_built.strftime('%I:%M %p').lstrip('0')}, every 30 minutes")
        else:
            self.search_status.setText("The index will be built shortly.")
        for w in (self.search_add, self.search_rebuild, self.search_box, self.search_go):
            w.setEnabled(s_on)

        # plugins
        p_on = bool(self.s.get("feature_plugins"))
        clear_layout(self.plugin_list)
        mgr = self.hooks.plugins
        infos = mgr.plugins if mgr is not None else []
        names = {"approved": "Approved", "new": "Not approved", "changed": "Changed since you approved it",
                 "error": "Problem", "off": "Approved (plugins off)"}
        for info in infos:
            sub = f"{info.file}: {info.error}" if info.error else info.description or info.file
            if info.status in ("approved", "off", "error") and info.file in (self.s.get("approved_plugins") or {}):
                b = button("Revoke", lambda i=info: self._revoke_plugin(i))
            else:
                b = button("Approve…", lambda i=info: self._approve_plugin(i))
                b.setEnabled(p_on)
            self.plugin_list.addWidget(item_row(info.name or info.file, sub, None,
                                                text(names.get(info.status, info.status), "chip"), b))
        if not infos:
            self._empty(self.plugin_list, "No plugins yet. Add the examples, or put a .py file in the plugins folder.")
        for w in (self.plugin_examples, self.plugin_reload):
            w.setEnabled(p_on)

        if hasattr(self, "handoff_status"):
            self._refresh_handoff(now)

    def _refresh_handoff(self, now: datetime) -> None:
        h_on = bool(self.s.get("feature_phone_handoff"))
        srv = self.hooks.handoff
        if h_on and srv is not None and srv.running:
            urls = srv.urls()
            seen = srv.last_seen
            self.handoff_status.setText("Phone connected" if seen and (now - seen).total_seconds() < 30
                                        else "Waiting for your phone")
            if urls:
                shown = self.qr.set_text(urls[0])
                self.handoff_url.setText("On your phone, open:<br><b>" + "</b><br>or <b>".join(urls) + "</b>" + (
                    "" if shown else f"<br><span style='color:{SECONDARY}'>"
                                     "Install the optional qrcode package for a QR code.</span>"))
            else:
                self.handoff_url.setText("Couldn't find this PC's Wi-Fi address. Are you connected to a network?")
                self.qr.hide()
        else:
            err = srv.error if (srv is not None and h_on) else ""
            self.handoff_status.setText("Problem" if err else "Off")
            self.handoff_url.setText(err or "Switch it on to get a link for your phone.")
            self.qr.hide()
        for w in list(self.handoff_boxes.values()) + [self.handoff_test, self.handoff_new]:
            w.setEnabled(h_on)

"""The Calendar card on the Features page: link, unlink, and what the link shares."""

from __future__ import annotations

import threading

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QLineEdit, QMessageBox

from emerus.calendar.events import CalendarError
from emerus.calendar.remote import HOST
from emerus.ui.widgets import add_row, button, text

class _Done(QObject):
    done = Signal(str)  # "" or what went wrong


class CalendarMixin:
    def _feature_calendar(self) -> None:
        b = self._feature("deadlines", "Calendar", "Say “what’s on my calendar tomorrow” or “what’s my next meeting”.",
                          "feature_calendar").body(
            "The one feature that goes online. Emerus can read your Google Calendar but never change it, "
            "and it connects only after you link it here.")
        self.cal_state = text("", "label", wrap=True)
        self.cal_unlink = button("Unlink", self._unlink_calendar)
        add_row(b, self.cal_state, self.cal_unlink, stretch=0)
        self.cal_url = QLineEdit()
        self.cal_url.setEchoMode(QLineEdit.Password)
        self.cal_url.setPlaceholderText("Paste the secret address here")
        self.cal_go = button("Link…", self._link_calendar, primary=True)
        add_row(b, self.cal_url, self.cal_go, stretch=0)
        b.addWidget(text("On your computer, open Google Calendar, then Settings, your calendar, Integrate calendar. Copy “Secret "
                         "address in iCal format”. Anyone with that address can read your calendar, so paste it only here.",
                         "caption", wrap=True))
        self.cal_err = self._error(b)
        self._cal_done = _Done(self)
        self._cal_done.done.connect(self._calendar_linked)
        self._cal_busy = False

    def _calendar_problem(self, message: str) -> None:
        self.cal_err.setText(message)
        self.cal_err.setVisible(bool(message))

    def _link_calendar(self) -> None:
        cal, url = self.hooks.calendar, self.cal_url.text()
        if cal is None or self._cal_busy:
            return
        self._calendar_problem("")
        try:
            cal.check(url)
        except CalendarError as e:
            self._calendar_problem(str(e))
            return
        if QMessageBox.question(self, "Let Emerus go online for your calendar?",
                                f"Emerus will connect to {HOST} and nowhere else.\n\nIt sends only the secret address, to download "
                                "your calendar. Your voice is never sent.\n\nIt checks about every 10 minutes while Emerus is "
                                "running. Switching Calendar off stops that.") != QMessageBox.Yes:
            return
        self._cal_busy = True
        self.cal_go.setEnabled(False)
        self.cal_go.setText("Linking…")
        done = self._cal_done.done

        def run():
            try:
                cal.link(url)
                problem = ""
            except CalendarError as e:
                problem = str(e)
            except Exception as e:
                problem = f"Linking failed ({type(e).__name__})."
            done.emit(problem)  # back on the window's own thread

        threading.Thread(target=run, name="emerus-calendar-link", daemon=True).start()

    def _calendar_linked(self, problem: str) -> None:
        self._cal_busy = False
        self.cal_go.setEnabled(True)
        self.cal_go.setText("Link…")
        self._calendar_problem(problem)
        if not problem:
            self.cal_url.clear()
        self.refresh()

    def _unlink_calendar(self) -> None:
        if self.hooks.calendar is not None:
            self.hooks.calendar.unlink()
            self.refresh()

    def _calendar_host(self) -> str:
        """The host Emerus may contact for your calendar, or "" while it's offline."""
        return self.hooks.calendar.host() if self.hooks.calendar is not None else ""

    def _refresh_calendar(self) -> None:
        cal = self.hooks.calendar
        linked = cal is not None and cal.linked()
        if not linked:
            state = "Not linked. Emerus stays offline."
        elif not cal.on():
            state = "Linked, but switched off. Emerus stays offline."
        else:
            state = cal.problem or "Linked, read only"
        self.cal_state.setText(state)
        self.cal_unlink.setVisible(linked)

"""The "Find my most-used apps" part of the app launcher card (see assistant/usedapps.py)."""

from __future__ import annotations

import logging
import threading

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QVBoxLayout

from emerus.assistant import apps as applist
from emerus.assistant import usedapps
from emerus.ui.widgets import add_row, button, clear_layout, item_row

log = logging.getLogger("emerus.app_list")


def app_detail(path: str) -> str:
    return "From the Start menu" if path.startswith(applist.APPS_FOLDER) else path


class _Found(QObject):
    done = Signal(object)  # the suggestions, or None if Windows' list couldn't be read


class AppListMixin:
    _finding_apps = False

    def _most_used_controls(self, b: QVBoxLayout) -> None:
        self._suggested: list[usedapps.Suggestion] = []
        self._found = _Found(self)
        self._found.done.connect(self._show_most_used)
        self.used_find = button("Find my most-used apps", self._find_most_used)
        self.used_all = button("Add all", self._add_all_used, primary=True)
        self.used_all.hide()
        add_row(b, self.used_find, self.used_all)
        self.used_note = self._error(b)
        self.used_note.setObjectName("muted")
        self.used_list = self._sublist(b)

    def _find_most_used(self) -> None:
        """Reading the Start menu takes a few seconds, so it happens off the window's thread."""
        self._finding_apps = True
        self.used_find.setEnabled(False)
        self._note_used("Looking at the apps you use…")
        have, found = applist.load(self.s.get("approved_apps")), self._found

        def look():
            try:
                got = usedapps.most_used(have)
            except Exception:
                log.exception("Couldn't read the most-used apps")
                got = None
            try:
                found.done.emit(got)
            except RuntimeError:
                pass  # the window closed meanwhile

        threading.Thread(target=look, daemon=True).start()

    def _note_used(self, said: str) -> None:
        self.used_note.setText(said)
        self.used_note.setVisible(bool(said))

    def _show_most_used(self, found) -> None:
        self._finding_apps = False
        self._suggested = list(found or [])
        self._note_used("Windows’ list of the apps you use couldn’t be read." if found is None else
                        "" if found else "Nothing new to add from the last 30 days.")
        self._list_suggested()
        self.refresh()

    def _list_suggested(self) -> None:
        clear_layout(self.used_list)
        for s in self._suggested:
            self.used_list.addWidget(item_row(s.app.name, s.detail, None, button("Add", lambda s=s: self._add_used([s]))))
        self.used_all.setVisible(len(self._suggested) > 1)

    def _add_all_used(self) -> None:
        self._add_used(list(self._suggested))

    def _add_used(self, chosen: list[usedapps.Suggestion]) -> None:
        entries = list(self.s.get("approved_apps") or [])
        failed = []
        for s in chosen:
            if err := applist.validate_entry(s.app.name, s.app.path):
                failed.append(f"{s.app.name}: {err}")
            elif not any(e.get("name", "").lower() == s.app.name.lower() for e in entries):
                entries.append({"name": s.app.name, "path": s.app.path})
        self.s.set("approved_apps", entries)
        self._suggested = [s for s in self._suggested if s not in chosen]
        self._note_used(" ".join(failed))
        self._list_suggested()
        self.refresh()

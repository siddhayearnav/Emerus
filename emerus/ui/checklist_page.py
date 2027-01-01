"""The Checklist page: the same tasks every day, unchecked again each morning."""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QFrame, QHBoxLayout, QLineEdit, QProgressBar, QVBoxLayout

from emerus.assistant import checklist
from emerus.assistant.actions import ValidationError, clean_text
from emerus.storage.db import ChecklistTask, now_local
from emerus.ui.widgets import ElidedLabel, add_row, button, card, icon_button, set_property, set_tip, text

ALREADY = "That's already on your checklist."


class TaskRow(QFrame):
    """One task: a checkbox, its name, and buttons to rename and remove it. Clicking anywhere on it checks it off."""

    def __init__(self, task: ChecklistTask, toggle: Callable[[bool], None], rename: Callable[[str], bool], remove: Callable[[], None]):
        super().__init__()
        self.setObjectName("row")
        self.setCursor(Qt.PointingHandCursor)
        self._rename = rename
        h = QHBoxLayout(self)
        h.setContentsMargins(12, 5, 7, 5)
        h.setSpacing(8)
        self.box = QCheckBox()
        self.box.clicked.connect(toggle)
        self.title = ElidedLabel("", "task")
        self.field = QLineEdit()
        self.field.setAccessibleName("Task name")
        self.field.returnPressed.connect(self.finish_edit)
        self.field.hide()
        self.edit = icon_button("edit", "", self.start_edit)
        self.save = icon_button("check", "Save the name", self.finish_edit)
        self.save.hide()
        self.remove = icon_button("close", "", remove)
        h.addWidget(self.box)
        h.addWidget(self.title, 1)
        h.addWidget(self.field, 1)
        for b in (self.edit, self.save, self.remove):
            h.addWidget(b)
        self.show_task(task)

    def show_task(self, task: ChecklistTask) -> None:
        self.box.setChecked(task.done)
        set_property(self.title, "done", task.done)
        if self.title.text() != task.title:
            self.title.setText(task.title)
            set_tip(self.title, task.title)
            self.box.setAccessibleName(task.title)
            for b, what in ((self.edit, "Rename"), (self.remove, "Remove")):
                set_tip(b, f"{what} {task.title}")
                b.setAccessibleName(f"{what} {task.title}")

    def editing(self) -> bool:
        return not self.field.isHidden()

    def _show_field(self, on: bool) -> None:
        for w, shown in ((self.field, on), (self.save, on), (self.title, not on), (self.edit, not on)):
            w.setVisible(shown)

    def start_edit(self) -> None:
        self.field.setText(self.title.text())
        self._show_field(True)
        self.field.setFocus()
        self.field.selectAll()

    def finish_edit(self) -> None:
        if self._rename(self.field.text()):
            self._show_field(False)

    def cancel_edit(self) -> None:
        self._show_field(False)
        self._rename(self.title.text())  # the name it has: clears the error and shows what changed meanwhile

    def keyPressEvent(self, e):  # noqa: N802
        if e.key() == Qt.Key_Escape and self.editing():
            return self.cancel_edit()
        super().keyPressEvent(e)

    def mouseReleaseEvent(self, e):  # noqa: N802
        if e.button() == Qt.LeftButton and not self.editing() and self.rect().contains(e.position().toPoint()):
            self.box.click()


class ChecklistMixin:
    def _page_checklist(self, v: QVBoxLayout) -> None:
        self._header(v, "Daily Checklist", "The same tasks every day. They start unchecked each morning.")
        c, cv = card(spacing=12)
        self.check_count, self.check_left = text("", "h2"), text("", "muted")
        row = add_row(cv, self.check_count)
        row.addWidget(self.check_left)
        self.check_bar = QProgressBar()
        self.check_bar.setTextVisible(False)
        self.check_bar.setAccessibleName("Done today, in percent")
        cv.addWidget(self.check_bar)
        v.addWidget(c)

        c, cv = card(spacing=8)
        self.check_input = QLineEdit()
        self.check_input.setPlaceholderText("Add a task, e.g. Go to the gym")
        self.check_input.setAccessibleName("New task")
        self.check_input.returnPressed.connect(self._add_task)
        self.check_add = button("Add", self._add_task, primary=True, width=80)
        add_row(cv, self.check_input, self.check_add, stretch=0)
        self.check_err = self._error(cv)
        self.check_list = self._sublist(cv)
        self.check_rows: dict[int, TaskRow] = {}
        cv.addWidget(text("Or just say: “add reading to my checklist”, “mark gym as completed” or "
                          "“what’s left on my checklist?”", "caption", wrap=True))
        v.addWidget(c)

    def _task_name(self, typed: str) -> str:
        """The name, or "" after saying what's wrong with it."""
        try:
            name = clean_text(typed, checklist.MAX_TITLE)
        except ValidationError as e:
            self._err(self.check_err, str(e).capitalize() + ".")
            return ""
        if not name:
            self._err(self.check_err, "Type a name for the task.")
        return name

    def _add_task(self) -> None:
        name = self._task_name(self.check_input.text())
        if not name:
            return
        if self.db.add_checklist_task(name) is None:
            return self._err(self.check_err, ALREADY)
        self.check_input.clear()
        self.check_err.hide()
        self._checklist_changed()

    def _toggle_task(self, tid: int, on: bool) -> None:
        self.db.set_checklist_done(tid, now_local().date(), on)
        self._checklist_changed()

    def _rename_task(self, tid: int, typed: str) -> bool:
        name = self._task_name(typed)
        if not name:
            return False
        if not self.db.rename_checklist_task(tid, name):
            self._err(self.check_err, ALREADY)
            return False
        self.check_err.hide()
        self._checklist_changed()
        return True

    def _remove_task(self, tid: int) -> None:
        self.db.remove_checklist_task(tid)
        self.check_err.hide()
        self._checklist_changed()

    def _checklist_changed(self) -> None:
        self.refresh()
        self.hooks.checklist_changed()  # the widget

    def _refresh_checklist(self) -> None:
        tasks = self.db.checklist(now_local().date())
        done, total, percent = checklist.progress(tasks)
        self.check_count.setText(f"{done}/{total} completed")
        left = total - done
        self.check_left.setText(f"{percent}% · " + (f"{left} task{'' if left == 1 else 's'} left" if left else "All done for today!") if total else "No tasks yet")
        self.check_bar.setValue(percent)
        # Rows are kept, so the keyboard focus and a name you're typing stay where they are.
        for tid in self.check_rows.keys() - {t.id for t in tasks}:
            row = self.check_rows.pop(tid)
            row.hide()
            self.check_list.removeWidget(row)
            row.deleteLater()
        for t in tasks:
            if t.id in self.check_rows:
                self.check_rows[t.id].show_task(t)
                continue
            self.check_rows[t.id] = row = TaskRow(t, lambda on, i=t.id: self._toggle_task(i, on), lambda name, i=t.id: self._rename_task(i, name),
                                                  lambda i=t.id: self._remove_task(i))
            self.check_list.addWidget(row)

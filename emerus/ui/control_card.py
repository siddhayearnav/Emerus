"""The "Use other apps" card on the Features page: allowed apps and your details for forms."""

from __future__ import annotations

import re

from PySide6.QtWidgets import QLineEdit

from emerus.control import forms
from emerus.ui.widgets import add_row, button, clear_layout, item_row, text


class ControlCardMixin:
    def _feature_control(self) -> None:
        b = self._feature("arrow", "Use other apps", "Say “click Reply”, “type hello”, “scroll down” or “fill in this form”.",
                          "feature_control").body(
            "Emerus asks before it uses an app for the first time, and before it sends, deletes, buys or submits. "
            "It never touches games, password boxes or command windows.")
        b.addWidget(text("Apps it may use", "label"))
        self.control_list = self._sublist(b)
        b.addWidget(text("Your details for forms", "label"))
        b.addWidget(text("Kept only on this PC. Leave out anything you don’t want filled in.", "caption", wrap=True))
        saved = self.s.get("my_details") or {}
        self.detail_fields: dict[str, QLineEdit] = {}
        shown = forms.DETAILS[-1:] + forms.DETAILS[:-1]  # the full name first
        for i in range(0, len(shown), 2):
            pair = []
            for key, title, _ in shown[i:i + 2]:
                field = QLineEdit(str(saved.get(key, "")))
                field.setPlaceholderText(title)
                field.setAccessibleName(title)
                field.setMaxLength(200)
                field.editingFinished.connect(self._save_details)
                self.detail_fields[key] = field
                pair.append(field)
            row = add_row(b, *pair, stretch=0)
            for n in range(len(pair)):
                row.setStretch(n, 1)
        b.addWidget(text("Your own saved info", "label"))
        b.addWidget(text("Anything else forms ask you for. Emerus fills it in where the box has that name, and asks first where it’s only close.",
                         "caption", wrap=True))
        self.info_list = self._sublist(b)
        self.info_label, self.info_value = QLineEdit(), QLineEdit()
        for field, hint, most in ((self.info_label, "What forms call it, e.g. GitHub", 120), (self.info_value, "What to put there", 1000)):
            field.setPlaceholderText(hint)
            field.setAccessibleName(hint)
            field.setMaxLength(most)
            field.returnPressed.connect(self._add_info)
        self.info_add = button("Save", self._add_info)
        row = add_row(b, self.info_label, self.info_value, self.info_add, stretch=1)
        row.setStretch(0, 1)
        self.info_err = self._error(b)

    def _save_details(self) -> None:
        self.s.set("my_details", {k: f.text().strip() for k, f in self.detail_fields.items() if f.text().strip()})

    def _add_info(self) -> None:
        label, value = (re.sub(r"\s+", " ", f.text()).strip() for f in (self.info_label, self.info_value))
        kept = [x for x in self.s.get("my_info") or [] if x["label"].lower() != label.lower()]  # the same name again changes it
        why = "Fill in both boxes." if not (label and value) else forms.why_not(label, value) or \
            (f"That’s the most Emerus keeps ({forms.MOST_INFO})." if len(kept) >= forms.MOST_INFO else "")
        self.info_err.setText(why)
        self.info_err.setVisible(bool(why))
        if why:
            return
        self.s.set("my_info", [*kept, {"label": label, "value": value}])
        self.info_label.clear()
        self.info_value.clear()
        self.info_label.setFocus()
        self._refresh_control()

    def _forget_info(self, label: str) -> None:
        self.s.set("my_info", [x for x in self.s.get("my_info") or [] if x["label"] != label])
        self._refresh_control()

    def _forget_app(self, exe: str) -> None:
        self.s.set("control_apps", [a for a in self.s.get("control_apps") or [] if a.get("exe") != exe])
        self._refresh_control()

    def _refresh_control(self) -> None:
        clear_layout(self.control_list)
        apps = self.s.get("control_apps") or []
        for a in apps:
            self.control_list.addWidget(item_row(a.get("name", a["exe"]), "Emerus may click, type and read here",
                                                 lambda e=a["exe"]: self._forget_app(e)))
        if not apps:
            self._empty(self.control_list, "None yet. Emerus asks the first time you use it in an app.")
        clear_layout(self.info_list)
        for x in self.s.get("my_info") or []:
            self.info_list.addWidget(item_row(x["label"], x["value"], lambda n=x["label"]: self._forget_info(n)))

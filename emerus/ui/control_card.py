"""The "Use other apps" card on the Features page: allowed apps and your details for forms."""

from __future__ import annotations

from PySide6.QtWidgets import QLineEdit

from emerus.control import forms
from emerus.ui.widgets import add_row, clear_layout, item_row, text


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

    def _save_details(self) -> None:
        self.s.set("my_details", {k: f.text().strip() for k, f in self.detail_fields.items() if f.text().strip()})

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

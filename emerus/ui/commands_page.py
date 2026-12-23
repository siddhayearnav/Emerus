"""The Commands page: your own words for each mode and command."""

from __future__ import annotations

from PySide6.QtWidgets import QLabel, QLineEdit, QVBoxLayout

from emerus.assistant import myphrases
from emerus.ui.widgets import setting_row

PHRASE_W = 240


class CommandsMixin:
    def _page_commands(self, v: QVBoxLayout) -> None:
        self._header(v, "Commands", "Pick your own words for any mode or command. Say them after “Hey Emerus” or while "
                                    "the popup is open. The usual words keep working too.")
        v = self._sublist(v)
        v.setSpacing(16)
        c, cv = self._settings_card("Your phrases")
        setting_row(cv, "Also work without “Hey Emerus”",
                    "Say just “lock” and it happens. Leave this off if you use everyday words: Emerus could hear them in "
                    "normal talk. Commands that need more words, like play, still need “Hey Emerus”. "
                    "Works with the Hey Emerus wake word only.",
                    self._switch("phrases_without_wake"))
        v.addWidget(c)
        self.phrase_fields: dict[str, QLineEdit] = {}
        self.phrase_notes: dict[str, QLabel] = {}
        saved = myphrases.load(self.s.get("my_phrases"))
        for group in myphrases.GROUPS:
            c, cv = self._settings_card(group)
            for cmd in (x for x in myphrases.COMMANDS if x.group == group):
                field = QLineEdit(", ".join(saved.get(cmd.key, [])))
                field.setPlaceholderText("Your phrase")
                field.setAccessibleName(f"Your phrase for: {cmd.title}")
                field.setToolTip("Separate several phrases with commas. Leave it empty to use only the usual words.")
                field.editingFinished.connect(lambda k=cmd.key: self._save_phrase(k))
                self.phrase_fields[cmd.key] = field
                self.phrase_notes[cmd.key] = setting_row(cv, cmd.title, self._usual_words(cmd), field, width=PHRASE_W)
            v.addWidget(c)

    @staticmethod
    def _usual_words(cmd: myphrases.Command) -> str:
        return f"Usually “{cmd.do}{' ' + cmd.example if cmd.example else ''}”"

    def _save_phrase(self, key: str) -> None:
        field, note, cmd = self.phrase_fields[key], self.phrase_notes[key], myphrases.BY_KEY[key]
        phrases = myphrases.split(field.text())
        saved = myphrases.load(self.s.get("my_phrases"))
        error = myphrases.problem(key, phrases, saved)
        if error:
            return self._note(note, error, True)  # what you typed stays there to fix; the old phrase stays in use
        field.setText(", ".join(phrases))
        if phrases == saved.get(key, []):
            if note.styleSheet():  # an error that has been fixed
                self._note(note, self._usual_words(cmd))
            return
        saved[key] = phrases
        self.s.set("my_phrases", {k: p for k, p in saved.items() if p})
        if not phrases:
            return self._note(note, self._usual_words(cmd))
        say = f"{phrases[0]} {cmd.example}".strip()
        self._note(note, myphrases.warning(key, phrases) or f"Saved. Say “Hey Emerus, {say}”.")

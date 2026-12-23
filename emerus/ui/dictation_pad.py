"""Dictation pad: a notebook-style window that fills in as you talk.

The text lives only in this window and in memory. It is written to disk
only when you save it, either with the Save button (you pick the place) or
by voice ("save as ideas in documents"), which only writes into approved
folders after you confirm.
"""

from __future__ import annotations

from pathlib import Path
from typing import Callable

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QVBoxLayout,
    QWidget,
)

from emerus.ui.theme import CANVAS, STATE_COLORS, SURFACE, apply_css, controls_css, dark_title_bar, load_fonts
from emerus.ui.widgets import Mascot, StatusIndicator, button, card, divider, labels, text

COMMANDS = ["“new line”", "“new paragraph”", "“scratch that”", "“save as ideas in documents”", "“stop dictation”"]
IDLE = "Say “start dictation” or press Start."
LISTENING = "Listening. Talk whenever you’re ready."


def _pad_style() -> str:
    return f"""
    QWidget#pad {{ background: {CANVAS}; }}
    QPlainTextEdit#notebook {{ background: {SURFACE}; border: none; padding: 0; font-size: 16px; }}
    """


class DictationPad(QWidget):
    def __init__(self, start: Callable[[], None], stop: Callable[[], None],
                 set_text: Callable[[str], None], clear: Callable[[], None],
                 answer: Callable[[str], None] = lambda _t: None):
        super().__init__()
        self._start, self._stop, self._set_text, self._clear, self._answer = start, stop, set_text, clear, answer
        self._active = False
        self._dirty = False  # changed since the last save
        self._programmatic = False
        self.setObjectName("pad")
        self.setWindowTitle("Emerus · Dictation pad")
        self.resize(700, 600)
        apply_css(self, controls_css(load_fonts()) + _pad_style())
        v = QVBoxLayout(self)
        v.setContentsMargins(32, 32, 32, 24)
        v.setSpacing(16)

        # ---- header: title, what's going on, status
        top = QHBoxLayout()
        top.setSpacing(16)
        self.mascot = Mascot()
        self.mascot.set_state("Paused")
        top.addWidget(self.mascot)
        col, title, self.sub = labels("Dictation pad", IDLE)
        title.setObjectName("h1")
        self.sub.setObjectName("muted")
        top.addLayout(col, 1)
        self.status = StatusIndicator()
        self.status.hide()
        top.addWidget(self.status, 0, Qt.AlignTop)
        v.addLayout(top)

        # ---- the note
        self.count = text("0 words", "caption")
        self.book, bv = card("Unsaved note", right=self.count)
        self.tabname = self.book.findChild(QLabel, "h2")
        bv.addWidget(divider())
        self.edit = QPlainTextEdit()
        self.edit.setObjectName("notebook")
        self.edit.setPlaceholderText("Start talking. Your words show up here.\n\nYou can also type or fix things by hand.")
        self.edit.textChanged.connect(self._edited)
        bv.addWidget(self.edit, 1)
        v.addWidget(self.book, 1)

        # ---- banner: save question / saved
        self.banner = QFrame()
        self.banner.setObjectName("card")
        bh = QHBoxLayout(self.banner)
        bh.setContentsMargins(16, 12, 16, 12)
        bh.setSpacing(8)
        self.banner_dot = QLabel()
        self.banner_dot.setFixedSize(8, 8)
        bh.addWidget(self.banner_dot)
        self.banner_text = text("", "label", wrap=True)
        bh.addWidget(self.banner_text, 1)
        self.b_no = button("Cancel", lambda: self._answer("cancel"))
        self.b_yes = button("Yes, save", lambda: self._answer(self._yes_word), primary=True)
        bh.addWidget(self.b_no)
        bh.addWidget(self.b_yes)
        self.banner.hide()
        self._yes_word = "yes"
        v.addWidget(self.banner)

        v.addWidget(text("Say " + ", ".join(COMMANDS) + ".", "caption", wrap=True))

        # ---- buttons
        row = QHBoxLayout()
        row.setSpacing(8)
        self.toggle = button("Start dictation", lambda: self._stop() if self._active else self._start(),
                             primary=True, width=136)
        row.addWidget(self.toggle)
        row.addWidget(button("Save as…", self._save_dialog))
        row.addStretch(1)
        row.addWidget(button("Clear", self._confirm_clear))
        v.addLayout(row)
        v.addWidget(text("Only in memory until you save. Emerus keeps no other copy.", "caption"))

        self._push = QTimer(self)
        self._push.setSingleShot(True)
        self._push.setInterval(400)
        self._push.timeout.connect(lambda: self._set_text(self.edit.toPlainText()))

    def showEvent(self, e):  # noqa: N802
        super().showEvent(e)
        dark_title_bar(self)

    # ------------------------------------------------------------ from Emerus
    def set_active(self, on: bool) -> None:
        self._active = on
        self.toggle.setText("Stop dictation" if on else "Start dictation")
        self.status.setVisible(on)
        self.mascot.set_state("Listening" if on else "Paused")
        self.sub.setText(LISTENING if on else IDLE)
        if on:
            self.status.set_state("Listening")
        else:
            self.show_prompt("")

    def set_state(self, state: str, _detail: str = "") -> None:
        """Follow Emerus's state while dictating."""
        if not self._active:
            return
        self.status.set_state(state)
        self.mascot.set_state(state if state in ("Listening", "Processing", "Speaking", "Paused") else "Listening")
        self.sub.setText({"Processing": "Writing that down…", "Speaking": "Answering…",
                          "Paused": "The microphone is off. Turn it on in the Emerus bar."}.get(state, LISTENING))

    def set_text(self, text: str) -> None:
        if text == self.edit.toPlainText():
            return
        self._programmatic = True
        self.edit.setPlainText(text)
        cur = self.edit.textCursor()
        cur.movePosition(cur.MoveOperation.End)
        self.edit.setTextCursor(cur)
        self._programmatic = False
        self._dirty = bool(text)
        self._update_count()

    def show_prompt(self, question: str) -> None:
        """A spoken save question ("Save as …? Say yes") also gets buttons here."""
        if not question:
            if self.b_yes.isVisible():
                self.banner.hide()
            return
        replace = "already exists" in question
        self._yes_word = "replace" if replace else "yes"
        self.b_yes.setText("Replace it" if replace else "Yes, save")
        self.b_yes.show()
        self.b_no.show()
        self.banner_text.setText(question)
        self._banner_color("Processing")
        self.banner.show()

    def _banner_color(self, state: str) -> None:
        self.banner_dot.setStyleSheet(f"background: {STATE_COLORS[state]}; border-radius: 4px;")

    def mark_saved(self, where: str) -> None:
        self._dirty = False
        self.tabname.setText(Path(where.replace("\\", "/")).name)
        self.b_yes.hide()
        self.b_no.hide()
        self.banner_text.setText(f"Saved to {where}")
        self._banner_color("Listening")
        self.banner.show()
        QTimer.singleShot(8000, lambda: self.banner.hide() if not self.b_yes.isVisible() else None)

    # ---------------------------------------------------------------- local
    def _update_count(self) -> None:
        n = len(self.edit.toPlainText().split())
        self.count.setText(f"{n} word" + ("" if n == 1 else "s"))

    def _edited(self) -> None:
        self._update_count()
        if self._programmatic:
            return
        self._dirty = True
        self._push.start()

    def _save_dialog(self) -> None:
        text = self.edit.toPlainText()
        if not text.strip():
            return
        start = str(Path.home() / "Documents" / "ideas.txt")
        path, _ = QFileDialog.getSaveFileName(self, "Save dictation", start, "Text files (*.txt)")
        if not path:
            return
        p = Path(path)
        if p.suffix.lower() != ".txt":
            p = p.with_name(p.name + ".txt")
        try:
            p.write_text(text + ("" if text.endswith("\n") else "\n"), encoding="utf-8")
        except OSError as e:
            QMessageBox.warning(self, "Couldn't save", str(e))
            return
        self.mark_saved(str(p))

    def _confirm_clear(self) -> None:
        if self.edit.toPlainText().strip() and QMessageBox.question(
                self, "Clear the pad", "Clear all the text? This can't be undone.") != QMessageBox.Yes:
            return
        self._programmatic = True
        self.edit.clear()
        self._programmatic = False
        self._dirty = False
        self.tabname.setText("Unsaved note")
        self.banner.hide()
        self._update_count()
        self._clear()

    def closeEvent(self, e):  # noqa: N802
        # Closing stops dictation (so the mic doesn't stay open) but keeps the text.
        if self._active:
            self._stop()
        if not e.spontaneous():  # Emerus is quitting
            return super().closeEvent(e)
        e.ignore()
        self.hide()

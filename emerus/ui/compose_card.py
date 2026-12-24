"""The card with the email or message you're dictating, in the bottom right corner.

It never takes the keyboard by itself, so you can go on typing in another window. Click into a
field to change it by hand. The draft lives only here and in memory.
"""

from __future__ import annotations

from typing import Callable, Optional

from PySide6.QtCore import QEvent, QPoint, Qt, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication, QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QVBoxLayout, QWidget

from emerus.ui.shark_cursor import AURA, SharkCursor, Step
from emerus.ui.theme import MIC_ON, SURFACE, apply_css, controls_css, load_fonts
from emerus.ui.widgets import button, clear_layout, icon_button, set_property, text

CLOSE_AFTER_MS = 4000  # "Sent." stays this long


class ComposeCard(QWidget):
    WIDTH = 420

    def __init__(self, do: Callable[..., None], guide: Optional[SharkCursor] = None):
        """`do(what, *args)` tells the voice thread: typed, send, cancel, park, resume.
        `guide` is the shark's fin, which shows each thing being filled in."""
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setWindowTitle("Emerus · Writing")
        self._do = do
        self.guide = guide
        self._goal: dict[str, str] = {}  # what each field holds once the fin is done typing
        self._d: dict = {"open": False}
        self._filling = False
        self._moved = False
        self._drag: Optional[QPoint] = None
        apply_css(self, controls_css(load_fonts()) + f"""
            QFrame#compose {{ background: {SURFACE}; border: 1px solid #3a3a3a; border-radius: 14px; }}
            QLabel#micdot {{ background: {MIC_ON}; border-radius: 4px; }}
            QLineEdit[aimed="true"], QPlainTextEdit[aimed="true"] {{ border-color: {AURA}; }}
            QLabel#asks {{ font-size: 14px; font-weight: 600; }}""")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        frame = QFrame()
        frame.setObjectName("compose")
        outer.addWidget(frame)
        v = QVBoxLayout(frame)
        v.setContentsMargins(18, 14, 18, 16)
        v.setSpacing(10)

        top = QHBoxLayout()
        top.setSpacing(8)
        self.dot = text("", "micdot")
        self.dot.setFixedSize(8, 8)
        self.title = text("New email", "h2")
        self.state = text("", "caption")
        top.addWidget(self.dot)
        top.addWidget(self.title)
        top.addWidget(self.state)
        top.addStretch(1)
        self.b_hide = icon_button("close", "Pause and keep the draft", lambda: self._do("park"))
        top.addWidget(self.b_hide)
        v.addLayout(top)

        self.rows: dict[str, tuple[QLabel, QLineEdit]] = {}
        for key, label in (("to", "To"), ("cc", "Cc"), ("bcc", "Bcc"), ("subject", "Subject")):
            row = QHBoxLayout()
            row.setSpacing(10)
            name = text(label, "caption")
            name.setFixedWidth(48)
            field = QLineEdit()
            field.setAccessibleName(label)
            field.editingFinished.connect(lambda k=key: self._typed(k))
            row.addWidget(name)
            row.addWidget(field, 1)
            v.addLayout(row)
            self.rows[key] = (name, field)
        files = QHBoxLayout()
        files.setSpacing(10)
        self.files_label = text("Files", "caption")
        self.files_label.setFixedWidth(48)
        self.files_label.setAlignment(Qt.AlignTop)
        self.files_list = QVBoxLayout()
        self.files_list.setSpacing(4)
        files.addWidget(self.files_label)
        files.addLayout(self.files_list, 1)
        v.addLayout(files)
        self._files: Optional[list[str]] = None
        self.body = QPlainTextEdit()
        self.body.setAccessibleName("Text")
        self.body.setPlaceholderText("Just talk. Your words show up here.")
        self.body.setFixedHeight(150)
        self.body.textChanged.connect(self._body_changed)
        v.addWidget(self.body)
        self.asks = text("", "asks", wrap=True)
        self.asks.setTextFormat(Qt.PlainText)
        v.addWidget(self.asks)

        foot = QHBoxLayout()
        foot.setSpacing(8)
        self.b_cancel = button("Throw away", lambda: self._do("cancel"))
        self.b_attach = button("Attach…", self._attach)
        self.b_mic = button("Pause", lambda: self._do("park" if self._d.get("listening") else "resume"))
        self.b_send = button("Send", self._send, primary=True, width=88)
        foot.addWidget(self.b_cancel)
        foot.addWidget(self.b_attach)
        foot.addStretch(1)
        foot.addWidget(self.b_mic)
        foot.addWidget(self.b_send)
        v.addLayout(foot)
        self.foot = (self.b_cancel, self.b_attach, self.b_mic, self.b_send, self.b_hide)

        for w in (*(f for _, f in self.rows.values()), self.body, self.body.viewport()):
            w.installEventFilter(self)
        self._push = QTimer(self)
        self._push.setSingleShot(True)
        self._push.setInterval(400)
        self._push.timeout.connect(self._push_body)
        self._bye = QTimer(self)
        self._bye.setSingleShot(True)
        self._bye.timeout.connect(self.hide)

    # ------------------------------------------------------------ from the voice thread
    def show_draft(self, d: dict) -> None:
        was, self._d = self._d, d
        if not d["open"]:
            self._push.stop()
            if not was.get("open"):
                return
            self._rush()
            self.asks.setText(d["note"])
            for w in self.foot:
                w.setEnabled(False)
            self.dot.hide()
            self.state.setText("")
            self._bye.start(CLOSE_AFTER_MS)
            return
        self._bye.stop()
        if not was.get("open"):  # a new one starts empty, not with the last one's text
            self._goal.clear()
            for key in (*self.rows, "body"):
                self._put(key, "")
        for w in self.foot:
            w.setEnabled(not d["busy"])
        mail = d["kind"] == "mail"
        self.title.setText("New email" if mail else f"{d['app']} message")
        self.state.setText("Sending" if d["busy"] else "Listening" if d["listening"] else "Paused, microphone off")
        self.dot.setVisible(d["listening"] and not d["busy"])
        self.b_mic.setText("Pause" if d["listening"] else "Continue")
        self.b_send.setText("Send" if d["can_send"] or not d["body"] else "Open in Gmail" if mail else "Copy text")
        self.b_send.setEnabled(not d["busy"] and bool(d["body"].strip()) and bool(d["to"] if mail else d["chat"]) and not d["need"])
        self.b_attach.setVisible(mail)
        self._show_files(d.get("files", []))
        self._filling = True
        values = {"to": ", ".join(d["to"]) if mail else d["chat"], "cc": ", ".join(d["cc"]), "bcc": ", ".join(d["bcc"]), "subject": d["subject"]}
        for key, (name, field) in self.rows.items():
            shown = key == "to" or mail and (key != "bcc" or bool(d["bcc"]))
            name.setVisible(shown)
            field.setVisible(shown)
            field.setReadOnly(not mail)
            if not field.hasFocus() or not field.isModified():
                self._fill(key, values[key], show=shown)
        if not self._push.isActive():
            self._fill("body", d["body"])
        self._filling = False
        self.asks.setText(d["note"])
        self.asks.setVisible(bool(d["note"]))
        if not self.isVisible():
            self.show()
        self._place()
        if self.guide is not None and self.guide.out:
            if d["busy"] and not was.get("busy"):
                self.guide.visit(Step(lambda: self._spot(self.b_send)))
            elif d["step"] == "review" and was.get("step") != "review" and self.b_send.isEnabled():
                self.guide.visit(Step(lambda: self._spot(self.b_send, resting=True), click=False))  # it waits for your yes

    def _show_files(self, names: list[str]) -> None:
        self.files_label.setVisible(bool(names))
        if names == self._files:
            return
        self._files = list(names)
        clear_layout(self.files_list)
        for i, name in enumerate(names):
            row = QHBoxLayout()
            row.setSpacing(6)
            label = text(name, "body", wrap=True)
            label.setTextFormat(Qt.PlainText)
            row.addWidget(label, 1)
            gone = icon_button("close", f"Remove {name}", lambda _=False, n=i: self._do("drop_file", n))
            row.addWidget(gone)
            self.files_list.addLayout(row)
            label.show()  # now, so the card's height counts them
            gone.show()

    def _attach(self) -> None:
        """Your own choice, so it can be a file from anywhere."""
        path, _ = QFileDialog.getOpenFileName(self, "Attach a file")
        if path and self._d.get("open"):
            self._do("attach", path)

    # ------------------------------------------------------------ the fin
    def _box(self, key: str) -> QWidget:
        return self.body if key == "body" else self.rows[key][1]

    def _shown(self, key: str) -> str:
        return self.body.toPlainText() if key == "body" else self.rows[key][1].text()

    def _put(self, key: str, value: str) -> None:
        if self._shown(key) == value:
            return
        was, self._filling = self._filling, True
        if key == "body":
            self.body.setPlainText(value)
            cur = self.body.textCursor()
            cur.movePosition(cur.MoveOperation.End)
            self.body.setTextCursor(cur)
            self.body.ensureCursorVisible()
        else:
            self.rows[key][1].setText(value)
        self._filling = was

    def _fill(self, key: str, value: str, show: bool = True) -> None:
        """Put a value in, or let the fin click there and type it."""
        typing = key in self._goal
        if value == (self._goal[key] if typing else self._shown(key)):
            return
        if self.guide is None or not self.guide.out or not show or self._box(key).hasFocus():
            self._goal.pop(key, None)
            self._put(key, value)
            return
        self._goal[key] = value
        start: list[str] = []

        def act(t: float) -> None:
            if self._goal.get(key) is None:
                return  # you took over
            if not start:
                start.append(self._shown(key))
                set_property(self._box(key), "aimed", True)
            same = 0
            for a, b in zip(start[0], value):
                if a != b:
                    break
                same += 1
            self._put(key, value if t >= 1 else value[:same + round((len(value) - same) * t)])
            if t >= 1:
                set_property(self._box(key), "aimed", False)
                if self._goal[key] == value:
                    del self._goal[key]

        self.guide.visit(Step(lambda: self._spot(self._box(key)), act=act, takes=min(1.1, 0.15 + len(value) * 0.022)))

    def _rush(self) -> None:
        """Show everything now: you're about to use the card yourself, or it's done."""
        if self.guide is not None and self._goal:
            self.guide.flush()
        self._goal.clear()

    def _spot(self, w: QWidget, resting: bool = False) -> Optional[QPoint]:
        if not w.isVisible():
            return None
        if w is self.b_send:
            return w.mapToGlobal(QPoint(w.width() // 2, w.height() - 5 if resting else w.height() // 2))
        return w.mapToGlobal(QPoint(min(w.width() - 20, 150), min(w.height() // 2, 60)))

    def eventFilter(self, w, e):  # noqa: N802
        if e.type() in (QEvent.FocusIn, QEvent.MouseButtonPress, QEvent.KeyPress):
            self._rush()
        return super().eventFilter(w, e)

    def _place(self) -> None:
        self.setFixedWidth(self.WIDTH)
        self.body.parentWidget().layout().activate()
        self.layout().activate()
        height = self.layout().heightForWidth(self.WIDTH) if self.layout().hasHeightForWidth() else self.sizeHint().height()
        corner = self.geometry().bottomRight()
        self.setFixedHeight(height)
        if self._moved:
            self.move(corner.x() - self.WIDTH + 1, corner.y() - height + 1)
            return
        area = QGuiApplication.primaryScreen().availableGeometry()
        self.move(area.right() - self.WIDTH - 20, area.bottom() - height - 20)

    # ---------------------------------------------------------------- by hand
    def _typed(self, key: str) -> None:
        field = self.rows[key][1]
        if field.isModified() and self._d.get("open"):
            field.setModified(False)
            self._do("typed", key, field.text())

    def _body_changed(self) -> None:
        if not self._filling and self._d.get("open"):
            self._push.start()

    def _push_body(self) -> None:
        self._do("typed", "body", self.body.toPlainText())

    def _send(self) -> None:
        self._rush()
        focus = QApplication.focusWidget()
        for key, (_, field) in self.rows.items():
            if field is focus:
                self._typed(key)
        if self._push.isActive():  # the last thing you typed goes along
            self._push.stop()
            self._push_body()
        self._do("send")

    def mousePressEvent(self, e):  # noqa: N802
        self._drag = e.globalPosition().toPoint() - self.pos()

    def mouseMoveEvent(self, e):  # noqa: N802
        if self._drag is not None:
            self._moved = True
            self.move(e.globalPosition().toPoint() - self._drag)

    def mouseReleaseEvent(self, _e):  # noqa: N802
        self._drag = None

    def closeEvent(self, e):  # noqa: N802
        if e.spontaneous():
            e.ignore()
            self._do("park")
        else:
            super().closeEvent(e)

"""Words from outside (song titles, chat names, events) are shown as they are, never as HTML."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

from emerus.ui.widgets import set_tip, text  # noqa: E402

app = QApplication.instance() or QApplication([])
BAD = '<img src="//192.0.2.1/x/y.png">'


def test_a_label_does_not_load_a_picture():
    assert text(BAD).textFormat() == Qt.PlainText and text(BAD).text() == BAD


def test_a_tooltip_shows_the_words():
    w = QWidget()
    set_tip(w, BAD)
    assert "<img" not in w.toolTip() and "&lt;img" in w.toolTip()
    set_tip(w, "Plain")
    assert w.toolTip() == "Plain"

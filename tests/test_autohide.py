"""The popup goes away after 7 quiet seconds, however it was opened. Time is pretend here."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QApplication

from emerus.ui.autohide import ACTIVE, WAIT, AutoHide
from emerus.ui.popup import Popup

app = QApplication.instance() or QApplication([])


class Rig:
    def __init__(self):
        self.now, self.status, self.mouse = 0.0, None, QPoint(-500, -500)
        self.popup = Popup()
        self.hider = AutoHide(self.popup, lambda: 7, lambda: self.status, self.popup.hide,
                              clock=lambda: self.now, cursor=lambda: self.mouse)
        self.hider._timer.stop()

    def hidden_after(self, limit=200.0):
        """Seconds until it hides, or None."""
        start = self.now
        while self.now - start < limit:
            self.now += 0.2
            self.hider.tick()
            if not self.popup.isVisible():
                return round(self.now - start, 1)
        return None


@pytest.fixture
def r():
    rig = Rig()
    rig.hider.tick()
    rig.now += 100  # it was hidden for a while
    rig.hider.tick()
    rig.popup.appear(focus=False)
    yield rig
    rig.popup.hide()


def test_hides_however_it_was_opened(r):
    assert 7 <= r.hidden_after() <= 7.4


def test_something_new_to_read_starts_the_count_again(r):
    r.now += 5
    r.popup.show_reply("It's 3 PM.")
    assert 7 <= r.hidden_after() <= 7.4


def test_stays_while_speaking_then_counts(r):
    r.status = ACTIVE
    assert r.hidden_after(30) is None
    r.status = None
    assert 7 <= r.hidden_after() <= 7.4


def test_waits_for_you_but_not_forever(r):
    r.status = WAIT
    assert r.hidden_after(20) is None
    r.status = None
    assert r.hidden_after() <= 0.4  # it was quiet all along
    r.popup.appear(focus=False)
    r.status = WAIT
    assert 60 <= r.hidden_after() <= 60.4


def test_a_parked_mouse_does_not_keep_it_open(r):
    r.mouse = r.popup.frameGeometry().center()
    assert 7 <= r.hidden_after() <= 7.6
    r.popup.appear(focus=False)
    for i in range(50):  # moving over it does
        r.mouse = r.popup.frameGeometry().center() + QPoint(i % 2, 0)
        r.now += 0.2
        r.hider.tick()
    assert r.popup.isVisible()


def test_half_typed_text_gets_longer(r):
    r.popup.input.setText("remind me")
    r.popup.input.textEdited.emit("remind me")
    assert 30 <= r.hidden_after() <= 30.4


def test_app_uses_it():
    from pathlib import Path

    import emerus.app
    src = Path(emerus.app.__file__).read_text(encoding="utf-8")
    assert "AutoHide(popup" in src and 'settings.get("conversation_seconds")' in src

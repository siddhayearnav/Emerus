"""The shark as a cursor: it shows what is filled in on the card, and never holds anything up."""

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")

from PySide6.QtCore import QEvent, QPoint, QRect, Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QApplication

from emerus.compose.session import Composer
from emerus.ui.compose_card import ComposeCard
from emerus.ui.shark_cursor import BACK, OFF, TURNING, WORKING, SharkCursor, Step, on_screen

HOME = QRect(400, 0, 380, 200)


class Mail:
    def linked(self):
        return True

    def send(self, *a):
        self.sent = a


class Stage:
    """The card and the fin with a clock that only moves when the test says so."""

    def __init__(self):
        self.now, self.did, self.landed = 0.0, [], []
        self.fin = SharkCursor(lambda: self.now)
        self.card = ComposeCard(lambda *a: self.did.append(a), self.fin)
        self.fin.landed.connect(lambda: self.landed.append(self.now))
        self.mail = Mail()
        self.composer = Composer(self.mail, {}.get, lambda *a: None, on_change=self.card.show_draft)

    def home(self):
        return QPixmap(HOME.size()), HOME, HOME.center()

    def begin(self, said="write an email to maya at example dot com, cc sam at example dot com, about dinner"):
        self.fin.begin(*self.home())
        self.composer.start_mail(said)

    def run(self, seconds):
        for _ in range(round(seconds * 50)):
            self.now += 0.02
            self.fin.tick()

    def shown(self):
        return {k: f.text() for k, (_, f) in self.card.rows.items() if f.text()}


@pytest.fixture
def stage():
    app = QApplication.instance() or QApplication([])
    s = Stage()
    yield s
    s.fin.stop()
    s.card.hide()
    s.card.deleteLater()
    s.fin.deleteLater()
    app.processEvents()


def test_it_turns_fills_in_each_field_in_order_and_turns_back(stage):
    stage.begin()
    assert stage.fin.phase == TURNING and stage.shown() == {}
    order = []
    for _ in range(400):
        stage.run(0.02)
        order += [k for k in stage.shown() if k not in order]
    assert order == ["to", "cc", "subject"] and stage.fin.phase == WORKING
    assert stage.shown() == {"to": "maya@example.com", "cc": "sam@example.com", "subject": "Dinner"}
    stage.fin.finish(stage.home)
    stage.run(4)
    assert stage.fin.phase == OFF and len(stage.landed) == 1 and not stage.fin.isVisible()


def test_it_goes_to_the_field_it_fills_in(stage):
    stage.begin()
    while not stage.card.rows["cc"][1].text():
        stage.run(0.02)
    field = stage.card.rows["cc"][1]
    assert QRect(field.mapToGlobal(QPoint(0, 0)), field.size()).contains(stage.fin.at.toPoint())


def test_your_mouse_and_keyboard_are_left_alone(stage):
    flags = stage.fin.windowFlags()
    assert flags & Qt.WindowTransparentForInput and flags & Qt.WindowDoesNotAcceptFocus


def test_what_is_sent_never_waits_for_the_fin(stage):
    stage.begin()
    stage.composer.hear("See you at eight.")
    stage.composer.hear("that's it")
    stage.composer.hear("yes")  # the fin hasn't filled in anything yet
    assert stage.mail.sent[0] == ["maya@example.com"] and stage.mail.sent[4] == "See you at eight."
    assert stage.shown()["to"] == "maya@example.com" and stage.card.body.toPlainText() == "See you at eight."


def test_clicking_send_or_a_field_fills_in_the_rest_first(stage):
    stage.begin()
    stage.composer.hear("See you at eight.")
    stage.card._send()
    assert stage.card.body.toPlainText() == "See you at eight." and stage.shown()["cc"] == "sam@example.com"
    assert stage.did == [("send",)]  # a half-typed field is never taken for something you typed


def test_half_typed_text_is_not_sent_to_the_draft(stage):
    stage.begin("write an email to maya at example dot com about dinner")
    stage.composer.hear("I booked a table for seven people by the window.")
    while not 0 < len(stage.card.body.toPlainText()) < 20:
        stage.run(0.02)
    assert not stage.card._push.isActive()
    stage.card.eventFilter(stage.card.body, QEvent(
        QEvent.FocusIn))
    assert stage.card.body.toPlainText() == stage.composer.draft.body
    assert not stage.card._push.isActive() and not stage.card.body.property("aimed")


def test_it_waits_on_send_and_clicks_only_after_yes(stage):
    stage.begin("write an email to maya at example dot com about dinner")
    stage.composer.hear("See you at eight.")
    stage.run(8)
    clicked = stage.fin._clicked
    stage.composer.hear("that's it")
    stage.run(3)
    send = QRect(stage.card.b_send.mapToGlobal(QPoint(0, 0)), stage.card.b_send.size())
    assert send.contains(stage.fin.at.toPoint()) and stage.fin._clicked == clicked
    stage.composer.hear("yes")
    stage.run(1)
    assert stage.fin._clicked > clicked


def test_words_that_come_while_it_types_all_end_up_there(stage):
    stage.begin("write an email to maya at example dot com about dinner")
    for words in ("First of all, hello.", "Then the table.", "scratch that", "And the time."):
        stage.composer.hear(words)
        stage.run(0.3)
    stage.run(15)
    assert stage.card.body.toPlainText() == stage.composer.draft.body
    assert not stage.card._goal


def test_it_rests_while_it_waits_and_wakes_for_the_next_step(stage):
    stage.begin()
    stage.run(10)
    assert not stage.fin._timer.isActive()
    stage.composer.hear("See you at eight.")
    assert stage.fin._timer.isActive()


def test_it_can_be_called_again_on_its_way_home(stage):
    stage.begin()
    stage.run(8)
    stage.fin.finish(stage.home)
    while stage.fin.phase != BACK:
        stage.run(0.02)
    stage.fin.begin(*stage.home())
    assert stage.fin.phase == WORKING
    stage.run(2)
    assert stage.landed == [] and stage.fin.out


def test_a_window_that_is_gone_does_not_stop_it(stage):
    done = []
    stage.fin.begin(*stage.home())
    stage.fin.visit(Step(lambda: None, act=done.append))
    stage.run(2)
    assert done == [1.0]


def test_without_the_fin_the_card_fills_in_at_once(stage):
    stage.composer.start_mail("write an email to maya at example dot com about dinner")
    assert stage.shown() == {"to": "maya@example.com", "subject": "Dinner"}


def test_the_next_email_starts_empty(stage):
    stage.begin()
    stage.run(8)
    stage.composer.cancel()
    stage.fin.finish(stage.home)
    stage.run(4)
    stage.begin("write an email to maya at example dot com about lunch")
    assert stage.shown() == {} and stage.did == []
    stage.run(6)
    assert stage.shown() == {"to": "maya@example.com", "subject": "Lunch"}


# ------------------------------------------------------------- in other apps
def test_a_click_in_another_app_waits_for_the_fin_but_not_for_long(tmp_path):
    from test_control import CHROME, Desktop, el, make

    d = Desktop(CHROME, [el("Reply"), el("Forward", row=1)])
    e = make(tmp_path, d)
    seen = []
    e.control.show = lambda rect, question, wait: seen.append((rect, question, wait, list(d.did)))
    e.handle("click Reply")
    assert seen == [(d.els[1][0].rect, "", True, [])] and d.did == [("press", "Reply")]  # the fin first, then the click


def test_nothing_is_pressed_if_another_window_came_up_meanwhile(tmp_path):
    from test_control import CHROME, DISCORD, Desktop, el, make

    d = Desktop(CHROME, [el("Reply")])
    e = make(tmp_path, d)
    e.control.show = lambda *a: setattr(d, "win", DISCORD)
    assert "isn't in front" in e.handle("click Reply").text and d.did == []


def test_a_broken_fin_does_not_stop_the_click(tmp_path):
    from test_control import CHROME, Desktop, el, make

    d = Desktop(CHROME, [el("Reply")])
    e = make(tmp_path, d)

    def broken(*a):
        raise RuntimeError

    e.control.show = broken
    e.handle("click Reply")
    assert d.did == [("press", "Reply")]


def test_a_form_shows_each_box_and_asks_next_to_the_one_it_does_not_know(tmp_path):
    from emerus.control import screen as s
    from test_control import CHROME, Desktop, el, make

    boxes = [el("Full name", s.BOX), el("Password", s.BOX, 1, password=True), el("Favourite colour", s.BOX, 2)]
    d = Desktop(CHROME, boxes)
    e = make(tmp_path, d, my_details={"name": "Maya Rao"})
    seen = []
    e.control.show = lambda rect, question, wait: seen.append((rect, question, wait))
    r = e.handle("fill in this form")
    assert [x[0] for x in seen] == [boxes[0].rect, boxes[2].rect]  # never the password box
    assert seen[1][1] == r.text and seen[1][1].count("Favourite colour") == 1 and seen[1][2] is False


def test_the_question_stands_next_to_the_fin_until_it_moves_on(stage):
    stage.fin.begin(*stage.home(), quick=True)
    stage.fin.visit(Step(lambda: QPoint(300, 300), click=False, note="What should I put for City?"))
    stage.run(1.5)
    assert stage.fin.note and stage.fin.geometry().contains(stage.fin._bubble().toRect())
    stage.fin.visit(Step(lambda: QPoint(100, 100)))
    stage.run(0.1)
    assert stage.fin.note == ""


def test_the_question_stays_on_the_screen_at_the_right_edge(stage):
    area = QApplication.primaryScreen().availableGeometry()
    stage.fin.begin(*stage.home())
    stage.fin.visit(Step(lambda: QPoint(area.right() - 5, area.bottom() - 5), click=False, note="What should I put for City?"))
    stage.run(3)
    assert area.contains(stage.fin._bubble().toRect())


def test_places_off_the_screen_are_not_pointed_at(stage):
    assert on_screen((-9000, -9000, -8900, -8900)) is None
    assert on_screen((100, 100, 200, 140)) is not None


def test_the_corner_shark_sits_in_the_corner_or_above_the_card(stage):
    from emerus.ui.shark_cursor import CornerShark

    c = CornerShark()
    c.tell("Looking for Maya in WhatsApp…")
    area = QApplication.primaryScreen().availableGeometry()
    assert area.contains(c.geometry()) and c.geometry().right() > area.right() - 30 and c.windowFlags() & Qt.WindowTransparentForInput
    c.tell("Opening Maya", QRect(300, 200, 400, 300))
    assert c.geometry().bottom() < 200
    c.hide()
    c.deleteLater()

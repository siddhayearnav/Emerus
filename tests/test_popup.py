"""The shark at the top of the screen: its face, aura, text bar, clicks, and staying quiet in the tray."""

import os
import re
from pathlib import Path

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")

from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QContextMenuEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QGraphicsEffect

from emerus.assistant.engine import Engine
from emerus.audio.pipeline import Components, VoicePipeline, _Guess
from emerus.storage.db import Database
from emerus.storage.settings import Settings
from emerus.ui.popup import Popup


@pytest.fixture
def popup():
    app = QApplication.instance() or QApplication([])
    p = Popup()
    yield p
    p.hide()
    p.deleteLater()
    app.processEvents()


def test_a_dot_shows_while_the_microphone_is_open(popup):
    assert popup.mic_dot.isHidden()
    popup.set_mic(True)
    assert not popup.mic_dot.isHidden()
    popup.set_mic(False)
    assert popup.mic_dot.isHidden()


def test_the_face_and_the_aura_follow_the_state(popup):
    popup.set_state("Speaking", "Hi.")
    assert not popup.mascot._timer.isActive() and not popup.aura._timer.isActive()  # nothing runs while hidden
    popup.appear(focus=False)
    assert popup.mascot._state == "Speaking" and popup.mascot._timer.isActive()
    QTest.qWait(500)
    assert popup.aura.level == 1
    popup.set_state("Listening", "x")
    assert popup.mascot._state == "Listening" and not popup.mascot._timer.isActive()
    QTest.qWait(500)
    assert popup.aura.level == 0 and not popup.aura._timer.isActive()  # faded out, then stopped


def test_it_sits_at_the_top_middle_and_grows_down(popup):
    screen = QApplication.primaryScreen().availableGeometry()
    popup.set_state("Listening", "x")
    popup.appear(focus=False)
    assert abs(popup.geometry().center().x() - screen.center().x()) <= 1
    shark = popup.mascot.mapToGlobal(QPoint(0, 0))
    assert 0 <= shark.y() - screen.top() < 30
    small = popup.height()
    popup.show_reply("It's 3 PM. " * 20)
    assert popup.height() > small and popup.mascot.mapToGlobal(QPoint(0, 0)) == shark
    assert popup.bar.mapToGlobal(QPoint(0, 0)).y() > shark.y() + popup.SHARK
    popup.show_reply("Done.")
    assert popup.height() == small and popup.bar.height() < 40 and popup.bar.width() < 120


def test_it_stays_under_the_music_island(popup):
    popup.appear(focus=False)
    screen = QApplication.primaryScreen().availableGeometry()
    island = QRect(screen.center().x() - 180, screen.top() + 12, 360, 58)
    popup.avoid = lambda: island
    popup.place()
    assert popup.mascot.mapToGlobal(QPoint(0, 0)).y() > island.bottom()
    popup.avoid = lambda: None
    popup.place()
    assert popup.mascot.mapToGlobal(QPoint(0, 0)).y() < island.bottom()


def test_the_bar_says_what_emerus_says(popup):
    popup.set_state("Listening", "Say hi.")
    assert popup.says.text() == "Say hi." and popup.says.property("quiet")
    popup.show_heard("what time is it")
    assert popup.says.text() == "what time is it" and popup.says.property("quiet")
    popup.show_reply("It's 3 PM.")
    popup.set_state("Speaking", "It's 3 PM, big dawg.")  # the spoken version doesn't replace the written one
    assert popup.says.text() == "It's 3 PM." and not popup.says.property("quiet")
    popup.set_state("Listening", "Say hi.")
    popup.set_state("Speaking", "Yes?")  # a greeting has no written version
    assert popup.says.text() == "Yes?"
    popup._clear_conversation()
    popup.set_state("Error", "No microphone.")
    assert popup.says.text() == "No microphone."


def _finish(popup, reply, spoken=True):
    popup.show_heard("a request")
    popup.set_state("Processing", "x")
    popup.show_reply(reply)
    if spoken:
        popup.set_state("Speaking", reply)
    popup.set_state("Listening", "Go ahead.")


def test_the_text_goes_soon_after_it_is_done(popup):
    popup.appear(focus=False)
    popup.set_mic(True)
    hides = []
    popup.activity.connect(lambda: hides.append(1))
    _finish(popup, "Done.")
    popup._shown_at -= 5  # it was read out for a while
    popup.set_state("Speaking", "Done.")
    popup.set_state("Listening", "Go ahead.")
    assert popup._done_timer.remainingTime() <= 1100 and popup.says.text() == "Done."
    count = len(hides)
    popup._done_timer.timeout.emit()
    assert popup.says.isHidden() and not popup.bar.isHidden() and not popup.mic_dot.isHidden()  # still listening
    assert popup.isVisible() and len(hides) == count  # clearing it isn't activity
    popup.set_state("Listening", "Go ahead.")
    assert popup.says.isHidden()  # the hint doesn't take its place
    popup.set_mic(False)
    assert popup.bar.isHidden()
    popup.show_heard("next")
    assert popup.says.text() == "next" and not popup.bar.isHidden()


def test_there_is_time_to_read_what_was_not_said(popup):
    popup.appear(focus=False)
    _finish(popup, "x" * 100, spoken=False)
    assert 5000 < popup._done_timer.remainingTime() < 6100
    _finish(popup, "x" * 900, spoken=False)
    assert popup._done_timer.remainingTime() <= 12700  # Qt may round by 5%


def test_text_stays_while_emerus_talks_or_waits_for_an_answer(popup):
    popup.appear(focus=False)
    _finish(popup, "9 AM or 9 PM?")
    popup.waiting = lambda: True
    popup._done_timer.timeout.emit()
    assert popup.says.text() == "9 AM or 9 PM?" and popup._done_timer.isActive()  # looks again shortly
    popup.waiting = lambda: False
    popup.set_state("Speaking", "9 AM or 9 PM?")
    assert not popup._done_timer.isActive()
    popup.set_state("Error", "No microphone.")
    assert popup.says.text() == "No microphone." and not popup._done_timer.isActive()


def test_a_reply_that_came_while_hidden_waits_for_you(popup):
    popup.set_state("Listening", "x")
    popup.show_reply("Reminder: call Maya")
    popup._done_timer.timeout.emit()
    assert popup.says.text() == "Reminder: call Maya"
    popup.appear(focus=False)
    assert popup.says.text() == "Reminder: call Maya" and popup._done_timer.isActive()


def test_clicking_the_shark_mutes_and_dragging_it_moves_the_popup(popup):
    clicks = []
    popup.mute_clicked.connect(lambda: clicks.append(1))
    popup.appear(focus=False)
    QTest.mouseClick(popup.mascot, Qt.LeftButton)
    assert clicks == [1]
    QTest.mouseClick(popup.bar, Qt.LeftButton)
    QTest.mouseClick(popup.mascot, Qt.RightButton)
    assert clicks == [1]
    at = popup.pos()
    QTest.mousePress(popup.mascot, Qt.LeftButton, pos=QPoint(16, 16))
    QTest.mouseMove(popup.mascot, QPoint(16, 90))
    QTest.mouseRelease(popup.mascot, Qt.LeftButton, pos=QPoint(16, 16))
    assert clicks == [1] and popup.pos() != at
    popup.move(300, popup.TOP - popup.GLOW - 5)  # dropped close to the top of the screen
    popup.show_reply("It's 3 PM. " * 20)
    assert popup.pos() == QPoint(300, popup.TOP - popup.GLOW - 5)


def test_the_bar_says_when_it_is_muted(popup):
    popup.show_reply("Something long.")
    popup.set_paused(True)
    popup.set_state("Paused", "x")
    assert popup.says.text() == "Muted. Click the shark to unmute."
    popup.show_reply("Typed requests still get an answer.")
    popup.set_state("Paused", "x")
    assert popup.says.text().startswith("Typed")


def test_right_click_asks_for_the_menu(popup):
    asked = []
    popup.menu_requested.connect(asked.append)
    popup.appear(focus=False)
    QApplication.sendEvent(popup.mascot, QContextMenuEvent(QContextMenuEvent.Mouse, QPoint(5, 5), QPoint(700, 40)))
    assert asked == [QPoint(700, 40)]


def test_the_text_box_shows_only_when_opened_by_hand(popup):
    popup.appear(focus=False)
    assert popup.controls.isHidden()
    popup.appear()
    assert not popup.controls.isHidden() and popup.send.isHidden()
    popup.input.setText("hi")
    sent = []
    popup.text_submitted.connect(sent.append)
    assert not popup.send.isHidden()
    popup.send.click()
    assert sent == ["hi"] and popup.send.isHidden()


def test_setup_notes_list_only_problems(popup):
    popup.set_component("Voice", True, "ok")
    assert popup.setup_notes() == ""
    popup.set_component("Voice", False, "Not installed")
    assert popup.setup_notes() == "Voice: Not installed"


def test_mute_stops_listening_and_talking(tmp_path):
    p, tts = _pipeline(tmp_path, [])
    p.pause()
    assert tts.stops == 1
    p.submit_text("what time is it")
    p._process_text("what time is it", spoken=False)
    p.say("Reminder")
    assert p.paused and tts.spoken == []
    p.resume()
    p._process_text("what time is it", spoken=False)
    assert len(tts.spoken) == 1


def test_no_effects_that_repaint_the_whole_window(popup):
    assert popup.findChildren(QGraphicsEffect) == []


def test_no_emoji_or_symbol_characters_in_the_interface():
    ui = Path(__file__).parent.parent / "emerus" / "ui"
    symbols = re.compile("[\u2190-\u2bff\ufe0f\U0001f000-\U0001ffff]")
    for f in ui.glob("*.py"):
        assert not symbols.search(f.read_text(encoding="utf-8")), f.name


class Mic:
    def __init__(self, frames):
        self.frames, self.active, self.on_read = frames, False, lambda: None

    def open(self):
        self.active = True

    def close(self):
        self.active = False

    def read(self, timeout=0.2):
        self.on_read()
        return self.frames.pop(0) if self.frames else np.zeros(1280, dtype=np.int16)


class STT:
    def __init__(self, texts):
        self.texts = list(texts)

    def transcribe(self, audio, *a, **k):
        return self.texts.pop(0)


class TTS:
    ready = True

    def __init__(self):
        self.spoken, self.stops = [], 0

    def speak(self, text):
        self.spoken.append(text)

    def stop(self):
        self.stops += 1


class Wake:
    phrase = "Hey Emerus"
    remainder, cut_off = "", False

    def detect(self, frame):
        return True

    def reset(self):
        pass


def _pipeline(tmp_path, texts):
    st = Settings(Database(tmp_path / "x.db"))
    tts = TTS()
    p = VoicePipeline(Engine(st._db, setting=st.get, set_setting=st.set),
                      Components(stt=STT(texts), tts=tts, wake=Wake()), st.get)
    loud = np.random.default_rng(0).normal(0, 6000, 1280).astype(np.int16)
    quiet = np.zeros(1280, dtype=np.int16)
    p.mic = Mic([quiet] * 4 + [loud] * 10 + [quiet] * 20)
    p.voice_ok = p.wake_ok = True

    def guess(audio):  # recognized at once: this microphone runs faster than real time
        g = _Guess(p._transcribe, audio)
        g.run()
        return g
    p._start_guess = guess
    p._start_look = lambda audio: _Guess(p._transcribe, audio)  # never answered; see test_early.py
    return p, tts


def test_x_stops_talking_and_follow_up_listening(tmp_path):
    p, tts = _pipeline(tmp_path, [])
    p.dismiss()
    assert tts.stops == 1
    assert p._record() is None
    p._process_text("remind me to call Maya", spoken=True)  # was already being handled when X was pressed
    assert tts.spoken == []


def test_wake_phrase_brings_it_back(tmp_path):
    p, tts = _pipeline(tmp_path, ["what reminders do I have today"])
    woken = []
    p.woken.connect(lambda: woken.append(1))
    p.dismiss()
    p._tick()
    p._tick()  # the request, said after the wake phrase
    assert woken == [1] and not p._dismissed.is_set()
    assert len(tts.spoken) == 1

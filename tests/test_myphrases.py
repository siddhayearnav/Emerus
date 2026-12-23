"""Your own words for modes and commands (the Commands page)."""

import os

import numpy as np
import pytest

from emerus.assistant import myphrases, rules
from emerus.assistant.engine import Engine
from emerus.assistant.myphrases import COMMANDS, MyPhrases, problem, split, warning
from emerus.assistant.understand import Understanding
from emerus.audio.wakephrase import FRAME, WakePhrase
from emerus.storage.db import Database
from emerus.storage.settings import Settings

MINE = {"lockin_on": ["lock"], "lockin_off": ["free me"], "play": ["spin"], "music_stop": ["silence everything"], "dnd_on": ["shush"]}
U = Understanding(mine=MyPhrases(lambda: MINE))


def did(text):
    return [(s.action, s.args) for s in U.plan(text)]


def test_every_command_on_the_page_is_one_emerus_knows():
    plain = Understanding()
    for c in COMMANDS:
        assert plain.plan(f"{c.do} {c.example}".strip()), c.key
    assert len({c.key for c in COMMANDS}) == len(COMMANDS)


def test_your_phrase_does_the_command():
    assert did("Lock.") == did("hey emerus, lock") == [("lockin_on", {})]
    assert did("free me") == [("lockin_off", {})]
    assert did("lock in") == [("lockin_on", {})]  # the usual words still work


def test_times_and_names_may_follow():
    assert did("lock for 2 hours") == [("lockin_on", {"minutes": 120})]
    assert did("lock until 6:30 pm")[0][1]["until"] == "6:30 pm"
    assert did("spin Starboy") == [("music_play", {"query": "Starboy"})]


def test_with_another_command():
    assert [a for a, _ in did("lock and play Starboy")] == ["lockin_on", "music_play"]
    assert [a for a, _ in did("play Starboy on Spotify and then free me")] == ["music_play", "lockin_off"]


@pytest.mark.parametrize("said", ["clock", "lock the door", "lock and key", "locker", "unlock the car door please bro", "block"])
def test_other_words_are_not_your_phrase(said):
    assert MyPhrases(lambda: MINE).expand(said) is None


def test_long_phrases_may_be_slightly_misheard():
    assert U.own_command("silence everythin") == "stop the music"


def test_a_misheard_first_letter_counts_only_when_said_to_emerus(tmp_path):
    mine = MyPhrases(lambda: MINE)
    assert mine.rhymes("Walk.") == mine.rhymes("block") == "lock in"
    assert [mine.rhymes(x) for x in ("what", "look", "log", "walk home", "", "okay")] == [None] * 6
    db = Database(tmp_path / "x.db")
    s = Settings(db)
    s.set("feature_lockin", True)
    e = Engine(db, setting=s.get, set_setting=s.set, understanding=U)
    assert not e.is_request("walk")  # talk in the room while the popup is open
    assert e.handle("walk").after == "lockin"
    db.close()


def test_bad_phrases_are_refused():
    def why(key, typed, saved=MINE):
        return problem(key, split(typed), saved)

    assert why("lockin_on", "lock, focus up") == ""
    assert "already used" in why("dnd_on", "Lock!")
    assert "wake word" in why("lockin_on", "hey emerus lock")
    assert "answering" in why("lockin_on", "yes") and "answering" in why("lockin_on", "cancel")
    assert "too long" in why("lockin_on", "one two three four five six seven")
    assert "too short" in why("lockin_on", "x")
    assert "polite" in why("lockin_on", "please lock")
    assert "another command" in why("play", "open")
    assert "up to" in why("lockin_on", "aa, bb, cc, dd, ee, ff")


def test_taking_over_usual_words_says_so():
    assert "used to mean" in warning("lockin_on", ["next song"])
    assert warning("lockin_on", ["lock"]) == ""
    assert MyPhrases(lambda: {"lockin_on": ["next song"]}).expand("next song") == "lock in"


def test_damaged_setting_is_ignored():
    for bad in (None, [], {"nope": ["x"]}, {"lockin_on": "lock"}, {"lockin_on": [3, ""]}):
        assert myphrases.load(bad) == {}


def test_engine_locks_in_and_changes_apply_at_once(tmp_path):
    db = Database(tmp_path / "x.db")
    s = Settings(db)
    s.set("feature_lockin", True)
    e = Engine(db, setting=s.get, set_setting=s.set, understanding=Understanding(mine=MyPhrases(lambda: s.get("my_phrases"))))
    assert not e.is_request("lock")
    s.set("my_phrases", {"lockin_on": ["lock"]})
    assert e.is_request("lock", strict=True) and e.sounds_finished("lock")
    assert e.handle("lock").after == "lockin" and s.get("lockin_until") == "on"
    db.close()


class Stt:
    ready = True

    def __init__(self, text):
        self.text = text

    def transcribe(self, _audio, prompt=None, names=None):
        self.prompt = prompt
        return self.text


def hears(text, alone, seconds=0.8):
    w = WakePhrase(Stt(text), mine=MyPhrases(lambda: MINE), alone=lambda: alone)
    loud = (np.sin(np.arange(FRAME) / 5) * 9000).astype(np.int16)
    talk = [(loud * (0.3 + 0.7 * (i % 3) / 2)).astype(np.int16) for i in range(int(seconds / 0.08))]
    quiet = [np.zeros(FRAME, np.int16)] * 12
    return any(w.detect(f) for f in quiet[:4] + talk + quiet), w


def test_without_hey_emerus_only_when_switched_on():
    assert hears("Lock.", alone=False)[0] is False
    woke, w = hears("Lock.", alone=True)
    assert woke and w.remainder == "Lock." and w.audio is None and not w.cut_off
    assert "lock." not in w.stt.prompt.lower().replace("emerus, lock in.", "")  # noise would come back as "lock"


def test_without_hey_emerus_needs_exactly_the_phrase():
    for said in ("lock the door", "did you lock", "spin Starboy", "clock"):
        assert hears(said, alone=True)[0] is False
    assert hears("Free me.", alone=True)[0] and hears("lock for 2 hours", alone=True, seconds=1.6)[0]


@pytest.fixture
def win(tmp_path):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6.QtWidgets")
    from PySide6.QtWidgets import QApplication

    from emerus.ui.main_window import Hooks, MainWindow

    app = QApplication.instance() or QApplication([])
    db = Database(tmp_path / "x.db")
    hooks = {n: (lambda *_a: None) for n in Hooks.__dataclass_fields__}
    hooks.update(plugins=None, search=None, handoff=None, calendar=None, mailer=None)
    w = MainWindow(Settings(db), db, Hooks(**hooks))
    yield w
    w._refresh_timer.stop()
    w.deleteLater()
    app.processEvents()
    db.close()


def test_commands_page_saves_and_explains(win):
    def type_in(key, value):
        win.phrase_fields[key].setText(value)
        win.phrase_fields[key].editingFinished.emit()
        return win.phrase_notes[key].text()

    assert "Hey Emerus, lock" in type_in("lockin_on", " Lock ")
    assert win.s.get("my_phrases") == {"lockin_on": ["lock"]}
    assert "already used" in type_in("dnd_on", "lock")
    assert win.s.get("my_phrases") == {"lockin_on": ["lock"]}
    assert type_in("dnd_on", "") == "Usually “do not disturb”"
    type_in("lockin_on", "")
    assert win.s.get("my_phrases") == {}

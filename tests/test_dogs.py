import random
import time

import numpy as np
import pytest

pytest.importorskip("PySide6")

from emerus.assistant import dogs
from emerus.assistant.engine import Engine
from emerus.audio.wakephrase import WakePhrase, match_wake
from emerus.assistant.myphrases import MyPhrases
from emerus.storage.db import Database
from emerus.ui import dogs as show
from emerus.ui import dogs_art
from tests.test_conversation import U, loud, p, say  # noqa: F401


@pytest.fixture(scope="module")
def app():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


@pytest.fixture
def engine(tmp_path):
    return Engine(Database(tmp_path / "d.db"), understanding=U)


@pytest.mark.parametrize("text", ["Anubhav", "anubhav!", "Anubav.", "Anu Bhav.", "Anubhao", "Anubov", "Anubha.", "Anubhav, Anubhav!"])
def test_the_name(engine, text):
    assert dogs.said(text) and engine.is_request(text, strict=True)
    r = engine.handle(text)
    assert r.after == "dogs" and r.speak == ""


# What the speech model really wrote for it, after "Hey Emerus"
@pytest.mark.parametrize("text", ["Hey Emerus, on above.", "Hey Emerus, a new buff.", "Hey Emerus, Anupao.", "Hey Emerus, Anuparth.",
                                  "Hey Emerus and above.", "Hey Emerus, Unabove.", "Hey Emerus, uno pal.", "Hey Emerus, Anubah."])
def test_misheard_after_the_wake_phrase(engine, text):
    rest = match_wake(text)
    assert engine.handle(rest).after == "dogs"
    assert engine.is_request(rest, asked=True) and not engine.is_request("on above.") and not engine.is_request("Anubis.")


@pytest.mark.parametrize("text", ["remind me to call Anubhav at 5 pm", "play Anubhav", "Anubhav is coming over", "tell Anubhav I'm late",
                                  "a new book", "an update", "unpause", "and above all that", "snooze", "any", "on Monday"])
def test_not_the_dogs(engine, text):
    assert not dogs.said(text) and engine.handle(text).after != "dogs"


def test_ordinary_talk_leaves_them_alone():
    from pathlib import Path

    for f in ("ordinary_talk.txt", "wordings.txt"):
        for line in Path(__file__).with_name(f).read_text(encoding="utf-8").splitlines():
            assert not dogs.said(line) and not dogs.meant(line), line


def test_not_while_emerus_waits_for_an_answer(engine):
    engine.handle("remind me to call Maya tomorrow at 9")
    assert engine.has_pending
    assert engine.handle("Anubhav").after != "dogs" and engine.has_pending


@pytest.mark.parametrize("alone", [True, False])
@pytest.mark.parametrize("heard,again,wakes", [("Anubhav.", None, True), ("On above.", "Anubhav.", True), ("On above.", "On above.", False),
                                               ("Anubhav is late.", None, False), ("What a day.", "Anubhav.", False)])
def test_the_name_needs_no_wake_phrase(alone, heard, again, wakes):
    class STT:
        ready = True

        def transcribe(self, audio, prompt=None, names=None):
            return again if prompt == dogs.PROMPT else heard

    w = WakePhrase(STT(), mine=MyPhrases(), alone=lambda: alone)
    woke = [w.detect(f) for f in [np.zeros(1280, np.int16)] * 4 + loud(8) + [np.zeros(1280, np.int16)] * 8]
    assert any(woke) == wakes and w.remainder == ("Anubhav" if wakes and not alone else w.remainder)


def test_the_microphone_is_off_while_they_bark(p):  # noqa: F811
    p._keep_talking()
    seen = []
    p.action_after.connect(seen.append)
    say(p, "Anubhav")
    p._tick()
    assert seen == ["dogs"] and p.replies == ["Woof."] and p.c.tts.spoken == []
    end = p.clock[0] + dogs.SECONDS
    p._handle_cmds = lambda block: p.clock.__setitem__(0, p.clock[0] + 0.25)
    while p.clock[0] < end:
        p._tick()
        assert not p.mic.active
    assert p.in_conversation  # your turn again
    del p._handle_cmds
    say(p, "What time is it?")
    p._tick()
    assert p.replies[-1].startswith("It's")


def test_art():
    for rows in (dogs_art.SHUT, dogs_art.OPEN):
        assert {len(r) for r in rows} == {dogs_art.WIDE} and len(rows) == dogs_art.HIGH
        assert all(r[:14] != "." * 14 for r in rows)
    assert dogs_art.SHUT != dogs_art.OPEN


def test_barks_are_over_in_time_with_no_long_silences():
    barks = show.load_barks()
    assert len(barks) == 6 and all(0.2 < len(b) / show.RATE < 0.6 for b in barks)
    plan = show.plan_barks(barks)
    assert {n for _s, _e, n in plan} == set(range(6))  # every one is heard
    s = show.bark_sound(barks, plan)
    assert s.dtype == np.int16 and len(s) < dogs.SECONDS * show.RATE
    assert 0.2 < np.abs(s).max() / 32768 < 0.7
    assert dogs.SECONDS - plan[-1][1] < 0.7
    assert all(b[0] - a[1] < 0.05 for a, b in zip(plan, plan[1:]))
    loud = [np.sqrt(np.mean((b / 32768) ** 2)) for b in barks]
    assert max(loud) < 2 * min(loud)


def test_quiet_dogs_without_the_recordings(app, tmp_path, monkeypatch):
    (tmp_path / "1.wav").write_bytes(b"not a sound")
    assert show.load_barks(tmp_path) == [] and show.plan_barks([]) == []
    monkeypatch.setattr(show, "load_barks", lambda: [])
    monkeypatch.setattr(show.Dogs, "_play", staticmethod(lambda sound: 1 / 0))
    d = show.Dogs()
    d.release()
    assert d.sheets
    d.hide()


def test_they_fill_the_screen_and_leave(app):
    pack = show.pack(1920, 1080, random.Random(1))
    assert 300 < len(pack) < 1500
    assert all(show.drop(d, 0, 1080) is None or show.drop(d, 0, 1080) > 0 for d in pack)
    assert all(show.drop(d, 2.0, 1080) == 0 for d in pack)
    assert all(show.drop(d, dogs.SECONDS, 1080) is None for d in pack)


def test_gone_after_five_seconds_even_if_nothing_else_works(app, monkeypatch):
    from PySide6.QtCore import Qt

    monkeypatch.setattr(show, "SECONDS", 0.3)
    monkeypatch.setattr(show.Dogs, "_play", staticmethod(lambda barks: None))
    monkeypatch.setattr(show.Dogs, "_step", lambda self: 1 / 0)
    d = show.Dogs()
    d._timer.timeout.disconnect()
    d.release()
    d.release()  # asked twice: they start again, not double
    sheets = list(d.sheets)
    assert len(sheets) == len(app.screens()) and all(s.isVisible() for s in sheets)
    for flag in (Qt.WindowTransparentForInput, Qt.WindowDoesNotAcceptFocus):
        assert all(s.windowFlags() & flag for s in sheets)
    end = time.monotonic() + 1
    while d.sheets and time.monotonic() < end:
        app.processEvents()
    assert not d.sheets and not d._timer.isActive()


@pytest.mark.parametrize("w, h", [(1366, 768), (1920, 1080), (1920, 1200), (2560, 1600), (3840, 2160), (3440, 1440), (1080, 1920)])
def test_the_dark_dogs_spell_the_name(w, h):
    pack = show.pack(w, h, random.Random(2))
    dark = [d for d in pack if d.coat < len(dogs_art.DARK)]
    size, gap_x, gap_y = show.grid(w)
    left, top = min(d.x for d in dark), min(d.y for d in dark)
    seen = {(round((d.x - left) / gap_x), round((d.y - top) / gap_y)) for d in dark}
    assert seen == {(c, r) for r, line in enumerate(dogs_art.WORD) for c, x in enumerate(line) if x == "X"}
    xs = sorted(d.x for d in dark)
    s = pack[0].size
    assert xs[0] >= 0 and xs[-1] + dogs_art.WIDE * s <= w  # the whole word is on the screen, in the middle
    assert abs(xs[0] + xs[-1] + dogs_art.WIDE * s - w) < 1
    assert min(d.x for d in pack) < 3 and max(d.x for d in pack) + dogs_art.WIDE * s > w - 3  # and no bare edges
    assert min(d.y for d in pack) <= s and max(d.y for d in pack) + dogs_art.HIGH * s >= h

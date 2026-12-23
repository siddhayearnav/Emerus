"""Ending lock-in by voice and by typing. Said on its own, "unlock" often comes out of the speech model as "And lock."."""
from datetime import datetime

import numpy as np
import pytest

pytest.importorskip("PySide6")

from emerus.assistant import features
from emerus.assistant.engine import Engine
from emerus.assistant.understand import Understanding
from emerus.audio import pipeline as pl
from emerus.audio.pipeline import Components, VoicePipeline
from emerus.storage.db import Database
from emerus.storage.settings import Settings
from test_conversation import Mic, STT, TTS, Wake, say

NOW = datetime(2026, 12, 23, 15, 0)
U = Understanding()  # takes a moment to learn its phrases, so once is enough
STARTS = ["lock in", "lock in for 2 hours", "lock in until 6 pm", "focus mode", "study mode"]
MISHEARD = ["And lock.", "On lock.", "Un-lock.", "Unluck.", "Unlocked.", "Unlocking.", "Unlink it."]


@pytest.fixture
def p(tmp_path, monkeypatch):
    clock = [100.0]
    monkeypatch.setattr(pl.time, "monotonic", lambda: clock[0])
    db = Database(tmp_path / "x.db")
    st = Settings(db)
    st.set("feature_lockin", True)
    v = VoicePipeline(Engine(db, clock=lambda: NOW, setting=st.get, set_setting=st.set, understanding=U),
                      Components(stt=STT(), tts=TTS(), wake=Wake()), st.get)
    v.mic, v.voice_ok, v.wake_ok, v.st = Mic(clock), True, True, st

    def guess(audio):
        g = pl._Guess(v._transcribe, audio)
        g.run()
        return g
    v._start_guess = guess
    v._start_look = lambda audio: pl._Guess(v._transcribe, audio)
    v.after = []
    v.action_after.connect(v.after.append)
    return v


def locked(p):
    return features.lockin_active(p.st.get, NOW)


@pytest.mark.parametrize("start", STARTS)
@pytest.mark.parametrize("end", ["Unlock.", *MISHEARD, "Unlock please.", "End lock in.", "Stop focus mode."])
def test_by_voice_without_the_wake_phrase(p, start, end):
    p._keep_talking()
    say(p, start)
    p._tick()
    assert locked(p) and p.after == ["lockin"]
    say(p, end)
    p._tick()
    assert not locked(p) and p.after == ["lockin", "unlock"]


@pytest.mark.parametrize("start", STARTS)
@pytest.mark.parametrize("end", ["unlock", "hey emerus unlock", "Hey Emerus, and lock.", "end lock in"])
def test_typed_or_after_the_wake_phrase(p, start, end):
    p._process_text(start, spoken=False)
    assert locked(p)
    p._process_text(end, spoken=False)
    assert not locked(p) and p.after == ["lockin", "unlock"]


@pytest.mark.parametrize("text", ["don't lock in", "no lock in", "remove lock in", "get rid of lock in mode", "lock off", "remove the lock",
                                  "cancel the lock", "take the lock off", "go back to normal mode", "end the lock"])
def test_these_end_it_too(p, text):
    p._process_text("lock in", spoken=False)
    p._process_text(text, spoken=False)
    assert not locked(p)


def test_dont_lock_in_never_starts_it(p):
    p._process_text("don't lock in", spoken=False)
    assert not locked(p)


def test_other_talk_does_not_end_it(p):
    p._process_text("lock in", spoken=False)
    p._keep_talking()
    for text in ["and look at that", "he unlocked the car", "and lock the door", "okay"]:
        say(p, text)
        p._tick()
        assert locked(p), text


def test_the_speech_model_listens_for_unlock_only_while_locked_in(p):
    assert "Unlock" not in p.engine.speech_prompt()
    p._process_text("lock in", spoken=False)
    assert p.engine.speech_prompt().endswith("Unlock.")
    p._process_text("unlock", spoken=False)
    assert "Unlock" not in p.engine.speech_prompt()


def test_misheard_words_mean_nothing_special_when_not_locked_in(p):
    assert p.engine.understanding.fix_transcript("And lock.") == "And lock."

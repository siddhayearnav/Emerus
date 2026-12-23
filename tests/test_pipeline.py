import numpy as np
import pytest

pytest.importorskip("PySide6")

from emerus.assistant.engine import Engine
from emerus.audio.pipeline import Components, VoicePipeline, _Guess
from emerus.storage.db import Database
from emerus.storage.settings import Settings


class FakeMic:
    def __init__(self):
        self.active = False
        self.opens = 0
        self.frames = []

    def load_utterance(self):
        quiet = [np.zeros(1280, dtype=np.int16)] * 3
        loud = [(np.random.default_rng(0).normal(0, 6000, 1280)).astype(np.int16)] * 10
        self.frames += quiet + loud + quiet * 6

    def open(self):
        self.active = True
        self.opens += 1

    def close(self):
        self.active = False

    def read(self, timeout=0.2):
        if not self.frames:
            self.load_utterance()
        return self.frames.pop(0)


class FakeSTT:
    def __init__(self, texts):
        self.texts = list(texts)
        self.model_path = "x"

    def transcribe(self, audio, prompt=None, names=None):
        assert audio.dtype == np.int16 and len(audio) > 0
        return self.texts.pop(0)


def guess_now(p):
    """Recognize during the pause without a thread, because the pretend microphone runs faster than time."""
    def start(audio):
        g = _Guess(p._transcribe, audio)
        g.run()
        return g
    return start


def make(tmp_path, texts):
    db = Database(tmp_path / "p.db")
    st = Settings(db)
    p = VoicePipeline(Engine(db), Components(stt=FakeSTT(texts), tts=None, wake=None), st.get)
    p.mic = FakeMic()
    p.voice_ok = True
    p._start_guess = guess_now(p)
    p._start_look = lambda audio: _Guess(p._transcribe, audio)  # never answered; see test_early.py
    return p, db


def test_voice_follow_up_creates_reminder(tmp_path):
    p, db = make(tmp_path, ["Remind me to call Maya tomorrow at 9.", "AM"])
    replies = []
    p.replied.connect(replies.append)
    p._listen_and_process()
    assert len(db.pending_reminders()) == 1
    assert db.pending_reminders()[0].text == "call Maya"
    assert not p.mic.active  # mic closed after the request


def test_pause_stops_recording(tmp_path):
    p, db = make(tmp_path, ["play x"])
    p._paused.set()
    assert p._record() is None


def test_dictation_routes_speech_to_pad(tmp_path):
    db = Database(tmp_path / "d.db")
    st = Settings(db)
    st.set("feature_dictation", True)
    docs = tmp_path / "Documents"
    docs.mkdir()
    st.set("dictation_folders", [str(docs)])
    texts = ["Start dictation", "remind me to buy a plant", "save as plants in documents", "yes", "stop dictation"]
    p = VoicePipeline(Engine(db, setting=st.get), Components(stt=FakeSTT(texts), tts=None, wake=None), st.get)
    p.mic = FakeMic()
    p.voice_ok = True
    p._start_guess = guess_now(p)
    p._start_look = lambda audio: _Guess(p._transcribe, audio)  # never answered; see test_early.py
    pad = []
    p.dictation_text.connect(pad.append)
    p._listen_and_process()
    assert p.dictating
    for _ in range(4):
        p._listen_and_process(dictation=True)
    assert not p.dictating
    # Dictated words were written down, not treated as a command.
    assert db.pending_reminders() == []
    assert (docs / "plants.txt").read_text(encoding="utf-8") == "remind me to buy a plant\n"
    assert pad[-1] == "remind me to buy a plant"

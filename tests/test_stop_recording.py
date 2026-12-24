"""Stopping a screen recording by voice: without "Hey Emerus", in the dictation pad, and with a very short "stop"."""
import numpy as np
import pytest

pytest.importorskip("PySide6")

from emerus.audio.wakephrase import WakePhrase
from test_pipeline import make

LOUD = np.random.default_rng(0).normal(0, 6000, 1280).astype(np.int16)
QUIET = np.zeros(1280, np.int16)


@pytest.fixture
def loop(tmp_path):
    def build(texts, recording=True):
        p, _db = make(tmp_path, texts)
        p.engine.recording = p.engine.understanding.recording = lambda: recording
        p.did = []
        p.action_after.connect(p.did.append)
        p._keep_talking()
        return p
    return build


def say(p, frames):
    p.mic.frames = [QUIET] * 3 + [LOUD] * frames + [QUIET] * 30
    p._conversation_tick()


def test_a_short_stop(loop):
    p = loop(["Stop."])
    say(p, 2)
    assert p.did == ["record_stop"]


def test_a_click_is_not_a_request(loop):
    p = loop(["Stop."])
    say(p, 1)
    assert p.did == [] and p.c.stt.texts == ["Stop."]  # not even looked at


def test_other_short_sounds_do_nothing(loop):
    p = loop(["Take a screenshot."])
    say(p, 2)
    assert p.did == []


def test_short_sounds_are_ignored_as_before_when_nothing_is_recorded(loop):
    p = loop(["Stop."], recording=False)
    say(p, 2)
    assert p.did == [] and p.c.stt.texts == ["Stop."]


@pytest.mark.parametrize("said, after", [("Stop the recording.", ["record_stop"]), ("Hey Emerus, stop recording.", ["record_stop"]), ("Stop.", [])])
def test_in_the_dictation_pad(loop, said, after):
    p = loop([])
    p._dictating.set()
    p._process_text("The first line.", spoken=True)
    p._process_text(said, spoken=True)
    assert p.did == after and p.dictating and "recording" not in p.dictation.text


class Says:
    ready = True

    def __init__(self, text):
        self.text = text

    def transcribe(self, *_a, **_k):
        return self.text


@pytest.mark.parametrize("said, recording, wakes", [
    ("Stop the recording.", True, True), ("Stop the recording.", False, False), ("Stop.", True, False), ("So I said, stop the recording!", True, False)])
def test_without_hey_emerus(loop, said, recording, wakes):
    p = loop([], recording)
    w = WakePhrase(Says(said))
    w.recording, w.ends_recording = p.engine.recording, p.engine.ends_recording
    assert any([w.detect(f) for f in [QUIET] * 5 + [LOUD, LOUD // 4] * 10 + [QUIET] * 10]) == wakes
    assert not wakes or w.remainder == said

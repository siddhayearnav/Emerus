import sys
import types

import numpy as np
import pytest

from emerus.audio import tts
from emerus.audio.tts import (KOKORO_PACE, OPENINGS, PAUSE, KokoroBackend, PiperBackend, TextToSpeech, speech_pieces,
                              split_sentences, trim_silence)
from emerus.storage.settings import DEFAULTS


class FakeStream:
    played = []

    def __init__(self, samplerate, channels, dtype, latency):
        self.rate = samplerate

    def start(self): ...
    def stop(self): ...
    def abort(self): ...
    def close(self): ...

    def write(self, block):
        FakeStream.played.append((self.rate, len(block)))


class FakeVoice:
    def __init__(self, name, fails=False, present=True, error=None):
        self.name, self.fails, self.present, self.error = name, fails, present, error
        self.made = []

    def check(self):
        return self.present, f"Voice ready ({self.name})" if self.present else f"{self.name} not found."

    def load(self):
        if self.fails:
            raise RuntimeError("bad file")

    def synthesize(self, text):
        self.made.append(text)
        if self.error:
            raise self.error
        yield np.full(2400, 1000, dtype=np.int16), 24000


@pytest.fixture(autouse=True)
def sound(monkeypatch):
    FakeStream.played = []
    monkeypatch.setitem(sys.modules, "sounddevice",
                        types.SimpleNamespace(OutputStream=FakeStream, stop=lambda: None))
    monkeypatch.setattr(TextToSpeech, "_prepare_openings", lambda self: None)


def _names(voice):
    return [b.voice if isinstance(b, KokoroBackend) else b.voice_path.stem for b in voice._backends]


def test_joe_is_the_default_and_lessac_the_backup(tmp_path):
    voice = TextToSpeech.from_settings(tmp_path, DEFAULTS.__getitem__)
    assert all(isinstance(b, PiperBackend) for b in voice._backends)
    assert _names(voice) == ["en_US-joe-medium", "en_US-lessac-medium"]


def test_onyx_when_chosen(tmp_path):
    voice = TextToSpeech.from_settings(tmp_path, {**DEFAULTS, "voice_engine": "kokoro"}.__getitem__)
    assert _names(voice) == ["am_onyx", "en_US-joe-medium", "en_US-lessac-medium"]


def test_the_same_voice_is_not_its_own_backup(tmp_path):
    get = {**DEFAULTS, "piper_voice_file": "en_US-lessac-medium.onnx"}.__getitem__
    assert _names(TextToSpeech.from_settings(tmp_path, get)) == ["en_US-lessac-medium"]


@pytest.mark.parametrize("broken", [{"fails": True}, {"present": False}])
def test_backup_voice_takes_over(broken):
    voice = TextToSpeech(FakeVoice("onyx", **broken), FakeVoice("lessac"))
    voice.load()
    ok, msg = voice.check()
    assert ok and "lessac" in msg and "backup" in msg
    voice.speak("Hello.")
    assert FakeStream.played


def test_no_voice_at_all_raises():
    voice = TextToSpeech(FakeVoice("onyx", present=False), FakeVoice("lessac", present=False))
    with pytest.raises(RuntimeError, match="onyx not found. lessac not found."):
        voice.load()
    assert not voice.ready


def test_speaks_every_sentence_and_stops_early():
    voice = TextToSpeech(FakeVoice("onyx"))
    voice.load()
    voice.speak("One. Two. Three.")
    assert sum(n for _, n in FakeStream.played) == 3 * 2400 + 2 * int(24000 * PAUSE)  # no pause at the end
    FakeStream.played = []
    original = FakeStream.write
    try:
        FakeStream.write = lambda self, block: (original(self, block), voice.stop())
        voice.speak("One. Two. Three.")
    finally:
        FakeStream.write = original
    assert len(FakeStream.played) == 1


def test_a_failure_while_speaking_is_reported():
    voice = TextToSpeech(FakeVoice("onyx", error=ValueError("broke")))
    voice.load()
    with pytest.raises(ValueError):
        voice.speak("Hello.")


def test_split_sentences():
    assert split_sentences("Set for 5 PM. Anything else?") == ["Set for 5 PM.", "Anything else?"]
    assert split_sentences("It is 5 p.m. now.") == ["It is 5 p.m. now."]
    assert split_sentences(" ... ") == []


def test_speed_reaches_both_voices(tmp_path):
    voice = TextToSpeech.from_settings(
        tmp_path, {**DEFAULTS, "voice_speed": 1.4, "voice_engine": "kokoro"}.__getitem__)
    assert [b.speed for b in voice._backends] == [1.4 * KOKORO_PACE, 1.4, 1.4]
    assert DEFAULTS["voice_speed"] > 1


@pytest.mark.parametrize("text, pieces", [
    ("Okay. I'll remind you to call Sam at 5 PM.", ["Okay.", "I'll remind you to call Sam at 5 PM."]),
    ("Got it: essay, due Friday at 6 PM.", ["Got it:", "essay, due Friday at 6 PM."]),
    ("You have 2 reminders today: gym at 6 PM and pay rent. Done.",
     ["You have 2 reminders today:", "gym at 6 PM and pay rent.", "Done."]),
    ("Okay, cancelled.", ["Okay, cancelled."]),
    ("It's 5:30 PM.", ["It's 5:30 PM."]),
    ("", []),
])
def test_speech_starts_with_a_short_piece(text, pieces):
    assert speech_pieces(text) == pieces


def test_repeated_speech_is_made_once():
    fake = FakeVoice("onyx")
    voice = TextToSpeech(fake)
    voice.load()
    voice.speak("Okay. First.")
    voice.speak("Okay. Second.")
    assert fake.made == ["Okay.", "First.", "Second."]


def test_openings_are_ready_before_they_are_needed(monkeypatch):
    monkeypatch.undo()
    monkeypatch.setitem(sys.modules, "sounddevice", types.SimpleNamespace(OutputStream=FakeStream))
    fake = FakeVoice("onyx")
    voice = TextToSpeech(fake)
    voice._active = fake
    voice._prepare_openings()
    assert fake.made == OPENINGS


def test_trim_silence():
    quiet, loud = np.zeros(12000, dtype=np.int16), np.full(2400, 9000, dtype=np.int16)
    assert len(trim_silence(np.concatenate([quiet, loud, quiet]), 24000)) == 2400 + 2 * 960
    assert len(trim_silence(quiet, 24000)) == 0
    assert len(trim_silence(np.zeros(0, dtype=np.int16), 24000)) == 0

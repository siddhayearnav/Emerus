import json
import time

import numpy as np
import pytest

pytest.importorskip("PySide6")

from emerus.assistant import rules
from emerus.assistant.engine import Engine
from emerus.assistant.understand import Understanding
from emerus.audio import pipeline as pl
from emerus.audio.pipeline import Components, VoicePipeline, _Guess
from emerus.storage.db import Database
from emerus.storage.settings import Settings

U = Understanding()
RNG = np.random.default_rng(0)
QUIET = np.zeros(1280, dtype=np.int16)


def loud(n=10):
    return [RNG.normal(0, 6000, 1280).astype(np.int16) for _ in range(n)]


class Mic:
    """Each read is 80 ms on a pretend clock."""

    def __init__(self, clock):
        self.clock, self.frames_left, self.active = clock, [], False

    def open(self):
        self.active = True

    def close(self):
        self.active = False

    def read(self, timeout=0.2):
        self.clock[0] += 0.08
        return self.frames_left.pop(0) if self.frames_left else QUIET


class STT:
    def __init__(self):
        self.texts = []

    def transcribe(self, audio, prompt=None, names=None):
        return self.texts.pop(0)


class Wake:
    phrase, _noise = "Hey Emerus", 0.0


class TTS:
    ready = True

    def __init__(self):
        self.spoken, self.played = [], []

    def speak(self, t):
        self.spoken.append(t)

    def play(self, a, r):
        self.played.append(len(a) / r)

    def stop(self):
        pass


@pytest.fixture
def p(tmp_path, monkeypatch):
    clock = [100.0]
    monkeypatch.setattr(pl.time, "monotonic", lambda: clock[0])
    db = Database(tmp_path / "x.db")
    st = Settings(db)
    v = VoicePipeline(Engine(db, setting=st.get, set_setting=st.set, understanding=U),
                      Components(stt=STT(), tts=TTS(), wake=Wake()), st.get)
    v.mic = Mic(clock)
    v.voice_ok = v.wake_ok = True

    def guess(audio):  # recognized at once: this microphone runs faster than real time
        g = _Guess(v._transcribe, audio)
        g.run()
        return g
    v._start_guess = guess
    v._start_look = lambda audio: _Guess(v._transcribe, audio)  # never answered; see test_early.py
    v.clock, v.replies, v.ended = clock, [], []
    v.replied.connect(v.replies.append)
    v.conversation_ended.connect(lambda: v.ended.append(clock[0]))
    return v


def say(p, text, frames=10):
    p.mic.frames_left += [QUIET] * 5 + loud(frames) + [QUIET] * 14
    p.c.stt.texts.append(text)


def test_several_requests_after_one_wake(p):
    p._keep_talking()
    say(p, "What time is it?")
    p._tick()
    say(p, "Remind me to stretch in 20 minutes")
    p._tick()
    assert len(p.replies) == 2 and p.replies[0].startswith("It's")
    assert len(p.engine.db.pending_reminders()) == 1


def test_ends_after_a_quiet_spell(p):
    p._keep_talking()
    start = p.clock[0]
    for _ in range(5):
        if not p.ended:
            p._tick()
    assert len(p.ended) == 1 and 6.9 <= p.ended[0] - start <= 8
    assert not p.in_conversation


def test_room_talk_is_ignored_and_does_not_extend(p):
    p._keep_talking()
    until = p._talk_until
    say(p, "he said the food was way too spicy")
    p._tick()
    assert p.replies == [] and p.c.tts.spoken == [] and p._talk_until == until


def test_a_click_is_not_transcribed(p):
    p._keep_talking()
    p.mic.frames_left += [QUIET] * 5 + loud(1) + [QUIET] * 14
    p._tick()  # would fail in STT.transcribe: no text queued
    assert p.replies == []


def test_closing_the_popup_ends_it(p):
    p._keep_talking()
    p.dismiss()
    assert not p.in_conversation


def test_greeting_does_not_trigger_itself(p):
    p._greetings = [(pl.GREETINGS[0], np.ones(24000, dtype=np.int16), 24000)]
    p._greet()
    p._keep_talking()
    assert p.replies == [pl.GREETINGS[0]] and p.c.tts.played == [1.0]
    p.mic.frames_left += loud(12)  # the speaker, heard by the microphone, for about a second
    p.c.stt.texts.append(pl.GREETINGS[0])  # looked at once, in case you spoke over it
    for _ in range(5):
        if not p.ended:
            p._tick()
    assert p.replies == [pl.GREETINGS[0]] and p.ended


def test_talking_over_the_greeting(p):
    p._greetings = [(pl.GREETINGS[0], np.ones(24000, dtype=np.int16), 24000)]
    p._greet()
    p._keep_talking()
    p.mic.frames_left += loud(26) + [QUIET] * 14
    p.c.stt.texts.append("Hey, how can I help? What time is it?")
    p._tick()
    assert p.replies[-1].startswith("It's")


@pytest.mark.parametrize("heard,want", [
    ("Hey! How can I help? Open Spotify.", "Open Spotify"), ("can I help open Spotify", "open Spotify"),
    ("How can I help?", ""), ("Hi, what can I do for you? Play Drake", "Play Drake"),
    ("open Spotify", "open Spotify"), ("help", "help"), ("Hey, how are you", "Hey, how are you"),
])
def test_without_greeting(heard, want):
    assert VoicePipeline._without_greeting(heard) == want


def test_lyrics_need_a_clear_command(p):
    p.engine.music_is_on = lambda: True
    p._keep_talking()
    say(p, "I can't hear you over the music baby")
    p._tick()
    assert p.replies == []
    say(p, "Pause the music")
    p._tick()
    assert p.replies


def test_confirmations_are_shown_not_spoken(p):
    class Closer:
        supported = True

        def close(self, name):
            from emerus.assistant.closeapp import CLOSED, Result
            return Result(CLOSED, "Google Chrome")

    p.engine.closer = Closer()
    p._process_text("close chrome", spoken=True)
    assert p.replies == ["Closed Google Chrome."] and p.c.tts.spoken == []
    p._process_text("close chrome and set a timer for 5 minutes", spoken=True)
    assert len(p.c.tts.spoken) == 1 and "Closed" not in p.c.tts.spoken[0]


@pytest.mark.parametrize("said,query", [
    ("play some Arijit Singh", "Arijit Singh"), ("play Arijit Singh", "Arijit Singh"), ("play some Arijit Singh songs", "Arijit Singh"),
    ("play Drake's songs", "Drake"), ("play some songs by Drake", "Drake"), ("play the artist Coldplay", "Coldplay"),
    ("play something by The Weeknd", "The Weeknd"), ("play some music by Drake", "Drake"), ("play Taylor Swift music", "Taylor Swift"),
    ("play some sad songs", "sad songs"), ("play love songs", "love songs"), ("play some music", "music"), ("play Rap God", "Rap God"),
    ("play Song 2", "Song 2"), ("play Hindi songs", "Hindi songs"), ("play Blinding Lights", "Blinding Lights"),
])
def test_artists(said, query):
    assert rules.match(said).args["query"] == query


def test_a_request_finished_in_a_second_breath(p):
    from emerus.assistant.understand import Understanding as Und
    assert [i.action for i in Und().plan("and play Shape of You")] == ["music_play"]


def test_settings_has_the_quiet_time(tmp_path):
    from pathlib import Path
    src = (Path(pl.__file__).parent.parent / "ui" / "main_window.py").read_text(encoding="utf-8")
    assert "    QSpinBox,\n" in src and 'self.s.set("conversation_seconds"' in src


# ------------------------------------------------ act first, then talk
@pytest.fixture
def order(p):
    """What happened, in order: replies shown, actions carried out, words spoken."""
    log = []
    p.replied.connect(lambda t: log.append("shown"))
    p.action_after.connect(log.append)
    p.dictation_active.connect(lambda on: log.append("pad" if on else "pad closed"))
    p.paused_changed.connect(lambda on: log.append("mic off" if on else "mic on"))
    p.c.tts.speak = lambda t: log.append(t)
    for f in ("feature_lockin", "feature_dictation", "feature_dnd", "feature_routines"):
        p.engine.set_setting(f, True)
    p.engine.set_setting("lockin_blocked_sites", [])
    return log


@pytest.mark.parametrize("text,want", [
    ("lock in", ["shown", "lockin", "Locked in."]),
    ("unlock", ["shown", "unlock", "Lock-in wasn't on."]),
    ("start dictation", ["shown", "pad", "Dictation on."]),
    ("do not disturb", ["shown", "Do not disturb is on until you turn it off."]),
    ("take a screenshot", ["shown", "screenshot"]),
    ("stop listening", ["shown", "Okay, I've stopped listening. Click the microphone when you need me.", "mic off"]),
    ("bake me a cake", ["shown", "Sorry, I can't do that."]),
])
def test_acts_before_it_talks_and_keeps_it_short(p, order, text, want):
    p._process_text(text, spoken=True)
    assert order == want


def test_a_routine_turns_the_microphone_off_last(p, order):
    p.engine.set_setting("routines", [{"name": "deep work", "steps": ["lock in", "stop listening"]}])
    p._process_text("start deep work", spoken=True)
    assert order[:2] == ["shown", "lockin"] and order[-1] == "mic off" and len(order) == 4


def test_the_full_text_is_still_shown(p, order):
    p._process_text("lock in", spoken=True)
    assert p.replies == ["Locked in. I'll hold reminders and alerts. Say unlock when you're done."]


# ------------------------------------------------ how long requests took
def test_times_are_kept_without_what_was_said(p, tmp_path):
    p.times.file = tmp_path / "t.json"
    p._keep_talking()
    say(p, "Remind me to buy a surprise cake in 20 minutes")
    p._tick()
    p._process_text("what time is it", spoken=False)
    text = p.times.file.read_text(encoding="utf-8")
    rows = json.loads(text)
    assert [r["request"] for r in rows] == ["create_reminder", "get_time"] and "cake" not in text
    assert 0.4 <= rows[0]["understood"] <= 0.9 and rows[1]["understood"] is None and rows[0]["done"] == 0
    for _ in range(60):
        p.times.add("get_time", 0.5, 0.1, 1)
    assert len(json.loads(p.times.file.read_text(encoding="utf-8"))) == 40


def test_times_never_get_in_the_way(p, tmp_path):
    p.times.file = tmp_path / "missing" / "t.json"
    p._process_text("what time is it", spoken=True)
    assert p.replies


# ---- no wake word while the popup shows
def test_listens_as_long_as_the_popup_shows(p):
    p.set_showing(True)  # opened from the tray or with the shortcut: no "Hey Emerus" before
    p._tick()
    say(p, "What time is it?")
    p._tick()
    assert p.replies[0].startswith("It's")
    for _ in range(30):  # far longer than the quiet time, because the mouse is on it
        p._tick()
    assert p.in_conversation and p.ended == []
    say(p, "Remind me to stretch in 20 minutes")
    p._tick()
    assert len(p.engine.db.pending_reminders()) == 1


def test_hiding_the_popup_needs_the_wake_word_again(p):
    p.set_showing(True)
    p._tick()
    p.set_showing(False)
    p._talk_until = min(p._talk_until, p.clock[0])  # what end_conversation() does
    p._tick()
    assert not p.in_conversation and p.ended


def test_the_popup_can_still_hide(p):
    p.set_showing(True)
    p._tick()
    p.clock[0] += 10
    assert not p.expects_you  # or it would wait for you and you for it


def test_a_showing_popup_does_not_open_a_muted_microphone(p):
    p.wake_ok = False  # listening for the wake word is turned off
    p.set_showing(True)
    assert not p.in_conversation
    p.wake_ok = True
    p._paused.set()
    assert not p.in_conversation


def test_an_unclear_command_is_asked_about(p):
    p._keep_talking()
    say(p, "Walk in.")
    p.c.stt.texts.append("no")
    p.mic.frames_left += [QUIET] * 5 + loud(10) + [QUIET] * 14
    p._tick()
    assert p.replies[0].startswith("Did you mean")

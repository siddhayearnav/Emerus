"""How soon Emerus reacts, on a pretend clock where each microphone frame is 80 ms."""
import numpy as np
import pytest

pytest.importorskip("PySide6")

from emerus.assistant.engine import Engine
from emerus.assistant.understand import Understanding
from emerus.audio import pipeline as pl
from emerus.audio.pipeline import Components, VoicePipeline
from emerus.audio.stt import SpeechToText
from emerus.audio.wakephrase import WakePhrase, could_be_wake, match_wake
from emerus.storage.db import Database
from emerus.storage.settings import Settings

U = Understanding()
RNG = np.random.default_rng(0)
QUIET = [np.zeros(1280, dtype=np.int16)]
RECOGNIZE = 0.5  # seconds one recognition takes in these tests


def voice(seconds, level=6000):
    """Goes up and down the way speech does."""
    return [RNG.normal(0, level * (1 if i % 4 else 0.45), 1280).astype(np.int16) for i in range(round(seconds / 0.08))]


def hum(seconds, level):
    """Steady, like a fan."""
    return [RNG.normal(0, level, 1280).astype(np.int16) for _ in range(round(seconds / 0.08))]


def quiet(seconds):
    return QUIET * round(seconds / 0.08)


class Mic:
    def __init__(self, clock):
        self.clock, self.todo, self.active, self.ready = clock, [], False, []

    def open(self):
        self.active = True

    def close(self):
        self.active = False

    def read(self, timeout=0.2):
        self.clock[0] += 0.08
        while self.ready and self.clock[0] >= self.ready[0][0]:
            self.ready.pop(0)[1].run()
        return self.todo.pop(0) if self.todo else QUIET[0]


class STT:
    """Says what the script holds for that much speech: (seconds of voice, text)."""
    ready = True

    def __init__(self):
        self.script, self.runs = [], 0

    def check(self):
        return True, "ok"

    def transcribe(self, audio, prompt=None, names=None):
        self.runs += 1
        frames = audio[:len(audio) // 1280 * 1280].reshape(-1, 1280).astype(float)
        spoken = float((np.sqrt((frames ** 2).mean(axis=1)) > 1500).sum()) * 0.08
        return [t for s, t in self.script if s <= spoken + 0.05][-1] if self.script else ""


@pytest.fixture
def p(tmp_path, monkeypatch):
    clock = [100.0]
    monkeypatch.setattr(pl.time, "monotonic", lambda: clock[0])
    st = Settings(Database(tmp_path / "x.db"))
    st.set("greet_on_wake", True)
    stt = STT()
    v = VoicePipeline(Engine(st._db, setting=st.get, set_setting=st.set, understanding=U),
                      Components(stt=stt, tts=None, wake=WakePhrase(stt)), st.get)
    v.mic, v.voice_ok, v.wake_ok, v.clock = Mic(clock), True, True, clock
    v.log, v.st = [], st
    v.ended_quietly = []
    v.conversation_ended.connect(lambda: v.ended_quietly.append(clock[0]))
    v.woken.connect(lambda: v.log.append(("popup", clock[0])))
    v.false_alarm.connect(lambda: v.log.append(("false alarm", clock[0])))
    v.heard.connect(lambda t: v.log.append((t, clock[0])))
    v.replied.connect(lambda t: v.log.append(("reply: " + t, clock[0])))

    def start(audio):
        g = pl._Guess(v._transcribe, audio)
        after = max([clock[0]] + [t for t, _ in v.mic.ready])  # the model does one recording at a time
        v.mic.ready.append((after + RECOGNIZE, g))
        return g

    v._start_guess = start
    return v


def run(p, frames, script, ticks=200):
    p.mic.todo = quiet(0.8) + frames
    p.c.stt.script = script
    start = p.clock[0] + 0.8
    for _ in range(ticks):
        p._tick()
    return [(what, round(t - start, 2)) for what, t in p.log]


def test_popup_does_not_wait_for_the_end_of_a_long_request(p):
    log = run(p, voice(3) + quiet(3), [(0, "Hey"), (0.8, "Hey Emerus, set"), (2.9, "Hey Emerus, set an alarm for 6:30 AM")])
    assert log[0][0] == "popup" and log[0][1] <= 1.0
    assert log[1][0] == "set an alarm for 6:30 AM" and log[1][1] <= 3 + 0.9


def test_popup_at_once_and_a_greeting_only_after_three_quiet_seconds(p):
    log = run(p, voice(0.8) + quiet(1.5), [(0, "Hey"), (0.7, "Hey Emerus.")], ticks=24)
    assert log[0][0] == "popup" and log[0][1] - 0.8 <= 0.25  # plus the time recognition takes
    assert log[1][0].startswith("reply: H") and 3.0 <= log[1][1] - 0.8 <= 3.3
    assert len(log) == 2


@pytest.mark.parametrize("pause", [0.7, 1.5, 2.7])
def test_no_greeting_if_you_say_something_first(p, pause):
    log = run(p, voice(0.8) + quiet(pause) + voice(1) + quiet(3),
              [(0, "Hey"), (0.7, "Hey Emerus."), (0.95, "What time is it?")], ticks=60)
    assert [w for w, _ in log[:2]] == ["popup", "What time is it?"]
    assert log[1][1] - (0.8 + pause + 1) <= 0.8
    assert not [w for w, _ in log if w.startswith("reply: H")] and p.ended_quietly


def test_the_wake_phrase_again_is_not_answered_at_once_either(p):
    p._keep_talking()
    log = run(p, voice(0.8) + quiet(1.6) + voice(1) + quiet(3), [(0, "Hey"), (0.7, "Hey Emerus."), (0.95, "What time is it?")], ticks=60)
    assert log[0][0] == "What time is it?" and not [w for w, _ in log if w.startswith("reply: H")]
    p.log.clear()
    p._keep_talking()
    log = run(p, voice(0.8) + quiet(9), [(0, "Hey"), (0.7, "Hey Emerus.")], ticks=3)
    assert len(log) == 1 and log[0][0].startswith("reply: H") and 3.0 <= log[0][1] - 0.8 <= 3.3


@pytest.mark.parametrize("instead", [
    lambda p: p.submit_text("what time is it"), lambda p: p.push_to_talk(), lambda p: p.say("Reminder: stretch"),
    lambda p: p.dismiss(), lambda p: (p.pause(), p.resume()), lambda p: p.st.set("greet_on_wake", False)])
def test_no_late_greeting_after_something_else(p, instead):
    """Typed, clicked, closed, or switched off."""
    p.c.stt.script = [(0, "")]
    if p.st.get("greet_on_wake") and instead.__code__.co_names[:1] == ("st",):
        instead(p)
    p._called(0.6)
    instead(p)
    for _ in range(60):
        p._tick()
    assert not [w for w, _ in p.log if w.startswith("reply: H")]


def test_straight_on_after_a_short_breath_is_not_talked_over(p):
    log = run(p, voice(0.8) + quiet(0.4) + voice(1) + quiet(3),
              [(0, "Hey"), (0.7, "Hey Emerus."), (1.7, "Hey Emerus. What time is it?")])
    assert [w for w, _ in log[:2]] == ["popup", "What time is it"]


def test_clear_request_is_quick_and_unfinished_one_waits(p):
    p._keep_talking()
    log = run(p, voice(1) + quiet(3), [(0, "What time is it?")], ticks=3)
    assert log[0][1] - 1 <= 0.9
    p.log.clear()
    p._keep_talking()
    log = run(p, voice(0.8) + quiet(0.95) + voice(0.8) + quiet(3),
              [(0, "Remind me to"), (1.5, "Remind me to stretch in 20 minutes")], ticks=3)
    assert log[0][0] == "Remind me to stretch in 20 minutes"


def test_going_on_during_recognition_drops_the_first_half(p):
    p._keep_talking()
    log = run(p, voice(1) + quiet(0.6) + voice(1) + quiet(3), [(0, "Open Spotify"), (1.9, "What time is it?")], ticks=3)
    assert [w for w, _ in log if not w.startswith("reply")] == ["What time is it?"]


def test_first_look_can_be_wrong(p):
    log = run(p, voice(2) + quiet(3), [(0, "Hey"), (0.8, "Hey Emerus."), (1.9, "Hey Emma, are you there?")], ticks=60)
    assert [w for w, _ in log] == ["popup", "false alarm"]


def test_other_talk_is_dropped_after_one_look(p):
    run(p, voice(2.4) + quiet(1), [(0, "so anyway I told her that")], ticks=60)
    assert p.log == [] and p.c.stt.runs == 1


def test_request_given_over_the_greeting(p):
    p.c.wake.reset()
    p._ignore_until = p.clock[0] + 0.8 + 2.0  # the greeting plays for 2 seconds
    p._keep_talking()
    log = run(p, voice(1.4) + quiet(3), [(0, "Hey! How can I help? What time is it?")], ticks=3)
    assert log[0][0] == "What time is it" and log[0][1] <= 2.9


def test_noisy_room_does_not_keep_it_waiting(p):
    p._keep_talking()
    log = run(p, voice(1) + hum(6, level=450), [(0, "What time is it?")], ticks=2)
    assert log and log[0][1] - 1 <= 0.9


def test_music_in_the_room_does_not_keep_it_waiting(p):
    p._keep_talking()
    log = run(p, voice(1) + voice(8, level=1500), [(0, "What time is it?")], ticks=2)
    assert log and log[0][1] - 1 <= 1.1


def test_soft_last_words_are_not_lost(p):
    p._keep_talking()
    seen = []
    start = p._start_guess
    p._start_guess = lambda audio: (seen.append(len(audio) / 16000), start(audio))[1]
    run(p, voice(1) + hum(0.24, 1500) + quiet(3), [(0, "What time is it?")], ticks=2)
    assert seen[-1] >= 0.4 + 1 + 0.24


def test_a_fan_that_starts_does_not_hold_the_microphone(p):
    p._keep_talking()
    ended = []
    p.conversation_ended.connect(lambda: ended.append(p.clock[0]))
    start = p.clock[0]
    p.mic.todo = quiet(0.8) + hum(20, level=2000)
    while not ended and p.clock[0] - start < 20:
        p._tick()
    assert ended and ended[0] - start <= 9
    assert p.log == []


def test_wake_phrase_works_over_a_fan(p):
    p.mic.todo = quiet(0.8) + hum(4, level=600)
    for _ in range(60):
        p._tick()
    assert p.log == []
    log = run(p, [f + n for f, n in zip(voice(0.8), hum(0.8, 600))] + hum(3, 600), [(0, "Hey"), (0.7, "Hey Emerus.")], ticks=40)
    assert log[0][0] == "popup"


def test_a_sound_holds_the_popup_only_so_long(p):
    p._sound_since = p.clock[0]
    assert p.recording and p.expects_you
    p.clock[0] += pl.LONGEST_HOLD
    assert p.recording and not p.expects_you


def test_ending_the_conversation_early(p):
    p._keep_talking()
    assert p.expects_you
    p.end_conversation()
    assert not p.expects_you
    ended = []
    p.conversation_ended.connect(lambda: ended.append(1))
    p._tick()
    assert ended and not p.in_conversation


@pytest.mark.parametrize("text,want", [
    ("open Spotify", True), ("open Spotify and", False), ("open Spotify and play", False), ("play some Drake", True),
    ("remind me to call mom", None), ("remind me to call mom at", False), ("remind me to call mom at 5 PM", True),
    ("what time is it?", True), ("turn it down", True), ("close Spotify.", True), ("", None), ("he said the food was", None),
])
def test_sounds_finished(tmp_path, text, want):
    e = Engine(Database(tmp_path / "f.db"), setting=Settings(Database(tmp_path / "g.db")).get, understanding=U)
    assert e.sounds_finished(text) is want


def test_wake_words():
    assert match_wake("Hey Emerus. Hey Emerus, lock in.") == "lock in"
    assert match_wake("Hey Emerus. Hey Emerus.") == ""
    assert match_wake("Emerus, lock in") == "lock in"
    assert match_wake("Emery Christmas to you") is None
    assert match_wake("In Emerus time he said no") is None
    assert could_be_wake("Hey Mars") and could_be_wake("Hey") and not could_be_wake("Hey Emma, are") and not could_be_wake("so anyway I told her")


def test_recognition_is_never_retried_for_short_clips():
    s = SpeechToText("x")
    calls = []

    class Model:
        def transcribe(self, audio, **kw):
            calls.append(kw)
            return []

    s._model = Model()
    s.transcribe(np.zeros(32000, dtype=np.int16))
    s.transcribe(np.zeros(16000 * 14, dtype=np.int16))
    assert [c["temperature_inc"] for c in calls] == [0.0, 0.2] and calls[0]["max_tokens"] == 32

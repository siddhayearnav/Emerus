"""Safe commands start before the sentence is over, on a pretend clock (80 ms per microphone frame)."""
import pytest

pytest.importorskip("PySide6")

from emerus.assistant import early
from emerus.assistant.engine import Engine
from emerus.assistant.myphrases import MyPhrases
from emerus.assistant.understand import Understanding
from emerus.storage.db import Database
from emerus.storage.settings import Settings
from test_response_time import p, quiet, voice  # noqa: F401

HEY = [(0, "Hey"), (0.7, "Hey Emerus.")]


class Music:
    """Songs 1, 2, 3 ... in a player that writes down what it did."""

    def __init__(self, playing=True):
        self.on, self.song, self.log, self.vol = playing, 1, [], 5

    def is_playing(self): return self.on
    def has_queue(self): return True
    def _do(self, what, on=None):
        self.log.append(what)
        self.on = self.on if on is None else on
        return True
    def pause(self): return self.on and self._do("pause", False)
    def resume(self): return not self.on and self._do("resume", True)
    def stop(self): return self._do("stop", False)
    def next(self): self._do("next"); return type("T", (), {"label": "song"})
    def previous(self): self._do("previous")
    def change_volume(self, d): self._do("up" if d > 0 else "down"); return 0.5
    def available(self): return True, ""
    def find(self, q): return []


@pytest.fixture
def v(p):  # noqa: F811
    p.engine.music = p.m = Music()
    for f in ("feature_lockin", "feature_dnd"):
        p.st.set(f, True)
    p.app = []
    p.action_after.connect(p.app.append)
    p._keep_talking()
    p._asked = True
    return p


def say(v, frames, script):
    """One sentence. Returns [(what, seconds after its first word)]."""
    v.log.clear()
    v.mic.todo = quiet(0.8) + frames + quiet(2.4)
    v.c.stt.script = script
    start = v.clock[0] + 0.8
    did = v.m._do
    v.m._do = lambda what, on=None: (v.log.append((what, v.clock[0])), did(what, on))[1]
    v.action_after.connect(lambda a: v.log.append((a, v.clock[0])))
    for _ in range(3):
        v._tick()
    v.m._do = did
    return [(w, round(t - start, 2)) for w, t in v.log]


def when(log, what):
    return [t for w, t in log if w == what]


@pytest.mark.parametrize("text,did", [("Pause.", "pause"), ("Next song.", "next"), ("Volume up.", "up"), ("Turn it down.", "down")])
def test_a_short_command_starts_right_after_the_last_word(v, text, did):
    log = say(v, voice(0.64), [(0, text)])
    assert when(log, did) == [pytest.approx(0.96, abs=0.1)] and v.m.log == [did]  # once, and it took 0.5 s to recognize


def test_lock_in_starts_while_you_are_still_talking_and_takes_the_time(v):
    log = say(v, voice(1.6), [(0, "Lock in"), (1.5, "Lock in for 2 hours")])
    assert when(log, "lockin")[0] < 1.6 and v.app == ["lockin"]  # the animation plays once
    assert v.st.get("lockin_until") not in ("", "on")


def test_next_friday_takes_the_song_back(v):
    say(v, voice(0.64) + quiet(0.4) + voice(1.2), [(0, "Next"), (1.7, "Next Friday at 5 PM remind me to call mom")])
    assert v.m.log == ["next", "previous"]


def test_a_longer_sentence_that_only_starts_like_it_is_left_alone(v):
    say(v, voice(2), [(0, "Next"), (1.9, "Next Friday at 5 PM remind me to call mom")])
    assert v.m.log == []


@pytest.mark.parametrize("said,after,want", [
    ("lock in", "lock the door", ["lockin", "unlock"]), ("hide the music island", "what time is it", ["hide_island", "show_island"])])
def test_the_app_is_put_back_too(v, said, after, want):
    say(v, voice(0.64) + quiet(0.4) + voice(1), [(0, said), (1.5, after)])
    assert v.app == want and v.st.get("lockin_until") == "" and v.st.get("lockin_started") == ""


def test_more_after_it_is_still_done(v):
    say(v, voice(0.64) + quiet(0.4) + voice(1.2), [(0, "Pause the music"), (1.7, "Pause the music and remind me to stretch in 10 minutes")])
    assert v.m.log == ["pause"] and len(v.engine.db.pending_reminders()) == 1


def test_in_one_breath_with_the_wake_phrase(v):
    v._talk_until, v._asked = 0.0, False
    v.mic.todo = quiet(0.8) + voice(1.5) + quiet(3)
    v.c.stt.script = [(0, "Hey"), (0.7, "Hey Emerus."), (1.1, "Hey Emerus. Next song.")]
    for _ in range(60):
        v._tick()
    assert v.m.log == ["next"]


def test_lyrics_do_not_start_anything_early(v):
    v._asked = False
    v.m.on = True
    log = say(v, voice(1.2), [(0, "Pause"), (1.1, "pause and I think of you")])
    assert v.m.log == [] and not when(log, "pause")


def test_nothing_to_do_is_not_undone(v):
    v.m.on = False
    assert early.find(v.engine, "pause") is None and early.find(v.engine, "next song") is None
    assert early.find(v.engine, "resume") is not None


@pytest.mark.parametrize("text", ["stop the music", "play some Drake", "close Spotify", "unlock", "remind me to stretch in 5 minutes",
                                  "take a screenshot", "start dictation", "never mind", "stop listening", "pause and lock in", ""])
def test_everything_else_waits_for_the_end(v, text):
    assert early.find(v.engine, text) is None


def test_lock_in_that_is_on_already_or_stops_music_waits(v):
    v.st.set("lockin_block_music", True)
    assert early.find(v.engine, "lock in") is None
    v.st.set("lockin_block_music", False)
    v.engine.handle("lock in")
    assert early.find(v.engine, "lock in") is None


def test_your_own_phrases(tmp_path):
    db = Database(tmp_path / "e.db")
    st = Settings(db)
    st.set("feature_lockin", True)
    u = Understanding(mine=MyPhrases(lambda: {"lockin_on": ["lock"], "play": ["pause"], "music_next": ["skip it"]}))
    e = Engine(db, music=Music(), setting=st.get, set_setting=st.set, understanding=u)
    assert early.find(e, "lock").action == "lockin_on" and early.find(e, "Skip it.").action == "music_next"
    started = early.start(e, early.find(e, "lock"), "lock")
    reply = early.finish(e, "lock for 2 hours", started)
    assert reply.after is None and st.get("lockin_until") not in ("", "on")


def test_do_not_disturb_and_volume_taken_back(v):
    for text, check in (("do not disturb", lambda: v.st.get("dnd_until") == ""), ("volume up", lambda: v.m.log == ["up", "down"])):
        early.finish(v.engine, "what time is it", early.start(v.engine, early.find(v.engine, text), text))
        assert check()


def test_a_word_that_could_not_be_made_out_changes_nothing(v):
    e = early.start(v.engine, early.find(v.engine, "pause"), "pause")
    assert early.finish(v.engine, "paws", e).text == e.reply.text and v.m.log == ["pause"]


def test_no_extra_look_while_the_processor_is_busy(v):
    v.c.stt.took = 0.8
    looks = []
    v._start_look = looks.append
    say(v, voice(0.64), [(0, "Pause")])
    assert looks == [] and v.m.log == ["pause"]

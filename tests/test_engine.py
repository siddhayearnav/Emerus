from datetime import datetime, timedelta

import pytest

from emerus.assistant.actions import Intent, ValidationError, validate
from emerus.assistant.engine import Engine
from emerus.music.player import MusicPlayer, Track
from emerus.storage.db import Database

NOW = datetime(2026, 12, 16, 8, 0).astimezone()


class FakeMusic(MusicPlayer):
    def __init__(self, tracks):
        self.tracks, self.queue, self.playing = tracks, [], False

    def available(self):
        return (True, "") if self.tracks else (False, "no music")

    def find(self, q):
        return [t for t in self.tracks if q.lower() in t.haystack or q == "music"]

    def play_tracks(self, tracks):
        self.queue, self.playing = tracks, True

    def pause(self):
        was, self.playing = self.playing, False
        return was

    def resume(self):
        if self.playing or not self.queue:
            return False
        self.playing = True
        return True

    def stop(self):
        had = bool(self.queue)
        self.queue, self.playing = [], False
        return had

    def next(self):
        return None

    def change_volume(self, d):
        return 0.5

    def is_playing(self):
        return self.playing

    def has_queue(self):
        return bool(self.queue)


@pytest.fixture
def eng(tmp_path):
    from pathlib import Path

    db = Database(tmp_path / "t.db")
    music = FakeMusic([Track(Path("a.mp3"), "Yellow", "Coldplay", "Parachutes")])
    e = Engine(db, music=music, llm=None, clock=lambda: NOW)
    return e


def test_reminder_asks_am_pm_then_creates(eng):
    r = eng.handle("Remind me to call Maya tomorrow at 9.")
    assert r.expects_answer and "AM or" in r.text
    assert eng.db.pending_reminders() == []
    r = eng.handle("AM")
    assert "call Maya" in r.text and "tomorrow at 9:00 AM" in r.text
    rems = eng.db.pending_reminders()
    assert len(rems) == 1 and rems[0].due_at == NOW.replace(hour=9) + timedelta(days=1)


def test_reminder_full(eng):
    r = eng.handle("hey emerus remind me to water the plants in 20 minutes")
    assert "water the plants" in r.text
    assert eng.db.pending_reminders()[0].due_at == NOW + timedelta(minutes=20)


def test_reminder_missing_time_and_cancel(eng):
    r = eng.handle("remind me to buy milk")
    assert r.expects_answer and "When" in r.text
    r = eng.handle("never mind")
    assert "cancel" in r.text.lower()
    assert eng.db.pending_reminders() == []


def test_reminder_past_time_asks(eng):
    r = eng.handle("remind me to stretch at 7 am")
    assert r.expects_answer and "passed" in r.text
    r = eng.handle("tomorrow")
    assert "tomorrow at 7:00 AM" in r.text


def test_list_today(eng):
    eng.handle("remind me to call mom at 5 pm")
    eng.handle("remind me to pay rent tomorrow at 10am")
    r = eng.handle("What reminders do I have today?")
    assert "1 reminder today" in r.text and "call mom" in r.text and "rent" not in r.text


def test_delete_needs_confirmation(eng):
    eng.handle("remind me to call mom at 5 pm")
    r = eng.handle("delete the reminder to call mom")
    assert r.expects_answer and len(eng.db.pending_reminders()) == 1
    r = eng.handle("no")
    assert len(eng.db.pending_reminders()) == 1
    eng.handle("delete the reminder to call mom")
    eng.handle("yes")
    assert eng.db.pending_reminders() == []


def test_music(eng):
    assert "Yellow" in eng.handle("Play Coldplay").text
    assert "Paused" in eng.handle("Pause the music.").text
    assert "Resum" in eng.handle("resume").text
    assert "couldn't find" in eng.handle("play nonexistent band").text


def test_unknown_and_disallowed(eng):
    assert "can't" in eng.handle("delete all files on my computer").text
    assert "can't" in eng.handle("run powershell rm -rf").text


def test_validation_rejects_unknown_actions():
    with pytest.raises(ValidationError):
        validate(Intent("run_shell", {"cmd": "format c:"}))
    v = validate(Intent("music_play", {"query": "x", "cmd": "evil"}))
    assert "cmd" not in v.args
    with pytest.raises(ValidationError):
        validate(Intent("list_reminders", {"range": "; DROP TABLE"}))


def test_llm_times_are_not_trusted(eng):
    class FakeLLM:
        def parse_intent(self, text):
            return Intent("create_reminder", {"text": "feed cat", "when_text": "tomorrow at 9 am"}, "llm")

    eng.llm = FakeLLM()
    r = eng.handle("I need to not forget the cat food thing")  # no time said by the user
    assert r.expects_answer and eng.db.pending_reminders() == []


def test_pause_listening(eng):
    r = eng.handle("stop listening")
    assert r.after == "pause"

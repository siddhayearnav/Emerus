"""Opening Spotify for real: the window has to come up in front, whatever state Spotify was in."""

import pytest

from emerus.assistant.engine import Engine
from emerus.music import spotify as sp
from emerus.storage.db import Database
from emerus.storage.settings import DEFAULTS


class Desk:
    """closed, tray (a hidden window), minimized, behind or front. Asks before `deaf` seconds are lost."""

    def __init__(self, state, start=4.0, deaf=0, stubborn=0, installed=True):
        self.t, self.state, self.start, self.deaf, self.stubborn, self.installed = 0.0, state, start, deaf, stubborn, installed
        self.asked, self.asks, self.focused, self.keys_ = None, 0, 0, []
        self.title = "Spotify Premium"

    def open_uri(self, uri):
        if not self.installed:
            raise OSError("no handler")
        self.asks += 1
        if self.asks > self.deaf and self.asked is None:
            self.asked = self.t

    def open_app(self):
        self.open_uri("")

    def spotify_window(self):
        if self.state in ("minimized", "behind", "front"):
            return 7, self.title, True
        if self.asked is not None and self.t - self.asked >= (self.start if self.state == "closed" else 0.3):
            self.state = "behind"
            return 7, self.title, True
        return (7, self.title, False) if self.state == "tray" else None

    def in_front(self):
        return self.state == "front"

    def focus(self, hwnd):
        self.focused += 1
        if self.focused > self.stubborn:
            self.state = "front"

    def keys(self, *vks):
        self.keys_ += vks

    def media(self, hwnd, cmd):
        self.keys_.append(cmd)


def engine(tmp_path, desk):
    s = {**DEFAULTS, "feature_app_launcher": True}
    return Engine(Database(tmp_path / "o.db"), setting=s.get, set_setting=s.__setitem__,
                  spotify=sp.Spotify(desk, sleep=lambda x: setattr(desk, "t", desk.t + x), clock=lambda: desk.t))


@pytest.mark.parametrize("state", ["closed", "tray", "minimized", "behind", "front"])
@pytest.mark.parametrize("said", ["open spotify", "Open Spotify.", "open sportify", "can you open spotify for me", "switch to spotify", "start spotify"])
def test_it_comes_up_in_front(tmp_path, state, said):
    d = Desk(state)
    r = engine(tmp_path, d).handle(said)
    assert d.state == "front" and r.text == "Spotify is open."
    assert d.asks == (1 if state in ("closed", "tray") else 0)


def test_a_missed_request_is_repeated(tmp_path):
    d = Desk("closed", deaf=1)
    assert engine(tmp_path, d).handle("open spotify").text == "Spotify is open." and d.asks == 2


def test_it_says_so_when_nothing_happens(tmp_path):
    assert "hasn't shown up" in engine(tmp_path, Desk("closed", start=999)).handle("open spotify").aloud
    assert "behind your other windows" in engine(tmp_path, Desk("behind", stubborn=99)).handle("open spotify").aloud
    assert "Is it installed" in engine(tmp_path, Desk("closed", installed=False)).handle("open spotify").aloud


@pytest.mark.parametrize("said, action, args", [
    ("previous song", "music_previous", {}), ("play the previous song", "music_previous", {}), ("go back a song", "music_previous", {}),
    ("play the last song again", "music_previous", {}), ("repeat this song", "music_previous", {"again": True}), ("play that song again", "music_previous", {"again": True}),
    ("replay that", "music_previous", {"again": True}), ("set the volume to 50", "volume_set", {"level": 50}), ("turn it down to 20 percent", "volume_set", {"level": 20}),
    ("volume 80", "volume_set", {"level": 80}), ("turn the volume up to 70", "volume_set", {"level": 70}), ("press next", "music_next", {}), ("mute", "music_pause", {}),
    ("hello", "chat", None), ("are you there", "chat", None), ("take a note", "start_dictation", {}), ("type a note", "start_dictation", {}),
    ("next song", "music_next", {}), ("turn it down", "music_volume", {"direction": "down"})])
def test_new_words(tmp_path, said, action, args):
    e = engine(tmp_path, Desk("front"))
    i = e._understand(said)
    assert i.action == action and (args is None or i.args == args)


@pytest.mark.parametrize("said", ["hello", "hi there", "how are you"])
def test_small_talk_in_the_room_is_ignored(tmp_path, said):
    e = engine(tmp_path, Desk("front"))
    assert not e.is_request(said) and e.is_request(said, asked=True)


def test_volume_works_whatever_makes_the_sound(tmp_path):
    d = Desk("closed")
    e = engine(tmp_path, d)
    e.handle("turn it up")
    assert d.keys_ == [sp.VK_VOL_UP] * 5
    d.keys_.clear()
    assert e.handle("set the volume to 40").text == "Volume 40 percent."
    assert d.keys_ == [sp.VK_VOL_DOWN] * 50 + [sp.VK_VOL_UP] * 20


def test_previous_presses_twice_when_the_first_only_restarts(tmp_path):
    d = Desk("front")
    d.title = "Drake - One Dance"

    def media(hwnd, cmd):
        d.keys_.append(cmd)
        if len(d.keys_) == 2:
            d.title = "SZA - Snooze"

    d.media = media
    assert engine(tmp_path, d).handle("previous song").text == "Playing SZA - Snooze." and d.keys_ == [sp.CMD_PREVIOUS] * 2


def test_an_app_you_have_is_never_taken_for_a_misheard_command(tmp_path):
    e = engine(tmp_path, Desk("front"))
    for name in ("spotify", "chrome", "discord", "whatsapp", "vs code"):
        for verb in ("start", "open", "launch", "open up", "run"):
            assert e._understand(f"{verb} {name}").action == "open_app", (verb, name)


@pytest.mark.parametrize("heard", ["Often Spotify.", "Open, Spotify.", "Opens Spotify", "Spotify", "And Spotify.", "Open Spotify bro", "open spotify and"])
def test_ways_open_spotify_is_heard(tmp_path, heard):
    i = engine(tmp_path, Desk("front"))._understand(engine(tmp_path, Desk("front")).understanding.fix_transcript(heard, ["Spotify"]))
    assert i.action == "open_app" and i.args["name"].lower() == "spotify"


def test_stop_dictation_never_starts_it(tmp_path):
    r = engine(tmp_path, Desk("front")).handle("stop dictation")
    assert r.text == "Dictation isn't on." and not r.after


@pytest.mark.parametrize("said, action", [("open spotify", "open_app"), ("what time is it", "tell_time"), ("next song", "music_next")])
def test_a_delete_question_doesnt_swallow_the_next_request(tmp_path, said, action):
    e = engine(tmp_path, Desk("closed"))
    e.handle("remind me to call mom at 5 pm tomorrow")
    assert "confirm" in e.handle("cancel my call mom reminder").text
    r = e.handle(said)
    assert "delete anything" not in r.text and not e.has_pending
    assert len(e.db.pending_reminders()) == 1  # nothing is deleted without a yes


@pytest.mark.parametrize("said, left", [("yes", 0), ("yes please", 0), ("no", 1), ("never mind", 1), ("cancel", 1)])
def test_a_delete_question_still_needs_a_yes(tmp_path, said, left):
    e = engine(tmp_path, Desk("closed"))
    e.handle("remind me to call mom at 5 pm tomorrow")
    e.handle("cancel my call mom reminder")
    e.handle(said)
    assert len(e.db.pending_reminders()) == left and not e.has_pending


class DeafToLinks(Desk):
    """What the log of 23 December shows: a closed Spotify started by a link stays out of sight until it's started like an app."""

    def open_uri(self, uri):
        self.asks += 1
        if self.state == "closed" and self.asked is None:
            self.state = "tray"

    def open_app(self):
        self.asks += 1
        self.asked = self.t if self.asked is None else self.asked


def test_a_closed_spotify_is_started_the_way_that_shows_it(tmp_path):
    d = DeafToLinks("closed", start=1.0)
    assert engine(tmp_path, d).handle("open spotify").text == "Spotify is open."
    assert d.t <= 1.5 and d.asks == 1


def test_a_spotify_that_starts_out_of_sight_is_asked_again_soon(tmp_path):
    d = Desk("closed")
    d.open_app = lambda: (setattr(d, "state", "tray"), setattr(d, "asks", d.asks + 1))
    assert engine(tmp_path, d).handle("open spotify").text == "Spotify is open."
    assert d.t <= 2.5 and d.asks == 2

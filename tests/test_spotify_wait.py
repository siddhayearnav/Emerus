"""Starting a song takes as long as Spotify needs, and no longer. Everything runs on a pretend clock."""

import json
import time

import pytest

from emerus.assistant.engine import Engine
from emerus.music import spotify as sp
from emerus.music.spotify_buttons import FAILURES, Button, WindowsButtons, last_song
from emerus.storage.db import Database


class Desk:
    """A Spotify that isn't running yet. Its window shows `window` seconds after it's opened, its
    buttons `page` seconds after that, and the plain Play works `ready` seconds after that."""

    def __init__(self, window=3.0, page=1.0, ready=0.5, last="Drake - One Dance", results=None, forgets=False,
                 readable=True, react=0.3, running=False):
        self.t, self.window, self.page, self.ready, self.last = 0.0, window, page, ready, last
        self.results, self.forgets, self.readable, self.react = results or {}, forgets, readable, react
        self.opened = 0.0 if running else None
        self.search, self.starting, self.presses, self.links, self.front = None, None, [], [], False
        if running:
            self.window = self.page = self.ready = 0.0

    @property
    def title(self):
        if self.starting and self.t >= self.starting[0]:
            return self.starting[1]
        return "Spotify Premium"

    def begin(self, song, by):
        self.presses.append((round(self.t, 2), by))
        self.starting = (self.t + self.react, song)

    def open_uri(self, uri):
        self.links.append((round(self.t, 2), uri))
        first = self.opened is None
        if first:
            self.opened = self.t
        if uri != "spotify:" and not (first and self.forgets):
            self.search = self.t

    def age(self):
        return self.t - self.opened - self.window if self.opened is not None else -1.0

    def spotify_window(self):
        return (7, self.title, True) if self.age() >= 0 else None

    def play_buttons(self, hwnd):
        self.t += 0.1  # looking takes a moment
        if not self.readable:
            return None
        age = self.age() - self.page
        if age < 0:
            return []
        playing = self.starting is not None
        out = [Button("Play Daily Mix 1", lambda: self.begin("Coldplay - Yellow", "Daily Mix 1"), top=300),
               Button("Pause" if playing else "Play", lambda: self.begin(self.last, "Play"),
                      enabled=bool(self.last) and age >= self.ready, top=900)]
        if self.search is not None and self.t - self.search >= 0.8 and self.age() >= self.page:
            out += [Button(n, lambda s=s, n=n: self.begin(s, n), top=400) for n, s in self.results.items()]
        return out

    @property
    def button_names(self):
        return ["Home", "Play Daily Mix 1", "More options for Black Beatles by Rae Sremmurd"]

    def in_front(self):
        return self.front

    def focus(self, hwnd):
        pass

    def keys(self, *vks):
        pass

    def type_text(self, t):
        pass

    def media(self, hwnd, cmd):
        if self.age() >= self.page + self.ready:
            if self.starting:
                self.starting = None  # it's a switch: pressed again, it pauses
                self.presses.append((round(self.t, 2), "paused"))
            else:
                self.begin(self.last, "play key")


def ask(tmp_path, desk, text):
    def sleep(s):
        desk.t += s

    s = sp.Spotify(desk, sleep=sleep, clock=lambda: desk.t, note=tmp_path / "note.json")
    r = Engine(Database(tmp_path / "e.db"), setting={}.get, spotify=s).handle(text)
    return r.text, desk.t, json.loads((tmp_path / "note.json").read_text(encoding="utf-8"))


def test_open_spotify_and_play_a_song_starts_the_moment_it_can(tmp_path):
    d = Desk()  # ready 4.5 seconds after it's opened
    text, took, note = ask(tmp_path, d, "open Spotify and play a song")
    assert text == "Playing One Dance by Drake on Spotify."
    assert took <= 4.5 + 0.8 and len(d.presses) == 1
    assert note["seconds"]["window"] == pytest.approx(3, abs=0.3) and note["spotify was open"] is False


def test_nothing_was_on_before_so_it_takes_what_spotify_offers(tmp_path):
    d = Desk(last="")
    text, took, _ = ask(tmp_path, d, "open Spotify and play some music")
    assert text == "Playing Yellow by Coldplay on Spotify." and took <= 4 + 4 + 1


def test_a_slow_start_is_not_paused_by_pressing_again(tmp_path):
    d = Desk(react=6)
    assert ask(tmp_path, d, "open Spotify and play a song")[0].startswith("Playing One Dance")
    assert len(d.presses) == 1


def test_already_open_is_quick(tmp_path):
    d = Desk(running=True)
    text, took, note = ask(tmp_path, d, "play a song on Spotify")
    assert text.startswith("Playing One Dance") and took <= 0.6 and d.presses[0][1] == "play key"
    assert note["how"] == "play key"


def test_play_key_that_does_nothing_is_followed_by_the_button(tmp_path):
    d = Desk(running=True)
    d.media = lambda hwnd, cmd: None
    text, took, _ = ask(tmp_path, d, "play a song on Spotify")
    assert text.startswith("Playing One Dance") and took <= 2.5


def test_buttons_that_cannot_be_read(tmp_path):
    d = Desk(readable=False)
    text, took, _ = ask(tmp_path, d, "open Spotify and play a song")
    assert text.startswith("Playing One Dance") and "paused" not in [by for _, by in d.presses] and took <= 9


BEATLES = {"Play Black Beatles by Rae Sremmurd, Gucci Mane": "Rae Sremmurd - Black Beatles", "Play The Beatles": "The Beatles - Help!"}


def test_a_song_in_a_spotify_that_was_closed(tmp_path):
    d = Desk(results=BEATLES)
    text, took, note = ask(tmp_path, d, "open Spotify and play Black Beatles")
    assert text == "Playing Black Beatles by Rae Sremmurd on Spotify." and took <= 4 + 1.2
    assert note["how"] == "button: Play Black Beatles by Rae Sremmurd, Gucci Mane" and "other buttons" not in note


def test_a_search_that_got_lost_while_starting_is_opened_again(tmp_path):
    d = Desk(results=BEATLES, forgets=True)
    text, took, note = ask(tmp_path, d, "open Spotify and play Black Beatles")
    assert text.startswith("Playing Black Beatles") and took <= 4 + sp.SEARCH_AGAIN + 2
    assert [u for _, u in d.links] == ["spotify:search:Black%20Beatles"] * 2 and "searched again" in note["seconds"]


@pytest.mark.parametrize("running,limit", [(True, 6.5), (False, 10.5)])
def test_gives_up_soon_and_notes_what_was_there(tmp_path, running, limit):
    d = Desk(running=running)
    text, took, note = ask(tmp_path, d, "play Black Beatles on Spotify")
    assert "couldn't start it" in text and took <= limit
    assert note["how"].startswith("keyboard, because none of 1 play buttons matched; but Spotify wouldn't come")
    assert note["other buttons"][-1].startswith("More options for Black Beatles")
    assert note["looks"][-1]["play"] == ["Play Daily Mix 1", "Play"]


def test_says_what_it_is_doing_while_you_wait(tmp_path):
    def said(desk, text):
        s = sp.Spotify(desk, sleep=lambda t: setattr(desk, "t", desk.t + t), clock=lambda: desk.t)
        e, out = Engine(Database(tmp_path / f"{text[:6]}{desk.opened}.db"), setting={}.get, spotify=s), []
        e.progress = lambda t: out.append((t, desk.t))
        e.handle(text)
        return out

    assert said(Desk(), "open Spotify and play a song") == [("Opening Spotify…", 0.0)]
    assert said(Desk(results=BEATLES), "play Black Beatles on Spotify") == [("Looking for Black Beatles on Spotify…", 0.0)]
    assert said(Desk(running=True), "play a song on Spotify") == []


@pytest.mark.parametrize("text,shown", [("open Spotify and play some music", True), ("play some music on Spotify", False)])
def test_open_spotify_also_brings_its_window_up(tmp_path, text, shown):
    d = Desk(running=True)
    d.hidden = True  # in the tray
    find, link = d.spotify_window, d.open_uri
    d.spotify_window = lambda: (w := find()) and (w[0], w[1], not d.hidden)
    d.open_uri = lambda uri: (link(uri), setattr(d, "hidden", False))
    text, took, _ = ask(tmp_path, d, text)
    assert text.startswith("Playing One Dance") and took <= 0.8 and [u for _, u in d.links] == ["spotify:"] * shown


def test_last_song_button():
    b = lambda name, top, enabled=True: Button(name, lambda: None, enabled, top)  # noqa: E731
    assert last_song([b("Play", 200), b("Play", 900), b("Play Yellow", 950)]).top == 900
    assert last_song([b("Play", 200), b("Pause", 900)]) is None  # something is starting
    assert last_song([b("Play", 900, enabled=False)]) is None
    assert last_song([]) is None


def test_the_command_that_starts_spotify():
    exe = r"C:\Users\x\AppData\Roaming\Spotify\Spotify.exe"
    for command in (f'"{exe}" --protocol-uri="%1"', f'{exe} --protocol-uri="%1"'):
        program, line = sp.start_command(command, "spotify:search:Black%20Beatles")
        assert program == exe and line == f'"{exe}" --protocol-uri="spotify:search:Black%20Beatles" --force-renderer-accessibility'
    assert sp.start_command(r'"C:\other.exe" "%1"', "spotify:") is None
    assert sp.start_command(f'"{exe}" "%1"', 'spotify:" & calc') is None
    assert sp.start_command("", "spotify:") is None


def test_a_slow_or_failing_look_does_not_end_the_looking(monkeypatch):
    w = WindowsButtons()
    monkeypatch.setattr("emerus.music.spotify_buttons.PATIENCE", 0.05)
    slow = {"on": True}

    def find(hwnd):
        if slow["on"]:
            time.sleep(0.3)
        return [Button("Play", lambda: None)]

    w._find = find
    assert w.find(1) == [] and w.find(1) == []  # still busy with the first look
    time.sleep(0.4)
    slow["on"] = False
    assert len(w.find(1)) == 1

    def gone(hwnd):
        raise OSError("the window is gone")

    w._find = gone
    assert [w.find(1) for _ in range(FAILURES)] == [[]] * FAILURES
    assert w.find(1) is None and w.find(1) == []

    def missing(hwnd):
        raise ImportError("no comtypes")

    w._find = missing
    assert w.find(1) is None and w.find(1) is None


@pytest.mark.parametrize("broken,limit", [(True, 1.5), (False, 6.5)])
def test_an_error_page_is_not_waited_for(tmp_path, broken, limit):
    """Spotify shows "RELOAD PAGE" when its search page failed. Its quick search still works then."""
    d = Desk(running=True)
    if broken:
        d.__class__ = type("Broken", (Desk,), {"button_names": ["Go back", "RELOAD PAGE", "Play Daily Mix 1"]})
    _, _, note = ask(tmp_path, d, "play Black Beatles on Spotify")
    assert note["seconds"]["quick search"] <= limit and ("RELOAD" in str(note["other buttons"])) is broken


def test_an_error_page_that_goes_away_is_fine(tmp_path):
    d = Desk(running=True, results=BEATLES)
    d.__class__ = type("Brief", (Desk,), {"button_names": property(lambda self: ["RELOAD PAGE"] if self.t < 0.2 else ["Home"])})
    text, _, note = ask(tmp_path, d, "play Black Beatles on Spotify")
    assert text.startswith("Playing Black Beatles") and note["how"].startswith("button")

"""Asking for an artist by voice plays that artist, however the name was heard. Spotify is pretend here."""
import json

import pytest

from emerus.assistant import rules
from emerus.assistant.artists import Artists, is_by
from emerus.assistant.engine import Engine
from emerus.music import spotify as sp
from emerus.music.spotify_buttons import Button, choose
from emerus.storage.db import Database

A = Artists()


@pytest.mark.parametrize("heard,want", [
    ("weeknd", "The Weeknd"), ("weekend", "The Weeknd"), ("the weekend", "The Weeknd"), ("some weekend songs", "The Weeknd"),
    ("AP Dylan", "AP Dhillon"), ("A.P. Dhillon", "AP Dhillon"), ("arjit singh", "Arijit Singh"), ("Diljeet Dosanj", "Diljit Dosanjh"),
    ("sidhu musavala", "Sidhu Moose Wala"), ("two hollis", "2hollis"), ("playboy cardi", "Playboi Carti"), ("juice world", "Juice WRLD"),
    ("Drake's music", "Drake"), ("songs by the weekend", "The Weeknd"), ("the latest songs by arijit sing", "Arijit Singh"),
])
def test_knows_the_artist(heard, want):
    query = rules.match_play("play " + heard).args["query"]
    assert A.request(query) == (want, want)


@pytest.mark.parametrize("title", [
    "Starboy", "Warehouse", "Kesariya", "sad songs", "weekend vibes", "lofi beats", "Blinding Lights", "Perfect", "party songs",
    "hanuman chalisa", "Closer", "rock music", "Thunder", "Tum Hi Ho", "krishna bhajan", "my playlist", "Humble", "Creep",
])
def test_leaves_songs_and_kinds_of_music_alone(title):
    assert A.request(title) == (title, "")


def test_song_by_artist():
    assert A.request("starboy by the weekend") == ("starboy The Weeknd", "The Weeknd")
    assert A.request("songs by somebody new") == ("somebody new", "")  # unknown, so it can't be checked


def test_your_own_artists():
    assert A.find("zorblax quartet") is None
    assert A.find("zorblacks quartet", ["Zorblax Quartet"]) == "Zorblax Quartet"


def test_is_by():
    assert is_by("Metro Boomin, The Weeknd, 21 Savage", "The Weeknd") and is_by("Beyoncé", "Beyoncé")
    assert not is_by("2hollis", "The Weeknd") and not is_by("Shebang", "Che")


def names(*n):
    return [Button(x, lambda: None) for x in n]


@pytest.mark.parametrize("query,artist,want", [
    ("The Weeknd", "The Weeknd", "Play The Weeknd"),
    ("starboy The Weeknd", "The Weeknd", "Play Starboy by The Weeknd, Daft Punk"),
    ("blinding light", "", "Play Blinding Lights by The Weeknd"),
    ("warehouse", "", "Play Warehouse by 2hollis"),
    ("Arijit Singh", "Arijit Singh", None),
    ("sad songs", "", None),
])
def test_chooses_by_name(query, artist, want):
    got = choose(names("Play", "Play Warehouse by 2hollis", "Play Liked Songs", "Play Starboy by The Weeknd, Daft Punk", "Play The Weeknd",
                       "Play Blinding Lights by The Weeknd", "Pause"), query, artist)
    assert (got.name if got else None) == want


def test_any_song_of_theirs_if_there_is_no_artist_button():
    got = choose(names("Play Weekend by Mac Miller", "Play Die For You by The Weeknd"), "The Weeknd", "The Weeknd")
    assert got.name == "Play Die For You by The Weeknd"


class Desk:
    """`buttons` maps names to the song each starts; None means they can't be read. `quick` is what quick search starts."""

    def __init__(self, title="Spotify Premium", buttons=None, quick=()):
        self.title, self.buttons, self.quick, self.log, self.typed = title, buttons, list(quick), [], ""

    def open_uri(self, uri):
        self.log.append(uri)

    def spotify_window(self):
        return 1, self.title, True

    def play_buttons(self, hwnd):
        if self.buttons is None:
            return None
        return [Button(n, lambda s=s: setattr(self, "title", s)) for n, s in self.buttons.items()]

    def in_front(self):
        return True

    def keys(self, *vks):
        self.log.append(vks)
        if vks == (sp.VK_SHIFT, sp.VK_ENTER) and self.quick:
            self.title = self.quick.pop(0)

    def type_text(self, t):
        self.typed += t

    def media(self, hwnd, cmd):
        self.title = "Spotify Premium"


def ask(tmp_path, desk, text):
    t = [0.0]
    sp_ = sp.Spotify(desk, sleep=lambda s: t.__setitem__(0, t[0] + s), clock=lambda: t[0], note=tmp_path / "note.json")
    return Engine(Database(tmp_path / "e.db"), setting={}.get, spotify=sp_).handle(text).text


WEEKND = {"Play Warehouse by 2hollis": "2hollis - Warehouse", "Play The Weeknd": "The Weeknd - Timeless"}


def test_play_weeknd_presses_the_artist(tmp_path):
    d = Desk(buttons=WEEKND)
    assert ask(tmp_path, d, "play weekend") == "Playing Timeless by The Weeknd on Spotify."
    assert d.log == ["spotify:search:The%20Weeknd"] and d.typed == ""  # no keys needed
    note = json.loads((tmp_path / "note.json").read_text(encoding="utf-8"))
    assert note["how"] == "button: Play The Weeknd" and note["started"] == "The Weeknd - Timeless"


def test_wrong_song_first_then_the_right_one(tmp_path):
    d = Desk(quick=["2hollis - Warehouse", "The Weeknd - Starboy"])
    assert ask(tmp_path, d, "play weeknd") == "Playing Starboy by The Weeknd on Spotify."


def test_wrong_artist_is_paused_and_said(tmp_path):
    d = Desk(quick=["2hollis - Warehouse", "2hollis - Warehouse"])
    r = ask(tmp_path, d, "play the weekend")
    assert r.startswith("Spotify started Warehouse by 2hollis instead of The Weeknd, so I paused it.")
    assert d.title == "Spotify Premium"


def test_a_paused_song_that_resumes_is_not_a_success(tmp_path):
    d = Desk()
    d.type_text = lambda ch: setattr(d, "title", "2hollis - Warehouse")  # a space outside the search box presses play
    assert "Playing" not in ask(tmp_path, d, "play some sad songs")


def test_buttons_that_never_show_fall_back_to_keys(tmp_path):
    d = Desk(buttons={}, quick=["The Weeknd - Starboy"])
    assert ask(tmp_path, d, "play weeknd") == "Playing Starboy by The Weeknd on Spotify."


@pytest.mark.parametrize("text,action", [
    ("hide the island", "island_hide"), ("close the music island", "island_hide"), ("hide the music player", "island_hide"),
    ("show the island", "island_show"), ("bring the island back", "island_show"), ("show me the music island again", "island_show"),
])
def test_island_by_voice(text, action):
    assert rules.match(text).action == action


def test_island_songs_are_still_songs():
    assert rules.match("play island in the sun").action == "music_play"

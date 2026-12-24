"""Playlists by voice, and songs through Spotify's quick search. Everything runs on a pretend clock and a pretend Spotify."""

import json

import pytest

from emerus.assistant import rules
from emerus.assistant.engine import Engine
from emerus.assistant.understand import Understanding
from emerus.music import spotify as sp
from emerus.music.spotify_buttons import PLAYLIST, Button, Playlist, choose_playlist_row, choose_row, closest_playlist
from emerus.storage.db import Database


@pytest.mark.parametrize("said, name", [
    ("play my gym playlist", "gym"),
    ("put on the playlist called late night drive", "late night drive"),
    ("play playlist lofi beats on spotify", "lofi beats"),
    ("shuffle my party playlist please", "party"),
    ("put my gym playlist on shuffle", "gym"),
    ("play something from my gym playlist", "gym"),
    ("play the gym one from my playlists", "gym"),
    ("play my liked songs", "Liked Songs"),
    ("play my favourites", "Liked Songs"),
    ("play my playlist", ""),
])
def test_what_you_say_is_a_playlist(said, name):
    hit = rules.match_playlist(said)
    assert hit.action == "music_play" and hit.args["playlist"] is True and hit.args.get("query", "") == name


@pytest.mark.parametrize("said", ["play yellow by coldplay", "play some jazz", "what's a good playlist", "i made a playlist yesterday", "play the next playlist"])
def test_the_rest_is_not(said):
    assert rules.match_playlist(said) is None


def test_names_at_the_side():
    m = PLAYLIST.match("gym Pinned Playlist \u2022 maya")
    assert (m["name"], m["by"]) == ("gym", "maya")
    lists = [Playlist(n, "maya", lambda: None) for n in ("gym 2026", "Late Night Drive", "sad")]
    assert closest_playlist("gym", lists).name == "gym 2026"
    assert closest_playlist("late nite drive", lists).name == "Late Night Drive"
    assert closest_playlist("cooking", lists) is None


ROWS = ["Blood In Your Eyes by Tove Lo (Track)", "vice city by maya (Playlist)", "vice city by XXXTENTACION (Track)", "Coldplay (Artist)"]


def test_a_song_comes_before_somebodys_playlist():
    assert choose_row(ROWS, "vice city") == 2 and choose_row(ROWS, "coldplay", "coldplay") == 3
    assert choose_row(ROWS, "yellow") == -1 and choose_playlist_row(ROWS, "vice city") == 1


class Desk:
    """A running Spotify whose quick search answers after `answers` seconds."""

    def __init__(self, rows=(), library=(), starts=1.0, answers=0.6, plays=None, playing=""):
        self.t, self.rows, self.starts, self.answers, self.plays = 0.0, list(rows), starts, answers, plays or {}
        self.library = [Playlist(n, by, lambda n=n: self.opened.append(n)) for n, by in library]
        self.playing, self.next, self.typed, self.at, self.box = playing, None, "", 0, False
        self.opened, self.started, self.links, self.button_names = [], [], [], ["Home"]

    def spotify_window(self):
        if self.next and self.t >= self.next[0]:
            self.playing, self.next = self.next[1], None
        return 7, self.playing or "Spotify Premium", True

    def play_buttons(self, hwnd):
        self.t += 0.1
        return [Button(f"Play {n}", lambda n=n: self.start(n)) for n in self.opened[-1:]]

    def start(self, name):
        self.started.append(name)
        if name in self.plays:
            self.next = (self.t + self.starts, self.plays[name])

    def minimized(self, hwnd): return False
    def in_front(self): return True
    def focus(self, hwnd): pass
    def search_open(self): return self.box
    def into_search_box(self, hwnd): return self.box
    def open_uri(self, uri): self.links.append(uri)

    def type_text(self, text):
        self.typed, self.typed_at, self.at = self.typed + text, self.t, 0

    def search_rows(self):
        self.t += 0.05
        return (self.rows, self.at) if self.typed and self.t - self.typed_at >= self.answers else ([], -1)

    def keys(self, *vks):
        if vks == (sp.VK_CTRL, sp.VK_K):
            self.box, self.typed = True, ""
        elif vks == (sp.VK_ESC,):
            self.box = False
        elif vks == (sp.VK_DOWN,):
            self.at += 1
        elif vks == (sp.VK_SHIFT, sp.VK_ENTER):
            self.start(self.rows[self.at])


def spotify(desk, tmp_path, page_fails=True):
    def sleep(s):
        desk.t += s
    s = sp.Spotify(desk, sleep=sleep, clock=lambda: desk.t, note=tmp_path / "note.json")
    s._search_page_fails = page_fails
    return s


def test_the_right_song_is_chosen_not_the_first(tmp_path):
    d = Desk(ROWS, plays={ROWS[2]: "XXXTENTACION - vice city"})
    r = spotify(d, tmp_path).play("vice city")
    assert (r.status, r.title) == (sp.PLAYING, "XXXTENTACION - vice city") and d.started == [ROWS[2]]
    assert d.t < 3 and not d.links and not d.box  # no search page, and the quick search is closed again


def test_an_old_song_that_starts_late_does_not_count(tmp_path):
    d = Desk(ROWS, playing="")
    d.next = (1.5, "Coldplay - Yellow")  # asked for before
    r = spotify(d, tmp_path).play("vice city")
    assert r.status == sp.OPENED and not r.title


def test_an_artist_may_start_with_a_song_they_are_only_on(tmp_path):
    d = Desk(ROWS, plays={ROWS[3]: "The Chainsmokers - Something Just Like This"}, playing="Drake - One Dance")
    r = spotify(d, tmp_path).play("coldplay", "coldplay")
    assert r.status == sp.PLAYING and r.title.startswith("The Chainsmokers")


def test_nothing_starts_if_the_artist_is_not_there(tmp_path):
    d = Desk(ROWS)
    assert spotify(d, tmp_path).play("yellow", "drake").status == sp.OPENED and d.started == []


def test_the_broken_search_page_is_remembered_for_a_week_only(tmp_path):
    (tmp_path / "note.json").write_text(json.dumps({"search page failed": True}), encoding="utf-8")
    d = Desk()
    assert sp.Spotify(d, note=tmp_path / "note.json")._search_page_fails
    import os, time
    os.utime(tmp_path / "note.json", (time.time() - 8 * 86400,) * 2)
    assert not sp.Spotify(d, note=tmp_path / "note.json")._search_page_fails


def test_your_own_playlist_and_not_one_with_the_same_name(tmp_path):
    rows = ["gym by somebody (Playlist)", "gym by maya (Playlist)"]
    d = Desk(rows, library=[("gym", "maya")], plays={rows[1]: "Drake - One Dance"})
    r = spotify(d, tmp_path).play_playlist("gym")
    assert (r.status, r.playlist, r.by) == (sp.PLAYING, "gym", "maya") and d.started == [rows[1]]


def test_its_page_is_opened_if_the_search_does_not_have_it(tmp_path):
    d = Desk(["Gym Class by B.o.B (Track)"], library=[("gym", "maya")], plays={"gym": "Drake - One Dance"})
    r = spotify(d, tmp_path).play_playlist("gym")
    assert r.status == sp.PLAYING and d.opened == ["gym"] and d.started == ["gym"]


def test_an_unknown_playlist_starts_nothing(tmp_path):
    d = Desk(ROWS, library=[("gym", "maya")])
    assert spotify(d, tmp_path).play_playlist("cooking").status == sp.NO_LIST and d.started == []


def test_which_playlist(tmp_path):
    asked = []

    class Fake:
        supported = True
        def play_playlist(self, name, restarting=None):
            asked.append(name)
            return sp.Result(sp.PLAYING, "Drake - One Dance", name, "maya")

    e = Engine(Database(tmp_path / "e.db"), setting={}.get, spotify=Fake())
    assert e.handle("play my playlist").text == "Which playlist?"
    assert e.handle("the gym one").text == "Playing the playlist gym by maya." and asked == ["gym"]


@pytest.mark.parametrize("heard, action", [
    ("lock in for an off", "lockin_on"), ("lock in off", "lockin_off"), ("locking in", "lockin_on"),
    ("max volume", "volume_set"), ("get rid of the dentist reminder", "delete_reminder"),
    ("play that again", "music_previous"), ("drop some beats", "music_play"),
])
def test_wordings_that_were_missed(heard, action):
    u = Understanding()
    assert [s.action for s in u.plan(u.fix_transcript(heard))] == [action]


def test_your_playlists_are_not_written_down(tmp_path):
    d = Desk(ROWS, library=[("gym", "maya")])
    d.button_names = ["Home", "private things Playlist \u2022 maya"]
    spotify(d, tmp_path).play_playlist("cooking")
    note = (tmp_path / "note.json").read_text(encoding="utf-8")
    assert "Home" in note and "private things" not in note

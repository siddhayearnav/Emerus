"""The music island follows Spotify as well as your own music folder."""

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from emerus.music.now_playing import IslandPlayer, Song, SpotifyNow
from emerus.music.spotify import CMD_NEXT, CMD_PREVIOUS, VK_VOL_DOWN, VK_VOL_UP, Spotify


class Session:
    """A pretend Windows media session for Spotify."""

    def __init__(self, song=None):
        self.song, self.did, self.broken = song, [], False

    def read(self):
        if self.broken:
            raise OSError("media session went away")
        return self.song

    def do(self, command):
        if self.broken:
            raise OSError("media session went away")
        if self.song is None:
            return False
        self.did.append(command)
        if command in ("pause", "play"):
            self.song = Song(**{**self.song.__dict__, "playing": command == "play"})
        return True


class Desk:
    """A pretend Spotify window, for when Windows has no media session for it."""

    def __init__(self, title):
        self.title, self.log = title, []

    def spotify_window(self):
        return (1, self.title, True) if self.title else None

    def media(self, hwnd, cmd):
        self.log.append(cmd)

    def keys(self, *vks):
        self.log.append(vks)


class Folder:
    """The local player, as far as the island can see it."""

    volume = 0.6

    def __init__(self, playing=False, queue=False):
        self.playing, self.queue, self.did = playing, queue, []

    def is_playing(self):
        return self.playing

    def has_queue(self):
        return self.queue

    def current(self):
        return Song("Local song", "Me", playing=self.playing) if self.queue else None

    def progress(self):
        return 5000, 10000

    def __getattr__(self, name):
        return lambda *a: self.did.append((name, *a))


STARBOY = Song("Starboy", "The Weeknd", "Starboy", True, 60_000, 230_000)


def make(song=STARBOY, title="", on=True):
    t = [100.0]
    media, desk = Session(song), Desk(title)
    s = SpotifyNow(Spotify(desk, sleep=lambda _s: None, clock=lambda: t[0]), lambda: on, media=lambda: media,
                   clock=lambda: t[0], sleep=lambda _s: None)
    return s, media, desk, t


def test_shows_the_song_and_a_moving_position():
    s, _m, _d, t = make()
    s.poll()
    assert (s.current().title, s.current().artist, s.is_playing()) == ("Starboy", "The Weeknd", True)
    t[0] += 2
    assert s.progress() == (62_000, 230_000)
    t[0] += 9999
    assert s.progress() == (230_000, 230_000)


def test_buttons_reach_spotify_and_show_at_once():
    s, m, _d, t = make()
    s.poll()
    s.pause()
    assert not s.is_playing() and m.did == []  # the button answers now, Spotify is told on the other thread
    s.poll()
    assert not s.is_playing() and s.has_queue()
    t[0] += 50
    assert s.progress()[0] == 60_000  # stands still while paused
    s.resume(), s.next(), s.previous()
    s.poll()
    assert m.did == ["pause", "play", "next", "previous"] and s.is_playing()


def test_stop_pauses_and_hides_until_it_plays_again():
    s, m, _d, t = make()
    s.poll()
    s.stop()
    assert not s.has_queue()
    s.poll()
    assert m.did == ["pause"] and not s.has_queue()
    t[0] += 60
    s.poll()
    assert not s.has_queue()
    m.song = STARBOY
    s.poll()
    assert s.has_queue()


def test_a_song_left_paused_since_before_emerus_started_stays_hidden():
    s, m, _d, _t = make(Song("Old", "Song", playing=False))
    s.poll()
    assert not s.has_queue()
    m.song = STARBOY
    s.poll()
    assert s.has_queue()


def test_nothing_is_read_when_switched_off():
    s, m, _d, _t = make(on=False)
    m.read = lambda: pytest.fail("read while off")
    s.poll()
    assert not s.has_queue()


def test_closing_spotify_hides_it():
    s, m, _d, _t = make()
    s.poll()
    m.song = None
    s.poll()
    assert not s.has_queue()


@pytest.mark.parametrize("why", ["no session", "error", "not installed"])
def test_falls_back_to_the_window_title(why):
    s, m, d, _t = make(None, title="Coldplay - Yellow")
    m.broken = why == "error"
    if why == "not installed":
        def missing():
            raise ImportError("winrt")
        s._make_media = missing
    s.poll()
    assert (s.current().title, s.current().artist, s.is_playing()) == ("Yellow", "Coldplay", True)
    assert s.progress() == (0, 0)
    s.next(), s.previous()
    s.poll()
    assert d.log == [CMD_NEXT, CMD_PREVIOUS]
    d.title = "Spotify Premium"  # paused: the title no longer names the song
    s.poll()
    assert s.current().title == "Yellow" and not s.is_playing() and s.has_queue()
    d.title = ""
    s.poll()
    assert not s.has_queue()


def test_whatever_plays_gets_the_island():
    s, m, _d, _t = make()
    f = Folder()
    p = IslandPlayer(f, s)
    assert not p.has_queue()
    s.poll()
    assert p.current().title == "Starboy" and p.volume_label == "PC volume"
    f.playing = f.queue = True
    assert p.current().title == "Local song" and p.volume_label == "Vol 60%"
    p.next()
    assert f.did == [("next",)] and m.did == []
    f.playing = False
    assert p.current().title == "Starboy"  # still playing, while the folder is paused
    p.pause()
    s.poll()
    assert m.did == ["pause"] and p.current().title == "Starboy"  # last one used keeps the island


def test_island_window(tmp_path):
    pytest.importorskip("PySide6.QtWidgets")
    from PySide6.QtWidgets import QApplication

    from emerus.ui.music_island import MusicIsland

    app = QApplication.instance() or QApplication([])
    s, m, _d, _t = make()
    w = MusicIsland(IslandPlayer(Folder(), s), {"widget_music": True})
    try:
        w.refresh()
        assert not w.isVisible()
        s.poll()
        w.refresh()
        w.set_open(True)
        assert w.isVisible() and (w.title.text(), w.artist.text()) == ("Starboy", "The Weeknd")
        assert (w.time.text(), w.total.text()) == ("1:00", "3:50") and w.bar.isVisible()
        w.b_play.click()
        s.poll()
        assert m.did == ["pause"] and w.b_play.toolTip() == "Play"
        m.song = Song("Live", "Radio", playing=True)  # no length known
        s.poll()
        w.refresh()
        assert not w.bar.isVisible() and w.time.text() == ""
    finally:
        w._timer.stop()
        w.hide()
        w.deleteLater()
        app.processEvents()


def _scroll(w, widget, delta):
    """Turn the wheel with the mouse over that part of the island, the way Windows delivers it."""
    from PySide6.QtCore import QPoint, QPointF
    from PySide6.QtTest import QTest

    if not hasattr(QTest, "wheelEvent"):
        pytest.skip("needs a newer PySide6")
    w.refresh()
    w.set_open(True)
    w.layout().activate()
    QTest.wheelEvent(w.windowHandle(), QPointF(widget.mapTo(w, widget.rect().center())), QPoint(0, delta))


@pytest.fixture
def island():
    pytest.importorskip("PySide6.QtWidgets")
    from PySide6.QtWidgets import QApplication

    from emerus.ui.music_island import MusicIsland

    app = QApplication.instance() or QApplication([])
    made = []

    def build(folder, s):
        w = MusicIsland(IslandPlayer(folder, s), {"widget_music": True})
        made.append(w)
        return w

    yield build
    for w in made:
        w._timer.stop()
        w.hide()
        w.deleteLater()
    app.processEvents()


def test_scrolling_changes_your_own_musics_volume(island):
    s, _m, _d, _t = make(None)
    f = Folder(playing=True, queue=True)
    w = island(f, s)
    _scroll(w, w.vol, 120)  # over the volume label
    _scroll(w, w.title, -240)  # or anywhere else on the island
    assert f.did == [("change_volume", 0.04), ("change_volume", -0.08)]


def test_small_touchpad_scrolls_add_up(island):
    s, _m, _d, _t = make(None)
    f = Folder(playing=True, queue=True)
    w = island(f, s)
    for _ in range(3):
        _scroll(w, w.vol, 30)
    assert f.did == []
    _scroll(w, w.vol, 30)
    assert f.did == [("change_volume", 0.04)]


def test_scrolling_changes_the_pc_volume_for_spotify(island):
    s, _m, d, _t = make()
    waits = []
    s._sleep = waits.append
    s.poll()
    w = island(Folder(), s)
    _scroll(w, w.vol, 120)
    s.poll()
    assert d.log == [(VK_VOL_UP,)] * 2
    _scroll(w, w.vol, -120)
    s.poll()
    assert d.log[2:] == [(VK_VOL_DOWN,)] * 2
    assert waits == []  # nothing to wait for, so fast scrolling doesn't lag


def test_volume_buttons_still_take_bigger_steps():
    s, _m, d, _t = make()
    s.poll()
    s.change_volume(0.1)
    s.poll()
    assert d.log == [(VK_VOL_UP,)] * 5


def _playing_island(island):
    s, _m, _d, _t = make(None)
    f = Folder(playing=True, queue=True)
    w = island(f, s)
    t = [0.0]
    w._clock = lambda: t[0]
    w.refresh()

    def later(seconds):
        t[0] += seconds
        w.refresh()

    return w, f, later


def test_hide_button_tucks_it_away_while_the_music_plays_on(island):
    w, f, later = _playing_island(island)
    w.set_open(True)
    w.b_hide.click()
    assert not w.isVisible() and w.tucked and f.did == []
    later(600)  # through any number of songs
    assert not w.isVisible()
    w.set_tucked(False)  # the tray menu
    assert w.isVisible() and w.more.isHidden()


@pytest.mark.parametrize("seconds, back", [(1, False), (10, True)])
def test_hidden_island_returns_when_music_starts_after_ending(island, seconds, back):
    w, f, later = _playing_island(island)
    w.set_tucked(True)
    f.playing = f.queue = False
    later(0), later(seconds)
    f.playing = f.queue = True
    later(1)
    assert w.isVisible() == back  # a one second gap is just the next song loading


@pytest.mark.parametrize("seconds, back", [(10, False), (60, True)])
def test_hidden_island_survives_a_short_pause(island, seconds, back):
    w, f, later = _playing_island(island)
    w.set_tucked(True)
    f.playing = False
    later(0), later(seconds)
    f.playing = True
    later(1)
    assert w.isVisible() == back

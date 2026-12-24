"""The song's cover on the music island."""

import os
import wave

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")

from PySide6.QtCore import QBuffer, QRect, Qt
from PySide6.QtGui import QColor, QImage, QPainter

from emerus.music.covers import LocalCovers, read_cover
from emerus.music.now_playing import Song
from emerus.ui.glass_icons import Badge, cover_image
from test_dock import island  # noqa: F401  (a fixture)
from test_music_island import STARBOY, make


def picture(color="red", side=300, draw=None) -> bytes:
    img = QImage(side, side, QImage.Format_RGB32)
    img.fill(QColor(color))
    if draw:
        p = QPainter(img)
        draw(p)
        p.end()
    buf = QBuffer()
    buf.open(QBuffer.WriteOnly)
    img.save(buf, "PNG")
    return bytes(buf.data())


# ------------------------------------------------------------------ your own files
def song_file(folder):
    path = folder / "song.wav"
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(8000)
        w.writeframes(b"\0\0" * 800)
    return path


def test_cover_from_the_songs_tags_front_first(tmp_path):
    id3 = pytest.importorskip("mutagen.id3")
    from mutagen.wave import WAVE

    path = song_file(tmp_path)
    (tmp_path / "cover.png").write_bytes(b"not this one")
    tags = WAVE(path)
    tags.add_tags()
    tags.tags.add(id3.APIC(mime="image/png", type=4, desc="back", data=b"back"))
    tags.tags.add(id3.APIC(mime="image/png", type=3, desc="front", data=b"front"))
    tags.save()
    assert read_cover(path) == b"front"


def test_cover_from_the_folder_and_none(tmp_path):
    path = song_file(tmp_path)
    assert read_cover(path) is None
    (tmp_path / "Folder.JPG").write_bytes(b"pic")
    assert read_cover(path) == b"pic"
    (tmp_path / "song.wav").write_bytes(b"broken")
    assert read_cover(path) == b"pic"


def test_a_slow_cover_never_lands_on_the_next_song():
    covers = LocalCovers(read=lambda p: None)
    covers._path = "b"
    covers._read = lambda p: p.encode()
    covers._load("a")
    assert covers.get("b") is None
    covers._load("b")
    assert covers.get("b") == b"b"


# ------------------------------------------------------------------ Spotify
def spotify(first):
    s, media, _d, t = make()
    media.pic, media.asked = first, 0

    def cover():
        media.asked += 1
        return media.pic
    media.cover = cover

    def later(seconds):
        t[0] += seconds
        s.poll()
    s.poll()
    return s, media, later


def test_spotify_cover_is_read_a_few_times_per_song_only():
    s, media, later = spotify(b"one")
    assert s.cover() == b"one"
    for _ in range(30):
        later(1)
    assert media.asked == 4 and s.cover() == b"one"


def test_the_last_songs_cover_isnt_shown_for_the_next():
    s, media, later = spotify(b"one")
    media.song = Song("Other", "Someone", "Else", True, 0, 1000)
    later(1)
    assert s.cover() is None  # Windows still has the old picture
    media.pic = b"two"
    later(1)
    assert s.cover() == b"two"


def test_two_albums_with_the_same_cover_and_one_album_with_two_songs():
    s, media, later = spotify(b"one")
    media.song = Song("Other", "The Weeknd", STARBOY.album, True, 0, 1000)
    later(1)
    assert s.cover() == b"one"
    media.song = Song("Single", "The Weeknd", "Single", True, 0, 1000)
    for _ in range(10):
        later(1)
    assert s.cover() == b"one"


def test_no_cover_doesnt_break_the_song():
    s, media, later = spotify(None)

    def broken():
        raise OSError("no picture")
    media.cover = broken
    later(1)
    assert s.cover() is None and s.current().title == "Starboy"


# ------------------------------------------------------------------ the picture
def bordered(side_color="#123456"):
    def draw(p):
        p.fillRect(QRect(33, 0, 234, 234), QColor("orange"))
        p.fillRect(QRect(100, 250, 100, 30), Qt.white)  # the logo
    return picture(side_color, draw=draw)


def test_spotifys_border_goes_and_covers_stay_whole():
    cut = cover_image(bordered(), spotify=True)
    assert (cut.width(), cut.height()) == (234, 234)
    assert all(cut.pixelColor(x, y) == QColor("orange") for x in (0, 233) for y in (0, 233))
    assert cover_image(bordered()).width() == 300  # your own files are left alone
    stripes = picture("black", draw=lambda p: p.fillRect(QRect(0, 0, 300, 90), QColor("red")))
    assert cover_image(stripes, spotify=True).width() == 300


def test_nothing_or_nonsense_shows_the_icon(island):  # noqa: F811
    assert cover_image(None).isNull() and cover_image(b"nonsense").isNull()
    w = island()
    w.player.cover = lambda: red
    red = picture("red")
    w.refresh()
    assert not w.art.picture.isNull() and w.art.grab().toImage().pixelColor(20, 30) == QColor("red")
    w.player.cover = lambda: None
    w.refresh()
    assert w.art.picture.isNull()


def test_a_wide_picture_is_cut_to_a_square(island):  # noqa: F811
    b = Badge("music", 40)
    img = QImage(400, 200, QImage.Format_RGB32)
    img.fill(QColor("blue"))
    b.set_picture(img)
    assert b.picture.width() == b.picture.height() == 120

"""The recorder, with pretend pictures instead of your real screen."""
import shutil
import sys
import time
from datetime import datetime

import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import QEventLoop, QTimer, QUrl
from PySide6.QtGui import QColor, QImage

from emerus import screen_recorder as sr

NOW = datetime(2026, 12, 24, 10, 30, 5)
RED = QColor(200, 30, 30)


@pytest.fixture(scope="module")
def app():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


class Pretend:
    """A red screen."""

    def __init__(self, rect):
        self.size, self.closed = rect[2:], False

    def take(self):
        img = QImage(*self.size, QImage.Format_RGB32)
        img.fill(RED)
        return img

    def close(self):
        self.closed = True


def wait(*signals, ms=20_000):
    got, loop = [], QEventLoop()
    for s in signals:
        s.connect(lambda *a: (got.append(a), loop.quit()))
    QTimer.singleShot(ms, loop.quit)
    loop.exec()
    return got[0] if got else None


def record(r, where, seconds=1.0):
    r.start((0, 0, 320, 240), where, NOW)
    assert wait(r.started, r.failed) == ()
    QTimer.singleShot(int(seconds * 1000), r.stop)
    return wait(r.saved, r.failed)


def test_a_video_that_plays(app, tmp_path):
    from PySide6.QtMultimedia import QMediaPlayer, QVideoSink

    r = sr.ScreenRecorder(Pretend)
    path, seconds, why = record(r, tmp_path / "Screen Recordings")
    assert path.name == "Emerus 2026-12-24 103005.mp4" and seconds > 0.5 and why == "" and not r.on
    player, sink = QMediaPlayer(), QVideoSink()
    player.setVideoSink(sink)
    seen = []
    sink.videoFrameChanged.connect(lambda f: seen.append(f.toImage()) if f.isValid() else None)
    player.setSource(QUrl.fromLocalFile(str(path)))
    player.play()
    wait(player.playingChanged and player.errorOccurred, sink.videoFrameChanged)
    c = seen[0].pixelColor(160, 120)
    assert seen[0].size().toTuple() == (320, 240) and abs(c.red() - 200) < 25 and c.green() < 70
    player.stop()
    assert record(r, tmp_path / "Screen Recordings")[0].name == "Emerus 2026-12-24 103005 (2).mp4"  # nothing is replaced
    assert sr.latest(tmp_path / "Screen Recordings").name.endswith(".mp4")


def test_only_one_at_a_time(app, tmp_path):
    r = sr.ScreenRecorder(Pretend)
    r.start((0, 0, 320, 240), tmp_path, NOW)
    first = r.path
    r.start((0, 0, 320, 240), tmp_path, NOW)
    assert r.path == first and r.on
    until = time.monotonic() + 20
    while not (r._work.frames > 2) and time.monotonic() < until:  # on a busy computer the first picture can take a while
        wait(ms=50)
    r.close()  # Emerus quits
    assert not r.on and first.stat().st_size > 1000


def test_no_screen_no_file(app, tmp_path):
    class Broken(Pretend):
        def __init__(self, rect):
            raise OSError("no screen")

    r = sr.ScreenRecorder(Broken)
    r.start((0, 0, 320, 240), tmp_path, NOW)
    assert wait(r.saved, r.failed) == ("no screen",)
    assert not r.on and not list(tmp_path.iterdir())


def test_a_full_disk(app, tmp_path, monkeypatch):
    free = [sr.ROOM * 2]
    monkeypatch.setattr(sr.shutil, "disk_usage", lambda _p: shutil._ntuple_diskusage(0, 0, free[0]))
    r = sr.ScreenRecorder(Pretend)
    r.start((0, 0, 320, 240), tmp_path, NOW)
    wait(r.started)
    QTimer.singleShot(500, lambda: free.__setitem__(0, 1))
    _path, _seconds, why = wait(r.saved, r.failed)
    assert "almost full" in why
    with pytest.raises(OSError):
        r.start((0, 0, 320, 240), tmp_path, NOW)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_windows_pictures(app):
    """Copies from a picture in memory, not from the screen."""
    g = sr.Grabber((0, 0, 65, 41))
    source = sr.Grabber((0, 0, 65, 41))
    real, g.screen = g.screen, source.dc
    source.buffer[:] = bytes((30, 60, 200, 255)) * (len(source.buffer) // 4)
    g._pointer = lambda: None
    picture = g.take()
    g.screen = real
    g.close()
    source.close()
    assert picture.size().toTuple() == (64, 40) and picture.pixelColor(10, 10).getRgb()[:3] == (200, 60, 30)


def test_length():
    assert [sr.length(x) for x in (0, 61.7, 3661)] == ["0:00", "1:01", "1:01:01"]


def test_the_pill(app, tmp_path):
    from emerus.ui.record_pill import RecordPill

    did = []
    pill = RecordPill(lambda: 65.0, lambda: did.append("stop"), did.append)
    pill.starting()
    assert pill.isVisible() and not pill.stop.isHidden()
    pill.recording()
    pill.refresh()
    assert pill.label.text() == "1:05"
    pill.stop.click()
    pill.saving()
    assert not pill.stop.isEnabled()
    pill.saved(tmp_path / "x.mp4", 65)
    assert pill.stop.isHidden() and not pill.show_it.isHidden() and pill.label.text() == "Recording saved, 1:05"
    pill.show_it.click()
    assert did == ["stop", tmp_path / "x.mp4"] and not pill.isVisible()

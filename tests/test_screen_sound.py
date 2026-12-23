"""The sound of a recording, with pretend devices: no microphone is opened and nothing you play is recorded."""
import sys
import time

import numpy as np
import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import QEventLoop, QTimer, QUrl

from emerus import screen_recorder as sr
from emerus import screen_sound as ss
from emerus.assistant.actions import Intent, ValidationError, validate
from test_capture import on  # noqa: F401
from test_misheard import eng, shared  # noqa: F401
from test_screen_recorder import NOW, Pretend, app, wait  # noqa: F401
from test_wordings import U, understood

BOTH = (ss.LAPTOP, ss.MIC)


def tone(hz):
    """A device that plays one note."""
    class Tone:
        opened = closed = 0

        def __init__(self, device=None):
            type(self).opened += 1
            self.device, self.at = device, time.perf_counter()

        def read(self):
            n = int((time.perf_counter() - self.at) * ss.RATE)
            t = self.at + np.arange(n) / ss.RATE
            piece = (self.at, np.repeat((np.sin(2 * np.pi * hz * t) * 8000).astype(np.int16)[:, None], 2, axis=1))
            self.at += n / ss.RATE
            return [piece] if n else []

        def close(self):
            type(self).closed += 1
    return Tone


def loud(sound, hz, start, end):
    """How much of that note there is between two moments."""
    part = sound[int(start * ss.RATE):int(end * ss.RATE)].astype(float)
    t = np.arange(len(part)) / ss.RATE
    return abs(np.sum(part * np.exp(-2j * np.pi * hz * t))) * 2 / max(1, len(part))


def heard(path):
    """The sound track of a video."""
    from PySide6.QtMultimedia import QAudioDecoder, QAudioFormat

    form = QAudioFormat()
    form.setSampleRate(ss.RATE)
    form.setChannelCount(1)
    form.setSampleFormat(QAudioFormat.Int16)
    d, got, loop = QAudioDecoder(), [], QEventLoop()
    d.setAudioFormat(form)
    d.setSource(QUrl.fromLocalFile(str(path)))
    d.bufferReady.connect(lambda: got.append(bytes(d.read().constData())))
    d.finished.connect(loop.quit)
    QTimer.singleShot(10_000, loop.quit)
    d.start()
    loop.exec()
    return np.frombuffer(b"".join(got), np.int16)


def record(where, sound, seconds, *later):
    laptop, mic = tone(440), tone(1000)
    r = sr.ScreenRecorder(Pretend, {ss.LAPTOP: laptop, ss.MIC: mic})
    r.start((0, 0, 320, 240), where, NOW, sound)
    assert wait(r.started, r.failed) == ()
    when = []
    for at, name, on in later:
        QTimer.singleShot(int(at * 1000), lambda name=name, on=on: (when.append(time.perf_counter() - r._work.zero), r.switch(name, on)))
    QTimer.singleShot(int(seconds * 1000), r.stop)
    path, length, _why = wait(r.saved, r.failed)
    return heard(path), length, laptop, mic, when


def test_both(app, tmp_path):  # noqa: F811
    sound, length, laptop, mic, _when = record(tmp_path, BOTH, 2)
    assert loud(sound, 440, 0.5, 1.5) > 3000 and loud(sound, 1000, 0.5, 1.5) > 3000
    assert abs(len(sound) / ss.RATE - length) < 0.6  # as long as the pictures
    assert laptop.closed == laptop.opened == mic.closed == mic.opened == 1


def test_off_means_not_opened(app, tmp_path):  # noqa: F811
    sound, _length, laptop, mic, _when = record(tmp_path, (), 1)
    assert laptop.opened == mic.opened == 0 and len(sound) and not sound.any()


def test_switching_halfway(app, tmp_path):  # noqa: F811
    sound, _length, _laptop, mic, when = record(tmp_path, [ss.LAPTOP], 3, (1, ss.MIC, True), (1.01, ss.LAPTOP, False), (2, ss.MIC, False))
    change, off = when[1], when[2]  # when it really happened: a busy computer can be late
    assert loud(sound, 440, 0.3, change - 0.2) > 3000 and loud(sound, 1000, 0.3, change - 0.2) < 50
    assert loud(sound, 1000, change + 0.3, off - 0.2) > 3000 and loud(sound, 440, change + 0.3, off - 0.2) < 50
    assert np.abs(sound[int((off + 0.3) * ss.RATE):int((off + 0.7) * ss.RATE)]).max() < 100 and mic.closed == 1


def test_a_device_that_does_not_work(app, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(ss, "PATIENCE", 0.3)

    def broken(_device):
        raise OSError("no microphone")

    r = sr.ScreenRecorder(Pretend, {ss.LAPTOP: tone(440), ss.MIC: broken})
    r.start((0, 0, 320, 240), tmp_path, NOW, BOTH)
    assert wait(r.lost, r.saved) == (ss.MIC,)
    assert r.on and r.sound == {ss.LAPTOP}
    r.stop()
    assert loud(heard(wait(r.saved, r.failed)[0]), 440, 0.3, 0.8) > 3000


def test_the_mixer():
    m, ones = ss.Mixer(), np.full((480, 2), 30000, np.int16)
    m.add("a", 0.1, ones)
    m.add("a", 0.112, ones)  # 2 ms late: follows on without a gap
    m.add("b", 0.1, ones)
    m.add("b", 0.5, ones)  # quiet in between
    x = np.frombuffer(m.take(0.6), np.int16).reshape(-1, 2)[:, 0]
    assert len(x) == 0.6 * ss.RATE and not x[:4800].any() and (x[4800:5280] == 32767).all() and (x[5280:5760] == 30000).all()
    assert not x[5760:24000].any() and (x[24000:24480] == 30000).all()
    m.add("c", 0.0, ones)  # far too late
    assert m.take(0.6) == b"" and not any(m.take(0.7))


def test_a_long_stall_loses_nothing():
    m = ss.Mixer()
    m.add("a", 0.5, np.full((3 * ss.RATE, 2), 100, np.int16))  # three seconds at once
    x = np.frombuffer(b"".join(iter(lambda: m.take(4), b"")), np.int16).reshape(-1, 2)[:, 0]
    assert len(x) == 4 * ss.RATE and (x[ss.RATE // 2:ss.RATE * 7 // 2] == 100).all() and not x[ss.RATE * 7 // 2:].any()


def test_an_encoder_that_is_slow_to_start(app, tmp_path, monkeypatch):  # noqa: F811
    """On a busy laptop it takes no sound at first, even after you say stop."""
    send, since = sr._Work._send_sound, time.monotonic()
    monkeypatch.setattr(sr._Work, "_send_sound", lambda self: send(self) if time.monotonic() - since > 3.5 else False)
    sound, _length, _laptop, _mic, _when = record(tmp_path, [ss.LAPTOP], 1)
    assert loud(sound, 440, 0.2, 0.8) > 3000


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_windows_knows_these():
    ss._interfaces()


@pytest.mark.parametrize("said, sound", [
    ("record my screen with sound", "+laptop"), ("record my screen with audio", "+laptop"), ("screen record with my mic", "+mic"),
    ("yo screen rec with the mic on", "+mic"), ("record this with my voice", "+mic"), ("start recording with laptop sound", "+laptop"),
    ("record my screen with laptop sound and my mic", "+laptop,+mic"), ("record my screen with mic and system audio", "+laptop,+mic"),
    ("record my screen with both", "+laptop,+mic"), ("record my screen with game audio", "+laptop"), ("record my screen and my mic", "+mic"),
    ("record my screen without sound", "-laptop,-mic"), ("record my screen no sound", "-laptop,-mic"),
    ("record my screen without the mic", "-mic"), ("record my screen without laptop sound", "-laptop"), ("record my screen on mute", "-laptop,-mic"),
])
def test_start_with(on, said, sound):  # noqa: F811
    assert [(x.action, x.args) for x in understood(said)] == [("record_start", {"sound": sound})]


@pytest.mark.parametrize("said, sound", [
    ("turn on the mic", "+mic"), ("turn my mic on", "+mic"), ("unmute my mic", "+mic"), ("add my mic", "+mic"), ("record my mic too", "+mic"),
    ("turn on laptop sound", "+laptop"), ("laptop sound on", "+laptop"), ("turn on the sound in the recording", "+laptop"),
    ("turn off the mic", "-mic"), ("mute my mic", "-mic"), ("mic off", "-mic"), ("stop recording my mic", "-mic"),
    ("turn off the laptop sound", "-laptop"), ("stop recording sound", "-laptop"), ("mute both", "-laptop,-mic"),
])
def test_switch_by_voice(on, monkeypatch, said, sound):  # noqa: F811
    on[0] = True
    monkeypatch.setattr(U, "recorded", lambda: set(BOTH))
    assert [(x.action, x.args) for x in understood(said)] == [("record_sound", {"sound": sound})]


def test_mic_off_still_stops_listening(on):  # noqa: F811
    for on[0] in (False, True):  # the recording doesn't have the microphone in it
        assert [x.action for x in understood("turn off the mic")] == ["pause_listening"]
        assert not any(x.action == "record_sound" for x in understood("mute the sound"))


def test_what_the_engine_hands_on(eng, monkeypatch):  # noqa: F811
    assert eng.handle("record my screen with my mic").after == "record_start:+mic"
    assert eng.handle("record my screen").after == "record_start"
    for x in (eng, eng.understanding):
        monkeypatch.setattr(x, "recording", lambda: True)
    monkeypatch.setattr(eng.understanding, "recorded", lambda: {ss.MIC})
    r = eng.handle("record my screen with laptop sound")
    assert r.after == "record_sound:+laptop" and r.text == "Recording laptop sound too."
    assert eng.handle("mute my mic").after == "record_sound:-mic"


def test_only_known_sounds():
    with pytest.raises(ValidationError):
        validate(Intent("record_start", {"sound": "+camera"}, "rules"))


def test_the_pill_shows_which(app):  # noqa: F811
    from emerus.ui.record_pill import RecordPill

    did = []
    pill = RecordPill(lambda: 1.0, lambda: None, lambda _p: None, lambda *a: did.append(a))
    pill.show_sound({ss.MIC})
    pill.recording()
    assert "is being recorded" in pill.sounds[ss.MIC].toolTip() and "isn't recorded" in pill.sounds[ss.LAPTOP].toolTip()
    pill.sounds[ss.MIC].click()
    pill.sounds[ss.LAPTOP].click()
    assert did == [(ss.MIC, False), (ss.LAPTOP, True)]
    pill.saving()
    assert not pill.sounds[ss.MIC].isEnabled()
    pill.over()


def test_both_are_off_to_begin_with():
    from emerus.storage.settings import DEFAULTS

    assert DEFAULTS["record_laptop_sound"] is DEFAULTS["record_mic"] is False

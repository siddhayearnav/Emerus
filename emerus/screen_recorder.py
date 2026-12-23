"""Records the screen as a video when you ask for it ("record my screen"), until you stop it.

It records the screen your mouse is on when you ask, with the mouse pointer, into Videos > Screen
Recordings, where Windows puts its own. Laptop sound and your microphone are off until you switch them
on (see screen_sound.py). Emerus's popup and the stop button stay out of
the video. It never leaves this computer.

The pictures are taken with Windows' own drawing functions and made into an MP4 by Qt, which Emerus
already uses for music. Both happen on a separate thread, so Emerus keeps listening.
"""

from __future__ import annotations

import ctypes
import logging
import shutil
import sys
import time
from collections import deque
from datetime import datetime
from pathlib import Path
from typing import Callable, Iterable, Optional

from PySide6.QtCore import QObject, Qt, QThread, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QImage

from emerus import screen_sound

log = logging.getLogger("emerus.recorder")

FPS = 30
BITS, MOST_BITS = 6, 40_000_000  # a second, for each pixel and at most: about 90 MB a minute for a full HD screen
ROOM = 500 * 1024 * 1024  # stop before the disk is this close to full
SOUND_BITS = 160_000  # a second, about 1 MB a minute
SOUND_WAIT = 6  # seconds for the last sound to get into the video
LAST_WORDS = 10_000  # ms to finish the file when Emerus closes
Rect = tuple[int, int, int, int]  # x, y, width, height in real pixels


def folder() -> Path:
    from PySide6.QtCore import QStandardPaths

    videos = QStandardPaths.writableLocation(QStandardPaths.MoviesLocation)
    return Path(videos or Path.home() / "Videos") / "Screen Recordings"


def free_name(where: Path, now: datetime) -> Path:
    base = f"Emerus {now:%Y-%m-%d %H%M%S}"
    path, n = where / f"{base}.mp4", 2
    while path.exists():
        path, n = where / f"{base} ({n}).mp4", n + 1
    return path


def latest(where: Path) -> Optional[Path]:
    made = list(where.glob("*.mp4")) if where.is_dir() else []
    return max(made, key=lambda p: p.stat().st_mtime, default=None)


def length(seconds: float) -> str:
    s = int(seconds)
    return f"{s // 3600}:{s // 60 % 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


# ------------------------------------------------------------------ Windows
class _Point(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class _Rect(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long), ("right", ctypes.c_long), ("bottom", ctypes.c_long)]


class _Monitor(ctypes.Structure):
    _fields_ = [("size", ctypes.c_ulong), ("all", _Rect), ("work", _Rect), ("flags", ctypes.c_ulong)]


class _Cursor(ctypes.Structure):
    _fields_ = [("size", ctypes.c_ulong), ("flags", ctypes.c_ulong), ("handle", ctypes.c_void_p), ("at", _Point)]


class _Icon(ctypes.Structure):
    _fields_ = [("is_icon", ctypes.c_int), ("x", ctypes.c_ulong), ("y", ctypes.c_ulong), ("mask", ctypes.c_void_p), ("color", ctypes.c_void_p)]


class _Header(ctypes.Structure):
    _fields_ = [("size", ctypes.c_ulong), ("width", ctypes.c_long), ("height", ctypes.c_long), ("planes", ctypes.c_ushort), ("bits", ctypes.c_ushort),
                ("compression", ctypes.c_ulong), ("image", ctypes.c_ulong), ("xppm", ctypes.c_long), ("yppm", ctypes.c_long),
                ("used", ctypes.c_ulong), ("important", ctypes.c_ulong)]


def _dlls():
    """Own copies, so the argument types set here can't clash with other code that uses these libraries."""
    u, g = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32")
    h, i, n = ctypes.c_void_p, ctypes.c_int, ctypes.c_uint
    for f, args, result in (
        (u.GetDC, [h], h), (u.ReleaseDC, [h, h], i), (u.GetCursorPos, [ctypes.POINTER(_Point)], i), (u.GetCursorInfo, [ctypes.POINTER(_Cursor)], i),
        (u.GetIconInfo, [h, ctypes.POINTER(_Icon)], i), (u.DrawIconEx, [h, i, i, h, i, i, n, h, n], i),
        (u.MonitorFromPoint, [_Point, ctypes.c_ulong], h), (u.GetMonitorInfoW, [h, ctypes.POINTER(_Monitor)], i),
        (u.SetWindowDisplayAffinity, [h, ctypes.c_ulong], i),
        (g.CreateCompatibleDC, [h], h), (g.DeleteDC, [h], i), (g.SelectObject, [h, h], h), (g.DeleteObject, [h], i),
        (g.BitBlt, [h, i, i, i, i, h, i, i, ctypes.c_ulong], i),
        (g.CreateDIBSection, [h, ctypes.POINTER(_Header), n, ctypes.POINTER(h), h, ctypes.c_ulong], h),
    ):
        f.argtypes, f.restype = args, result
    return u, g


def screen_under_mouse() -> Rect:
    user, _ = _dlls()
    at, m = _Point(), _Monitor(size=ctypes.sizeof(_Monitor))
    user.GetCursorPos(ctypes.byref(at))
    if not user.GetMonitorInfoW(user.MonitorFromPoint(at, 1), ctypes.byref(m)):
        raise OSError("Windows didn't tell me which screen to record")
    return m.all.left, m.all.top, m.all.right - m.all.left, m.all.bottom - m.all.top


def keep_out_of_video(widget, out: bool = True) -> bool:
    """Windows leaves this window out of recordings and screenshots, while you still see it."""
    if sys.platform != "win32":
        return False
    return bool(_dlls()[0].SetWindowDisplayAffinity(int(widget.winId()), 0x11 if out else 0))


class Grabber:
    """Takes pictures of one part of the screen, with the mouse pointer. Use it on one thread only."""

    def __init__(self, rect: Rect):
        self.x, self.y = rect[:2]
        self.w, self.h = rect[2] // 2 * 2, rect[3] // 2 * 2  # H.264 needs even sizes
        self.user, self.gdi = _dlls()
        self.screen = self.user.GetDC(None)
        self.dc = self.gdi.CreateCompatibleDC(self.screen)
        head = _Header(size=ctypes.sizeof(_Header), width=self.w, height=-self.h, planes=1, bits=32)
        bits = ctypes.c_void_p()
        self.bitmap = self.gdi.CreateDIBSection(self.dc, ctypes.byref(head), 0, ctypes.byref(bits), None, 0)
        if not self.bitmap or not bits.value:
            self.close()
            raise OSError("Windows didn't give me room for the video")
        self.old = self.gdi.SelectObject(self.dc, self.bitmap)
        self.buffer = (ctypes.c_ubyte * (self.w * self.h * 4)).from_address(bits.value)

    def take(self) -> Optional[QImage]:
        """None while Windows hides the screen, such as at the lock screen."""
        if not self.gdi.BitBlt(self.dc, 0, 0, self.w, self.h, self.screen, self.x, self.y, 0x00CC0020):
            return None
        self._pointer()
        return QImage(self.buffer, self.w, self.h, self.w * 4, QImage.Format_RGB32).copy()

    def _pointer(self) -> None:
        c, icon = _Cursor(size=ctypes.sizeof(_Cursor)), _Icon()
        if not self.user.GetCursorInfo(ctypes.byref(c)) or not c.flags & 1 or not self.user.GetIconInfo(c.handle, ctypes.byref(icon)):
            return
        self.user.DrawIconEx(self.dc, c.at.x - self.x - icon.x, c.at.y - self.y - icon.y, c.handle, 0, 0, 0, None, 3)
        for picture in (icon.mask, icon.color):
            if picture:
                self.gdi.DeleteObject(picture)

    def close(self) -> None:
        if getattr(self, "old", None):
            self.gdi.SelectObject(self.dc, self.old)
        if self.bitmap:
            self.gdi.DeleteObject(self.bitmap)
        self.gdi.DeleteDC(self.dc)
        self.user.ReleaseDC(None, self.screen)
        self.bitmap = self.old = None


# ---------------------------------------------------------------- the video
class _Work(QObject):
    """Lives on the recorder's thread, with everything that makes the video."""

    began = Signal()
    done = Signal(float, str)  # seconds of video, why it ended by itself or ""
    lost = Signal(str)  # laptop sound or the microphone doesn't work

    def __init__(self, rect: Rect, path: Path, grabber: Callable[[Rect], object], on: Iterable[str], mic, devices: dict):
        super().__init__()
        self.rect, self.path, self.make = rect, path, grabber
        self.on, self.mic, self.devices = set(on), mic, devices
        self.grab = self.recorder = self.sound = None
        self.pieces: deque[bytes] = deque()  # sound on its way to the video
        self.why, self.last, self.frames, self.ending, self.over = "", 0.0, 0, False, False

    @Slot()
    def start(self) -> None:
        from PySide6.QtMultimedia import (QAudioBufferInput, QAudioFormat, QMediaCaptureSession, QMediaFormat, QMediaRecorder,
                                          QVideoFrameInput)

        try:
            self.grab = self.make(self.rect)
            self.session, self.input, self.recorder = QMediaCaptureSession(self), QVideoFrameInput(self), QMediaRecorder(self)
            kind = QMediaFormat(QMediaFormat.MPEG4)
            kind.setVideoCodec(QMediaFormat.VideoCodec.H264)
            kind.setAudioCodec(QMediaFormat.AudioCodec.AAC)
            self.form = QAudioFormat()
            self.form.setSampleRate(screen_sound.RATE)
            self.form.setChannelCount(2)
            self.form.setSampleFormat(QAudioFormat.Int16)
            self.ear = QAudioBufferInput(self.form, self)
            self.ear.readyToSendAudioBuffer.connect(self._send_sound)
            self.recorder.setMediaFormat(kind)
            self.recorder.setEncodingMode(QMediaRecorder.AverageBitRateEncoding)  # by quality alone, a game takes 450 MB a minute
            self.recorder.setVideoBitRate(min(MOST_BITS, self.rect[2] * self.rect[3] * BITS))
            self.recorder.setVideoFrameRate(FPS)
            self.recorder.setAudioBitRate(SOUND_BITS)
            self.recorder.setOutputLocation(QUrl.fromLocalFile(str(self.path)))
            self.recorder.errorOccurred.connect(self._error)
            self.recorder.recorderStateChanged.connect(self._state)
            self.session.setVideoFrameInput(self.input)
            self.session.setAudioBufferInput(self.ear)
            self.session.setRecorder(self.recorder)
            self.grab.take()  # the first one can take Windows two seconds, so it isn't part of the video
            self.recorder.record()
        except Exception as e:
            return self._error(None, str(e))
        self.zero = time.perf_counter()
        self.sound = screen_sound.Sound(self.zero, self.on, self.pieces.append, self.lost.emit, self.mic, self.devices)
        self.sound.on = self.on  # you may have switched one just now
        self.sound.start()
        self.clock = QTimer(self)
        self.clock.setTimerType(Qt.PreciseTimer)
        self.clock.setSingleShot(True)
        self.clock.timeout.connect(self._frame)
        self.clock.start(0)
        self.space = QTimer(self)
        self.space.timeout.connect(self._check_space)
        self.space.start(5000)
        self.began.emit()

    def _frame(self) -> None:
        from PySide6.QtMultimedia import QVideoFrame

        now = time.perf_counter() - self.zero
        picture = self.grab.take()  # Windows may let this wait for the screen's next refresh, so the next one is timed from here
        self.clock.start(max(0, round((now + 1 / FPS - (time.perf_counter() - self.zero)) * 1000)))
        self._send_sound()
        if picture is None:
            return
        frame = QVideoFrame(picture)
        frame.setStartTime(round(now * 1e6))
        frame.setEndTime(round((now + 1 / FPS) * 1e6))
        if self.input.sendVideoFrame(frame):  # False while the video is still busy with the ones before
            self.last, self.frames = now, self.frames + 1

    def _send_sound(self) -> bool:
        """False while the video is still busy with what came before."""
        from PySide6.QtMultimedia import QAudioBuffer

        while self.pieces:
            if not self.ear.sendAudioBuffer(QAudioBuffer(self.pieces[0], self.form)):
                return False
            self.pieces.popleft()
        return True

    def switch(self, name: str, on: bool) -> None:
        """Called straight from the main thread, so the microphone is off at once even if a picture takes long."""
        self.on = self.on | {name} if on else self.on - {name}
        if self.sound is not None:
            self.sound.switch(name, on)

    def _check_space(self) -> None:
        if shutil.disk_usage(self.path.parent).free < ROOM:
            self.why = "your disk is almost full"
            self.stop()

    @Slot()
    def stop(self) -> None:
        from PySide6.QtMultimedia import QMediaRecorder

        if self.over or self.ending or self.recorder is None:
            return
        self.ending = True
        self._rest()
        if self.recorder.recorderState() == QMediaRecorder.StoppedState:
            self._finish()
        else:
            self._last_sound(time.monotonic() + SOUND_WAIT)

    def _last_sound(self, until: float) -> None:
        """Ends the video once it has all the sound. On a busy laptop that can take a few seconds."""
        if self.over:
            return
        if not self._send_sound() and time.monotonic() < until:
            QTimer.singleShot(10, self, lambda: self._last_sound(until))  # Qt takes more only while this thread's events run
            return
        if self.pieces:
            log.warning("The last sound of the recording didn't fit in")
        self.recorder.stop()  # goes on in _state, once the file is complete

    def _rest(self) -> None:
        for timer in (getattr(self, "clock", None), getattr(self, "space", None)):
            if timer is not None:
                timer.stop()
        if self.sound is not None:
            self.sound.stop()  # closes the microphone

    def _state(self, state) -> None:
        from PySide6.QtMultimedia import QMediaRecorder

        if state == QMediaRecorder.StoppedState:
            self._finish()

    def _error(self, _kind, text: str) -> None:
        log.warning("Recording: %s", text)
        self.why = self.why or text or "the video couldn't be made"
        self._rest()
        if self.recorder is None or self.frames == 0:
            self._finish()
        else:
            self.stop()

    def _finish(self) -> None:
        if self.over:
            return
        self.over = True
        self._rest()
        if self.grab is not None:
            self.grab.close()
        self.done.emit(self.last if self.frames else 0.0, self.why)


class ScreenRecorder(QObject):
    """One recording at a time. Use it from Qt's main thread."""

    started = Signal()
    saved = Signal(object, float, str)  # the file, its seconds, and why it ended if you didn't stop it
    failed = Signal(str)
    sound_changed = Signal()
    lost = Signal(str)  # screen_sound.LAPTOP or MIC: it doesn't work, so it was switched off
    _stop = Signal()
    _switch = Signal(str, bool)

    def __init__(self, grabber: Callable[[Rect], object] = Grabber, devices: dict = screen_sound.DEVICES):
        super().__init__()
        self._grabber, self._devices = grabber, devices
        self.sound: frozenset[str] = frozenset()  # what is being recorded besides the picture
        self._thread: Optional[QThread] = None
        self._work: Optional[_Work] = None
        self.path: Optional[Path] = None
        self._since = 0.0

    @property
    def on(self) -> bool:
        return self._thread is not None

    @property
    def seconds(self) -> float:
        return time.monotonic() - self._since if self.on and self._since else 0.0

    def start(self, rect: Rect, where: Path, now: datetime, sound: Iterable[str] = (), mic=None) -> None:
        """`sound`: screen_sound.LAPTOP, MIC, both or neither. `mic`: which one, None for the usual one.
        Raises OSError with a reason to show."""
        if self.on:
            return
        where.mkdir(parents=True, exist_ok=True)
        if shutil.disk_usage(where).free < ROOM:
            raise OSError("your disk is almost full")
        self.path = free_name(where, now)
        self.sound = frozenset(sound)
        self._thread, self._work = QThread(), _Work(rect, self.path, self._grabber, self.sound, mic, self._devices)
        self._work.moveToThread(self._thread)
        self._thread.started.connect(self._work.start)
        self._stop.connect(self._work.stop)
        self._switch.connect(self._work.switch, Qt.DirectConnection)
        self._work.lost.connect(self._lost, Qt.QueuedConnection)
        self._work.began.connect(self._began)
        self._work.done.connect(self._done, Qt.QueuedConnection)
        self._since = 0.0
        self._thread.start()

    @Slot()
    def _began(self) -> None:
        self._since = time.monotonic()
        self.started.emit()

    def switch(self, name: str, on: bool) -> None:
        """Laptop sound or the microphone on or off, for this recording."""
        if self.on and on != (name in self.sound):
            self.sound = self.sound | {name} if on else self.sound - {name}
            self._switch.emit(name, on)
            self.sound_changed.emit()

    @Slot(str)
    def _lost(self, name: str) -> None:
        if self.on and name in self.sound:
            self.switch(name, False)
            self.lost.emit(name)

    def stop(self) -> None:
        if self.on:
            self._stop.emit()

    def close(self) -> None:
        """Emerus is closing: finish the file first."""
        if not self.on:
            return
        thread, work, result = self._thread, self._work, []
        work.done.connect(lambda *how: (result.append(how), thread.quit()), Qt.DirectConnection)  # the main thread's events have ended
        self.stop()
        if thread.wait(LAST_WORDS) and result and self.on:
            self._done(*result[0])

    @Slot(float, str)
    def _done(self, seconds: float, why: str) -> None:
        if not self.on:  # close() was first
            return
        thread, work, path = self._thread, self._work, self.path
        self._stop.disconnect(work.stop)
        self._switch.disconnect(work.switch)
        work.deleteLater()
        thread.quit()
        thread.wait(3000)
        self._thread = self._work = None
        self.sound = frozenset()
        if seconds > 0 and path.exists() and path.stat().st_size > 1000:
            self.saved.emit(path, seconds, why)
        else:
            path.unlink(missing_ok=True)  # an empty file it just made itself
            self.failed.emit(why or "nothing was recorded")

"""The sound of a screen recording: what the laptop plays, what the microphone hears, both or neither.

Each has its own switch, also while recording. A switch that is off means its device isn't open at all.
The video always gets a sound track, silent while both are off, so they can be switched on halfway.

Everything is mixed on a separate thread and handed on in short pieces. Nothing is kept or saved here.
"""

from __future__ import annotations

import ctypes
import logging
import sys
import threading
import time
from collections import deque
from typing import Callable, Iterable

import numpy as np

log = logging.getLogger("emerus.recorder")

LAPTOP, MIC = "laptop", "mic"
NAMES = {LAPTOP: "laptop sound", MIC: "your microphone"}
RATE = 48_000
BEHIND = 0.25  # seconds of sound held back, so that late pieces still land in the right place
SLACK = 0.1  # how far a source may drift before it's put back in step
STEP = 0.02
MOST = 30  # seconds of sound that may wait
PATIENCE = 4.0  # seconds to keep trying a device, such as while headphones are being plugged in


def spoken(which: Iterable[str]) -> str:
    """"laptop sound and your microphone", or "no sound"."""
    which = set(which)
    return " and ".join(NAMES[k] for k in (LAPTOP, MIC) if k in which) or "no sound"


# ------------------------------------------------------------- the two devices
class Microphone:
    """The microphone picked in Settings."""

    def __init__(self, device=None):
        import sounddevice as sd

        self.pieces: deque = deque(maxlen=2000)
        self.stream = sd.InputStream(samplerate=RATE, channels=1, dtype="int16", device=device, callback=self._heard)
        self.stream.start()

    def _heard(self, data, _frames, when, _status) -> None:
        late = when.currentTime - when.inputBufferAdcTime  # how long ago the first of it was said
        late = late if 0 < late < BEHIND else len(data) / RATE
        self.pieces.append((time.perf_counter() - late, np.repeat(data, 2, axis=1)))

    def read(self) -> list:
        """[(when it started, samples)], or OSError when the device is gone."""
        if not self.stream.active:
            raise OSError("the microphone stopped")
        return [self.pieces.popleft() for _ in range(len(self.pieces))]

    def close(self) -> None:
        self.stream.abort()
        self.stream.close()


class _Format(ctypes.Structure):
    _pack_ = 1
    _fields_ = [("tag", ctypes.c_ushort), ("channels", ctypes.c_ushort), ("rate", ctypes.c_ulong), ("per_second", ctypes.c_ulong),
                ("align", ctypes.c_ushort), ("bits", ctypes.c_ushort), ("extra", ctypes.c_ushort)]


def _interfaces():
    """The part of Windows' audio interface that's needed, in the order Windows has it."""
    from comtypes import COMMETHOD, GUID, IUnknown

    P, HR, u32, i64, ptr = ctypes.POINTER, ctypes.HRESULT, ctypes.c_uint32, ctypes.c_longlong, ctypes.c_void_p

    def unused(name):
        return COMMETHOD([], HR, name)

    class Device(IUnknown):
        _iid_ = GUID("{D666063F-1587-4E43-81F1-B948E807363F}")
        _methods_ = [
            COMMETHOD([], HR, "Activate", (["in"], P(GUID)), (["in"], u32), (["in"], ptr), (["out"], P(P(IUnknown)))),
            unused("OpenPropertyStore"),
            COMMETHOD([], HR, "GetId", (["out"], P(ptr))),
        ]

    class Devices(IUnknown):
        _iid_ = GUID("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
        _methods_ = [
            unused("EnumAudioEndpoints"),
            COMMETHOD([], HR, "GetDefaultAudioEndpoint", (["in"], u32), (["in"], u32), (["out"], P(P(Device)))),
        ]

    class Client(IUnknown):
        _iid_ = GUID("{1CB9AD4C-DBFA-4C32-B178-C2F568A703B2}")
        _methods_ = [
            COMMETHOD([], HR, "Initialize", (["in"], u32), (["in"], u32), (["in"], i64), (["in"], i64), (["in"], P(_Format)), (["in"], ptr)),
            unused("GetBufferSize"), unused("GetStreamLatency"), unused("GetCurrentPadding"), unused("IsFormatSupported"),
            unused("GetMixFormat"), unused("GetDevicePeriod"),
            COMMETHOD([], HR, "Start"),
            COMMETHOD([], HR, "Stop"),
            unused("Reset"), unused("SetEventHandle"),
            COMMETHOD([], HR, "GetService", (["in"], P(GUID)), (["out"], P(P(IUnknown)))),
        ]

    class Capture(IUnknown):
        _iid_ = GUID("{C8ADBD64-E71E-48A0-A4DE-185C395CD317}")
        _methods_ = [
            COMMETHOD([], HR, "GetBuffer", (["out"], P(ptr)), (["out"], P(u32)), (["out"], P(u32)), (["out"], P(ctypes.c_uint64)),
                      (["out"], P(ctypes.c_uint64))),
            COMMETHOD([], HR, "ReleaseBuffer", (["in"], u32)),
            COMMETHOD([], HR, "GetNextPacketSize", (["out"], P(u32))),
        ]

    return Devices, Client, Capture


class Laptop:
    """What the speakers or headphones play right now. Windows sends nothing while it's quiet."""

    LOOPBACK, CONVERT, QUALITY = 0x00020000, 0x80000000, 0x08000000
    SILENT = 2

    def __init__(self, _device=None):
        import comtypes
        from comtypes import GUID, CoCreateInstance

        Devices, Client, Capture = _interfaces()
        self.devices = CoCreateInstance(GUID("{BCDE0395-E52F-467C-8E3D-C4579291692E}"), Devices, comtypes.CLSCTX_ALL)
        device = self.devices.GetDefaultAudioEndpoint(0, 0)
        self.name, self.looked = self._id(device), time.monotonic()
        self.client = device.Activate(Client._iid_, comtypes.CLSCTX_ALL, None).QueryInterface(Client)
        form = _Format(1, 2, RATE, RATE * 4, 4, 16, 0)
        # Windows keeps up to 5 seconds for when the laptop is busy
        self.client.Initialize(0, self.LOOPBACK | self.CONVERT | self.QUALITY, 50_000_000, 0, ctypes.byref(form), None)
        self.capture = self.client.GetService(Capture._iid_).QueryInterface(Capture)
        self.client.Start()

    @staticmethod
    def _id(device) -> str:
        at = device.GetId()
        try:
            return ctypes.wstring_at(at)
        finally:
            ctypes.windll.ole32.CoTaskMemFree(ctypes.c_void_p(at))

    def read(self) -> list:
        if time.monotonic() - self.looked > 1:  # did you plug in headphones?
            self.looked = time.monotonic()
            if self._id(self.devices.GetDefaultAudioEndpoint(0, 0)) != self.name:
                raise OSError("the sound goes somewhere else now")
        pieces = []
        while self.capture.GetNextPacketSize():
            at, frames, flags, _place, when = self.capture.GetBuffer()
            if frames and not flags & self.SILENT:
                data = np.frombuffer(ctypes.string_at(at, frames * 4), np.int16).reshape(-1, 2)
                now = time.perf_counter()  # Windows' own time for it (`when`) counts on the same clock
                pieces.append((when / 1e7 if 0 <= now - when / 1e7 < BEHIND else now - frames / RATE, data))
            self.capture.ReleaseBuffer(frames)
        return pieces

    def close(self) -> None:
        self.client.Stop()
        self.capture = self.client = self.devices = None


DEVICES = {LAPTOP: Laptop, MIC: Microphone}


# ------------------------------------------------------------------ the mixer
class Mixer:
    """Lays the pieces of every source on one line of time and gives it back in order, without gaps."""

    def __init__(self) -> None:
        self.given = 0  # samples handed on so far
        self.line = np.zeros((RATE, 2), np.int32)  # what comes after those, at least a second
        self.next: dict[str, int] = {}  # where each source goes on

    def add(self, name: str, at: float, data: np.ndarray) -> None:
        """`at`: seconds since the start of the video."""
        place = round(at * RATE)
        expected = self.next.get(name)
        if expected is not None and abs(expected - place) < SLACK * RATE:
            place = expected  # following on exactly, or you'd hear clicks
        self.next[name] = place + len(data)
        start = place - self.given
        if start < 0:  # too late for that part
            data, start = data[-start:], 0
        more = min(start + len(data), MOST * RATE) - len(self.line)
        if more > 0:  # the laptop was too busy to look for a while, so a lot comes at once
            self.line = np.concatenate([self.line, np.zeros((more, 2), np.int32)])
        data = data[:max(0, len(self.line) - start)]
        if len(data):
            self.line[start:start + len(data)] += data

    def forget(self, name: str) -> None:
        self.next.pop(name, None)

    def take(self, until: float) -> bytes:
        n = min(round(until * RATE) - self.given, len(self.line))
        if n <= 0:
            return b""
        out = np.clip(self.line[:n], -32768, 32767).astype(np.int16).tobytes()
        self.line = np.concatenate([self.line[n:], np.zeros((max(0, RATE - len(self.line) + n), 2), np.int32)])
        self.given += n
        return out


class Sound:
    """Runs from start() to stop(). `give` gets the sound, `lost` the name of a device that doesn't work.
    Both are called on this thread."""

    def __init__(self, zero: float, on: Iterable[str], give: Callable[[bytes], None], lost: Callable[[str], None],
                 device=None, devices: dict = DEVICES):
        self.zero, self.on = zero, set(on)
        self._give, self._lost, self._device, self._devices = give, lost, device, devices
        self._open: dict[str, object] = {}
        self._since: dict[str, float] = {}  # when a device that doesn't work was first tried
        self._again: dict[str, float] = {}
        self._mixer = Mixer()
        self._over = threading.Event()
        self._thread = threading.Thread(target=self._run, name="screen sound", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def switch(self, name: str, on: bool) -> None:
        self.on = self.on | {name} if on else self.on - {name}

    def stop(self) -> None:
        """Hands on the last of it first."""
        self._over.set()
        self._thread.join(3)

    def _run(self) -> None:
        windows = sys.platform == "win32"
        if windows:
            import comtypes

            comtypes.CoInitialize()
        try:
            while not self._over.wait(STEP):
                now = time.perf_counter()  # from before a device is opened, which can take a while
                self._turn()
                self._hand_on(now - self.zero - BEHIND)
            self._turn()
            self._hand_on(time.perf_counter() - self.zero)
        except Exception:
            log.exception("The sound of the recording stopped")
            for name in self.on:
                self._lost(name)
        finally:
            for name in list(self._open):
                self._shut(name)
            if windows:
                comtypes.CoUninitialize()

    def _hand_on(self, until: float) -> None:
        while piece := self._mixer.take(until):
            self._give(piece)

    def _turn(self) -> None:
        on = self.on
        for name in DEVICES:
            if name not in on:
                self._shut(name)
                self._since.pop(name, None)
                self._again.pop(name, None)
                continue
            now = time.monotonic()
            if now < self._again.get(name, 0):
                continue
            try:
                if name not in self._open:
                    self._open[name] = self._devices[name](self._device if name == MIC else None)
                for when, data in self._open[name].read():
                    if name in self.on:  # not what came in after you switched it off
                        self._mixer.add(name, when - self.zero, data)
                self._since.pop(name, None)
            except Exception as e:  # sounddevice and comtypes each have their own kinds
                self._shut(name)
                self._again[name] = now + 0.5
                if now - self._since.setdefault(name, now) > PATIENCE:
                    log.warning("Recording without %s: %s", NAMES[name], e)
                    self.switch(name, False)
                    self._lost(name)

    def _shut(self, name: str) -> None:
        device = self._open.pop(name, None)
        self._mixer.forget(name)
        if device is not None:
            try:
                device.close()
            except Exception as e:
                log.info("Closing %s: %s", NAMES[name], e)

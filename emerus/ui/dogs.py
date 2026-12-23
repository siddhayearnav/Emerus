"""Easter egg: pixel dogs flood every screen, bark for five seconds and are gone.

Black and brown dogs spell ANUBHAV in the middle, lighter ones fill the rest.

The sheets they're drawn on never take the keyboard, and clicks go through them. They close by
a timer of their own, so they go away on time even if drawing or sound fails.
"""

from __future__ import annotations

import logging
import math
import random
import threading
import wave
from pathlib import Path

import numpy as np
from PySide6.QtCore import QElapsedTimer, QPointF, Qt, QTimer
from PySide6.QtGui import QGuiApplication, QImage, QPainter, QPixmap
from PySide6.QtWidgets import QWidget

from emerus.assistant.dogs import SECONDS
from emerus.ui import dogs_art

log = logging.getLogger("emerus.dogs")

STEP = 33  # ms between frames
FLOOD = 1.3  # seconds until the last dog is in
LEAVE = 4.4  # when they start to drop out of sight
RATE = 22050
BARKS = Path(__file__).with_name("barks")  # short recordings of real barks, played in the order of their names
BREATH = 0.03  # seconds between two barks
HALVES = 2  # the dogs take turns: one half opens its mouth, then the other


# ------------------------------------------------------------------ barks
def load_barks(folder: Path = BARKS) -> list[np.ndarray]:
    """The recordings, or none if they can't be read: then the dogs are quiet."""
    out = []
    try:
        for file in sorted(folder.glob("*.wav")):
            with wave.open(str(file), "rb") as w:
                if (w.getframerate(), w.getnchannels(), w.getsampwidth()) != (RATE, 1, 2):
                    raise ValueError(f"{file.name} isn't {RATE} Hz, mono, 16 bit")
                out.append(np.frombuffer(w.readframes(w.getnframes()), np.int16))
    except (OSError, EOFError, ValueError, wave.Error) as e:
        log.warning("Couldn't read the barks: %s", e)
        return []
    return [b for b in out if len(b)]


def plan_barks(barks: list[np.ndarray]) -> list[tuple[float, float, int]]:
    """(start, end, which bark), one after the other and round again until the dogs leave."""
    out: list[tuple[float, float, int]] = []
    t = 0.05
    while barks:
        n = len(out) % len(barks)
        end = t + len(barks[n]) / RATE
        if end > SECONDS - 0.2:
            break
        out.append((t, end, n))
        t = end + BREATH
    return out


def bark_sound(barks: list[np.ndarray], plan: list[tuple[float, float, int]]) -> np.ndarray:
    """All of it as one sound, which ends before the dogs are gone."""
    out = np.zeros(int(RATE * (SECONDS - 0.2)), np.int16)
    for start, _end, n in plan:
        i = int(start * RATE)
        out[i:i + len(barks[n])] = barks[n][:len(out) - i]
    return out


# ------------------------------------------------------------------ dogs
class Dog:
    def __init__(self, x: float, y: float, size: int, coat: int, half: int, start: float, phase: float):
        self.x, self.y, self.size = x, y, size  # where it sits, and how big one of its pixels is
        self.coat, self.half, self.start, self.phase = coat, half, start, phase


def grid(w: float) -> tuple[int, float, float]:
    """(size of a dog's pixels, from one dog to the next, from one row to the next) for a screen this wide."""
    gap = w / (len(dogs_art.WORD[0]) + 2)  # the word and a light dog on either side
    size = max(1, math.ceil(gap / dogs_art.WIDE - 0.1))  # big enough to leave no gaps
    return size, gap, gap * 0.95


def pack(w: float, h: float, rng: random.Random) -> list[Dog]:
    """Dogs all over a sheet of w by h, the far ones first. In the middle, the dark ones spell the word."""
    word, letters = dogs_art.WORD, len(dogs_art.WORD[0])
    size, gap_x, gap_y = grid(w)
    side, above = math.ceil((w / gap_x - letters) / 2), math.ceil((h / gap_y - len(word)) / 2)
    left, top = (w - letters * gap_x) / 2, (h - len(word) * gap_y) / 2
    dark = len(dogs_art.DARK)
    out = []
    for r in range(-above, len(word) + above):
        row = []
        for c in range(-side, letters + side):
            spells = 0 <= r < len(word) and 0 <= c < letters and word[r][c] == "X"
            coat = rng.randrange(dark) if spells else rng.randrange(dark, len(dogs_art.COATS))
            x = left + (c + 0.5) * gap_x - dogs_art.WIDE * size / 2
            y = top + r * gap_y + rng.choice((-1, 0, 1)) * size
            up = 1 - (r + above) / (len(word) + 2 * above)  # the bottom of the screen fills first
            start = rng.uniform(0, 0.35) + up * (FLOOD - 0.65)
            row.append(Dog(x, y, size, coat, rng.randrange(HALVES), start, rng.random()))
        out += sorted(row, key=lambda d: d.coat < dark)  # no light ears over the letters
    return out


def drop(dog: Dog, t: float, h: float) -> float | None:
    """How far below its place the dog is at second t, or None while it's out of sight."""
    below = h - dog.y + 4
    leave = LEAVE + 0.2 * dog.phase
    if t < dog.start or t >= leave + 0.38:
        return None
    if t >= leave:
        return below * ((t - leave) / 0.38) ** 2
    k = min(1.0, (t - dog.start) / 0.3)
    back = 1 + 2.2 * (k - 1) ** 3 + 1.2 * (k - 1) ** 2  # jumps a little too high, then lands
    return below * (1 - back)


class _Sheet(QWidget):
    """The dogs of one screen."""

    def __init__(self, area, ratio: float, rng: random.Random, plan: list[tuple[float, float, int]]):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus
                         | Qt.WindowTransparentForInput | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setWindowTitle("Emerus dogs")
        self.setGeometry(area)
        self.t = 0.0
        self.plan = plan
        # Counted in the screen's real pixels, so the art stays sharp when Windows enlarges everything.
        self.ratio = ratio
        self.real_h = area.height() * ratio
        self.dogs = pack(area.width() * ratio, self.real_h, rng)
        self.looks = {}
        for d in self.dogs:
            for is_open in (False, True):
                if (key := (d.coat, d.size, is_open)) not in self.looks:
                    self.looks[key] = self._look(*key)

    @staticmethod
    def _look(coat: int, size: int, is_open: bool) -> QPixmap:
        pic = dogs_art.picture(dogs_art.OPEN if is_open else dogs_art.SHUT, dogs_art.COATS[coat])
        img = QImage(pic.data, dogs_art.WIDE, dogs_art.HIGH, dogs_art.WIDE * 4, QImage.Format_ARGB32_Premultiplied)
        return QPixmap.fromImage(img.scaled(dogs_art.WIDE * size, dogs_art.HIGH * size))  # no smoothing: square pixels

    def paintEvent(self, _e):  # noqa: N802
        p = QPainter(self)
        p.scale(1 / self.ratio, 1 / self.ratio)
        t, h = self.t, self.real_h
        loud = {i % HALVES for i, (start, end, _n) in enumerate(self.plan) if start <= t < end}
        for d in self.dogs:
            dy = drop(d, t, h)
            if dy is None:
                continue
            barking = d.half in loud
            hop = d.size * 2 if barking else 0
            y = d.size * round((d.y + dy - hop) / d.size)  # moves in whole pixels of its own
            p.drawPixmap(QPointF(round(d.x), y), self.looks[d.coat, d.size, barking])
        p.end()


class Dogs:
    def __init__(self):
        self.sheets: list[_Sheet] = []
        self._clock = QElapsedTimer()
        self._timer = QTimer()
        self._timer.timeout.connect(self._step)
        self._end = QTimer()
        self._end.setSingleShot(True)
        self._end.setTimerType(Qt.PreciseTimer)
        self._end.timeout.connect(self.hide)

    def release(self) -> None:
        """Who let the dogs out?"""
        self.hide()
        rng = random.Random()
        barks = load_barks()
        plan = plan_barks(barks)
        self._end.start(int(SECONDS * 1000))
        for screen in QGuiApplication.screens():
            sheet = _Sheet(screen.geometry(), screen.devicePixelRatio(), rng, plan)
            self.sheets.append(sheet)
            sheet.show()
            sheet.raise_()
        self._clock.start()
        self._timer.start(STEP)
        if plan:
            threading.Thread(target=self._play, args=(bark_sound(barks, plan),), name="emerus-dogs", daemon=True).start()

    @staticmethod
    def _play(sound: np.ndarray) -> None:
        try:
            import sounddevice as sd

            sd.play(sound, RATE, latency="low")  # turning the microphone off or closing the popup stops it too
        except Exception as e:  # no speakers: the dogs are quiet
            log.warning("The dogs couldn't bark: %s", e)

    def _step(self) -> None:
        for sheet in self.sheets:
            sheet.t = self._clock.elapsed() / 1000
            sheet.update()

    def hide(self) -> None:
        self._timer.stop()
        self._end.stop()
        for sheet in self.sheets:
            sheet.close()
            sheet.deleteLater()
        self.sheets = []

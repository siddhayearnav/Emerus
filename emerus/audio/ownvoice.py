"""Knows one word by the sound of your own voice.

The speech model writes down words it has seen often. A name it rarely saw comes out as something
else, and as something different each time. So you say the name a few times ("teach Anubhav"), and
after that Emerus compares sounds instead of spellings.

What's kept, on this computer only, is a rough outline of the sound: which tones were strong, every
15 ms. It isn't a recording and can't be played.
"""

from __future__ import annotations

import logging
from pathlib import Path

import numpy as np

log = logging.getLogger("emerus.ownvoice")

SAMPLE_RATE = 16000
HOP, WINDOW, SIZE = 240, 400, 512
SAMPLES = 5  # how often you say it while teaching
SHORTEST, LONGEST = 0.25, 1.6  # seconds a name can take
# How far off a sound may be and still be the name, in times the usual distance between your own
# examples. By the same voice the name lands below 1.3 of that, words that sound much like it above 1.4.
SURE, LIKELY = 1.3, 1.5
STEADY, MIXED = 2.4, 3.1  # that usual distance is taken to be within these
ODD = 2.0  # an example this many times further from the others was a cough, or something else
TOO_MIXED = 4.5  # examples usually this far apart weren't the same word
GAP = 0.25  # seconds; a longer silence than this isn't inside a name


def _filters(bands: int = 26, low: float = 100, high: float = 7000) -> np.ndarray:
    mel = np.linspace(1127 * np.log1p(low / 700), 1127 * np.log1p(high / 700), bands + 2)
    at = 700 * np.expm1(mel / 1127)
    f = np.fft.rfftfreq(SIZE, 1 / SAMPLE_RATE)
    up, down = (f - at[:-2, None]) / (at[1:-1] - at[:-2])[:, None], (at[2:, None] - f) / (at[2:] - at[1:-1])[:, None]
    return np.maximum(0, np.minimum(up, down))


_BANDS = _filters()
_COS = np.cos(np.pi / 26 * (np.arange(26) + 0.5)[None] * np.arange(1, 13)[:, None]) * np.sqrt(2 / 26)
_WIN = np.hanning(WINDOW)


def _power(audio: np.ndarray) -> np.ndarray:
    x = np.asarray(audio)
    x = x.astype(np.float32) / 32768.0 if x.dtype.kind == "i" else x.astype(np.float32)
    n = (len(x) - WINDOW) // HOP + 1
    if n < 8:
        return np.zeros((0, 26))
    x = np.append(x[0], x[1:] - 0.97 * x[:-1])
    frames = x[np.arange(WINDOW)[None] + HOP * np.arange(n)[:, None]] * _WIN
    return np.abs(np.fft.rfft(frames, SIZE)) ** 2 @ _BANDS.T


def _spoken(power: np.ndarray) -> tuple[int, int]:
    """Where the last thing said begins and ends."""
    if not len(power):
        return 0, 0
    loud = 10 * np.log10(power.sum(1) + 1e-10)
    loud = np.median(np.stack([np.roll(loud, 1), loud, np.roll(loud, -1)]), axis=0)  # clicks don't count
    top = loud.max()
    heard = np.flatnonzero(loud > max(top - 30, min(np.percentile(loud, 10) + 8, top - 12)))
    gaps = np.flatnonzero(np.diff(heard) > GAP * SAMPLE_RATE / HOP)
    parts = [p for p in np.split(heard, gaps + 1) if len(p) >= 5] or [heard]
    return int(parts[-1][0]), int(parts[-1][-1]) + 1


def _shape(power: np.ndarray) -> np.ndarray:
    if len(power) < 8:
        return np.zeros((0, 12), np.float32)
    # Anything far below the loudest moment is the room, not you.
    tone = np.log(np.maximum(power, power.max() * 1e-5 + 1e-12)) @ _COS.T
    return (tone - tone.mean(0)).astype(np.float32)


def outline(audio: np.ndarray) -> np.ndarray:
    """The sound's shape over time, without the quiet around it: one row of 12 numbers per 15 ms."""
    power = _power(audio)
    a, b = _spoken(power)
    return _shape(power[a:b])


def apart(a: np.ndarray, b: np.ndarray) -> float:
    """How different two outlines are when one may be said a little faster than the other."""
    if not len(a) or not len(b) or not 0.5 <= len(a) / len(b) <= 2:
        return np.inf
    cost = np.sqrt(np.maximum(0, (a * a).sum(1)[:, None] + (b * b).sum(1)[None] - 2 * a @ b.T))
    n, m = cost.shape
    total = np.full((n + 1, m + 1), np.inf)
    total[0, 0] = 0
    # Along the diagonals, so that numpy can do each one at once.
    for d in range(2, n + m + 1):
        i = np.arange(max(1, d - m), min(n, d - 1) + 1)
        j = d - i
        c = cost[i - 1, j - 1]
        total[i, j] = np.minimum(np.minimum(total[i - 1, j], total[i, j - 1]) + c, total[i - 1, j - 1] + 2 * c)
    return float(total[n, m] / (n + m))


class OwnVoice:
    def __init__(self, path: Path):
        self.path = path
        self.examples: list[np.ndarray] = []
        self.sure = self.likely = 0.0
        try:
            if path.exists():
                with np.load(path, allow_pickle=False) as f:
                    self._use([f[k] for k in sorted(f.files)])
        except Exception as e:  # a broken file must never stop Emerus; you can teach it again
            log.warning("Couldn't read what was taught: %s", e)
            self.examples = []

    @property
    def ready(self) -> bool:
        return bool(self.examples)

    def _use(self, examples: list[np.ndarray]) -> None:
        usual = float(np.clip(np.median(self._off(examples)), STEADY, MIXED))
        self.examples, self.sure, self.likely = examples, usual * SURE, usual * LIKELY

    @staticmethod
    def _off(examples: list[np.ndarray]) -> list[float]:
        return [min((apart(a, b) for b in examples if b is not a), default=np.inf) for a in examples]

    @staticmethod
    def usable(audio: np.ndarray) -> bool:
        return SHORTEST <= len(outline(audio)) * HOP / SAMPLE_RATE <= LONGEST

    def teach(self, recordings: list[np.ndarray]) -> bool:
        """Learn from you saying it a few times. False if they were too different to learn from."""
        shapes = [outline(r) for r in recordings]
        off = self._off(shapes)
        usual = float(np.median(off))
        kept = [a for a, x in zip(shapes, off) if x <= usual * ODD]
        if len(kept) < 3 or usual > TOO_MIXED:
            return False
        self._use(kept)
        part = self.path.with_suffix(".part.npz")
        np.savez(part, **{f"example{i}": a for i, a in enumerate(kept)})
        part.replace(self.path)
        return True

    def distance(self, shape: np.ndarray) -> float:
        return min((apart(shape, e) for e in self.examples), default=np.inf)

    def is_it(self, audio: np.ndarray, sure: bool = False) -> bool:
        """Is this the name and nothing else? `sure` asks for a closer match."""
        if not self.examples:
            return False
        power = _power(audio)
        a, b = _spoken(power)
        if not b or self._said_before(power, a):
            return False
        return self.distance(_shape(power[a:b])) <= (self.sure if sure else self.likely)

    @staticmethod
    def _said_before(power: np.ndarray, start: int) -> bool:
        """Was there speech before the last thing said?"""
        loud = power.sum(1)
        bar = max(loud[start:].max() * 0.02, np.percentile(loud, 10) * 4)  # louder than the room
        return int((loud[:max(start - 14, 0)] > bar).sum()) >= 8

    def ends_with(self, audio: np.ndarray) -> bool:
        """Does it end with the name? For "Hey Emerus, Anubhav" in one breath.
        Not as certain as is_it(), so only for words that mean nothing else."""
        if not self.examples:
            return False
        power = _power(audio)
        _, b = _spoken(power)
        longest = max(map(len, self.examples))
        lengths = {round(len(e) * x) for e in self.examples for x in (0.75, 0.85, 0.95, 1.05, 1.15, 1.3)}
        return any(self.distance(_shape(power[b - n:b])) <= self.likely
                   for n in sorted(lengths) if 8 <= n <= min(b, longest * 1.3))

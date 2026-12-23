"""Lock-in animations, drawn as big pixels straight over the desktop.

Every animation is a function of time only: `frame(ms)` returns a small
see-through picture (one array cell per on-screen "pixel"), and lockin_intro.py
stretches it over the whole screen. Because nothing depends on the previous
frame, a slow moment on the computer drops frames instead of slowing it down.

They are kept light on purpose: a few hundred small pixels and thin lines, no
full-screen fills or flashes, so the desktop stays visible the whole time. All of
them end on "LOCKED IN" and then dissolve back to the desktop.
"""

from __future__ import annotations

import math

import numpy as np

DURATION = 2900  # ms
OUTRO = 2150  # ms, when "LOCKED IN" starts to dissolve
ROWS = 270  # height of the pixel grid; the width follows the screen shape

FONT = {  # 8 x 9 pixel capitals with thick strokes
    "L": ["XX......"] * 7 + ["XXXXXXXX"] * 2,
    "O": [".XXXXXX.", "XXXXXXXX", "XX....XX", "XX....XX", "XX....XX", "XX....XX", "XX....XX", "XXXXXXXX", ".XXXXXX."],
    "C": [".XXXXXXX", "XXXXXXXX", "XX......", "XX......", "XX......", "XX......", "XX......", "XXXXXXXX", ".XXXXXXX"],
    "K": ["XX....XX", "XX...XXX", "XX..XXX.", "XXXXXX..", "XXXXX...", "XXXXXX..", "XX..XXX.", "XX...XXX", "XX....XX"],
    "E": ["XXXXXXXX", "XXXXXXXX", "XX......", "XXXXXX..", "XXXXXX..", "XX......", "XX......", "XXXXXXXX", "XXXXXXXX"],
    "D": ["XXXXXX..", "XXXXXXX.", "XX...XXX", "XX....XX", "XX....XX", "XX....XX", "XX...XXX", "XXXXXXX.", "XXXXXX.."],
    "I": ["XXXXXX", "XXXXXX"] + ["..XX.."] * 5 + ["XXXXXX", "XXXXXX"],
    "N": ["XX....XX", "XXX...XX", "XXXX..XX", "XXXXX.XX", "XX.XXXXX", "XX..XXXX", "XX...XXX", "XX....XX", "XX....XX"],
    " ": ["....."] * 9,
}
_BAYER = (np.array([[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]], np.float32) + 0.5) / 16


def _ramp(t: float, a: float, b: float) -> float:
    """0 before a, 1 after b, smooth in between."""
    k = min(1.0, max(0.0, (t - a) / (b - a)))
    return k * k * (3 - 2 * k)


def _smooth(x):
    x = np.clip(x, 0, 1)
    return x * x * (3 - 2 * x)


def _palette(stops) -> np.ndarray:
    """64 premultiplied BGRA colors from (position, "#rrggbb", alpha) stops."""
    pos = [s[0] for s in stops]
    rgb = [[int(s[1][i:i + 2], 16) for i in (1, 3, 5)] for s in stops]
    x = np.linspace(0, 1, 64)
    a = np.interp(x, pos, [s[2] for s in stops])
    cols = [np.interp(x, pos, [c[i] for c in rgb]) * a for i in (2, 1, 0)]
    return np.stack(cols + [a * 255], 1).astype(np.float32)


def _noise(rng, size: int = 512) -> np.ndarray:
    """Soft cloud texture, 0..1, that repeats without a seam."""
    out = np.zeros((size, size), np.float32)
    x = np.arange(size)
    for px, amp in ((64, 1.0), (32, 0.6), (16, 0.35), (8, 0.2), (4, 0.1)):
        cells = size // px
        g = rng.random((cells, cells)).astype(np.float32)
        f = x * cells / size
        i = f.astype(int)
        k = _smooth(f - i).astype(np.float32)
        j = (i + 1) % cells
        rows = g[i] * (1 - k)[:, None] + g[j] * k[:, None]
        out += amp * (rows[:, i] * (1 - k) + rows[:, j] * k)
    out -= out.min()
    return out / out.max()


def _grow(mask: np.ndarray, steps: int, carry: np.ndarray | None = None):
    """Distance (in pixels) from a mask, up to `steps`. `carry` values spread along with it."""
    dist = np.where(mask, 0, 99).astype(np.float32)
    cur = mask.copy()
    val = np.where(mask, carry, 0).astype(np.float32) if carry is not None else None
    for n in range(1, steps + 1):
        p = np.pad(cur, 1)
        new = (p[:-2, 1:-1] | p[2:, 1:-1] | p[1:-1, :-2] | p[1:-1, 2:])
        if n % 2:  # every other step also grows diagonally, which keeps it round
            new = new | p[:-2, :-2] | p[2:, 2:] | p[:-2, 2:] | p[2:, :-2]
        new = new & ~cur
        if val is not None:
            v = np.pad(val, 1)
            best = np.max([v[:-2, 1:-1], v[2:, 1:-1], v[1:-1, :-2], v[1:-1, 2:],
                           v[:-2, :-2], v[2:, 2:], v[:-2, 2:], v[2:, :-2]], axis=0)
            val = np.where(new, best, val)
        dist[new] = n
        cur |= new
    return dist, val


class Effect:
    """Shared parts: the pixel grid, particles, the words and the way out."""

    name = ""
    letter_top, letter_bottom, edge = "#ffffff", "#bbbbbb", "#ffffff"
    glow = [(0, "#000000", 0.0), (1, "#ffffff", 1.0)]
    impact = 1350  # ms, when the words are complete

    def __init__(self, w: int, h: int):
        self.w, self.h = w, h
        self.rng = np.random.default_rng(11)
        y, x = np.mgrid[0:h, 0:w].astype(np.float32)
        self.x, self.y = x, y
        self.cx, self.cy = w / 2, h / 2
        self.r = np.hypot(x - self.cx, y - self.cy)
        self.noise = _noise(self.rng)
        self.bayer = np.tile(_BAYER, (h // 4 + 1, w // 4 + 1))[:h, :w]
        self.dither = ((self.bayer - 0.5) * 7).reshape(-1).astype(np.float32)
        self.all = np.arange(h * w)
        self.grain = self.rng.random((h, w)).astype(np.float32)
        self.pal = _palette(self.glow)
        self._make_words()
        self.setup()

    def setup(self) -> None: ...

    def draw(self, t: float) -> None:
        raise NotImplementedError

    def frame(self, t: float) -> np.ndarray:
        """Premultiplied BGRA picture for this moment, shape (h, w, 4)."""
        self.buf = np.zeros((self.h, self.w, 4), np.float32)
        if 0 <= t < DURATION:
            self.draw(t)
        return (self.buf + 0.5).astype(np.uint8)

    # ------------------------------------------------------------ layers
    def _blend(self, where: np.ndarray, premul: np.ndarray) -> None:
        """Lay premultiplied colors over the picture. `where` are flat pixel numbers."""
        flat = self.buf.reshape(-1, 4)
        if len(where) == len(flat):
            flat *= 1 - premul[:, 3:] * (1 / 255)
            flat += premul
        else:
            flat[where] = flat.take(where, 0) * (1 - premul[:, 3:] * (1 / 255)) + premul

    def _touched(self, amount: np.ndarray, least: float) -> np.ndarray:
        """Only the pixels that change; everything when that's most of them."""
        hit = np.flatnonzero(amount > least)
        return hit if len(hit) < amount.size * 0.7 else self.all

    def tint(self, color: str, alpha) -> None:
        """Lay one color over everything, with an alpha per pixel (0..1)."""
        a = np.asarray(alpha, np.float32).reshape(-1)
        hit = self._touched(a, 0.002)
        if len(hit):
            c = np.array([int(color[i:i + 2], 16) for i in (5, 3, 1)] + [255], np.float32)
            self._blend(hit, np.clip(a if hit is self.all else a[hit], 0, 1)[:, None] * c)

    def light(self, energy: np.ndarray, pal: np.ndarray | None = None) -> None:
        """Turn an energy map into palette colors, dithered so it stays pixel art."""
        e = np.asarray(energy, np.float32).reshape(-1)
        hit = self._touched(e, 0.012)
        if len(hit):
            every = hit is self.all
            i = (e if every else e[hit]) * 63 + (self.dither if every else self.dither[hit])
            i = np.clip(i, 0, 63).astype(np.intp)
            self._blend(hit, (self.pal if pal is None else pal).take(i, 0))

    def dots(self, x, y, weight, size: int = 1) -> np.ndarray:
        """Energy map of many square particles."""
        weight = np.broadcast_to(np.asarray(weight, np.float32), np.shape(x))
        x, y = np.floor(x).astype(np.int32), np.floor(y).astype(np.int32)
        ok = (weight > 0) & (x > -size) & (x < self.w) & (y > -size) & (y < self.h)
        x, y, weight = x[ok], y[ok], weight[ok]
        # the grid gets a margin of `size` on every side, so blocks can hang over the edge
        wide = self.w + 2 * size
        at = (y + size) * wide + x + size
        flat = np.bincount(at, weight, wide * (self.h + 2 * size)).astype(np.float32)
        m = flat.reshape(-1, wide)
        out = m.copy()
        for dy in range(size):
            for dx in range(size):
                if dx or dy:
                    out[dy:, dx:] += m[:m.shape[0] - dy, :wide - dx]
        return out[size:-size, size:-size]

    def cloud(self, dx: float, dy: float, scale: float = 1.0) -> np.ndarray:
        i = (self.y * scale + dy).astype(np.intp) & 511
        j = (self.x * scale + dx).astype(np.intp) & 511
        return self.noise[i, j]

    # ------------------------------------------------------------ words
    def _make_words(self) -> None:
        rows = [".".join(FONT[ch][j] for ch in "LOCKED IN") for j in range(9)]
        bits = np.array([[c == "X" for c in r] for r in rows])
        u = max(2, round(self.w * 0.34 / bits.shape[1]))
        big = np.repeat(np.repeat(bits, u, 0), u, 1)
        big = big[:self.h, :self.w]
        x0, y0 = (self.w - big.shape[1]) // 2, (self.h - big.shape[0]) // 2
        m = np.zeros((self.h, self.w), bool)
        m[y0:y0 + big.shape[0], x0:x0 + big.shape[1]] = big
        self.word = m
        self.wx0, self.wy0, self.ww, self.wh = x0, y0, big.shape[1], big.shape[0]
        self.wd, _ = _grow(m, 9)
        # a thin dark outline, so the words read on any wallpaper
        self.shade = np.where(self.wd <= 1, 0.85, np.where(self.wd <= 2, 0.3, 0)).astype(np.float32)
        self.word_y, self.word_x = (a.astype(np.float32) for a in np.nonzero(m))
        inside, _ = _grow(~m, 2)
        k = np.clip((self.y - y0) / max(1, big.shape[0] - 1), 0, 1)
        k = np.clip(np.floor(k * 9 + self.bayer) / 9, 0, 1)[..., None]
        top, bot, edge = (np.array([int(c[i:i + 2], 16) for i in (5, 3, 1)], np.float32)
                          for c in (self.letter_top, self.letter_bottom, self.edge))
        self.face = top * (1 - k) + bot * k
        lit = (inside == 1) & ~np.roll(m, 1, 0)  # top edge of each stroke catches the light
        self.face[lit] = edge
        self.face = self.face.astype(np.float32)

    def targets(self, n: int) -> tuple[np.ndarray, np.ndarray]:
        i = np.concatenate([self.rng.permutation(len(self.word_x)) for _ in range(n // len(self.word_x) + 1)])[:n]
        return self.word_x[i], self.word_y[i]

    def words(self, t: float, shown=1.0) -> None:
        """Draw LOCKED IN. `shown` (0..1, or one value per pixel) reveals it."""
        gone = _ramp(t, OUTRO, DURATION - 60)
        self.tint("#050308", self.shade * shown * (1 - _ramp(t, OUTRO, OUTRO + 350)))
        on = self.word & (self.grain < shown) & (self.grain * 0.42 + 0.18 * self.x / self.w >= gone)
        face = self.face[on]
        self.buf[on] = np.column_stack([face, np.full(len(face), 255, np.float32)])
        if gone > 0:  # letters come apart into a few drifting pixels
            wx, wy = self.word_x[::4], self.word_y[::4]
            g = self.grain[wy.astype(int), wx.astype(int)]
            age = np.clip((gone - (g * 0.42 + 0.18 * wx / self.w)) / 0.4, 0, 1)
            x = wx + age * (12 + 30 * g) + 3 * np.sin(age * 5 + g * 20)
            y = wy - age * age * (15 + 45 * ((g * 7) % 1))
            self.light(self.dots(x, y, np.where(age > 0, (1 - age) * 0.9, 0)))


class DarkMagic(Effect):
    """Purple and black specks drift in a slow spiral through a thin spell circle."""

    name = "Dark magic"
    letter_top, letter_bottom, edge = "#f1dcff", "#a45cf0", "#ffffff"
    glow = [(0, "#1a0033", 0.0), (0.15, "#3a0a72", 0.35), (0.45, "#7a24d8", 0.8), (0.75, "#b266ff", 1),
            (1, "#ecd4ff", 1)]

    def setup(self) -> None:
        rng = self.rng
        n = self.n = 900
        self.tx, self.ty = self.targets(n)
        px, py = rng.uniform(0, self.w, n), rng.uniform(0, self.h, n)
        self.r0 = np.hypot(px - self.cx, py - self.cy)
        self.a0 = np.arctan2(py - self.cy, px - self.cx)
        far = math.hypot(self.cx, self.cy)
        self.born = 450 * rng.random(n)
        self.go = 300 + 350 * (self.r0 / far) + 200 * rng.random(n)
        self.arrive = self.impact - 200 * rng.random(n)
        self.dark = rng.random(n) < 0.4
        self.power, self.phase = rng.uniform(0.4, 0.95, n), rng.random(n)
        self._make_circle()

    def _make_circle(self) -> None:
        """Two thin rings and an eight-pointed star, as points: (x, y, where along the line 0..1)."""
        rad = self.h * 0.3
        pts = []
        for r in (rad, rad * 0.9):
            for a in np.arange(0, 2 * math.pi, 0.8 / r):
                pts.append((r * math.cos(a), r * math.sin(a), a / (2 * math.pi)))
        for p in range(8):
            a, b = (2 * math.pi * q / 8 for q in (p, p + 3))
            for k in np.linspace(0, 1, int(rad * 1.7)):
                pts.append((rad * 0.9 * (math.cos(a) * (1 - k) + math.cos(b) * k),
                            rad * 0.9 * (math.sin(a) * (1 - k) + math.sin(b) * k), k))
        self.circle = np.array(pts, np.float32).T

    def _particles(self, t: float):
        k = np.clip((t - self.go) / (self.arrive - self.go), 0, 1)
        e = k * k * (3 - 2 * k)
        ang = self.a0 + 2.8 * k ** 1.6
        rad = self.r0 * (1 - e * 0.8)
        x = self.cx + rad * np.cos(ang)
        y = self.cy + rad * np.sin(ang) * (1 - 0.3 * e)
        m = _smooth((k - 0.45) / 0.55)
        return x + (self.tx - x) * m, y + (self.ty - y) * m, k

    def draw(self, t: float) -> None:
        energy = np.zeros((self.h, self.w), np.float32)
        grow, fade = _ramp(t, 250, 1000), 1 - _ramp(t, self.impact - 150, self.impact + 350)
        if grow > 0 and fade > 0:
            x, y, along = self.circle
            a = t / 1400
            w = np.where(along <= grow, 0.3 + 0.4 * (along > grow - 0.06) * (grow < 1), 0) * fade
            energy += self.dots(self.cx + x * math.cos(a) - y * math.sin(a),
                                self.cy + x * math.sin(a) + y * math.cos(a), w)
        if t < self.impact + 40:
            alive = np.clip((t - self.born) / 160, 0, 1)
            d = self.dark
            for lag, dim in ((36, 0.25), (18, 0.45), (0, 1.0)):
                x, y, k = self._particles(t - lag)
                w = alive * self.power * dim * (1.0 if lag == 0 else (k > 0.02))
                if lag == 0:
                    self.tint("#08010f", np.minimum(self.dots(x[d], y[d], alive[d] * 0.9, 2), 0.9))
                energy += self.dots(x[~d], y[~d], w[~d])
                if lag == 0:
                    big = ~d & (self.phase < 0.25)
                    energy += self.dots(x[big], y[big], w[big] * 0.5, 2)
        self.light(np.minimum(energy, 1))
        shown = _ramp(t, self.impact - 300, self.impact)
        if shown > 0:
            self.words(t, shown)
            n = 90  # a few sparks keep rising from the letters
            life = (t / 1000 + self.phase[:n]) % 1
            out = 1 - _ramp(t, OUTRO - 100, OUTRO + 250)
            self.light(self.dots(self.tx[:n] + 3 * np.sin(life * 6 + self.phase[:n] * 30),
                                 self.ty[:n] - 3 - life * 22, (1 - life) * shown * out * 0.8))


class VoidRift(Effect):
    """Jagged, uneven cracks run to the edges of the screen, leak a little dust and close again."""

    name = "Void rift"
    letter_top, letter_bottom, edge = "#ffffff", "#b98aff", "#ffffff"
    glow = [(0, "#12002b", 0.0), (0.2, "#3a1080", 0.4), (0.5, "#7d32e0", 0.85), (0.8, "#bf80ff", 1), (1, "#f2e2ff", 1)]

    def setup(self) -> None:
        rng = self.rng
        far = math.hypot(self.cx, self.cy)
        pts: list[tuple[float, float, float, float]] = []

        def crack(x, y, a, s, length, forks):
            home, gone, fat = a, 0.0, 1.0
            while gone < length and 0 <= x < self.w and 0 <= y < self.h:
                a = home + rng.normal(0, 0.62)
                steps = int(rng.uniform(7, 34))
                # every stretch heads for its own thickness: hairline, normal or a wide gash
                was, fat = fat, rng.choice([0.1, 0.2, 0.4, 0.9, 0.9, 1.5, 2.9]) * rng.uniform(0.8, 1.2)
                for q in range(steps):
                    x += math.cos(a) / 1.5
                    y += math.sin(a) / 1.5
                    gone += 1 / 1.5
                    if 0 <= x < self.w and 0 <= y < self.h:
                        pts.append((x, y, min(1.0, s + gone / far), was + (fat - was) * min(1.0, 2.5 * q / steps)))
                if forks and rng.random() < 0.15:
                    crack(x, y, a + rng.choice([-1, 1]) * rng.uniform(0.5, 1.0), s + gone / far,
                          rng.uniform(20, 60), 0)

        for i in range(6):
            crack(self.cx, self.cy, 0.35 + 2 * math.pi * (i + rng.uniform(-0.2, 0.2)) / 6, 0.0, far * 1.1, 1)
        x, y, s, fat = np.array(pts, np.float32).T
        xi, yi = x.astype(int), y.astype(int)
        mask = np.zeros((self.h, self.w), bool)
        along = np.zeros((self.h, self.w), np.float32)
        mask[yi, xi] = True
        along[yi, xi] = s
        self.cd, self.cs = _grow(mask, 9, along)
        thick = np.zeros_like(along)
        thick[yi, xi] = fat
        _, self.fat = _grow(mask, 9, thick)
        self.jag = (self.rng.random((self.h // 2 + 1, self.w // 2 + 1)).repeat(2, 0).repeat(2, 1)
                    [:self.h, :self.w].astype(np.float32) - 0.5) * 1.5  # chipped edges
        n = self.n = 600
        i = rng.integers(0, len(xi), n)
        self.px, self.py, self.ps = x[i], y[i], s[i]
        self.tx, self.ty = self.targets(n)
        a, d = rng.uniform(0, 2 * math.pi, n), 3 + 80 * rng.random(n) ** 2
        self.dx, self.dy = np.cos(a) * d, np.sin(a) * d
        self.power, self.phase = rng.uniform(0.4, 0.95, n), rng.random(n)

    def draw(self, t: float) -> None:
        head = 1.1 * min(1.0, t / 520) ** 0.8  # how far the cracks have run
        shut = 1.15 * _ramp(t, 850, self.impact)  # they close from the edges inward
        live = (self.cs < head) & (self.cs < 1.1 - shut) & (self.cd < 10)
        w = 0.5 + 1.6 * _ramp(t, 300, 850) * self.fat * (1.15 - 0.3 * self.cs)
        w = np.where(w > 1.3, w + self.jag, w)
        self.tint("#040107", (live & (self.cd < w)) * 0.95)
        e = np.where(live, np.clip(1 - np.abs(self.cd - w) / 0.9, 0, 1) * 0.72, 0)
        e = e + np.where((self.cd < 1) & (np.abs(self.cs - head) < 0.04) & (head < 1.08), 0.9, 0)
        if t < self.impact + 40:
            start = self.ps * 480 + 120 + 250 * self.phase
            for lag, dim in ((20, 0.35), (0, 1.0)):
                f = 1 - (1 - np.clip((t - lag - start) / 500, 0, 1)) ** 3
                k = np.clip((t - lag - 850 - 150 * self.phase) / (self.impact - 1000), 0, 1) ** 2
                x, y = self.px + self.dx * f, self.py + self.dy * f
                x, y = x + (self.tx - x) * k, y + (self.ty - y) * k
                a = (f > 0) * self.power * dim
                b = self.phase < 0.35
                if lag == 0:
                    self.tint("#08010f", np.minimum(self.dots(x[b], y[b], a[b] * 1.5, 2), 0.9))
                e = e + self.dots(x[~b], y[~b], a[~b])
        self.light(np.minimum(e, 1))
        self.words(t, _ramp(t, self.impact - 250, self.impact))


class PixelStorm(Effect):
    """A light scatter of black, white and ice-blue squares that slide into the words."""

    name = "Pixel storm"
    letter_top, letter_bottom, edge = "#ffffff", "#8fe6ff", "#ffffff"
    glow = [(0, "#00384a", 0.0), (0.3, "#00a6d6", 0.6), (0.7, "#8cecff", 1), (1, "#ffffff", 1)]
    COLORS = ("#05070a", "#ffffff", "#37d5ff")

    def setup(self) -> None:
        rng = self.rng
        n = self.n = 650
        self.tx, self.ty = self.targets(n)
        cols, rows = self.w // 5, self.h // 5
        slots = rng.permutation(cols * rows)[:n]
        self.sx, self.sy = (slots % cols) * 5.0, (slots // cols) * 5.0
        self.born = 30 + 560 * (0.7 * self.sx / self.w + 0.3 * rng.random(n))  # sweeps in from the left
        self.go = 620 + 250 * rng.random(n)
        self.kind = rng.choice(3, n, p=[0.35, 0.3, 0.35])
        self.small = rng.random(n) < 0.5

    def draw(self, t: float) -> None:
        if t < self.impact + 40:
            k = np.clip((t - self.go) / (self.impact - self.go), 0, 1)
            e = np.where(k < 0.5, 4 * k ** 3, 1 - (-2 * k + 2) ** 3 / 2)
            x, y = self.sx + (self.tx - self.sx) * e, self.sy + (self.ty - self.sy) * e
            alive = np.clip((t - self.born) / 110, 0, 1)
            size = np.where(k > 0.8, 1, np.where((k > 0.4) | self.small, 2, 3))
            for c, color in enumerate(self.COLORS):
                for s in (3, 2, 1):
                    m = (self.kind == c) & (size == s) & (alive > 0)
                    if m.any():
                        self.tint(color, np.minimum(self.dots(x[m], y[m], alive[m], s), 1))
        shown = _ramp(t, self.impact - 250, self.impact)
        if shown > 0:
            self.words(t, shown)
            glint = (self.x + self.y * 0.6 - self.wx0 - self.wy0 * 0.6) - (t - self.impact - 100) * 0.4
            self.light(np.where(self.word, np.clip(1 - np.abs(glint) / 5, 0, 1), 0) * (t < OUTRO))


class Hellfire(Effect):
    """Low flames lick along the bottom of the screen while embers rise into the words."""

    name = "Hellfire"
    letter_top, letter_bottom, edge = "#fff3c4", "#ff6a2c", "#ffffff"
    glow = [(0, "#1a0404", 0.0), (0.2, "#6e0b0b", 0.4), (0.45, "#e02a0a", 0.85), (0.7, "#ff8a12", 1),
            (0.9, "#ffdf5a", 1), (1, "#fffbe6", 1)]

    def setup(self) -> None:
        rng = self.rng
        n = self.n = 420  # embers that become the words
        self.tx, self.ty = self.targets(n)
        self.sx, self.phase = rng.uniform(0, self.w, n), rng.random(n)
        self.go = 80 + 600 * rng.random(n)
        self.power = rng.uniform(0.5, 1, n)
        m = 170  # embers that just float up past them
        self.ex, self.ey = rng.uniform(0, self.w, m), rng.uniform(0, self.h, m)
        self.speed, self.ephase = rng.uniform(0.05, 0.13, m), rng.random(m)
        self.up = 1 - self.y / self.h  # 0 at the bottom, 1 at the top

    def draw(self, t: float) -> None:
        tall = 0.17 * _ramp(t, 0, 500) * (1 - _ramp(t, 1100, OUTRO))
        if tall > 0.004:
            sway = 5 * np.sin(self.y / 14 + t / 200)
            i = (self.y * 1.4 + t * 0.2).astype(np.intp) & 511
            n = self.noise[i, (self.x * 2.2 + sway).astype(np.intp) & 511]
            self.light(np.clip((n * 1.5 - 0.25) - self.up / tall * 0.85, 0, 1) * np.clip(1.6 - self.up / tall, 0, 1))
        y = (self.ey - t * self.speed) % self.h
        x = self.ex + 5 * np.sin(t / 260 + self.ephase * 20)
        a = _ramp(t, 200, 700) * (1 - _ramp(t, OUTRO - 100, DURATION - 250))
        energy = self.dots(x, y, a * (0.3 + 0.5 * np.sin(t / 90 + self.ephase * 50) ** 2))
        if t < self.impact + 40:
            for lag, dim in ((30, 0.35), (0, 1.0)):
                k = np.clip((t - lag - self.go) / (self.impact - self.go), 0, 1)
                e = k * k * (3 - 2 * k)
                x = self.sx + (self.tx - self.sx) * e + 9 * np.sin(k * 5 + self.phase * 20) * (1 - k)
                y = self.h + (self.ty - self.h) * (1 - (1 - k) ** 1.6)
                energy += self.dots(x, y, (k > 0) * self.power * dim, 2 if lag == 0 else 1)
        self.light(np.minimum(energy, 1))
        shown = _ramp(t, self.impact - 250, self.impact)
        if shown > 0:
            self.words(t, shown)
            flick = np.clip((6 - self.wd) / 6, 0, 1) * np.clip(self.cloud(0, t * 0.12, 3) - 0.35, 0, 1) * 1.1
            self.light(np.where((self.wd > 1) & (self.wd < 6), flick, 0) * shown * (1 - _ramp(t, OUTRO - 50, OUTRO + 250)))


EFFECTS = {"dark_magic": DarkMagic, "void_rift": VoidRift, "pixel_storm": PixelStorm, "hellfire": Hellfire}
DEFAULT = "void_rift"


def grid_for(width_px: int, height_px: int) -> tuple[int, int, int]:
    """(columns, rows, size of one pixel block) that cover a screen of this many real pixels."""
    block = max(2, round(height_px / ROWS))
    return -(-width_px // block), -(-height_px // block), block


def make(style: str, cols: int, rows: int) -> Effect:
    return EFFECTS.get(style, EFFECTS[DEFAULT])(cols, rows)

"""Where the desktop widgets and the music island go on the screen.

Something dropped near a screen edge docks there. Widgets on the left or right edge
stack downwards, and on the top or bottom edge they line up side by side. When an edge
is full, the rest start a second line further in. Dropped away from every edge, a
widget stays where it was put, moved only as far as it takes not to cover another one.

Everything here but Screens is plain geometry.
"""

from __future__ import annotations

from typing import Callable, Iterable, NamedTuple, Optional

from PySide6.QtCore import QObject, QPoint, QRect, QSize, QTimer
from PySide6.QtGui import QGuiApplication

LEFT, RIGHT, TOP, BOTTOM, FREE = "left", "right", "top", "bottom", ""
EDGES = (LEFT, RIGHT, TOP, BOTTOM)
SIDES = (LEFT, RIGHT)
MARGIN = 16  # between a docked thing and its screen edge
GAP = 12  # between two widgets
SNAP = 64  # dropped this close to an edge, it docks there
MAGNET = 40  # a smaller space than this between two neighbors closes up


class Item(NamedTuple):
    key: str
    size: QSize
    edge: str
    at: Optional[QPoint]  # where it was dropped, or None if it was never moved


# ------------------------------------------------------------------ geometry
def far_x(r: QRect) -> int:
    return r.x() + r.width()  # QRect.right() is one less


def far_y(r: QRect) -> int:
    return r.y() + r.height()


def inside(r: QRect, area: QRect) -> QRect:
    """The rect, moved so it's within the area. The top left corner wins if it can't fit."""
    x = max(area.x(), min(r.x(), far_x(area) - r.width()))
    y = max(area.y(), min(r.y(), far_y(area) - r.height()))
    return QRect(QPoint(x, y), r.size())


def edge_gaps(r: QRect, area: QRect) -> dict[str, int]:
    return {LEFT: r.x() - area.x(), RIGHT: far_x(area) - far_x(r),
            TOP: r.y() - area.y(), BOTTOM: far_y(area) - far_y(r)}


def nearest_edge(r: QRect, area: QRect) -> str:
    """The edge it was dropped at, or FREE."""
    gaps = edge_gaps(r, area)
    edge = min(EDGES, key=gaps.get)
    return edge if gaps[edge] <= SNAP else FREE


def _hit(r: QRect, taken: Iterable[QRect]) -> Optional[QRect]:
    around = r.adjusted(-GAP + 1, -GAP + 1, GAP - 1, GAP - 1)
    return next((t for t in taken if t.intersects(around)), None)


class _Line:
    """One line of widgets along an edge, `depth` in from it."""

    def __init__(self, edge: str, area: QRect, taken: list[QRect], depth: int):
        self.edge, self.area, self.taken, self.depth = edge, area, taken, depth
        self.down = edge in SIDES
        self.start = (area.y() if self.down else area.x()) + MARGIN
        self.end = (far_y(area) if self.down else far_x(area)) - MARGIN

    def length(self, size: QSize) -> int:
        return size.height() if self.down else size.width()

    def rect(self, size: QSize, pos: int) -> QRect:
        d, a = self.depth, self.area
        x = {LEFT: a.x() + d, RIGHT: far_x(a) - d - size.width()}.get(self.edge, pos)
        y = {TOP: a.y() + d, BOTTOM: far_y(a) - d - size.height()}.get(self.edge, pos)
        return QRect(QPoint(x, y), size)

    def span(self, r: QRect) -> tuple[int, int]:
        return (r.y(), far_y(r)) if self.down else (r.x(), far_x(r))

    def after(self, size: QSize, pos: int) -> int:
        """The first free position at or past `pos`."""
        while (t := _hit(self.rect(size, pos), self.taken)) is not None:
            pos = self.span(t)[1] + GAP
        return pos

    def before(self, size: QSize, pos: int) -> int:
        """The last free position at or before `pos`."""
        while (t := _hit(self.rect(size, pos), self.taken)) is not None:
            pos = self.span(t)[0] - GAP - self.length(size)
        return pos

    def where_dropped(self, items: list[Item]) -> Optional[list[int]]:
        """Each one as near as possible to where it was dropped, or None if they don't all fit."""
        spots: list[int] = []
        free = self.start
        for it in items:
            want = self.start if it.at is None else it.at.y() if self.down else it.at.x()
            pos = free if want < free + MAGNET else want
            pos = self.after(it.size, pos)
            spots.append(pos)
            free = pos + self.length(it.size) + GAP
        limit = self.end
        for i in reversed(range(len(items))):
            size = items[i].size
            pos = min(spots[i], limit - self.length(size))
            if pos < spots[i]:
                pos = self.before(size, pos)
            if pos < self.start:
                return None
            spots[i], limit = pos, pos - GAP
        return spots

    def packed(self, items: list[Item]) -> list[int]:
        """As many as fit, close together from the start of the edge."""
        spots: list[int] = []
        pos = self.start
        for it in items:
            pos = self.after(it.size, pos)
            if pos + self.length(it.size) > self.end:
                break
            spots.append(pos)
            pos += self.length(it.size) + GAP
        return spots


def _dock(edge: str, items: list[Item], area: QRect, taken: list[QRect]) -> dict[str, QRect]:
    down = edge in SIDES

    def order(it: Item) -> int:  # by their middles, so dropping one on another's upper half puts it first
        if it.at is None:
            return -1
        return it.at.y() + it.size.height() // 2 if down else it.at.x() + it.size.width() // 2

    left = sorted(items, key=order)
    out: dict[str, QRect] = {}
    depth, room = MARGIN, area.width() if down else area.height()
    while left:
        line = _Line(edge, area, taken + list(out.values()), depth)
        spots = line.where_dropped(left)
        if spots is None:
            spots = line.packed(left)
        placed = {it.key: line.rect(it.size, pos) for it, pos in zip(left, spots)}
        if depth >= room or not all(area.contains(r) for r in placed.values()):
            for it in left:  # the screen is full: better on top of another one than out of sight
                out[it.key] = inside(line.rect(it.size, line.start), area)
            break
        out.update(placed)
        depth += max((it.size.width() if down else it.size.height()) for it in left[:len(spots)] or left) + GAP
        left = left[len(spots):]
    return out


def _clear_spot(r: QRect, area: QRect, taken: list[QRect]) -> QRect:
    """The nearest place to `r` that covers nothing."""
    r = inside(r, area)
    if _hit(r, taken) is None:
        return r
    xs = {r.x()} | {x for t in taken for x in (t.x() - GAP - r.width(), far_x(t) + GAP)}
    ys = {r.y()} | {y for t in taken for y in (t.y() - GAP - r.height(), far_y(t) + GAP)}
    spots = [QRect(QPoint(x, y), r.size()) for x in xs for y in ys]
    spots = [s for s in spots if area.contains(s) and _hit(s, taken) is None]
    return min(spots, key=lambda s: (s.topLeft() - r.topLeft()).manhattanLength(), default=r)


def arrange(items: list[Item], area: QRect, avoid: Iterable[QRect] = ()) -> dict[str, QRect]:
    """A place for every widget on one screen. `avoid` is what they have to stay clear of."""
    taken = list(avoid)
    out: dict[str, QRect] = {}
    for edge in (RIGHT, LEFT, TOP, BOTTOM):
        placed = _dock(edge, [i for i in items if i.edge == edge], area, taken)
        out.update(placed)
        taken += placed.values()
    for it in items:
        if it.edge == FREE:
            out[it.key] = _clear_spot(QRect(it.at or area.topLeft(), it.size), area, taken)
            taken.append(out[it.key])
    return out


# ------------------------------------------------------------------ screens
def screen_for(r: QRect):
    """The screen it's on, or the main one if that screen is gone."""
    return QGuiApplication.screenAt(r.center()) or QGuiApplication.primaryScreen()


class Screens(QObject):
    """Calls back once things settle after a screen is added, removed, turned or resized."""

    def __init__(self, changed: Callable[[], None], parent: QObject | None = None):
        super().__init__(parent)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(400)  # Windows reports one change in several steps
        self._timer.timeout.connect(changed)
        app = QGuiApplication.instance()
        app.screenAdded.connect(self._added)
        app.screenRemoved.connect(self._soon)
        app.primaryScreenChanged.connect(self._soon)
        for s in QGuiApplication.screens():
            s.availableGeometryChanged.connect(self._soon)

    def _added(self, screen) -> None:
        screen.availableGeometryChanged.connect(self._soon)
        self._soon()

    def _soon(self, *_a) -> None:
        self._timer.start()

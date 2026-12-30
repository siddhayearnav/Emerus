"""The shiny surfaces: piano black for the desktop widgets and the music island, and glass for the popup's bars.

The glass is see-through black with a trace of the shark's purple. Light falls on it
from above: a curved shine over the top, a bright upper edge and a faint glow along
the bottom. If you picked an outline color in Settings, the edge uses that instead.
"""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush, QColor, QConicalGradient, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient,
)
from PySide6.QtWidgets import QFrame

from emerus.ui.theme import OUTLINE_DEFAULT, TEXT, outline

SOFT = "#c8c8c8"  # secondary text: lighter than elsewhere, so it reads on the shine too
SHINE = 64.0  # the shine never reaches further down than this, so a tall card isn't washed out
REFLECTION = 190.0  # and the reflection on piano black no further than this


def _fade(x1, y1, x2, y2, *stops) -> QLinearGradient:
    g = QLinearGradient(x1, y1, x2, y2)
    for at, color in stops:
        g.setColorAt(at, color)
    return g


def _white(alpha: int) -> QColor:
    return QColor(255, 255, 255, alpha)


def paint_glass(p: QPainter, rect: QRectF, radius: float, gloss: float = 1.0) -> None:
    """`gloss` makes the light stronger. Small bars need more of it to look as shiny as a big card."""
    p.setRenderHint(QPainter.Antialiasing)
    r = rect.adjusted(0.5, 0.5, -0.5, -0.5)
    radius = min(radius, r.height() / 2, r.width() / 2)
    shape = QPainterPath()
    shape.addRoundedRect(r, radius, radius)
    p.fillPath(shape, _fade(r.left(), r.top(), r.left(), r.bottom(), (0, QColor(30, 27, 40, 222)),
                            (0.45, QColor(9, 8, 14, 228)), (1, QColor(3, 2, 7, 234))))

    p.save()
    p.setClipPath(shape)
    glow = QRadialGradient(r.center().x(), r.bottom() + 6, max(60.0, r.width() * 0.6))
    glow.setColorAt(0, QColor(161, 108, 255, round(34 * gloss)))
    glow.setColorAt(1, QColor(161, 108, 255, 0))
    p.fillRect(r, glow)
    # The shine is the part of the glass above a wide, shallow curve.
    deep = min(SHINE, r.height() * 0.5)
    shine = QPainterPath()
    shine.moveTo(r.topLeft())
    shine.lineTo(r.topRight())
    shine.lineTo(r.right(), r.top() + deep * 0.62)
    shine.quadTo(r.center().x(), r.top() + deep * 1.38, r.left(), r.top() + deep * 0.62)
    shine.closeSubpath()
    p.fillPath(shine, _fade(r.left(), r.top(), r.left(), r.top() + deep, (0, _white(round(56 * gloss))),
                            (0.5, _white(round(24 * gloss))), (1, _white(round(9 * gloss)))))
    p.restore()

    p.setBrush(Qt.NoBrush)
    if outline() == OUTLINE_DEFAULT:
        edge = _fade(r.left(), r.top(), r.left(), r.bottom(), (0, _white(round(120 * gloss))), (0.35, _white(44)), (1, _white(34)))
        p.setPen(QPen(edge, 1))
    else:
        p.setPen(QPen(QColor(outline()), 1))
    p.drawRoundedRect(r, radius, radius)
    # A second, softer line just inside the top edge gives the glass its thickness.
    inner = r.adjusted(1, 1, -1, -1)
    p.setPen(QPen(_fade(0, inner.top(), 0, inner.top() + radius, (0, _white(46)), (1, _white(0))), 1))
    p.drawRoundedRect(inner, max(0.0, radius - 1), max(0.0, radius - 1))


def paint_piano(p: QPainter, rect: QRectF, radius: float) -> None:
    """Piano black: deep, polished black with one sharp reflection sweeping in from the top right."""
    p.setRenderHint(QPainter.Antialiasing)
    r = rect.adjusted(0.5, 0.5, -0.5, -0.5)
    radius = min(radius, r.height() / 2, r.width() / 2)
    left, top, right, bottom = r.left(), r.top(), r.right(), r.bottom()
    shape = QPainterPath()
    shape.addRoundedRect(r, radius, radius)
    p.fillPath(shape, _fade(left, top, left, bottom, (0, QColor(20, 18, 25, 250)), (0.3, QColor(5, 4, 8, 250)),
                            (1, QColor(0, 0, 0, 250))))

    p.save()
    p.setClipPath(shape)
    reach = min(r.height(), REFLECTION)
    start, bend = left + r.width() * 0.46, left + r.width() * 0.8
    light = QPainterPath(QPointF(start, top))
    light.lineTo(right, top)
    light.lineTo(right, top + reach)
    light.quadTo(bend, top + reach * 0.45, start, top)
    p.fillPath(light, _fade(right, top, left + r.width() * 0.6, top + reach * 0.8,
                            (0, _white(92)), (0.55, _white(30)), (1, _white(12))))
    p.fillRect(QRectF(left, top, r.width(), 12), _fade(left, top, left, top + 12, (0, _white(70)), (1, _white(0))))
    p.fillRect(QRectF(left, bottom - 10, r.width(), 10),
               _fade(left, bottom - 10, left, bottom, (0, _white(0)), (1, _white(24))))
    p.restore()

    p.setBrush(Qt.NoBrush)
    if outline() == OUTLINE_DEFAULT:  # brightest where the light comes from
        edge = QConicalGradient(r.center(), 90)
        for at, alpha in ((0, 120), (0.25, 60), (0.5, 26), (0.75, 170), (1, 120)):
            edge.setColorAt(at, _white(alpha))
        p.setPen(QPen(QBrush(edge), 1))
    else:
        p.setPen(QPen(QColor(outline()), 1))
    p.drawPath(shape)


def bar_fill(start: float, end: float) -> QLinearGradient:
    """The played part of a bar: the shark's purple, brighter towards the end."""
    return _fade(start, 0, end, 0, (0, QColor("#a878ff")), (0.5, QColor("#a878ff")), (1, QColor("#e6d8ff")))


class PianoFrame(QFrame):
    """A frame with the piano black finish. The stylesheet has no say in its background."""

    def __init__(self, radius: float):
        super().__init__()
        self.radius = radius

    def paintEvent(self, _e):  # noqa: N802
        paint_piano(QPainter(self), QRectF(self.rect()), self.radius)


def _css_fade(top: int, middle: int, bottom: int) -> str:
    """See-through white, with the hard change halfway down that makes a small button look polished."""
    return ("qlineargradient(x1:0, y1:0, x2:0, y2:1, "
            f"stop:0 rgba(255,255,255,{top}), stop:0.49 rgba(255,255,255,{middle}), "
            f"stop:0.5 rgba(255,255,255,{bottom}), stop:1 rgba(255,255,255,{bottom + 10}))")


def glass_css() -> str:
    """Text, buttons and lines on piano black. Goes after controls_css()."""
    purple = "qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 {}, stop:0.49 {}, stop:0.5 {}, stop:1 {})".format
    return f"""
    QLabel#caption {{ color: {SOFT}; }}
    QLabel#captionstrong {{ font-size: 13px; color: {TEXT}; }}
    QFrame#divider, QFrame#vdivider {{ background: rgba(255,255,255,40); }}
    QPushButton#icon {{ border-radius: 16px; }}
    QPushButton#icon:hover {{ background: {_css_fade(72, 38, 20)}; }}
    QPushButton#icon:pressed {{ background: rgba(255,255,255,20); }}
    QPushButton#iconbox {{ background: {purple("#c9a6ff", "#8b4dff", "#6a26e6", "#8f55ff")};
        border: 1px solid rgba(255,255,255,120); border-radius: 16px; }}
    QPushButton#iconbox:hover {{ background: {purple("#d8bfff", "#9c66ff", "#7a39f0", "#a06dff")}; }}
    QPushButton#iconbox:pressed {{ background: #6a26e6; }}
    """

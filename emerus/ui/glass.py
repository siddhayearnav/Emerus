"""Glossy black glass for the desktop widgets, the music island and the popup's bars.

The body is see-through black with a trace of the shark's purple. Light falls on it
from above: a curved shine over the top, a bright upper edge and a faint glow along
the bottom. If you picked an outline color in Settings, the edge uses that instead.
"""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient
from PySide6.QtWidgets import QFrame

from emerus.ui.theme import OUTLINE_DEFAULT, STRONG_BORDER, outline

SOFT = "#c8c8c8"  # secondary text: lighter than elsewhere, so it reads on the shine too
SHINE = 64.0  # the shine never reaches further down than this, so a tall card isn't washed out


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


class GlassFrame(QFrame):
    """A frame with the glass finish. The stylesheet has no say in its background."""

    def __init__(self, radius: float):
        super().__init__()
        self.radius = radius

    def paintEvent(self, _e):  # noqa: N802
        paint_glass(QPainter(self), QRectF(self.rect()), self.radius)


def _css_fade(top: int, middle: int, bottom: int) -> str:
    """See-through white, with the hard change halfway down that makes a small button look polished."""
    return ("qlineargradient(x1:0, y1:0, x2:0, y2:1, "
            f"stop:0 rgba(255,255,255,{top}), stop:0.49 rgba(255,255,255,{middle}), "
            f"stop:0.5 rgba(255,255,255,{bottom}), stop:1 rgba(255,255,255,{bottom + 10}))")


def glass_css() -> str:
    """Buttons, tiles and lines that sit on the glass. Goes after controls_css()."""
    return f"""
    QLabel#caption, QLabel#captionstrong {{ color: {SOFT}; }}
    QFrame#divider, QFrame#vdivider {{ background: rgba(255,255,255,34); }}
    QFrame#tile {{ background: {_css_fade(78, 38, 16)}; border: 1px solid rgba(255,255,255,56); border-radius: 12px; }}
    QPushButton#icon {{ border-radius: 16px; }}
    QPushButton#icon:hover {{ background: {_css_fade(72, 38, 20)}; }}
    QPushButton#icon:pressed {{ background: rgba(255,255,255,20); }}
    QPushButton#iconbox {{ background: {_css_fade(96, 52, 24)}; border: 1px solid {STRONG_BORDER}; border-radius: 16px; }}
    QPushButton#iconbox:hover {{ background: {_css_fade(130, 78, 44)}; }}
    QPushButton#iconbox:pressed {{ background: rgba(255,255,255,34); }}
    """

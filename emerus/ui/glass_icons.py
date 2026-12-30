"""Solid white button icons and the song's cover, for the widgets and the music island. The rest of Emerus keeps its line icons."""

from __future__ import annotations

from PySide6.QtCore import QByteArray, QRectF, QSize, Qt
from PySide6.QtGui import (
    QBrush, QColor, QIcon, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QTransform,
)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QLabel, QPushButton, QWidget

# 16 x 16 grid. Each part is (path, line width, filled). Round line ends give the solid shapes soft corners.
_PARTS = {
    "play": [("M5.2 3.8L12.2 8L5.2 12.2Z", 1.8, True)],
    "pause": [("M5.3 4.2V11.8M10.7 4.2V11.8", 2.9, False)],
    "next": [("M2.6 4.7L7.2 8L2.6 11.3ZM8.8 4.7L13.4 8L8.8 11.3Z", 1.4, True)],
    "previous": [("M13.4 4.7L8.8 8L13.4 11.3ZM7.2 4.7L2.6 8L7.2 11.3Z", 1.4, True)],
    "stop": [("M4.8 4.8H11.2V11.2H4.8Z", 2.2, True)],
    "hide": [("M4 6.3L8 10L12 6.3", 2.3, False)],
    "close": [("M4.8 4.8L11.2 11.2M11.2 4.8L4.8 11.2", 2.1, False)],
    "plus": [("M8 3.8V12.2M3.8 8H12.2", 2.2, False)],
    "minus": [("M3.8 8H12.2", 2.2, False)],
    "volume": [("M2.4 6.3H4.2L7 4V12L4.2 9.7H2.4Z", 1.4, True),
               ("M9.8 6.2C10.7 7.2 10.7 8.8 9.8 9.8M12 4.2C14 6.3 14 9.7 12 11.8", 1.6, False)],
}
WHITE = ("#ffffff", "#e9e4f5")  # top to bottom


def _svg(name: str) -> QSvgRenderer:
    parts = "".join(f'<path d="{d}" stroke-width="{w}" fill="{"url(#g)" if solid else "none"}"/>' for d, w, solid in _PARTS[name])
    return QSvgRenderer(QByteArray(
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16"><defs>'
        f'<linearGradient id="g" gradientUnits="userSpaceOnUse" x1="0" y1="2.5" x2="0" y2="13.5">'
        f'<stop offset="0" stop-color="{WHITE[0]}"/><stop offset="1" stop-color="{WHITE[1]}"/></linearGradient></defs>'
        f'<g stroke="url(#g)" stroke-linecap="round" stroke-linejoin="round">{parts}</g></svg>'.encode()))


def _blank(size: int, scale: float) -> QPixmap:
    pm = QPixmap(round(size * scale), round(size * scale))
    pm.fill(Qt.transparent)
    return pm


def glass_icon(name: str, size: int) -> QIcon:
    icon = QIcon()
    for scale in (1.0, 1.25, 1.5, 2.0, 3.0):  # the usual Windows display scales
        pm = _blank(size, scale)
        p = QPainter(pm)
        _svg(name).render(p)
        p.end()
        pm.setDevicePixelRatio(scale)
        icon.addPixmap(pm)
    return icon


def set_glass_icon(button: QPushButton, name: str, size: int = 18) -> None:
    """Put an icon on a button, skipping the work if it is already showing."""
    key = (name, size)
    if getattr(button, "_glass_icon", None) != key:
        button._glass_icon = key
        button.setIcon(glass_icon(name, size))
        button.setIconSize(QSize(size, size))


class Cover(QWidget):
    """The song's cover on a rounded tile. Without one the tile is plain black, so the title stays where it is."""

    def __init__(self, side: int):
        super().__init__()
        self.picture = QImage()
        self.setFixedSize(side, side)

    def set_picture(self, image: QImage) -> None:
        """Show this. An empty image leaves the tile plain."""
        if image.isNull():
            self.picture = image
        else:  # as large as any screen needs it, so drawing stays quick
            side = min(image.width(), image.height())
            square = image.copy((image.width() - side) // 2, (image.height() - side) // 2, side, side)
            self.picture = square.scaled(self.size() * 3, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        self.update()

    def paintEvent(self, _e):  # noqa: N802
        side = self.width()
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        shape = QPainterPath()
        shape.addRoundedRect(QRectF(0.5, 0.5, side - 1, side - 1), side * 0.29, side * 0.29)
        if self.picture.isNull():
            body = QLinearGradient(0, 0, 0, side)
            body.setColorAt(0, QColor("#3a3642"))
            body.setColorAt(1, QColor("#0c0b10"))
            p.fillPath(shape, body)
        else:  # as a brush, so the corners are smooth
            brush = QBrush(self.picture)
            brush.setTransform(QTransform.fromScale(side / self.picture.width(), side / self.picture.height()))
            p.fillPath(shape, brush)
        p.save()
        p.setClipPath(shape)
        shine = QPainterPath()
        shine.addEllipse(QRectF(-side * 0.3, -side * 0.75, side * 1.6, side * 1.2))
        light = QLinearGradient(0, 0, 0, side * 0.45)
        light.setColorAt(0, QColor(255, 255, 255, 64))
        light.setColorAt(1, QColor(255, 255, 255, 10))
        p.fillPath(shine, light)
        p.restore()
        p.setPen(QPen(QColor(255, 255, 255, 90), 1))
        p.setBrush(Qt.NoBrush)
        p.drawPath(shape)


SPOTIFY_BORDER = 0.11  # each side of the picture Spotify gives Windows, with its logo in the space below


def cover_image(data: bytes | None, spotify: bool = False) -> QImage:
    """The picture in these bytes, or an empty one if there is none. Without Spotify's border, if it has that."""
    img = QImage.fromData(data) if data else QImage()
    if img.isNull() or not spotify or img.width() != img.height():
        return img
    side = img.width()
    edge = round(side * SPOTIFY_BORDER)
    if edge < 4:
        return img
    corner = img.pixelColor(0, 0).getRgb()
    steps = range(0, side, max(1, side // 50))
    for x in (0, edge // 2, edge - 2, side - edge + 1, side - edge // 2, side - 1):
        if any(max(abs(a - b) for a, b in zip(img.pixelColor(x, y).getRgb(), corner)) > 6 for y in steps):
            return img  # the cover goes all the way to the sides
    # Below the cover, everything but the logo is the border's color as well.
    if any(max(abs(a - b) for a, b in zip(img.pixelColor(x, side - 1).getRgb(), corner)) > 6 for x in steps):
        return img
    inner = side - 2 * edge
    return img.copy(edge, 0, inner, inner)


def plain(name: str, size: int = 18) -> QLabel:
    lbl = QLabel()
    lbl.setPixmap(glass_icon(name, size).pixmap(QSize(size, size), 3.0))
    lbl.setScaledContents(True)
    lbl.setFixedSize(size, size)
    return lbl

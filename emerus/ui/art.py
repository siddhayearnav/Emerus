"""The Emerus logo and mascot: a shark-mouth plane nose, in pixels.

The drawings are in ui/mascot (see the README there). There are two sizes: a
detailed 64 px one, and a simple 16 px one that still reads in the tray. They
are enlarged by whole numbers where that fills the space, so the pixels stay sharp.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPixmap

from emerus.ui.theme import CANVAS, MIC_ON

MASCOT_DIR = Path(__file__).parent / "mascot"
PIXEL_ART = 64  # drawings up to this size are pixel art; larger ones are scaled smoothly


@lru_cache(maxsize=64)
def _load(path: Path) -> Optional[QImage]:
    if not path.is_file():
        return None
    img = QImage(str(path))
    return None if img.isNull() else img


def _find(folder: Path, state: str, frame: int) -> Optional[QImage]:
    names = (f"{state.lower()}-2",) if frame else (state.lower(), "mascot")
    for name in names:
        for ext in (".png", ".svg"):
            img = _load(folder / f"{name}{ext}")
            if img is not None:
                return img
    return None


def has_second_frame(state: str) -> bool:
    return _find(MASCOT_DIR, state, 1) is not None


def mascot(state: str, px: int, frame: int = 0) -> Optional[QImage]:
    """The drawing for a state, sized for `px` screen pixels: the detailed one if it fits, else the small one.

    None if there is no artwork, or no room for it.
    """
    for folder in (MASCOT_DIR, MASCOT_DIR / "small"):
        img = _find(folder, state, frame) or _find(folder, state, 0)
        if img is None:
            continue
        side = max(img.width(), img.height())
        if side > PIXEL_ART:
            return img.scaled(px, px, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        if px >= side:
            times = px // side
            if side * times >= px * 0.75:
                return img.scaled(img.width() * times, img.height() * times)
            # A whole number would leave it small, as at 200% display scale, so fill the space.
            # Enlarging sharply first keeps the pixels looking square.
            big = img.scaled(img.width() * 8, img.height() * 8)
            return big.scaled(px, px, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    return None


def icon_pixmap(px: int, state: str = "Ready", mic_on: bool = False) -> QPixmap:
    """The logo on a black tile, with a pink dot while the microphone is open."""
    pm = QPixmap(px, px)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(CANVAS))
    p.drawRoundedRect(QRectF(0, 0, px, px), px * 0.2, px * 0.2)
    img = mascot(state, px)
    if img is not None:
        p.drawImage((px - img.width()) // 2, (px - img.height()) // 2, img)
    if mic_on:
        d = px * 0.4  # bottom right, clear of the eyes
        edge = max(1.0, px * 0.06)
        p.setBrush(QColor(MIC_ON))
        p.setPen(QPen(QColor(CANVAS), edge))
        p.drawEllipse(QRectF(px - d - edge / 2, px - d - edge / 2, d, d))
    p.end()
    return pm

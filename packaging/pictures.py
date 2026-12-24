"""Draws the pictures in the setup window from Emerus's own logo."""

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "packaging" / "out"


def picture(name: str, w: int, h: int, logo: int, back: str) -> None:
    img = QImage(w, h, QImage.Format_ARGB32)
    img.fill(QColor(back))
    art = QImage(str(ROOT / "emerus/ui/mascot/logo.png")).scaled(logo, logo, Qt.KeepAspectRatio, Qt.FastTransformation)
    p = QPainter(img)
    p.drawImage((w - art.width()) // 2, (h - art.height()) // 2, art)
    p.end()
    if not img.save(str(OUT / name)):
        sys.exit(f"Couldn't write {name}")


app = QGuiApplication([])
OUT.mkdir(parents=True, exist_ok=True)
picture("wizard-large.png", 480, 918, 384, "#000000")
picture("wizard-small.png", 174, 174, 160, "#00000000")

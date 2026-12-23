"""Saves a picture of the screen when you ask for one ("clip that").

It takes one picture per request, of the screen your mouse is on. It's saved in
Pictures > Screenshots, where Windows puts its own, and copied so you can paste
it. It never leaves this computer.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path


def folder() -> Path:
    from PySide6.QtCore import QStandardPaths

    pictures = QStandardPaths.writableLocation(QStandardPaths.PicturesLocation)
    return Path(pictures or Path.home() / "Pictures") / "Screenshots"


def free_name(where: Path, now: datetime) -> Path:
    """A name that isn't taken, so two pictures in one second both stay."""
    base = f"Emerus {now:%Y-%m-%d %H%M%S}"
    path, n = where / f"{base}.png", 2
    while path.exists():
        path, n = where / f"{base} ({n}).png", n + 1
    return path


def take(where: Path, now: datetime) -> Path:
    """Capture, copy and save. Raises OSError with a reason to show. Call it on Qt's main thread."""
    from PySide6.QtGui import QCursor, QGuiApplication

    screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
    picture = screen.grabWindow(0) if screen is not None else None
    if picture is None or picture.isNull():
        raise OSError("Windows didn't give me a picture of the screen")
    QGuiApplication.clipboard().setPixmap(picture)
    where.mkdir(parents=True, exist_ok=True)
    path = free_name(where, now)
    if not picture.save(str(path), "PNG", 80):  # quick to save; PNG never loses quality
        raise OSError(f"I couldn't write to {where}")
    return path

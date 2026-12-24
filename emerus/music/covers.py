"""Cover pictures for the songs in your music folder: from the song's own tags, or a cover file next to it.

Nothing is looked up online and nothing is saved.
"""

from __future__ import annotations

import base64
import logging
import threading
from pathlib import Path
from typing import Callable, Optional

log = logging.getLogger("emerus.covers")

MAX_BYTES = 15_000_000
FILES = ("cover", "folder", "front", "album", "albumart")  # what music programs call it
TYPES = (".jpg", ".jpeg", ".png", ".webp")
FRONT = 3  # the picture type for a front cover in ID3, FLAC and Ogg tags


def _from_tags(path: Path) -> Optional[bytes]:
    from mutagen import File
    from mutagen.flac import Picture

    song = File(path)
    if song is None:
        return None
    pictures = list(getattr(song, "pictures", []))  # FLAC
    tags = song.tags
    if tags is not None:
        if hasattr(tags, "getall"):  # MP3 and WAV
            pictures += tags.getall("APIC")
        elif "covr" in tags:  # M4A
            return bytes(tags["covr"][0]) if tags["covr"] else None
        elif not pictures and "metadata_block_picture" in tags:  # Ogg and Opus
            pictures = [Picture(base64.b64decode(b)) for b in tags["metadata_block_picture"]]
    pictures.sort(key=lambda p: p.type != FRONT)
    return bytes(pictures[0].data) if pictures else None


def _from_folder(path: Path) -> Optional[bytes]:
    for f in sorted(path.parent.iterdir()):
        if f.stem.lower() in FILES and f.suffix.lower() in TYPES and f.is_file() and not f.is_symlink() \
                and f.stat().st_size <= MAX_BYTES:
            return f.read_bytes()
    return None


def read_cover(path: Path) -> Optional[bytes]:
    for look in (_from_tags, _from_folder):
        try:
            found = look(path)
        except Exception as e:  # a damaged file must not stop the music
            log.info("Couldn't read a cover: %s", type(e).__name__)
            continue
        if found and len(found) <= MAX_BYTES:
            return found
    return None


class LocalCovers:
    """The current song's cover. It's read on a thread of its own, so a slow disk can't freeze the island."""

    def __init__(self, read: Callable[[Path], Optional[bytes]] = read_cover):
        self._read = read
        self._path: Optional[Path] = None
        self._cover: Optional[bytes] = None

    def get(self, path: Optional[Path]) -> Optional[bytes]:
        """The cover, or None if there is none or it's still being read."""
        if path != self._path:
            self._path, self._cover = path, None
            if path is not None:
                threading.Thread(target=self._load, args=(path,), name="emerus-cover", daemon=True).start()
        return self._cover

    def _load(self, path: Path) -> None:
        found = self._read(path)
        if path == self._path:  # not if another song has started meanwhile
            self._cover = found

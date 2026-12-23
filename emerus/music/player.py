"""A deliberately narrow music interface.

Emerus can only: play something matching a query, pause, resume, stop, skip,
and change volume. Nothing else.

LocalMusicPlayer plays audio files from ONE folder you choose in Settings.
It reads file names and (if `mutagen` is installed) basic tags such as artist
and title. It never reads files outside that folder and never uses the network.
Online services are not implemented; see PRIVACY.md for how an opt-in
integration would have to work.
"""

from __future__ import annotations

import difflib
import logging
import random
import re
import threading
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

log = logging.getLogger("emerus.music")

AUDIO_EXTS = {".mp3", ".flac", ".wav", ".ogg", ".m4a", ".aac", ".wma", ".opus"}
MAX_TRACKS = 50_000


@dataclass(frozen=True)
class Track:
    path: Path
    title: str
    artist: str
    album: str

    @property
    def label(self) -> str:
        return f"{self.title} by {self.artist}" if self.artist else self.title

    @property
    def haystack(self) -> str:
        return _norm(f"{self.title} {self.artist} {self.album} {self.path.stem} {self.path.parent.name}")


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9 ]+", " ", s.lower()).strip()


class MusicPlayer(ABC):
    """The only music operations the assistant is allowed to call."""

    @abstractmethod
    def available(self) -> tuple[bool, str]: ...

    @abstractmethod
    def find(self, query: str) -> list[Track]: ...

    @abstractmethod
    def play_tracks(self, tracks: list[Track]) -> None: ...

    @abstractmethod
    def pause(self) -> bool: ...

    @abstractmethod
    def resume(self) -> bool: ...

    @abstractmethod
    def stop(self) -> bool: ...

    @abstractmethod
    def next(self) -> Optional[Track]: ...

    @abstractmethod
    def change_volume(self, delta: float) -> float: ...

    @abstractmethod
    def is_playing(self) -> bool: ...

    @abstractmethod
    def has_queue(self) -> bool: ...


class MusicLibrary:
    """Index of audio files in the configured folder."""

    def __init__(self, folder: str | Path | None):
        self.folder = Path(folder).expanduser() if folder else None
        self._tracks: list[Track] = []
        self._lock = threading.Lock()
        self.error: Optional[str] = None

    def scan(self) -> int:
        tracks: list[Track] = []
        self.error = None
        if not self.folder:
            self.error = "No music folder is set. Choose one in Settings."
        elif not self.folder.is_dir():
            self.error = f"Music folder not found: {self.folder}"
        else:
            try:
                from mutagen import File as MutagenFile  # optional
            except Exception:  # pragma: no cover - optional dependency
                MutagenFile = None
            root = self.folder.resolve()
            for p in root.rglob("*"):
                if len(tracks) >= MAX_TRACKS:
                    break
                try:
                    if p.suffix.lower() not in AUDIO_EXTS or not p.is_file():
                        continue
                    # Never follow links out of the chosen folder.
                    if root not in p.resolve().parents:
                        continue
                except OSError:
                    continue
                title, artist, album = p.stem, "", ""
                if MutagenFile is not None:
                    try:
                        tags = MutagenFile(p, easy=True)
                        if tags is not None and tags.tags:
                            title = (tags.tags.get("title") or [title])[0]
                            artist = (tags.tags.get("artist") or [""])[0]
                            album = (tags.tags.get("album") or [""])[0]
                    except Exception:
                        pass
                if not artist and " - " in p.stem:
                    a, _, t = p.stem.partition(" - ")
                    artist, title = a.strip(), t.strip()
                tracks.append(Track(p, title, artist, album))
        with self._lock:
            self._tracks = tracks
        log.info("Music library: %d tracks", len(tracks))
        return len(tracks)

    @property
    def tracks(self) -> list[Track]:
        with self._lock:
            return list(self._tracks)

    def search(self, query: str) -> list[Track]:
        q = _norm(query)
        q = re.sub(r"^(some|the|my|a)\s+", "", q)
        q = re.sub(r"\s+(music|songs?|tracks?)$", "", q).strip()
        tracks = self.tracks
        if not q or q in {"music", "something", "anything", "random"}:
            out = tracks[:]
            random.shuffle(out)
            return out
        q = re.sub(r"\s+by\s+", " ", q)  # "Yellow by Coldplay"
        words = q.split()
        scored = []
        for t in tracks:
            h = t.haystack
            if q in h:
                score = 100 + (50 if _norm(t.title) == q else 0) + (30 if _norm(t.artist) == q else 0)
            else:
                hits = sum(1 for w in words if re.search(rf"\b{re.escape(w)}\b", h))
                if hits < max(1, int(len(words) * 0.75 + 0.5)):
                    continue
                score = hits * 10
            scored.append((score, t))
        scored.sort(key=lambda x: (-x[0], str(x[1].path)))
        if not scored and len(q) >= 5:
            # Nothing contains those words: allow a near miss, because names are often misheard.
            for t in tracks:
                names = [n for n in (_norm(t.title), _norm(t.artist), _norm(f"{t.title} {t.artist}")) if len(n) >= 4]
                best = max((difflib.SequenceMatcher(None, q, n).ratio() for n in names), default=0)
                if best >= 0.75:
                    scored.append((best, t))
            scored.sort(key=lambda x: (-x[0], str(x[1].path)))
            scored = [x for x in scored if x[0] >= scored[0][0] - 0.05]
        return [t for _, t in scored]

    def artists(self, limit: int = 15) -> list[str]:
        """The artists with the most songs, so the speech model knows their names."""
        counts: dict[str, int] = {}
        for t in self.tracks:
            if t.artist:
                counts[t.artist] = counts.get(t.artist, 0) + 1
        return sorted(counts, key=lambda a: (-counts[a], a))[:limit]


class LocalMusicPlayer(MusicPlayer):
    """Plays local files with Qt Multimedia.

    Thread-safety: assistant actions run on a worker thread, while Qt media
    objects must be used on the GUI thread. Commands are therefore sent to the
    GUI thread through a queued Qt signal, and state is read from a cache.
    """

    def __init__(self, library: MusicLibrary, volume: float = 0.6):
        from PySide6.QtCore import QObject, Qt, QUrl, Signal
        from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer

        self.library = library
        self._queue: list[Track] = []
        self._index = -1
        self._playing = False
        self._volume = max(0.0, min(1.0, volume))
        self._QUrl = QUrl
        self._pos_ms = 0
        self._dur_ms = 0

        player_self = self

        class _Bridge(QObject):
            command = Signal(str, object)

            def __init__(self):
                super().__init__()
                self.player = QMediaPlayer()
                self.audio = QAudioOutput()
                self.audio.setVolume(player_self._volume)
                self.player.setAudioOutput(self.audio)
                self.command.connect(self._run, Qt.QueuedConnection)
                self.player.playbackStateChanged.connect(self._state)
                self.player.mediaStatusChanged.connect(self._status)
                self.player.positionChanged.connect(lambda ms: setattr(player_self, "_pos_ms", int(ms)))
                self.player.durationChanged.connect(lambda ms: setattr(player_self, "_dur_ms", int(ms)))

            def _run(self, cmd, arg):
                if cmd == "load":
                    self.player.setSource(player_self._QUrl.fromLocalFile(str(arg)))
                    self.player.play()
                elif cmd == "pause":
                    self.player.pause()
                elif cmd == "play":
                    self.player.play()
                elif cmd == "stop":
                    self.player.stop()
                elif cmd == "restart":
                    self.player.setPosition(0)
                elif cmd == "volume":
                    self.audio.setVolume(float(arg))

            def _state(self, state):
                player_self._playing = state == QMediaPlayer.PlaybackState.PlayingState

            def _status(self, status):
                if status == QMediaPlayer.MediaStatus.EndOfMedia:
                    player_self._advance(auto=True)

        self._bridge = _Bridge()

    def available(self) -> tuple[bool, str]:
        if self.library.error:
            return False, self.library.error
        if not self.library.tracks:
            return False, "Your music folder has no audio files I can play."
        return True, ""

    def find(self, query: str) -> list[Track]:
        return self.library.search(query)

    def play_tracks(self, tracks: list[Track]) -> None:
        self._queue = list(tracks)
        self._index = 0
        self._bridge.command.emit("load", self._queue[0].path)
        self._playing = True

    def _advance(self, auto: bool = False) -> Optional[Track]:
        if not self._queue or self._index + 1 >= len(self._queue):
            if auto:
                self._playing = False
            return None
        self._index += 1
        self._bridge.command.emit("load", self._queue[self._index].path)
        self._playing = True
        return self._queue[self._index]

    def pause(self) -> bool:
        if not self._playing:
            return False
        self._bridge.command.emit("pause", None)
        self._playing = False
        return True

    def resume(self) -> bool:
        if self._playing or not self._queue:
            return False
        self._bridge.command.emit("play", None)
        self._playing = True
        return True

    def stop(self) -> bool:
        if not self._queue:
            return False
        self._bridge.command.emit("stop", None)
        self._playing = False
        self._queue, self._index = [], -1
        return True

    def next(self) -> Optional[Track]:
        return self._advance()

    def previous(self) -> Optional[Track]:
        """Back to the start of the song, or the previous song if near the start."""
        if not self._queue:
            return None
        if self._pos_ms > 3000 or self._index == 0:
            self._bridge.command.emit("restart", None)
            return self._queue[self._index]
        self._index -= 1
        self._bridge.command.emit("load", self._queue[self._index].path)
        self._playing = True
        return self._queue[self._index]

    def restart(self) -> Optional[Track]:
        """This song from the start, however far into it you are."""
        if not self._queue:
            return None
        self._bridge.command.emit("restart", None)
        return self._queue[self._index]

    def current(self) -> Optional[Track]:
        return self._queue[self._index] if self._queue and 0 <= self._index < len(self._queue) else None

    def progress(self) -> tuple[int, int]:
        """(position ms, duration ms) of the current song."""
        return self._pos_ms, self._dur_ms

    @property
    def volume(self) -> float:
        return self._volume

    def change_volume(self, delta: float) -> float:
        self._volume = max(0.0, min(1.0, self._volume + delta))
        self._bridge.command.emit("volume", self._volume)
        return self._volume

    def is_playing(self) -> bool:
        return self._playing

    def has_queue(self) -> bool:
        return bool(self._queue)

    def duck(self, on: bool) -> None:
        """Lower volume while Emerus listens or speaks."""
        self._bridge.command.emit("volume", self._volume * (0.25 if on else 1.0))


class LocalMusicLibraryLoader:
    """Scans the music folder on a background thread so startup stays fast."""

    @staticmethod
    def scan_in_background(library: MusicLibrary) -> threading.Thread:
        t = threading.Thread(target=library.scan, name="emerus-music-scan", daemon=True)
        t.start()
        return t

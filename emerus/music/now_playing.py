"""What the music island shows: your music folder, or the Spotify app.

Spotify tells Windows what it is playing, which is how the media keys and the
Windows volume panel know the song. SpotifyNow reads that (title, artist, album,
position, length) and presses play, pause, next and previous the same way. It
looks only at Spotify, never at other apps' media. There is no network, no
Spotify account and no developer key involved, and nothing is saved.

If Windows has nothing (Spotify's media key setting is off, or the winrt package
isn't installed), it falls back to Spotify's window title. That gives the song
and artist, but no progress.

Asking Windows can take a moment, so it all happens on one background thread.
The island only reads the latest answer.
"""

from __future__ import annotations

import logging
import queue
import re
import threading
import time
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from typing import Callable, Optional

from emerus.music.spotify import CMD_NEXT, CMD_PREVIOUS, SONG_TITLE, Spotify

log = logging.getLogger("emerus.nowplaying")

POLL = 1.0  # seconds between looks
SETTLE = 0.4  # Spotify needs a moment to report a button press
STOP_GRACE = 3.0  # after Stop, "still playing" for this long is just Spotify catching up


@dataclass(frozen=True)
class Song:
    title: str
    artist: str = ""
    album: str = ""
    playing: bool = False
    pos_ms: int = 0
    dur_ms: int = 0


def _ms(delta) -> int:
    return int(delta.total_seconds() * 1000)


class WindowsMedia:
    """Spotify's entry in the Windows media controls. Use it from one thread only."""

    def __init__(self):
        from winrt.runtime import ApartmentType, init_apartment
        from winrt.windows.media.control import (
            GlobalSystemMediaTransportControlsSessionManager as Manager,
            GlobalSystemMediaTransportControlsSessionPlaybackStatus as Status,
        )

        init_apartment(ApartmentType.MULTI_THREADED)
        self._status = Status
        self._manager = Manager.request_async().get()

    def _session(self):
        for s in self._manager.get_sessions():
            if "spotify" in s.source_app_user_model_id.lower():
                return s
        return None

    def read(self) -> Optional[Song]:
        s = self._session()
        props = s.try_get_media_properties_async().get() if s else None
        if props is None or not props.title:
            return None
        playing = s.get_playback_info().playback_status == self._status.PLAYING
        line = s.get_timeline_properties()
        pos, dur = _ms(line.position), _ms(line.end_time - line.start_time)
        if playing:  # the position is from the last time Spotify reported it
            age = _ms(datetime.now(timezone.utc) - line.last_updated_time)
            if 0 < age <= dur:
                pos += age
        return Song(props.title, props.artist, props.album_title, playing, min(pos, dur), dur)

    def do(self, command: str) -> bool:
        s = self._session()
        if s is None:
            return False
        press = {"play": s.try_play_async, "pause": s.try_pause_async,
                 "next": s.try_skip_next_async, "previous": s.try_skip_previous_async}[command]
        return bool(press().get())


class SpotifyNow:
    """The song in the Spotify app, with the same buttons as the local player."""

    def __init__(self, spotify: Spotify, on: Callable[[], bool], media: Callable[[], object] = WindowsMedia,
                 clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep):
        self._spotify = spotify
        self._on = on
        self._make_media = media
        self._clock = clock
        self._sleep = sleep
        self._media = None
        self._no_media = False
        self._todo: queue.SimpleQueue[str | int] = queue.SimpleQueue()  # a button, or volume steps
        self._wake = threading.Event()
        self._quit = False
        self._thread: Optional[threading.Thread] = None
        self._song: Optional[Song] = None
        self._at = 0.0  # when _song was read
        self._shown = False  # a song that was already paused when Emerus started isn't worth showing
        self._stopped_at = float("-inf")

    # ------------------------------------------------------ background thread
    def start(self) -> None:
        if self._spotify.supported and self._thread is None:
            self._thread = threading.Thread(target=self._run, name="emerus-now-playing", daemon=True)
            self._thread.start()

    def close(self) -> None:
        self._quit = True
        self._wake.set()
        if self._thread is not None:
            self._thread.join(1.5)

    def _run(self) -> None:
        while not self._quit:
            try:
                self.poll()
            except Exception as e:
                log.warning("Couldn't check what Spotify is playing: %s", e)
            self._wake.wait(POLL)
            self._wake.clear()

    def poll(self) -> None:
        """Press the buttons that were clicked, then look at what's playing."""
        if not self._on():
            self._song = None
            return
        pressed = False
        while not self._todo.empty():
            command = self._todo.get()
            if isinstance(command, int):
                self._spotify.volume(command > 0, abs(command))
            else:
                self._press(command)
                pressed = True
        if pressed:
            self._sleep(SETTLE)
        song = self._read()
        if not self._todo.empty():
            return  # a button was clicked meanwhile, so this answer is already old
        if song is None:
            self._shown = False
        elif song.playing and self._clock() - self._stopped_at > STOP_GRACE:
            self._shown = True
        self._song, self._at = song, self._clock()

    def _with_media(self, use: Callable[[object], object]):
        """use(media), or None when Windows can't help right now."""
        if self._no_media:
            return None
        try:
            if self._media is None:
                self._media = self._make_media()
            return use(self._media)
        except ImportError as e:
            self._no_media = True
            log.info("Windows media controls aren't available (%s). Using Spotify's window title.", e)
        except Exception as e:
            self._media = None  # connect again next time
            log.info("Windows media controls didn't answer: %s", e)
        return None

    def _read(self) -> Optional[Song]:
        song = self._with_media(lambda m: m.read())
        if song is not None:
            return song
        win = self._spotify.d.spotify_window()
        if not win:
            return None
        if SONG_TITLE.search(win[1]):
            artist, title = re.split(r"\s+[-\u2013]\s+", win[1], maxsplit=1)
            return Song(title, artist, playing=True)
        # Paused: the title is just "Spotify", so keep the song we saw last.
        return replace(self._song, playing=False) if self._song else None

    def _press(self, command: str) -> None:
        if self._with_media(lambda m: m.do(command)):
            pass
        elif command == "play":
            self._spotify.resume()
        elif command == "pause":
            self._spotify.pause()
        elif win := self._spotify.d.spotify_window():
            self._spotify.d.media(win[0], CMD_NEXT if command == "next" else CMD_PREVIOUS)

    # -------------------------------------------------- for the island (any thread)
    def _ask(self, command: str | int) -> None:
        self._todo.put(command)
        self._wake.set()

    def _set_playing(self, on: bool) -> None:
        """Show the change now; the next look confirms or corrects it."""
        if self._song:
            pos = self.progress()[0]
            self._song, self._at = replace(self._song, playing=on, pos_ms=pos), self._clock()

    def has_queue(self) -> bool:
        return self._song is not None and self._shown

    def current(self) -> Optional[Song]:
        return self._song if self.has_queue() else None

    def is_playing(self) -> bool:
        song = self.current()
        return song is not None and song.playing

    def progress(self) -> tuple[int, int]:
        song = self._song
        if song is None:
            return 0, 0
        moved = int((self._clock() - self._at) * 1000) if song.playing else 0
        return min(song.pos_ms + moved, song.dur_ms), song.dur_ms

    def pause(self) -> None:
        self._set_playing(False)
        self._ask("pause")

    def resume(self) -> None:
        self._set_playing(True)
        self._ask("play")

    def stop(self) -> None:
        """Pause, and put the island away until something plays again."""
        self._stopped_at = self._clock()
        self._shown = False
        self.pause()

    def next(self) -> None:
        self._ask("next")

    def previous(self) -> None:
        self._ask("previous")

    def change_volume(self, delta: float) -> None:
        self._ask(round(delta * 50))  # Windows moves 2 percent at a time


class IslandPlayer:
    """Your music folder and Spotify as one player: whatever is playing gets the island."""

    def __init__(self, local, spotify: SpotifyNow):
        self.local = local
        self.spotify = spotify
        self._last = local

    @property
    def active(self):
        both = (self.local, self.spotify)
        for p in both:
            if p.is_playing():
                self._last = p
                return p
        if not self._last.has_queue():
            self._last = next((p for p in both if p.has_queue()), self.local)
        return self._last

    @property
    def volume_label(self) -> str:
        # Spotify's own volume can't be read, so its buttons turn the computer's volume.
        return "PC volume" if self.active is self.spotify else f"Vol {round(self.local.volume * 100)}%"

    def __getattr__(self, name):
        if name in ("has_queue", "current", "is_playing", "progress", "pause", "resume", "stop", "next",
                    "previous", "change_volume"):
            return getattr(self.active, name)
        raise AttributeError(name)

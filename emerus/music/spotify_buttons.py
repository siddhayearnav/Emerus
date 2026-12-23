"""Finds the Play buttons in Spotify's window by name, and presses the right one.

Every play button in Spotify has a name for screen readers, such as "Play The
Weeknd" or "Play Starboy by The Weeknd". Windows lets a program read those names
and press a button through UI Automation, the interface screen readers use. That
way Emerus knows what it is about to start, instead of trusting that the first
search result is the right one.

It reads only the names of buttons, only in Spotify's window, only right after you ask
for music. They're kept until your next song request if the right one wasn't there.
"""

from __future__ import annotations

import concurrent.futures
import difflib
import logging
import re
import sys
from dataclasses import dataclass
from typing import Callable, Optional

from emerus.assistant.artists import is_by, key

log = logging.getLogger("emerus.spotify")

BUTTON, INVOKE = 50000, 10000  # UI Automation's numbers for "a button" and "can be pressed"
CONTROL_TYPE, NAME, ENABLED, RECTANGLE = 30003, 30005, 30010, 30001
DESCENDANTS = 4
PATIENCE = 4.0  # seconds one look or press may take before going on without its answer
FAILURES = 10  # looks in a row that may go wrong before this way counts as not working


@dataclass
class Button:
    name: str
    press: Callable[[], None]
    enabled: bool = True
    top: int = 0  # where it is on the screen


def choose(buttons: list[Button], query: str, artist: str = "") -> Optional[Button]:
    """The button that plays what was asked for, or None if none clearly does."""
    named = [(re.sub(r"^play\s+", "", b.name, flags=re.I).strip(), b) for b in buttons if re.match(r"play\s+\S", b.name, re.I)]
    if artist:
        for what, b in named:  # the artist
            if key(what) == key(artist):
                return b if key(query) == key(artist) else _song(named, query, artist) or b
        return _song(named, query, artist) or next((b for what, b in named if key(artist) in key(what)), None)
    return _song(named, query, "")


def last_song(buttons: list[Button]) -> Optional[Button]:
    """The plain "Play" at the bottom of the window, which goes on with what you had on last.
    None if it isn't there, can't be pressed yet, or says "Pause" because something is starting."""
    plain = [b for b in buttons if b.name.strip().lower() in ("play", "pause")]
    bar = max(plain, key=lambda b: b.top, default=None)
    return bar if bar is not None and bar.enabled and bar.name.strip().lower() == "play" else None


def first_offer(buttons: list[Button]) -> Optional[Button]:
    """The first song, album or playlist Spotify suggests, unless something is starting already."""
    if any(b.name.strip().lower() == "pause" for b in buttons):
        return None
    return next((b for b in buttons if b.enabled and re.match(r"play\s+\S", b.name, re.I)), None)


def _song(named: list[tuple[str, Button]], query: str, artist: str) -> Optional[Button]:
    want = key(query)
    if artist and want == key(artist):
        want = ""  # any song by them
    elif artist:
        want = want.removesuffix(key(artist)) or want
    best, how_close = None, 0.0
    for what, b in named:
        song, _, who = what.rpartition(" by ")
        if artist and not (who and is_by(who, artist)):
            continue
        if not want:
            return b
        # "Yellow" also is "Yellow - Live", and "sad songs" also is "Sad Songs 2026".
        score = max(difflib.SequenceMatcher(None, want, k).ratio() + (0.2 if k.startswith(want) else 0)
                    for k in (key(song or what), key(what), key(song + who)))
        if score > how_close:
            best, how_close = b, score
    return best if how_close >= 0.78 else None


class WindowsButtons:
    """UI Automation on its own thread, because it must not share one with Qt."""

    def __init__(self):
        self._thread = concurrent.futures.ThreadPoolExecutor(1, thread_name_prefix="spotify-buttons")
        self._uia = None
        self._missing = False  # the package isn't installed
        self._failed = 0  # looks in a row that went wrong
        self._late: Optional[concurrent.futures.Future] = None  # the last job, which may still be going
        self.names: list[str] = []  # of all buttons in the last look

    def get_ready(self) -> None:
        """Load what's needed in the background, so your first song doesn't wait for it."""
        self._thread.submit(self._start)  # if it fails, so does the first look, and that one is handled

    def _run(self, job: Callable, busy=None):
        """What `job` returns. `busy` if there's no answer right now, None if this way doesn't work here."""
        if self._missing or self._failed >= FAILURES:
            self._failed = 0  # so that the next song gets a fresh try
            return None
        if self._late is not None and not self._late.done():
            return busy
        self._late = job_done = self._thread.submit(job)
        try:
            got = job_done.result(PATIENCE)
            self._failed = 0
            return got
        except ImportError as e:
            log.warning("Can't read Spotify's buttons: %s", e)
            self._missing = True
            return None
        except concurrent.futures.TimeoutError:  # Spotify answers slowly while it's starting
            log.info("Spotify is taking its time to list its buttons.")
        except Exception as e:  # the window was just replaced or closed, for example
            log.info("Couldn't look at Spotify's buttons: %s", e or type(e).__name__)
            self._failed += 1
        return busy

    def _start(self):
        if self._uia is None:
            sys.coinit_flags = 0  # its own thread needs no window messages
            import comtypes.client
            comtypes.client.GetModule("UIAutomationCore.dll")
            from comtypes.gen import UIAutomationClient as U
            self._u = U
            self._uia = comtypes.client.CreateObject(U.CUIAutomation, interface=U.IUIAutomation)
        return self._uia

    def find(self, hwnd: int) -> Optional[list[Button]]:
        """All buttons named "Play", "Play ..." or "Pause". None means this way doesn't work here."""
        return self._run(lambda: self._find(hwnd), busy=[])

    def _find(self, hwnd: int) -> list[Button]:
        uia = self._start()
        cache = uia.CreateCacheRequest()
        for wanted in (NAME, ENABLED, RECTANGLE):
            cache.AddProperty(wanted)
        found = uia.ElementFromHandle(hwnd).FindAllBuildCache(
            DESCENDANTS, uia.CreatePropertyCondition(CONTROL_TYPE, BUTTON), cache)
        out, names = [], []
        for i in range(found.Length):
            el = found.GetElement(i)
            name = el.CachedName or ""
            names.append(name)
            if re.match(r"play\b|pause$", name, re.I):
                out.append(Button(name, lambda el=el: self._run(lambda: self._press(el)),
                                  bool(el.CachedIsEnabled), el.CachedBoundingRectangle.top))
        self.names = names
        return out

    def _press(self, el) -> None:
        el.GetCurrentPattern(INVOKE).QueryInterface(self._u.IUIAutomationInvokePattern).Invoke()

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

from emerus.assistant.artists import is_by, key, sound

log = logging.getLogger("emerus.spotify")

BUTTON, LIST_ITEM, EDIT, COMBO, INVOKE = 50000, 50007, 50004, 50003, 10000  # UI Automation's numbers for "a button" and "can be pressed"
CONTROL_TYPE, NAME, ENABLED, RECTANGLE, SELECTED = 30003, 30005, 30010, 30001, 30079
CHILDREN, DESCENDANTS = 2, 4
PATIENCE = 4.0  # seconds one look or press may take before going on without its answer
PLAYLIST = re.compile(r"^(?P<name>.+?)\s+(?:Pinned\s+)?Playlist\s+\u2022\s*(?P<by>.*)$", re.S)  # "gym Playlist \u2022 maya", in Your Library
ROW = re.compile(r"^(?P<what>.+?)\s+\((?P<kind>Track|Playlist|Album|Artist)\)$", re.S)  # "gym by maya (Playlist)", in the quick search
SEARCH_BOX = "What do you want"  # how the name of the quick search's box starts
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


@dataclass
class Playlist:
    name: str
    by: str
    open: Callable[[], None]


def closest_playlist(name: str, lists: list[Playlist], at: float = 0.78) -> Optional[Playlist]:
    """The playlist you mean, going by letters and by sound, or None if none is clearly close."""
    want = key(name)
    words = set(re.findall(r"\w+", name.lower()))
    best, how_close = None, 0.0
    for p in lists:
        k = key(p.name)
        if not k or not want:
            continue
        score = max(difflib.SequenceMatcher(None, want, k, autojunk=False).ratio(),
                    difflib.SequenceMatcher(None, sound(want), sound(k), autojunk=False).ratio() - 0.03)
        if k != want and words <= set(re.findall(r"\w+", p.name.lower())):
            score = max(score, 0.85)  # "gym" is also "gym 2026"
        if score > how_close:
            best, how_close = p, score
    return best if how_close >= at else None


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


def choose_row(rows: list[str], query: str, artist: str = "") -> int:
    """Which quick search result is what was asked for, or -1 if none clearly is. The same choice as between play buttons."""
    named = [Button(f"Play {m['what']}", lambda: None, top=i) for i, name in enumerate(rows) if (m := ROW.match(name))]
    for kinds in (("Track", "Artist"), ("Playlist", "Album")):  # "vice city" is a song before it's somebody's playlist
        if hit := choose([b for b in named if ROW.match(rows[b.top])["kind"] in kinds], query, artist):
            return hit.top
    return -1


def choose_playlist_row(rows: list[str], name: str, at: float = 0.78) -> int:
    lists = [Playlist((m["what"].rpartition(" by ")[0] or m["what"]).strip(), m["what"].rpartition(" by ")[2], lambda: None)
             for r in rows if (m := ROW.match(r)) and m["kind"] == "Playlist"]
    hit = closest_playlist(name, lists, at)
    return -1 if hit is None else next(i for i, r in enumerate(rows) if r.startswith(f"{hit.name} by {hit.by} ("))


class WindowsButtons:
    """UI Automation on its own thread, because it must not share one with Qt."""

    def __init__(self):
        self._thread = concurrent.futures.ThreadPoolExecutor(1, thread_name_prefix="spotify-buttons")
        self._uia = None
        self._missing = False  # the package isn't installed
        self._failed = 0  # looks in a row that went wrong
        self._late: Optional[concurrent.futures.Future] = None  # the last job, which may still be going
        self.names: list[str] = []  # of all buttons in the last look
        self.library: list[Playlist] = []  # your playlists that Spotify showed at the side in the last look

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
        out, names, library = [], [], []
        for i in range(found.Length):
            el = found.GetElement(i)
            name = el.CachedName or ""
            names.append(name)
            if re.match(r"play\b|pause$", name, re.I):
                out.append(Button(name, lambda el=el: self._run(lambda: self._press(el)),
                                  bool(el.CachedIsEnabled), el.CachedBoundingRectangle.top))
            elif m := PLAYLIST.match(name):
                library.append(Playlist(m["name"].strip(), m["by"].strip(), lambda el=el: self._run(lambda: self._press(el))))
        self.names, self.library = names, library
        return out

    def _all(self, hwnd: int, kind: int) -> list:
        uia = self._start()
        cache = uia.CreateCacheRequest()
        cache.AddProperty(NAME)
        found = uia.ElementFromHandle(hwnd).FindAllBuildCache(DESCENDANTS, uia.CreatePropertyCondition(CONTROL_TYPE, kind), cache)
        return [found.GetElement(i) for i in range(found.Length)]

    def search_open(self) -> bool:
        """Is the cursor in the quick search? Its box has it, or the first result once there are some."""
        def look():
            name = self._start().GetFocusedElement().CurrentName or ""
            return name.startswith(SEARCH_BOX) or bool(ROW.match(name))
        return bool(self._run(look, busy=False))

    def search_rows(self) -> tuple[list[str], int]:
        """The names of the results in the open quick search, and which one Enter would take (-1 for none)."""
        def look():
            uia = self._start()
            at = uia.GetFocusedElement()
            if not ROW.match(at.CurrentName or ""):
                return [], -1
            cache = uia.CreateCacheRequest()
            for wanted in (NAME, SELECTED):
                cache.AddProperty(wanted)
            found = uia.ControlViewWalker.GetParentElement(at).FindAllBuildCache(
                CHILDREN, uia.CreatePropertyCondition(CONTROL_TYPE, LIST_ITEM), cache)
            rows = [found.GetElement(i) for i in range(found.Length)]
            return ([el.CachedName or "" for el in rows],
                    next((i for i, el in enumerate(rows) if el.GetCachedPropertyValue(SELECTED)), -1))
        return self._run(look, busy=([], -1)) or ([], -1)

    def press_named(self, hwnd: int, name: str) -> bool:
        def job():
            el = next((el for el in self._all(hwnd, BUTTON) if (el.CachedName or "").strip().lower() == name), None)
            if el is not None:
                self._press(el)
            return el is not None
        return bool(self._run(job, busy=False))

    def into_search_box(self, hwnd: int) -> bool:
        """Put the cursor in the open quick search. It can be open without it, and then ignores every key."""
        def job():
            box = next((el for kind in (COMBO, EDIT) for el in self._all(hwnd, kind) if (el.CachedName or "").startswith(SEARCH_BOX)), None)
            if box is not None:
                box.SetFocus()
            return box is not None
        return bool(self._run(job, busy=False))

    def _press(self, el) -> None:
        el.GetCurrentPattern(INVOKE).QueryInterface(self._u.IUIAutomationInvokePattern).Invoke()

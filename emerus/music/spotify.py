"""Plays a song in the Spotify app you already have installed.

Emerus itself still doesn't use the network. It asks Windows to open a
"spotify:search:..." link, which Spotify handles, then presses the play button
whose name matches (see spotify_buttons.py). If it can't find that button, it uses
Spotify's own quick search instead (Ctrl+K, type the song, Shift+Enter). So the
song name you said goes to Spotify, the same as if you had typed it there.

Nothing here waits a fixed time for Spotify. It looks again and again, about seven
times a second, and presses play the moment it can. What took how long is in
last_song_request.json, for the last request only.

Limits, on purpose:
- Keys are sent only while a window that belongs to Spotify.exe is in front.
  That is checked again before every step, so nothing gets typed elsewhere.
- Success is read from Spotify's window title ("Artist - Song"). If the title
  doesn't show a song starting, Emerus says so instead of claiming it played.
  If you asked for an artist and someone else started, it pauses and says so.
- No Spotify account details are read or stored.
"""

from __future__ import annotations

import json
import logging
import os
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import quote

from emerus.assistant.artists import is_by, key
from emerus.music.spotify_buttons import Button, WindowsButtons, choose, first_offer, last_song

log = logging.getLogger("emerus.spotify")

PLAYING, OPENED, MISSING, WRONG = "playing", "opened", "missing", "wrong artist"
SHOWN, BEHIND, HIDDEN = "shown", "behind", "hidden"  # what opening Spotify led to
SONG_TITLE = re.compile(r"\S\s+[-\u2013]\s+\S")

CMD_NEXT, CMD_PREVIOUS, CMD_PLAY_PAUSE = 11, 12, 14  # WM_APPCOMMAND codes

LOOK_EVERY = 0.15  # seconds between looks at Spotify's window
START_TIME = 25.0  # seconds Spotify may take to start and show its buttons
SEARCH_AGAIN = 2.0  # seconds without results before the search is opened once more: a Spotify that is still starting forgets it
GIVE_UP = 5.0  # seconds without the right button, once there are buttons, before quick search is tried
OUT_OF_SIGHT = 1.5  # seconds a running Spotify may stay hidden before it's asked to show itself in another way
REACT = 2.5  # seconds Spotify gets to start the music before play is pressed again


@dataclass
class Result:
    status: str
    title: str = ""  # "Artist - Song" when something is playing


def start_command(command: str, uri: str) -> Optional[tuple[str, str]]:
    """(program, command line) from Windows' own command for "spotify:" links, with this link filled in.
    None if that isn't Spotify.exe, which is how it is with the version from the Microsoft Store."""
    m = re.match(r'"?([^"]+\\spotify\.exe)"?\s+(.*%1.*)$', (command or "").strip(), re.I)
    if not m or not re.fullmatch(r"spotify:[\w:%.~-]*", uri):
        return None
    return m[1], f'"{m[1]}" {m[2].replace("%1", uri)} --force-renderer-accessibility'


def _words(s: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", s.lower())) - {"the", "a", "by", "and", "of"}


class WindowsDesktop:
    """The few Windows calls Spotify control needs."""

    def __init__(self):
        import ctypes
        from ctypes import wintypes as w

        self.c = ctypes
        self.w = w
        self.u = ctypes.WinDLL("user32", use_last_error=True)
        self.k = ctypes.WinDLL("kernel32", use_last_error=True)
        self.enum_proc = ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
        u, k = self.u, self.k
        u.EnumWindows.argtypes = [self.enum_proc, w.LPARAM]
        u.GetWindowTextW.argtypes = [w.HWND, w.LPWSTR, ctypes.c_int]
        u.GetClassNameW.argtypes = [w.HWND, w.LPWSTR, ctypes.c_int]
        u.IsWindowVisible.argtypes = u.IsIconic.argtypes = [w.HWND]
        u.GetWindowThreadProcessId.argtypes = [w.HWND, ctypes.POINTER(w.DWORD)]
        u.GetWindowThreadProcessId.restype = w.DWORD
        u.GetForegroundWindow.restype = w.HWND
        u.SetForegroundWindow.argtypes = u.BringWindowToTop.argtypes = [w.HWND]
        u.ShowWindow.argtypes = [w.HWND, ctypes.c_int]
        u.AttachThreadInput.argtypes = [w.DWORD, w.DWORD, w.BOOL]
        u.PostMessageW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
        k.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
        k.OpenProcess.restype = w.HANDLE
        k.CloseHandle.argtypes = [w.HANDLE]
        k.QueryFullProcessImageNameW.argtypes = [w.HANDLE, w.DWORD, w.LPWSTR, ctypes.POINTER(w.DWORD)]
        k.GetCurrentThreadId.restype = w.DWORD

        ulong_ptr = ctypes.c_size_t

        class KEYBDINPUT(ctypes.Structure):
            _fields_ = [("wVk", w.WORD), ("wScan", w.WORD), ("dwFlags", w.DWORD), ("time", w.DWORD),
                        ("dwExtraInfo", ulong_ptr)]

        class MOUSEINPUT(ctypes.Structure):  # only here so the union has the size Windows expects
            _fields_ = [("dx", w.LONG), ("dy", w.LONG), ("mouseData", w.DWORD), ("dwFlags", w.DWORD),
                        ("time", w.DWORD), ("dwExtraInfo", ulong_ptr)]

        class UNION(ctypes.Union):
            _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT)]

        class INPUT(ctypes.Structure):
            _fields_ = [("type", w.DWORD), ("u", UNION)]

        self.INPUT, self.UNION, self.KEYBDINPUT = INPUT, UNION, KEYBDINPUT
        u.SendInput.argtypes = [w.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
        u.SendInput.restype = w.UINT
        self._buttons = WindowsButtons()
        self._buttons.get_ready()

    def play_buttons(self, hwnd: int) -> Optional[list[Button]]:
        """Spotify's buttons named "Play ...", or None if they can't be read on this computer."""
        return self._buttons.find(hwnd)

    @property
    def button_names(self) -> list[str]:
        """The names of all buttons seen in the last look."""
        return self._buttons.names

    def open_uri(self, uri: str) -> None:
        if self.spotify_window() is None and self._start_with_names(uri):
            return
        os.startfile(uri)  # noqa: S606 - always a "spotify:" link built below

    def _start_with_names(self, uri: str) -> bool:
        """Start Spotify the way Windows would, asking it to have its buttons' names ready from the beginning.
        Otherwise it only works them out, bit by bit, once it notices that someone is reading them."""
        import subprocess
        import winreg

        try:
            command = winreg.QueryValue(winreg.HKEY_CLASSES_ROOT, r"spotify\shell\open\command")
            found = start_command(command, uri)
            if found is None or not os.path.isfile(found[0]):
                return False
            subprocess.Popen(found[1], close_fds=True, creationflags=0x8 | 0x200)  # detached, in its own group  # noqa: S603
            return True
        except OSError as e:
            log.info("Starting Spotify the usual way (%s)", e)
            return False

    def open_app(self) -> None:
        """Start Spotify the way a double-click does, with no link and nothing extra."""
        import winreg

        try:
            found = start_command(winreg.QueryValue(winreg.HKEY_CLASSES_ROOT, r"spotify\shell\open\command"), "spotify:")
        except OSError:
            found = None
        if found is None or not os.path.isfile(found[0]):
            os.startfile("spotify:")  # noqa: S606
            return
        os.startfile(found[0])  # noqa: S606

    def _exe(self, hwnd) -> str:
        pid = self.w.DWORD()
        self.u.GetWindowThreadProcessId(hwnd, self.c.byref(pid))
        h = self.k.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return ""
        try:
            buf, size = self.c.create_unicode_buffer(1024), self.w.DWORD(1024)
            ok = self.k.QueryFullProcessImageNameW(h, 0, buf, self.c.byref(size))
            return buf.value.replace("/", "\\").rsplit("\\", 1)[-1].lower() if ok else ""
        finally:
            self.k.CloseHandle(h)

    def _text(self, fn, hwnd) -> str:
        buf = self.c.create_unicode_buffer(512)
        fn(hwnd, buf, 512)
        return buf.value

    def spotify_window(self) -> Optional[tuple[int, str, bool]]:
        """(handle, title, visible) of Spotify's main window."""
        found = []

        def each(hwnd, _):
            if self._text(self.u.GetClassNameW, hwnd).startswith("Chrome_WidgetWin"):
                title = self._text(self.u.GetWindowTextW, hwnd)
                if title and self._exe(hwnd) == "spotify.exe":
                    found.append((int(hwnd), title, bool(self.u.IsWindowVisible(hwnd))))
            return True

        self.u.EnumWindows(self.enum_proc(each), 0)
        found.sort(key=lambda f: (f[2], bool(SONG_TITLE.search(f[1]))), reverse=True)
        return found[0] if found else None

    def in_front(self) -> bool:
        fg = self.u.GetForegroundWindow()
        return bool(fg) and self._exe(fg) == "spotify.exe"

    def focus(self, hwnd: int) -> None:
        if self.u.IsIconic(hwnd) or not self.u.IsWindowVisible(hwnd):
            self.u.ShowWindow(hwnd, 9)  # SW_RESTORE
        # Windows only lets the program that had the last input bring a window to the front.
        # A mouse event that moves nothing counts as input.
        self.u.SendInput(1, self.c.byref(self.INPUT(0)), self.c.sizeof(self.INPUT))
        fg = self.u.GetForegroundWindow()
        me = self.k.GetCurrentThreadId()
        other = self.u.GetWindowThreadProcessId(fg, None) if fg else 0
        attached = bool(other) and other != me and self.u.AttachThreadInput(me, other, True)
        try:
            self.u.BringWindowToTop(hwnd)
            self.u.SetForegroundWindow(hwnd)
        finally:
            if attached:
                self.u.AttachThreadInput(me, other, False)

    def _send(self, events: list[tuple[int, int, int]]) -> None:
        arr = (self.INPUT * len(events))()
        for i, (vk, scan, flags) in enumerate(events):
            arr[i] = self.INPUT(1, self.UNION(ki=self.KEYBDINPUT(vk, scan, flags, 0, 0)))
        self.u.SendInput(len(events), arr, self.c.sizeof(self.INPUT))

    def keys(self, *vks: int) -> None:
        self._send([(v, 0, 0) for v in vks] + [(v, 0, 2) for v in reversed(vks)])

    def type_text(self, text: str) -> None:
        data = text.encode("utf-16-le")
        units = [int.from_bytes(data[i:i + 2], "little") for i in range(0, len(data), 2)]
        self._send([e for x in units for e in ((0, x, 4), (0, x, 6))])  # KEYEVENTF_UNICODE, down then up

    def media(self, hwnd: int, command: int) -> None:
        self.u.PostMessageW(hwnd, 0x0319, hwnd, command << 16)  # WM_APPCOMMAND, to Spotify only


VK_CTRL, VK_SHIFT, VK_ENTER, VK_ESC, VK_K, VK_A = 0x11, 0x10, 0x0D, 0x1B, 0x4B, 0x41
VK_VOL_DOWN, VK_VOL_UP = 0xAE, 0xAF


class Spotify:
    def __init__(self, desktop=None, sleep: Callable[[float], None] = time.sleep,
                 clock: Callable[[], float] = time.monotonic, note: Optional[Path] = None):
        self._d = desktop
        self._sleep = sleep
        self._clock = clock
        self._note = note
        self._begin()

    @property
    def supported(self) -> bool:
        return self._d is not None or sys.platform == "win32"

    @property
    def d(self):
        if self._d is None:
            self._d = WindowsDesktop()
        return self._d

    # ------------------------------------------------------------- what's on
    def now_playing(self) -> str:
        """"Artist - Song", or "" when Spotify is closed or paused."""
        if not self.supported:
            return ""
        try:
            win = self.d.spotify_window()
        except Exception as e:
            log.warning("Couldn't check Spotify: %s", e)
            return ""
        return win[1] if win and SONG_TITLE.search(win[1]) else ""

    def is_open(self) -> bool:
        return self.supported and self.d.spotify_window() is not None

    def _wait(self, check: Callable[[], object], seconds: float):
        end = self._clock() + seconds
        while True:
            got = check()
            if got or self._clock() >= end:
                return got
            self._sleep(LOOK_EVERY)

    # ------------------------------------------------- what happened, and when
    def _begin(self) -> None:
        self._t0 = self._clock()
        self._how = "no result"
        self._when: dict[str, float] = {}
        self._looks: list[dict] = []

    def _mark(self, what: str) -> None:
        self._when.setdefault(what, round(self._clock() - self._t0, 1))

    def _look(self, hwnd: int) -> Optional[list[Button]]:
        """Spotify's play buttons right now, or None if they can't be read."""
        t = self._clock()
        buttons = self.d.play_buttons(hwnd)
        if buttons:
            self._mark("first buttons")
        look = {"at": round(t - self._t0, 1), "took": round(self._clock() - t, 2),
                "buttons": len(getattr(self.d, "button_names", [])),
                "play": None if buttons is None else [b.name for b in buttons[:12]]}
        if not self._looks or look["play"] != self._looks[-1]["play"]:
            self._looks = self._looks[-3:] + [look]
        return buttons

    def _write_note(self, query: str, artist: str, res: Result, was_open: bool) -> None:
        """What happened with the last request, so a wrong or slow song can be explained. Only the last one is kept."""
        if self._note is None:
            return
        self._mark("done")
        note = {"searched for": query, "artist": artist, "how": self._how, "result": res.status, "started": res.title,
                "spotify was open": was_open, "seconds": self._when, "looks": self._looks}
        if not self._how.startswith(("button", "play key", "it was")):
            note["other buttons"] = list(getattr(self.d, "button_names", []))[:60]  # what was there instead
        try:
            self._note.write_text(json.dumps(note, ensure_ascii=False, indent=1), encoding="utf-8")
        except OSError as e:
            log.warning("Couldn't write %s: %s", self._note.name, e)

    # --------------------------------------------------------------- actions
    def bring_up(self) -> str:
        """Open Spotify and see that its window really comes up in front, whether it was closed, minimized,
        behind other windows, or hidden in the tray."""
        self._begin()
        self._how = "opened with a link"
        was_open = self.d.spotify_window() is not None
        got = self._bring_up()
        self._write_note("(open Spotify)", "", Result(got), was_open)
        return got

    def _bring_up(self) -> str:
        win = self._visible()
        if win is None:
            running = self.d.spotify_window() is not None
            # A running Spotify comes up for a link. A closed one started by a link may stay out of sight, so that
            # one is started like any app. Either can be missed, and then the other way is tried.
            first, second = (self.open, self._start) if running else (self._start, self.open)
            self._how = "opened with a link" if running else "started like an app"
            if not first() and not second():
                return MISSING
            win = self._shows_up(1.5 if running else 8.0)
            if win is None:
                self._how = "opened the second way, because the first did nothing"
                self._mark("asked again")
                second()
                win = self._wait(self._visible, 3.0 if running else START_TIME - 8.0)
            if win is None and (win := self.d.spotify_window()):  # there, but still hidden in the tray
                self.d.focus(win[0])
                win = self._wait(self._visible, 1.0)
            if not win:
                return HIDDEN
        for _ in range(4):  # a window that has only just appeared may not take the front at once
            if self.d.in_front():
                return SHOWN
            self.d.focus(win[0])
            if self._wait(self.d.in_front, 0.4):
                return SHOWN
            win = self._visible() or win
        return BEHIND

    def _shows_up(self, seconds: float) -> Optional[tuple[int, str, bool]]:
        """Wait for Spotify's window, but not for long once it's running out of sight."""
        hidden = None  # since when

        def look():
            nonlocal hidden
            win = self.d.spotify_window()
            if win and not win[2]:
                hidden = self._clock() if hidden is None else hidden
            return win if win and win[2] or hidden is not None and self._clock() - hidden >= OUT_OF_SIGHT else None

        win = self._wait(look, seconds)
        return win if win and win[2] else None

    def _start(self) -> bool:
        try:
            self.d.open_app()
            return True
        except OSError as e:
            log.info("Couldn't start Spotify directly: %s", e)
            return False

    def open(self) -> bool:
        try:
            self.d.open_uri("spotify:")
            return True
        except OSError:
            return False

    def play(self, query: str, artist: str = "", show: bool = False) -> Result:
        """Search for `query` and start it. With `artist`, only a song by them counts. "music" is anything at all.
        `show` brings Spotify's window up if it's hidden in the tray."""
        query = re.sub(r"[\x00-\x1f\x7f]+", " ", query).strip()[:100] or "music"
        self._begin()
        was_open = self.d.spotify_window() is not None
        res = self._play_anything(was_open) if query == "music" else self._find_and_play(query, artist, was_open)
        if show and not self._visible():
            self.open()  # after the music, so you don't wait for it
        self._write_note(query, artist, res, was_open)
        return res

    def _visible(self) -> Optional[tuple[int, str, bool]]:
        win = self.d.spotify_window()
        return win if win and win[2] else None

    def _find_and_play(self, query: str, artist: str, was_open: bool) -> Result:
        before = self.now_playing()
        link = "spotify:search:" + quote(query, safe="")
        try:
            self.d.open_uri(link)
        except OSError:
            return Result(MISSING)

        def right(title: str) -> bool:
            if artist:
                return is_by(title.partition(" - ")[0], artist)
            return _words(query) <= _words(title)

        res = self._press_button(link, query, artist, before, right, was_open)
        if res is None and (win := self._visible()):
            self._mark("quick search")
            res = self._quick_search(win[0], query, artist, before, right)
        if res is None:
            return Result(OPENED)
        if res.status == PLAYING and artist and not right(res.title):
            self.pause()  # better silent than the wrong artist
            return Result(WRONG, res.title)
        return res

    def _press_button(self, link: str, query: str, artist: str, before: str, right: Callable[[str], bool],
                      was_open: bool) -> Optional[Result]:
        """Press the play button whose name matches. None if there isn't one."""
        start = self._clock()
        shown = seen = None  # since when Spotify's window has been there, and since when it has had play buttons
        again = False
        failed = 0  # looks in a row at a page that says it couldn't load
        while True:
            now = self._clock()
            win = self._visible()
            if win:
                self._mark("window")
                shown = now if shown is None else shown
            buttons = self._look(win[0]) if win else []
            if buttons is None:
                self._how = "keyboard, because the buttons can't be read"
                self._sleep(max(0.0, start + (0.5 if was_open else 5.0) - self._clock()))  # it can't take keys sooner
                return None
            named = [b for b in buttons if re.match(r"play\s+\S", b.name, re.I)]
            if named and seen is None:
                seen = now
            button = choose(named, query, artist)
            if button:
                if not (artist and key(button.name) == key(f"play {artist}")):  # that one can't get better
                    self._sleep(LOOK_EVERY)  # the list may still be filling in
                    button = choose(self._look(win[0]) or named, query, artist) or button
                button.press()
                self._mark("pressed")
                self._how = f"button: {button.name}"
                title = self._wait(lambda: (t := self.now_playing()) and (t != before or right(t)) and t, 5)
                if title:
                    self._mark("music")
                return Result(PLAYING, title) if title else None
            self._how = f"keyboard, because none of {len(named)} play buttons matched"
            if seen is not None:
                over = now - seen >= GIVE_UP
            elif shown is not None:
                over = now - shown >= (3 if was_open else 10)
            else:
                over = now - start >= START_TIME
            failed = failed + 1 if any(n.strip().lower() == "reload page" for n in getattr(self.d, "button_names", [])) else 0
            if over or win and failed >= 3:  # no results will come on that page, but quick search still works
                return None
            if not again and seen is not None and now - seen >= SEARCH_AGAIN:
                again = True
                self._mark("searched again")
                try:
                    self.d.open_uri(link)
                except OSError:
                    pass
            self._sleep(LOOK_EVERY)

    def _quick_search(self, hwnd: int, query: str, artist: str, before: str, right: Callable[[str], bool]) -> Result:
        """Spotify's own quick search: Ctrl+K, type, Shift+Enter starts the first result."""
        title = ""
        # Results come from Spotify's servers, and until they arrive it shows songs you
        # played before. So wait for them, and if the wrong thing started, look again.
        for pause in (1.2, 2.5):
            if not self._keys(hwnd, lambda: self.d.keys(VK_CTRL, VK_K)):
                self._how += "; but Spotify wouldn't come to the front, so no keys were sent"
                break
            self._sleep(0.3)
            if not self._keys(hwnd, lambda: self.d.keys(VK_CTRL, VK_A)):
                break
            for ch in query:  # one letter at a time: a burst can arrive before the search box is ready
                if not self._keys(hwnd, lambda ch=ch: self.d.type_text(ch)):
                    return Result(OPENED)
                self._sleep(0.01)
            self._sleep(pause)
            before = self.now_playing() or before  # typing alone may have resumed a paused song
            if not self._keys(hwnd, lambda: self.d.keys(VK_SHIFT, VK_ENTER)):
                break
            got = self._wait(lambda: (t := self.now_playing()) and (t != before or right(t)) and t, REACT)
            title = got or title
            if got and (right(got) or not artist):
                break
        if title:
            self._mark("music")
            return Result(PLAYING, title)
        self._keys(hwnd, lambda: self.d.keys(VK_ESC))  # leave the search results showing
        return Result(OPENED)

    def _play_anything(self, was_open: bool) -> Result:
        """Go on with what you had on last. If there's nothing, start the first thing Spotify offers."""
        if title := self.now_playing():
            self._how = "it was already playing"
            return Result(PLAYING, title)
        if was_open:
            self._how = "play key"
            if res := self._toggle(want_playing=True, seconds=1.5):
                self._mark("music")
                return res
        elif not self.open():
            return Result(MISSING)
        start = self._clock()
        seen = pressed = None  # since when Spotify can be used, and when play was last pressed
        while self._clock() - start < (8 if was_open else START_TIME):
            if title := self.now_playing():
                self._mark("music")
                return Result(PLAYING, title)
            win, now = self.d.spotify_window(), self._clock()
            if win:
                self._mark("window")
            if win and (pressed is None or now - pressed >= REACT):
                buttons = self._look(win[0])
                if buttons is None or buttons:
                    seen = now if seen is None else seen
                waited = now - seen if seen is not None else 0.0
                if buttons is None:
                    if waited >= 1.5:  # a Spotify that is still starting ignores the play key
                        self._how = "play key, because the buttons can't be read"
                        self.d.media(win[0], CMD_PLAY_PAUSE)
                        pressed = now
                elif button := last_song(buttons) or (first_offer(buttons) if waited >= 4 else None):
                    self._how = f"button: {button.name}"
                    button.press()
                    pressed = now
                if pressed == now:
                    self._mark("pressed")
            self._sleep(LOOK_EVERY)
        return Result(OPENED)

    def _keys(self, hwnd: int, press: Callable[[], None]) -> bool:
        """Press keys only if Spotify is in front."""
        if not self.d.in_front():
            self.d.focus(hwnd)
            self._sleep(0.3)
        if not self.d.in_front():
            log.info("Spotify isn't in front, so no keys were sent.")
            return False
        press()
        return True

    def _toggle(self, want_playing: bool, seconds: float = 3) -> Optional[Result]:
        win = self.d.spotify_window()
        if not win or bool(SONG_TITLE.search(win[1])) == want_playing:
            return None
        self.d.media(win[0], CMD_PLAY_PAUSE)
        if self._wait(lambda: bool(self.now_playing()) == want_playing, seconds):
            return Result(PLAYING if want_playing else OPENED, self.now_playing())
        return None

    def pause(self) -> bool:
        return bool(self.now_playing()) and self._toggle(want_playing=False) is not None

    def resume(self) -> bool:
        return self.supported and self.d.spotify_window() is not None and self._toggle(want_playing=True) is not None

    def next(self) -> str:
        """The new song's title, or "" if nothing was playing or it didn't change."""
        before = self.now_playing()
        if not before:
            return ""
        self.d.media(self.d.spotify_window()[0], CMD_NEXT)
        return self._wait(lambda: self.now_playing() if self.now_playing() not in ("", before) else "", 4) or ""

    def previous(self) -> None:
        """Back to the song before. (Later than about 3 seconds into a song, Spotify starts that one over instead.)"""
        if win := self.d.spotify_window():
            self.d.media(win[0], CMD_PREVIOUS)

    def back(self, again: bool = False) -> str:
        """The song before, or this one from the start. Spotify decides by how far into the song it is, so look what happened."""
        before = self.now_playing()
        changed = lambda: self.now_playing() if self.now_playing() not in ("", before) else ""  # noqa: E731
        self.previous()
        got = self._wait(changed, 1.2)
        if again:
            if got:
                self.next()
            return before
        if not got:  # it only went back to the start
            self.previous()
            got = self._wait(changed, 3)
        return got

    def set_volume(self, percent: int) -> None:
        """The Windows volume. All the way down first, because its keys only go in steps of 2 percent."""
        for _ in range(50):
            self.d.keys(VK_VOL_DOWN)
        self.volume(True, round(percent / 2))

    def volume(self, up: bool, steps: int = 5) -> None:
        for _ in range(steps):  # each step is 2 percent on the Windows volume
            self.d.keys(VK_VOL_UP if up else VK_VOL_DOWN)

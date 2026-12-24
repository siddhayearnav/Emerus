"""The Windows calls behind app control.

Names and positions of buttons and boxes come from UI Automation, the interface screen
readers use. No picture of the screen is taken and nothing is kept after the request.
"""

from __future__ import annotations

import logging
import os
import time
from typing import Optional

from emerus.assistant.closeapp import DESKTOP_CLASSES, WindowsApps
from emerus.control import screen as s
from emerus.control.screen import Element, Window
from emerus.music.spotify import WindowsDesktop
from emerus.music.spotify_buttons import WindowsButtons

log = logging.getLogger("emerus.control")

# UI Automation's numbers
KINDS = {50000: s.BUTTON, 50031: s.BUTTON, 50005: s.LINK, 50004: s.BOX, 50002: s.CHECK, 50013: s.RADIO, 50019: s.TAB, 50007: s.ITEM,
         50024: s.ITEM, 50029: s.ITEM, 50011: s.MENU, 50003: s.COMBO}
DOCUMENT, TEXT = 50030, 50020
RECT, TYPE, NAME, ENABLED, IDENT, HELP, PASSWORD, OFFSCREEN = 30001, 30003, 30005, 30010, 30011, 30013, 30019, 30022
VALUE, READ_ONLY = 30045, 30046
INVOKE, VALUE_P, EXPAND, SCROLL_ITEM, SELECT, TEXT_P, TOGGLE = 10000, 10002, 10005, 10017, 10010, 10014, 10015
SUBTREE, DESCENDANTS = 7, 4
MOST = 1500  # elements looked at in one window

VK = {"enter": 0x0D, "escape": 0x1B, "tab": 0x09, "space": 0x20, "backspace": 0x08, "delete": 0x2E, "up": 0x26, "down": 0x28, "left": 0x25,
      "right": 0x27, "page up": 0x21, "page down": 0x22, "ctrl": 0x11, "shift": 0x10, "alt": 0x12, "home": 0x24, "end": 0x23}
COMBOS = {"select all": ("ctrl", "A"), "copy": ("ctrl", "C"), "paste": ("ctrl", "V"), "cut": ("ctrl", "X"), "undo": ("ctrl", "Z"),
          "redo": ("ctrl", "Y"), "save": ("ctrl", "S"), "new tab": ("ctrl", "T"), "close tab": ("ctrl", "W"),
          "reopen tab": ("ctrl", "shift", "T"), "next tab": ("ctrl", "tab"), "previous tab": ("ctrl", "shift", "tab"), "refresh": ("ctrl", "R"),
          "back": ("alt", "left"), "forward": ("alt", "right"), "zoom in": ("ctrl", 0xBB), "zoom out": ("ctrl", 0xBD),
          "top": ("ctrl", "home"), "bottom": ("ctrl", "end")}
EXTENDED = {0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2E}  # keys that need the "extended" mark


class Windows(WindowsDesktop):
    def __init__(self):
        super().__init__()
        self._uia = self._buttons  # its thread and its time limits
        self._apps = WindowsApps()
        c, w, u = self.c, self.w, self.u
        u.GetWindow.argtypes = [w.HWND, w.UINT]
        u.GetWindow.restype = w.HWND
        u.GetWindowRect.argtypes = [w.HWND, c.POINTER(w.RECT)]
        u.GetCursorPos.argtypes = [c.POINTER(w.POINT)]
        u.SetCursorPos.argtypes = [c.c_int, c.c_int]
        u.WindowFromPoint.argtypes = [w.POINT]
        u.WindowFromPoint.restype = w.HWND
        u.GetAncestor.argtypes = [w.HWND, w.UINT]
        u.GetAncestor.restype = w.HWND
        u.GetWindowLongW.argtypes = [w.HWND, c.c_int]
        self.dwm = c.WinDLL("dwmapi")
        self.dwm.DwmGetWindowAttribute.argtypes = [w.HWND, w.DWORD, c.c_void_p, w.DWORD]

    # ------------------------------------------------------------ windows
    def _main(self, hwnd, cls: str):
        """The browser window itself, when its own suggestions or a bubble are in front of it."""
        while cls.startswith("Chrome_WidgetWin") and (owner := self.u.GetWindow(hwnd, 4)) and self.u.IsWindowVisible(owner):
            hwnd = owner
        return hwnd

    def _pid(self, hwnd) -> int:
        pid = self.w.DWORD()
        self.u.GetWindowThreadProcessId(hwnd, self.c.byref(pid))
        return pid.value

    def _cloaked(self, hwnd) -> bool:
        v = self.w.DWORD()
        return self.dwm.DwmGetWindowAttribute(hwnd, 14, self.c.byref(v), 4) == 0 and v.value != 0

    def front(self) -> Optional[Window]:
        """The app you're using: the window in front, looking past Emerus's own windows and the taskbar."""
        hwnd = self.u.GetForegroundWindow() or self.u.GetWindow(self.u.GetDesktopWindow(), 5)
        while hwnd:
            cls = self._text(self.u.GetClassNameW, hwnd)
            if cls in ("Progman", "WorkerW"):
                return None
            hwnd = self._main(hwnd, cls)
            title = self._text(self.u.GetWindowTextW, hwnd)
            passing = self.u.GetWindowLongW(hwnd, -20) & 0x08000000  # a menu or tooltip that never takes the keyboard
            if not passing and self.u.IsWindowVisible(hwnd) and not self.u.IsIconic(hwnd) and self._pid(hwnd) != os.getpid() and title \
                    and cls not in DESKTOP_CLASSES - {"Windows.UI.Core.CoreWindow"} and not self._cloaked(hwnd):
                return self._window(int(hwnd), title, cls)
            hwnd = self.u.GetWindow(hwnd, 2)  # the next one behind it
        return None

    def _window(self, hwnd: int, title: str, cls: str) -> Window:
        path = self._apps._path(self._pid(hwnd))
        exe = path.rsplit("\\", 1)[-1].rsplit(".", 1)[0].lower()
        if exe == "applicationframehost":  # a Store app: its title is its name
            return Window(hwnd, f"store:{title.rsplit(' - ', 1)[-1].lower()}", title.rsplit(" - ", 1)[-1], title, cls)
        app = "File Explorer" if exe == "explorer" else self._apps._description(path) or exe.capitalize()
        return Window(hwnd, exe, app, title, cls)

    def open_windows(self):
        return self._apps.windows()

    def is_front(self, hwnd: int) -> bool:
        fg = self.u.GetForegroundWindow()
        return bool(fg) and (int(fg) == hwnd or int(self.u.GetAncestor(fg, 3) or 0) == hwnd)

    def bring(self, hwnd: int) -> bool:
        if not self.is_front(hwnd):
            self.focus(hwnd)
            end = time.monotonic() + 0.6
            while not self.is_front(hwnd) and time.monotonic() < end:
                time.sleep(0.03)
        return self.is_front(hwnd)

    def _with_popups(self, hwnd: int) -> list[int]:
        """The window, after any open menus and lists of the same program in front of it."""
        out, pid, h = [], self._pid(hwnd), self.u.GetWindow(hwnd, 0)  # the front-most window
        while h and int(h) != hwnd:
            if self.u.IsWindowVisible(h) and self._pid(h) == pid and not self._cloaked(h) and \
                    (self.u.GetWindow(h, 4) or not self._text(self.u.GetWindowTextW, h)):
                out.append(int(h))
            h = self.u.GetWindow(h, 2)
        return out[:4] + [hwnd]

    # ------------------------------------------------------------ looking
    def _or(self, uia, prop: int, values) -> object:
        cond = None
        for v in values:
            one = uia.CreatePropertyCondition(prop, v)
            cond = one if cond is None else uia.CreateOrCondition(cond, one)
        return cond

    def _cache(self, uia):
        cache = uia.CreateCacheRequest()
        for p in (RECT, TYPE, NAME, ENABLED, IDENT, HELP, PASSWORD, VALUE, READ_ONLY):
            cache.AddProperty(p)
        return cache

    def _element(self, el) -> Element:
        r, kind = el.CachedBoundingRectangle, el.CachedControlType
        secret = bool(el.CachedIsPassword)
        box = kind in (50004, 50003, DOCUMENT)
        return Element(el.CachedName or "", KINDS.get(kind, s.BOX if kind == DOCUMENT else ""), (r.left, r.top, r.right, r.bottom),
                       str(el.GetCachedPropertyValue(VALUE) or "") if box and not secret else "", secret,
                       bool(el.GetCachedPropertyValue(READ_ONLY)) if box else False, el.CachedAutomationId or "", el.CachedHelpText or "",
                       bool(el.CachedIsEnabled), el)

    def elements(self, hwnd: int, page: bool = False) -> Optional[list[Element]]:
        """What can be pressed or typed in, on screen now. `page`: only the web page or document, also below the fold.
        None: this program can't be read. []: nothing yet."""
        return self._uia._run(lambda: self._elements(hwnd, page), busy=[])

    def _elements(self, hwnd: int, page: bool) -> list[Element]:
        uia = self._uia._start()
        want = self._or(uia, TYPE, KINDS)
        visible = uia.CreatePropertyCondition(OFFSCREEN, False)
        cache, out = self._cache(uia), []
        for h in [hwnd] if page else self._with_popups(hwnd):
            root = uia.ElementFromHandle(h)
            if page:
                doc = root.FindFirst(SUBTREE, uia.CreateAndCondition(uia.CreatePropertyCondition(TYPE, DOCUMENT), visible))
                root = doc or root
            found = root.FindAllBuildCache(DESCENDANTS, want if page else uia.CreateAndCondition(want, visible), cache)
            out += [self._element(found.GetElement(i)) for i in range(min(found.Length, MOST))]
        return [e for e in out if e.rect[2] > e.rect[0] and e.rect[3] > e.rect[1]]

    def focused(self, hwnd: int) -> Optional[Element]:
        """Where typing would go, or None if that isn't in this window."""
        def job():
            uia = self._uia._start()
            cache = self._cache(uia)
            cache.AddProperty(30002)  # which program
            el = uia.GetFocusedElementBuildCache(cache)
            return self._element(el) if el and (el.CachedProcessId == self._pid(hwnd) or self.is_front(hwnd)) else None

        return self._uia._run(job)

    def text(self, hwnd: int, selected: bool = False) -> str:
        """The words on the page (or the ones you selected). Password boxes are never part of it."""
        def job() -> str:
            uia = self._uia._start()
            root = uia.ElementFromHandle(hwnd)
            if selected:
                el = uia.GetFocusedElement()
                for e in (el, root.FindFirst(SUBTREE, uia.CreatePropertyCondition(TYPE, DOCUMENT))):
                    pattern = e and not e.CurrentIsPassword and e.GetCurrentPattern(TEXT_P)
                    if pattern:
                        ranges = pattern.QueryInterface(self._uia._u.IUIAutomationTextPattern).GetSelection()
                        got = " ".join(ranges.GetElement(i).GetText(4000) for i in range(ranges.Length)).strip() if ranges else ""
                        if got:
                            return got
                return ""
            visible = uia.CreatePropertyCondition(OFFSCREEN, False)
            root = root.FindFirst(SUBTREE, uia.CreateAndCondition(uia.CreatePropertyCondition(TYPE, DOCUMENT), visible)) or root
            pattern = root.GetCurrentPattern(TEXT_P) if root.CurrentControlType == DOCUMENT else None
            if pattern:
                ranges = pattern.QueryInterface(self._uia._u.IUIAutomationTextPattern).GetVisibleRanges()
                got = " ".join(ranges.GetElement(i).GetText(6000) for i in range(ranges.Length)).strip() if ranges else ""
                if got:
                    return got[:6000]
            cache = uia.CreateCacheRequest()
            cache.AddProperty(NAME)
            found = root.FindAllBuildCache(DESCENDANTS, uia.CreateAndCondition(uia.CreatePropertyCondition(TYPE, TEXT), visible), cache)
            return " ".join(n for i in range(min(found.Length, 400)) if (n := (found.GetElement(i).CachedName or "").strip()))[:6000]

        return self._uia._run(job) or ""

    # ------------------------------------------------------------- acting
    def still_there(self, e: Element) -> bool:
        def job():
            return (e.ref.CurrentName or "") == e.name and bool(e.ref.CurrentIsEnabled)
        return bool(self._uia._run(job))

    def where(self, e: Element) -> tuple[int, int, int, int]:
        """Where it is right now: a page may have scrolled since it was found."""
        def job():
            r = e.ref.CurrentBoundingRectangle
            return r.left, r.top, r.right, r.bottom
        return self._uia._run(job) or e.rect

    def in_view(self, hwnd: int, e: Element, scrolled: bool = True) -> bool:
        """Could you see this box? Not if it's a speck, or beside the window. `scrolled`: it should be on screen by now,
        so above or below the window counts as hidden too. A see-through box can't be told from a real one."""
        r, (x1, y1, x2, y2) = self.w.RECT(), self.where(e)
        self.u.GetWindowRect(hwnd, self.c.byref(r))
        return x2 - x1 >= 8 and y2 - y1 >= 8 and x1 < r.right and x2 > r.left and (not scrolled or y1 < r.bottom and y2 > r.top)

    def press(self, hwnd: int, e: Element) -> bool:
        """Press it the way a screen reader would, or with the mouse if it doesn't offer that."""
        U = self._uia

        def pattern(number: int, kind: str):
            p = e.ref.GetCurrentPattern(number)
            return p.QueryInterface(getattr(U._u, f"IUIAutomation{kind}Pattern")) if p else None

        def job() -> str:
            if e.kind in (s.BOX, s.COMBO):
                if e.kind == s.COMBO and (p := pattern(EXPAND, "ExpandCollapse")):
                    p.Expand()
                else:
                    e.ref.SetFocus()
                return "done"
            if e.kind == s.CHECK and (p := pattern(TOGGLE, "Toggle")):
                p.Toggle()
                return "done"
            if e.kind in (s.RADIO, s.TAB) and (p := pattern(SELECT, "SelectionItem")):
                p.Select()
                return "done"
            if e.kind == s.MENU and (p := pattern(EXPAND, "ExpandCollapse")) and p.CurrentExpandCollapseState != 3:  # 3: has nothing inside
                p.Expand()
                return "done"
            if e.kind != s.ITEM and (p := pattern(INVOKE, "Invoke")):
                p.Invoke()
                return "done"
            return "mouse"

        got = U._run(job, busy="late")
        if got == "late":  # it opened a dialog and only answers once that closes, so go on with a fresh connection
            self._buttons = self._uia = WindowsButtons()
        return got in ("done", "late") or got == "mouse" and self.click(hwnd, e)

    def set_focus(self, e: Element) -> bool:
        def job():
            if p := e.ref.GetCurrentPattern(SCROLL_ITEM):
                p.QueryInterface(self._uia._u.IUIAutomationScrollItemPattern).ScrollIntoView()
            e.ref.SetFocus()
            return True
        return bool(self._uia._run(job))

    def pick(self, e: Element, text: str) -> bool:
        """Choose an entry in a drop-down by setting its value. True only if it really took it."""
        def job():
            p = e.ref.GetCurrentPattern(VALUE_P)
            if not p:
                return False
            p = p.QueryInterface(self._uia._u.IUIAutomationValuePattern)
            if p.CurrentIsReadOnly:
                return False
            p.SetValue(text)
            return (p.CurrentValue or "").strip().lower() == text.strip().lower()
        return bool(self._uia._run(job))

    def _mouse(self, *events: tuple[int, int]) -> None:
        """(flags, wheel) pairs, sent together."""
        arr = (self.INPUT * len(events))()
        MI = dict(self.UNION._fields_)["mi"]
        for i, (flags, data) in enumerate(events):
            arr[i] = self.INPUT(0, self.UNION(mi=MI(0, 0, data & 0xFFFFFFFF, flags, 0, 0)))
        self.u.SendInput(len(events), arr, self.c.sizeof(self.INPUT))

    def click(self, hwnd: int, e: Element, how: str = "") -> bool:
        """Click the middle of it, only if that spot really shows this window. Your pointer goes back afterwards."""
        if not self.bring(hwnd):
            return False
        x, y = (e.rect[0] + e.rect[2]) // 2, (e.rect[1] + e.rect[3]) // 2
        at = self.u.WindowFromPoint(self.w.POINT(x, y))
        if not at or int(self.u.GetAncestor(at, 2) or 0) not in self._with_popups(hwnd):
            return False
        was = self.w.POINT()
        self.u.GetCursorPos(self.c.byref(was))
        self.u.SetCursorPos(x, y)
        time.sleep(0.02)
        down, up = (0x8, 0x10) if how == "right" else (0x2, 0x4)
        self._mouse(*[(down, 0), (up, 0)] * (2 if how == "double" else 1))
        time.sleep(0.05)
        self.u.SetCursorPos(was.x, was.y)
        return True

    def type_into(self, hwnd: int, text: str) -> bool:
        """Type, a little at a time, and stop if another window comes to the front."""
        for i in range(0, len(text), 16):
            if not self.is_front(hwnd):
                return False
            self.type_text(text[i:i + 16])
            time.sleep(0.01)
        return True

    def press_key(self, hwnd: int, key: str, times: int = 1) -> bool:
        combo = COMBOS.get(key) or (key,)
        vks = [k if isinstance(k, int) else VK.get(k) or ord(k) for k in combo]
        for _ in range(times):
            if not self.is_front(hwnd):
                return False
            ext = [1 if v in EXTENDED else 0 for v in vks]
            self._send([(v, 0, x) for v, x in zip(vks, ext)] + [(v, 0, 2 | x) for v, x in reversed(list(zip(vks, ext)))])
            time.sleep(0.02)
        return True

    def scroll(self, hwnd: int, direction: str, notches: int) -> bool:
        """Turn the wheel over the window. Your pointer only moves if it's somewhere else, and goes back."""
        r, was = self.w.RECT(), self.w.POINT()
        self.u.GetWindowRect(hwnd, self.c.byref(r))
        self.u.GetCursorPos(self.c.byref(was))
        over = self.u.WindowFromPoint(was)
        away = not over or int(self.u.GetAncestor(over, 2) or 0) != hwnd
        if away:
            mid = self.w.POINT((r.left + r.right) // 2, (r.top + r.bottom) // 2)
            at = self.u.WindowFromPoint(mid)
            if not at or int(self.u.GetAncestor(at, 2) or 0) != hwnd:
                return False
            self.u.SetCursorPos(mid.x, mid.y)
            time.sleep(0.02)
        flags = 0x1000 if direction in ("left", "right") else 0x800
        step = 120 if direction in ("up", "right") else -120
        for _ in range(notches):
            self._mouse((flags, step))
            time.sleep(0.012)
        if away:
            time.sleep(0.05)
            self.u.SetCursorPos(was.x, was.y)
        return True

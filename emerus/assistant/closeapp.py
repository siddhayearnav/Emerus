"""Closes an open app by name, the same way its X button does.

- Emerus asks each of the app's windows to close (WM_CLOSE). It never force-ends
  a program, so an app with unsaved work can still ask you about it.
- The name must match an app that has a window open right now. The desktop, the
  taskbar and Emerus itself are never touched.
- Reading the app's name uses its program file name and the description inside
  that file. Window titles are used only for Store apps such as Calculator.
"""

from __future__ import annotations

import difflib
import logging
import os
import re
import sys
import time
from dataclasses import dataclass
from typing import Callable, Iterable, Optional

log = logging.getLogger("emerus.closeapp")

CLOSED, STILL_OPEN, NOT_OPEN, SEVERAL = "closed", "still_open", "not_open", "several"

# Spoken names that differ from the program's file name.
COMMON = {
    "chrome": "chrome", "google chrome": "chrome", "google": "chrome", "edge": "msedge", "firefox": "firefox",
    "opera": "opera", "brave": "brave", "word": "winword", "excel": "excel", "powerpoint": "powerpnt",
    "power point": "powerpnt", "outlook": "outlook", "vs code": "code", "vscode": "code", "visual studio code": "code",
    "file explorer": "explorer", "explorer": "explorer", "files": "explorer", "notepad": "notepad", "discord": "discord",
    "spotify": "spotify", "steam": "steam", "whatsapp": "whatsapp", "telegram": "telegram", "zoom": "zoom", "vlc": "vlc",
    "teams": "ms-teams", "slack": "slack", "obs": "obs64", "calculator": "calculator", "settings": "settings",
}
STORE_HOST = "applicationframehost"
DESKTOP_CLASSES = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd", "Windows.UI.Core.CoreWindow"}


@dataclass(frozen=True)
class Window:
    hwnd: int
    pid: int
    exe: str  # file name without .exe, lower case
    description: str  # "Google Chrome"
    title: str

    @property
    def app(self) -> str:
        """What to call it."""
        if self.exe == STORE_HOST:
            return self.title
        return "File Explorer" if self.exe == "explorer" else (self.description or self.exe.capitalize())


@dataclass
class Result:
    status: str
    app: str = ""
    options: tuple[str, ...] = ()


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]+", " ", s.lower())).strip()


def find(name: str, windows: Iterable[Window]) -> dict[str, list[Window]]:
    """Open windows that match a spoken name, grouped by app."""
    q = re.sub(r"\s+(?:app|application|program|window|windows)$", "", _norm(name))
    q = re.sub(r"^(?:the|my)\s+", "", q)
    if not q:
        return {}
    groups: dict[str, list[Window]] = {}
    for w in windows:
        groups.setdefault(_norm(w.app), []).append(w)

    def names(ws: list[Window]) -> set[str]:
        return {_norm(ws[0].app)} | (set() if ws[0].exe == STORE_HOST else {_norm(ws[0].exe)})

    exact = {k: ws for k, ws in groups.items()
             if q in names(ws) or COMMON.get(q) in (ws[0].exe, _norm(ws[0].app))}
    if exact:
        return exact
    part = {k: ws for k, ws in groups.items() if any(re.search(rf"\b{re.escape(q)}\b", n) for n in names(ws))}
    if part:
        return part
    if len(q) < 5:
        return {}
    return {k: ws for k, ws in groups.items()
            if any(difflib.SequenceMatcher(None, q.replace(" ", ""), n.replace(" ", "")).ratio() >= 0.82 for n in names(ws))}


class WindowsApps:
    """The few Windows calls this needs."""

    def __init__(self):
        import ctypes
        from ctypes import wintypes as w

        self.c, self.w = ctypes, w
        self.u = u = ctypes.WinDLL("user32", use_last_error=True)
        self.k = k = ctypes.WinDLL("kernel32", use_last_error=True)
        self.v = v = ctypes.WinDLL("version", use_last_error=True)
        self.enum_proc = ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
        u.EnumWindows.argtypes = [self.enum_proc, w.LPARAM]
        for fn in (u.GetWindowTextW, u.GetClassNameW):
            fn.argtypes = [w.HWND, w.LPWSTR, ctypes.c_int]
        u.IsWindowVisible.argtypes = u.IsWindow.argtypes = [w.HWND]
        u.GetWindow.argtypes = [w.HWND, w.UINT]
        u.GetWindow.restype = w.HWND
        u.GetWindowThreadProcessId.argtypes = [w.HWND, ctypes.POINTER(w.DWORD)]
        u.PostMessageW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
        k.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
        k.OpenProcess.restype = w.HANDLE
        k.CloseHandle.argtypes = [w.HANDLE]
        k.QueryFullProcessImageNameW.argtypes = [w.HANDLE, w.DWORD, w.LPWSTR, ctypes.POINTER(w.DWORD)]
        v.GetFileVersionInfoSizeW.argtypes = [w.LPCWSTR, ctypes.POINTER(w.DWORD)]
        v.GetFileVersionInfoSizeW.restype = w.DWORD
        v.GetFileVersionInfoW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, ctypes.c_void_p]
        v.VerQueryValueW.argtypes = [ctypes.c_void_p, w.LPCWSTR, ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(w.UINT)]
        self._descriptions: dict[str, str] = {}

    def _path(self, pid: int) -> str:
        h = self.k.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return ""
        try:
            buf, size = self.c.create_unicode_buffer(1024), self.w.DWORD(1024)
            return buf.value if self.k.QueryFullProcessImageNameW(h, 0, buf, self.c.byref(size)) else ""
        finally:
            self.k.CloseHandle(h)

    def _description(self, path: str) -> str:
        if path not in self._descriptions:
            self._descriptions[path] = self._read_description(path)
        return self._descriptions[path]

    def _read_description(self, path: str) -> str:
        size = self.v.GetFileVersionInfoSizeW(path, None)
        if not size:
            return ""
        data = self.c.create_string_buffer(size)
        ptr, n = self.c.c_void_p(), self.w.UINT()
        if not self.v.GetFileVersionInfoW(path, 0, size, data) or not self.v.VerQueryValueW(
                data, "\\VarFileInfo\\Translation", self.c.byref(ptr), self.c.byref(n)) or n.value < 4:
            return ""
        lang, page = self.c.cast(ptr, self.c.POINTER(self.w.WORD))[0:2]
        key = f"\\StringFileInfo\\{lang:04x}{page:04x}\\FileDescription"
        if not self.v.VerQueryValueW(data, key, self.c.byref(ptr), self.c.byref(n)) or not n.value:
            return ""
        return self.c.wstring_at(ptr.value).strip()

    def windows(self) -> list[Window]:
        out: list[Window] = []

        def text(fn, hwnd) -> str:
            buf = self.c.create_unicode_buffer(512)
            fn(hwnd, buf, 512)
            return buf.value

        def each(hwnd, _):
            if not self.u.IsWindowVisible(hwnd) or self.u.GetWindow(hwnd, 4):  # 4 = owner: a dialog, not the app
                return True
            title = text(self.u.GetWindowTextW, hwnd)
            cls = text(self.u.GetClassNameW, hwnd)
            if not title or cls in DESKTOP_CLASSES:
                return True
            pid = self.w.DWORD()
            self.u.GetWindowThreadProcessId(hwnd, self.c.byref(pid))
            path = self._path(pid.value) if pid.value != os.getpid() else ""
            exe = path.rsplit("\\", 1)[-1].rsplit(".", 1)[0].lower()
            if exe and (exe != "explorer" or cls == "CabinetWClass"):  # only real folder windows, never the desktop
                out.append(Window(int(hwnd), pid.value, exe, self._description(path), title))
            return True

        self.u.EnumWindows(self.enum_proc(each), 0)
        return out

    def ask_to_close(self, hwnd: int) -> bool:
        return bool(self.u.PostMessageW(hwnd, 0x0010, 0, 0))  # WM_CLOSE

    def is_open(self, hwnd: int) -> bool:
        return bool(self.u.IsWindow(hwnd)) and bool(self.u.IsWindowVisible(hwnd))


class AppCloser:
    def __init__(self, system=None, sleep: Callable[[float], None] = time.sleep,
                 clock: Callable[[], float] = time.monotonic):
        self._s = system
        self._sleep, self._clock = sleep, clock

    @property
    def supported(self) -> bool:
        return self._s is not None or sys.platform == "win32"

    def is_open(self, name: str) -> bool:
        if self._s is None:
            self._s = WindowsApps()
        return bool(find(name, self._s.windows()))

    def close(self, name: str, wait: float = 4.0) -> Result:
        if self._s is None:
            self._s = WindowsApps()
        found = find(name, self._s.windows())
        if not found:
            return Result(NOT_OPEN, name)
        if len(found) > 1:
            return Result(SEVERAL, name, tuple(ws[0].app for ws in found.values()))
        ws = next(iter(found.values()))
        for w in ws:
            self._s.ask_to_close(w.hwnd)
        end = self._clock() + wait
        while any(self._s.is_open(w.hwnd) for w in ws):
            if self._clock() >= end:
                return Result(STILL_OPEN, ws[0].app)
            self._sleep(0.05)
        return Result(CLOSED, ws[0].app)

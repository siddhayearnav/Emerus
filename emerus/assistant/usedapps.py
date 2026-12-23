"""Finds the apps you use most, so you can add them to the app launcher.

- Windows already counts how often you open each app and how long you use it, for its own
  Start menu ("UserAssist" in your part of the registry). This reads those names, counts
  and times, matches them to the Start menu, and suggests the ones you use most.
- It runs only when you ask. Nothing is saved except the apps you add, and nothing leaves this PC.
- Terminals, system tools, installers and Emerus itself are never suggested.
- The numbers are a guide: Windows counts time in front, and may start again after a big update.
"""

from __future__ import annotations

import codecs
import os
import re
import struct
import sys
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import Iterable, Optional

from emerus.assistant.apps import APPS_FOLDER, App, game_link

RECENT = timedelta(days=30)
MIN_MINUTES, MIN_OPENED = 5, 10
MIN_MINUTES_UNDATED = 30  # Windows doesn't date apps that another app opened, such as games

_KEY = r"Software\Microsoft\Windows\CurrentVersion\Explorer\UserAssist"
_FOLDERS = {  # how Windows writes these folders in its list
    "{6D809377-6AF0-444B-8957-A3773F02200E}": "ProgramFiles",
    "{7C5A40EF-A0FB-4BFC-874A-C0F2E0B9FA8E}": "ProgramFiles(x86)",
}
_SYSTEM = re.compile(
    r"\{(?:1AC14E77-02E7-4E5D-B744-2EB1AE5198B7|D65231B0-B2F1-4857-A4CE-A8E7C6EA7D27|F38BF404-1D43-42F2-9305-67DE0B28FC23)\}"
    r"|[a-z]:\\windows\\|MicrosoftWindows\.|Microsoft\.Windows\.[^!]*$|windows\.immersivecontrolpanel"
    r"|Microsoft\.(?:XboxGamingOverlay|WindowsTerminal|WindowsStore|SecHealthUI|LockApp|WSL)", re.I)
_TOOL = re.compile(
    r"\b(?:emerus|terminal|powershell|command prompt|cmd|bash|shell|wsl|cli|idle|python|console|registry|"
    r"uninstall\w*|install\w*|setup|updater?|reset|configuration|help|manuals?|docs?|documentation|support)\b", re.I)
_NOT_A_PROGRAM = re.compile(r"^\w[\w+.-]+://|\.(?:bat|cmd|ps1|vbs|js|msc|html?|chm|txt|pdf)$", re.I)


@dataclass(frozen=True)
class Usage:
    id: str  # what Windows calls it: an app id or a program's path
    opened: int
    minutes: float
    last: Optional[datetime]  # when it was last opened, if Windows noted it
    source: str = ""  # which of Windows' lists: opening a shortcut is counted in two of them


@dataclass(frozen=True)
class Suggestion:
    app: App
    opened: int
    minutes: float
    last: Optional[datetime]

    @property
    def detail(self) -> str:
        m = round(self.minutes)
        used = f"{m // 60} h {m % 60} min" if m >= 60 else f"{m} min"
        said = [f"Used for {used}" if m else "Used briefly"]
        if self.opened:
            said.append("opened once" if self.opened == 1 else f"opened {self.opened} times")
        if self.last:
            said.append(f"last on {self.last.day} {self.last:%b}")
        return ", ".join(said)


# ---------------------------------------------------------------- choosing
def _flat(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def _family(app_id: str) -> str:
    """The Store package an app belongs to, whatever its version, or ""."""
    m = re.search(r"\\WindowsApps\\([^_\\]+)_[^\\]*_([a-z0-9]+)\\", app_id, re.I) or re.match(r"([^_\\]+)_([a-z0-9]{13})!", app_id)
    return f"{m[1]}_{m[2]}".lower() if m else ""


def _plain_name(app_id: str) -> str:
    """"C:/.../Game-Win64-Shipping.exe" and "com.maker.Game" -> "game"."""
    last = re.sub(r"\.exe$", "", app_id.rsplit("\\", 1)[-1], flags=re.I)
    if "\\" not in app_id:
        last = last.rsplit(".", 1)[-1]
    return _flat(re.sub(r"-Win(?:64|32)(?:-Shipping)?$", "", last, flags=re.I))


def _folder(path: str) -> str:
    guid = path[:38].upper()
    if guid in _FOLDERS:
        path = os.environ.get(_FOLDERS[guid], guid) + path[38:]
    return path.replace("/", "\\").rsplit("\\", 1)[0].lower() if re.match(r"[a-z]:[\\/]", path, re.I) else ""


def suggest(usage: Iterable[Usage], start_menu: Iterable[tuple[str, str]], games: Iterable[tuple[str, str, str]] = (),
            have: Iterable[App] = (), now: Optional[datetime] = None) -> list[Suggestion]:
    """The apps used most, most used first. `start_menu` is (name, id), `games` is (name, shortcut, the game's folder)."""
    now = now or datetime.now()
    by_id, by_family, by_name, by_folder = {}, {}, {}, {}
    for name, app_id in start_menu:
        app = App(name.strip()[:40], APPS_FOLDER + app_id)
        by_id.setdefault(app_id.lower(), app)
        by_family.setdefault(_family(app_id), []).append(app)
        by_name.setdefault(_flat(name), []).append(app)
    for name, path, folder in games:
        by_folder[folder.lower()] = App(name[:40], path)

    def find(app_id: str) -> Optional[App]:
        if app_id.lower() in by_id:
            return by_id[app_id.lower()]
        family = _family(app_id)
        if family:
            same = by_family.get(family, [])
        else:
            same = by_name.get(_plain_name(app_id), [])
            if not same and (folder := _folder(app_id)):
                return by_folder.get(folder)
        return same[0] if len(same) == 1 else None

    total: dict[str, Suggestion] = {}
    opened: dict[tuple[str, str], int] = {}
    for u in usage:
        if _SYSTEM.match(u.id):
            continue
        app = find(u.id)
        if app is None or _TOOL.search(app.name) or _SYSTEM.match(app.path.removeprefix(APPS_FOLDER)) or _NOT_A_PROGRAM.search(
                app.path.removeprefix(APPS_FOLDER)):
            continue
        was = total.get(app.path, Suggestion(app, 0, 0, None))
        opened[app.path, u.source] = opened.get((app.path, u.source), 0) + u.opened
        total[app.path] = replace(was, opened=max(was.opened, opened[app.path, u.source]), minutes=was.minutes + u.minutes,
                                  last=max(filter(None, (was.last, u.last)), default=None))
    known = {_flat(a.name) for a in have} | {a.path.lower() for a in have}

    def often(s: Suggestion) -> bool:
        if s.last is None:
            return s.minutes >= MIN_MINUTES_UNDATED
        return now - s.last <= RECENT and (s.minutes >= MIN_MINUTES or s.opened >= MIN_OPENED)

    found = [s for s in total.values() if often(s) and _flat(s.app.name) not in known and s.app.path.lower() not in known]
    return sorted(found, key=lambda s: (-s.minutes, -s.opened, s.app.name))


# ---------------------------------------------------------------- reading Windows
def parse(name: str, data: bytes) -> Optional[Usage]:
    """One entry of Windows' list. The name is stored in ROT13."""
    app_id = codecs.decode(name, "rot13")
    if len(data) < 68 or app_id.startswith("UEME_"):
        return None
    opened, _focused, ms = struct.unpack_from("<III", data, 4)
    ticks, = struct.unpack_from("<Q", data, 60)
    last = None
    if ticks:
        try:
            last = datetime.fromtimestamp(ticks / 10_000_000 - 11_644_473_600)
        except (OSError, OverflowError, ValueError):
            pass
    return Usage(app_id, opened, ms / 60_000, last)


def read_usage() -> list[Usage]:
    import winreg

    out = []
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _KEY) as root:
        for i in range(winreg.QueryInfoKey(root)[0]):
            try:
                source = winreg.EnumKey(root, i)
                with winreg.OpenKey(root, source + r"\Count") as k:
                    for j in range(winreg.QueryInfoKey(k)[1]):
                        name, data, _type = winreg.EnumValue(k, j)
                        if isinstance(data, bytes) and (u := parse(name, data)):
                            out.append(replace(u, source=source))
            except OSError:
                continue
    return out


def read_start_menu() -> list[tuple[str, str]]:
    """(name, id) of everything in the Start menu, Store apps included."""
    import comtypes
    import comtypes.client

    comtypes.CoInitialize()
    try:
        items = comtypes.client.CreateObject("Shell.Application", dynamic=True).NameSpace("shell:AppsFolder").Items()
        return [(i.Name, i.Path) for i in (items.Item(n) for n in range(items.Count))]
    finally:
        items = None  # let go of it before COM closes
        comtypes.CoUninitialize()


def read_games() -> list[tuple[str, str, str]]:
    """Epic and Steam games with a shortcut on the desktop: (name, shortcut, folder the game is in)."""
    out = []
    for desk in (Path.home() / "Desktop", Path(os.environ.get("PUBLIC", r"C:\Users\Public")) / "Desktop"):
        for f in sorted(desk.glob("*.url")):
            if game_link(f):
                m = re.search(r"^IconFile=(.+?)\s*$", f.read_text("utf-8", "ignore"), re.M)
                out.append((re.sub(r"[®™©]", "", f.stem).strip(), str(f), _folder(m[1]) if m else ""))
    return [g for g in out if g[2]]


def most_used(have: Iterable[App] = ()) -> list[Suggestion]:
    if sys.platform != "win32":
        return []
    return suggest(read_usage(), read_start_menu(), read_games(), have)

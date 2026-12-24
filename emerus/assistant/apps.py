"""Optional app launcher: opens only programs you added to an approved list.

- The list lives in Settings ("approved_apps"). You add programs yourself in
  the Emerus window, with a file picker or from the apps you use most (see
  usedapps.py); the model can't add entries.
- A spoken name must match one approved entry. Emerus never builds a command
  line, never passes arguments, and never runs anything that isn't on the list.
- Launching uses Windows' own "open" action on the exact file or Start menu app you picked.
"""

from __future__ import annotations

import os
import re
import sys
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from emerus.assistant.closeapp import COMMON

ALLOWED_EXTS = {".exe", ".lnk", ".appref-ms"}
APPS_FOLDER = "shell:AppsFolder\\"  # then the app's id in the Start menu, which is how Store apps are opened
_NOT_AN_APP = re.compile(r"[/\"<>|]|\.(?:bat|cmd|ps1|vbs|js|msc|html?|chm|txt|pdf)$", re.I)
# How the speech model writes some app names. Used only when no approved app is really called that.
_HEARD = {"cloud": "claude", "clod": "claude", "whats": "whatsapp", "what s": "whatsapp", "what s app": "whatsapp",
          "whats app": "whatsapp", "what s up": "whatsapp", "whats up": "whatsapp"}
_LINK = re.compile(r"^\s*URL\s*=.*", re.M | re.I)
_GAME = re.compile(r"\s*URL=(?:com\.epicgames\.launcher://apps/|steam://rungameid/)", re.I)


@dataclass(frozen=True)
class App:
    name: str
    path: str


def load(entries) -> list[App]:
    out = []
    for e in entries or []:
        try:
            name, path = str(e["name"]).strip(), str(e["path"]).strip()
        except (KeyError, TypeError):
            continue
        if name and path:
            out.append(App(name, path))
    return out


def game_link(path: str | Path) -> bool:
    """Is this an internet shortcut that starts an Epic or Steam game? Any other web link is refused."""
    try:
        links = _LINK.findall(Path(path).read_text("utf-8", "ignore")) if Path(path).suffix.lower() == ".url" else []
        return bool(links) and all(map(_GAME.match, links))  # every one: Windows may not use the first
    except OSError:
        return False


@contextmanager
def _com():
    """Windows' Start menu lookups need COM, which the thread answering you may not have started."""
    import ctypes

    ole = ctypes.WinDLL("ole32")
    started = ole.CoInitializeEx(None, 2) >= 0  # negative: this thread already runs COM another way, which is fine
    try:
        yield
    finally:
        if started:
            ole.CoUninitialize()


def in_start_menu(path: str) -> bool:
    """Does Windows still have this app? Looks it up without opening it."""
    if sys.platform != "win32":
        return False
    import ctypes

    shell, item = ctypes.WinDLL("shell32"), ctypes.c_void_p()
    shell.SHParseDisplayName.argtypes = [ctypes.c_wchar_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p),
                                         ctypes.c_ulong, ctypes.c_void_p]
    free = ctypes.WinDLL("ole32").CoTaskMemFree
    free.argtypes, free.restype = [ctypes.c_void_p], None
    with _com():
        found = shell.SHParseDisplayName(path, None, ctypes.byref(item), 0, None) == 0
        free(item)
    return found


def validate_entry(name: str, path: str) -> str | None:
    """Return an error message, or None if the entry is acceptable."""
    if not name.strip() or len(name) > 40:
        return "Give the app a short name (up to 40 characters)."
    if path.startswith(APPS_FOLDER):
        if _NOT_AN_APP.search(path[len(APPS_FOLDER):]):
            return "Choose a program, not a script or a web page."
        return None if in_start_menu(path) else "That app isn't on this computer any more."
    p = Path(path)
    if game_link(p):
        return None
    if p.suffix.lower() not in ALLOWED_EXTS:
        return "Choose a program (.exe) or a shortcut (.lnk)."
    if not p.is_file():
        return "That file doesn't exist."
    return None


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9 ]+", " ", s.lower()).strip()


def match(spoken: str, apps: list[App]) -> list[App]:
    q = _norm(spoken)
    q = re.sub(r"^(?:the|my)\s+", "", q)
    q = re.sub(r"\s+(?:app|application|program)$", "", q).strip()
    if not q:
        return []
    exact = [a for a in apps if _norm(a.name) == q]
    if exact:
        return exact
    part = [a for a in apps if re.search(rf"\b{re.escape(q)}\b", _norm(a.name))]
    if not part and q in _HEARD:
        return [a for a in apps if _norm(a.name) == _HEARD[q]]
    if part or q not in COMMON:
        return part
    return [a for a in apps if COMMON.get(_norm(a.name)) == COMMON[q]]  # "vs code" -> Visual Studio Code


def launch(app: App) -> None:
    err = validate_entry(app.name, app.path)
    if err:
        raise ValueError(err)
    if sys.platform != "win32":
        raise OSError("Opening apps is only supported on Windows.")
    with _com():
        os.startfile(app.path)  # Windows shell "open" on the approved file or app; no arguments

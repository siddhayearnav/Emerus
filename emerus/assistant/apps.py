"""Optional app launcher: opens only programs you added to an approved list.

- The list lives in Settings ("approved_apps"). You add programs yourself in
  the Emerus window with a file picker; the model can't add entries.
- A spoken name must match one approved entry. Emerus never builds a command
  line, never passes arguments, and never runs anything that isn't on the list.
- Launching uses Windows' own "open" action on the exact file you picked.
"""

from __future__ import annotations

import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path

ALLOWED_EXTS = {".exe", ".lnk", ".appref-ms"}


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


def validate_entry(name: str, path: str) -> str | None:
    """Return an error message, or None if the entry is acceptable."""
    if not name.strip() or len(name) > 40:
        return "Give the app a short name (up to 40 characters)."
    p = Path(path)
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
    return [a for a in apps if re.search(rf"\b{re.escape(q)}\b", _norm(a.name))]


def launch(app: App) -> None:
    err = validate_entry(app.name, app.path)
    if err:
        raise ValueError(err)
    if sys.platform != "win32":
        raise OSError("Opening apps is only supported on Windows.")
    os.startfile(app.path)  # Windows shell "open" on the approved file; no arguments

"""Optional dictation pad: speak ideas, then save them as a text file.

While dictation is on, what you say is added to the Emerus dictation pad
(an Emerus window) instead of being treated as a command. A few phrases control it:

    "new line" / "new paragraph"       add a line break
    "scratch that" / "delete that"     remove the last thing you said
    "save as ideas in documents"       save to an approved folder (asks first)
    "stop dictation"                   leave dictation mode (text stays in the pad)

Saving by voice only writes to folders on your approved list (Settings), only
as .txt, and only after Emerus reads back the full path and you say yes. It
never overwrites a file unless you say "replace". The text lives in memory
until you save it; Emerus doesn't keep a copy anywhere else.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

MAX_NAME = 60
MAX_TEXT = 200_000

STOP_RE = re.compile(r"^(?:stop|end|exit|finish|quit)\s+(?:the\s+)?(?:dictation|dictating|taking notes|brainstorming)\.?$", re.I)
NEWLINE_RE = re.compile(r"^new\s+line\.?$", re.I)
PARA_RE = re.compile(r"^new\s+paragraph\.?$", re.I)
UNDO_RE = re.compile(r"^(?:scratch|delete|undo|remove)\s+(?:that|the last (?:line|sentence|bit))\.?$", re.I)
SAVE_RE = re.compile(
    r"^(?:save|store|write)(?:\s+(?:it|this|that|the\s+(?:file|note|notes|text)))?"
    r"(?:\s+(?:as|called|named)\s+(?P<name>.+?))?"
    r"(?:\s+(?:in|to|into|on)\s+(?:my\s+|the\s+)?(?P<folder>[\w .'-]+?)(?:\s+folder)?)?\.?$",
    re.I,
)


@dataclass
class Command:
    kind: str  # text | newline | paragraph | undo | save | stop
    text: str = ""
    name: str = ""
    folder: str = ""


def parse(utterance: str) -> Command:
    t = utterance.strip()
    if STOP_RE.match(t):
        return Command("stop")
    if NEWLINE_RE.match(t):
        return Command("newline")
    if PARA_RE.match(t):
        return Command("paragraph")
    if UNDO_RE.match(t):
        return Command("undo")
    m = SAVE_RE.match(t)
    if m and (m.group("name") or m.group("folder") or re.fullmatch(r"save(?: it| this| the file)?\.?", t, re.I)):
        return Command("save", name=(m.group("name") or "").strip(" ."), folder=(m.group("folder") or "").strip(" ."))
    return Command("text", text=t)


def safe_filename(name: str) -> Optional[str]:
    """Turn a spoken name into a safe .txt file name, or None if it's unusable."""
    n = name.strip().strip(".")
    n = re.sub(r"\.(?:txt|text)$|\s+(?:dot\s+)?(?:txt|text file|text)$", "", n, flags=re.I)
    n = re.sub(r"[^\w \-]+", "", n).strip()
    n = re.sub(r"\s+", " ", n)
    if not n or len(n) > MAX_NAME:
        return None
    if n.upper() in {"CON", "PRN", "AUX", "NUL"} or re.fullmatch(r"(?:COM|LPT)\d", n.upper()):
        return None
    return n + ".txt"


def folder_label(folder: str) -> str:
    """The name you say for a folder: its last part, e.g. "documents"."""
    parts = [x for x in re.split(r"[\\/]", os.path.expanduser(folder)) if x]
    return parts[-1].lower() if parts else ""


def resolve_folder(spoken: str, allowed: list[str]) -> list[Path]:
    """Match a spoken folder name against the approved folders (by folder name)."""
    q = re.sub(r"[^a-z0-9 ]+", "", spoken.lower()).strip()
    q = re.sub(r"^(?:my|the)\s+", "", q)
    q = re.sub(r"\s+folder$", "", q)
    out = []
    for f in allowed:
        p = Path(os.path.expanduser(f))
        if re.sub(r"[^a-z0-9 ]+", "", folder_label(f)) == q:
            out.append(p)
    return out


@dataclass
class DictationSession:
    """Holds dictated text in memory and handles spoken control phrases.

    `allowed_folders` returns the approved folder list; `on_change` is called
    with the full text whenever it changes (to update the pad window).
    """

    allowed_folders: Callable[[], list[str]]
    on_change: Callable[[str], None] = lambda _t: None
    on_stop: Callable[[], None] = lambda: None
    chunks: list[str] = field(default_factory=list)
    _pending: Optional[Path] = None
    _pending_exists: bool = False
    last_saved: Optional[Path] = None

    @property
    def text(self) -> str:
        out = ""
        for c in self.chunks:
            if c in ("\n", "\n\n"):
                out = out.rstrip(" ") + c
            else:
                out += ("" if not out or out.endswith("\n") else " ") + c
        return out

    def set_text(self, text: str) -> None:
        """When you edit the pad by hand, that text becomes the content."""
        self.chunks = [text[:MAX_TEXT]] if text else []

    def clear(self) -> None:
        self.chunks = []
        self._pending = None
        self.on_change("")

    def handle(self, utterance: str) -> tuple[str, bool]:
        """Returns (spoken reply or "", expects_answer)."""
        t = utterance.strip()
        if self._pending is not None:
            return self._confirm(t)
        cmd = parse(t)
        if cmd.kind == "stop":
            self.on_stop()
            return "Dictation stopped. Your text is still in the pad.", False
        if cmd.kind in ("newline", "paragraph"):
            self.chunks.append("\n" if cmd.kind == "newline" else "\n\n")
        elif cmd.kind == "undo":
            while self.chunks and self.chunks[-1] in ("\n", "\n\n"):
                self.chunks.pop()
            if self.chunks:
                self.chunks.pop()
        elif cmd.kind == "save":
            return self._start_save(cmd)
        else:
            if len(self.text) + len(cmd.text) > MAX_TEXT:
                return "The pad is full. Save it first.", False
            self.chunks.append(cmd.text)
        self.on_change(self.text)
        return "", False

    def _start_save(self, cmd: Command) -> tuple[str, bool]:
        if not self.text.strip():
            return "There's nothing to save yet.", False
        name = safe_filename(cmd.name) if cmd.name else None
        if not name:
            return ("Tell me a file name and folder, for example: save as ideas in documents.", False)
        allowed = self.allowed_folders()
        if not allowed:
            return "No folders are approved for saving. Add one in the Emerus window, under Features.", False
        if not cmd.folder:
            names = ", ".join(folder_label(f) for f in allowed)
            return f"Which folder? You can save to: {names}.", False
        matches = resolve_folder(cmd.folder, allowed)
        if not matches:
            names = ", ".join(folder_label(f) for f in allowed)
            return f"{cmd.folder} isn't an approved folder. You can save to: {names}.", False
        if len(matches) > 1:
            return f"More than one approved folder is called {cmd.folder}. Rename one in Settings.", False
        folder = matches[0]
        if not folder.is_dir():
            return f"The folder {folder} doesn't exist.", False
        path = folder / name
        self._pending = path
        self._pending_exists = path.exists()
        if self._pending_exists:
            return (f"{name} already exists in {folder}. Say replace to overwrite it, or say cancel.", True)
        return f"Save as {path}? Say yes to confirm.", True

    def _confirm(self, t: str) -> tuple[str, bool]:
        path, exists = self._pending, self._pending_exists
        self._pending = None
        low = t.lower().strip(" .!")
        ok = (low in {"replace", "replace it", "overwrite", "yes replace"}) if exists else bool(
            re.match(r"^(?:yes|yeah|yep|sure|ok|okay|confirm|do it|save)\b", low))
        if not ok:
            if re.match(r"^(?:no|nope|cancel|never ?mind|don'?t|stop|wait)\b", low) or (exists and low.startswith("yes")):
                return "Okay, I didn't save anything.", False
            # Not an answer: keep the words rather than losing them.
            self.chunks.append(t)
            self.on_change(self.text)
            return "I didn't save. I added that to the pad instead.", False
        try:
            # Re-check right before writing so we never overwrite by surprise.
            if path.exists() and not exists:
                return f"{path.name} appeared in the meantime, so I didn't overwrite it.", False
            path.write_text(self.text + "\n", encoding="utf-8")
        except OSError as e:
            return f"I couldn't save the file: {e.strerror or e}.", False
        self.last_saved = path
        return f"Saved {path.name} in {path.parent}.", False

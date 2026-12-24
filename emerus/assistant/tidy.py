"""Sorting and moving files when you ask ("clean up my downloads").

- Works only in your own Downloads, Desktop, Documents, Pictures, Videos and Music folders.
- Moves loose files only. Folders, shortcuts, hidden files, half-finished downloads
  and types it doesn't know stay where they are.
- Never deletes, never replaces a file (a taken name gets " (2)"), never changes contents.
- Every move is shown first and waits for your yes. "Put them back" undoes the last one.

The last move is written to last_file_move.json, so it can be undone after a restart.
It's removed once undone, replaced by the next move, and ignored after a week.
"""

from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable, Iterable, Optional

from emerus.assistant import filesearch
from emerus.assistant.actions import Intent

log = logging.getLogger("emerus.tidy")

# Folder it makes -> the types that go in it.
KINDS: dict[str, set[str]] = {
    "Pictures": {".png", ".jpg", ".jpeg", ".heic", ".webp", ".gif", ".bmp", ".tif", ".tiff", ".svg"},
    "Videos": {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v", ".wmv"},
    "Music": {".mp3", ".wav", ".flac", ".m4a", ".ogg", ".aac", ".wma"},
    "PDFs": {".pdf"},
    "Documents": {".docx", ".doc", ".txt", ".rtf", ".odt", ".md", ".epub"},
    "Spreadsheets": {".xlsx", ".xls", ".csv", ".ods"},
    "Presentations": {".pptx", ".ppt", ".odp"},
    "Zip files": {".zip", ".rar", ".7z", ".tar", ".gz"},
    "Installers": {".exe", ".msi", ".msix", ".appx"},
}
KIND_OF = {ext: kind for kind, exts in KINDS.items() for ext in exts}
SAID_KIND = {
    "Pictures": r"pictures?|photos?|images?|pics?|jpe?gs?|pngs?", "Videos": r"videos?|movies?|clips?|recordings?",
    "Music": r"music|songs?|audio|mp3s?", "PDFs": r"pdfs?|p\.?d\.?f\.?s?", "Documents": r"documents?|docs?|word files?|word",
    "Spreadsheets": r"spreadsheets?|sheets?|excels?|csvs?", "Presentations": r"presentations?|powerpoints?|slides?|ppts?",
    "Zip files": r"zips?|zip files?|archives?|rars?", "Installers": r"installers?|setups?|setup files?|programs?|exes?",
}
_SAID_KIND = {k: re.compile(rf"\b(?:{p})\b", re.I) for k, p in SAID_KIND.items()}
_SCREENSHOT = re.compile(r"^(?:screen ?shot|screen ?capture|emerus \d{4}-)", re.I)
# Left alone whatever is asked: shortcuts, and downloads that haven't finished.
NEVER = {".lnk", ".url", ".appref-ms", ".crdownload", ".part", ".partial", ".download", ".opdownload", ".tmp", ".ini", ".sys", ".dll"}

PLACES = {"downloads": "Downloads", "desktop": "Desktop", "documents": "Documents", "pictures": "Pictures",
          "videos": "Videos", "music": "Music"}
SORTABLE = ("downloads", "desktop", "documents")
MAX_FILES = 3000
KEEP_UNDO = timedelta(days=7)
_RESERVED = re.compile(r"^(?:con|prn|aux|nul|com\d|lpt\d)$", re.I)


def windows_places() -> dict[str, Path]:
    """Where these folders really are, also when OneDrive or you moved them."""
    from PySide6.QtCore import QStandardPaths as Q

    where = {"downloads": Q.DownloadLocation, "desktop": Q.DesktopLocation, "documents": Q.DocumentsLocation,
             "pictures": Q.PicturesLocation, "videos": Q.MoviesLocation, "music": Q.MusicLocation}
    return {k: Path(p) for k, loc in where.items() if (p := Q.writableLocation(loc))}


# ------------------------------------------------------------ what was said
_PLACE = r"(?:downloads?|desktop|documents?|docs|pictures|photos|videos|movies|music)"
_MY = r"(?:(?:all\s+(?:of\s+)?)?(?:my|the|this|that)\s+)?"
_IN_PLACE = rf"(?:(?:in|on|from|inside|out of|off)\s+{_MY}(?P<src>{_PLACE}(?:\s+and\s+{_MY}{_PLACE})*)(?:\s+(?:folder|page|screen))?)"
_SORT = r"(?:clean(?:\s+up|\s+out)?|sort(?:\s+out|\s+through)?|organi[sz]e|tidy(?:\s+up)?|arrange|declutter|clear up|straighten (?:up|out)|group)"
_HOW = r"(?:\s+in(?:to)?\s+(?:different\s+|separate\s+)?folders)?(?:\s+(?:by|based on|according to)\s+(?:file\s+|the\s+)?(?P<how>types?|kind|month|date|year|category))?"
_FILES = r"(?:files|stuff|things|everything|mess|downloads|clutter|icons)"

_SORT_RE = [re.compile(p, re.I) for p in (
    rf"{_SORT}\s+{_MY}(?P<src>{_PLACE}(?:\s+and\s+{_MY}{_PLACE})*)(?:\s+(?:folder|files|stuff|screen|page))?(?:\s+up)?{_HOW}(?:\s+for me)?",
    rf"{_SORT}\s+{_MY}{_FILES}\s+{_IN_PLACE}{_HOW}(?:\s+for me)?",
    rf"{_SORT}\s+{_MY}(?P<src>)files(?:\s+up)?{_HOW}(?:\s+for me)?",
    rf"put\s+(?:everything|{_MY}(?:files|stuff))\s+{_IN_PLACE}\s+in(?:to)?\s+(?:the\s+)?(?:right |different |separate |their own )?folders{_HOW}",
    rf"(?:my\s+)(?P<src>{_PLACE})(?:\s+folder)?\s+(?:is|are|looks?|has gotten|have gotten|got)\s+(?:so |such |really |all |very )?(?:a\s+)?(?:total |complete |huge )?(?:mess|messy|cluttered|disorgani[sz]ed)(?P<how>)",
)]
_MOVE_RE = re.compile(
    rf"(?:move|put|send|transfer|shift|drag|sort)\s+(?P<what>.+?)\s+(?:in|into|to|onto|on)\s+"
    rf"(?:(?:a|the|my)\s+)?(?:(?:new|separate)\s+)?(?:(?P<named>folder|one)\s+(?:called|named)\s+(?P<name>.+)|(?P<name2>(?:(?!\b(?:to|into|in|on|from)\b)[\w&' -])+?)\s+folder|(?P<place>{_PLACE}|desktop))",
    re.I)
_BACK_RE = re.compile(
    r"(?:put|move|bring)\s+(?:(?:all\s+)?(?:the|my|those|these)\s+files|them|(?:it|that) all|everything)\s+back(?:\s+(?:where they (?:were|came from|belong)|how (?:it|they) (?:was|were)))?"
    r"|(?:undo|reverse|revert)\s+(?:the\s+|that\s+|my\s+)?(?:(?:last\s+)?(?:file\s+)?(?:move|moves|moving|sort|sorting|cleanup|clean ?up|tidying|files?))", re.I)


def _places(said: str) -> str:
    found = []
    for w in re.findall(_PLACE, said or "", re.I):
        w = w.lower()
        key = {"download": "downloads", "document": "documents", "docs": "documents", "photos": "pictures", "movies": "videos"}.get(w, w)
        if key not in found:
            found.append(key)
    return ",".join(found)


def match(t: str) -> Optional[Intent]:
    """The file request in this sentence, or None. Needs one of your folders or a kind of file by name."""
    t = re.sub(r"\s+", " ", re.sub(r"[\"“”]", "", t)).strip(" .!?,")
    if _BACK_RE.fullmatch(t):
        return Intent("files_back")
    for rx in _SORT_RE:
        m = rx.fullmatch(t)
        if m:
            args = {}
            if m["src"]:
                args["folder"] = _places(m["src"])
            if re.match(r"month|date|year", m["how"] or "", re.I):
                args["how"] = "month"
            return Intent("sort_files", args)
    m = _MOVE_RE.fullmatch(t)
    if m:
        what, src = m["what"], ""
        inner = re.fullmatch(rf"(?P<w>.+?)\s+{_IN_PLACE}(?P<more>\s+.+)?", what, re.I)
        if inner:
            what, src = inner["w"] + (inner["more"] or ""), _places(inner["src"])
        w = Wanted.said(what)
        if w is None:
            return None
        args = {"what": what, **({"folder": src} if src else {})}
        name = m["name"] or m["name2"]
        if name and not (m["name2"] and re.fullmatch(_PLACE, name, re.I)):
            args["into"] = name
        else:
            args["to"] = _places(m["place"] or name)
        return Intent("move_files", args)
    return None


_COUNT = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "ten": 10}
_FILLER = {"file", "files", "all", "every", "everything", "stuff", "loose", "of", "old", "older", "than", "named", "called", "name", "names",
           "with", "word", "in", "from", "and", "or", "day", "days", "week", "weeks", "month", "months", "year", "years", "just", "only", "other"}


@dataclass
class Wanted:
    """Which files: kinds, words in the name, and when they last changed."""
    kinds: set[str] = field(default_factory=set)
    words: list[str] = field(default_factory=list)
    screenshots: bool = False
    everything: bool = False
    when: str = ""

    @classmethod
    def said(cls, text: str) -> Optional["Wanted"]:
        """None if the words don't clearly mean files ("the kettle")."""
        low = text.lower()
        w = cls(when=low)
        w.screenshots = bool(re.search(r"\bscreen ?(?:shots?|captures?|clips?)\b", low))
        rest = re.sub(r"\bscreen ?(?:shots?|captures?|clips?)\b", " ", low)
        for kind, rx in _SAID_KIND.items():
            if rx.search(rest):
                w.kinds.add(kind)
                rest = rx.sub(" ", rest)
        q = filesearch.parse_query(rest, datetime.now().astimezone())
        w.words = [t for t in q.terms if t not in _FILLER and t not in _COUNT and not t.isdigit()]
        w.everything = bool(re.search(r"\b(?:everything|(?:all )?(?:my |the |these |those )?(?:old )?files|all (?:the |my |of )?(?:stuff|files))\b", low)) and not (w.kinds or w.screenshots or w.words)
        named = bool(w.words) and re.search(r"\bfiles?\b", low)
        return w if w.kinds or w.screenshots or w.everything or named else None

    def fits(self, f: "File", now: datetime) -> bool:
        if self.kinds or self.screenshots:
            shot = self.screenshots and f.kind == "Pictures" and _SCREENSHOT.match(f.path.name)
            if not (f.kind in self.kinds or shot):
                return False
        name = re.sub(r"[_\-.]+", " ", f.path.name.lower())
        if not all(x in name for x in self.words):
            return False
        since, until = self.span(now)
        return (since is None or f.changed >= since) and (until is None or f.changed < until)

    def span(self, now: datetime) -> tuple[Optional[datetime], Optional[datetime]]:
        m = re.search(r"\b(?:older than|more than|over)\s+(\d+|an?|one|two|three|four|five|six|ten)\s+(day|week|month|year)s?\b", self.when)
        if m:
            n = int(m[1]) if m[1].isdigit() else _COUNT[m[1]]
            return None, now - timedelta(days=min(n, 1000) * {"day": 1, "week": 7, "month": 30, "year": 365}[m[2]])
        q = filesearch.parse_query(self.when, now)
        return q.since, q.until


# -------------------------------------------------------------------- plan
@dataclass
class File:
    path: Path
    size: int
    mtime: float

    @property
    def kind(self) -> str:
        return KIND_OF.get(self.path.suffix.lower(), "")

    @property
    def changed(self) -> datetime:
        return datetime.fromtimestamp(self.mtime).astimezone()


@dataclass
class Move:
    file: File
    into: Path  # the folder


@dataclass
class Plan:
    moves: list[Move]
    sources: list[Path]
    how: str = "type"  # "type" | "month" | "" (one target)
    left: int = 0  # loose files that stay

    def groups(self) -> list[tuple[Path, list[Move]]]:
        by: dict[Path, list[Move]] = {}
        for m in self.moves:
            by.setdefault(m.into, []).append(m)
        return sorted(by.items(), key=lambda g: -len(g[1]))


@dataclass
class Result:
    moved: int = 0
    failed: list[str] = field(default_factory=list)


def files(n: int) -> str:
    return "1 file" if n == 1 else f"{n} files"


def folder_name(said: str) -> str:
    """A safe name for one new folder, or "". It can never point anywhere else."""
    name = re.sub(r"[^\w &'()-]+", " ", said)
    name = re.sub(r"\s+", " ", name).strip(" .'")[:60].strip()
    return "" if not name or _RESERVED.match(name) else name[0].upper() + name[1:]


class FileSorter:
    def __init__(self, note: Path, places: Callable[[], dict[str, Path]] = windows_places):
        self.note = Path(note)
        self._where = places

    def places(self) -> dict[str, Path]:
        return {k: p for k, p in self._where().items() if k in PLACES and p.is_dir() and p != p.parent and p != Path.home()}

    @staticmethod
    def loose(folder: Path) -> list[File]:
        """The files lying directly in this folder. Never looks inside other folders."""
        out = []
        try:
            entries = sorted(os.scandir(folder), key=lambda e: e.name.lower())
        except OSError as e:
            log.info("Couldn't read a folder: %s", e)
            return []
        for e in entries:
            try:
                if not e.is_file(follow_symlinks=False) or e.name.startswith((".", "~$")):
                    continue
                if Path(e.name).suffix.lower() in NEVER:
                    continue
                st = e.stat(follow_symlinks=False)
                if getattr(st, "st_file_attributes", 0) & 0x6:  # hidden or system
                    continue
            except OSError:
                continue
            out.append(File(Path(e.path), st.st_size, st.st_mtime))
        return out

    def sort(self, keys: Iterable[str], how: str) -> Plan:
        """Each loose file goes into a folder for its type, or for the month it last changed."""
        where, plan = self.places(), Plan([], [], how)
        for key in keys:
            root = where.get(key)
            if root is None:
                continue
            plan.sources.append(root)
            for f in self.loose(root):
                # A program on the desktop is usually there to be clicked, and may need the files beside it.
                if not f.kind or f.kind == "Installers" and key != "downloads":
                    plan.left += 1
                    continue
                plan.moves.append(Move(f, root / (f.changed.strftime("%Y-%m") if how == "month" else f.kind)))
        return plan

    def move(self, keys: Iterable[str], what: Wanted, to: str, into: str, now: datetime) -> Plan:
        where, plan = self.places(), Plan([], [], "")
        for key in keys:
            root = where.get(key)
            if root is None:
                continue
            plan.sources.append(root)
            target = where[to] if to else root / into
            if target == root:
                continue
            for f in self.loose(root):
                if what.fits(f, now) and not (f.kind == "Installers" and key == "desktop" and "Installers" not in what.kinds):
                    plan.moves.append(Move(f, target))
        return plan

    # ------------------------------------------------------------ doing it
    @staticmethod
    def _free(folder: Path, name: str, taken: Iterable[str] = ()) -> Path:
        path, n = folder / name, 2
        stem, ext = os.path.splitext(name)
        while os.path.lexists(path) or str(path).lower() in taken:
            path, n = folder / f"{stem} ({n}){ext}", n + 1
        return path

    def _roots(self) -> list[Path]:
        return [p.resolve() for p in self.places().values()]

    def run(self, plan: Plan, now: datetime, step: Callable[[int, int], None] = lambda _i, _n: None) -> Result:
        """Move the files you said yes to. One that changed since you were asked is left alone."""
        res, pairs, made, taken, roots = Result(), [], [], set(), self._roots()
        for m in plan.moves:
            dst = self._free(m.into, m.file.path.name, taken)
            taken.add(str(dst).lower())
            pairs.append([str(m.file.path), str(dst), m.file.size])
        made = [str(g) for g, _ in plan.groups() if not g.exists()]
        # Written down before the first move, so one that's cut off halfway can still be undone.
        self._write(now, pairs, made, done=False)
        moved = []
        for i, (m, pair) in enumerate(zip(plan.moves, pairs)):
            src, dst = m.file.path, Path(pair[1])
            try:
                st = os.stat(src, follow_symlinks=False)
                if (st.st_size, st.st_mtime) != (m.file.size, m.file.mtime):
                    raise OSError("it changed")
                if not filesearch.inside(src, roots) or not filesearch.inside(m.into, roots):
                    raise OSError("outside your folders")
                m.into.mkdir(exist_ok=True)
                if os.path.lexists(dst):
                    raise OSError("that name is taken now")
                os.rename(src, dst)  # on Windows this never replaces a file and never copies to another drive
                moved.append(pair)
            except OSError as e:
                log.info("Left a file where it was: %s", type(e).__name__)
                res.failed.append(src.name)
            step(i + 1, len(plan.moves))
        res.moved = len(moved)
        self._tidy_up(made, roots)
        if moved:
            self._write(now, moved, made, done=True)
        else:
            self.forget()
        return res

    @staticmethod
    def _tidy_up(folders: list[str], roots: list[Path]) -> None:
        """Remove folders Emerus made that have nothing in them. rmdir refuses any other."""
        for d in folders:
            try:
                if filesearch.inside(Path(d), roots):
                    os.rmdir(d)
            except OSError:
                pass

    def _write(self, when: datetime, pairs: list, made: list, done: bool) -> None:
        tmp = self.note.with_suffix(".tmp")
        tmp.write_text(json.dumps({"when": when.isoformat(), "done": done, "moves": pairs, "folders": made}), encoding="utf-8")
        os.replace(tmp, self.note)

    # ---------------------------------------------------------- putting it back
    def last(self, now: datetime) -> Optional[dict]:
        try:
            d = json.loads(self.note.read_text(encoding="utf-8"))
            d["when"] = datetime.fromisoformat(d["when"])
        except (OSError, ValueError, KeyError, TypeError):
            return None
        if now - d["when"] > KEEP_UNDO:
            self.forget()
            return None
        return d

    def forget(self) -> None:
        self.note.unlink(missing_ok=True)

    def put_back(self, now: datetime) -> Optional[Result]:
        """Undo the last move. None if there's nothing to undo."""
        d = self.last(now)
        if d is None:
            return None
        res, stuck, roots = Result(), [], self._roots()
        for src, dst, size in reversed(d["moves"]):
            a, b = Path(src), Path(dst)
            try:
                if not d.get("done") and (os.path.lexists(a) or os.path.lexists(b) and os.path.getsize(b) != size):
                    continue  # Emerus was stopped before it got to this one
                if not os.path.lexists(b):
                    res.failed.append(a.name)  # you moved or deleted it since
                    continue
                if not filesearch.inside(a.parent, roots) or not filesearch.inside(b, roots):
                    raise OSError("outside your folders")
                os.rename(b, self._free(a.parent, a.name))
                res.moved += 1
            except OSError as e:
                log.info("Couldn't put a file back: %s", type(e).__name__)
                res.failed.append(a.name)
                stuck.append([src, dst, size])
        self._tidy_up(d.get("folders", []), roots)
        if stuck:
            self._write(d["when"], stuck[::-1], d.get("folders", []), done=True)
        else:
            self.forget()
        return res


# ------------------------------------------------------------ changing your mind
_ONLY = re.compile(r"\b(?:only|just)\s+(?:do\s+|move\s+|sort\s+)?(?:the\s+|my\s+)?(?P<x>.+)", re.I)
_NOT = re.compile(r"\b(?:not|except(?: for)?|leave|skip|without|don'?t (?:move|touch|sort)|keep|ignore)\s+(?:out\s+)?(?:the\s+|my\s+)?(?P<x>.+?)(?:\s+(?:alone|out|there|where (?:they are|it is)))?$", re.I)


def changed_mind(plan: Plan, said: str, now: datetime) -> Optional[Plan]:
    """"Only the pictures", "but leave the PDFs": a smaller plan. None if it isn't that."""
    for rx, keep in ((_NOT, False), (_ONLY, True)):
        m = rx.search(said)
        w = Wanted.said(m["x"] + " files") if m else None
        if w is not None and not w.everything:
            moves = [mv for mv in plan.moves if w.fits(mv.file, now) == keep]
            return Plan(moves, plan.sources, plan.how, plan.left + len(plan.moves) - len(moves))
    return None


def other_way(said: str) -> str:
    """"By month instead" -> "month"."""
    m = re.search(r"\bby\s+(?:file\s+)?(type|kind|month|date)\b", said, re.I)
    return "" if m is None else "type" if m[1].lower() in ("type", "kind") else "month"


# ---------------------------------------------------------------- telling you
def describe(plan: Plan) -> tuple[str, str]:
    """(shown, spoken) question before anything moves."""
    where = " and ".join(p.name for p in plan.sources)
    n, groups = len(plan.moves), plan.groups()
    sync = ""
    synced = lambda p: any(x.lower().startswith("onedrive") for x in p.parts)  # noqa: E731
    if any(synced(g) for g, _ in groups) and not all(map(synced, plan.sources)):
        sync = " That folder syncs with OneDrive, so they'd be uploaded there."
    if plan.how:
        parts = [f"{len(ms)} into {g.name}" for g, ms in groups]
        spoken = ", ".join(parts[:3]) + (f", and {files(sum(len(ms) for _, ms in groups[3:]))} into {len(parts) - 3} more folders"
                                         if len(parts) > 3 else "")
        stay = f" {files(plan.left)} would stay put." if plan.left else ""
        return (f"I'd sort {files(n)} in {where}: {', '.join(parts)}.{stay}{sync} Go ahead?",
                f"I'd sort {files(n)} in {where}: {spoken}.{sync} Go ahead?")
    names = [m.file.path.name for m in plan.moves[:3]]
    more = f" and {n - 3} more" if n > 3 else ""
    targets = " and ".join(dict.fromkeys(g.name for g, _ in groups))
    return (f"I'd move {files(n)} from {where} to {targets}: {', '.join(names)}{more}.{sync} Go ahead?",
            f"I'd move {files(n)} from {where} to {targets}.{sync} Go ahead?")

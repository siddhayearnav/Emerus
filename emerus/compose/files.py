"""Files you attach to an email by voice: "attach my lab report".

Only files in your search folders can be found by voice, never programs or scripts. A file from
anywhere else can only be added by you, with the Attach button. You hear the file's name before
"Should I send it?", and a file that changed after that isn't sent until you've been asked again.
"""

from __future__ import annotations

import difflib
import os
import re
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

from emerus.assistant import filesearch as fs

MOST_BYTES = 18 * 1024 * 1024  # Gmail takes 25 MB, and files grow by a third on the way
BY_VOICE = fs.SAFE_OPEN | {".zip"}
# Gmail refuses these, and nobody should get them from you by accident.
NEVER = {".exe", ".bat", ".cmd", ".com", ".msi", ".msix", ".scr", ".js", ".jse", ".vbs", ".vbe", ".wsf", ".wsh", ".ps1", ".jar", ".lnk", ".dll", ".sys",
         ".iso", ".img", ".apk", ".hta", ".reg", ".cpl", ".pif", ".chm", ".appx", ".vhd", ".url", ".scf"}
WALK = 1.5  # seconds to look for files that are newer than the search index
NUMBERS = dict(zip("one two three four five six seven eight nine ten eleven twelve".split(), map(str, range(1, 13))))
_FILLER = {"my", "the", "a", "an", "of", "for", "file", "files", "document", "doc", "called", "named", "titled", "that", "this", "our", "please", "to", "it",
           "in", "on", "from", "and", "with", "latest", "last", "newest", "recent", "most", "new", "i", "made", "saved", "took", "one"}
_LATEST = re.compile(r"\b(?:latest|newest|most recent|last)\b(?!\s+(?:week|month|year|night|\d|two|three|four|five|seven|ten|thirty))", re.I)


class FileError(Exception):
    pass


@dataclass
class File:
    path: str
    name: str
    where: str
    size: int
    mtime: float
    by_hand: bool = False  # chosen with the Attach button, so it may be outside the search folders

    @property
    def aloud(self) -> str:
        return re.sub(r"[._\-]+", " ", self.name).strip()


def _words(s: str) -> list[str]:
    s = re.sub(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Za-z])(?=\d)|(?<=\d)(?=[A-Za-z])", " ", s)  # "LabReport2" -> "Lab Report 2"
    return [NUMBERS.get(w, w) for w in re.findall(r"[^\W_]+", s.lower())]


class Files:
    def __init__(self, get: Callable[[str], object], index=None, clock: Callable[[], datetime] = lambda: datetime.now().astimezone()):
        self.get, self.index, self.clock = get, index, clock

    def _folders(self) -> list[str]:
        return [str(f) for f in self.get("search_folders") or []]

    def _file(self, path: str, roots: list[Path], by_hand: bool = False) -> Optional[File]:
        p = Path(path)
        try:
            if not p.is_file() or not by_hand and (p.suffix.lower() not in BY_VOICE or not fs.inside(p, roots)):
                return None
            st = p.stat()
        except OSError:
            return None
        return File(str(p), p.name, fs.folder_label(str(p.parent), roots) if roots else p.parent.name, st.st_size, st.st_mtime, by_hand)

    def _new(self, roots: list[Path]) -> list[str]:
        """The files there are right now. Stops after a moment in very big folders."""
        end, out = time.monotonic() + WALK, []
        for p in fs.SearchIndex._walk(roots):
            out.append(str(p))
            if time.monotonic() > end:
                break
        return out

    def find(self, said: str) -> tuple[list[File], bool]:
        """(files this can mean, sure). Not sure: ask first, even about a single one."""
        if not self.get("feature_file_search") or self.index is None:
            raise FileError("File search is off, so I can't look for files. Turn it on under Features, or click Attach on the card.")
        roots = fs.approved_roots(self._folders())
        if not roots:
            raise FileError("You haven't chosen any folders to search. Add them under Features, or click Attach on the card.")
        said = re.sub(r"\s+dot\s+(?=\w{2,4}\b)", ".", said, flags=re.I)
        q = fs.parse_query(said, self.clock())
        latest = _LATEST.search(said) is not None
        spoken = _words(said)
        kinds = {w for w in spoken if w in fs.KINDS}
        ext = {"." + w for w in spoken if "." + w in BY_VOICE}
        want = [w for w in spoken if w not in _FILLER and "." + w not in ext]
        if q.label:
            want = [w for w in want if w not in q.label.split() and w not in ("yesterday", "today", "week", "month", "days")]
        plain = [w for w in want if w not in kinds]  # "lab report pdf" -> "lab report"
        exts = q.exts | ext

        def fits(path: str) -> bool:
            e = os.path.splitext(path)[1].lower()
            return e in BY_VOICE and (not ext or e in ext)

        def pick(paths: list[str]) -> tuple[list[str], list[str]]:
            """(the whole name, all the words in the name)"""
            whole, some = [], []
            for p in paths:
                stem = _words(Path(p).stem)
                if want and "".join(stem) in ("".join(want), "".join(plain)):
                    whole.append(p)
                elif want and _all_in(want, stem) or plain and _all_in(plain, stem) and (not exts or os.path.splitext(p)[1].lower() in exts):
                    some.append(p)
            return whole, some

        def in_time(f: File) -> bool:
            return latest or (not q.since or f.mtime >= q.since.timestamp()) and (not q.until or f.mtime < q.until.timestamp())

        def real(paths: list[str]) -> list[File]:
            return sorted((f for p in dict.fromkeys(paths) if (f := self._file(p, roots)) and in_time(f)), key=lambda f: -f.mtime)

        known = [p for p in self.index.paths() if fits(p)]
        if latest or q.since:
            known = [p for p in self._new(roots) if fits(p)]
        if not plain and (latest or q.since):  # "my latest screenshot", "yesterday's pdf"
            named = [p for p in known if any(k.rstrip("s") in Path(p).stem.lower().replace(" ", "") for k in kinds)]
            of_kind = real(named) or real([p for p in known if not exts or os.path.splitext(p)[1].lower() in exts])
            return (of_kind[:1], True) if latest else (of_kind[:5], len(of_kind) == 1)
        if not want:
            return [], False
        whole, some = pick(known)
        found = real(whole) or real(some)
        if not found:
            known = [p for p in self._new(roots) if fits(p)]
            whole, some = pick(known)
            found = real(whole) or real(some)
        if found:
            return (found[:1], True) if latest else (found[:5], len(found) == 1)
        # Misheard, or words from inside the file: always asked about.
        goal = "".join(plain or want)
        close = sorted(((difflib.SequenceMatcher(None, goal, "".join(_words(Path(p).stem))).ratio(), p) for p in known), reverse=True)
        found = real([p for r, p in close[:5] if r >= 0.72])
        if not found and plain:
            found = real([h.path for h in self.index.search(q, self._folders(), limit=3)])
        return found[:3], False

    def by_hand(self, path: str) -> File:
        """You chose this one yourself with the Attach button."""
        f = self._file(path, fs.approved_roots(self._folders()), by_hand=True)
        if f is None:
            raise FileError("I can't read that file.")
        self.check(f)
        return f

    @staticmethod
    def check(f: File, others: int = 0) -> None:
        if Path(f.path).resolve().suffix.lower() in NEVER or Path(f.path).suffix.lower() in NEVER:
            raise FileError(f"{f.name} is a program or script. Gmail doesn't take those.")
        if f.size + others > MOST_BYTES:
            raise FileError(f"{f.name} is too big to email. All files together can be {MOST_BYTES // 1024 ** 2} MB.")

    def read(self, f: File) -> bytes:
        """What goes into the email: the file you were asked about, unchanged since."""
        p = Path(f.path)
        if not f.by_hand and not fs.inside(p, fs.approved_roots(self._folders())):
            raise FileError(f"{f.name} isn't in your search folders any more.")
        try:
            with open(p, "rb") as h:
                st = os.fstat(h.fileno())
                if (st.st_size, st.st_mtime) != (f.size, f.mtime):
                    f.size, f.mtime = st.st_size, st.st_mtime
                    raise FileError(f"{f.name} was changed after I attached it.")
                data = h.read(MOST_BYTES + 1)
        except OSError:
            raise FileError(f"I can't read {f.name} any more.") from None
        if len(data) != f.size:
            raise FileError(f"{f.name} was changed after I attached it.")
        return data


def _all_in(want: list[str], stem: list[str]) -> bool:
    """Is each word there? "phys notes" fits "Physics notes ch 3", but "3" isn't in "Chapter 30"."""
    return all(any(s == w or len(w) > 2 and not w.isdigit() and s.startswith(w) or len(w) > 3 and w == s + "s" for s in stem) for w in want)

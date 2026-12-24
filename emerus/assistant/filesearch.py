"""Local file and notes search (optional feature).

"Find my physics notes from last week" searches a small index of the folders
you approved (Documents and Desktop by default). The index lives in its own
file next to the Emerus database and holds, for each file: its path, name,
modified time and up to the first 100,000 characters of text for these types:
.txt .md .csv .rtf .docx .pptx .xlsx .odt, and .pdf if the optional `pypdf`
package is installed. Other files are indexed by name only.

- Only folders on your list are read. Hidden folders, AppData, .git,
  node_modules and virtual environments are skipped.
- Nothing leaves your PC. Turning the feature off, or "Delete search index" on
  the Privacy page, deletes the index file.
- Emerus opens a found file only when you ask, only if it's inside an approved
  folder, and never programs or scripts (see SAFE_OPEN).
"""

from __future__ import annotations

import logging
import os
import re
import sqlite3
import threading
import zipfile
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable, Iterable, Optional
from xml.etree import ElementTree

log = logging.getLogger("emerus.search")

TEXT_EXT = {".txt", ".md", ".markdown", ".csv", ".rtf", ".log", ".tex", ".json"}
ZIP_EXT = {".docx", ".pptx", ".xlsx", ".odt", ".odp", ".ods"}
PDF_EXT = {".pdf"}
# Files Emerus may open for you (in their default app). Never programs or scripts.
SAFE_OPEN = TEXT_EXT | ZIP_EXT | PDF_EXT | {".doc", ".ppt", ".xls", ".png", ".jpg", ".jpeg", ".gif", ".webp",
                                            ".bmp", ".heic", ".mp3", ".m4a", ".wav", ".mp4", ".mov", ".epub"}
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", "appdata", "$recycle.bin", ".cache",
             "site-packages", ".idea", ".vscode"}
MAX_CONTENT = 100_000
MAX_FILE_BYTES = 25 * 1024 * 1024
MAX_FILES = 50_000
MAX_DEPTH = 8

KINDS = {
    "notes": {".txt", ".md", ".markdown", ".docx", ".odt", ".rtf", ".doc"},
    "note": {".txt", ".md", ".markdown", ".docx", ".odt", ".rtf", ".doc"},
    "pdf": PDF_EXT, "pdfs": PDF_EXT,
    "spreadsheet": {".xlsx", ".xls", ".csv", ".ods"}, "spreadsheets": {".xlsx", ".xls", ".csv", ".ods"},
    "excel": {".xlsx", ".xls"}, "sheet": {".xlsx", ".xls", ".csv", ".ods"}, "csv": {".csv"},
    "slides": {".pptx", ".ppt", ".odp"}, "presentation": {".pptx", ".ppt", ".odp"},
    "powerpoint": {".pptx", ".ppt"}, "deck": {".pptx", ".ppt", ".odp"},
    "photo": {".png", ".jpg", ".jpeg", ".heic", ".webp"}, "photos": {".png", ".jpg", ".jpeg", ".heic", ".webp"},
    "picture": {".png", ".jpg", ".jpeg", ".heic", ".webp", ".gif", ".bmp"},
    "pictures": {".png", ".jpg", ".jpeg", ".heic", ".webp", ".gif", ".bmp"},
    "image": {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}, "images": {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"},
    "screenshot": {".png", ".jpg"}, "screenshots": {".png", ".jpg"},
    "word": {".docx", ".doc"}, "essay": {".docx", ".doc", ".odt", ".txt", ".md", ".pdf"},
}
STOP = {"my", "the", "a", "an", "of", "for", "about", "on", "in", "with", "from", "to", "file", "files",
        "document", "documents", "doc", "docs", "that", "this", "some", "any", "me", "all", "i", "is", "are",
        "was", "were", "where", "find", "search", "look", "and", "or", "it", "named", "called", "titled",
        "computer", "pc", "laptop", "folder", "stuff", "thing", "things", "wrote", "made", "saved", "put",
        "did", "do", "last", "week", "yesterday", "today", "month", "ago", "days", "recent", "recently",
        "latest", "new", "newest"}


def approved_roots(folders: Iterable[str]) -> list[Path]:
    out = []
    for f in folders or []:
        p = Path(os.path.expanduser(str(f)))
        try:
            p = p.resolve()
        except OSError:
            continue
        if p.is_dir() and p not in out:
            out.append(p)
    return out


def inside(path: Path, roots: list[Path]) -> bool:
    try:
        rp = path.resolve()
    except OSError:
        return False
    return any(rp == r or r in rp.parents for r in roots)


def can_open(path: str, folders: Iterable[str]) -> Optional[str]:
    """None if Emerus may open this file for you, else the reason it won't."""
    p = Path(path)
    if p.suffix.lower() not in SAFE_OPEN:
        return "I only open documents, pictures and media, not programs or scripts."
    if not inside(p, approved_roots(folders)):
        return "That file isn't in one of your search folders."
    if not p.is_file():
        return "That file isn't there anymore."
    return None


# --------------------------------------------------------------- extraction
def _xml_text(data: bytes) -> str:
    try:
        root = ElementTree.fromstring(data)
    except ElementTree.ParseError:
        return ""
    return " ".join(t.strip() for t in root.itertext() if t and t.strip())


def extract_text(path: Path) -> str:
    ext = path.suffix.lower()
    try:
        if path.stat().st_size > MAX_FILE_BYTES:
            return ""
        if ext in TEXT_EXT:
            with open(path, "rb") as f:
                raw = f.read(MAX_CONTENT * 2)
            for enc in ("utf-8", "utf-16", "cp1252"):
                try:
                    txt = raw.decode(enc)
                    break
                except UnicodeDecodeError:
                    continue
            else:
                txt = raw.decode("utf-8", errors="ignore")
            if ext == ".rtf":
                txt = re.sub(r"\\[a-z]+-?\d* ?|[{}]", " ", txt)
            return txt[:MAX_CONTENT]
        if ext in ZIP_EXT:
            parts: list[str] = []
            with zipfile.ZipFile(path) as z:
                names = z.namelist()
                if ext == ".docx":
                    wanted = [n for n in names if n == "word/document.xml"]
                elif ext == ".pptx":
                    wanted = sorted(n for n in names if re.fullmatch(r"ppt/slides/slide\d+\.xml", n))
                elif ext == ".xlsx":
                    wanted = [n for n in names if n == "xl/sharedStrings.xml"]
                else:
                    wanted = [n for n in names if n == "content.xml"]
                total = 0
                for n in wanted:
                    info = z.getinfo(n)
                    if info.file_size > MAX_FILE_BYTES:  # zip bomb guard
                        continue
                    parts.append(_xml_text(z.read(n)))
                    total += len(parts[-1])
                    if total > MAX_CONTENT:
                        break
            return " ".join(parts)[:MAX_CONTENT]
        if ext in PDF_EXT:
            try:
                from pypdf import PdfReader  # optional
            except ImportError:
                return ""
            reader = PdfReader(str(path))
            out = []
            for page in reader.pages[:50]:
                out.append(page.extract_text() or "")
                if sum(map(len, out)) > MAX_CONTENT:
                    break
            return " ".join(out)[:MAX_CONTENT]
    except Exception as e:  # unreadable, locked, corrupt: index by name only
        log.debug("Couldn't read %s: %s", path, e)
    return ""


# -------------------------------------------------------------------- query
@dataclass
class Query:
    terms: list[str]
    exts: set[str]
    since: Optional[datetime] = None
    until: Optional[datetime] = None
    label: str = ""  # "from last week"


def parse_query(text: str, now: datetime) -> Query:
    low = text.lower()
    day0 = now.replace(hour=0, minute=0, second=0, microsecond=0)
    since = until = None
    label = ""
    if re.search(r"\byesterday\b", low):
        since, until, label = day0 - timedelta(days=1), day0, "from yesterday"
    elif re.search(r"\btoday\b", low):
        since, label = day0, "from today"
    elif re.search(r"\blast week\b", low):
        monday = day0 - timedelta(days=now.weekday())
        since, until, label = monday - timedelta(days=7), monday, "from last week"
    elif re.search(r"\bthis week\b", low):
        since, label = day0 - timedelta(days=now.weekday()), "from this week"
    elif re.search(r"\blast month\b", low):
        first = day0.replace(day=1)
        prev = (first - timedelta(days=1)).replace(day=1)
        since, until, label = prev, first, "from last month"
    elif re.search(r"\bthis month\b", low):
        since, label = day0.replace(day=1), "from this month"
    elif m := re.search(r"\b(?:past|last) (\d+|two|three|four|five|seven|ten|thirty) days\b", low):
        n = {"two": 2, "three": 3, "four": 4, "five": 5, "seven": 7, "ten": 10, "thirty": 30}.get(m.group(1))
        n = n or int(m.group(1))
        since, label = now - timedelta(days=n), f"from the past {n} days"
    elif re.search(r"\b(recent|recently|latest|newest)\b", low):
        since, label = now - timedelta(days=14), "from the past two weeks"
    words = re.findall(r"[a-z0-9][a-z0-9'_-]*", low)
    exts: set[str] = set()
    terms = []
    for w in words:
        if w in KINDS:
            exts |= KINDS[w]
            continue
        if w in STOP or w.isdigit() and len(w) < 2:
            continue
        terms.append(w.strip("'"))
    return Query(terms[:8], exts, since, until, label)


@dataclass
class Hit:
    path: str
    name: str
    folder: str
    mtime: datetime


# -------------------------------------------------------------------- index
class SearchIndex:
    def __init__(self, path: Path | str):
        self.path = str(path)
        self._lock = threading.RLock()
        self._conn: Optional[sqlite3.Connection] = None
        self.fts = True
        self.building = False
        self.last_built: Optional[datetime] = None
        self.count = 0
        self._cancel = False

    def _db(self) -> sqlite3.Connection:
        if self._conn is None:
            c = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
            c.execute("PRAGMA secure_delete=ON")
            c.execute("CREATE TABLE IF NOT EXISTS files (path TEXT PRIMARY KEY, name TEXT, folder TEXT, "
                      "ext TEXT, mtime REAL, size INTEGER)")
            try:
                c.execute("CREATE VIRTUAL TABLE IF NOT EXISTS ftext USING fts5(path UNINDEXED, name, content, "
                          "tokenize='unicode61 remove_diacritics 2')")
            except sqlite3.OperationalError:
                self.fts = False  # SQLite without FTS5: search names only
                c.execute("CREATE TABLE IF NOT EXISTS ftext (path TEXT PRIMARY KEY, name TEXT, content TEXT)")
            self._conn = c
        return self._conn

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None

    def delete(self) -> None:
        """Remove the whole index from disk."""
        with self._lock:
            self._cancel = True  # stop an update that's running
            self.close()
            for suffix in ("", "-wal", "-shm", "-journal"):
                try:
                    os.remove(self.path + suffix)
                except FileNotFoundError:
                    pass
            self.count = 0
            self.last_built = None

    @staticmethod
    def _walk(roots: list[Path]) -> Iterable[Path]:
        seen = 0
        for root in roots:
            base_depth = len(root.parts)
            for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
                dp = Path(dirpath)
                dirnames[:] = [d for d in dirnames if not d.startswith((".", "~", "$"))
                               and d.lower() not in SKIP_DIRS and len(dp.parts) - base_depth < MAX_DEPTH]
                for fn in filenames:
                    if fn.startswith(("~$", ".")) or fn.lower() in ("desktop.ini", "thumbs.db"):
                        continue
                    seen += 1
                    if seen > MAX_FILES:
                        return
                    yield dp / fn

    def update(self, folders: Iterable[str], stop: Callable[[], bool] = lambda: False) -> int:
        """Add new and changed files, drop deleted ones. Returns how many were (re)read."""
        roots = approved_roots(folders)
        changed = 0
        self.building = True
        with self._lock:
            self._cancel = False
        try:
            with self._lock:
                c = self._db()
                known = {r[0]: r[1] for r in c.execute("SELECT path, mtime FROM files").fetchall()}
            present = set()
            for p in self._walk(roots):
                if stop():
                    return changed
                sp = str(p)
                try:
                    st = p.stat()
                except OSError:
                    continue
                present.add(sp)
                if known.get(sp) == st.st_mtime:
                    continue
                content = extract_text(p)
                with self._lock:
                    if self._cancel:
                        return changed
                    c.execute("INSERT OR REPLACE INTO files(path, name, folder, ext, mtime, size) VALUES(?,?,?,?,?,?)",
                              (sp, p.name, str(p.parent), p.suffix.lower(), st.st_mtime, st.st_size))
                    c.execute("DELETE FROM ftext WHERE path=?", (sp,))
                    c.execute("INSERT INTO ftext(path, name, content) VALUES(?,?,?)",
                              (sp, re.sub(r"[_\-.]+", " ", p.stem), content))
                changed += 1
            with self._lock:
                if self._cancel:
                    return changed
                for sp in set(known) - present:
                    c.execute("DELETE FROM files WHERE path=?", (sp,))
                    c.execute("DELETE FROM ftext WHERE path=?", (sp,))
                self.count = c.execute("SELECT COUNT(*) FROM files").fetchone()[0]
            self.last_built = datetime.now().astimezone()
            return changed
        finally:
            self.building = False

    def exists(self) -> bool:
        return os.path.exists(self.path)

    def paths(self) -> list[str]:
        """Every file in the index, for matching by name."""
        if not self.exists() and self._conn is None:
            return []
        with self._lock:
            return [r[0] for r in self._db().execute("SELECT path FROM files").fetchall()]

    def search(self, q: Query, folders: Iterable[str], limit: int = 5) -> list[Hit]:
        roots = approved_roots(folders)
        if not self.exists() and self._conn is None:
            return []
        with self._lock:
            c = self._db()
            params: list = []
            where = []
            if q.exts:
                where.append(f"f.ext IN ({','.join('?' * len(q.exts))})")
                params += sorted(q.exts)
            if q.since:
                where.append("f.mtime >= ?")
                params.append(q.since.timestamp())
            if q.until:
                where.append("f.mtime < ?")
                params.append(q.until.timestamp())
            terms = [re.sub(r"[^\w]", "", t) for t in q.terms]
            terms = [t for t in terms if t]
            if terms and self.fts:
                match = " ".join(f'"{t}"*' for t in terms)
                sql = ("SELECT f.path, f.name, f.folder, f.mtime FROM ftext JOIN files f ON f.path = ftext.path "
                       "WHERE ftext MATCH ? " + "".join(f" AND {w}" for w in where) +
                       " ORDER BY bm25(ftext, 0.0, 8.0, 1.0) LIMIT ?")
                rows = c.execute(sql, [match] + params + [limit * 4]).fetchall()
            elif terms:
                like = " AND ".join("(f.name LIKE ? OR t.content LIKE ?)" for _ in terms)
                lp = [x for t in terms for x in (f"%{t}%", f"%{t}%")]
                sql = ("SELECT f.path, f.name, f.folder, f.mtime FROM files f JOIN ftext t ON t.path = f.path WHERE "
                       + like + "".join(f" AND {w}" for w in where) + " ORDER BY f.mtime DESC LIMIT ?")
                rows = c.execute(sql, lp + params + [limit * 4]).fetchall()
            elif where:
                sql = "SELECT f.path, f.name, f.folder, f.mtime FROM files f WHERE " + " AND ".join(where) + \
                      " ORDER BY f.mtime DESC LIMIT ?"
                rows = c.execute(sql, params + [limit * 4]).fetchall()
            else:
                rows = []
        out = []
        for path, name, folder, mtime in rows:
            if not inside(Path(path), roots):  # folder was removed from the list since indexing
                continue
            out.append(Hit(path, name, folder, datetime.fromtimestamp(mtime).astimezone()))
            if len(out) >= limit:
                break
        return out


def folder_label(folder: str, roots: list[Path]) -> str:
    p = Path(folder)
    for r in roots:
        try:
            rel = p.resolve().relative_to(r)
        except (ValueError, OSError):
            continue
        return r.name if str(rel) == "." else f"{r.name}\\{rel}" if os.sep == "\\" else f"{r.name}/{rel}"
    return p.name


def when_label(dt: datetime, now: datetime) -> str:
    days = (now.date() - dt.date()).days
    if days <= 0:
        return "today"
    if days == 1:
        return "yesterday"
    if days < 7:
        return dt.strftime("%A")
    return f"{dt.strftime('%b')} {dt.day}"


def open_file(path: str, reveal: bool = False) -> None:
    """Open a file in its default app, or show it in File Explorer. Callers check can_open() first."""
    import subprocess
    import sys

    if sys.platform == "win32":
        if reveal:
            subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
        else:
            os.startfile(path)  # type: ignore[attr-defined]
    else:  # used only for development on other systems
        subprocess.Popen(["xdg-open", os.path.dirname(path) if reveal else path])

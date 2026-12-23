"""Brings settings and reminders over from the folders Emerus used before.

Emerus used to keep its data in %LOCALAPPDATA%\\Emerus. Windows quietly redirects that
folder for programs started from inside a packaged (Microsoft Store style) app such as
the Claude desktop app, so there could be two separate copies: the normal one and a
private one. Switches turned on in one copy looked "off" whenever Emerus used the other.

The data folder is now directly under your user folder (see emerus/paths.py), which is
not redirected. Each old copy is merged in once. The old files are only read, never
changed or deleted.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

from emerus.storage.db import Database

log = logging.getLogger("emerus")

MARKER = "merged_old_data"  # meta row: the old databases already merged
# What was going on at that moment, not a choice worth bringing back.
TRANSIENT = {"dnd_until", "lockin_until", "lockin_started", "pomodoro_owns_lockin", "pomodoro_state"}
SAME_ROW = {"reminders": ("text", "due_at"), "deadlines": ("title", "due_at"),
            "focus_sessions": ("kind", "started_at")}
OLD_FILES = ("my_commands.json", "plugins", "plugin-data")


def _is_switch(key: str) -> bool:
    return key.startswith(("feature_", "widget_"))


def _read(db_file: Path) -> tuple[dict[str, str], dict[str, list[dict]]]:
    """Read an old database through a temporary copy, so the original isn't touched."""
    with tempfile.TemporaryDirectory(prefix="emerus-") as tmp:
        copy = Path(tmp) / "old.db"
        shutil.copyfile(db_file, copy)
        wal = Path(f"{db_file}-wal")  # recent changes that aren't in the main file yet
        # When redirected, the -wal can belong to the other copy. Never mix the two.
        if wal.exists() and wal.resolve().parent == db_file.resolve().parent:
            shutil.copyfile(wal, f"{copy}-wal")
        with closing(sqlite3.connect(copy)) as c:
            c.row_factory = sqlite3.Row
            have = {r["name"] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            settings = {}
            if "settings" in have:
                settings = {r["key"]: r["value"] for r in c.execute("SELECT key, value FROM settings")}
            rows = {}
            for table in SAME_ROW:
                if table in have:
                    where = "" if table == "focus_sessions" else " WHERE status='pending'"
                    rows[table] = [dict(r) for r in c.execute(f"SELECT * FROM {table}{where}")]
            return settings, rows


def _merge(c: sqlite3.Connection, settings: dict[str, str], rows: dict[str, list[dict]], first: bool) -> None:
    for key, value in settings.items():
        if key in TRANSIENT:
            continue
        c.execute("INSERT OR IGNORE INTO settings(key, value) VALUES(?, ?)", (key, value))
        # The copies disagree: a switch you turned on in either one stays on.
        if first and _is_switch(key) and json.loads(value) is True:
            c.execute("UPDATE settings SET value=? WHERE key=?", (value, key))
    for table, items in rows.items():
        cols = {r["name"] for r in c.execute(f"PRAGMA table_info({table})")} - {"id"}
        a, b = SAME_ROW[table]
        for item in items:
            if c.execute(f"SELECT 1 FROM {table} WHERE {a}=? AND {b}=?", (item[a], item[b])).fetchone():
                continue
            names = [n for n in item if n in cols]
            c.execute(f"INSERT INTO {table}({', '.join(names)}) VALUES({', '.join('?' * len(names))})",
                      [item[n] for n in names])


def _copy_files(old: Path, new: Path) -> None:
    """Your own commands and plugins. Anything already in the new folder is kept."""
    for name in OLD_FILES:
        src = old / name
        files = [src] if src.is_file() else (p for p in src.rglob("*") if p.is_file())
        for f in files:
            dst = new / f.relative_to(old)
            if not dst.exists():
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(f, dst)


def merge_old_data(db: Database, old_dirs: list[Path]) -> int:
    """Merge every old copy that hasn't been merged yet. Returns how many were merged."""
    c = db._conn
    with db._lock:
        row = c.execute("SELECT value FROM meta WHERE key=?", (MARKER,)).fetchone()
        done = json.loads(row["value"]) if row else []
        first = not done and not db.all_settings()
        merged = 0
        for old in old_dirs:
            db_file = old / "emerus.db"
            try:
                if not db_file.is_file():
                    continue
                real = os.path.normcase(db_file.resolve())  # where Windows really keeps it
                if real in done:
                    continue
                settings, rows = _read(db_file)
                _copy_files(old, Path(db.path).parent)
                c.execute("BEGIN IMMEDIATE")
                try:
                    _merge(c, settings, rows, first)
                    c.execute("INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)",
                              (MARKER, json.dumps(done + [real])))
                    c.execute("COMMIT")
                except BaseException:
                    c.execute("ROLLBACK")
                    raise
                done.append(real)
                merged += 1
            except (OSError, sqlite3.Error, ValueError) as e:  # try again at the next start
                log.warning("Couldn't bring over old data from %s: %s", old, e)
        return merged

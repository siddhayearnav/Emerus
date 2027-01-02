"""SQLite storage for what Emerus keeps: settings, reminders and the daily checklist.

Schema
------
settings(key TEXT PRIMARY KEY, value TEXT)          -- JSON-encoded values
reminders(id INTEGER PRIMARY KEY, text TEXT, due_at TEXT, status TEXT,
          created_at TEXT, fired_at TEXT, repeat TEXT)      -- repeat: "" or a rule
                                                            -- like "weekdays"
deadlines(id INTEGER PRIMARY KEY, title TEXT, due_at TEXT, status TEXT,
          alerts_sent TEXT, created_at TEXT)                -- optional feature
focus_sessions(id INTEGER PRIMARY KEY, kind TEXT, started_at TEXT,
          ended_at TEXT, minutes INTEGER)                   -- optional: pomodoro and
                                                            -- lock-in time, for stats
checklist_tasks(id INTEGER PRIMARY KEY, title TEXT, created_at TEXT,
          is_active INTEGER)                                -- 0: removed, its days are kept
checklist_done(task_id INTEGER, date TEXT, is_completed INTEGER,
          completed_at TEXT)                                -- one row per task and day. No row: not done,
                                                            -- so every day starts unchecked by itself

No audio, transcripts or conversation history are ever written here.
The deadlines table stays empty unless you turn it on and use it.
The file lives on this computer only (see emerus/paths.py).
"""

from __future__ import annotations

import json
import sqlite3
import threading
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Optional

SCHEMA_VERSION = 4

# Focus sessions older than this are removed (they only feed the weekly stats).
FOCUS_RETENTION = timedelta(days=120)

# Reminders that already fired are removed after this long, so the database
# holds only what is still useful.
FIRED_RETENTION = timedelta(days=1)


def now_local() -> datetime:
    return datetime.now().astimezone()


@dataclass(frozen=True)
class Deadline:
    id: int
    title: str
    due_at: datetime
    status: str  # pending | done
    alerts_sent: frozenset[str]  # labels of alerts already given, e.g. {"3d", "1d"}
    created_at: datetime


@dataclass(frozen=True)
class Reminder:
    id: int
    text: str
    due_at: datetime
    status: str  # pending | fired | cancelled
    created_at: datetime
    fired_at: Optional[datetime]
    repeat: str = ""  # "" = once; otherwise a rule from emerus.assistant.recurrence


@dataclass(frozen=True)
class FocusSession:
    id: int
    kind: str  # "pomodoro" | "lockin"
    started_at: datetime
    ended_at: datetime
    minutes: int


@dataclass(frozen=True)
class ChecklistTask:
    id: int
    title: str
    done: bool  # on the day that was asked about


class Database:
    def __init__(self, path: Path | str):
        self.path = str(path)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        # Overwrite deleted content so removed reminders don't linger in free pages.
        self._conn.execute("PRAGMA secure_delete=ON")
        self._migrate()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def _migrate(self) -> None:
        with self._lock:
            c = self._conn
            c.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)")
            c.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
            c.execute(
                """CREATE TABLE IF NOT EXISTS reminders (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    text TEXT NOT NULL,
                    due_at TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    created_at TEXT NOT NULL,
                    fired_at TEXT
                )"""
            )
            c.execute("CREATE INDEX IF NOT EXISTS idx_rem_due ON reminders(status, due_at)")
            c.execute(
                """CREATE TABLE IF NOT EXISTS deadlines (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL,
                    due_at TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    alerts_sent TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                )"""
            )
            cols = {r["name"] for r in c.execute("PRAGMA table_info(reminders)").fetchall()}
            if "repeat" not in cols:
                c.execute("ALTER TABLE reminders ADD COLUMN repeat TEXT NOT NULL DEFAULT ''")
            c.execute(
                """CREATE TABLE IF NOT EXISTS focus_sessions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    kind TEXT NOT NULL,
                    started_at TEXT NOT NULL,
                    ended_at TEXT NOT NULL,
                    minutes INTEGER NOT NULL
                )"""
            )
            c.execute(
                """CREATE TABLE IF NOT EXISTS checklist_tasks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    is_active INTEGER NOT NULL DEFAULT 1
                )"""
            )
            c.execute(
                """CREATE TABLE IF NOT EXISTS checklist_done (
                    task_id INTEGER NOT NULL,
                    date TEXT NOT NULL,
                    is_completed INTEGER NOT NULL,
                    completed_at TEXT,
                    PRIMARY KEY (task_id, date)
                )"""
            )
            c.execute(
                "INSERT OR REPLACE INTO meta(key, value) VALUES('schema_version', ?)",
                (str(SCHEMA_VERSION),),
            )

    # ---------------------------------------------------------------- settings
    def get_setting(self, key: str, default: Any = None) -> Any:
        with self._lock:
            row = self._conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        if row is None:
            return default
        try:
            return json.loads(row["value"])
        except json.JSONDecodeError:
            return default

    def set_setting(self, key: str, value: Any) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO settings(key, value) VALUES(?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, json.dumps(value)),
            )

    def all_settings(self) -> dict[str, Any]:
        with self._lock:
            rows = self._conn.execute("SELECT key, value FROM settings").fetchall()
        out = {}
        for r in rows:
            try:
                out[r["key"]] = json.loads(r["value"])
            except json.JSONDecodeError:  # skip a damaged one, like get_setting does
                continue
        return out

    # --------------------------------------------------------------- reminders
    @staticmethod
    def _row(r: sqlite3.Row) -> Reminder:
        return Reminder(
            id=r["id"],
            text=r["text"],
            due_at=datetime.fromisoformat(r["due_at"]),
            status=r["status"],
            created_at=datetime.fromisoformat(r["created_at"]),
            fired_at=datetime.fromisoformat(r["fired_at"]) if r["fired_at"] else None,
            repeat=r["repeat"] or "",
        )

    def add_reminder(self, text: str, due_at: datetime, repeat: str = "") -> Reminder:
        if due_at.tzinfo is None:
            raise ValueError("due_at must be timezone-aware")
        created = now_local()
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO reminders(text, due_at, status, created_at, repeat) VALUES(?, ?, 'pending', ?, ?)",
                (text, due_at.isoformat(), created.isoformat(), repeat or ""),
            )
            rid = cur.lastrowid
            row = self._conn.execute("SELECT * FROM reminders WHERE id=?", (rid,)).fetchone()
        return self._row(row)

    def get_reminder(self, rid: int) -> Optional[Reminder]:
        with self._lock:
            row = self._conn.execute("SELECT * FROM reminders WHERE id=?", (rid,)).fetchone()
        return self._row(row) if row else None

    def pending_reminders(self) -> list[Reminder]:
        with self._lock:
            rows = self._conn.execute("SELECT * FROM reminders WHERE status='pending'").fetchall()
        return sorted((self._row(r) for r in rows), key=lambda r: r.due_at)

    def reminders_between(self, start: datetime, end: datetime) -> list[Reminder]:
        return [r for r in self.pending_reminders() if start <= r.due_at < end]

    def due_reminders(self, at: Optional[datetime] = None) -> list[Reminder]:
        at = at or now_local()
        return [r for r in self.pending_reminders() if r.due_at <= at]

    def completed_reminders(self) -> list[Reminder]:
        """Reminders that went off, newest first. They're removed after FIRED_RETENTION."""
        with self._lock:
            rows = self._conn.execute("SELECT * FROM reminders WHERE status='fired'").fetchall()
        return sorted((self._row(r) for r in rows), key=lambda r: r.due_at, reverse=True)

    def mark_fired(self, rid: int) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE reminders SET status='fired', fired_at=? WHERE id=? AND status='pending'",
                (now_local().isoformat(), rid),
            )

    def reschedule_reminder(self, rid: int, due_at: datetime) -> Optional[Reminder]:
        """Move a pending reminder (used by "move that to 5pm", snooze and repeating reminders)."""
        if due_at.tzinfo is None:
            raise ValueError("due_at must be timezone-aware")
        with self._lock:
            self._conn.execute(
                "UPDATE reminders SET due_at=?, status='pending', fired_at=NULL WHERE id=?",
                (due_at.isoformat(), rid),
            )
        return self.get_reminder(rid)

    def rename_reminder(self, rid: int, text: str) -> None:
        with self._lock:
            self._conn.execute("UPDATE reminders SET text=? WHERE id=?", (text, rid))

    def set_reminder_repeat(self, rid: int, rule: str) -> None:
        with self._lock:
            self._conn.execute("UPDATE reminders SET repeat=? WHERE id=?", (rule, rid))

    def delete_reminder(self, rid: int) -> bool:
        with self._lock:
            cur = self._conn.execute("DELETE FROM reminders WHERE id=?", (rid,))
        return cur.rowcount > 0

    def delete_all_reminders(self) -> int:
        with self._lock:
            cur = self._conn.execute("DELETE FROM reminders")
            self._conn.execute("VACUUM")
        return cur.rowcount

    def purge_old(self, at: Optional[datetime] = None) -> int:
        cutoff = (at or now_local()) - FIRED_RETENTION
        removed = 0
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, fired_at FROM reminders WHERE status IN ('fired','cancelled')"
            ).fetchall()
            for r in rows:
                fired = datetime.fromisoformat(r["fired_at"]) if r["fired_at"] else None
                if fired is None or fired < cutoff:
                    self._conn.execute("DELETE FROM reminders WHERE id=?", (r["id"],))
                    removed += 1
        return removed

    # --------------------------------------------------------------- deadlines
    @staticmethod
    def _drow(r: sqlite3.Row) -> Deadline:
        sent = frozenset(x for x in (r["alerts_sent"] or "").split(",") if x)
        return Deadline(
            id=r["id"],
            title=r["title"],
            due_at=datetime.fromisoformat(r["due_at"]),
            status=r["status"],
            alerts_sent=sent,
            created_at=datetime.fromisoformat(r["created_at"]),
        )

    def add_deadline(self, title: str, due_at: datetime, alerts_sent: frozenset[str] = frozenset()) -> Deadline:
        if due_at.tzinfo is None:
            raise ValueError("due_at must be timezone-aware")
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO deadlines(title, due_at, status, alerts_sent, created_at) VALUES(?, ?, 'pending', ?, ?)",
                (title, due_at.isoformat(), ",".join(sorted(alerts_sent)), now_local().isoformat()),
            )
            row = self._conn.execute("SELECT * FROM deadlines WHERE id=?", (cur.lastrowid,)).fetchone()
        return self._drow(row)

    def pending_deadlines(self) -> list[Deadline]:
        with self._lock:
            rows = self._conn.execute("SELECT * FROM deadlines WHERE status='pending'").fetchall()
        return sorted((self._drow(r) for r in rows), key=lambda d: d.due_at)

    def completed_deadlines(self) -> list[Deadline]:
        """Deadlines that have passed, newest first. They're removed after FIRED_RETENTION."""
        with self._lock:
            rows = self._conn.execute("SELECT * FROM deadlines WHERE status='done'").fetchall()
        return sorted((self._drow(r) for r in rows), key=lambda d: d.due_at, reverse=True)

    def mark_deadline_alert(self, did: int, label: str, done: bool = False) -> None:
        with self._lock:
            row = self._conn.execute("SELECT alerts_sent FROM deadlines WHERE id=?", (did,)).fetchone()
            if row is None:
                return
            sent = {x for x in (row["alerts_sent"] or "").split(",") if x} | {label}
            self._conn.execute(
                "UPDATE deadlines SET alerts_sent=?, status=? WHERE id=?",
                (",".join(sorted(sent)), "done" if done else "pending", did),
            )

    def get_deadline(self, did: int) -> Optional[Deadline]:
        with self._lock:
            row = self._conn.execute("SELECT * FROM deadlines WHERE id=?", (did,)).fetchone()
        return self._drow(row) if row else None

    def reschedule_deadline(self, did: int, due_at: datetime, alerts_sent: frozenset[str] = frozenset()) -> Optional[Deadline]:
        if due_at.tzinfo is None:
            raise ValueError("due_at must be timezone-aware")
        with self._lock:
            self._conn.execute(
                "UPDATE deadlines SET due_at=?, alerts_sent=?, status='pending' WHERE id=?",
                (due_at.isoformat(), ",".join(sorted(alerts_sent)), did),
            )
        return self.get_deadline(did)

    def rename_deadline(self, did: int, title: str) -> None:
        with self._lock:
            self._conn.execute("UPDATE deadlines SET title=? WHERE id=?", (title, did))

    def delete_deadline(self, did: int) -> bool:
        with self._lock:
            cur = self._conn.execute("DELETE FROM deadlines WHERE id=?", (did,))
        return cur.rowcount > 0

    def delete_all_deadlines(self) -> int:
        with self._lock:
            cur = self._conn.execute("DELETE FROM deadlines")
            self._conn.execute("VACUUM")
        return cur.rowcount

    def purge_old_deadlines(self, at: Optional[datetime] = None) -> int:
        cutoff = (at or now_local()) - FIRED_RETENTION
        removed = 0
        with self._lock:
            for r in self._conn.execute("SELECT id, due_at, status FROM deadlines").fetchall():
                if r["status"] == "done" and datetime.fromisoformat(r["due_at"]) < cutoff:
                    self._conn.execute("DELETE FROM deadlines WHERE id=?", (r["id"],))
                    removed += 1
        return removed

    # ----------------------------------------------------------- focus stats
    def add_focus_session(self, kind: str, started_at: datetime, ended_at: datetime) -> Optional[FocusSession]:
        minutes = int(round((ended_at - started_at).total_seconds() / 60))
        if minutes < 1:
            return None
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO focus_sessions(kind, started_at, ended_at, minutes) VALUES(?, ?, ?, ?)",
                (kind, started_at.isoformat(), ended_at.isoformat(), minutes),
            )
            row = self._conn.execute("SELECT * FROM focus_sessions WHERE id=?", (cur.lastrowid,)).fetchone()
        return self._frow(row)

    @staticmethod
    def _frow(r: sqlite3.Row) -> FocusSession:
        return FocusSession(r["id"], r["kind"], datetime.fromisoformat(r["started_at"]),
                            datetime.fromisoformat(r["ended_at"]), int(r["minutes"]))

    def focus_sessions_between(self, start: datetime, end: datetime) -> list[FocusSession]:
        with self._lock:
            rows = self._conn.execute("SELECT * FROM focus_sessions").fetchall()
        out = [self._frow(r) for r in rows]
        return sorted((f for f in out if start <= f.started_at < end), key=lambda f: f.started_at)

    def delete_all_focus_sessions(self) -> int:
        with self._lock:
            cur = self._conn.execute("DELETE FROM focus_sessions")
            self._conn.execute("VACUUM")
        return cur.rowcount

    def purge_old_focus(self, at: Optional[datetime] = None) -> int:
        cutoff = (at or now_local()) - FOCUS_RETENTION
        removed = 0
        with self._lock:
            for r in self._conn.execute("SELECT id, started_at FROM focus_sessions").fetchall():
                if datetime.fromisoformat(r["started_at"]) < cutoff:
                    self._conn.execute("DELETE FROM focus_sessions WHERE id=?", (r["id"],))
                    removed += 1
        return removed

    # ------------------------------------------------------- daily checklist
    def checklist(self, day: date) -> list[ChecklistTask]:
        """Every task, oldest first, and whether it was done on that day."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT t.id, t.title, COALESCE(d.is_completed, 0) AS done FROM checklist_tasks t "
                "LEFT JOIN checklist_done d ON d.task_id=t.id AND d.date=? WHERE t.is_active=1 ORDER BY t.id",
                (day.isoformat(),),
            ).fetchall()
        return [ChecklistTask(r["id"], r["title"], bool(r["done"])) for r in rows]

    @staticmethod
    def checklist_key(title: str) -> str:
        """Two tasks with the same key count as the same task."""
        return " ".join(title.casefold().split()).strip(" .!?")

    def _checklist_has(self, title: str, but: int = 0) -> bool:
        same = self.checklist_key
        rows = self._conn.execute("SELECT id, title FROM checklist_tasks WHERE is_active=1").fetchall()
        return any(same(r["title"]) == same(title) and r["id"] != but for r in rows)

    def add_checklist_task(self, title: str) -> Optional[ChecklistTask]:
        """None if there's already a task with this name."""
        with self._lock:
            if self._checklist_has(title):
                return None
            cur = self._conn.execute("INSERT INTO checklist_tasks(title, created_at) VALUES(?, ?)", (title, now_local().isoformat()))
        return ChecklistTask(cur.lastrowid, title, False)

    def rename_checklist_task(self, tid: int, title: str) -> bool:
        """False if another task has this name."""
        with self._lock:
            if self._checklist_has(title, but=tid):
                return False
            return self._conn.execute("UPDATE checklist_tasks SET title=? WHERE id=?", (title, tid)).rowcount > 0

    def rename_checklist_tasks(self, titles: dict[int, str], removing: frozenset[int] = frozenset()) -> bool:
        """All of them at once, so two can swap names. False, and nothing changed, if two would end up the same.
        `removing` are about to be removed, so their names are free."""
        if not titles:
            return True
        with self._lock:
            rows = self._conn.execute("SELECT id, title FROM checklist_tasks WHERE is_active=1").fetchall()
            after = [self.checklist_key(titles.get(r["id"], r["title"])) for r in rows if r["id"] not in removing]
            if len(set(after)) < len(after):
                return False
            self._conn.executemany("UPDATE checklist_tasks SET title=? WHERE id=?", [(t, i) for i, t in titles.items()])
        return True

    def remove_checklist_task(self, tid: int) -> bool:
        """Takes it off the list. The days it was done stay saved."""
        with self._lock:
            return self._conn.execute("UPDATE checklist_tasks SET is_active=0 WHERE id=? AND is_active=1", (tid,)).rowcount > 0

    def set_checklist_done(self, tid: int, day: date, done: bool) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT OR REPLACE INTO checklist_done(task_id, date, is_completed, completed_at) VALUES(?, ?, ?, ?)",
                (tid, day.isoformat(), int(done), now_local().isoformat() if done else None),
            )

    def delete_all_checklist(self) -> int:
        """Every task and every past day, for good."""
        with self._lock:
            n = self._conn.execute("SELECT COUNT(*) FROM checklist_tasks WHERE is_active=1").fetchone()[0]
            self._conn.execute("DELETE FROM checklist_done")
            self._conn.execute("DELETE FROM checklist_tasks")
            self._conn.execute("VACUUM")
        return n

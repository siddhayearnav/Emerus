"""Pomodoro timer and focus stats (optional feature).

A pomodoro run is a few work rounds with short breaks between them (and a long
break after every 4th round). Its state is one small dict in the settings, so
a timer keeps going if Emerus restarts. Each finished work round is saved as a
focus session (start, end, minutes) for the weekly stats. Lock-in sessions you
start yourself are saved the same way. Nothing else is recorded: no window
titles, no app usage, no websites.

Pure logic only: the app's scheduler calls tick() every few seconds and does
the notifications and lock-in UI.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Callable, Optional

from emerus.storage.db import Database

Get = Callable[[str], object]
Set = Callable[[str, object], None]

PHASE_NAMES = {"work": "Focus", "short": "Short break", "long": "Long break"}


def _clock(dt: datetime) -> str:
    return dt.strftime("%I:%M %p").lstrip("0")


def fmt_minutes(m: int) -> str:
    m = int(round(m))
    if m < 60:
        return f"{m} minute{'s' if m != 1 else ''}"
    h, r = divmod(m, 60)
    hs = f"{h} hour{'s' if h != 1 else ''}"
    return hs if r == 0 else f"{hs} {r} minute{'s' if r != 1 else ''}"


def state(get: Get) -> dict:
    s = get("pomodoro_state") or {}
    return dict(s) if isinstance(s, dict) and s.get("phase") else {}


def active(get: Get) -> bool:
    return bool(get("feature_pomodoro")) and bool(state(get))


def ends_at(st: dict) -> Optional[datetime]:
    try:
        return datetime.fromisoformat(st["ends"])
    except (KeyError, ValueError, TypeError):
        return None


def start(get: Get, set_: Set, now: datetime, work: Optional[int] = None, rounds: Optional[int] = None) -> dict:
    w = int(work or get("pomodoro_work") or 25)
    st = {
        "phase": "work",
        "round": 1,
        "rounds": int(rounds or get("pomodoro_rounds") or 4),
        "work": w,
        "short": int(get("pomodoro_short") or 5),
        "long": int(get("pomodoro_long") or 15),
        "started": now.replace(microsecond=0).isoformat(),
        "ends": (now + timedelta(minutes=w)).replace(microsecond=0).isoformat(),
    }
    set_("pomodoro_state", st)
    return st


def stop(get: Get, set_: Set, db: Optional[Database], now: datetime) -> int:
    """End the run. A work round in progress counts if it lasted at least a minute."""
    st = state(get)
    set_("pomodoro_state", {})
    if not st or st.get("phase") != "work" or db is None:
        return 0
    started = datetime.fromisoformat(st["started"])
    end = min(now, ends_at(st) or now)
    s = db.add_focus_session("pomodoro", started, end)
    return s.minutes if s else 0


@dataclass
class Event:
    message: str
    lockin_until: Optional[datetime] = None  # start lock-in until this time
    unlock: bool = False  # end a lock-in the pomodoro started
    finished: bool = False
    phase: str = ""


def _next_phase(st: dict, at: datetime) -> dict:
    st = dict(st)
    if st["phase"] == "work":
        st["phase"] = "long" if st["round"] % 4 == 0 else "short"
        minutes = st[st["phase"]]
    else:
        st["phase"] = "work"
        st["round"] += 1
        minutes = st["work"]
    st["started"] = at.replace(microsecond=0).isoformat()
    st["ends"] = (at + timedelta(minutes=minutes)).replace(microsecond=0).isoformat()
    return st


def tick(get: Get, set_: Set, db: Database, now: datetime) -> list[Event]:
    """Move through every phase that has ended. Several can pass if the PC slept."""
    if not get("feature_pomodoro"):
        if state(get):
            set_("pomodoro_state", {})
        return []
    st = state(get)
    events: list[Event] = []
    guard = 0
    while st and (e := ends_at(st)) is not None and e <= now and guard < 50:
        guard += 1
        if st["phase"] == "work":
            db.add_focus_session("pomodoro", datetime.fromisoformat(st["started"]), e)
            if st["round"] >= st["rounds"]:
                total = st["round"] * st["work"]
                set_("pomodoro_state", {})
                events.append(Event(f"Pomodoro done: {st['round']} round{'s' if st['round'] != 1 else ''}, "
                                    f"{fmt_minutes(total)} of focus. Nice work.", unlock=True, finished=True))
                return events
            st = _next_phase(st, e)
            kind = "long break" if st["phase"] == "long" else "break"
            events.append(Event(f"Round {st['round']} done. Take a {st[st['phase']]} minute {kind}, "
                                f"until {_clock(ends_at(st))}.", unlock=True, phase=st["phase"]))
        else:
            st = _next_phase(st, e)
            events.append(Event(f"Break's over. Round {st['round']} of {st['rounds']}: focus until "
                                f"{_clock(ends_at(st))}.", lockin_until=ends_at(st), phase="work"))
    if events:
        set_("pomodoro_state", st)
    # Only the newest event matters for lock-in; older ones are just messages.
    return events


def skip(get: Get, set_: Set, db: Database, now: datetime) -> Optional[Event]:
    """Skip to the next phase now (e.g. "skip the break")."""
    st = state(get)
    if not st:
        return None
    st["ends"] = now.replace(microsecond=0).isoformat()
    set_("pomodoro_state", st)
    ev = tick(get, set_, db, now)
    return ev[-1] if ev else None


def status_text(get: Get, now: datetime) -> str:
    st = state(get)
    if not st:
        return "No pomodoro is running. Say start a pomodoro."
    e = ends_at(st)
    left = max(0, round(((e - now).total_seconds() if e else 0) / 60))
    name = PHASE_NAMES.get(st["phase"], st["phase"]).lower()
    return (f"Round {st['round']} of {st['rounds']}, {name}: {fmt_minutes(left)} left, "
            f"until {_clock(e)}." if e else "A pomodoro is running.")


def short_status(get: Get, now: datetime) -> str:
    st = state(get)
    e = ends_at(st) if st else None
    if not st or e is None:
        return ""
    secs = max(0, int((e - now).total_seconds()))
    return f"{PHASE_NAMES.get(st['phase'], '')} {secs // 60}:{secs % 60:02d} · round {st['round']}/{st['rounds']}"


# ------------------------------------------------------------------- stats
@dataclass
class WeekStats:
    start: datetime
    per_day: list[int] = field(default_factory=lambda: [0] * 7)  # minutes, Monday first
    sessions: int = 0
    pomodoros: int = 0

    @property
    def total(self) -> int:
        return sum(self.per_day)


def week_start(now: datetime, weeks_back: int = 0) -> datetime:
    monday = now.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=now.weekday())
    return monday - timedelta(weeks=weeks_back)


def week_stats(db: Database, now: datetime, weeks_back: int = 0) -> WeekStats:
    start = week_start(now, weeks_back)
    ws = WeekStats(start)
    for f in db.focus_sessions_between(start, start + timedelta(days=7)):
        ws.per_day[(f.started_at.date() - start.date()).days] += f.minutes
        ws.sessions += 1
        ws.pomodoros += f.kind == "pomodoro"
    return ws


def report_text(db: Database, now: datetime, weeks_back: int = 0) -> str:
    ws = week_stats(db, now, weeks_back)
    prev = week_stats(db, now, weeks_back + 1)
    label = "This week" if weeks_back == 0 else "Last week"
    if ws.total == 0:
        return f"{label} you haven't logged any focus time yet. Start a pomodoro or lock in to track it."
    best = max(range(7), key=lambda i: ws.per_day[i])
    parts = [f"{label} you focused for {fmt_minutes(ws.total)} over {ws.sessions} session"
             f"{'s' if ws.sessions != 1 else ''}"]
    if ws.pomodoros:
        parts[0] += f", including {ws.pomodoros} pomodoro{'s' if ws.pomodoros != 1 else ''}"
    parts[0] += "."
    parts.append(f"Best day: {(ws.start + timedelta(days=best)).strftime('%A')} with {fmt_minutes(ws.per_day[best])}.")
    diff = ws.total - prev.total
    if prev.total and diff:
        parts.append(f"That's {fmt_minutes(abs(diff))} {'more' if diff > 0 else 'less'} than the week before.")
    elif prev.total:
        parts.append("Same as the week before.")
    return " ".join(parts)


def today_text(db: Database, now: datetime) -> str:
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    items = db.focus_sessions_between(start, start + timedelta(days=1))
    total = sum(f.minutes for f in items)
    if not total:
        return "No focus time logged today yet."
    return f"Today you've focused for {fmt_minutes(total)} over {len(items)} session{'s' if len(items) != 1 else ''}."


def weekly_report_due(get: Get, now: datetime) -> bool:
    """Once a week: Monday from 9 AM (or later that week if Emerus wasn't running)."""
    if not get("feature_pomodoro") or not get("focus_weekly_report"):
        return False
    this_week = week_start(now).date().isoformat()
    if get("focus_report_last") == this_week:
        return False
    return now.weekday() > 0 or now.hour >= 9


# --------------------------------------------------- lock-in sessions you start
def lockin_started(set_: Set, now: datetime) -> None:
    set_("lockin_started", now.replace(microsecond=0).isoformat())


def lockin_ended(get: Get, set_: Set, db: Database, now: datetime, until: str = "") -> int:
    """Save a finished lock-in as focus time. `until` is the old lockin_until value."""
    started = str(get("lockin_started") or "")
    set_("lockin_started", "")
    if not started:
        return 0
    try:
        start_dt = datetime.fromisoformat(started)
    except ValueError:
        return 0
    end = now
    if until and until != "on":
        try:
            end = min(now, datetime.fromisoformat(until))
        except ValueError:
            pass
    end = min(end, start_dt + timedelta(hours=12))  # cap: a forgotten lock-in isn't 3 days of focus
    s = db.add_focus_session("lockin", start_dt, end)
    return s.minutes if s else 0

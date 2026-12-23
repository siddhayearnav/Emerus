"""Optional features: the deadline tracker and the daily brief.

Both are off by default and can be switched on or off at any time in
Emerus > Features. Turning one off stops its alerts and voice commands;
any deadlines you saved stay in the local database until you delete them.
"""

from __future__ import annotations

from datetime import datetime, time, timedelta
from typing import Callable, Optional

from emerus.assistant.timeparse import describe
from emerus.calendar.talk import say_all
from emerus.storage.db import Database, Deadline

ALERT_OFFSETS: dict[str, timedelta] = {
    "7d": timedelta(days=7),
    "3d": timedelta(days=3),
    "1d": timedelta(days=1),
    "2h": timedelta(hours=2),
    "1h": timedelta(hours=1),
}
ALERT_LABELS = {"7d": "1 week", "3d": "3 days", "1d": "1 day", "2h": "2 hours", "1h": "1 hour"}


def initial_alerts_sent(due: datetime, now: datetime, labels: list[str]) -> frozenset[str]:
    """Alerts whose time has already passed when the deadline is created are skipped."""
    return frozenset(lb for lb in labels if lb in ALERT_OFFSETS and due - ALERT_OFFSETS[lb] <= now)


def _left(d: Deadline, now: datetime) -> str:
    secs = (d.due_at - now).total_seconds()
    if secs <= 0:
        return "is due now"
    hours = secs / 3600
    if hours < 1.5:
        return f"is due in {max(1, round(secs / 60))} minutes"
    if hours < 36:
        return f"is due in {round(hours)} hours"
    return f"is due in {round(hours / 24)} days"


def due_deadline_alerts(db: Database, now: datetime, labels: list[str]) -> list[tuple[Deadline, str, str]]:
    """Return (deadline, label, message) for every alert that should fire now."""
    out = []
    for d in db.pending_deadlines():
        if d.due_at <= now:
            out.append((d, "due", f"Deadline: {d.title} is due now ({describe(d.due_at, now)})."))
            continue
        fire = [lb for lb in labels if lb in ALERT_OFFSETS and lb not in d.alerts_sent
                and d.due_at - ALERT_OFFSETS[lb] <= now]
        if fire:
            # Several may be due at once (e.g. after the PC was off): send one message.
            out.append((d, ",".join(fire), f"Deadline: {d.title} {_left(d, now)}, {describe(d.due_at, now)}."))
    return out


def parse_brief_time(value: str) -> time:
    try:
        h, m = (int(x) for x in str(value).split(":", 1))
        return time(h, m)
    except Exception:
        return time(8, 0)


def brief_is_due(get: Callable[[str], object], now: datetime) -> bool:
    """True once per day, from the brief time until 4 hours after it."""
    if not get("feature_daily_brief"):
        return False
    if get("daily_brief_last") == now.date().isoformat():
        return False
    t = parse_brief_time(str(get("daily_brief_time")))
    start = now.replace(hour=t.hour, minute=t.minute, second=0, microsecond=0)
    return start <= now < start + timedelta(hours=4)


def brief_text(db: Database, now: datetime, include_deadlines: bool, events: Optional[list] = None) -> str:
    part = "morning" if now.hour < 12 else ("afternoon" if now.hour < 18 else "evening")
    lines = [f"Good {part}. It's {now.strftime('%A, %B')} {now.day}."]
    end_today = now.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
    rems = db.reminders_between(now - timedelta(minutes=1), end_today)
    if rems:
        items = "; ".join(f"{r.text} at {r.due_at.strftime('%I:%M %p').lstrip('0')}" for r in rems[:6])
        lines.append(f"You have {len(rems)} reminder{'s' if len(rems) != 1 else ''} today: {items}.")
    else:
        lines.append("No reminders today.")
    if events is not None:  # a linked calendar
        lines.append(say_all(events, now, "on your calendar today") if events else "Nothing on your calendar today.")
    if include_deadlines:
        week = [d for d in db.pending_deadlines() if d.due_at < now + timedelta(days=7)]
        if week:
            items = "; ".join(f"{d.title}, {describe(d.due_at, now)}" for d in week[:6])
            lines.append(f"Deadlines this week: {items}.")
        else:
            lines.append("No deadlines in the next 7 days.")
    return " ".join(lines)


# ------------------------------------------------------------ do not disturb
URGENT_LABELS = {"2h", "1h", "due"}


def dnd_active(get, now: datetime) -> bool:
    """True while do not disturb is on (and hasn't reached its end time)."""
    if not get("feature_dnd"):
        return False
    until = str(get("dnd_until") or "")
    if not until:
        return False
    if until == "on":
        return True
    try:
        return now < datetime.fromisoformat(until)
    except ValueError:
        return False


def dnd_status(get, now: datetime) -> str:
    if not dnd_active(get, now):
        return ""
    until = str(get("dnd_until"))
    if until == "on":
        return "Do not disturb is on"
    end = datetime.fromisoformat(until)
    t = end.strftime("%I:%M %p").lstrip("0")
    return f"Do not disturb until {t}" + ("" if end.date() == now.date() else f" on {end.strftime('%a')}")


def is_urgent_alert(label: str) -> bool:
    return any(lb in URGENT_LABELS for lb in label.split(","))


# ---------------------------------------------------------------- lock-in mode
def lockin_active(get, now: datetime) -> bool:
    """Lock-in (focus) mode: works like do not disturb, plus optional site and music blocks."""
    if not get("feature_lockin"):
        return False
    until = str(get("lockin_until") or "")
    if not until:
        return False
    if until == "on":
        return True
    try:
        return now < datetime.fromisoformat(until)
    except ValueError:
        return False


def lockin_status(get, now: datetime) -> str:
    if not lockin_active(get, now):
        return ""
    until = str(get("lockin_until"))
    if until == "on":
        return "Locked in"
    end = datetime.fromisoformat(until)
    return f"Locked in until {end.strftime('%I:%M %p').lstrip('0')}"


def holding_alerts(get, now: datetime) -> bool:
    """True while reminders and alerts should wait (do not disturb or lock-in)."""
    return dnd_active(get, now) or lockin_active(get, now)

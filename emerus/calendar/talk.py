"""Understanding calendar requests, and putting events into words."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Optional

from emerus.assistant.actions import Intent
from emerus.assistant.timeparse import WHEN_RE
from emerus.calendar.events import Event

_KIND = r"(?:events?|meetings?|appointments?)"
_CAL = r"(?:(?:my|the|our)\s+)?(?:google\s+)?calendar"
_NOT_MINE = re.compile(r"\b(?:reminders?|alarms?|timers?|deadlines?|routines?|pomodoros?|screenshots?|songs?|playlists?)\b", re.I)


def match(t: str) -> Optional[Intent]:
    low = t.lower()
    # ---- adding, which Emerus can't do: the engine says so
    adds = re.match(r"^(?:add|put|create|make|set(?: up)?|schedule|book|save|stick|pencil(?: in)?|mark|new)\b", low)
    if adds and (re.search(rf"\b(?:to|on|in|into)\s+{_CAL}\b", low)
                 or not _NOT_MINE.search(low) and re.search(rf"\b{_KIND}\b", low)):
        return Intent("calendar_add")

    # ---- reading
    asks = re.match(r"^(?:what|which|when(?:'s| is) my|show|tell|read|list|check|is there|are there|do i|have i|any|open up my|how many|my next)\b", low)
    names_it = re.search(rf"\bcalendar\b|\b{_KIND}\b", low)
    if asks and names_it and not _NOT_MINE.search(low):
        if re.search(rf"\bnext\s+{_KIND}\b", low) or re.match(r"when(?:'s| is) my\b", low):
            return Intent("calendar_list", {"range": "next"})
        if re.search(r"\b(?:this|the|my)\s+week\b|\bnext (?:7|seven|few) days\b|\bupcoming\b|\bcoming up\b", low):
            return Intent("calendar_list", {"range": "week"})
        spans = [x.group(0).strip() for x in WHEN_RE.finditer(t)]
        if spans and [x.lower() for x in spans] != ["today"]:
            return Intent("calendar_list", {"when_text": " ".join(spans)})
        return Intent("calendar_list", {"range": "today"})
    return None


# ------------------------------------------------------------------ in words
def clock(t: datetime) -> str:
    return t.strftime("%I:%M %p").lstrip("0").replace(":00 ", " ")


def day_name(d, now: datetime) -> str:
    n = (d - now.date()).days
    if n in (0, 1):
        return ("today", "tomorrow")[n]
    if 1 < n < 7:
        return f"{d:%A}"
    return f"{d:%A, %B} {d.day}"


def say(ev: Event, now: datetime, day: bool = False) -> str:
    on = f" {day_name(ev.start.date(), now)}" if day else ""
    if ev.all_day:
        return f"{ev.title}{on}, all day"
    if ev.start <= now < ev.end:
        return f"{ev.title}, on now until {clock(ev.end)}"
    return f"{ev.title}{on} at {clock(ev.start)}"


def say_all(events: list[Event], now: datetime, label: str, day: bool = False) -> str:
    if not events:
        return f"Nothing on your calendar {label}."
    more = f"; and {len(events) - 6} more" if len(events) > 6 else ""
    n = f"{len(events)} event{'' if len(events) == 1 else 's'}"
    return f"You have {n} {label}: " + "; ".join(say(e, now, day) for e in events[:6]) + more + "."

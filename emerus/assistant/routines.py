"""Routines (optional feature): one phrase runs several steps.

A routine is a name plus a short list of steps, each written the way you'd say
it ("open VS Code", "lock in for 50 minutes", "play lofi"). Saying the name
("start work mode", "run work mode", or just "work mode") runs the steps in
order. A routine can also run on a schedule ("weekdays at 8:30").

Safety:
- Steps are understood with the built-in phrases (and approved plugins) only,
  never the language model, so a routine always does the same thing.
- Steps can't delete anything, start dictation, or run another routine.
- Each step goes through the same action validator as anything you say, so a
  routine can't do anything you couldn't do by voice.

Stored in the settings as a list of
    {"name": "work mode", "steps": ["open vs code", ...], "time": "08:30", "days": "weekdays", "last_run": ""}
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Callable, Optional

from emerus.assistant import recurrence, rules

MAX_ROUTINES = 20
MAX_STEPS = 10
NOT_IN_ROUTINES = {"sort_files", "move_files", "files_back", "delete_reminder", "delete_deadline", "run_routine", "list_routines", "start_dictation",
                   "compose_mail", "compose_message", "compose_resume", "followup_move", "followup_cancel", "unknown", "chat", "choose"}
TRIGGER = re.compile(
    r"^(?:(?:start|run|begin|do|activate|launch|trigger|kick off|time for|let'?s do|switch to|go into|enter)\s+)?"
    r"(?:my\s+|the\s+)?(?P<name>.+?)(?:\s+routine)?(?:\s+(?:now|time))?$",
    re.I,
)


def clean_name(name: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s'-]", " ", name or "")).strip().lower()[:40]


def load(value) -> list[dict]:
    out = []
    for r in value or []:
        if not isinstance(r, dict):
            continue
        name = clean_name(str(r.get("name", "")))
        steps = [str(s).strip()[:120] for s in (r.get("steps") or []) if str(s).strip()][:MAX_STEPS]
        if not name or not steps:
            continue
        days = str(r.get("days") or "")
        out.append({
            "name": name,
            "steps": steps,
            "time": str(r.get("time") or ""),
            "days": days if recurrence.is_valid(days) else "",
            "last_run": str(r.get("last_run") or ""),
        })
    return out[:MAX_ROUTINES]


def check_step(step: str, plugin_match: Callable[[str], object] = lambda _t: None) -> Optional[str]:
    """Return an error message, or None if the step is fine."""
    intent = rules.match(step)
    if intent is None:
        parts = [rules.match(p) for p in re.split(r"\s+(?:and then|then|and)\s+|,\s+", step)]
        if len(parts) > 1 and all(p is not None and p.action not in NOT_IN_ROUTINES for p in parts):
            return None  # "open Spotify and play lofi"
        if plugin_match(rules.normalize(step)):
            return None
        return f"“{step}” isn't one of Emerus's built-in phrases."
    if intent.action in NOT_IN_ROUTINES:
        return f"“{step}” can't be used in a routine."
    return None


def validate(name: str, steps: list[str], existing: list[dict], time_text: str = "", days: str = "",
             plugin_match: Callable[[str], object] = lambda _t: None) -> Optional[str]:
    n = clean_name(name)
    if not n:
        return "Give the routine a name, like work mode."
    if len(n.split()) > 5:
        return "Keep the name to five words or fewer."
    if rules.match(n) is not None and rules.match(n).action not in ("open_app", "music_play"):
        return f"“{n}” already means something to Emerus. Pick another name."
    if any(r["name"] == n for r in existing):
        return f"You already have a routine called {n}."
    if len(existing) >= MAX_ROUTINES:
        return f"You can have up to {MAX_ROUTINES} routines."
    steps = [s.strip() for s in steps if s.strip()]
    if not steps:
        return "Add at least one step."
    if len(steps) > MAX_STEPS:
        return f"A routine can have up to {MAX_STEPS} steps."
    for s in steps:
        err = check_step(s, plugin_match)
        if err:
            return err
    if time_text and not re.fullmatch(r"\d{2}:\d{2}", time_text):
        return "That time doesn't look right."
    if time_text and not recurrence.is_valid(days):
        return "Choose which days it should run."
    return None


def find(text: str, routines: list[dict]) -> Optional[dict]:
    """Which routine does this request ask for, if any?"""
    if not routines:
        return None
    low = clean_name(rules.normalize(text))
    by_name = {r["name"]: r for r in routines}
    if low in by_name:
        return by_name[low]
    m = TRIGGER.match(low)
    if m:
        name = clean_name(m.group("name"))
        if name in by_name:
            return by_name[name]
        for suffix in (" mode",):
            if name + suffix in by_name:
                return by_name[name + suffix]
    return None


def due(routines: list[dict], now: datetime) -> list[dict]:
    """Scheduled routines whose time has come today (within the hour) and haven't run yet."""
    out = []
    for r in routines:
        if not r["time"] or not r["days"]:
            continue
        if now.weekday() not in recurrence.rule_days(r["days"]):
            continue
        if r["last_run"] == now.date().isoformat():
            continue
        try:
            h, m = (int(x) for x in r["time"].split(":"))
        except ValueError:
            continue
        start = now.replace(hour=h, minute=m, second=0, microsecond=0)
        if start <= now < start + timedelta(hours=1):
            out.append(r)
    return out


def describe(r: dict) -> str:
    sched = ""
    if r.get("time") and r.get("days"):
        h, m = (int(x) for x in r["time"].split(":"))
        t = datetime(2000, 1, 1, h, m).strftime("%I:%M %p").lstrip("0")
        sched = f" · runs {recurrence.describe_rule(r['days'])} at {t}"
    return ", then ".join(r["steps"]) + sched

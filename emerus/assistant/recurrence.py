"""Repeating reminders: "every weekday at 8", "every Monday and Thursday at 6 pm".

A rule is a short string stored with the reminder:

    "daily"            every day
    "weekdays"         Monday to Friday
    "weekends"         Saturday and Sunday
    "days:0,3"         on those weekdays (0 = Monday ... 6 = Sunday)

The reminder row always holds the *next* time it should go off. When it fires,
the scheduler moves it to the following occurrence instead of marking it done,
so deleting the reminder stops the whole series.
"""

from __future__ import annotations

import re
from datetime import datetime, time, timedelta
from typing import Optional

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
_WD = r"(?:mon(?:day)?|tue(?:s|sday)?|wed(?:nesday)?|thu(?:rs|rsday)?|fri(?:day)?|sat(?:urday)?|sun(?:day)?)s?"

# Matches the repeat words inside a sentence, so they can be cut out of the reminder text.
REPEAT_RE = re.compile(
    rf"\b(?:(?:every|each)\s+(?:single\s+)?(?:day|morning|afternoon|evening|night|weekday|weekdays|week\s?day|"
    rf"weekend|weekends|week|{_WD}(?:\s*(?:,|and|&|,\s*and)\s*{_WD})*)"
    rf"|daily|(?:on\s+)?weekdays|(?:on\s+)?weekends|on\s+{_WD}s(?:\s*(?:,|and|&)\s*{_WD})*)\b",
    re.IGNORECASE,
)


def _wd_index(token: str) -> int:
    t = token.lower().rstrip("s") if len(token) > 3 else token.lower()
    for i, name in enumerate(WEEKDAYS):
        if name.startswith(t[:3]):
            return i
    raise ValueError(token)


def parse_rule(text: str, now: Optional[datetime] = None) -> Optional[str]:
    """Return a rule string for the repeat words in text, or None if there are none."""
    m = REPEAT_RE.search(text or "")
    if not m:
        return None
    phrase = m.group(0).lower()
    if re.search(r"week\s?days?\b", phrase) and "weekend" not in phrase:
        return "weekdays"
    if "weekend" in phrase:
        return "weekends"
    if re.search(r"\b(day|daily|morning|afternoon|evening|night)\b", phrase):
        return "daily"
    if re.search(r"\bweek\b", phrase):
        # "every week": same weekday as today (or as the day they named elsewhere).
        day = (now or datetime.now()).weekday()
        return f"days:{day}"
    days = sorted({_wd_index(tok) for tok in re.findall(_WD, phrase, re.IGNORECASE)})
    if not days:
        return None
    if days == [0, 1, 2, 3, 4]:
        return "weekdays"
    if days == [5, 6]:
        return "weekends"
    if days == list(range(7)):
        return "daily"
    return "days:" + ",".join(str(d) for d in days)


def strip_rule(text: str) -> str:
    out = REPEAT_RE.sub(" ", text or "")
    return re.sub(r"\s+", " ", out).strip(" ,.")


def rule_days(rule: str) -> set[int]:
    if rule == "daily":
        return set(range(7))
    if rule == "weekdays":
        return {0, 1, 2, 3, 4}
    if rule == "weekends":
        return {5, 6}
    if rule.startswith("days:"):
        try:
            days = {int(x) for x in rule[5:].split(",") if x != ""}
        except ValueError:
            return set()
        return {d for d in days if 0 <= d <= 6}
    return set()


def is_valid(rule: str) -> bool:
    return bool(rule_days(rule))


def next_occurrence(rule: str, at: time, after: datetime) -> Optional[datetime]:
    """The first time on a matching day, strictly after `after`."""
    days = rule_days(rule)
    if not days:
        return None
    for i in range(0, 8):
        d = after.date() + timedelta(days=i)
        if d.weekday() not in days:
            continue
        cand = datetime.combine(d, at, after.tzinfo)
        if cand > after:
            return cand
    return None


def describe_rule(rule: str) -> str:
    if rule == "daily":
        return "every day"
    if rule == "weekdays":
        return "every weekday"
    if rule == "weekends":
        return "every weekend day"
    days = sorted(rule_days(rule))
    if not days:
        return ""
    names = [WEEKDAYS[d].capitalize() for d in days]
    if len(names) == 1:
        return f"every {names[0]}"
    return "every " + ", ".join(names[:-1]) + " and " + names[-1]

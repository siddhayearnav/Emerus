"""Deterministic date/time understanding for reminders.

The language model never decides *when* a reminder fires. It may extract the
spoken time phrase ("tomorrow at 9"), but this module turns that phrase into a
datetime, and it refuses to guess:

- "9" with no AM/PM and no hint like "morning" or "tonight"  -> ask AM or PM
- a date with no time ("tomorrow")                           -> ask what time
- a time that already passed today with no date              -> ask which day
- anything in the past                                       -> ask again

Partial answers can be merged, so "tomorrow at 9" + "AM" resolves correctly.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from typing import Optional

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
MONTHS = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3, "apr": 4, "april": 4,
    "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7, "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9, "oct": 10, "october": 10, "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}
NUMBER_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
    "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "fifteen": 15, "twenty": 20,
    "thirty": 30, "forty": 40, "forty five": 45, "forty-five": 45, "an": 1, "a": 1, "half an": 0.5,
}
PART_OF_DAY = {"morning": "am", "afternoon": "pm", "evening": "pm", "tonight": "pm", "night": "pm"}

_MONTH_RE = "|".join(sorted(MONTHS, key=len, reverse=True))
_WD_RE = "|".join(WEEKDAYS)
_NUMW_RE = "|".join(sorted((re.escape(k) for k in NUMBER_WORDS), key=len, reverse=True))

# Patterns that mark time expressions inside a sentence. Used both for parsing and
# for cutting the time phrase out of the reminder text.
WHEN_PATTERNS = [
    rf"\bin\s+(?:\d+(?:\.\d+)?|{_NUMW_RE})\s+(?:seconds?|minutes?|mins?|hours?|hrs?|days?|weeks?)\b",
    r"\bin\s+half\s+an\s+hour\b",
    r"\bday\s+after\s+tomorrow\b",
    r"\b(?:today|tomorrow|tonight)(?:\s+(?:morning|afternoon|evening|night))?\b",
    r"\bthis\s+(?:morning|afternoon|evening)\b",
    r"\b(?:in\s+the\s+)(?:morning|afternoon|evening)\b",
    r"\bat\s+night\b",
    rf"\b(?:on\s+)?(?:next\s+|this\s+)?(?:{_WD_RE})(?:\s+(?:morning|afternoon|evening|night))?\b",
    rf"\b(?:on\s+)?(?:{_MONTH_RE})\.?\s+\d{{1,2}}(?:st|nd|rd|th)?\b",
    rf"\b(?:on\s+)?(?:the\s+)?\d{{1,2}}(?:st|nd|rd|th)?\s+(?:of\s+)?(?:{_MONTH_RE})\b",
    r"\b(?:at\s+)?(?:noon|midday|midnight)\b",
    r"\b(?:at|by|around)\s+\d{1,2}(?::\d{2})?(?:\s*(?:a\.?m\.?|p\.?m\.?))?(?:\s+o'?clock)?\b",
    r"\b\d{1,2}(?::\d{2})?\s*(?:a\.?m\.?|p\.?m\.?)",
    r"\b\d{1,2}:\d{2}\b",
    rf"\b(?:at\s+)(?:{_NUMW_RE})(?:\s+(?:a\.?m\.?|p\.?m\.?))?(?:\s+o'?clock)?\b",
]
WHEN_RE = re.compile("|".join(f"(?:{p})" for p in WHEN_PATTERNS), re.IGNORECASE)


@dataclass(frozen=True)
class When:
    """What we understood so far. None = not said."""

    day: Optional[date] = None
    hour: Optional[int] = None  # 0-23 if 24h/meridiem known, else 1-12
    minute: Optional[int] = None
    meridiem: Optional[str] = None  # "am" | "pm"
    delta: Optional[timedelta] = None  # "in 20 minutes"
    part_of_day: Optional[str] = None  # morning/afternoon/evening/night
    no_such_day: bool = False  # "February 30"

    def merged(self, other: "When") -> "When":
        """Fill fields we don't have from a follow-up answer."""
        out = self
        for f in ("day", "hour", "minute", "meridiem", "delta", "part_of_day"):
            if getattr(out, f) is None and getattr(other, f) is not None:
                out = replace(out, **{f: getattr(other, f)})
        return out

    @property
    def empty(self) -> bool:
        return all(getattr(self, f) is None for f in ("day", "hour", "minute", "meridiem", "delta", "part_of_day"))


@dataclass(frozen=True)
class Resolution:
    when: When
    dt: Optional[datetime] = None
    question: Optional[str] = None  # follow-up to ask if dt is None
    missing: Optional[str] = None  # "time" | "ampm" | "day" | "past"


def _num(token: str) -> Optional[float]:
    token = token.lower().strip()
    if token in NUMBER_WORDS:
        return NUMBER_WORDS[token]
    try:
        return float(token)
    except ValueError:
        return None


def _next_weekday(today: date, wd: int, force_next: bool) -> date:
    days = (wd - today.weekday()) % 7
    if days == 0 or force_next:
        days = days or 7
    return today + timedelta(days=days)


def _next_date(today: date, month: int, dom: int) -> Optional[date]:
    """The next time this date comes round. February 29 can be years away; February 30 never comes."""
    for year in range(today.year, today.year + 9):
        try:
            d = date(year, month, dom)
        except ValueError:
            continue
        if d >= today:
            return d
    return None


# ---- times with minutes, as the speech model writes them
_ONES = ["one", "two", "three", "four", "five", "six", "seven", "eight", "nine"]
_TEENS = ["ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen"]
_TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50}
_VALUE = {**{w: i for i, w in enumerate(_ONES + _TEENS, 1)}, **_TENS}
_D = rf"(?:[1-9]|{'|'.join(_ONES)})"
_CLOCK_H = r"(?:1[0-2]|0?[1-9]|" + "|".join(_ONES + _TEENS[:3]) + ")"
_GAP = r"[\s,.:-]+"
_MERIDIEM = r"(?:\s*(?P<ap>[ap])\.?\s?m\b\.?)"
# "1-0-3", "1 03", "one oh three": the zero makes it a time and nothing else
_WITH_ZERO = rf"(?P<h>{_CLOCK_H})(?:{_GAP}(?:0|zero|oh|o'?)(?:{_GAP})?(?P<m1>{_D}))"
_TOGETHER = r"(?P<h>1[0-2]|0?[1-9])(?P<m2>[0-5]\d)"  # "103", "1032"
# "10 32", "ten thirty two": could also be two separate numbers
_APART = rf"(?P<h>{_CLOCK_H})[\s-]+(?P<m3>[1-5]\d|(?:{'|'.join(_TENS)})(?:[\s-]+(?:{'|'.join(_ONES)}))?|{'|'.join(_TEENS)})"
_LONE_DIGIT = rf"(?P<h>{_CLOCK_H})\s+(?P<m1>{_D})"  # "at 1 3 pm": the "oh" went missing
_BEFORE = r"(?P<pre>^\s*|\b(?:at|for|by|around|to|until|till|before|after|today|tomorrow|tonight|remind me)\s+)"
# Without "am" or "pm", a number is only a time in a sentence about times, and only if nothing is being counted.
_ABOUT_TIME = re.compile(r"\b(?:remind(?:er)?|alarm|wake|get me up|deadline|due|until|till)\b|^(?:move|push|change|reschedule|shift|bump|switch|make) (?:it|that) ", re.I)
_THEN = (rf"(?=\s*(?:[.,!?]*\s*$|[.,!?]\s|(?:to|today|tomorrow|tonight|this|next|on|in the|every|each|about|that|and|please|{_WD_RE})\b))")
_AT = r"(?P<pre>\b(?:at|for|by|around|to|until|till)\s+)"
_WITH_AMPM = [re.compile(p + _MERIDIEM, re.I) for p in (
    rf"(?P<pre>)(?<![\w:.$-]){_WITH_ZERO}", rf"(?P<pre>)(?<![\w:.$-]){_TOGETHER}", _BEFORE + _APART, rf"(?P<pre>\bat\s+){_LONE_DIGIT}")]
_NO_AMPM = [re.compile(_AT + p + _THEN, re.I) for p in (_WITH_ZERO, _TOGETHER, _APART)]
_ALONE = [re.compile(rf"(?P<pre>^\s*){p}(?=[\s.!?]*$)", re.I) for p in (_WITH_ZERO, _TOGETHER, _APART)]


def _small(words: str) -> int:
    return sum(int(w) if w.isdigit() else _VALUE[w] for w in re.split(r"[\s-]+", words.lower()))


def _as_clock(m: re.Match) -> str:
    g = m.groupdict()
    minute = _small(g.get("m1") or g.get("m2") or g.get("m3"))
    ap = f" {g['ap'].lower()}m" if g.get("ap") else ""
    return f"{m['pre']}{_small(m['h'])}:{minute:02d}{ap}"


# "PM" as the speech model writes it: "1BM", "1B10", "3D him", "4 p him", "330BHEM". Only after a number that can be a time.
_AS_PM = r"\s?-?(?:[bdtv]\.?\s?[mn]\b\.?|[pbdv]\s?(?:him|hem|10)\b|bhem\b|b\.?\s?den\b|(?:be|beat|bit)\s(?:him|in)\b|begin\b)"
_CLOCK = r"(?:1[0-2]|[1-9])(?:[:. -]?[0-5]\d)?"
_WORD_H = "|".join(_ONES + _TEENS[:3])
_TIME_WORD = r"(?:at|for|by|around|till|until|from|today|tomorrow|tonight|reminder|remind me|alarm|day)"
_MISHEARD_PM = re.compile(rf"(?P<pre>\b{_TIME_WORD},?\s+)(?P<h>{_CLOCK}|{_WORD_H}){_AS_PM}", re.I)
_MISHEARD_PM_ALONE = re.compile(rf"^(?P<pre>\s*(?:(?:today|tomorrow|tonight)[\s,]+)?)(?P<h>{_CLOCK}|{_WORD_H}){_AS_PM}(?P<post>[\s,]+(?:today|tomorrow|tonight))?[\s.!?]*$", re.I)
_WORD_PM = re.compile(rf"(?P<pre>\b{_TIME_WORD}\s+|^\s*)(?P<h>{_WORD_H})\s+(?P<ap>[ap])\.?\s?m\b", re.I)
# An answer to "What time?" and nothing else: "2 PM" comes out as "To be him".
_WHOLE = [(re.compile(rf"^\s*(?P<d>(?:today|tomorrow|tonight)[\s,]+)?(?:{p})[\s.!?]*$", re.I), h) for p, h in (
    (r"(?:won|on)(?:'t)? (?:be|beat) him|on b\.?n", 1), (r"(?:to|too|do) (?:be|beat) him", 2), (r"freebie him|priya m|creepy den", 3),
    (r"forgive him|for (?:be|beat) him", 4), (r"live b\.?m", 5), (r"(?:it|they|hey|ate)(?:'s)? (?:be|beat|b\.?m)(?: him)?", 8))]


def _heard_pm(text: str, alone: bool) -> str:
    text = re.sub(r"(?<=\d)\s?([ap])\s(?=m\b)", r" \1", text, flags=re.I)  # "2p M"
    text = re.sub(r"\bo\s?clock\b", "o'clock", text, flags=re.I)
    text = re.sub(r"(?<=\d)\s*o'clock (?=[ap]\.?m\b)", " ", text, flags=re.I)
    text = re.sub(rf"(\b{_TIME_WORD}\s+)(?:ap[mn]|hbm)\b", r"\g<1>8 pm", text, flags=re.I)  # "at APM"
    text = re.sub(rf"(\b{_TIME_WORD}\s+[1-9])0 ?p?\.?m\b", r"\1 pm", text, flags=re.I)  # "at 40 M"
    text = _MISHEARD_PM.sub(lambda m: f"{m['pre']}{_hour(m['h'])} pm", text)
    text = _WORD_PM.sub(lambda m: f"{m['pre']}{_hour(m['h'])} {m['ap']}m", text)
    if alone:
        text = _MISHEARD_PM_ALONE.sub(lambda m: f"{m['pre']}{_hour(m['h'])} pm{m['post'] or ''}", text)
        for rx, h in _WHOLE:
            text = rx.sub(lambda m: f"{m['d'] or ''}{h} pm", text)
        text = re.sub(r"(?<=\d)\.(?=\d\d\s?[ap]\.?m\b)", ":", text, flags=re.I)  # "3.30 pm"
    return text


def _hour(h: str) -> str:
    return h if h[0].isdigit() else str(_VALUE[h.lower()])


def spoken_times(text: str, alone: bool = False) -> str:
    """"103pm", "1-0-3 p.m." and "one oh three pm" -> "1:03 pm". Other numbers stay as they are.

    alone: the text answers "what time?", so a number by itself ("103") is a time too."""
    text = _heard_pm(text, alone)
    text = re.sub(r"(?<=\d) ?([ap]) ?& ?m\b", r" \1m", text, flags=re.I)  # "11.09 P&M"
    # "10.30 to p.m." was "ten thirty-two p.m.", and "10.30 for p.m." was "ten thirty-four p.m."
    text = re.sub(r"\b(\d{1,2}[.:]?[2-5])0 (to|two|too|for|four) (?=[ap]\.?\s?m\b)",
                  lambda m: f"{m[1]}{4 if m[2].lower().startswith('fo') else 2} ", text, flags=re.I)
    for rx in _WITH_AMPM:
        text = rx.sub(_as_clock, text)
    if _ABOUT_TIME.search(text):
        for rx in _NO_AMPM:
            text = rx.sub(_as_clock, text)
    if alone:
        for rx in _ALONE:
            text = rx.sub(_as_clock, text)
    return text


def parse_when(text: str, now: datetime) -> When:
    """Extract what we can from a phrase. Never raises; unknown parts stay None."""
    text = spoken_times(text, alone=True)
    t = " " + re.sub(r"(?<!\d)\.|\.(?!\d)", "", text.lower()).replace(",", " ") + " "
    t = re.sub(r"\s+", " ", t)
    w = When()
    today = now.date()

    m = re.search(rf"\bin (\d+(?:\.\d+)?|{_NUMW_RE}) (seconds?|minutes?|mins?|hours?|hrs?|days?|weeks?)\b", t)
    if m:
        n = _num(m.group(1))
        unit = m.group(2)
        if n is not None and 0 < n < 100_000:  # more is a misheard number, and too big for a date
            if unit.startswith("sec"):
                w = replace(w, delta=timedelta(seconds=n))
            elif unit.startswith(("min",)):
                w = replace(w, delta=timedelta(minutes=n))
            elif unit.startswith(("h",)):
                w = replace(w, delta=timedelta(hours=n))
            else:
                w = replace(w, day=today + timedelta(days=int(n * 7) if unit.startswith("week") else int(n)))
    if re.search(r"\bin half an hour\b", t):
        w = replace(w, delta=timedelta(minutes=30))

    # Day
    if " day after tomorrow " in t:
        w = replace(w, day=today + timedelta(days=2))
    elif re.search(r"\btomorrow\b", t):
        w = replace(w, day=today + timedelta(days=1))
    elif re.search(r"\b(today|tonight|this morning|this afternoon|this evening)\b", t):
        w = replace(w, day=today)
    else:
        m = re.search(rf"\b(next |this )?({_WD_RE})\b", t)
        if m:
            w = replace(w, day=_next_weekday(today, WEEKDAYS.index(m.group(2)), m.group(1) == "next "))
        m = re.search(rf"\b({_MONTH_RE}) (\d{{1,2}})(?:st|nd|rd|th)?\b", t) or None
        md = None
        if m:
            md = (MONTHS[m.group(1)], int(m.group(2)))
        else:
            m = re.search(rf"\b(\d{{1,2}})(?:st|nd|rd|th)? (?:of )?({_MONTH_RE})\b", t)
            if m:
                md = (MONTHS[m.group(2)], int(m.group(1)))
        if md:
            d = _next_date(today, *md)
            w = replace(w, day=d) if d else replace(w, no_such_day=True)

    # Part of day / meridiem hints
    for word, mer in PART_OF_DAY.items():
        if re.search(rf"\b{word}\b", t):
            w = replace(w, part_of_day=word, meridiem=w.meridiem or mer)
            break

    # Time of day
    if re.search(r"\b(noon|midday)\b", t):
        w = replace(w, hour=12, minute=0, meridiem="pm")
    elif re.search(r"\bmidnight\b", t):
        w = replace(w, hour=0, minute=0, meridiem="am")
    else:
        m = re.search(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm|a m|p m)\b", t) or re.search(
            rf"\b({_NUMW_RE})()\s+(am|pm|a m|p m)\b", t
        )
        if m and _num(m.group(1)) is not None:
            w = replace(w, hour=int(_num(m.group(1))), minute=int(m.group(2) or 0),
                        meridiem="am" if m.group(3).startswith("a") else "pm")
        else:
            m = re.search(r"\b(?:at|by|around)? ?(\d{1,2}):(\d{2})\b", t) or re.search(
                r"\b(?:at|by|around) (\d{1,2})()(?: o'?clock)?\b", t
            )
            if not m:
                m = re.search(rf"\b(?:at|by|around) ({_NUMW_RE})()(?: o'?clock)?\b", t)
            if not m:
                m = re.search(r"\b(\d{1,2})() o'?clock\b", t)
            if m:
                h = _num(m.group(1))
                if h is not None and float(h).is_integer():
                    w = replace(w, hour=int(h), minute=int(m.group(2) or 0))

    # Bare follow-up answers like "AM", "pm", "9", "9:30", "in the morning".
    s = t.strip()
    if re.fullmatch(r"(?:the )?(a ?m|morning)", s):
        w = replace(w, meridiem="am")
    elif re.fullmatch(r"(?:the )?(p ?m|evening|afternoon|night)", s):
        w = replace(w, meridiem="pm")
    elif w.hour is None and (bm := re.fullmatch(r"(\d{1,2})(?::(\d{2}))?", s)):
        w = replace(w, hour=int(bm.group(1)), minute=int(bm.group(2) or 0))

    # Validate numeric ranges
    if w.hour is not None and not (0 <= w.hour <= 23):
        w = replace(w, hour=None, minute=None)
    if w.minute is not None and not (0 <= w.minute <= 59):
        w = replace(w, minute=None)
    if w.meridiem and w.hour is not None and w.hour > 12:
        w = replace(w, meridiem=None)  # "15 pm" -> treat as 24h
    return w


def _fmt_hour(h: int, m: int) -> str:
    return f"{h}:{m:02d}" if m else f"{h}"


def resolve(w: When, now: datetime) -> Resolution:
    """Turn a When into a concrete datetime, or a follow-up question."""
    tz = now.tzinfo
    if w.delta is not None:
        return Resolution(w, dt=now + w.delta)

    if w.no_such_day and w.day is None:  # never quietly take another day
        return Resolution(replace(w, no_such_day=False), question="That date doesn't exist. Which day did you mean?", missing="day")

    if w.hour is None:
        if w.day is not None:
            label = "today" if w.day == now.date() else (
                "tomorrow" if w.day == now.date() + timedelta(days=1) else w.day.strftime("%A %B %d").replace(" 0", " "))
            return Resolution(w, question=f"What time {label}?", missing="time")
        return Resolution(w, question="When should I remind you?", missing="time")

    hour, minute = w.hour, w.minute or 0
    if hour > 12 or hour == 0:
        h24 = hour  # unambiguous 24-hour time
    elif w.meridiem is None:
        return Resolution(
            w, question=f"{_fmt_hour(hour, minute)} AM or {_fmt_hour(hour, minute)} PM?", missing="ampm"
        )
    else:
        h24 = (hour % 12) + (12 if w.meridiem == "pm" else 0)

    # The small hours belong to the night before: "tonight at 12" is the midnight that comes next.
    day = w.day
    if w.part_of_day in ("tonight", "night") and (h24 < 5 or h24 == 12):
        h24 %= 12
        if now.hour >= 5 or day not in (None, now.date()):
            day = (day or now.date()) + timedelta(days=1)
    elif h24 == 0 and day in (None, now.date()):  # "at midnight"
        day = now.date() + timedelta(days=1 if now.hour or now.minute >= minute else 0)

    if day is None:
        candidate = datetime.combine(now.date(), datetime.min.time(), tz).replace(hour=h24, minute=minute)
        if candidate <= now:
            return Resolution(
                w,
                question="That time has already passed today. Did you mean tomorrow, or another day?",
                missing="day",
            )
        return Resolution(w, dt=candidate)

    dt = datetime.combine(day, datetime.min.time(), tz).replace(hour=h24, minute=minute)
    if dt <= now:
        return Resolution(w, question="That time is in the past. When should I remind you?", missing="past")
    return Resolution(w, dt=dt)


def find_when_spans(text: str) -> list[tuple[int, int]]:
    return [(m.start(), m.end()) for m in WHEN_RE.finditer(text)]


def strip_when(text: str) -> str:
    """Remove time expressions from a sentence, leaving the reminder subject."""
    out = WHEN_RE.sub(" ", text)
    out = re.sub(r"\s+", " ", out).strip(" ,.")
    out = re.sub(r"^(?:to|that|about)\s+", "", out, flags=re.I)
    out = re.sub(r"\s+(?:at|on|by|in)$", "", out, flags=re.I)
    return out.strip(" ,.")


def describe(dt: datetime, now: datetime) -> str:
    """Human-friendly time, e.g. 'tomorrow at 9:00 AM'."""
    t = dt.strftime("%I:%M %p").lstrip("0")
    d = dt.date()
    if d == now.date():
        return f"today at {t}"
    if d == now.date() + timedelta(days=1):
        return f"tomorrow at {t}"
    if 0 < (d - now.date()).days < 7:
        return f"{dt.strftime('%A')} at {t}"
    return f"{dt.strftime('%A, %B')} {d.day} at {t}"

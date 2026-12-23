"""Calendar events, read from iCalendar text."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

log = logging.getLogger("emerus.calendar")

MAX_TITLE = 200


class CalendarError(RuntimeError):
    """Something went wrong with the calendar. The message can be read out to the user."""


@dataclass(frozen=True)
class Event:
    uid: str
    title: str
    start: datetime  # timezone-aware, in this computer's time zone
    end: datetime
    all_day: bool = False



def _local(value: date | datetime, tz) -> datetime:
    if not isinstance(value, datetime):
        return datetime.combine(value, time(0)).replace(tzinfo=tz) if tz else datetime.combine(value, time(0)).astimezone()
    if value.tzinfo is None:  # a "floating" time means local time, wherever you are
        return value.replace(tzinfo=tz) if tz else value.astimezone()
    return value.astimezone(tz)


def parse(texts: list[str], start: datetime, end: datetime, tz=None) -> list[Event]:
    """Every event in these iCalendar texts that overlaps start..end, with repeats filled in."""
    import icalendar
    import recurring_ical_events

    out: dict[tuple, Event] = {}
    for raw in texts:
        try:
            found = recurring_ical_events.of(icalendar.Calendar.from_ical(raw), skip_bad_series=True).between(start, end)
        except Exception as e:  # one odd entry mustn't hide the others
            log.warning("Skipped a calendar entry that couldn't be read: %s", type(e).__name__)
            continue
        for v in found:
            if str(v.get("STATUS", "")).upper() == "CANCELLED":
                continue
            s = v["DTSTART"].dt
            all_day = not isinstance(s, datetime)
            e = v["DTEND"].dt if "DTEND" in v else s + (v["DURATION"].dt if "DURATION" in v else timedelta(days=int(all_day)))
            ev = Event(str(v.get("UID", "")), " ".join(str(v.get("SUMMARY", "")).split())[:MAX_TITLE] or "Untitled event",
                       _local(s, tz), _local(e, tz), all_day)
            out[(ev.uid, ev.start, ev.title)] = ev
    return sorted(out.values(), key=lambda x: (x.start, not x.all_day, x.title))

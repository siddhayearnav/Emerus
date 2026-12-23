"""Times that were understood wrongly, or not at all."""
from datetime import datetime, timedelta, timezone

import pytest

from emerus.assistant.timeparse import parse_when, resolve
from emerus.assistant.wordings import durations
from emerus.storage.db import Database

NOW = datetime(2026, 12, 23, 15, 30, tzinfo=timezone(timedelta(hours=5, minutes=30)))  # a Wednesday


@pytest.mark.parametrize("said, when", [
    ("on feb 29 at 5 pm", (2028, 2, 29, 17, 0)),  # used to become today
    ("in 2 weeks at 5 pm", (2027, 1, 6, 17, 0)),
    ("tonight at 12", (2026, 12, 24, 0, 0)),
    ("tomorrow night at 12", (2026, 12, 25, 0, 0)),
    ("tonight at 1 am", (2026, 12, 24, 1, 0)),
    ("at midnight", (2026, 12, 24, 0, 0)),
    ("tonight at 9", (2026, 12, 23, 21, 0)),
])
def test_the_right_day(said, when):
    assert resolve(parse_when(said, NOW), NOW).dt == datetime(*when, tzinfo=NOW.tzinfo)


def test_tonight_said_in_the_morning_is_not_noon():
    morning = NOW.replace(hour=10)
    assert resolve(parse_when("tonight at 12", morning), morning).dt == datetime(2026, 12, 24, tzinfo=NOW.tzinfo)


def test_after_midnight_tonight_is_still_this_night():
    late = NOW.replace(hour=0, minute=30)
    assert resolve(parse_when("tonight at 1 am", late), late).dt == late.replace(hour=1, minute=0)


def test_a_date_that_does_not_exist_is_asked_about():
    res = resolve(parse_when("on february 30 at 5 pm", NOW), NOW)
    assert res.dt is None and res.missing == "day"


def test_a_misheard_huge_number_does_not_crash():
    assert resolve(parse_when("in 99999999999 days", NOW), NOW).dt is None


def test_minutes_and_seconds():
    assert durations("set a timer for 1 minute 30 seconds") == "set a timer for 90 seconds"


def test_one_damaged_setting_does_not_hide_the_others(tmp_path):
    db = Database(tmp_path / "a.db")
    db.set_setting("good", 1)
    db._conn.execute("INSERT INTO settings(key, value) VALUES('bad', '{')")
    assert db.all_settings() == {"good": 1}

from datetime import datetime, timedelta

import pytest

from emerus.assistant.timeparse import parse_when, resolve

NOW = datetime(2026, 12, 16, 8, 0).astimezone()  # Wednesday


def at(days, h, m=0):
    return (NOW + timedelta(days=days)).replace(hour=h, minute=m, second=0, microsecond=0)


@pytest.mark.parametrize(
    "phrase,expected",
    [
        ("tomorrow at 9am", at(1, 9)),
        ("tomorrow at 9:30 pm", at(1, 21, 30)),
        ("in 20 minutes", NOW + timedelta(minutes=20)),
        ("in two hours", NOW + timedelta(hours=2)),
        ("tonight at 8", at(0, 20)),
        ("tomorrow morning at 7", at(1, 7)),
        ("at 17:30", at(0, 17, 30)),
        ("noon", at(0, 12)),
        ("friday at 10 am", at(2, 10)),
        ("next wednesday at 9 am", at(7, 9)),
        ("december 20 at 3pm", at(4, 15)),
        ("the 3rd of january at nine pm", datetime(2027, 1, 3, 21, 0).astimezone()),
    ],
)
def test_resolves(phrase, expected):
    r = resolve(parse_when(phrase, NOW), NOW)
    assert r.dt == expected, r.question


@pytest.mark.parametrize(
    "phrase,missing",
    [("tomorrow at 9", "ampm"), ("at 7", "ampm"), ("tomorrow", "time"), ("", "time"), ("at 7 am", "day")],
)
def test_asks_instead_of_guessing(phrase, missing):
    r = resolve(parse_when(phrase, NOW), NOW)
    assert r.dt is None and r.missing == missing and r.question

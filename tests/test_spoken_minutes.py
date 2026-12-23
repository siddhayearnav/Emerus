"""Times with minutes, written the ways the speech model really writes them ("1:03" came out as "103pm")."""

from datetime import datetime

import pytest

from emerus.assistant.engine import Engine
from emerus.assistant.timeparse import spoken_times
from emerus.assistant.understand import Understanding
from emerus.storage.db import Database

NOW = datetime(2026, 12, 23, 8, 0).astimezone()  # Wednesday

ONE_OH_THREE = ["103pm", "103 pm", "103 p.m.", "103 PM.", "1.03 pm", "1.03pm", "1-0-3 p.m.", "1-0-3pm", "1 0 3 pm", "1 03 p.m.", "1:03 pm",
                "1-03 pm", "1, 0, 3 p.m.", "1 oh 3 pm", "1 o 3 pm", "1 o'3 pm", "one oh three pm", "one-oh-three p.m.", "one zero three pm",
                "one o three PM", "0103 pm", "1: 03 pm"]


@pytest.fixture(scope="module")
def shared():
    return Understanding()  # slow to make, so only once


@pytest.fixture
def new(tmp_path, shared):
    return lambda name: Engine(Database(tmp_path / name), music=None, llm=None, clock=lambda: NOW, understanding=shared)


@pytest.fixture
def eng(new):
    return new("t.db")


def due(eng):
    rows = eng.db.pending_reminders()
    assert len(rows) == 1, rows
    return rows[0].text, rows[0].due_at.strftime("%d %H:%M")


@pytest.mark.parametrize("said", ONE_OH_THREE)
def test_one_oh_three(eng, said):
    r = eng.handle(f"Put a reminder at {said}")
    assert r.expects_answer and "about" in r.text, r.text
    eng.handle("call mom")
    assert due(eng) == ("call mom", "23 13:03")


@pytest.mark.parametrize("said", ONE_OH_THREE)
def test_with_a_subject_alarm_and_answer(eng, said, new):
    eng.handle(f"Remind me to call mom at {said}")
    assert due(eng) == ("call mom", "23 13:03")
    two = new("2.db")
    two.handle(f"Set an alarm for {said}")
    assert due(two) == ("Alarm", "23 13:03")
    three = new("3.db")
    assert three.handle("Remind me to call mom").expects_answer
    three.handle(said)
    assert due(three) == ("call mom", "23 13:03")


@pytest.mark.parametrize("said", ["103", "1.03", "1-0-3", "1 03", "one oh three", "1:03"])
def test_without_am_or_pm_it_asks_about_the_right_time(eng, said):
    r = eng.handle(f"Remind me to call mom at {said}.")
    assert "1:03 AM or 1:03 PM" in r.text, r.text
    eng.handle("PM")
    assert due(eng) == ("call mom", "23 13:03")


@pytest.mark.parametrize("said", ["103", "1-0-3", "1 03", "one oh three"])
def test_bare_answer(eng, said):
    eng.handle("Remind me to call mom")
    assert "1:03 AM or 1:03 PM" in eng.handle(said).text


@pytest.mark.parametrize("said,want", [
    ("1032 PM", "22:32"), ("ten thirty two pm", "22:32"), ("ten thirty-two pm", "22:32"), ("645 p.m.", "18:45"), ("six forty five pm", "18:45"),
    ("220 p.m.", "14:20"), ("two twenty pm", "14:20"), ("1109 pm", "23:09"), ("eleven oh nine pm", "23:09"), ("twelve oh five pm", "12:05"),
    ("1205 pm", "12:05"), ("seven fifteen pm", "19:15"), ("3 17 pm", "15:17"), ("four fifty nine pm", "16:59"), ("1 p.m.", "13:00"),
    ("3 pm", "15:00"), ("quarter past 4 pm", "16:15"), ("noon", "12:00"), ("1100 am", "11:00"),
    ("10.30 to p.m.", "22:32"), ("1030 to PM", "22:32"), ("10.40 for p.m.", "22:44"), ("11.09 P&M", "23:09")])
def test_other_minutes(eng, said, want):
    eng.handle(f"Remind me to call mom at {said}")
    assert due(eng) == ("call mom", f"23 {want}")


def test_every_minute_of_the_day(eng):
    from emerus.assistant.timeparse import parse_when
    ones = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
    tens = {2: "twenty", 3: "thirty", 4: "forty", 5: "fifty"}
    for h in range(1, 13):
        for m in range(1, 60):
            words = f"oh {ones[m]}" if m < 10 else ones[m] if m < 20 else tens[m // 10] + (f" {ones[m % 10]}" if m % 10 else "")
            for said in (f"{h}{m:02d}pm", f"{h} {m:02d} p.m.", f"{h}.{m:02d} pm", f"{ones[h]} {words} pm"):
                w = parse_when(eng.understanding.fix_transcript(f"at {said}"), NOW)
                assert (w.hour, w.minute, w.meridiem) == (h, m, "pm"), said


def test_repeating_deadline_and_moving(eng):
    eng.handle("Remind me to take my pills every day at 103 pm")
    assert due(eng) == ("take my pills", "23 13:03")
    eng.handle("Move it to 2 07 pm")
    assert due(eng)[1] == "23 14:07"


@pytest.mark.parametrize("text", [
    "set the volume to 100", "turn the volume down by 120", "remind me in 120 minutes", "set a timer for 130 seconds",
    "remind me to pay 103 rupees", "remind me to be at 221 Baker Street", "remind me on December 5 10 pm", "remind me from 1 to 3 pm",
    "remind me to read chapter 3 10 pm", "play 1 2 3", "remind me between 1-3 pm", "play 1999", "remind me at 5 to call 2 people",
    "remind me to order for 120 people"])
def test_leaves_other_numbers_alone(text):
    assert spoken_times(text) == text

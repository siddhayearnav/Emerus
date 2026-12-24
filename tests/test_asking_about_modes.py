"""A question about lock-in, do not disturb or the pomodoro answers. It never switches anything."""

import pytest

from emerus.assistant.engine import Engine
from emerus.assistant.understand import Understanding
from emerus.storage.db import Database

U = Understanding()


@pytest.mark.parametrize("said, action", [
    ("am I locked in", "mode_status"), ("is lock in mode on?", "mode_status"), ("when does lock in end", "mode_status"),
    ("what does lock in do", "mode_status"), ("should i lock in", "mode_status"), ("is do not disturb on", "mode_status"),
    ("is a pomodoro running", "pomodoro_status"),
    ("lock in", "lockin_on"), ("can you lock in", "lockin_on"), ("lock in until 6 pm", "lockin_on"), ("could you turn on do not disturb", "dnd_on"),
    ("can you start a pomodoro", "pomodoro_start"), ("unlock", "lockin_off"), ("how much did i lock in today", "focus_report"),
])
def test_questions_and_requests(said, action):
    assert [s.action for s in U.plan(said)] == [action]


def test_the_answer_changes_nothing(tmp_path):
    kept = {"feature_lockin": True, "feature_dnd": True}
    e = Engine(Database(tmp_path / "e.db"), setting=kept.get, set_setting=kept.__setitem__, understanding=U)
    before = dict(kept)
    assert "not locked in" in e.handle("am i locked in").text and "is off" in e.handle("is do not disturb on").text and kept == before
    e.handle("lock in")
    on = kept["lockin_until"]
    assert e.handle("when does lock in end").text == "Locked in, until you say unlock." and kept["lockin_until"] == on


def test_a_routine_is_not_run_while_you_ask_to_make_one():
    assert [s.action for s in U.plan("make a routine called study: lock in for 20 minutes")] == ["make_routine"]

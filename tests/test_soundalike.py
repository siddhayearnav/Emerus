"""Misheard commands: what a sentence rhymes with, and slips where only one reading makes sense."""

import pytest

from emerus.assistant.understand import Understanding
from emerus.audio.wakephrase import match_wake

U = Understanding()


@pytest.mark.parametrize("heard, action", [
    ("stock do not disturb", "dnd_off"), ("stop to not disturb", "dnd_off"),
    ("Mike Off please", "pause_listening"), ("not the song", "music_next"),
    ("what's too soon", "list_deadlines")])
def test_rhymes_with_a_command(heard, action):
    assert not U.plan(heard)
    assert U.plan(U.sounds_like(heard))[0].action == action


@pytest.mark.parametrize("said", [
    "what's the weather", "open the window", "turn off the fan", "turn off the lights", "delete system32", "lock the door", "unlock the car",
    "call mom", "stop the car", "send an email to raj", "shut down the computer", "quit my job", "clear my history", "tell me a joke", "who is the president"])
def test_other_requests_stay_unknown(said):
    assert U.plan(said) or U.sounds_like(said) is None


@pytest.mark.parametrize("heard, right", [
    ("Physics assignment do Friday.", "Physics assignment due Friday."), ("What should I do tomorrow?", "What should I do tomorrow?"),
    ("I have nothing to do Friday", "I have nothing to do Friday"), ("Hey Emerus, math homework, do tomorrow", "Hey Emerus, math homework due tomorrow"),
    ("add deadline", "add deadline"), ("ad deadline physics Friday", "add deadline physics Friday"), ("remind me at 6p gm to eat", "remind me at 6 pm to eat"),
    ("quick lock in mode", "quit lock in mode"), ("quit what's up", "quit WhatsApp"), ("what's up", "what's up"), ("post-pone it by 30 minutes", "postpone it by 30 minutes")])
def test_slips(heard, right):
    assert U.fix_transcript(heard, ["WhatsApp"]) == right


def test_pay_emerus():
    assert match_wake("Pay Emerus, no more music.") == "no more music"
    assert match_wake("Pay America") is None and match_wake("They say hello") is None


def test_an_app_nobody_has_may_be_a_misheard_command(tmp_path):
    from emerus.assistant.engine import Engine
    from emerus.storage.db import Database
    from emerus.storage.settings import DEFAULTS

    s = {**DEFAULTS, "feature_pomodoro": True, "feature_app_launcher": True}
    e = Engine(Database(tmp_path / "s.db"), setting=s.get, set_setting=s.__setitem__)
    assert e._understand("start up a motor row").action == "pomodoro_start"
    assert e._understand("open photoshop").action == "open_app"

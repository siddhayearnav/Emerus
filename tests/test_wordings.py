"""Every feature, asked for in the many ways people really say it.

wordings.txt lists what may be said under "# action" or "# action argument=value".
ordinary_talk.txt lists things people say to each other, which Emerus must ignore."""

import re
from datetime import datetime
from pathlib import Path

import pytest

from emerus.assistant import wordings
from emerus.assistant.engine import Engine
from emerus.assistant.understand import ACT_AT, Understanding, intent_for
from emerus.storage.db import Database
from emerus.storage.settings import DEFAULTS

HERE = Path(__file__).parent
APPS = ["Spotify", "Google Chrome", "VS Code", "Discord", "WhatsApp"]
U = Understanding()


def groups():
    out, name = {}, ""
    for line in (HERE / "wordings.txt").read_text(encoding="utf-8").splitlines():
        if line.startswith("# "):
            name = line[2:]
            out[name] = []
        elif line.strip():
            out[name].append(line)
    return out


def understood(text):
    """The same steps the engine takes."""
    text = U.fix_transcript(text, APPS)
    steps = U.plan(text)
    better = U.better_than_open(steps, text, APPS)
    if better is not None:
        return [intent_for(better[0])] if better[1] >= ACT_AT else []
    steps = steps or U.tail_command(text, APPS)
    if steps:
        return steps
    meant = U.sounds_like(text)
    if meant:
        return U.plan(meant)
    label, sure = U.guess(text)
    return [intent_for(label)] if label and sure >= ACT_AT else []


def right(want, text):
    action, _, arg = want.partition(" ")
    steps = understood(text)
    if len(steps) != 1 or steps[0].action != action:
        return False
    if not arg:
        return True
    key, _, value = arg.partition("=")
    got = str(steps[0].args.get(key, ""))
    if action == "music_play" and value != "music":
        got = U.music_request(got)[0]
    got = re.sub(r"^(?:my|the|some|to|a) ", "", got.lower())
    return got == value.lower() or got == f"google {value}" or value == "Alarm" and got.startswith("alarm")


@pytest.mark.parametrize("want", groups())
def test_wordings(want):
    missed = [t for t in groups()[want] if not right(want, t)]
    assert not missed


@pytest.fixture
def engine(tmp_path):
    settings = {**DEFAULTS, "approved_apps": [{"name": n, "path": f"C:\\x\\{n}.exe"} for n in APPS]}
    settings.update({k: True for k in settings if k.startswith("feature_")})
    now = datetime(2026, 12, 22, 15, 0).astimezone()
    return Engine(Database(tmp_path / "w.db"), setting=settings.get, set_setting=settings.__setitem__, clock=lambda: now)


def test_ordinary_talk_is_ignored(engine):
    said = (HERE / "ordinary_talk.txt").read_text(encoding="utf-8").split("\n")
    taken = [t for t in said if t.strip() and engine.is_request(t)]
    assert len(taken) <= 0.02 * len(said), taken


def test_statements_count_only_when_said_to_emerus(engine):
    assert not engine.is_request("I finished my physics assignment")
    assert engine.is_request("I finished my physics assignment", asked=True)
    for text in ("I want to listen to Drake", "I need a reminder to call mom at 5", "I'm in the mood for some Drake", "I need Discord"):
        assert engine.is_request(text), text


@pytest.mark.parametrize("said, reply", [
    ("lock in until 6 pm", "Locked in until today at 6:00 PM"),
    ("lock in till 5", "Locked in until today at 5:00 PM"),
    ("lock in until noon", "Locked in until tomorrow at 12:00 PM"),
    ("do not disturb until 3 30", "Do not disturb is on until today at 3:30 PM"),
    ("lock in for an hour and a half", "Locked in until today at 4:30 PM"),
    ("set a timer for 30 seconds", "Timer set for 30 seconds."),
    ("set a timer for an hour and a half", "Timer set for 90 minutes."),
    ("set an alarm for 6 am", "Alarm set for tomorrow at 6:00 AM."),
    ("set an alarm for half past 6 tomorrow morning", "Alarm set for tomorrow at 6:30 AM."),
    ("set an alarm for 6 am every day", "Alarm set for 6:00 AM every day, starting tomorrow."),
    ("remind me tomorrow morning at 9 to water the plants", "Okay. I'll remind you to water the plants tomorrow at 9:00 AM."),
    ("what's the date", "It's Tuesday, December 22, 2026."),
])
def test_what_happens(engine, said, reply):
    assert engine.handle(said).text.startswith(reply)


@pytest.mark.parametrize("said, plain", [
    ("an hour and a half", "90 minutes"), ("half an hour", "30 minutes"), ("at half past 6", "at 6:30"), ("quarter to seven", "6:45"),
    ("at 5 30 am", "at 5:30 am"), ("for 5 30 minutes", "for 5 30 minutes"), ("play 7 years", "play 7 years"),
])
def test_spoken_numbers(said, plain):
    assert wordings.durations(said) == plain


@pytest.mark.parametrize("title", ["stop the party", "don't stop the music", "another love", "wake me up", "just the way you are", "9 to 5",
                                   "do not disturb", "shut up and dance", "island in the sun", "remind me to forget", "focus", "help"])
def test_song_titles_that_sound_like_commands(title):
    steps = U.plan(U.fix_transcript(f"play {title}", APPS))
    assert [(s.action, s.args.get("query", "").lower()) for s in steps] == [("music_play", title)]


def test_never_mind_puts_the_popup_away(engine):
    r = engine.handle("never mind")
    assert (r.text, r.speak, r.after) == ("Okay.", "", "dismiss")
    assert engine.handle("thanks").after == "dismiss"

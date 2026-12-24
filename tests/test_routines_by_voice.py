"""Making a routine by voice, and moving a reminder by its name. Neither may guess: a routine is saved only after a yes."""

from datetime import datetime, timedelta, timezone

import pytest

from emerus.assistant import routines, rules
from emerus.assistant.engine import Engine
from emerus.assistant.understand import Understanding
from emerus.storage.db import Database

U = Understanding()
IST = timezone(timedelta(hours=5, minutes=30))
NOW = datetime(2026, 7, 8, 14, 0, tzinfo=IST)


@pytest.fixture
def e(tmp_path):
    kept = {"feature_routines": True, "feature_lockin": True, "feature_deadlines": True, "feature_dnd": True}
    engine = Engine(Database(tmp_path / "e.db"), setting=kept.get, set_setting=kept.__setitem__, understanding=U, clock=lambda: NOW)
    engine.kept = kept
    return engine


def steps(e):
    return [(r["name"], r["steps"]) for r in e.kept.get("routines") or []]


@pytest.mark.parametrize("said, name, does", [
    ("make a routine called study time that locks in for 20 minutes and then plays lofi", "study time", ["lock in for 20 minutes", "play lofi"]),
    ("Make a routine called Morning Time. Open Chrome, then play some music.", "morning time", ["Open Chrome", "play some music"]),
    ("create a routine named bedtime: lock in and quit chrome and discord", "bedtime", ["lock in", "quit chrome and discord"]),
    ("make a routine cold study time that locks in", "study time", ["lock in"]),  # as "called" is sometimes heard
])
def test_made_in_one_go(e, said, name, does):
    said = U.fix_transcript(said)
    e.kept["approved_apps"] = [{"name": n, "path": f"C:\\x\\{n}.exe"} for n in ("Chrome", "Discord")]
    asked = e.handle(said)
    assert asked.expects_answer and not steps(e), "it's read back first"
    e.handle("yes")
    assert steps(e) == [(name, does)]


def test_it_asks_for_what_is_missing(e):
    assert "call it" in e.handle("make a new routine").text
    assert "wind down" in e.handle("call it wind down").text
    assert "stop the music" in e.handle("turn on do not disturb then stop the music").text
    e.handle("yes")
    assert steps(e) == [("wind down", ["turn on do not disturb", "stop the music"])]


@pytest.mark.parametrize("answer", ["no", "cancel", "hmm maybe", "what time is it"])
def test_nothing_is_saved_without_a_yes(e, answer):
    e.handle("make a routine called study: lock in")
    e.handle(answer)
    assert not steps(e)


@pytest.mark.parametrize("does", ["delete all reminders", "make a routine called two: lock in", "fly to the moon", "email maya", "lock in then fly to the moon"])
def test_what_a_routine_must_not_do(e, does):
    e.handle(f"make a routine called study: {does}")
    e.handle("yes")
    assert not steps(e)


def test_names_that_are_taken(e):
    e.kept["routines"] = [{"name": "study", "steps": ["lock in"], "time": "", "days": "", "last_run": ""}]
    assert "already have" in e.handle("make a routine called study: play music").text
    e.cancel_pending()
    assert "already means" in e.handle("make a routine called lock in: play music").text
    assert len(steps(e)) == 1


def test_turned_off(e):
    e.kept["feature_routines"] = False
    assert "turned off" in e.handle("make a routine called study: lock in").text


def test_a_routine_cannot_make_or_move_things():
    assert {"make_routine", "move_item"} <= set(routines.NOT_IN_ROUTINES)


# ---------------------------------------------------------------- moving
@pytest.fixture
def full(e):
    for t in ("remind me to take vitamins every day at 8 am", "remind me to call Maya tomorrow at 5 pm", "remind me to call Sam tomorrow at 6 pm",
              "remind me to go to the gym at 8 pm", "add a deadline physics lab friday at 5 pm"):
        e.handle(t)
    return e


def due(e, word):
    return next(r.due_at for r in e.db.pending_reminders() if word in r.text)


@pytest.mark.parametrize("said, word, day, hour", [
    ("move the vitamins one to 9 am", "vitamins", 9, 9),
    ("move the vitamins 1 to 9 AM", "vitamins", 9, 9),
    ("move the Y-tamins 1-9 AM", "vitamins", 9, 9),  # as it was heard
    ("push my gym reminder back an hour", "gym", 8, 21),
    ("push my gym reminder back and ar.", "gym", 8, 21),
    ("change the reminder to call Maya to 7 pm", "Maya", 9, 19),
    ("reschedule call maya to friday at 4 pm", "Maya", 10, 16),
    ("move my 5 pm reminder to 6 pm", "Maya", 9, 18),
    ("delay the gym reminder by a day", "gym", 9, 20),
])
def test_the_named_one_moves(full, said, word, day, hour):
    others = {r.id: r.due_at for r in full.db.pending_reminders() if word not in r.text}
    assert full.handle(said).text.startswith("Moved.")
    assert (due(full, word).day, due(full, word).hour) == (day, hour)
    assert {r.id: r.due_at for r in full.db.pending_reminders() if word not in r.text} == others
    assert "vitamins" not in word or next(r for r in full.db.pending_reminders() if word in r.text).repeat


def test_which_one(full):
    assert "Which one" in full.handle("move the call reminder to 9 pm").text
    full.handle("two")
    assert sorted(r.due_at.hour for r in full.db.pending_reminders() if "call" in r.text) in ([17, 21], [18, 21])


def test_a_deadline(full):
    full.handle("move the physics lab deadline to sunday at 6 pm")
    assert full.db.pending_deadlines()[0].due_at == datetime(2026, 7, 12, 18, 0, tzinfo=IST)


@pytest.mark.parametrize("said", ["move the dragon reminder to 6 pm", "move the table to 5"])
def test_nothing_moves_when_none_fits(full, said):
    before = [(r.id, r.due_at) for r in full.db.pending_reminders()]
    full.handle(said)
    assert [(r.id, r.due_at) for r in full.db.pending_reminders()] == before


@pytest.mark.parametrize("said", ["move it to 6 pm", "move the pdfs from downloads to documents", "set the volume to 40", "change the song to yellow", "set an alarm for 7 am",
                                  "set the reminder for 6 pm", "change the time to 6 pm", "make a reminder to call maya at 5 pm"])
def test_other_requests_are_left_alone(said):
    assert rules.match_move(said) is None


# ---------------------------------------------------------------- "type hello"
@pytest.mark.parametrize("heard, typed", [
    ("dipelo there.", "hello there"), ("dipelodex.", "hello there"), ("TaiPelo Maya.", "hello Maya"), ("Die Pillow World.", "hello World"),
    ("Tai Pi, how are you?", "hi how are you"), ("dive hello there", "hello there"), ("Taipei will be there at 5.", "I'll be there at 5"),
])
def test_type_and_a_soft_h(heard, typed):
    (step,) = U.plan(U.fix_transcript(heard))
    assert step.action == "screen_type" and step.args["text"] == typed


@pytest.mark.parametrize("said", ["what is the weather in Taipei", "dial up", "die hard is a movie", "tie my shoes"])
def test_ordinary_words_stay(said):
    assert U.fix_transcript(said) == said


@pytest.mark.parametrize("said", ["make my morning routine better", "how do i make a routine", "add a step to my study routine"])
def test_talk_about_a_routine_makes_none(said):
    assert "make_routine" not in [s.action for s in U.plan(said)]

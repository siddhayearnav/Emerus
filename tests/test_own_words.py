"""Repairing misheard words must not change what you really said."""
import pytest

from test_misheard import APPS, does, eng, shared  # noqa: F401


@pytest.mark.parametrize("said", ["give me the reminders for tomorrow", "get my reminders for today", "I need the reminders for tomorrow",
                                  "I want my reminders for today", "give me my reminders on Friday"])
def test_asking_for_your_reminders_never_makes_one(eng, said):
    assert does(eng, said).action != "create_reminder"
    assert eng.handle(said).text != "What should I remind you about?"


@pytest.mark.parametrize("said, kept", [
    ("remind me to not disturb mom at 5 pm", "not disturb mom"), ("remind me tomorrow at 9 am to not disturb dad", "not disturb dad"),
    ("remind me to start promoters meeting at 5 pm", "start promoters meeting"), ("remind me to skip the promoter at 5 pm", "skip the promoter"),
    ("remind me to check the dictation part at 5 pm", "check the dictation part"), ("remind me at 5 pm to check the dictation part", "check the dictation part")])
def test_a_reminder_keeps_your_words(eng, said, kept):
    assert f"remind you to {kept} " in eng.handle(said).text


def test_so_does_the_answer_to_a_question(eng):
    eng.handle("set a reminder for 5 pm")
    assert "remind you to not disturb mom " in eng.handle("to not disturb mom").text


@pytest.mark.parametrize("said", ["lock in and remove distractions", "lock in for 2 hours and remove distractions", "lock in with no focus breaks",
                                  "lock in and get rid of distractions"])
def test_other_words_after_lock_in_do_not_end_it(eng, said):
    assert does(eng, said).action == "lockin_on"


@pytest.mark.parametrize("said", ["remove lock in", "get rid of the lock in", "remove focus mode", "no lock in", "don't lock in", "do not lock in"])
def test_these_still_end_it(eng, said):
    assert does(eng, said).action == "lockin_off"


def test_and_lock_in_ends_it_only_while_locked_in(eng):
    assert does(eng, "and lock in").action == "lockin_on"
    eng.s["lockin_until"] = "on"
    for said in ("and lock in", "Hey Emerus, and lock in.", "And lock in mode."):
        assert does(eng, said).action == "lockin_off"


@pytest.mark.parametrize("said", ["working", "looking", "walking", "clocking", "rocking", "log in", "clock in", "look in", "look on", "knock on",
                                  "work it", "walk it", "look it"])
def test_everyday_words_in_the_room_are_left_alone(eng, said):
    assert not eng.is_request(said) and not eng.nearly_request(said)


def test_they_are_still_asked_about_after_the_wake_phrase(eng):
    assert eng.handle("log in").text == "Did you mean “lock in”?"
    assert eng.nearly_request("walk in") and eng.nearly_request("walk in until 6 pm")


def test_forgetting_works_without_the_wake_phrase(eng):
    eng.s["learned_words"] = {"walk in": "lock in"}
    assert eng.is_request("Forget what you learned.") and eng.is_request("forget everything you learned from me", strict=True)
    eng.handle("Forget what you learned.")
    assert eng.s["learned_words"] == {}

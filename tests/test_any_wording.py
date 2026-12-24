"""Commands go by what you're asking for, not by one exact phrase (any_wording.txt)."""

from pathlib import Path

import pytest

from emerus.assistant.understand import Understanding

APPS = ["Spotify", "Chrome", "WhatsApp"]
CASES = []
for line in Path(__file__).with_name("any_wording.txt").read_text(encoding="utf-8").splitlines():
    if line.startswith("#"):
        want = line[2:].split()[0]
    elif line:
        CASES.append((want, line))


@pytest.fixture(scope="module")
def u():
    return Understanding()


def one(u, text):
    steps = u.plan(u.fix_transcript(text, APPS))
    return steps[0] if len(steps) == 1 else None


@pytest.mark.parametrize("want, said", CASES)
def test_wording(u, want, said):
    got = one(u, said)
    assert got is not None and got.action == want, got
    if want == "create_reminder":
        assert got.args["text"] in ("call mom", "calling mom", "Alarm", "Alarm: timer") and got.args.get("when_text")
    if want == "add_deadline":
        assert got.args["title"] == "physics" and got.args.get("when_text")


@pytest.mark.parametrize("said", [
    "he set a reminder on his phone", "the dictation was hard today", "what is a pomodoro", "don't open the calendar", "how do reminders work",
    "my calendar is so full", "she has a deadline", "is dictation any good", "the alarm at school went off", "that's a good reminder",
    "my alarm didn't ring today", "why is do not disturb on", "I never use the calendar"])
def test_talk_about_a_feature_is_not_a_command(u, said):
    got = one(u, said)
    assert got is None or got.action in ("list_reminders", "chat", "find_files", "mode_status"), got


@pytest.mark.parametrize("said", ["delete reminders", "remove my reminders", "clear deadlines"])
def test_off_words_never_just_read_the_list(u, said):
    got = one(u, said)
    assert got is None or got.action.startswith("delete_")


def test_an_app_with_that_name_wins(u):
    assert u.plan(u.fix_transcript("open calendar", ["Calendar"]))[0].action == "open_app"

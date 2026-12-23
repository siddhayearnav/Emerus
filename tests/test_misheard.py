"""Commands the way Emerus's own speech model really wrote them, from noisy recordings of computer voices."""

from datetime import datetime, timedelta

import pytest

from emerus.assistant.engine import Engine
from emerus.assistant.understand import Understanding
from emerus.storage.db import Database
from emerus.storage.settings import DEFAULTS

NOW = datetime(2026, 12, 23, 15, 0).astimezone()  # Wednesday
APPS = ["Spotify", "Chrome", "WhatsApp"]


@pytest.fixture(scope="module")
def shared():
    return Understanding()


@pytest.fixture
def eng(tmp_path, shared):
    s = {**DEFAULTS, **{k: True for k in DEFAULTS if k.startswith("feature_")}, "feature_calendar": False}
    clock = [NOW]
    e = Engine(Database(tmp_path / "m.db"), setting=s.get, set_setting=s.__setitem__, clock=lambda: clock[0], understanding=shared)
    e.s, e.now = s, clock
    return e


def does(e, text):
    return e._understand(e.understanding.fix_transcript(text, APPS))


# ------------------------------------------------- only one reading makes sense: just do it
@pytest.mark.parametrize("heard, meant", [
    ("sneeze it for 10 minutes", "snooze it for 10 minutes"), ("news at for 10 minutes", "snooze it for 10 minutes"),
    ("use it for 10 minutes", "snooze it for 10 minutes"), ("snows it for 5 minutes", "snooze it for 5 minutes"),
    ("waking up at 5.45 AM", "wake me up at 5:45 AM"), ("wake me up at 545 A.", "wake me up at 5:45 AM"),
    ("wait me up at 7 AM", "wake me up at 7 AM"),
    ("set an amount for 6.30 AM", "set an alarm for 6:30 AM"), ("said an alarm for 7 AM", "set an alarm for 7 AM"),
    ("set and alarm for 7 AM", "set an alarm for 7 AM"), ("set an arm for 7 AM", "set an alarm for 7 AM"),
    ("set a time for 10 minutes", "set a timer for 10 minutes"), ("set a timer 4 10 minutes", "set a timer for 10 minutes"),
    ("remind you to submit the form tomorrow at 10am", "remind me to submit the form tomorrow at 10am"),
    ("remained me to call dad at 9 PM", "remind me to call dad at 9 PM"), ("reminded me to call dad at 9 PM", "remind me to call dad at 9 PM"),
    ("remind me to drink water everyday at 8 AM", "remind me to drink water every day at 8 AM"),
    ("what remainders do I have today", "what reminders do I have today"),
    ("move with the 6 p.m.", "move it to 6 p.m."), ("move with 6 pm", "move it to 6 pm"),
    ("are the deadline for physics assignment on Friday", "add a deadline for physics assignment on Friday"),
    ("added deadline for physics on Friday", "add a deadline for physics on Friday"),
    ("what's that line do I have", "what deadlines do I have"), ("what dead lines do I have", "what deadlines do I have"),
    ("what's through this week", "what's due this week"), ("what's do this week", "what's due this week"),
    ("what's to this week", "what's due this week"),
    ("what are my calendars today", "what's on my calendar today"), ("what's up my calendar today", "what's on my calendar today"),
    ("give me my daily breath", "give me my daily brief"), ("give me my daily break", "give me my daily brief"), ("daily free", "daily brief"),
    ("review the music", "resume the music"), ("paws the music", "pause the music"), ("pass the music", "pause the music"),
    ("turn the volume on", "turn the volume up"), ("turn the value down", "turn the volume down"),
    ("hi to music island", "hide the music island"), ("hide the music on it", "hide the music island"),
    ("next sung", "next song"), ("clothes Chrome", "close Chrome"),
    ("Diljit the reminder to call mom", "delete the reminder to call mom"), ("the lead the reminder to call mom", "delete the reminder to call mom"),
    ("Diljit, all my reminders", "delete all my reminders"), ("Dilip, all my reminders", "delete all my reminders"),
])
def test_heard_wrong_but_clear(eng, heard, meant):
    want, got = does(eng, meant), does(eng, heard)
    assert want.action not in ("unknown", "_maybe")
    assert (got.action, str(got.args).lower()) == (want.action, str(want.args).lower())
    assert does(eng, "Hey Emerus, " + heard).action == want.action


@pytest.mark.parametrize("said", [
    "remind me to use it for 10 minutes", "remind me to buy a daily break bar at 5 PM", "remind me to log in at 5 PM", "play Diljit Dosanjh",
    "play the news", "remind me to call Dilip at 6 PM", "play Walk In by Drake", "I was waking up at 6", "he reminded me to call",
    "find the amount for rent", "the news at 9", "it's an everyday thing", "remind me to set an amount for rent at 5 PM"])
def test_words_that_are_right_stay_as_they_are(shared, said):
    assert shared.fix_transcript(said, APPS) == said


# ------------------------------------------------- not sure: ask, and do nothing until you say yes
@pytest.mark.parametrize("heard, action", [
    ("walk in", "lockin_on"), ("log in", "lockin_on"), ("clock it", "lockin_on"), ("walk in until 6pm", "lockin_on"), ("start vacation", "start_dictation"),
    ("turn off to not to serve", "dnd_off"), ("turn on the not to serve", "dnd_on"), ("turn off to NASA surfs", "dnd_off"),
    ("clean up my down move", "sort_files")])
def test_unsure_asks_first(eng, heard, action):
    before = dict(eng.s)
    r = eng.handle(heard)
    assert r.expects_answer and r.text.startswith("Did you mean"), r.text
    assert eng.s == before and action not in eng._did
    eng.handle("yes")
    assert action in eng._did


def test_no_does_nothing(eng):
    before = dict(eng.s)
    eng.handle("walk in")
    eng.handle("no")
    assert eng.s == before and not eng.has_pending


@pytest.mark.parametrize("heard", ["Diljit the reminder to call mom", "Diljit, all my reminders"])
def test_a_misheard_delete_still_needs_a_yes(eng, heard):
    eng.handle("remind me to call mom at 9 PM")
    r = eng.handle(heard)
    assert r.expects_answer and "Say yes to confirm" in r.text
    assert len(eng.db.pending_reminders()) == 1


@pytest.mark.parametrize("said", ["close it", "clear it", "council it", "cancer it", "delight it", "elite it", "clear all the minors", "close this winter"])
def test_never_offers_to_delete_or_close(eng, said):
    meant = eng.understanding.might_mean(said)
    assert meant is None or eng.understanding.plan(meant)[0].action not in (
        "followup_cancel", "delete_reminder", "delete_deadline", "close_app", "files_back")


# ------------------------------------------------- learning from you
def test_yes_is_remembered(eng):
    eng.handle("walk in")
    r = eng.handle("yes")
    assert "remember" in r.text and eng.s["learned_words"] == {"walk in": "lock in"}
    eng.handle("unlock")
    r = eng.handle("Hey Emerus, walk in.")
    assert not r.expects_answer and eng._did == ["lockin_on"]


@pytest.mark.parametrize("fix", ["I said take a screenshot", "No, I said take a screenshot.", "no I meant take a screenshot", "I mean take a screenshot"])
def test_correcting_it_teaches_it(eng, fix):
    assert eng.handle("bake a cream pot").text.startswith("Sorry")
    assert eng.is_request(fix)
    r = eng.handle(fix)
    assert eng._did == ["screenshot"] and eng.s["learned_words"] == {"bake a cream pot": "take a screenshot"} and "remember" in r.text
    eng.handle("bake a cream pot")
    assert eng._did == ["screenshot"]


def test_correcting_a_question(eng):
    eng.handle("walk in")
    eng.handle("no, I said what time is it")
    assert eng._did == ["get_time"] and not eng.has_pending
    assert eng.s["learned_words"] == {"walk in": "what time is it"}


def test_what_it_never_learns(eng):
    eng.handle("remind me to call mom at 9 PM")
    for right in ("delete all my reminders", "close Chrome", "remind me to call dad at 8 PM", "play Starboy", "tell me about whales"):
        eng.cancel_pending()
        eng.handle("bake a cream pot")
        eng.handle("I said " + right)
        assert not eng.s["learned_words"], right


def test_only_the_request_just_before_counts(eng):
    eng.handle("bake a cream pot")
    eng.now[0] = NOW + timedelta(minutes=5)
    eng.handle("I said take a screenshot")
    assert not eng.s["learned_words"]
    eng.handle("what time is it")  # understood, so there's nothing to correct
    eng.handle("I said take a screenshot")
    assert not eng.s["learned_words"]


def test_learned_words_need_the_whole_sentence_and_the_wake_word(eng):
    eng.s["learned_words"] = {"walk in": "lock in"}
    assert does(eng, "walk in the park").action != "lockin_on"
    assert not eng.is_request("walk in")


def test_forgetting(eng):
    eng.s["learned_words"] = {"walk in": "lock in"}
    r = eng.handle("forget what you learned")
    assert eng.s["learned_words"] == {} and "forg" in r.text.lower()
    assert eng.handle("walk in").expects_answer


def test_a_damaged_list_is_ignored(eng):
    for bad in (None, [], {"walk in": 3}, {"walk in": "delete all my reminders"}):
        eng.s["learned_words"] = bad
        assert eng.handle("walk in").text.startswith("Did you mean")
        eng.cancel_pending()


# ------------------------------------------------- one misheard verb in front of something it knows
@pytest.mark.parametrize("heard, meant", [
    ("quick Spotify", "quit Spotify"), ("watch Chrome", "launch Chrome"), ("lunch Chrome", "launch Chrome"),
    ("Kenful the reminder to pay the rent", "cancel the reminder to pay the rent"), ("do not disturb Bob", "do not disturb off")])
def test_a_misheard_verb_is_asked_about(shared, heard, meant):
    shared.fix_transcript("x", APPS)
    assert not shared.plan(heard) and shared.might_mean(heard) == meant


@pytest.mark.parametrize("said", ["watch the game", "wash the car", "quick question", "lunch is ready", "catch the bus", "hot the soup", "cook the rice"])
def test_ordinary_verbs_are_left_alone(shared, said):
    shared.fix_transcript("x", APPS)
    assert shared.might_mean(said) is None


@pytest.mark.parametrize("heard, action", [
    ("start a 25 minute primodero", "pomodoro_start"), ("start a 25 minute bomotoro", "pomodoro_start"), ("start a promoter", "pomodoro_start"),
    ("start the Komodo Room", "pomodoro_start"), ("stop the promoter", "pomodoro_stop"), ("show the music on one", "island_show"),
    ("stuff lock in", "lockin_off"), ("open dictation pet", "start_dictation"),
    ("turn to not disturb on", "dnd_on"), ("turn do not disturb one", "dnd_on"), ("started time for 45 minutes", "create_reminder"),
    ("read my deadline", "list_deadlines"), ("play lofi and lock in", "_steps"), ("lock in", "lockin_on"), ("now lock in", "lockin_on")])
def test_more_names_it_mishears(eng, heard, action):
    assert does(eng, heard).action == action


# ------------------------------------------------- while the shark is showing
def test_unclear_commands_get_a_question_without_the_wake_word(eng):
    assert eng.nearly_request("walk in") and eng.nearly_request("watch Chrome") and eng.nearly_request("turn off to not to serve")


def test_room_talk_gets_no_question(eng):
    from pathlib import Path
    talk = [x.strip() for x in Path(__file__).with_name("ordinary_talk.txt").read_text(encoding="utf-8").splitlines() if x.strip()]
    asked = [t for t in talk if not eng.is_request(t) and eng.nearly_request(t)]
    print(asked)
    assert len(asked) <= 0.02 * len(talk), asked

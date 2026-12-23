"""What the speech model writes for "1 PM", "scratch that", "pause" and "reset", and reminders said in any order."""
from datetime import datetime
from pathlib import Path

import pytest

from emerus.assistant import dictation, timeparse
from emerus.assistant.dictation import DictationSession, parse
from emerus.audio.stt import _NOISE
from emerus.compose import talk
from test_misheard import does, eng, shared  # noqa: F401

NOW = datetime(2026, 12, 24, 10, 0).astimezone()


def at(text):
    r = timeparse.resolve(timeparse.parse_when(text, NOW), NOW)
    return r.dt.strftime("%d %H:%M") if r.dt else r.question


@pytest.mark.parametrize("line", (Path(__file__).parent / "loose_reminders.txt").read_text(encoding="utf-8").splitlines())
def test_reminders_in_any_order(eng, line):
    what, when, said = line.split("|")
    got = does(eng, said)
    assert got.action == "create_reminder" and got.args["text"].lower() == what and at(got.args["when_text"]) == when


@pytest.mark.parametrize("heard, when", [
    ("1 PM", "24 13:00"), ("one pm", "24 13:00"), ("4B10.", "24 16:00"), ("Tomorrow 3D10.", "25 15:00"), ("3.30 BN.", "24 15:30"), ("3.30pm", "24 15:30"),
    ("330BHEM", "24 15:30"), ("1 15 B10.", "24 13:15"), ("12 B.M.", "24 12:00"), ("To be him.", "24 14:00"), ("One beat him.", "24 13:00"),
    ("It be him.", "24 20:00"), ("Tomorrow to beat him.", "25 14:00"), ("11 AM", "24 11:00"), ("1 o'clock pm", "24 13:00")])
def test_an_answer_with_a_time(heard, when):
    assert at(heard) == when


@pytest.mark.parametrize("text", ["send 2 DMs", "I got 3 dms", "it will be him", "play 2 be him", "page 40 m long"])
def test_other_numbers_are_not_times(text):
    assert timeparse.spoken_times(text) == text


def test_two_requests_stay_two(eng):
    steps = eng.understanding.plan("pause the music and remind me to stretch in 10 minutes")
    assert [x.action for x in steps] == ["music_pause", "create_reminder"]


@pytest.mark.parametrize("said, action", [
    ("pause", "music_pause"), ("pause spotify", "music_pause"), ("spotify pause", "music_pause"), ("Hey Emerus, board.", "music_pause"), ("Bose, Spotify.", "music_pause"),
    ("post the song", "music_pause"), ("next", "music_next"), ("next on spotify", "music_next"), ("Nick Thong.", "music_next"), ("reset", "again"), ("reset spotify", "again"),
    ("reset the song", "again"), ("we set the song", "again"), ("from the start", "again"), ("close spotify", "close_app")])
def test_music_words(eng, said, action):
    got = does(eng, said)
    assert got.action == ("music_previous" if action == "again" else action) and bool(got.args.get("again")) == (action == "again")


@pytest.mark.parametrize("said", ["pause", "next", "reset"])
def test_once_you_are_talking_to_it_no_name_is_needed(eng, said):
    assert eng.is_request(said)


def test_reset_is_not_for_everything(eng):
    assert not eng.understanding.plan("reset my password") and not eng.understanding.plan("reset the timer")


@pytest.mark.parametrize("kind, heard", [(k, h) for k, hs in {
    "undo": ["scratch that", "Gratch that.", "Crash that.", "crutch the last line.", "Scratch the left line.", "Oh, scratch that.", "undo that", "Delete that!"],
    "newline": ["New line.", "Next line.", "newline"], "paragraph": ["New paragraph.", "New Balagra", "new pedagra"],
    "stop": ["Stop dictation.", "and dictation.", "Stop the decision.", "Indictation."],
    "text": ["Catch that.", "Watch that.", "I like that.", "Match that.", "I had to scratch that itch.", "Buy a new line of shoes.", "Do that.", "New life.", "Delete that file.",
             "We need to stop the decision before Monday.", "Remove that from the list.", "Close the door."]}.items() for h in hs])
def test_dictation_phrases(kind, heard):
    assert parse(heard).kind == kind


@pytest.mark.parametrize("said, text", [
    (["Buy milk.", "Buy eggs. Gratch that."], "Buy milk."), (["Buy milk.", "Gratch that. Buy eggs."], "Buy eggs."), (["One. New line. Two. Three."], "One.\nTwo. Three."),
    (["Mr. Shah came. He left."], "Mr. Shah came. He left."), (["Live as kings in peace."], "Live as kings in peace.")])
def test_phrases_next_to_text(said, text):
    s = DictationSession(lambda: ["C:/Users/me/Documents"])
    for x in said:
        s.handle(x)
    assert s.text == text


def test_saving_when_misheard(tmp_path):
    folder = tmp_path / "Documents"
    folder.mkdir()
    s = DictationSession(lambda: [str(folder)])
    s.handle("hello")
    assert "homework.txt" in s.handle("Live it as homework in document.")[0]


def test_the_email_draft_too():
    assert talk.edit("Gratch that.").what == "undo" and talk.edit("I had to scratch that itch.") is None


def test_the_pad_tells_the_speech_model(eng):
    assert eng.pad_hint().endswith(dictation.HINT) and dictation.HINT not in eng.dictation_hint()


def test_notes_about_sound_are_not_words():
    assert _NOISE.sub("", "Undo that. [silence]").strip() == "Undo that." and not _NOISE.sub("", "[sound of a man").strip()

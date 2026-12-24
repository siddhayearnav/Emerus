"""Asking for a picture or a video of the screen, in slang too (captures.txt)."""
from pathlib import Path

import pytest

from emerus.assistant.actions import Intent, ValidationError, validate
from test_misheard import eng, shared  # noqa: F401
from test_wordings import U, understood

HERE = Path(__file__).parent
WITH_NAMES = [x for x in (HERE / "captures.txt").read_text(encoding="utf-8").splitlines() if x]


@pytest.fixture
def on(monkeypatch):
    now = [False]
    monkeypatch.setattr(U, "recording", lambda: now[0])
    return now


def test_every_way_to_ask(on):
    want, wrong = "", []
    for line in WITH_NAMES:
        if line.startswith("# "):
            on[0] = line.startswith("# recording: ")
            want = line.split()[-1]
            continue
        got = understood(line)
        if [g.action for g in got] != [want]:
            wrong.append((want, line, got))
    assert not wrong


def test_other_talk_is_left_alone(on):
    for on[0] in (False, True):
        said = (HERE / "not_captures.txt").read_text(encoding="utf-8").splitlines()
        assert not [s for s in said if any(g.action == "screenshot" or g.action.startswith("record_") for g in understood(s))]


@pytest.mark.parametrize("said", ["stop", "cut it", "that's a wrap", "done", "save it"])
def test_these_mean_something_else_when_nothing_is_recorded(on, said):
    assert not any(g.action.startswith("record_") for g in understood(said))


def test_with_other_requests(on):
    assert [g.action for g in understood("open spotify and start recording")] == ["open_app", "record_start"]
    assert [g.action for g in understood("stop recording and take a screenshot")] == ["record_stop", "screenshot"]


def test_start_stop_and_twice(eng):
    now = [False]
    eng.recording = eng.understanding.recording = lambda: now[0]
    try:
        r = eng.handle("stop recording")
        assert r.after is None and "isn't being recorded" in r.text
        assert eng.handle("yo record my screen").after == "record_start"
        now[0] = True
        assert eng.handle("record my screen").after is None
        assert eng.handle("cut").after == "record_stop"
    finally:
        eng.understanding.recording = lambda: False


def test_record_this_needs_the_name_but_record_my_screen_does_not(eng):
    assert not eng.is_request("record this") and eng.is_request("record this", asked=True)
    assert eng.is_request("record my screen") and eng.is_request("stop recording")


def test_the_language_model_cannot_start_one():
    with pytest.raises(ValidationError):
        validate(Intent("record_start", {}, "llm"))


def test_stop_the_recording_is_clear_enough_alone(eng):  # noqa: F811
    now = [True]
    eng.recording = eng.understanding.recording = lambda: now[0]
    try:
        for said in ("Stop the recording.", "stop recording", "Can you stop the recording?", "end the recording"):
            assert eng.ends_recording(said), said
        for said in ("Stop.", "cut", "stop the music", "I stopped the recording yesterday", "stop recording my mic", "she broke the record"):
            assert not eng.ends_recording(said), said
        now[0] = False
        assert not eng.ends_recording("stop the recording")
    finally:
        eng.understanding.recording = lambda: False

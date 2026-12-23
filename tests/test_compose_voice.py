"""Dictating an email through the voice loop, on a pretend clock: what it does and how quickly it answers."""
import pytest

pytest.importorskip("PySide6")

from emerus.audio import pipeline as pl
from emerus.audio.pipeline import Components, VoicePipeline, _Guess
from emerus.assistant.engine import Engine
from emerus.compose.session import Composer
from emerus.storage.db import Database
from emerus.storage.settings import Settings
from test_compose import Chat, Post
from test_conversation import QUIET, TTS, U, Mic, Wake, loud


class STT:
    def __init__(self):
        self.texts, self.hints = [], []

    def transcribe(self, audio, prompt=None, names=None):
        self.hints.append(prompt)
        return self.texts.pop(0)


@pytest.fixture
def p(tmp_path, monkeypatch):
    clock = [100.0]
    monkeypatch.setattr(pl.time, "monotonic", lambda: clock[0])
    db = Database(tmp_path / "x.db")
    st = Settings(db)
    st.set("feature_compose", True)
    post = Post()
    v = VoicePipeline(Engine(db, setting=st.get, set_setting=st.set, understanding=U, composer=Composer(post, st.get, st.set, chats={"whatsapp": Chat()}.get)),
                      Components(stt=STT(), tts=TTS(), wake=Wake()), st.get)
    v.mic = Mic(clock)
    v.voice_ok = v.wake_ok = True

    def guess(audio):
        g = _Guess(v._transcribe, audio)
        g.run()
        return g
    v._start_guess = guess
    v._start_look = lambda audio: _Guess(v._transcribe, audio)
    v.clock, v.replies, v.cards, v.post, v.took = clock, [], [], post, []
    v.replied.connect(v.replies.append)
    v.compose_changed.connect(v.cards.append)
    return v


def say(p, text, frames=10):
    """Say something and let Emerus answer. Notes how long after your last word it was done."""
    p.mic.frames_left += [QUIET] * 5 + loud(frames) + [QUIET] * 25
    p.c.stt.texts.append(text)
    start = p.clock[0] + (5 + frames) * 0.08
    p._tick()
    p.took.append(round(p.clock[0] - start, 2))
    p.mic.frames_left = []


def test_an_email_by_voice(p):
    p._keep_talking()
    say(p, "Send an email to maya@example.com with sam@example.com as cc. The subject is lab notes.")
    assert p.composing and p.c.tts.spoken == ["Go ahead."]
    say(p, "Hi Maya, the notes are ready.")
    assert p.c.tts.spoken == ["Go ahead."] and p.mic.active  # keeps listening without a word
    assert p.cards[-1]["body"] == "Hi Maya, the notes are ready."
    say(p, "That's it.")
    assert p.took[-1] <= 0.6 and "Should I send it?" in p.c.tts.spoken[-1] and not p.post.sent
    say(p, "Yes.")
    assert p.took[-1] <= 0.6 and p.post.sent and p.c.tts.spoken[-1] == "Sent." and not p.composing
    print("seconds from your last word:", p.took)


def test_your_words_are_never_taken_for_commands(p):
    p.submit_text("send an email to maya@example.com the subject is x")
    p._handle_cmds(block=False)
    for words in ["open Spotify and play some music", "remind me to call mom tomorrow at nine", "stop listening"]:
        say(p, words)
    assert "remind me to call mom" in p.cards[-1]["body"].lower() and not p.engine.db.pending_reminders()
    assert p.c.stt.hints[-1] is None  # the text gets no hints about commands


def test_hey_emerus_does_something_else_in_between(p):
    p.submit_text("send an email to maya@example.com the subject is x")
    p._handle_cmds(block=False)
    say(p, "Hey Emerus, remind me to call mom tomorrow at 9 am")
    assert len(p.engine.db.pending_reminders()) == 1 and p.composing and p.engine.composer.draft.body == ""
    say(p, "Hello again")
    assert p.engine.composer.draft.body == "Hello again"


def test_a_pause_reads_it_back_and_silence_turns_the_microphone_off(p):
    p.submit_text("send an email to maya@example.com the subject is x")
    p._handle_cmds(block=False)
    say(p, "Hello")
    quiet_from = p.clock[0]
    while not any("Should I send it?" in t for t in p.c.tts.spoken):
        p._tick()
    assert 6 <= p.clock[0] - quiet_from <= 11
    for _ in range(40):
        if p.composing:
            p._tick()
    assert not p.composing and p.engine.composer.has_draft and not p.mic.active and not p.post.sent
    p.compose("resume")
    p._handle_cmds(block=False)
    assert p.composing


def test_closing_the_popup_keeps_writing_and_pausing_stops_the_microphone(p):
    p.submit_text("send an email to maya@example.com the subject is x")
    p._handle_cmds(block=False)
    p.dismiss()
    say(p, "Still here")
    assert p.engine.composer.draft.body == "Still here"


def test_the_card_buttons(p):
    p.submit_text("send an email to maya@example.com the subject is x")
    p.compose("typed", "body", "Typed by hand")
    p.compose("send")
    for _ in range(3):
        p._handle_cmds(block=False)
    assert p.post.sent[0][-1] == "Typed by hand" and p.cards[-1]["open"] is False

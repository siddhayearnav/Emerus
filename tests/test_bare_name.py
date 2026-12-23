"""Just "Emerus" wakes it. The speech model writes "Emerus" for many similar words, so it listens twice."""

import numpy as np
import pytest

from emerus.audio.wakephrase import NAME_PROMPT, PROMPT, WakePhrase, match_wake


class Ears:
    """Writes `first` when told to expect "Emerus", and `second` when told similar words too."""

    ready = True

    def __init__(self, first, second):
        self.first, self.second, self.prompts = first, second, []

    def check(self):
        return True, "ok"

    def transcribe(self, audio, prompt=None, names=None):
        self.prompts.append(prompt)
        return self.second if prompt == NAME_PROMPT else self.first


def hear(w, loud=0.6):
    quiet = np.zeros(1280, dtype=np.int16)
    noise = np.random.default_rng(1).normal(0, 6000, 1280).astype(np.int16)
    frames = [quiet] * 10 + [noise] * int(loud / 0.08) + [quiet] * 10
    return any([w.detect(f) for f in frames])


@pytest.mark.parametrize("first, second", [("Emerus.", "Emerus."), ("Emerus!", "Emmaus."), ("Emeris", "Emerus")])
def test_the_name_alone_wakes_it(first, second):
    w = WakePhrase(Ears(first, second))
    assert hear(w)
    assert w.remainder == "" and w.audio is not None and not w.cut_off


@pytest.mark.parametrize("second", ["Memories.", "Emma.", "America.", "Merits.", "Numerous.", "Humorous.", "Emirates.", "Embers.", "Emerson.", "Emperor.", ""])
def test_similar_words_do_not(second):
    assert not hear(WakePhrase(Ears("Emerus.", second)))


def test_other_talk_is_heard_only_once():
    w = WakePhrase(Ears("What a nice day.", "Emerus."))
    assert not hear(w)
    assert NAME_PROMPT not in w.stt.prompts


def test_similar_words_before_a_sentence_do_not_wake_it():
    assert not hear(WakePhrase(Ears("Emerus are nice.", "Memories are nice.")))
    w = WakePhrase(Ears("Emerus, lock in.", "Emerus, lucky."))
    assert hear(w) and w.remainder == "lock in"


@pytest.mark.parametrize("second", ["What time is it?", "Emma, Emerus. What time is it?"])  # both really happened
def test_a_second_listen_that_drops_or_doubles_the_name(second):
    w = WakePhrase(Ears("Emerus, what time is it?", second))
    assert hear(w) and w.remainder == "what time is it"
    assert not hear(WakePhrase(Ears("Emerus, what time is it?", "Emma, what time is it?")))


def test_hey_emerus_needs_no_second_listen():
    w = WakePhrase(Ears("Hey Emerus, lock in.", ""))
    assert hear(w) and NAME_PROMPT not in w.stt.prompts


def test_yo_emerus_is_gone():
    assert match_wake("Yo Emerus.") is None and match_wake("Yo Emerus, play some jazz") is None
    assert "Yo" not in PROMPT
    assert "Yo" not in WakePhrase(Ears("", "")).check()[1]

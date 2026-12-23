"""Speech recognition uses fewer threads while other programs need the processor."""

import os
import time

import numpy as np

from emerus.audio import load
from emerus.audio.load import ProcessorLoad, threads_for
from emerus.audio.stt import SpeechToText


def test_all_threads_when_the_computer_is_free():
    assert threads_for(8, 0.5, 12) == 8


def test_fewer_threads_next_to_a_game():
    assert threads_for(8, 3, 12) == 6
    assert threads_for(8, 8, 12) == 4
    assert threads_for(4, 2, 4) == 2


def test_never_none_and_never_more_than_asked():
    assert threads_for(6, 99, 12) == 4
    assert threads_for(1, 0, 12) == 1


def test_the_busiest_recent_look_counts_and_emerus_itself_does_not(monkeypatch):
    p = ProcessorLoad()
    p.cores = 12
    assert p.threads(6) == 6  # nothing known yet
    clock, busy, own = [0.0], [100.0], [5.0]
    monkeypatch.setattr(load, "busy_seconds", lambda: busy[0])
    monkeypatch.setattr(load.time, "perf_counter", lambda: clock[0])
    monkeypatch.setattr(load.time, "process_time", lambda: own[0])
    p.look()
    for total, mine in ((9, 1), (6, 6), (6, 6)):  # a game using 8 cores for a second, then only Emerus
        clock[0] += 1
        busy[0] += total
        own[0] += mine
        p.look()
    assert p.threads(6) == 4
    clock[0] += 1
    p.look()  # the game's second is forgotten
    assert p.threads(6) == 6


def test_reads_this_computer():
    a = load.busy_seconds()
    end = time.perf_counter() + 0.3
    while time.perf_counter() < end:
        pass
    assert a is not None and load.busy_seconds() > a
    load.stay_quick()  # must never fail


def test_the_model_gets_the_current_number(monkeypatch):
    used = []

    class Model:
        def transcribe(self, audio, n_threads, **kw):
            used.append(n_threads)
            return []

    s = SpeechToText(os.devnull, threads=6)
    s._model = Model()
    monkeypatch.setattr(s._load, "threads", lambda most: 3)
    s.transcribe(np.zeros(16000, np.int16))
    assert used == [3]

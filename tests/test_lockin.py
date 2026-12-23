"""Hey Emerus wake phrase, lock-in mode, and the site blocker."""

import urllib.request
from datetime import datetime, timedelta

import numpy as np
import pytest

from emerus.assistant import features
from emerus.assistant.engine import Engine
from emerus.audio.wakephrase import WakePhrase, match_wake
from emerus.focus.siteblock import PacServer, is_blocked, normalize_site, pac_script
from emerus.storage.db import Database
from emerus.storage.settings import Settings

NOW = datetime(2026, 12, 18, 14, 0)


@pytest.mark.parametrize("text,rest", [
    ("Hey Emerus.", ""),
    ("Yo, Emerus!", ""),
    ("hey emeris", ""),
    ("Hey Emerus, lock in.", "lock in"),
    ("Emerus lock in", "lock in"),
    ("Yo Emerus play some jazz", "play some jazz"),
])
def test_wake_phrase_matches(text, rest):
    assert match_wake(text) == rest


@pytest.mark.parametrize("text", ["Emerus", "hey there", "America is big", "I was talking about emeralds", ""])
def test_wake_phrase_ignores_other_speech(text):
    assert match_wake(text) is None


class FakeSTT:
    ready = True

    def __init__(self, text):
        self.text = text
        self.prompts = []

    def check(self):
        return True, "ok"

    def transcribe(self, audio, prompt=None):
        self.prompts.append(prompt)
        return self.text


def _feed(w, seconds_loud):
    quiet = np.zeros(1280, dtype=np.int16)
    loud = np.random.default_rng(1).normal(0, 6000, 1280).astype(np.int16)
    hits = [w.detect(quiet) for _ in range(10)]
    hits += [w.detect(loud) for _ in range(int(seconds_loud / 0.08))]
    hits += [w.detect(quiet) for _ in range(10)]
    return any(hits)


def test_wake_detector_end_to_end():
    w = WakePhrase(FakeSTT("Hey Emerus, lock in."))
    assert _feed(w, 0.7)
    assert w.remainder == "lock in" and not w.cut_off
    assert "Emerus" in w.stt.prompts[-1]
    w2 = WakePhrase(FakeSTT("so anyway I told her"))
    assert not _feed(w2, 1.0)


# --------------------------------------------------------------------- lock-in
@pytest.fixture
def env(tmp_path):
    db = Database(tmp_path / "l.db")
    cfg = Settings(db)

    class Music:
        stopped = 0

        def stop(self):
            Music.stopped += 1
            return True

        def available(self):
            return True, ""

        def find(self, q):
            return []

        def resume(self):
            return True

    m = Music()
    eng = Engine(db, music=m, clock=lambda: NOW, setting=cfg.get, set_setting=cfg.set)
    return eng, cfg, m


def test_lockin_needs_feature(env):
    eng, cfg, _ = env
    assert "turned off" in eng.handle("emerus lock in").text


def test_lockin_holds_alerts_but_music_allowed(env):
    eng, cfg, m = env
    cfg.set("feature_lockin", True)
    r = eng.handle("hey emerus lock in for 2 hours")
    assert r.after == "lockin" and "Locked in" in r.text
    assert features.lockin_active(cfg.get, NOW + timedelta(minutes=119))
    assert not features.lockin_active(cfg.get, NOW + timedelta(minutes=121))
    assert features.holding_alerts(cfg.get, NOW)
    assert m.stopped == 0
    assert "isn't" not in eng.handle("resume the music").text and "blocked" not in eng.handle("resume").text
    r = eng.handle("unlock")
    assert r.after == "unlock" and not features.lockin_active(cfg.get, NOW)


def test_lockin_can_block_music(env):
    eng, cfg, m = env
    cfg.set("feature_lockin", True)
    cfg.set("lockin_block_music", True)
    eng.handle("lock in")
    assert m.stopped == 1
    assert "blocked" in eng.handle("play jazz").text
    assert "blocked" in eng.handle("resume").text


# ----------------------------------------------------------------- site blocker
def test_normalize_site():
    assert normalize_site("https://www.Instagram.com/reels?x=1") == "instagram.com"
    assert normalize_site("m.youtube.com") == "m.youtube.com"
    assert normalize_site("not a site") is None
    assert normalize_site("javascript:alert(1)") is None


def test_is_blocked_covers_subdomains():
    assert is_blocked("www.instagram.com", ["instagram.com"])
    assert is_blocked("i.instagram.com", ["instagram.com"])
    assert not is_blocked("notinstagram.com", ["instagram.com"])


def test_pac_only_proxies_blocked_sites():
    js = pac_script(["instagram.com"], 5555)
    assert "PROXY 127.0.0.1:5555" in js and "return 'DIRECT'" in js


def test_pac_server_is_loopback_and_refuses_blocked(monkeypatch):
    from emerus import netguard

    s = PacServer(["instagram.com"])
    try:
        assert s.httpd.server_address[0] == "127.0.0.1"
        body = urllib.request.urlopen(s.pac_url, timeout=3).read().decode()
        assert "instagram.com" in body
        req = urllib.request.Request(f"http://127.0.0.1:{s.port}/anything", headers={"Host": "instagram.com"})
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(req, timeout=3)
        assert e.value.code == 403
    finally:
        s.close()
    assert netguard  # imported to make sure the guard module loads alongside

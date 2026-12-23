"""App launcher, do not disturb, and dictation pad."""

from datetime import datetime, timedelta

import pytest

from emerus.assistant import apps, dictation, features, rules
from emerus.assistant.dictation import DictationSession
from emerus.assistant.engine import Engine
from emerus.storage.db import Database
from emerus.storage.settings import Settings

NOW = datetime(2026, 3, 10, 14, 0)


@pytest.fixture
def env(tmp_path):
    db = Database(tmp_path / "t.db")
    cfg = Settings(db)
    launched = []
    eng = Engine(db, clock=lambda: NOW, setting=cfg.get, set_setting=cfg.set, launcher=launched.append)
    return eng, cfg, launched, tmp_path


# ---------------------------------------------------------------- app launcher
def _add_apps(cfg, tmp_path, *names):
    entries = []
    for n in names:
        f = tmp_path / f"{n}.lnk"
        f.write_text("x")
        entries.append({"name": n, "path": str(f)})
    cfg.set("approved_apps", entries)


def test_launcher_off_by_default(env):
    eng, cfg, launched, tmp = env
    _add_apps(cfg, tmp, "Spotify")
    r = eng.handle("open spotify")
    assert "turned off" in r.text and launched == []


def test_launcher_opens_only_approved(env):
    eng, cfg, launched, tmp = env
    cfg.set("feature_app_launcher", True)
    _add_apps(cfg, tmp, "Spotify", "Visual Studio Code")
    assert eng.handle("open spotify").text == "Opening Spotify."
    assert launched[-1].name == "Spotify"
    r = eng.handle("open cmd")
    assert "isn't on your approved app list" in r.text
    assert len(launched) == 1


def test_launcher_asks_when_ambiguous(env):
    eng, cfg, launched, tmp = env
    cfg.set("feature_app_launcher", True)
    _add_apps(cfg, tmp, "Chrome Work", "Chrome Personal")
    r = eng.handle("open chrome")
    assert r.expects_answer and "Which one" in r.text and launched == []
    assert eng.handle("the second one").text == "Opening Chrome Personal."


def test_validate_entry(tmp_path):
    exe = tmp_path / "a.exe"
    exe.write_text("x")
    assert apps.validate_entry("A", str(exe)) is None
    bat = tmp_path / "a.bat"
    bat.write_text("x")
    assert apps.validate_entry("A", str(bat))  # scripts are refused
    assert apps.validate_entry("A", str(tmp_path / "missing.exe"))


# -------------------------------------------------------------- do not disturb
def test_dnd_rules():
    assert rules.match("do not disturb for 2 hours").args == {"minutes": 120}
    assert rules.match("turn off do not disturb").action == "dnd_off"
    assert rules.match("turn on dnd").action == "dnd_on"


def test_dnd_on_off(env):
    eng, cfg, _, _ = env
    assert "turned off" in eng.handle("turn on do not disturb").text
    cfg.set("feature_dnd", True)
    eng.handle("do not disturb for 1 hour")
    assert features.dnd_active(cfg.get, NOW)
    assert not features.dnd_active(cfg.get, NOW + timedelta(minutes=61))
    eng.handle("turn on do not disturb")
    assert cfg.get("dnd_until") == "on"
    assert features.dnd_active(cfg.get, NOW + timedelta(days=3))
    assert eng.handle("turn off do not disturb").text == "Do not disturb is off."
    assert not features.dnd_active(cfg.get, NOW)


def test_dnd_inactive_when_feature_off(env):
    _, cfg, _, _ = env
    cfg.set("dnd_until", "on")
    assert not features.dnd_active(cfg.get, NOW)


def test_urgent_labels():
    assert features.is_urgent_alert("due")
    assert features.is_urgent_alert("1d,2h")
    assert not features.is_urgent_alert("3d,1d")


# ------------------------------------------------------------------- dictation
def test_start_dictation_needs_feature(env):
    eng, cfg, _, _ = env
    assert "turned off" in eng.handle("start dictation").text
    cfg.set("feature_dictation", True)
    r = eng.handle("start brainstorming")
    assert r.after == "dictation"


def test_dictation_text_and_commands():
    s = DictationSession(allowed_folders=lambda: [])
    s.handle("an app that waters plants")
    s.handle("new line")
    s.handle("it texts you")
    s.handle("scratch that")
    s.handle("it sends a notification")
    assert s.text == "an app that waters plants\nit sends a notification"


def test_dictation_save_confirms_and_never_overwrites(tmp_path):
    docs = tmp_path / "Documents"
    docs.mkdir()
    s = DictationSession(allowed_folders=lambda: [str(docs)])
    s.handle("first idea")
    reply, ask = s.handle("save as plant ideas in documents")
    assert ask and str(docs / "plant ideas.txt") in reply
    assert not (docs / "plant ideas.txt").exists()
    reply, _ = s.handle("yes")
    assert (docs / "plant ideas.txt").read_text(encoding="utf-8") == "first idea\n"
    # Saving again over the same name needs "replace".
    s.handle("second idea")
    reply, ask = s.handle("save as plant ideas in documents")
    assert "already exists" in reply
    reply, _ = s.handle("yes")
    assert "didn't save" in reply
    assert (docs / "plant ideas.txt").read_text(encoding="utf-8") == "first idea\n"
    s.handle("save as plant ideas in documents")
    s.handle("replace")
    assert "second idea" in (docs / "plant ideas.txt").read_text(encoding="utf-8")


def test_dictation_refuses_unapproved_folder(tmp_path):
    s = DictationSession(allowed_folders=lambda: [str(tmp_path / "Documents")])
    s.handle("idea")
    reply, ask = s.handle("save as x in windows")
    assert "isn't an approved folder" in reply and not ask


def test_dictation_non_answer_keeps_words(tmp_path):
    docs = tmp_path / "Documents"
    docs.mkdir()
    s = DictationSession(allowed_folders=lambda: [str(docs)])
    s.handle("idea one")
    s.handle("save as notes in documents")
    reply, _ = s.handle("and also idea two")
    assert "added that" in reply and s.text.endswith("idea two")
    assert not (docs / "notes.txt").exists()


@pytest.mark.parametrize("name,ok", [("ideas", True), ("../../evil", True), ("CON", False), ("", False), ("a" * 80, False)])
def test_safe_filename(name, ok):
    out = dictation.safe_filename(name)
    assert (out is not None) == ok
    if out:
        assert "/" not in out and "\\" not in out and ".." not in out and out.endswith(".txt")

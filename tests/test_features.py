from datetime import datetime, timedelta

import pytest

from emerus.assistant import features
from emerus.assistant.engine import Engine
from emerus.storage.db import Database

NOW = datetime(2026, 12, 16, 8, 0).astimezone()  # Wednesday


@pytest.fixture
def env(tmp_path):
    db = Database(tmp_path / "f.db")
    cfg = {"feature_deadlines": True, "feature_daily_brief": True, "deadline_alerts": ["3d", "1d", "2h"],
           "daily_brief_time": "08:00", "daily_brief_last": ""}
    eng = Engine(db, clock=lambda: NOW, setting=cfg.get)
    return eng, db, cfg


def test_deadline_from_natural_phrase(env):
    eng, db, _ = env
    r = eng.handle("Physics assignment due Friday 11:59 PM")
    assert "Physics assignment" in r.text and "Friday at 11:59 PM" in r.text
    d = db.pending_deadlines()[0]
    assert d.due_at == (NOW + timedelta(days=2)).replace(hour=23, minute=59)
    assert d.alerts_sent == {"3d"}  # 3 days before was already in the past
    assert "1 day, 2 hours" in r.text


def test_deadline_asks_for_time(env):
    eng, db, _ = env
    r = eng.handle("add deadline essay draft due tomorrow")
    assert r.expects_answer and "due" in r.text
    eng.handle("5 pm")
    assert db.pending_deadlines()[0].title == "essay draft"


def test_deadline_alerts_fire_once(env):
    eng, db, _ = env
    eng.handle("chem lab report due friday at 11:59 pm")
    d = db.pending_deadlines()[0]
    t = d.due_at - timedelta(days=1) + timedelta(minutes=1)
    alerts = features.due_deadline_alerts(db, t, ["3d", "1d", "2h"])
    assert len(alerts) == 1 and "1d" in alerts[0][1]
    for dl, label, _ in alerts:
        for lb in label.split(","):
            db.mark_deadline_alert(dl.id, lb)
    assert features.due_deadline_alerts(db, t, ["3d", "1d", "2h"]) == []


def test_list_and_delete_deadlines(env):
    eng, db, _ = env
    eng.handle("Physics assignment due Friday 11:59 PM")
    assert "1 deadline" in eng.handle("what's due this week").text
    eng.handle("delete the deadline for physics")
    eng.handle("yes")
    assert db.pending_deadlines() == []


def test_features_can_be_turned_off(env):
    eng, db, cfg = env
    cfg["feature_deadlines"] = False
    cfg["feature_daily_brief"] = False
    assert "turned off" in eng.handle("Physics assignment due Friday 11:59 PM").text
    assert db.pending_deadlines() == []
    assert "turned off" in eng.handle("brief me").text


def test_daily_brief(env):
    eng, db, cfg = env
    eng.handle("remind me to call mom at 5 pm")
    eng.handle("Physics assignment due Friday 11:59 PM")
    text = eng.handle("what's my day").text
    assert "Good morning" in text and "call mom" in text and "Physics assignment" in text
    assert features.brief_is_due(cfg.get, NOW + timedelta(minutes=5))
    cfg["daily_brief_last"] = NOW.date().isoformat()
    assert not features.brief_is_due(cfg.get, NOW + timedelta(minutes=5))
    cfg["daily_brief_last"] = ""
    assert not features.brief_is_due(cfg.get, NOW - timedelta(hours=1))

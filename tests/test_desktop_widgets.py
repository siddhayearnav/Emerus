"""The desktop widgets: what they list, and the X that waits for the mouse."""

import os
from datetime import datetime, timedelta

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")

from PySide6.QtWidgets import QApplication, QLabel

from emerus.storage.db import Database
from emerus.storage.settings import Settings
from emerus.ui import desktop_widgets as dw

NOW = datetime(2026, 12, 23, 15, 0).astimezone()


@pytest.fixture
def make(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(dw, "now_local", lambda: NOW)
    db = Database(tmp_path / "x.db")
    s = Settings(db)
    s.set("feature_deadlines", True)
    made = []

    def build(key):
        w = dw.DesktopWidget(key, s, db, lambda _k: None)
        w.refresh()
        made.append(w)
        return w, [x.text() for x in w.frame.findChildren(QLabel) if x.text()]
    build.db, build.settings = db, s
    yield build
    for w in made:
        w.deleteLater()
    app.processEvents()


def test_short_times():
    for delta, said in ((timedelta(seconds=-5), "Now"), (timedelta(minutes=20), "in 20 min"),
                        (timedelta(minutes=59, seconds=50), "in 1 hour"), (timedelta(hours=3), "6:00 PM"),
                        (timedelta(days=1), "Tomorrow"), (timedelta(days=6), "Tue"), (timedelta(days=12), "Jan 4")):
        assert dw.when(NOW + delta, NOW) == said


def test_today_is_one_timeline(make):
    make.db.add_reminder("Call the bank", NOW + timedelta(minutes=20))
    make.db.add_reminder("Water plants", NOW + timedelta(days=1))
    make.db.add_reminder("Next month", NOW + timedelta(days=30))
    make.db.add_deadline("Lab report", NOW + timedelta(hours=8))
    _w, seen = make("today")
    order = [seen.index(x) for x in ("Wednesday", "23 Dec", "Call the bank", "Lab report", "Water plants")]
    assert order == sorted(order) and "Deadline, 8h left" in seen and "Next month" not in seen
    make.settings.set("feature_deadlines", False)
    assert "Lab report" not in make("today")[1]


def test_empty_and_full_days(make):
    assert "Nothing left today." in make("today")[1]
    for i in range(8):
        make.db.add_reminder(f"r{i}", NOW + timedelta(minutes=5 + i))
    seen = make("today")[1]
    assert "3 more" in seen and "r4" in seen and "r5" not in seen


def test_the_x_waits_for_the_mouse(make):
    w, _ = make("reminders")
    assert w.close_button.isHidden()


def test_headers_have_no_icon(make):
    for key in dw.WIDGETS:
        w, _seen = make(key)
        top = w.frame.layout().itemAt(0).layout()
        assert [top.itemAt(i).widget() for i in range(top.count())] == [w.title, w.close_button]

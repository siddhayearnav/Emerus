"""The desktop widgets: what they list, and the X that waits for the mouse."""

import os
from datetime import datetime, timedelta

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")

from PySide6.QtWidgets import QApplication, QCheckBox, QLabel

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


# ---------------------------------------------------------------- the checklist in the shark's mouth
@pytest.fixture
def jaws(make, monkeypatch):
    def build():
        told = []
        w = dw.JawsWidget("checklist", make.settings, make.db, lambda _k: None, on_toggle=lambda: told.append(1))
        w.refresh()
        w.told = told
        return w
    build.db = make.db
    return build


def food(w):
    return [b.text() for b in w.frame.findChildren(QCheckBox)]


def eat(w, i=0):
    w.frame.findChildren(QCheckBox)[i].click()


def test_a_checked_task_gets_eaten_and_the_mouth_closes(jaws):
    for n in ("Gym", "Read", "Bread & milk"):
        jaws.db.add_checklist_task(n)
    w = jaws()
    tall = w.height()
    assert food(w) == ["Gym", "Read", "Bread && milk"] and w.frame.count == "0/3"
    eat(w)
    assert w.frame.count == "1/3" and w.told == [1] and jaws.db.checklist(NOW.date())[0].done
    w.refresh()
    assert len(food(w)) == 3  # still there for a moment
    w._chew.timeout.emit()
    assert food(w) == ["Read", "Bread && milk"] and w.height() == tall - w.ROW
    eat(w), eat(w, 1), w._chew.timeout.emit()
    assert not w.frame.open and "3/3" in w.frame.note and food(w) == []
    assert not w.grab().isNull()


def test_a_wrong_click_can_be_undone(jaws):
    jaws.db.add_checklist_task("Gym")
    w = jaws()
    eat(w), eat(w), w._chew.timeout.emit()
    assert food(w) == ["Gym"] and w.frame.open and not jaws.db.checklist(NOW.date())[0].done


def test_no_tasks_and_too_many(jaws):
    w = jaws()
    assert w.frame.open and any("hungry" in x.text() for x in w.frame.findChildren(QLabel))
    for i in range(9):
        jaws.db.add_checklist_task(f"Task {i} " + "with a long name " * 5)
    w.refresh()
    assert len(food(w)) == w.ROWS and all(t.endswith("…") for t in food(w))
    assert any(x.text() == "3 more" for x in w.frame.findChildren(QLabel))


def test_tomorrow_it_is_hungry_again(jaws, monkeypatch):
    jaws.db.add_checklist_task("Gym")
    w = jaws()
    eat(w), w._chew.timeout.emit()
    assert not w.frame.open
    monkeypatch.setattr(dw, "now_local", lambda: NOW + timedelta(days=1))
    w.refresh()
    assert w.frame.open and food(w) == ["Gym"]


def finish(w):
    for i in range(len(food(w))):
        eat(w, i)
    w._chew.timeout.emit()


def test_the_last_task_makes_it_chomp(jaws, monkeypatch):
    monkeypatch.setattr("emerus.ui.jaws.animations_on", lambda: True)
    jaws.db.add_checklist_task("Gym")
    jaws.db.add_checklist_task("Read")
    w = jaws()
    w.show()
    eat(w), w._chew.timeout.emit()
    assert w.frame.at is None  # one left, so no show yet
    eat(w), w._chew.timeout.emit()
    assert w.frame.at is not None and w.height() == w.frame.height()
    size, pictures = w.size(), set()
    for ms in range(0, w.frame.chomp.duration(), 150):
        w.frame.chomp.setCurrentTime(ms)
        pictures.add(bytes(w.grab().toImage().constBits()))
        w.refresh()  # the timer that refreshes all widgets doesn't start it again
        assert w.size() == size and w.frame.chomp.currentTime() == ms
    assert len(pictures) > 10
    w.frame.chomp.setCurrentTime(w.frame.chomp.duration())
    assert w.frame.at is None
    w.refresh()
    assert w.frame.at is None  # once


def test_no_chomp_when_nothing_was_just_finished(jaws, monkeypatch):
    monkeypatch.setattr("emerus.ui.jaws.animations_on", lambda: True)
    task = jaws.db.add_checklist_task("Gym")
    jaws.db.set_checklist_done(task.id, NOW.date(), True)
    w = jaws()
    w.show()
    w.refresh()
    assert not w.frame.open and w.frame.at is None  # Emerus was just started
    jaws.db.set_checklist_done(task.id, NOW.date(), False)
    w.refresh()
    jaws.db.set_checklist_done(task.id, NOW.date(), True)  # by voice
    w.refresh()
    assert w.frame.at is not None
    jaws.db.set_checklist_done(task.id, NOW.date(), False)
    w.refresh()
    assert w.frame.open and w.frame.at is None  # unchecked halfway
    w.hide()
    jaws.db.set_checklist_done(task.id, NOW.date(), True)
    w.refresh()
    assert w.frame.at is None


def test_no_chomp_if_windows_animations_are_off(jaws, monkeypatch):
    monkeypatch.setattr("emerus.ui.jaws.animations_on", lambda: False)
    jaws.db.add_checklist_task("Gym")
    w = jaws()
    w.show()
    finish(w)
    assert not w.frame.open and w.frame.at is None

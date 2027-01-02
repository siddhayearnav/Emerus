"""Right-clicking a desktop widget to change what's in it, and reaching the checklist widget's X."""

import os
from datetime import datetime, timedelta

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")

from PySide6.QtCore import QDateTime, QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QContextMenuEvent, QEnterEvent, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

from emerus.storage.db import Database
from emerus.storage.settings import Settings
from emerus.ui import desktop_widgets as dw
from emerus.ui import widget_editor as we

NOW = datetime(2026, 12, 23, 15, 0).astimezone()  # a Wednesday


@pytest.fixture
def desk(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    for m in (dw, we):
        monkeypatch.setattr(m, "now_local", lambda: NOW)
    db = Database(tmp_path / "x.db")
    s = Settings(db)
    for key in ("feature_deadlines", "feature_daily_brief", "widget_reminders", "widget_deadlines", "widget_today", "widget_checklist"):
        s.set(key, True)
    told = []
    m = dw.WidgetManager(s, db, on_change=lambda: told.append(1))
    m.timer.stop()
    m.told = told
    yield m
    m.hide_all()
    for w in m.widgets.values():
        w.deleteLater()
    app.processEvents()


def right_click(m, key, on=None):
    """On the line for that item, through the same events Windows sends."""
    w = m.widgets[key]
    target = w
    if on:
        target = next(c for c in w.frame.findChildren(QWidget) if tuple(c.property("item") or ()) == on)
    at = target.rect().center()
    QApplication.sendEvent(target, QContextMenuEvent(QContextMenuEvent.Mouse, at, target.mapToGlobal(at)))
    QApplication.processEvents()
    return m.editor


def names(editor):
    return [r.field.text() for r in editor.rows]


def set_time(row, at):
    row.when.setDateTime(QDateTime(at.year, at.month, at.day, at.hour, at.minute, 0))


def test_right_click_opens_it_on_what_you_clicked(desk):
    a, b = desk.db.add_checklist_task("Gym"), desk.db.add_checklist_task("Read")
    r = desk.db.add_reminder("Call the bank", NOW + timedelta(hours=1))
    d = desk.db.add_deadline("Lab report", NOW + timedelta(days=2))
    desk.sync()
    for key, item, seen in (("checklist", ("task", b.id), ["Gym", "Read"]), ("reminders", ("reminder", r.id), ["Call the bank"]),
                            ("deadlines", ("deadline", d.id), ["Lab report"]), ("today", ("deadline", d.id), ["Call the bank", "Lab report"])):
        e = right_click(desk, key, item)
        assert names(e) == seen and e.isVisible()
        row = next(x for x in e.rows if (x.item.kind, x.item.id) == item)
        assert row.field.selectedText() == row.item.title
    e = right_click(desk, "checklist")
    assert e.isVisible() and names(e) == ["Gym", "Read"] and a.id


def test_checklist_rename_remove_and_add(desk):
    gym, read, _ = (desk.db.add_checklist_task(t) for t in ("Gym", "Read", "Maths"))
    desk.db.set_checklist_done(gym.id, NOW.date(), True)
    desk.sync()
    e = right_click(desk, "checklist")
    e.rows[0].field.setText("  Go   to the gym ")
    e._remove(e.rows[1])
    e.add("task")
    e.rows[-1].field.setText("Read")  # the name of the one just removed
    e.add("task")  # left empty
    assert [t.title for t in desk.db.checklist(NOW.date())] == ["Gym", "Read", "Maths"]  # not before you save
    QTest.keyClick(e.rows[0].field, Qt.Key_Return)
    after = desk.db.checklist(NOW.date())
    assert [t.title for t in after] == ["Go to the gym", "Maths", "Read"] and after[0].done and after[-1].id != read.id
    assert desk.told == [1] and not e.isVisible()
    QApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    assert desk.editor is None
    assert desk.widgets["checklist"].frame.count == "1/3"


def test_escape_changes_nothing(desk):
    desk.db.add_checklist_task("Gym")
    desk.sync()
    e = right_click(desk, "checklist")
    e._remove(e.rows[0])
    e.add("task")
    e.rows[0].field.setText("Nap")
    QTest.keyClick(e.rows[0].field, Qt.Key_Escape)
    assert [t.title for t in desk.db.checklist(NOW.date())] == ["Gym"] and not e.isVisible() and not desk.told


def test_checklist_names_can_swap_but_not_repeat(desk):
    for t in ("Gym", "Read"):
        desk.db.add_checklist_task(t)
    desk.sync()
    e = right_click(desk, "checklist")
    e.rows[1].field.setText("gym.")
    e.save()
    assert e.isVisible() and "already" in e.err.text()
    e.rows[1].field.setText("")
    e.save()
    assert e.isVisible() and "Type a name" in e.err.text()
    e.rows[0].field.setText("Read"), e.rows[1].field.setText("Gym")
    e.save()
    assert [t.title for t in desk.db.checklist(NOW.date())] == ["Read", "Gym"]


def test_a_name_taken_meanwhile_saves_nothing(desk):
    for t in ("Gym", "Read"):
        desk.db.add_checklist_task(t)
    desk.sync()
    e = right_click(desk, "checklist")
    e.rows[0].field.setText("Nap")
    e._remove(e.rows[1])
    desk.db.add_checklist_task("Nap")  # by voice
    e.save()
    assert e.isVisible() and [t.title for t in desk.db.checklist(NOW.date())] == ["Gym", "Read", "Nap"]


def test_reminders(desk):
    a = desk.db.add_reminder("Call the bank", NOW + timedelta(minutes=20, seconds=34))
    b = desk.db.add_reminder("Water plants", NOW + timedelta(days=1))
    c = desk.db.add_reminder("Old", NOW + timedelta(days=2))
    desk.sync()
    e = right_click(desk, "reminders")
    e.rows[0].field.setText("Call mum")
    set_time(e.rows[1], NOW + timedelta(days=3))
    e._remove(e.rows[2])
    e.add("reminder")
    e.rows[-1].field.setText("Nap")
    set_time(e.rows[-1], NOW - timedelta(hours=1))
    e.save()
    assert e.isVisible() and "past" in e.err.text() and desk.db.get_reminder(c.id)
    set_time(e.rows[-1], NOW + timedelta(hours=2))
    e.save()
    assert [(r.text, r.due_at) for r in desk.db.pending_reminders()] == [
        ("Call mum", a.due_at), ("Nap", NOW + timedelta(hours=2)), ("Water plants", NOW + timedelta(days=3))]
    assert desk.db.get_reminder(b.id).text == "Water plants"


def test_repeating_reminders_keep_repeating(desk):
    week = desk.db.add_reminder("Bins", NOW + timedelta(days=1), repeat="days:3")
    work = desk.db.add_reminder("Stand up", NOW + timedelta(days=1, hours=1), repeat="weekdays")
    desk.sync()
    e = right_click(desk, "reminders")
    set_time(e.rows[0], NOW + timedelta(days=2))  # Friday
    set_time(e.rows[1], NOW + timedelta(days=3))  # Saturday
    e.save()
    week, work = desk.db.get_reminder(week.id), desk.db.get_reminder(work.id)
    assert (week.repeat, week.due_at) == ("days:4", NOW + timedelta(days=2))
    assert (work.repeat, work.due_at) == ("weekdays", NOW + timedelta(days=5))


def test_deadlines_get_their_alerts_again(desk):
    desk.settings = desk.s
    desk.s.set("deadline_alerts", ["1d", "1h"])
    d = desk.db.add_deadline("Lab report", NOW + timedelta(hours=8), frozenset({"1d"}))
    desk.sync()
    e = right_click(desk, "today", ("deadline", d.id))
    e.rows[0].field.setText("Lab report 2")
    e.save()
    assert desk.db.get_deadline(d.id).alerts_sent == {"1d"}  # only renamed
    e = right_click(desk, "today")
    set_time(e.rows[0], NOW + timedelta(days=4))
    e.add("deadline")
    e.rows[1].field.setText("Essay")
    e.save()
    moved = desk.db.get_deadline(d.id)
    assert moved.title == "Lab report 2" and moved.due_at == NOW + timedelta(days=4) and not moved.alerts_sent
    assert [x.title for x in desk.db.pending_deadlines()] == ["Essay", "Lab report 2"]


def test_long_lists_scroll_and_it_stays_on_the_screen(desk):
    for i in range(20):
        desk.db.add_reminder(f"r{i}", NOW + timedelta(hours=i + 1))
    desk.sync()
    e = right_click(desk, "reminders")
    room = QApplication.primaryScreen().availableGeometry()
    assert len(e.rows) == 20 and e.area.height() == e.TALLEST and room.contains(e.geometry())
    assert not e.geometry().intersects(desk.widgets["reminders"].geometry())


def gaps(w):
    """How many fully see-through pixels there are between the shark's head and the X. Windows sends the mouse through those."""
    im = QImage(w.size(), QImage.Format_ARGB32_Premultiplied)
    im.fill(0)
    w.render(im, QPoint())
    x = w.close_button.mapTo(w, w.close_button.rect().center())
    return sum(im.pixelColor(i, j).alpha() == 0 for i in range(w.width() // 2, x.x()) for j in range(x.y(), 110))


def test_the_sharks_x_can_be_reached(desk):
    desk.db.add_checklist_task("Gym")
    desk.sync()
    w = desk.widgets["checklist"]
    assert gaps(w) > 0  # clicks beside the shark still reach the desktop
    spot = QPointF(140, 80)
    QApplication.sendEvent(w, QEnterEvent(spot, spot, spot))
    assert not w.close_button.isHidden() and gaps(w) == 0
    QApplication.sendEvent(w, QEvent(QEvent.Leave))
    assert w.close_button.isHidden() and gaps(w) > 0

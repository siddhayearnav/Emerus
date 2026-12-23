"""The main window: every page opens, and its controls do what they say."""

import os
from datetime import timedelta

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")

from PySide6.QtWidgets import QApplication, QPushButton

from emerus.assistant import pomodoro
from emerus.storage.db import Database, now_local
from emerus.storage.settings import Settings
from emerus.ui.main_window import Hooks, MainWindow
from emerus.ui.widgets import ListRow


@pytest.fixture
def win(tmp_path):
    app = QApplication.instance() or QApplication([])
    said = []
    db = Database(tmp_path / "x.db")
    hooks = {n: (lambda *_a, n=n: said.append((n, *_a))) for n in Hooks.__dataclass_fields__}
    hooks.update(plugins=None, search=None, handoff=None, calendar=None, mailer=None)
    w = MainWindow(Settings(db), db, Hooks(**hooks))
    w.said = said
    yield w
    w._refresh_timer.stop()
    w.hide()
    w.deleteLater()
    app.processEvents()
    db.close()


def rows(w, page):
    return [(r.title.text(), r.detail.text()) for r in w.pages[page].findChildren(ListRow)]


def test_every_page_opens(win):
    win.show()
    for name in win.PAGES:
        win.go(name)
        assert win.stack.currentWidget() is win.pages[name] and win.nav_buttons[name].isChecked()


def test_add_and_finish_a_reminder(win):
    win._lists["reminder"]["show_form"](True)
    win.rem_text.setText("Call Maya")
    win._add_reminder()
    assert rows(win, "Reminders")[0][0] == "Call Maya" == rows(win, "Home")[0][0]
    win.db.mark_fired(win.db.pending_reminders()[0].id)
    win.refresh()
    assert rows(win, "Reminders") == [] == rows(win, "Home")
    win._lists["reminder"]["done"].click()
    assert rows(win, "Reminders")[0][0] == "Call Maya"


def test_deadlines_page_turns_the_tracker_on(win):
    win.s.set("feature_deadlines", False)
    win.refresh()
    turn_on = [b for b in win.pages["Deadlines"].findChildren(QPushButton) if b.text() == "Turn on deadline tracker"]
    turn_on[0].click()
    assert win.s.get("feature_deadlines") and win.switches["feature_deadlines"].isChecked()


def test_switches_save_and_follow_the_setting(win):
    tg = win.switches["feature_dnd"]
    before = tg.isChecked()
    tg.click()
    assert win.s.get("feature_dnd") == (not before)
    win.s.set("feature_dnd", before)  # changed by voice
    win.refresh()
    assert tg.isChecked() == before


def test_focus_page_counts_down(win):
    win.s.set("feature_pomodoro", True)
    win.pomo_start.click()
    assert ("submit_text", "start a pomodoro") in win.said
    now = now_local().replace(microsecond=0)
    pomodoro.start(win.s.get, win.s.set, now, work=25)
    win._tick_timer(now + timedelta(seconds=61))
    assert win.pomo_time.text() == "23:59" and win.pomo_start.isHidden() and not win.pomo_stop.isHidden()


def test_settings_reject_bad_values(win):
    model, hotkey = win.s.get("ollama_model"), win.s.get("hotkey")
    win.cfg_model.setText("gpt-oss:cloud")
    win._save_model()
    win.cfg_hotkey.setText("nonsense")
    win._save_hotkey()
    assert (win.s.get("ollama_model"), win.s.get("hotkey")) == (model, hotkey)


def test_microphone_switch_on_privacy(win):
    win.priv_mic.click()
    assert win.said[-1] == ("mic_access", False)
    n = len(win.said)
    win.set_paused(True), win.set_paused(False)  # following the real state is not a click
    assert win.priv_mic.isChecked() and len(win.said) == n


def test_apps_it_may_use_and_your_details(win):
    win.s.set("control_apps", [{"exe": "chrome", "name": "Google Chrome"}])
    win._refresh_control()
    win._forget_app("chrome")
    assert win.s.get("control_apps") == []
    win.detail_fields["email"].setText(" m@example.com ")
    win.detail_fields["email"].editingFinished.emit()
    assert win.s.get("my_details") == {"email": "m@example.com"}


def test_your_own_saved_info(win):
    def save(label, value):
        win.info_label.setText(label), win.info_value.setText(value)
        win.info_add.click()

    save("GitHub", "github.com/maya")
    save("github", "github.com/mayarao")
    save("Password", "hunter2")
    assert not win.info_err.isHidden()
    save("Grade", "")
    save("My number", "4111 1111 1111 1111")
    assert win.s.get("my_info") == [{"label": "github", "value": "github.com/mayarao"}]
    win._forget_info("github")
    assert win.s.get("my_info") == []


def test_building_it_shows_no_stray_windows(tmp_path):
    from PySide6.QtCore import QEvent, QObject

    shown = []

    class Watch(QObject):
        def eventFilter(self, o, e):  # noqa: N802
            if e.type() == QEvent.Show and getattr(o, "isWindow", lambda: False)():
                shown.append(type(o).__name__)
            return False

    app = QApplication.instance() or QApplication([])
    watch, db = Watch(), Database(tmp_path / "y.db")
    app.installEventFilter(watch)
    hooks = {n: (lambda *_a: None) for n in Hooks.__dataclass_fields__}
    hooks.update(plugins=None, search=None, handoff=None, calendar=None, mailer=None)
    w = MainWindow(Settings(db), db, Hooks(**hooks))
    app.removeEventFilter(watch)
    w._refresh_timer.stop()
    w.deleteLater()
    db.close()
    assert shown == []

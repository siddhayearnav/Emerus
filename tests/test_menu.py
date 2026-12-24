"""The right-click menu: it lists what Emerus already has, and its switches are the Features page's own."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import pytest

pytest.importorskip("PySide6")

from test_window import win  # noqa: F401  (a fixture)

from emerus.ui.menu import HOVER_MS, OptionsMenu


@pytest.fixture
def menu(win):  # noqa: F811
    now = {"muted": False, "notes": "", "showing": True, "log": []}

    def did(what):
        return lambda *a: now["log"].append((what, *a))
    m = OptionsMenu(win, mute=did("mute"), muted=lambda: now["muted"], listen=did("listen"), can_listen=lambda: True,
                    type_request=did("type"), open_page=did("page"), dictation=did("pad"), show_island=did("island"),
                    island_hidden=lambda: False, notes=lambda: now["notes"], show_notes=did("notes"),
                    toggle=did("toggle"), showing=lambda: now["showing"], quit_app=did("quit"))
    m.now, m.win = now, win
    return m


def names(m):
    return [a.text() for a in m.actions() if a.isVisible() and a.text()]


def test_it_has_everything(menu):
    assert names(menu) == ["Mute", "Listen now", "Type a request", "Features", "Open page", "Dictation pad",
                           "Settings", "Hide", "Quit Emerus"]
    assert names(menu.pages) == menu.win.PAGES
    assert names(menu.features)[:-1] == [t for t, _k, _s in menu.win.feature_switches]
    assert len(menu.win.feature_switches) >= 12


def test_it_says_what_is_true_now(menu):
    menu.now.update(muted=True, notes="Voice: Not installed", showing=False)
    menu.aboutToShow.emit()
    assert "Unmute" in names(menu) and "Setup notes" in names(menu) and "Show Emerus" in names(menu)


def test_a_feature_there_flips_the_real_switch(menu):
    a, key, switch = next(x for x in menu.switches if x[1] == "feature_spotify")
    before = bool(menu.win.s.get(key))
    a.trigger()
    assert bool(menu.win.s.get(key)) is (not before) and switch.isChecked() is (not before)
    a.trigger()
    assert bool(menu.win.s.get(key)) is before


def test_choices_do_their_thing(menu):
    menu.mute.trigger()
    menu.pages.actions()[3].trigger()
    assert menu.now["log"] == [("mute",), ("page", menu.win.PAGES[3])]


# ------------------------------------------------------------------ it stays open
def click(m, action, press=True):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    at = m.actionGeometry(action).center()
    if press:
        QTest.mousePress(m, Qt.LeftButton, Qt.NoModifier, at)
    QTest.mouseRelease(m, Qt.LeftButton, Qt.NoModifier, at)


def named(m, text):
    return next(a for a in m.actions() if a.text() == text)


@pytest.fixture
def opened(menu):
    from PySide6.QtCore import QPoint

    menu.click_away.down = lambda: False
    menu.popup(QPoint(20, 20))
    yield menu
    menu.close()


def test_it_stays_open_while_you_choose(opened):
    opened.now["muted"] = False
    click(opened, opened.mute)
    click(opened, named(opened, "Settings"))
    assert opened.isVisible() and opened.now["log"] == [("mute",), ("page", "Settings")]
    opened.setActiveAction(opened.features.menuAction())
    opened.features.popup(opened.pos())
    a, key, switch = next(x for x in opened.switches if x[1] == "feature_spotify")
    before = switch.isChecked()
    for expected in (not before, before):
        click(opened.features, a)
        assert opened.isVisible() and opened.features.isVisible() and switch.isChecked() is a.isChecked() is expected


def test_the_click_that_opens_it_chooses_nothing(opened):
    click(opened, opened.mute, press=False)
    assert opened.now["log"] == [] and opened.isVisible()


def test_what_needs_the_keyboard_closes_it(opened):
    click(opened, named(opened, "Type a request"))
    assert opened.now["log"] == [("type",)] and not opened.isVisible()


def test_enter_chooses_and_stays(opened):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    opened.setActiveAction(opened.mute)
    QTest.keyClick(opened, Qt.Key_Return)
    assert opened.now["log"] == [("mute",)] and opened.isVisible()
    QTest.keyClick(opened, Qt.Key_Escape)
    assert not opened.isVisible()


def test_hovering_opens_the_suboptions(opened):
    from PySide6.QtTest import QTest

    QTest.mouseMove(opened, opened.actionGeometry(opened.mute).center())
    QTest.mouseMove(opened, opened.actionGeometry(opened.features.menuAction()).center())
    # Its own timer opens them. Qt's takes 225 to 400 ms, depending on the style and on Windows.
    assert opened._hover.isActive() and opened._hover.interval() == HOVER_MS and not opened.features.isVisible()
    opened._hover.timeout.emit()
    assert opened.features.isVisible()


def test_passing_over_an_option_opens_nothing(opened):
    from PySide6.QtTest import QTest

    QTest.mouseMove(opened, opened.actionGeometry(opened.features.menuAction()).center())
    QTest.mouseMove(opened, opened.actionGeometry(opened.mute).center())
    QTest.qWait(500)
    assert not opened.features.isVisible()


def test_a_features_own_options_are_the_pages(menu):
    feature = next(a for a, k, _s in menu.switches if k == "feature_deadlines")
    box = next(iter(menu.win.alert_boxes.values()))
    menu.refresh()
    assert not named(feature.menu(), box.text()).isEnabled()  # the tracker is off
    feature.trigger()
    menu.win.refresh()
    menu.refresh()
    a = named(feature.menu(), box.text())
    before = box.isChecked()
    assert a.isChecked() is before
    a.trigger()
    assert box.isChecked() is (not before)
    dnd = next(a for a, k, _s in menu.switches if k == "feature_dnd").menu()
    assert "1 hour" in [x.text() for x in dnd.actions()]


def test_a_click_anywhere_else_closes_it(opened):
    from PySide6.QtCore import QPoint

    watch, mouse = opened.click_away, {"down": True, "at": QPoint(5000, 5000)}
    watch.down, watch.cursor = lambda: mouse["down"], lambda: mouse["at"]
    watch.look()  # still the click that opened it
    assert opened.isVisible()
    mouse["down"] = False
    watch.look()
    mouse.update(down=True, at=opened.geometry().center())
    watch.look()
    assert opened.isVisible()
    mouse["down"] = False
    watch.look()
    mouse.update(down=True, at=QPoint(5000, 5000))
    watch.look()
    assert not opened.isVisible() and not watch.timer.isActive()


def test_it_makes_way_for_a_question(opened):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QMessageBox

    seen = []

    def ask():
        box = QMessageBox()
        QTimer.singleShot(50, lambda: (seen.append(opened.isVisible()), box.reject()))
        box.exec()
    a = opened.addAction("Ask", ask)
    click(opened, a)
    QApplication.processEvents()
    assert seen == [False]

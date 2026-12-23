"""The right-click menu: it lists what Emerus already has, and its switches are the Features page's own."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import pytest

pytest.importorskip("PySide6")

from test_window import win  # noqa: F401  (a fixture)

from emerus.ui.menu import OptionsMenu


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

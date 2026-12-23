"""The full-screen lock-in animations."""

import os
import time

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from emerus.storage.settings import DEFAULTS
from emerus.ui import lockin_fx, lockin_intro

STYLES = list(lockin_fx.EFFECTS)


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def test_default_is_a_real_animation():
    assert DEFAULTS["lockin_animation"] in lockin_fx.EFFECTS
    assert isinstance(lockin_fx.make("no such one", 96, 54), lockin_fx.EFFECTS[lockin_fx.DEFAULT])


@pytest.mark.parametrize("w,h", [(1920, 1080), (1366, 768), (2560, 1600), (3440, 1440), (1080, 1920)])
def test_grid_covers_the_whole_screen(w, h):
    cols, rows, block = lockin_fx.grid_for(w, h)
    assert cols * block >= w and rows * block >= h


@pytest.mark.parametrize("style", STYLES)
@pytest.mark.parametrize("size", [(480, 270), (412, 258), (270, 480)])
def test_frames(style, size):
    fx = lockin_fx.make(style, *size)
    reach = np.zeros((fx.h, fx.w), bool)
    for t in range(0, lockin_fx.DURATION, 60):
        f = fx.frame(t)
        assert f.shape == (fx.h, fx.w, 4) and f.dtype == np.uint8
        assert (f[..., :3].max(-1) <= f[..., 3].astype(int) + 1).all()  # valid see-through colors
        assert (f[..., 3] > 40).mean() < 0.2, t  # light: the desktop is always visible
        reach |= f[..., 3] > 0
    # it plays across the whole screen, not in a box in the middle
    dy, dx = fx.h // 10, fx.w // 10
    assert all(band.any() for band in (reach[:dy], reach[-dy:], reach[:, :dx], reach[:, -dx:]))
    # it starts and ends on a clear desktop, and says LOCKED IN in between
    assert (fx.frame(0)[..., 3] > 0).mean() < 0.01
    assert (fx.frame(lockin_fx.DURATION - 20)[..., 3] > 0).mean() < 0.005
    held = fx.frame(1800)
    assert (held[..., 3][fx.word] == 255).all() and held[..., 1][fx.word].mean() > 60


def test_plays_over_the_full_screen_and_finishes(app, monkeypatch):
    monkeypatch.setattr(lockin_intro, "DURATION", 700)
    done = []
    w = lockin_intro.LockInIntro(on_done=lambda: done.append(1), style=lambda: "pixel_storm")
    w.play()
    assert w.geometry() == app.primaryScreen().geometry()
    seen, end = 0, time.time() + 6
    while not done and time.time() < end:
        app.processEvents()
        seen += w._pic is not None
        time.sleep(0.002)
    assert done == [1] and seen and not w.isVisible() and w._maker is None


def test_replay_and_skip(app):
    done = []
    w = lockin_intro.LockInIntro(on_done=lambda: done.append(1))
    w.play("hellfire")
    w.play("void_rift")  # pressing Preview twice restarts it
    w.mousePressEvent(None)
    assert done == [1] and not w.isVisible()


def test_window_never_takes_focus(app):
    from PySide6.QtCore import Qt

    w = lockin_intro.LockInIntro()
    assert w.testAttribute(Qt.WA_ShowWithoutActivating)
    assert w.windowFlags() & Qt.WindowDoesNotAcceptFocus

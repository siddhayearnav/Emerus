"""The logo and mascot: a face for each state, sharp pixels, and the microphone dot on the tray icon."""

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")

from PySide6.QtGui import QColor
from PySide6.QtWidgets import QApplication

from emerus.handoff import PAGE
from emerus.ui import art
from emerus.ui.icons import app_icon, window_icon
from emerus.ui.theme import MIC_ON, STATE_COLORS

SMALL = (16, 20, 24, 32)


@pytest.fixture(autouse=True)
def app():
    yield QApplication.instance() or QApplication([])


@pytest.mark.parametrize("px", (16, 64))
def test_every_state_has_its_own_face(px):
    faces = [art.mascot(state, px) for state in STATE_COLORS]
    assert all(f is not None and f.width() == px for f in faces)
    assert all(a != b for i, a in enumerate(faces) for b in faces[:i])


def test_sizes_are_whole_numbers_unless_that_leaves_it_small():
    for px, want in ((16, 16), (40, 32), (80, 64), (52, 48), (65, 64), (104, 104), (130, 128)):
        assert art.mascot("Ready", px).width() == want
    assert art.mascot("Ready", 64) == art._load(art.MASCOT_DIR / "ready.png").scaled(64, 64)  # the detailed one
    assert art.mascot("Ready", 10) is None


def test_speaking_and_working_move():
    for state in ("Speaking", "Processing"):
        assert art.has_second_frame(state) and art.mascot(state, 64, 0) != art.mascot(state, 64, 1)
    assert not art.has_second_frame("Paused")


@pytest.mark.parametrize("px", SMALL)
@pytest.mark.parametrize("state", STATE_COLORS)
def test_tray_dot_shows_only_while_the_mic_is_open(px, state):
    def pink(on):
        img = app_icon(state, on).pixmap(px, px).toImage()
        return sum(img.pixelColor(x, y) == QColor(MIC_ON) for x in range(px) for y in range(px))

    assert pink(False) == 0 and pink(True) >= 9


def test_window_icon_has_the_windows_sizes():
    assert {s.width() for s in window_icon().availableSizes()} >= {16, 20, 24, 32, 48, 256}


def test_missing_artwork_still_gives_an_icon(monkeypatch, tmp_path):
    monkeypatch.setattr(art, "MASCOT_DIR", tmp_path)
    assert art.mascot("Ready", 64) is None
    assert not app_icon("Ready", True).isNull()


def test_phone_page_carries_the_mascot_itself():
    assert "_PICTURE" not in PAGE and PAGE.count("data:image/png;base64,") == 3

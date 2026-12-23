from datetime import datetime

import pytest

from emerus import screenshot
from emerus.assistant.engine import Engine
from emerus.audio.wakephrase import match_wake
from emerus.storage.db import Database


@pytest.fixture(scope="module")
def app():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def test_saves_and_copies(app, tmp_path):
    now = datetime(2026, 12, 22, 19, 30, 5)
    first = screenshot.take(tmp_path / "Screenshots", now)
    second = screenshot.take(tmp_path / "Screenshots", now)
    assert first.name == "Emerus 2026-12-22 193005.png" and first.stat().st_size > 0
    assert second.name == "Emerus 2026-12-22 193005 (2).png"
    assert not app.clipboard().pixmap().isNull()


@pytest.mark.parametrize("said", ["Emerus, clip that.", "Hey Emerus, clip that", "Emerus take a screenshot"])
def test_after_the_name(tmp_path, said):
    reply = Engine(Database(tmp_path / "s.db")).handle(match_wake(said))
    assert reply.after == "screenshot" and reply.speak == ""

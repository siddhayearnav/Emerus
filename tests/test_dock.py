"""Where the desktop widgets and the music island go on the screen."""

import os
from datetime import datetime, timedelta
from itertools import combinations

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")

from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, QSize, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication, QLabel

from emerus.storage.db import Database
from emerus.storage.settings import Settings
from emerus.ui import desktop_widgets as dw
from emerus.ui import dock
from test_music_island import Folder

AREA = QRect(0, 0, 1536, 816)


def item(key, h, edge=dock.RIGHT, at=None, w=280):
    return dock.Item(key, QSize(w, h), edge, QPoint(*at) if at else None)


def tidy(placed, area=AREA, avoid=()):
    rects = list(placed.values()) + list(avoid)
    return all(area.contains(r) for r in placed.values()) and not any(a.intersects(b) for a, b in combinations(rects, 2))


# ------------------------------------------------------------------ geometry
def test_side_edges_stack_and_flat_edges_line_up():
    for edge in dock.EDGES:
        out = dock.arrange([item("a", 200, edge), item("b", 200, edge)], AREA)
        assert tidy(out)
        a, b = out["a"], out["b"]
        assert (a.x() == b.x() and b.y() == a.y() + 212) if edge in dock.SIDES else (a.y() == b.y() and b.x() == a.x() + 292)


def test_a_full_edge_starts_a_second_line():
    out = dock.arrange([item("a", 216), item("b", 196), item("c", 406)], AREA)
    assert tidy(out) and out["c"].x() < out["a"].x()


def test_dropped_on_another_they_make_room():
    out = dock.arrange([item("a", 200, at=(1240, 300)), item("b", 200, at=(1240, 380))], AREA)
    assert tidy(out) and out["a"].y() == 300 and out["b"].y() == 512
    low = dock.arrange([item("a", 200, at=(1240, 560)), item("b", 200, at=(1240, 600))], AREA)
    assert tidy(low) and low["b"].y() == 600 and low["a"].y() == 388  # pushed up from the end, not back to the start


def test_they_stay_clear_of_the_island_and_of_other_edges():
    island = QRect(532, 16, 472, 58)
    items = [item("a", 200, dock.TOP, (500, 0)), item("b", 200, dock.RIGHT), item("c", 200, dock.TOP, (1300, 0)),
             item("d", 200, dock.FREE, (600, 60))]
    assert tidy(dock.arrange(items, AREA, [island]), avoid=[island])


def test_free_ones_stay_where_they_are():
    out = dock.arrange([item("a", 200, dock.FREE, (500, 300)), item("b", 200, dock.RIGHT)], AREA)
    assert out["a"].topLeft() == QPoint(500, 300)


def test_a_tiny_screen_still_shows_everything():
    area = QRect(0, 0, 400, 300)
    out = dock.arrange([item(k, 250) for k in "abc"] + [item("d", 500)], area)
    assert len(out) == 4 and all(area.contains(r.topLeft()) for r in out.values())


def test_nearest_edge():
    size = QSize(280, 200)
    for at, edge in (((1200, 300), dock.RIGHT), ((40, 300), dock.LEFT), ((600, -30), dock.TOP), ((600, 580), dock.BOTTOM),
                     ((600, 300), dock.FREE)):
        assert dock.nearest_edge(QRect(QPoint(*at), size), AREA) == edge


# ------------------------------------------------------------------ the real windows
def drag(w, to):
    grab = QPoint(20, 14)
    start = QPointF(w.pos() + grab)

    def send(kind, at, held):
        QApplication.sendEvent(w, QMouseEvent(kind, at - QPointF(w.pos()), at, Qt.LeftButton, held, Qt.NoModifier))

    send(QEvent.MouseButtonPress, start, Qt.LeftButton)
    for i in range(1, 11):
        send(QEvent.MouseMove, start + (QPointF(*to) - start) * i / 10, Qt.LeftButton)
    send(QEvent.MouseButtonRelease, QPointF(*to), Qt.NoButton)


@pytest.fixture
def desk(tmp_path):
    app = QApplication.instance() or QApplication([])
    db = Database(tmp_path / "x.db")
    s = Settings(db)
    for key in ("feature_deadlines", "feature_daily_brief", "widget_reminders", "widget_deadlines", "widget_today", "widget_checklist"):
        s.set(key, True)
    made = []

    def manager():
        m = dw.WidgetManager(s, db)
        made.append(m)
        m.sync()
        return m
    manager.s, manager.db, manager.area = s, db, app.primaryScreen().availableGeometry()
    yield manager
    for m in made:
        m.timer.stop()
        for w in m.windows():
            w.hide()
            w.deleteLater()
    app.processEvents()


def spots(m):
    return {k: QRect(w.spot, w.size()) for k, w in m.widgets.items()}


def test_a_growing_list_moves_the_ones_below(desk):
    m = desk()
    assert tidy(spots(m), desk.area)
    now = datetime.now().astimezone()
    for i in range(4):
        desk.db.add_reminder(f"Thing number {i} that takes two whole lines", now + timedelta(days=i + 1))
    m.refresh()
    assert tidy(spots(m), desk.area)


def test_a_dropped_widget_docks_and_is_there_next_time(desk):
    m = desk()
    drag(m.widgets["today"], (30, 200))
    assert desk.s.get("widget_edges")["today"] == dock.LEFT and m.widgets["today"].spot.x() == desk.area.x() + dock.MARGIN
    again = desk()
    assert spots(again) == spots(m) and tidy(spots(again), desk.area)


def test_a_click_saves_nothing(desk):
    m = desk()
    w = m.widgets["today"]
    for kind in (QEvent.MouseButtonPress, QEvent.MouseButtonRelease):
        QApplication.sendEvent(w, QMouseEvent(kind, QPointF(9, 9), QPointF(w.pos()) + QPointF(9, 9), Qt.LeftButton,
                                              Qt.LeftButton, Qt.NoModifier))
    assert not desk.s.get("widget_positions")


def test_a_widget_from_a_screen_thats_gone_comes_back_in_sight(desk):
    desk.s.set("widget_positions", {"today": [5000, 200]})
    m = desk()
    assert tidy(spots(m), desk.area)
    assert desk.s.get("widget_positions") == {"today": [5000, 200]}  # it goes back when the screen does


def test_long_text_is_cut_to_two_lines(desk):
    link = "https://example.com/" + "a" * 200
    desk.db.add_reminder(link, datetime.now().astimezone() + timedelta(days=1))
    w = desk().widgets["reminders"]
    lbl = next(x for x in w.findChildren(QLabel) if x.text().startswith("https"))
    assert lbl.text().count("\n") == 1 and lbl.text().endswith("…") and lbl.toolTip() == link
    assert lbl.sizeHint().width() <= lbl.width()


@pytest.fixture
def island(tmp_path):
    from emerus.ui.music_island import MusicIsland

    class Player(Folder):
        spotify, active, volume_label = object(), None, "PC"

        @property
        def local(self):
            return self

    app = QApplication.instance() or QApplication([])
    s = Settings(Database(tmp_path / "x.db"))
    made = []

    def build(**saved):
        for k, v in saved.items():
            s.set(k, v)
        w = MusicIsland(Player(playing=True, queue=True), s)
        w._timer.stop()
        w.refresh()
        made.append(w)
        return w
    build.s, build.area = s, app.primaryScreen().availableGeometry()
    yield build
    for w in made:
        w.hide()
        w.deleteLater()
    app.processEvents()


def test_the_island_stands_up_at_the_sides(island):
    w, a = island(), island.area
    assert not w.upright and w.width() > w.height()
    for to, edge in (((a.x() + 20, 300), dock.LEFT), ((dock.far_x(a) - 20, 300), dock.RIGHT)):
        drag(w, to)
        assert w._edge == edge and w.upright and w.height() > w.width() and a.contains(w.geometry())
        assert island()._rest == w._rest  # the same after a restart
        before = w.geometry()
        w.set_open(True)
        assert w.names.isVisible() and w.level.isVisible() and a.contains(w.geometry())
        assert w.geometry().contains(before)  # opens inwards, with the buttons where they were
        w.set_open(False)
        assert w.geometry() == before
    drag(w, (400, 30))
    assert not w.upright and w.width() > w.height() and w._rest.y() == a.y() + dock.MARGIN


def test_the_island_opens_upwards_at_the_bottom(island):
    w = island()
    drag(w, (400, dock.far_y(island.area) - 20))
    before = w.b_play.mapToGlobal(QPoint(0, 0))
    w.set_open(True)
    assert island.area.contains(w.geometry()) and w.b_play.mapToGlobal(QPoint(0, 0)) == before


def test_an_island_from_a_screen_thats_gone_comes_back_in_sight(island):
    assert island.area.contains(island(music_island_pos=[5000, 40]).geometry())


def test_every_glass_icon_draws_something():
    from emerus.ui import glass_icons

    QApplication.instance() or QApplication([])
    for name in glass_icons._PARTS:
        img = glass_icons.glass_icon(name, 18).pixmap(18, 18).toImage()
        assert any(img.pixelColor(x, y).alpha() > 200 for x in range(img.width()) for y in range(img.height())), name


def test_the_closed_island_shows_how_far_the_song_is(island):
    w = island()
    assert w.frame.frac == 0.5  # 5 of 10 seconds
    w.set_open(True)
    assert w.frame.frac == 0  # the full bar is there instead
    w.set_open(False)
    assert w.frame.frac == 0.5
    drag(w, (island.area.x() + 20, 300))
    w.refresh()
    assert w.upright and w.frame.frac == 0

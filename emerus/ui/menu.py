"""Every option in one menu: right-click the shark or the tray icon.

The Features list has the same switches as the Features page, and picking one there flips
that switch, so everything that goes with it (saving, starting, stopping) happens too.
Hovering over a feature shows its own options.

The menu stays open while you choose things. It closes when you click anywhere else, press
Esc, or pick something that needs the keyboard or your answer.
"""

from __future__ import annotations

import sys
from typing import Callable, Iterator

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QAction, QCursor
from PySide6.QtWidgets import QAbstractButton, QApplication, QCheckBox, QMenu, QWidget

from emerus.ui.theme import CONTROL, DISABLED, PRESSED, TEXT, load_fonts
from emerus.ui.widgets import FeatureCard

HOVER_MS = 80  # from resting on an option to its suboptions
WATCH_MS = 40  # between looks for a click elsewhere
SETTLE_MS = 250  # some choices take a moment to show, such as muting


def _look(menu: QMenu) -> QMenu:
    menu.setWindowFlags(menu.windowFlags() | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint)
    menu.setAttribute(Qt.WA_TranslucentBackground)
    menu.setStyleSheet(f"""
        QMenu {{ background: rgba(10, 9, 14, 240); border: 1px solid rgba(255, 255, 255, 45); border-radius: 12px;
                 padding: 6px; font-family: '{load_fonts()}'; font-size: 14px; color: {TEXT}; }}
        QMenu::item {{ background: transparent; border-radius: 7px; padding: 6px 28px 6px 12px; }}
        QMenu::item:selected {{ background: {PRESSED}; }}
        QMenu::item:disabled {{ color: {DISABLED}; }}
        QMenu::separator {{ background: {CONTROL}; height: 1px; margin: 5px 8px; }}
        QMenu::indicator {{ width: 8px; height: 8px; border-radius: 4px; margin-left: 10px;
                            background: transparent; border: 1px solid {DISABLED}; }}
        QMenu::indicator:checked {{ background: #a16cff; border-color: #a16cff; }}
        QMenu#features::item {{ padding-left: 14px; }}
    """)
    return menu


class StayMenu(QMenu):
    """A menu that stays open when you choose something in it. Actions in `closing` close it, as in any menu."""

    def __init__(self, title: str = "", parent: "StayMenu | None" = None):
        super().__init__(title, parent)
        self.root: StayMenu = parent.root if parent else self
        self.closing: set[QAction] = set()
        self._pressed = False
        self._over: QAction | None = None
        self._hover = QTimer(self)  # Windows waits 400 ms before opening suboptions
        self._hover.setSingleShot(True)
        self._hover.setInterval(HOVER_MS)
        self._hover.timeout.connect(self._open_suboptions)
        self.aboutToShow.connect(self._forget_hover)
        self.aboutToHide.connect(self._forget_hover)
        _look(self)

    def _forget_hover(self) -> None:
        self._over = None
        self._hover.stop()

    def _open_suboptions(self) -> None:
        a = self.activeAction()
        if self.isVisible() and a is self._over and a.isEnabled() and a.menu() and not a.menu().isVisible():
            self.setActiveAction(a)

    def mouseMoveEvent(self, e):  # noqa: N802
        super().mouseMoveEvent(e)
        a = self.activeAction()
        if a is not self._over:
            self._over = a
            self._hover.stop()
            if a is not None and a.menu():
                self._hover.start()

    def after_choice(self) -> None:
        """Something in this menu or one of its submenus was chosen."""

    def _stays(self, a: QAction | None) -> bool:
        """Choosing it does something and leaves the menu open."""
        return a is not None and a.isEnabled() and not a.isSeparator() and a not in self.closing \
            and (a.menu() is None or a.isCheckable())

    def _choose(self, a: QAction) -> None:
        root = self.root

        def make_way():
            if QApplication.activeModalWidget() is not None:
                root.close()  # it asked you something, and the menu would be in front of the question
        QTimer.singleShot(0, root, make_way)  # runs while the question is still open
        a.trigger()
        root.after_choice()

    def mousePressEvent(self, e):  # noqa: N802
        self._pressed = self.rect().contains(e.position().toPoint())
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e):  # noqa: N802
        at = e.position().toPoint()
        pressed, self._pressed = self._pressed, False
        if not self.rect().contains(at):
            super().mouseReleaseEvent(e)  # Qt hands it to the menu the mouse is over
            return
        a = self.actionAt(at)
        if a in self.closing:
            super().mouseReleaseEvent(e)
        elif pressed and self._stays(a):
            self._choose(a)

    def keyPressEvent(self, e):  # noqa: N802
        a = self.activeAction()
        if e.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space) and self._stays(a):
            self._choose(a)
        else:
            super().keyPressEvent(e)


def mouse_down() -> bool:
    """Is a mouse button down, in any program? Clicks in other programs don't always reach an open menu."""
    if sys.platform != "win32":
        return False
    import ctypes

    return any(ctypes.windll.user32.GetAsyncKeyState(button) & 0x8000 for button in (1, 2, 4))


class ClickAway:
    """Closes the menu at a click anywhere outside it. It looks only while the menu is open."""

    def __init__(self, menu: "StayMenu", down: Callable[[], bool] = mouse_down, cursor: Callable = QCursor.pos):
        self.menu, self.down, self.cursor = menu, down, cursor
        self._was_down = True
        self.timer = QTimer(menu)
        self.timer.timeout.connect(self.look)
        menu.aboutToShow.connect(self.start)
        menu.aboutToHide.connect(self.timer.stop)

    def start(self) -> None:
        self._was_down = True  # the click that opened the menu doesn't count
        self.timer.start(WATCH_MS)

    def look(self) -> None:
        down = self.down()
        if down and not self._was_down:
            at = self.cursor()
            menus = [self.menu, *self.menu.findChildren(QMenu)]
            if not any(m.isVisible() and m.geometry().contains(at) for m in menus):
                self.menu.close()
        self._was_down = down


def _card(switch: QWidget) -> FeatureCard | None:
    w = switch.parentWidget()
    while w is not None and not isinstance(w, FeatureCard):
        w = w.parentWidget()
    return w


class OptionsMenu(StayMenu):
    """`window` is the main window. The callables say what is true right now, each time the menu opens."""

    def __init__(self, window, *, mute: Callable[[], None], muted: Callable[[], bool],
                 listen: Callable[[], None], can_listen: Callable[[], bool], type_request: Callable[[], None],
                 open_page: Callable[[str], None], dictation: Callable[[], None],
                 show_island: Callable[[], None], island_hidden: Callable[[], bool],
                 notes: Callable[[], str], show_notes: Callable[[str], None],
                 toggle: Callable[[], None], showing: Callable[[], bool], quit_app: Callable[[], None]):
        super().__init__()
        self._window = window
        self.mute = self.addAction("Mute", mute)
        self.listen = self.addAction("Listen now", listen)
        self.closing.add(self.addAction("Type a request", type_request))  # the keyboard has to go to the text box
        self.addSeparator()
        self.features = StayMenu("Features", self)
        self.features.setObjectName("features")
        self.addMenu(self.features)
        self.switches = []
        self.options: list[tuple[QAction, QAbstractButton]] = []  # the features' own
        for title, key, switch in window.feature_switches:
            a = self.features.addAction(title)
            a.setCheckable(True)
            a.triggered.connect(lambda on, s=switch: s.isChecked() == on or s.click())
            self.switches.append((a, key, switch))
            self._add_options(a, key, switch)
        self.features.addSeparator()
        self.features.addAction("More about each feature", lambda: open_page("Features"))
        self.pages = StayMenu("Open page", self)
        for page in window.PAGES:
            self.pages.addAction(page, lambda p=page: open_page(p))
        self.addMenu(self.pages)
        self.addAction("Dictation pad", dictation)
        self.island = self.addAction("Show music island", show_island)
        self.notes = self.addAction("Setup notes", lambda: show_notes(notes()))
        self.addSeparator()
        self.addAction("Settings", lambda: open_page("Settings"))
        self.toggle = self.addAction("Hide", toggle)
        self.closing.add(self.addAction("Quit Emerus", quit_app))

        def refresh():
            self.mute.setText("Unmute" if muted() else "Mute")
            self.listen.setEnabled(can_listen())
            self.island.setVisible(island_hidden())
            self.notes.setVisible(bool(notes()))
            self.toggle.setText("Hide" if showing() else "Show Emerus")
            for action, key, switch in self.switches:
                action.setChecked(bool(window.s.get(key)))
                action.setEnabled(switch.isEnabled())
            for action, control in self.options:
                action.setVisible(not control.isHidden())
                action.setEnabled(control.isEnabled())
                if control.isCheckable():
                    action.setChecked(control.isChecked())

        self.refresh = refresh
        self.aboutToShow.connect(refresh)
        self._later = QTimer(self)
        self._later.setSingleShot(True)
        self._later.setInterval(SETTLE_MS)
        self._later.timeout.connect(refresh)
        self.click_away = ClickAway(self)
        self.aboutToHide.connect(self._later.stop)
        refresh()

    def after_choice(self) -> None:
        self.refresh()
        if self.isVisible():
            self._later.start()

    def _controls(self, key: str, switch: QWidget) -> Iterator[QAbstractButton]:
        """The feature's own options that need one click: its checkboxes, and starting or ending it."""
        w = self._window
        if key == "feature_dnd":
            yield from (*w.dnd_buttons, w.dnd_off)
        elif key == "feature_lockin":
            yield from (*w.lock_buttons, w.lock_end)
        card = _card(switch)
        if card is not None:
            # "Also run it automatically at" needs a time next to it, so that one stays on the page.
            yield from (c for c in card.options.findChildren(QCheckBox) if not c.text().endswith(" at"))

    def _add_options(self, feature: QAction, key: str, switch: QWidget) -> None:
        controls = list(self._controls(key, switch))
        if not controls:
            return
        sub = StayMenu("", self.features)
        sub.setObjectName("features")
        if key == "feature_deadlines":
            sub.addAction("Remind me before").setEnabled(False)  # a heading
        for c in controls:
            a = sub.addAction(c.text().split(" (")[0])  # the page has room for the details
            if c.isCheckable():
                a.setCheckable(True)
                a.triggered.connect(lambda on, c=c: c.isChecked() == on or c.click())
            else:
                a.triggered.connect(lambda _on=False, c=c: c.click())
            self.options.append((a, c))
        feature.setMenu(sub)

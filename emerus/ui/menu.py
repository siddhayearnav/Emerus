"""Every option in one menu: right-click the shark or the tray icon.

The Features list has the same switches as the Features page, and picking one there flips
that switch, so everything that goes with it (saving, starting, stopping) happens too.
"""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QMenu

from emerus.ui.theme import CONTROL, DISABLED, PRESSED, TEXT, load_fonts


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


class OptionsMenu(QMenu):
    """`window` is the main window. The callables say what is true right now, each time the menu opens."""

    def __init__(self, window, *, mute: Callable[[], None], muted: Callable[[], bool],
                 listen: Callable[[], None], can_listen: Callable[[], bool], type_request: Callable[[], None],
                 open_page: Callable[[str], None], dictation: Callable[[], None],
                 show_island: Callable[[], None], island_hidden: Callable[[], bool],
                 notes: Callable[[], str], show_notes: Callable[[str], None],
                 toggle: Callable[[], None], showing: Callable[[], bool], quit_app: Callable[[], None]):
        super().__init__()
        _look(self)
        self.mute = self.addAction("Mute", mute)
        self.listen = self.addAction("Listen now", listen)
        self.addAction("Type a request", type_request)
        self.addSeparator()
        self.features = _look(QMenu("Features", self))
        self.features.setObjectName("features")
        self.addMenu(self.features)
        self.switches = []
        for title, key, switch in window.feature_switches:
            a = self.features.addAction(title)
            a.setCheckable(True)
            a.triggered.connect(lambda on, s=switch: s.isChecked() == on or s.click())
            self.switches.append((a, key, switch))
        self.features.addSeparator()
        self.features.addAction("More about each feature", lambda: open_page("Features"))
        self.pages = _look(QMenu("Open page", self))
        for page in window.PAGES:
            self.pages.addAction(page, lambda p=page: open_page(p))
        self.addMenu(self.pages)
        self.addAction("Dictation pad", dictation)
        self.island = self.addAction("Show music island", show_island)
        self.notes = self.addAction("Setup notes", lambda: show_notes(notes()))
        self.addSeparator()
        self.addAction("Settings", lambda: open_page("Settings"))
        self.toggle = self.addAction("Hide", toggle)
        self.addAction("Quit Emerus", quit_app)

        def refresh():
            self.mute.setText("Unmute" if muted() else "Mute")
            self.listen.setEnabled(can_listen())
            self.island.setVisible(island_hidden())
            self.notes.setVisible(bool(notes()))
            self.toggle.setText("Hide" if showing() else "Show Emerus")
            for action, key, switch in self.switches:
                action.setChecked(bool(window.s.get(key)))
                action.setEnabled(switch.isEnabled())

        self.refresh = refresh
        self.aboutToShow.connect(refresh)
        refresh()

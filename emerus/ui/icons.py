"""Line icons drawn in code, and the Emerus logo as an icon."""

from __future__ import annotations

from PySide6.QtCore import QByteArray, QSize, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QPushButton

from emerus.ui.art import icon_pixmap
from emerus.ui.theme import DISABLED, STATE_COLORS

__all__ = ["app_icon", "line_icon", "line_pixmap", "set_icon", "window_icon", "STATE_COLORS"]

# The line icons from the Emerus UI kit in Figma: 16 x 16 grid, 1.5 px lines.
# Buttons use these instead of text symbols, which Windows would draw as colored emoji.
_LINES = {
    "home": "M6.5 13.5V9.5H9.5V13.5M2.5 7.5L8 2.75L13.5 7.5V13C13.5 13.13 13.44 13.25 13.35 13.35C13.25 13.44 13.13 13.5 13 13.5H3C2.86 13.5 2.74 13.44 2.64 13.35C2.55 13.25 2.5 13.13 2.5 13V7.5Z",
    "reminders": "M6.5 13.6C6.64 13.87 6.86 14.09 7.12 14.25C7.38 14.41 7.69 14.5 8 14.5C8.3 14.5 8.61 14.41 8.87 14.25C9.13 14.09 9.35 13.87 9.5 13.6M3 11.5H13L11.8 9.5V6.4C11.8 5.39 11.39 4.42 10.68 3.71C9.97 3 9 2.6 8 2.6C6.99 2.6 6.02 3 5.31 3.71C4.6 4.42 4.2 5.39 4.2 6.4V9.5L3 11.5Z",
    "checklist": "M2.5 4L3.5 5L5.5 3M2.5 8L3.5 9L5.5 7M2.5 12L3.5 13L5.5 11M8 4H13.5M8 8H13.5M8 12H13.5",  # not in the kit
    "edit": "M3 13V10.5L10.5 3L13 5.5L5.5 13H3ZM9 4.5L11.5 7",  # not in the kit
    "deadlines": "M5 2.5V5.5M11 2.5V5.5M2.5 7H13.5M6 10H10M3 4H13C13.13 4 13.25 4.05 13.35 4.14C13.44 4.24 13.5 4.36 13.5 4.5V13C13.5 13.13 13.44 13.25 13.35 13.35C13.25 13.44 13.13 13.5 13 13.5H3C2.86 13.5 2.74 13.44 2.64 13.35C2.55 13.25 2.5 13.13 2.5 13V4.5C2.5 4.36 2.55 4.24 2.64 4.14C2.74 4.05 2.86 4 3 4Z",
    "focus": "M8 6.5V9L9.7 10M6.3 2H9.7M8 4C6.67 4 5.4 4.52 4.46 5.46C3.52 6.4 3 7.67 3 9C3 10.32 3.52 11.59 4.46 12.53C5.4 13.47 6.67 14 8 14C9.32 14 10.59 13.47 11.53 12.53C12.47 11.59 13 10.32 13 9C13 7.67 12.47 6.4 11.53 5.46C10.59 4.52 9.32 4 8 4Z",
    "features": "M2.7 2.7H6.7V6.7H2.7V2.7ZM9.3 2.7H13.3V6.7H9.3V2.7ZM2.7 9.3H6.7V13.3H2.7V9.3ZM9.3 9.3H13.3V13.3H9.3V9.3Z",
    "commands": "M2.5 3H13.5V11H7.5L4.5 13.5V11H2.5V3ZM5.5 7H10.5",  # not in the kit, drawn to match it
    "settings": "M2 4H7M10 4H14M2 8H10M13 8H14M2 12H4M7 12H14M8.5 2.5V5.5M11.5 6.5V9.5M5.5 10.5V13.5",
    "privacy": "M5.8 8L7.3 9.5L10.1 6.5M8 2.5L13 4.5V7.7C13 10.7 10.8 12.6 8 13.7C5.2 12.6 3 10.7 3 7.7V4.5L8 2.5Z",
    "mic": "M3.5 7.5V8.1C3.5 9.29 3.97 10.43 4.81 11.28C5.66 12.12 6.8 12.6 8 12.6M8 12.6C9.19 12.6 10.33 12.12 11.18 11.28C12.02 10.43 12.5 9.29 12.5 8.1V7.5M8 12.6V15M8 2C8.53 2 9.03 2.21 9.41 2.58C9.78 2.96 10 3.46 10 4V8C10 8.53 9.78 9.03 9.41 9.41C9.03 9.78 8.53 10 8 10C7.46 10 6.96 9.78 6.58 9.41C6.21 9.03 6 8.53 6 8V4C6 3.46 6.21 2.96 6.58 2.58C6.96 2.21 7.46 2 8 2Z",
    "mic-off": "M6 4.6V4C6 3.46 6.21 2.96 6.58 2.58C6.96 2.21 7.46 2 8 2C8.53 2 9.03 2.21 9.41 2.58C9.78 2.96 10 3.46 10 4V8M3.5 7.5V8.1C3.51 8.99 3.79 9.87 4.3 10.61C4.82 11.35 5.54 11.91 6.38 12.24C7.22 12.56 8.14 12.62 9.01 12.42C9.89 12.22 10.68 11.75 11.3 11.1M12.5 8.1V7.5M8 12.6V15M2 2L14 14",
    "expand": "M4.5 6.5L8 10L11.5 6.5",
    "collapse": "M4.5 9.5L8 6L11.5 9.5",
    "chevron": "M6 4L10 8L6 12",
    "close": "M4 4L12 12M12 4L4 12",
    "plus": "M8 3V13M3 8H13",
    "minus": "M3 8H13",
    "check": "M3.5 8L6.5 11L12.5 5",
    "previous": "M4 4V12M11.75 4L6.75 8L11.75 12V4Z",
    "next": "M12 4V12M4.25 4L9.25 8L4.25 12V4Z",
    "play": "M5 3.5L12.5 8L5 12.5V3.5Z",
    "pause": "M6 4V12M10 4V12",
    "stop": "M4.5 4.5H11.5V11.5H4.5V4.5Z",
    "hide": "M2.5 5H13.5M5.5 8.5L8 11L10.5 8.5",
    "music": "M6 11.75V4L12 3V10M6 11.75C6 12.08 5.81 12.39 5.48 12.63C5.15 12.86 4.71 13 4.25 13C3.78 13 3.34 12.86 3.01 12.63C2.68 12.39 2.5 12.08 2.5 11.75C2.5 11.41 2.68 11.1 3.01 10.86C3.34 10.63 3.78 10.5 4.25 10.5C4.71 10.5 5.15 10.63 5.48 10.86C5.81 11.1 6 11.41 6 11.75ZM12 10C12 10.33 11.81 10.64 11.48 10.88C11.15 11.11 10.71 11.25 10.25 11.25C9.78 11.25 9.34 11.11 9.01 10.88C8.68 10.64 8.5 10.33 8.5 10C8.5 9.66 8.68 9.35 9.01 9.11C9.34 8.88 9.78 8.75 10.25 8.75C10.71 8.75 11.15 8.88 11.48 9.11C11.81 9.35 12 9.66 12 10Z",
    "volume-off": "M10.5 6.5L13.5 9.5M13.5 6.5L10.5 9.5M2 6H4L7 3.5V12.5L4 10H2V6Z",
    "volume": "M10 5.5C10.6 6.19 10.93 7.08 10.93 8C10.93 8.91 10.6 9.8 10 10.5M12 3.5C12.59 4.08 13.07 4.78 13.39 5.55C13.72 6.33 13.89 7.16 13.89 8C13.89 8.83 13.72 9.66 13.39 10.44C13.07 11.21 12.59 11.91 12 12.5M2 6H4L7 3.5V12.5L4 10H2V6Z",
    "send": "M4.3 8L2.5 13L14 8L2.5 3L4.3 8ZM4.3 8H10",
    "arrow": "M3 8H12.5M9 11.5L12.5 8L9 4.5",
    "keyboard": "M5 7H5.2M8 7H8.2M11 7H11.2M5 9.7H11M2.5 4H13.5V12H2.5V4Z",
    "folder": "M2 5C2 4.73 2.1 4.48 2.29 4.29C2.48 4.1 2.73 4 3 4H6L7.5 5.5H13C13.26 5.5 13.51 5.6 13.7 5.79C13.89 5.98 14 6.23 14 6.5V12H2V5Z",
    # Not in the kit, drawn to match it.
    "lock": "M4 7.5H12V13.5H4V7.5ZM5.5 7.5V5.2C5.5 3.7 6.6 2.6 8 2.6C9.4 2.6 10.5 3.7 10.5 5.2V7.5",
    "unlock": "M4 7.5H12V13.5H4V7.5ZM5.5 7.5V5C5.5 3.6 6.6 2.5 8 2.5C9 2.5 9.9 3.1 10.3 4",
    "search": "M10.2 10.2L13.5 13.5M7 2.5C9.5 2.5 11.5 4.5 11.5 7C11.5 9.5 9.5 11.5 7 11.5C4.5 11.5 2.5 9.5 2.5 7C2.5 4.5 4.5 2.5 7 2.5Z",
    "sun": "M8 5C9.7 5 11 6.3 11 8C11 9.7 9.7 11 8 11C6.3 11 5 9.7 5 8C5 6.3 6.3 5 8 5ZM8 1.5V2.5M8 13.5V14.5M1.5 8H2.5M13.5 8H14.5M3.4 3.4L4.1 4.1M11.9 11.9L12.6 12.6M12.6 3.4L11.9 4.1M4.1 11.9L3.4 12.6",
    "moon": "M13 9.6C12.4 9.9 11.7 10 11 10C8.2 10 6 7.8 6 5C6 4.3 6.1 3.6 6.4 3C4.4 3.8 3 5.7 3 8C3 11 5.2 13.3 8.2 13.3C10.4 13.3 12.2 11.8 13 9.6Z",
    "code": "M5.5 5L2.5 8L5.5 11M10.5 5L13.5 8L10.5 11",
    "info": "M8 2C11.3 2 14 4.7 14 8C14 11.3 11.3 14 8 14C4.7 14 2 11.3 2 8C2 4.7 4.7 2 8 2ZM8 7.5V11M8 5V5.1",
    "phone": "M5 2.5H11V13.5H5V2.5ZM7.5 11.5H8.5",
}


def line_pixmap(name: str, color: str, size: int, scale: float) -> QPixmap:
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16" fill="none" stroke="{color}" '
           f'stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round">'
           f'<path d="{_LINES[name]}"/></svg>')
    pm = QPixmap(round(size * scale), round(size * scale))
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    QSvgRenderer(QByteArray(svg.encode())).render(p)
    p.end()
    pm.setDevicePixelRatio(scale)
    return pm


def line_icon(name: str, color: str = "#ffffff", size: int = 16) -> QIcon:
    icon = QIcon()
    for scale in (1.0, 1.25, 1.5, 2.0, 3.0):  # the usual Windows display scales
        icon.addPixmap(line_pixmap(name, color, size, scale))
        icon.addPixmap(line_pixmap(name, DISABLED, size, scale), QIcon.Disabled)
    return icon


def set_icon(button: QPushButton, name: str, color: str = "#ffffff", size: int = 16) -> None:
    """Put a line icon on a button, skipping the work if it is already showing."""
    key = (name, color, size)
    if getattr(button, "_line_icon", None) == key:
        return
    button._line_icon = key
    button.setIcon(line_icon(name, color, size))
    button.setIconSize(QSize(size, size))


def window_icon() -> QIcon:
    """The Emerus logo, for title bars, the taskbar and notifications."""
    return app_icon("Ready")


def app_icon(state: str = "Listening", mic_on: bool = False) -> QIcon:
    """The logo with the state's expression; a pink dot while the mic is open."""
    icon = QIcon()
    for size in (16, 20, 24, 32, 40, 48, 64, 128, 256):  # the sizes Windows asks for
        icon.addPixmap(icon_pixmap(size, state, mic_on))
    return icon

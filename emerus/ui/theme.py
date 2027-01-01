"""The Emerus look, from the "Emerus UI kit" in Figma: colors, font and shared styles.

Black and dark grays, thin outlines, and one accent color per state. The accent
colors are used only for status.
"""

from __future__ import annotations

import logging
import re
import sys
from pathlib import Path

log = logging.getLogger("emerus.theme")

# Color tokens, named as in Figma.
CANVAS = "#000000"
SURFACE = "#0d0d0d"
CONTROL = "#161616"
HOVER = "#232323"
PRESSED = "#343434"
BORDER = "#2a2a2a"
STRONG_BORDER = "#666666"
DISABLED = "#808080"
SECONDARY = "#a0a0a0"
TEXT = "#ffffff"
FOCUS = "#ffffff"

STATE_COLORS = {
    "Listening": "#00e676",
    "Processing": "#ffc400",
    "Speaking": "#2979ff",
    "Paused": "#ffffff",
    "Ready": "#00e5ff",
    "Error": "#ff1744",
}
STATE_LABELS = {"Paused": "Mic off"}  # shown instead of the internal state name
MIC_ON = "#ff1f5a"  # the dot on the tray icon while the microphone is open
FONT_FAMILY = "Segoe UI"  # the normal Windows interface font

_loaded = False


def load_fonts() -> str:
    """Return the font family to use: Segoe UI, or the bundled Inter (SIL OFL) if it's missing."""
    global _loaded, FONT_FAMILY
    if _loaded:
        return FONT_FAMILY
    from PySide6.QtGui import QFontDatabase

    if FONT_FAMILY in QFontDatabase.families():
        _loaded = True
        return FONT_FAMILY
    ok = False
    for f in sorted((Path(__file__).parent / "fonts").glob("*.otf")):
        if QFontDatabase.addApplicationFont(str(f)) >= 0:
            ok = True
    if ok:
        FONT_FAMILY = "Inter"
    else:
        log.warning("Neither Segoe UI nor the bundled Inter font was found")
    _loaded = True
    return FONT_FAMILY


# ---------------------------------------------------------------- shared styles
_ARROWS = Path(__file__).parent.as_posix()


def controls_css(font: str) -> str:
    """Text, buttons, fields, cards and rows. Every Emerus window starts from this."""
    return f"""
    QWidget {{ font-family: '{font}'; font-size: 14px; color: {TEXT}; }}
    QLabel {{ background: transparent; }}
    QLabel#h1 {{ font-size: 24px; font-weight: 600; }}
    QLabel#h2 {{ font-size: 16px; font-weight: 600; }}
    QLabel#label {{ font-size: 14px; font-weight: 600; }}
    QLabel#task[done="true"] {{ color: {SECONDARY}; text-decoration: line-through; }}
    QLabel#body {{ font-size: 14px; }}
    QLabel#muted {{ font-size: 14px; color: {SECONDARY}; }}
    QLabel#caption {{ font-size: 12px; color: {SECONDARY}; }}
    QLabel#captionstrong {{ font-size: 12px; font-weight: 600; color: {SECONDARY}; }}
    QLabel#status {{ font-size: 12px; font-weight: 600; }}
    QLabel#error {{ font-size: 12px; color: {STATE_COLORS['Error']}; }}
    QLabel#chip {{ font-size: 12px; font-weight: 600; background: {CONTROL}; border: 1px solid {STRONG_BORDER};
                   border-radius: 8px; padding: 3px 9px; }}
    QFrame#card {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 12px; }}
    QFrame#tile {{ background: {CONTROL}; border: none; border-radius: 8px; }}
    QFrame#divider {{ background: {BORDER}; border: none; min-height: 1px; max-height: 1px; }}
    QFrame#vdivider {{ background: {BORDER}; border: none; min-width: 1px; max-width: 1px; }}
    QFrame#row, QPushButton#row {{ background: {CONTROL}; border: 1px solid {BORDER}; border-radius: 8px;
                                   padding: 0; }}
    QPushButton#row {{ min-height: 54px; max-height: 54px; }}
    QPushButton#row[summary="true"] {{ min-height: 78px; max-height: 78px; }}
    QPushButton#row:hover {{ background: {HOVER}; }}
    QPushButton#row:pressed {{ background: {PRESSED}; }}
    QPushButton#row:focus {{ border-color: {FOCUS}; }}
    QPushButton {{ background: {CONTROL}; color: {TEXT}; border: 1px solid {STRONG_BORDER}; border-radius: 8px;
                   font-size: 14px; font-weight: 600; padding: 5px 13px; min-height: 20px; }}
    QPushButton:hover {{ background: {HOVER}; }}
    QPushButton:pressed {{ background: {PRESSED}; }}
    QPushButton:focus {{ border-color: {FOCUS}; }}
    QPushButton:disabled {{ background: {SURFACE}; color: {DISABLED}; border-color: {BORDER}; }}
    QPushButton#primary {{ background: {TEXT}; color: {CANVAS}; border-color: {TEXT}; }}
    QPushButton#primary:hover {{ background: {SECONDARY}; border-color: {SECONDARY}; }}
    QPushButton#primary:pressed {{ background: {DISABLED}; border-color: {DISABLED}; }}
    QPushButton#primary:disabled {{ background: {CONTROL}; color: {DISABLED}; border-color: {BORDER}; }}
    QPushButton#tab {{ color: {SECONDARY}; }}
    QPushButton#tab:checked {{ background: {PRESSED}; color: {TEXT}; }}
    QPushButton#icon {{ background: transparent; border: 1px solid transparent; padding: 0; min-height: 0; }}
    QPushButton#icon:hover {{ background: {HOVER}; }}
    QPushButton#icon:pressed {{ background: {PRESSED}; }}
    QPushButton#icon:focus {{ border-color: {FOCUS}; }}
    QPushButton#iconbox {{ padding: 0; min-height: 0; }}
    QPushButton#iconbox[active="true"] {{ background: {PRESSED}; }}
    QPushButton#link {{ background: transparent; border: none; padding: 0; min-height: 16px; font-size: 12px; }}
    QPushButton#link:hover {{ color: {SECONDARY}; }}
    QPushButton#link:focus {{ text-decoration: underline; }}
    QPushButton#link:disabled {{ color: {DISABLED}; }}
    QLineEdit, QComboBox, QDateTimeEdit, QTimeEdit, QSpinBox, QPlainTextEdit {{ background: {CONTROL}; color: {TEXT};
                   border: 1px solid {STRONG_BORDER}; border-radius: 8px; padding: 5px 8px; font-size: 14px;
                   selection-background-color: {STRONG_BORDER}; selection-color: {TEXT}; }}
    QLineEdit, QComboBox, QDateTimeEdit, QTimeEdit, QSpinBox {{ min-height: 20px; }}
    QLineEdit:hover, QComboBox:hover, QDateTimeEdit:hover, QTimeEdit:hover, QSpinBox:hover {{ background: {HOVER}; }}
    QLineEdit:focus, QComboBox:focus, QDateTimeEdit:focus, QTimeEdit:focus, QSpinBox:focus,
    QPlainTextEdit:focus {{ border-color: {FOCUS}; }}
    QLineEdit:disabled, QComboBox:disabled, QDateTimeEdit:disabled, QTimeEdit:disabled, QSpinBox:disabled,
    QPlainTextEdit:disabled {{ background: {SURFACE}; color: {DISABLED}; border-color: {BORDER}; }}
    QLineEdit#composer {{ background: {SURFACE}; padding: 9px 12px; }}
    QComboBox QLineEdit {{ background: transparent; border: none; padding: 0; min-height: 0; }}
    QComboBox QAbstractItemView {{ background: {CONTROL}; color: {TEXT}; border: 1px solid {STRONG_BORDER};
                   selection-background-color: {PRESSED}; outline: none; }}
    QDateTimeEdit::drop-down, QComboBox::drop-down {{ border: none; background: transparent; width: 28px; }}
    QDateTimeEdit::down-arrow, QComboBox::down-arrow {{ image: url("{_ARROWS}/arrow-down.svg"); width: 16px; height: 16px; }}
    QSpinBox::up-button, QSpinBox::down-button {{ border: none; background: transparent; width: 24px; }}
    QSpinBox::up-arrow {{ image: url("{_ARROWS}/arrow-up.svg"); width: 12px; height: 12px; }}
    QSpinBox::down-arrow {{ image: url("{_ARROWS}/arrow-down.svg"); width: 12px; height: 12px; }}
    QCheckBox {{ font-size: 14px; spacing: 8px; background: transparent; }}
    QCheckBox::indicator {{ width: 14px; height: 14px; border: 1px solid {STRONG_BORDER}; border-radius: 4px;
                            background: {CONTROL}; }}
    QCheckBox::indicator:hover {{ background: {HOVER}; }}
    QCheckBox::indicator:checked {{ background: {TEXT}; border-color: {TEXT}; image: url("{_ARROWS}/check.svg"); }}
    QCheckBox::indicator:focus {{ border-color: {FOCUS}; }}
    QCheckBox:disabled {{ color: {DISABLED}; }}
    QCheckBox::indicator:checked:disabled {{ background: {DISABLED}; border-color: {DISABLED}; }}
    QProgressBar {{ background: {CONTROL}; border: none; border-radius: 4px; min-height: 8px; max-height: 8px; }}
    QProgressBar::chunk {{ background: {TEXT}; border-radius: 4px; }}
    QScrollBar:vertical {{ width: 10px; background: transparent; }}
    QScrollBar::handle:vertical {{ background: {PRESSED}; border-radius: 3px; min-height: 32px; margin: 2px; }}
    QScrollBar::handle:vertical:hover {{ background: {STRONG_BORDER}; }}
    QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
    QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
    QToolTip {{ background: {CONTROL}; color: {TEXT}; border: 1px solid {BORDER}; padding: 4px 8px; font-size: 12px; }}
    QDialog, QMessageBox {{ background: {SURFACE}; }}
    QCalendarWidget QWidget {{ background: {CONTROL}; alternate-background-color: {CONTROL}; }}
    """


# ---------------------------------------------------------------- outlines
# The thin line around windows and cards. The person can pick another color in
# Settings > Appearance.
OUTLINE_DEFAULT = BORDER
OUTLINE_PRESETS = {
    "Default": BORDER,
    "Dark gray": "#4d4d4d",
    "Gray": "#7a7a7a",
    "Light gray": "#b3b3b3",
    "White": "#ffffff",
}
_outline = OUTLINE_DEFAULT


def outline() -> str:
    return _outline


def outlined(css: str) -> str:
    """Swap the default outline in a stylesheet for the chosen color."""
    return css if _outline == OUTLINE_DEFAULT else css.replace(f"solid {BORDER}", f"solid {_outline}")


def valid_color(value: str) -> bool:
    return bool(re.fullmatch(r"#[0-9a-fA-F]{6}", value or ""))


def set_outline(color: str) -> None:
    global _outline
    _outline = color.lower() if valid_color(color) else OUTLINE_DEFAULT


def apply_css(widget, css: str) -> None:
    """Set a window's stylesheet with the chosen outline, and remember the original."""
    widget._css_base = css
    widget.setStyleSheet(outlined(css))


def restyle(widget) -> None:
    """Re-apply the outline color to a window made with apply_css()."""
    base = getattr(widget, "_css_base", None)
    if base is None:
        return
    widget.setStyleSheet("")
    widget.setStyleSheet(outlined(base))
    from PySide6.QtWidgets import QWidget

    for c in [widget] + widget.findChildren(QWidget):
        c.update()


def dark_title_bar(widget) -> None:
    """Color the normal Windows title bar like the design. It keeps snapping, resizing and the usual buttons."""
    if sys.platform != "win32":
        return
    import ctypes

    def set_attribute(which: int, value: int) -> None:
        v = ctypes.c_int(value)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(int(widget.winId())), which, ctypes.byref(v), 4)

    def colorref(c: str) -> int:
        return int(c[5:7] + c[3:5] + c[1:3], 16)

    try:
        set_attribute(20, 1)  # dark mode (Windows 10 and 11)
        set_attribute(34, colorref(BORDER))  # border, caption and text colors (Windows 11 only)
        set_attribute(35, colorref(SURFACE))
        set_attribute(36, colorref(TEXT))
    except (OSError, AttributeError) as e:
        log.debug("Title bar color not available: %s", e)

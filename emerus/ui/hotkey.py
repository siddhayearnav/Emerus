"""System-wide shortcut on Windows using the Win32 RegisterHotKey API.

RegisterHotKey only tells Emerus when its own shortcut is pressed; it is not a
keyboard hook and does not see any other keys. No administrator rights needed.
"""

from __future__ import annotations

import logging
import sys
from typing import Callable, Optional

from PySide6.QtCore import QAbstractNativeEventFilter, QByteArray

log = logging.getLogger("emerus.hotkey")

MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN, MOD_NOREPEAT = 0x1, 0x2, 0x4, 0x8, 0x4000
WM_HOTKEY = 0x0312
HOTKEY_ID = 0xE3E5

VK = {"space": 0x20, "enter": 0x0D, "tab": 0x09, "esc": 0x1B, "escape": 0x1B,
      "insert": 0x2D, "home": 0x24, "end": 0x23, "pause": 0x13}
VK.update({f"f{i}": 0x6F + i for i in range(1, 13)})


def parse_hotkey(text: str) -> tuple[int, int]:
    """'Ctrl+Alt+Space' -> (modifiers, virtual key). Raises ValueError."""
    parts = [p.strip().lower() for p in text.replace("-", "+").split("+") if p.strip()]
    if len(parts) < 2:
        raise ValueError("Use at least one modifier, e.g. Ctrl+Alt+Space")
    mods = 0
    key = None
    for p in parts:
        if p in ("ctrl", "control"):
            mods |= MOD_CONTROL
        elif p == "alt":
            mods |= MOD_ALT
        elif p == "shift":
            mods |= MOD_SHIFT
        elif p in ("win", "windows", "meta"):
            mods |= MOD_WIN
        elif key is None:
            if p in VK:
                key = VK[p]
            elif len(p) == 1 and p.isalnum():
                key = ord(p.upper())
            else:
                raise ValueError(f"Unknown key: {p}")
        else:
            raise ValueError("Only one non-modifier key is allowed")
    if key is None or mods == 0:
        raise ValueError("Shortcut needs a modifier and a key")
    return mods, key


class _Filter(QAbstractNativeEventFilter):
    def __init__(self, callback: Callable[[], None]):
        super().__init__()
        self.callback = callback

    def nativeEventFilter(self, eventType, message):  # noqa: N802
        et = bytes(eventType) if isinstance(eventType, (QByteArray, bytes)) else str(eventType).encode()
        if et in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
            import ctypes.wintypes

            msg = ctypes.wintypes.MSG.from_address(int(message))
            if msg.message == WM_HOTKEY and msg.wParam == HOTKEY_ID:
                self.callback()
                return True, 0
        return False, 0


class GlobalHotkey:
    def __init__(self, app, callback: Callable[[], None], hwnd: int = 0):
        self.app = app
        self.hwnd = hwnd  # window that receives WM_HOTKEY (0 = thread queue)
        self.callback = callback
        self._filter: Optional[_Filter] = None
        self.registered: Optional[str] = None

    def register(self, text: str) -> tuple[bool, str]:
        self.unregister()
        if sys.platform != "win32":
            return False, "Global shortcuts are only implemented on Windows."
        try:
            mods, vk = parse_hotkey(text)
        except ValueError as e:
            return False, str(e)
        import ctypes

        if not ctypes.windll.user32.RegisterHotKey(ctypes.c_void_p(self.hwnd or None), HOTKEY_ID, mods | MOD_NOREPEAT, vk):
            return False, f"{text} is already used by another program. Pick another shortcut in Settings."
        self._filter = _Filter(self.callback)
        self.app.installNativeEventFilter(self._filter)
        self.registered = text
        log.info("Global shortcut registered: %s", text)
        return True, f"Shortcut: {text}"

    def unregister(self) -> None:
        if self.registered and sys.platform == "win32":
            import ctypes

            ctypes.windll.user32.UnregisterHotKey(ctypes.c_void_p(self.hwnd or None), HOTKEY_ID)
        if self._filter is not None:
            self.app.removeNativeEventFilter(self._filter)
            self._filter = None
        self.registered = None

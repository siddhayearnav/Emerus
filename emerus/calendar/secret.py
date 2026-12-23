"""Keeps the calendar link unreadable to other Windows accounts.

Uses Windows' own data protection (DPAPI): only programs running under your
Windows account, on this computer, can turn it back into text.
"""

from __future__ import annotations

import base64
import sys


def _dpapi(data: bytes, protect: bool) -> bytes:
    if sys.platform != "win32":
        raise OSError("Windows data protection isn't available")
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_char))]

    crypt = ctypes.WinDLL("crypt32", use_last_error=True)
    free = ctypes.WinDLL("kernel32").LocalFree
    free.argtypes = [ctypes.c_void_p]
    call = crypt.CryptProtectData if protect else crypt.CryptUnprotectData
    call.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                     wintypes.DWORD, ctypes.POINTER(Blob)]
    call.restype = wintypes.BOOL
    buf = ctypes.create_string_buffer(data, len(data))
    src, out = Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), Blob()
    if not call(ctypes.byref(src), None, None, None, None, 0x1, ctypes.byref(out)):  # 0x1: never show a prompt
        raise OSError(ctypes.get_last_error(), "Windows couldn't protect the calendar link")
    try:
        return ctypes.string_at(out.data, out.size)
    finally:
        free(out.data)


def hide(text: str) -> str:
    return base64.b64encode(_dpapi(text.encode(), True)).decode()


def reveal(stored: str) -> str:
    return _dpapi(base64.b64decode(stored), False).decode()

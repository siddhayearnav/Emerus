"""How many processor threads speech recognition should use right now.

Whisper's threads wait for each other at every step. If a game or another program needs the
processor, one of them is left waiting and all the others wait with it: on a 4-core test machine a
0.2 second job took 7.8 seconds. So it uses fewer while the processor is busy, but not too few: on a
12-thread laptop with a game open, two threads were half as fast as six, and four were the steadiest.
"""

from __future__ import annotations

import ctypes
import os
import sys
import threading
import time
from collections import deque
from typing import Optional

EVERY = 1.0  # seconds between looks at the processor
KEEP = 3  # looks remembered; the busiest one counts
SHARE = 0.7  # how much of the free processor to use: half of a laptop's threads are slow or shared


def busy_seconds() -> Optional[float]:
    """Processor time used by all programs since the computer started, or None if unknown."""
    if sys.platform == "win32":
        idle, kernel, user = ctypes.c_ulonglong(), ctypes.c_ulonglong(), ctypes.c_ulonglong()
        if not ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
            return None
        return (kernel.value + user.value - idle.value) / 1e7  # "kernel" includes the idle time
    try:
        with open("/proc/stat") as f:
            t = [int(x) for x in f.readline().split()[1:9]]
        return (sum(t) - t[3] - t[4]) / os.sysconf("SC_CLK_TCK")
    except (OSError, ValueError, IndexError):
        return None


def threads_for(most: int, others: float, cores: int) -> int:
    """`others`: how many cores' worth of work other programs are doing."""
    fewest = min(most, max(2, cores // 3))
    return max(fewest, min(most, int((cores - others) * SHARE)))


class ProcessorLoad:
    """Looks once a second at how busy other programs keep the processor."""

    def __init__(self):
        self.cores = os.cpu_count() or 4
        self._seen: deque[float] = deque(maxlen=KEEP)
        self._last: Optional[tuple[float, float, float]] = None
        self._started = False

    def start(self) -> None:
        if not self._started and busy_seconds() is not None:
            self._started = True
            threading.Thread(target=self._watch, name="emerus-load", daemon=True).start()

    def _watch(self) -> None:
        while True:
            self.look()
            time.sleep(EVERY)

    def look(self) -> None:
        busy = busy_seconds()
        if busy is None:
            return
        now, own = time.perf_counter(), time.process_time()
        if self._last is not None and now - self._last[0] > 0.05:
            t, b, o = self._last
            self._seen.append(max(0.0, ((busy - b) - (own - o)) / (now - t)))
        self._last = (now, busy, own)

    def threads(self, most: int) -> int:
        seen = list(self._seen)
        return threads_for(most, max(seen), self.cores) if seen else most


def stay_quick() -> None:
    """Windows may slow down programs without an open window to save power, most of all on battery.
    Emerus is waiting for you to speak, so it asks not to be slowed down."""
    if sys.platform != "win32":
        return

    class State(ctypes.Structure):
        _fields_ = [("version", ctypes.c_ulong), ("control", ctypes.c_ulong), ("state", ctypes.c_ulong)]

    try:
        k = ctypes.windll.kernel32
        k.GetCurrentProcess.restype = ctypes.c_void_p
        k.SetProcessInformation.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_ulong]
        s = State(1, 1, 0)  # version 1; take control of execution speed; and don't throttle it
        k.SetProcessInformation(k.GetCurrentProcess(), 4, ctypes.byref(s), ctypes.sizeof(s))  # 4: power throttling
    except (AttributeError, OSError):  # Windows before 10 1709
        pass

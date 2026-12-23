"""How long your last requests took, so that a slow one can be explained.

Kept: the time of day, the kind of request ("music_play"), and seconds. Never what you said.
"""

from __future__ import annotations

import json
import logging
from collections import deque
from datetime import datetime
from pathlib import Path
from typing import Optional

log = logging.getLogger("emerus.pipeline")

KEEP = 40


class ResponseTimes:
    def __init__(self, file: Optional[Path] = None):
        self.file = file
        self.rows: deque[dict] = deque(maxlen=KEEP)

    def add(self, request: str, understood: Optional[float], done: float, talked: float) -> None:
        """understood: from your last word until Emerus had it as text, below zero if a command started before
        you finished (see assistant/early.py). done: from there until it was carried out. talked: how long the
        spoken reply took. None means it was typed."""
        row = {"at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "request": request}
        for what, seconds in (("understood", understood), ("done", done), ("talked", talked)):
            row[what] = None if seconds is None else round(seconds, 2)
        self.rows.append(row)
        if self.file is None:
            return
        try:
            self.file.write_text("[\n" + ",\n".join(json.dumps(r) for r in self.rows) + "\n]\n", encoding="utf-8")
        except OSError as e:
            log.warning("Couldn't write %s: %s", self.file.name, e)

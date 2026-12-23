"""Knows which artist you mean: "weekend" -> The Weeknd, "ap dylan" -> AP Dhillon.

The speech model writes names the way they sound, and Spotify then searches for
the wrong word. This compares what was heard with the names in artists.json (and
any "artists" in your my_commands.json), first by the listed spellings, then by
sound. It only answers when one name is clearly the closest, so song titles and
kinds of music are left alone. Everything happens on this computer.
"""

from __future__ import annotations

import difflib
import json
import logging
import re
import unicodedata
from functools import lru_cache
from pathlib import Path
from typing import Iterable, Optional

log = logging.getLogger("emerus.artists")

FILE = Path(__file__).with_name("artists.json")
CLOSE = 0.84  # how alike two spellings must be, 0 to 1
AHEAD = 0.06  # and how far the runner-up must be behind

_BY = re.compile(r"^(.+?)\s+(?:by|from)\s+(.+)$", re.I)
# "the latest Drake songs", "Drake radio", "best of Drake", "songs of Drake": all just Drake.
_SORT = r"(?:latest|newest|new|recent|old|older|best|top(?: \d+)?|greatest|biggest|popular|famous|random|classic|all(?: the| of)?|any|more)"
_ALL_OF = re.compile(rf"^(?:(?:the|a|some|any)\s+)?(?:{_SORT}\s+)*(?:(?:songs?|hits?|music|tracks?|best|greatest hits)\s+(?:of|from|by)\s+)?(?:the\s+)?(.+?)$", re.I)
_MOST_OF = re.compile(rf"^(?:(?:the|a|some|any)\s+)?(?:{_SORT}\s+)*(.+?)(?:'s|s')?\s+(?:{_SORT}\s+)*(?:songs?|hits?|greatest hits|music|tracks?|radio|playlist|mix|album|discography|collection|gaane|gane|ke gaane|ka gaana|ke gane|ka gana)$", re.I)
_ANY_SONG = re.compile(
    r"^(?:the\s+|some\s+|a\s+|any\s+|all\s+)*(?:(?:latest|newest|new|recent|best|top|greatest|biggest|popular|famous|good|hit|other|more)\s+)*"
    r"(?:songs?|music|tracks?|hits?|albums?|stuff|something|anything|one|tunes)$", re.I)


def key(text: str) -> str:
    """Letters and digits only, without accents or a leading "the"."""
    t = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    t = re.sub(r"'s\b", "", t).replace("&", " and ").replace("$", "s")
    t = re.sub(r"^\s*(?:the|artist|singer|rapper)\s+", "", t)
    return re.sub(r"[^a-z0-9]+", "", t)


_SOUNDS = [(r"ph", "f"), (r"[ck]h", "k"), (r"gh", "g"), (r"([bdjtsz])h", r"\1"), (r"ck|q|c(?![eiy])", "k"), (r"c|z", "s"), (r"x", "ks"), (r"w", "v"),
           (r"j", "g"), (r"ee|ea|ie|y", "i"), (r"oo|ou", "u"), (r"[aeou]+", "a"), (r"(.)\1+", r"\1")]


@lru_cache(maxsize=4096)
def sound(k: str) -> str:
    """A rough spelling of how a key() sounds, so "dhillon" and "dillon" are the same."""
    for pattern, to in _SOUNDS:
        k = re.sub(pattern, to, k)
    return k


class Artists:
    def __init__(self, file: Path = FILE):
        try:
            data = json.loads(file.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            log.warning("No artist names: %s", e)
            data = {}
        self.extra: list[str] = []  # names from my_commands.json
        self._spellings: list[tuple[str, str]] = []
        self._exact: dict[str, str] = {}
        for name, heard in data.items():
            if not name.startswith("_"):
                self._exact[key(name)] = name
                self._spellings += [(w, name) for w in [name, *heard]]
                for h in heard:
                    self._exact.setdefault(key(h), name)

    def spellings(self) -> list[tuple[str, str]]:
        """(how it may be written, the artist), for the second listen in audio/names.py."""
        return self._spellings + [(x, x) for x in self.extra]

    def exactly(self, text: str) -> bool:
        """Is this an artist's name, spelled one of the listed ways?"""
        return key(text) in self._exact or any(key(text) == key(x) for x in self.extra)

    def find(self, text: str, extra: Iterable[str] = ()) -> Optional[str]:
        """The artist whose name this is, or None. `extra` are more names to expect."""
        k = key(text)
        if len(k) < 2:
            return None
        names = {**self._exact, **{key(x): x for x in map(str, [*self.extra, *extra]) if key(x)}}
        if k in names:
            return names[k]
        if len(k) < 5:
            return None  # too short to guess
        best: dict[str, float] = {}
        s = sound(k)
        for other, name in names.items():
            if len(other) < 5 or abs(len(other) - len(k)) > 4:
                continue
            by_letters = difflib.SequenceMatcher(None, k, other).ratio()
            if by_letters < 0.6:
                continue
            by_sound = difflib.SequenceMatcher(None, s, sound(other)).ratio()
            best[name] = max(best.get(name, 0.0), (by_letters + by_sound) / 2)
        ranked = sorted(best.items(), key=lambda x: -x[1])
        if ranked and ranked[0][1] >= CLOSE and (len(ranked) == 1 or ranked[0][1] - ranked[1][1] >= AHEAD):
            return ranked[0][0]
        return None

    def request(self, query: str, extra: Iterable[str] = ()) -> tuple[str, str]:
        """(what to search for, the artist it should be by or ""), from what was said after "play"."""
        extra = list(extra)
        name = self.find(query, extra)
        if name:
            return name, name
        for pattern in (_ALL_OF, _MOST_OF):
            m = pattern.match(query)
            name = self.find(m.group(1), extra) if m else None
            if name:
                return name, name
        m = _BY.match(query)
        if m:
            name = self.find(m.group(2), extra)
            if _ANY_SONG.match(m.group(1)):
                return name or m.group(2), name or ""  # an unknown name may be misspelled, so it can't be checked
            if name:
                return f"{m.group(1)} {name}", name
        return query, ""


def is_by(artists: str, name: str) -> bool:
    """Is `name` one of the "A, B" artists of a song?"""
    want = key(name)
    if not want:
        return False
    parts = [key(p) for p in re.split(r",|&|\bfeat\.?|\bx\b", artists)] + [key(artists)]
    return any(p == want or (len(want) > 3 and (want in p or difflib.SequenceMatcher(None, p, want).ratio() >= 0.8)) for p in parts if p)

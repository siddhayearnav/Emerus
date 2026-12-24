"""Which chat did you mean? Matches what was heard to your chat names by sound.

"Message look at fonts" isn't a chat, but it sounds like one of yours. A match counts as sure only if it is
close and clearly closer than every other chat. Otherwise you're asked. Everything stays on this computer.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import date, timedelta
from typing import Callable, Iterable

import numpy as np

from emerus.assistant.people import _Sounds, far, sounds

SURE = 0.3  # at most this far from what was heard...
CLEAR = 0.1  # ...and every other chat at least this much further
MAYBE = 0.42  # worth asking about
WORD = 0.55  # in names with as many words, no word may sound less alike than this: "Book Club" isn't "Coding Club"
SAME = 0.02  # it sounds just like it, however short
SOFT = 0.03  # an "r" at the end may be no more than a vowel
PART = 0.05  # you said only part of the name
SHORT = 5  # with fewer sounds than this, too many names are alike ("Riya", "Priya") to be sure
MOST = 4  # that many to choose from
KEEP = 1000  # chat names remembered
FRESH = 2  # days until the whole list is read again
PATIENCE = 8  # looks without a new name before it's the end of the list
_LAST_R = re.compile(r"(?<=[aeiou])re?\b")
_DIGITS = dict(zip("0123456789", "zero one two three four five six seven eight nine".split()))

_ONES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
_TENS = "twenty thirty forty fifty sixty seventy eighty ninety".split()
_VALUE = {**{w: i for i, w in enumerate(_ONES)}, **{w: 10 * i for i, w in enumerate(_TENS, 2)}}


def numbers(name: str) -> list[int]:
    """The numbers in a name: 20 for "20" and "twenty", 21 for "twenty one". Anything longer stays in pieces, so it won't match and you're asked."""
    out, tens = [], False
    for w in re.findall(r"\d+|[^\W\d_]+", unicodedata.normalize("NFKD", name).lower()):
        n = int(w) if w.isdecimal() else _VALUE.get(w)
        if tens and n is not None and 0 < n < 10 and not w.isdecimal():
            out[-1] += n
        elif n is not None:
            out.append(n)
        tens = w in _TENS
    return out


def words(name: str) -> list[str]:
    s = "".join(c if unicodedata.category(c)[0] in "LN" else " " for c in unicodedata.normalize("NFKD", name) if unicodedata.category(c) != "Mn")
    return re.sub(r"\d", lambda m: f" {_DIGITS.get(m[0], '')} ", s.lower()).split()


def _parts(name: str) -> list[str]:
    """The name, and the pieces of it you might say: "Physics Batch 2" -> "physics", "physics batch", "batch two", ..."""
    w = words(name)
    runs = {" ".join(w[i:j]) for i in range(len(w)) for j in range(i + 1, min(len(w), i + 4) + 1)} - {" ".join(w)}
    return [" ".join(w), *(r for r in sorted(runs) if len(sounds(r)) > 3)]


class Chats:
    def __init__(self, names: Iterable[str]):
        self.names = [n for n in dict.fromkeys(names) if sounds(" ".join(words(n)))]
        parts = [(i, PART if k else 0.0, p) for i, n in enumerate(self.names) for k, p in enumerate(_parts(n))]
        self._of, self._extra = np.array([i for i, _, _ in parts], int), np.array([e for _, e, _ in parts])
        self._sounds = _Sounds([p for *_, p in parts])

    def _far(self, heard: str) -> tuple[np.ndarray, np.ndarray]:
        """(how far each name sounds from this, and the same for whole names only)"""
        said = " ".join(words(heard))
        d = self._one(said)
        if (soft := _LAST_R.sub("a", said)) != said:  # "Maya" is written as "meer" or "Mire"
            d = tuple(np.minimum(x, y + SOFT) for x, y in zip(d, self._one(soft)))
        return d

    def _one(self, said: str) -> tuple[np.ndarray, np.ndarray]:
        every = self._sounds
        best, whole = np.full((2, len(self.names)), 9.0)
        n = len(sounds(said))
        near = np.flatnonzero((every.lengths <= 1.8 * n + 1) & (every.lengths >= n / 1.8 - 1))  # the rest can't be alike
        if n and len(near):
            few = _Sounds([])
            few.names, few.lengths = list(near), every.lengths[near]
            few.codes = every.codes[near, :few.lengths.max()]
            d, extra = few.far(said), self._extra[near]
            np.minimum.at(best, self._of[near], d + extra)
            np.minimum.at(whole, self._of[near][extra == 0], d[extra == 0])
        return best, whole

    def ranked(self, heard: str) -> list[tuple[float, str]]:
        """Every chat with how far it sounds from this, closest first."""
        d = self._far(heard)[0]
        return [(float(d[i]), self.names[i]) for i in np.argsort(d, kind="stable")]

    def match(self, heard: str) -> tuple[list[str], bool]:
        """(the chats it can be, is it surely the first one?)"""
        d, whole = self._far(heard)
        order = [int(i) for i in np.argsort(d, kind="stable")[:MOST]]
        if not order or d[order[0]] > MAYBE:
            return [], False
        first, best = order[0], d[order[0]]
        clear = len(order) == 1 or d[order[1]] - best >= CLEAR
        long = len(sounds(" ".join(words(heard)))) >= SHORT
        sure = clear and whole[first] == best and (best <= SAME or best <= SURE and long and each_word(heard, self.names[first]))
        return [self.names[i] for i in order if d[i] <= min(MAYBE, best + 0.15)], bool(sure)


def each_word(heard: str, name: str) -> bool:
    a, b = words(heard), words(name)
    if numbers(heard) != numbers(name):
        return False  # "Batch 3" isn't "Batch 2"
    return len(a) != len(b) or all(far(x, y) <= WORD for x, y in zip(a, b))


class ChatList:
    """The names of your chats, kept in your settings on this computer so the whole list isn't read every time."""

    def __init__(self, get: Callable[[str], object], set_: Callable[[str, object], None], today: Callable[[], date] = date.today):
        self.get, self.set, self.today = get, set_, today
        self._of: list[str] = []
        self._chats = Chats([])

    def _saved(self) -> dict:
        saved = self.get("whatsapp_chats")
        return saved if isinstance(saved, dict) else {}

    def names(self) -> list[str]:
        names = self._saved().get("names")
        return [n for n in names if isinstance(n, str)] if isinstance(names, list) else []

    @property
    def old(self) -> bool:
        """Is it time to read the whole list again?"""
        try:
            return self.today() - date.fromisoformat(str(self._saved().get("read"))) >= timedelta(days=FRESH)
        except ValueError:
            return True

    def add(self, names: Iterable[str], whole: bool = False) -> None:
        """Names just seen. `whole`: the list was read from top to bottom. A few can still be missed, so none are dropped."""
        had = self.names()
        now = list(dict.fromkeys([*names, *had]))[:KEEP]
        if whole or set(now) != set(had):
            self.set("whatsapp_chats", {"names": now, "read": self.today().isoformat() if whole else self._saved().get("read")})

    def drop(self, name: str) -> None:
        """This chat isn't there any more."""
        self.set("whatsapp_chats", {**self._saved(), "names": [n for n in self.names() if n != name]})

    def match(self, heard: str) -> tuple[list[str], bool]:
        names = self.names()
        if names != self._of:
            self._of, self._chats = names, Chats(names)
        return self._chats.match(heard)


def read_all(rows: Callable[[], list[str]], on: Callable[[], object], clock: Callable[[], float], sleep: Callable[[float], None],
             seconds: float, most: int = KEEP, enough: Callable[[list[str]], bool] = lambda _new: False) -> tuple[list[str], bool]:
    """Every name in a list that only shows some at a time. `on` scrolls further. Stops at the end, when time is up,
    or when the new names are `enough`. Returns the names, and whether that's all of them."""
    seen: dict[str, None] = {}
    end, still = clock() + seconds, 0
    while still < PATIENCE and len(seen) < most and clock() < end:
        new = [n for n in dict.fromkeys(rows()) if n not in seen]  # while the list redraws, there may be none, or the same ones again
        seen.update(dict.fromkeys(new))
        still = 0 if new else still + 1
        if new and enough(new):
            break
        on()
        sleep(0.12)
    return list(seen)[:most], still >= PATIENCE

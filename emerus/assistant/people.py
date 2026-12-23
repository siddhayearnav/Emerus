"""Common Indian names, and the ones you add yourself, with the spelling to use.

The speech model often writes names the way they sound ("Agraval", "Wickram"). This
finds the names that sound like what was heard. audio/names.py then listens to that
part of the recording again with those names in mind, and merge() lets only names
through, so the rest of the sentence stays as it was. Everything happens on this computer.
"""

from __future__ import annotations

import difflib
import json
import logging
import re
from functools import lru_cache
from pathlib import Path
from typing import Callable, Optional

import numpy as np

from emerus.assistant.artists import key

log = logging.getLogger("emerus.people")

FILE = Path(__file__).with_name("people.json")
MAX_OWN = 50
MAX_LENGTH = 60
HINTED = 5  # this many of your own names are hinted at from the start. The speech model only reads a short hint.
IN_ADDRESS = 0.08  # in an email address nearly every word is somebody's name
_PLAIN = set("underscore dash hyphen info office contact support admin hello help sales team mail email school college student class work home music game gaming "
             "official zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty "
             "thirty forty fifty sixty seventy eighty ninety hundred thousand double triple period point plus minus capital small".split())
AS_GOOD_AS = 0.08  # an odd word this close to a name on the list is that name: "Bizwas" -> Biswas
SAME = 0.1  # sounds this close to one of your names: it's yours
NEAR = 0.3  # how far a name may sound from what was heard and still be worth a listen
NEXT = 0.2  # the same for a word that follows a name, since that one is often an ordinary word
FARTHEST = 0.32  # what comes out of the second listen may not sound less alike than this
# The names most different from each other, for a box that asks for a name.
EXAMPLES = "Aarav Sharma, Priya Patel, Rohan Deshmukh, Ananya Iyer, Siddharth Kulkarni, Neha Chatterjee, Gurpreet Singh, Karthik Reddy"
_WORD = re.compile(r"[^\W\d_][\w']*")
_NOT_A_NAME = {"hey", "emerus", "the", "and", "for", "spotify"}

# Rough sounds: th/t, dh/d and bh/b are the same to an English speech model.
_SOUNDS = [(re.compile(a), b) for a, b in (
    (r"chh?|tch", "C"), (r"sh", "S"), (r"ph", "f"), (r"th", "t"), (r"dh", "d"), (r"kh|ck|q|c(?![iey])", "k"), (r"gh", "g"), (r"jh", "j"), (r"bh", "b"),
    (r"w", "v"), (r"c|z", "s"), (r"x", "ks"), (r"ee|ie|ea|y", "i"), (r"oo|ou", "u"), (r"ai|ei", "e"), (r"au|aw", "o"), (r"[^a-zCS]", ""), (r"(.)\1+", r"\1"))]
_SYMBOLS = "abcdefghijklmnopqrstuvwxyzCS"
_AT = {c: i for i, c in enumerate(_SYMBOLS)}
_ALIKE = {"mn": .4, "lr": .5, "ln": .7, "gj": .5, "fv": .4, "fp": .4, "bp": .4, "dt": .3, "gk": .4, "Cj": .4, "Ss": .3, "CS": .4, "bv": .35, "dr": .6, "Ct": .6,
          "js": .5, "bm": .7, "hk": .6, "Sj": .5, "st": .7}


def _costs() -> tuple[np.ndarray, np.ndarray]:
    """(putting one sound for another, leaving one out). The last row is for the space after a shorter name."""
    n = len(_SYMBOLS)
    swap = np.full((n + 1, n + 1), 1.2)
    vowels = [_AT[c] for c in "aeiou"]
    swap[np.ix_(vowels, vowels)] = .35
    for (a, b), cost in _ALIKE.items():
        swap[_AT[a], _AT[b]] = swap[_AT[b], _AT[a]] = cost
    np.fill_diagonal(swap, 0)
    drop = np.array([.35 if c == "h" else .45 if c in "aeiou" else .55 if c in "rn" else .8 for c in _SYMBOLS] + [0.0])
    return swap, drop


_SWAP, _DROP = _costs()


@lru_cache(maxsize=4096)
def sounds(word: str) -> str:
    word = key(word)
    for pattern, to in _SOUNDS:
        word = pattern.sub(to, word)
    return word


class _Sounds:
    """How far one word sounds from each of many names, all at once: under a millisecond for a thousand."""

    def __init__(self, names: list[str]):
        self.names = names
        said = [sounds(n) for n in names]
        self.lengths = np.array([len(s) for s in said], int)
        self.codes = np.full((len(said), max(self.lengths, default=0)), len(_SYMBOLS))
        for i, s in enumerate(said):
            self.codes[i, :len(s)] = [_AT[c] for c in s]

    def far(self, word: str) -> np.ndarray:
        """0 for the same sound, about 1 for nothing in common."""
        said = [_AT[c] for c in sounds(word)]
        if not self.names or not said:
            return np.ones(len(self.names))
        skip = _DROP[self.codes]
        row = np.concatenate([np.zeros((len(self.names), 1)), np.cumsum(skip, axis=1)], axis=1)
        for c in said:
            new = np.empty_like(row)
            new[:, 0] = row[:, 0] + _DROP[c]
            for j in range(self.codes.shape[1]):
                new[:, j + 1] = np.minimum(np.minimum(row[:, j + 1] + _DROP[c], new[:, j] + skip[:, j]), row[:, j] + _SWAP[c][self.codes[:, j]])
            row = new
        return row[:, -1] / np.maximum(self.lengths, len(said))


def far(a: str, b: str) -> float:
    return float(_Sounds([b]).far(a)[0])


def clean(names: object) -> list[str]:
    """Your own names from the settings, tidied: at most MAX_OWN, no repeats."""
    out: list[str] = []
    for n in names if isinstance(names, list) else []:
        n = re.sub(r"\s+", " ", re.sub(r"[^\w'.\- ]+", " ", str(n))).strip(" .-'")[:MAX_LENGTH].strip()
        if len(key(n)) > 1 and n.lower() not in {x.lower() for x in out}:
            out.append(n)
    return out[:MAX_OWN]


class People:
    def __init__(self, file: Path = FILE):
        try:
            data = json.loads(file.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            log.warning("No list of names: %s", e)
            data = {}
        first, last, keep = (" ".join(data.get(k) or []).split() for k in ("first", "last", "keep"))
        self._listed = list(dict.fromkeys([*first, *last]))
        self._leave = {w.lower() for w in keep} | _NOT_A_NAME
        self.asked = False  # is Emerus waiting for a name, such as in a form?
        self.own: Optional[list[str]] = None
        self.set_own([])

    def set_own(self, names: list[str]) -> None:
        """Your own names, most important first."""
        if names == self.own:
            return
        self.own = names
        self._own_words = [w for w in dict.fromkeys(" ".join(names).split()) if len(sounds(w)) > 2]
        self._mine = _Sounds(self._own_words)
        self._all = _Sounds([*self._own_words, *(n for n in self._listed if n not in self._own_words)])
        self._spelled = {n.lower(): n for n in reversed(self._all.names)}

    def hint(self) -> str:
        """For the speech model to read first. In this form it spells your names right without hearing them everywhere."""
        mine = ""
        if self.own:  # the first name once more on its own, or the surname gets added when you leave it out
            mine = f"Hello, this is {', '.join(self.own[:HINTED])}. {self.own[0].split()[0]} said yes."
        return f"Names: {EXAMPLES}. {mine}".strip() if self.asked else mine

    def listed(self, word: str) -> bool:
        return word in self._listed

    def is_name(self, word: str) -> bool:
        return word.lower() in self._spelled

    def like(self, word: str, most: int, within: float) -> list[str]:
        """Names that sound like this word, closest first."""
        if len(word) < 3:
            return []
        d = self._all.far(word)
        return [self._all.names[i] for i in np.argsort(d, kind="stable")[:most] if d[i] <= within]

    def respell(self, text: str, familiar: Callable[[str], bool]) -> str:
        """The usual spelling for what is a name in all but spelling: "Sachin Komble" -> "Sachin Kamble"."""
        out, done, before = "", 0, ""
        for m in _WORD.finditer(text):
            w = re.sub(r"'s?$", "", m[0])
            if w[0].isupper() and len(w) > 3 and w.lower() not in self._leave and not self.is_name(w):
                close = AS_GOOD_AS if not familiar(w) else 0 if self.is_name(before) else -1
                d = self._all.far(w)
                if d.min() <= close:
                    out += text[done:m.start()] + self._all.names[int(d.argmin())]
                    done = m.start() + len(w)
                    w = self._all.names[int(d.argmin())]
            before = w
        return out + text[done:]

    def in_address(self, local: str) -> str:
        """The part of an email address before the @, with names in their usual spelling: "nihasherma99" -> "nehasharma99".

        One letter at a time means you spelled it, so that stays."""
        if len(re.findall(r"(?<![a-z])[a-z](?![a-z])", local, re.I)) > 2:
            return local

        def right(m: re.Match) -> str:
            w = m[0]
            if len(w) < 4 or w.lower() in _PLAIN or self.is_name(w):
                return w
            d = self._all.far(w)
            best, name = float(d.min()), self._all.names[int(d.argmin())]
            if len(w) > 6:  # a first name and a surname written as one
                for i in range(3, len(w) - 2):
                    a, b = self._all.far(w[:i]), self._all.far(w[i:])
                    both = float(a.min() * i + b.min() * (len(w) - i)) / len(w)
                    if both < best - 0.02:
                        best, name = both, self._all.names[int(a.argmin())] + self._all.names[int(b.argmin())]
            return name if best <= IN_ADDRESS else w

        return re.sub(r"[A-Za-z]+", right, local)

    def yours(self, text: str) -> str:
        """Your own spelling for a name that sounds the same: "Mira" -> "Meera", if that's the one you added."""
        if not self._own_words:
            return text

        def right(m: re.Match) -> str:
            w, s = re.fullmatch(r"(.+?)('s?)?", m[0]).groups(default="")
            if not w[0].isupper() or len(w) < 3 or w.lower() in self._leave or w in self._own_words:
                return m[0]
            d = self._mine.far(w)
            return self._own_words[int(d.argmin())] + s if d.min() <= SAME else m[0]

        return _WORD.sub(right, text)

    def maybe(self, text: str, familiar: Callable[[str], bool]) -> tuple[int, list[str]]:
        """(where to listen again from, the names it may have been), or (0, []) if nothing here looks like a misspelled name.

        `familiar` tells whether the speech model knows a word as a whole. It spells those right."""
        words = [(m.start(), re.sub(r"'s?$", "", m[0])) for m in _WORD.finditer(text)]
        names: list[str] = []
        start = None
        for i, (at, w) in enumerate(words):
            if w.lower() in self._leave or not (w[0].isupper() or self.asked):
                continue
            after = words[i + 1][1] if i + 1 < len(words) else ""
            odd = len(w) > 2 and not self.is_name(w) and (self.asked or not familiar(w))
            found = self.like(w, 5, NEAR) if odd else []
            if after and (odd or self.is_name(w)) and after.lower() not in self._leave and not self.is_name(after) and (after[0].isupper() or self.asked):
                found += self.like(after, 3, NEXT)
            if after and odd:  # "Rutu Jha" -> Rutuja
                found += self.like(w + after, 2, NEXT)
            if found:
                start = at if start is None else start
                names += found
        return start or 0, list(dict.fromkeys(names))[:14]

    def merge(self, old: str, new: str, familiar: Callable[[str], bool]) -> str:
        """`old`, with only those words from `new` that turned something odd into a name."""
        a, b = list(_WORD.finditer(old)), list(_WORD.finditer(new))
        out, done = "", 0
        same = difflib.SequenceMatcher(None, [m[0].lower() for m in a], [m[0].lower() for m in b], autojunk=False)
        for op, a1, a2, b1, b2 in same.get_opcodes():
            if op != "replace" or a2 - a1 > 3 or b2 - b1 > 2:
                continue
            was, now = a[a1:a2], b[b1:b2]
            if not all(self.is_name(re.sub(r"'s?$", "", m[0])) for m in now):
                continue
            beside = a1 > 0 and self.is_name(a[a1 - 1][0]) and was[0][0][0].isupper()
            odd = any(m[0][0].isupper() and not self.is_name(m[0]) and m[0].lower() not in self._leave and not familiar(m[0]) for m in was)
            if not (self.asked or odd or beside) or far("".join(m[0] for m in was), "".join(m[0] for m in now)) > FARTHEST:
                continue
            out += old[done:was[0].start()] + " ".join(m[0] for m in now)
            done = was[-1].end()
        return out + old[done:]

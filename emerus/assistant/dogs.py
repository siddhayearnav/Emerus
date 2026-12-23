"""Easter egg: say "Anubhav" and the dogs come (see ui/dogs.py).

The speech model doesn't know the name, so it writes what it sounds like: "Anubav",
"Anu Bhav", "on above", "a new buff". said() takes only spellings close to the name. meant() takes
the rest too, and is only for words said to Emerus that mean nothing else. perhaps() is wider still:
enough to listen to it a second time, not enough to act on.
All want the name and nothing more, so "remind me to call Anubhav" stays a reminder.
"""

from __future__ import annotations

import re

SECONDS = 5.0  # from the first dog to an empty screen

_VOWEL = "[aeiou]"
_SAID = re.compile(rf"(?:an+[uio]+b+h?(?:{_VOWEL}+(?:r?[vfw]|h|rth)[aeiou]?|a+[ou]|hav))+")
_ALSO_SAID = re.compile(r"(?:anubha)+")  # the end is easily swallowed
_MEANT = re.compile(rf"(?:h?[aeou]n+(?:d|e?w|[aeiouy]){{0,3}}[bp]+h?{_VOWEL}+(?:[vfwh]+|r(?:th|v|d)?|l|b)?[aeiou]?l?|anubis)+")

_PERHAPS = re.compile(r"(?:h|i?k|y)?[aeiou]+[nm][a-z]{0,4}[bpv][a-z]{0,7}")
_TEACH = re.compile(r"(?:teach|learn|train)(?: (?:you|me|my|the|name|word|how i say|how to say))*[ ,:]+(?P<name>.+)", re.I)
PROMPT = "Anubhav."  # for listening once more to something that sounded like it


def _letters(text: str) -> str:
    return re.sub(r"[^a-z]", "", text.lower())


def said(text: str) -> bool:
    k = _letters(text)
    return bool(_SAID.fullmatch(k) or _ALSO_SAID.fullmatch(k))


def meant(text: str) -> bool:
    return len(text.split()) <= 6 and bool(_MEANT.fullmatch(_letters(text)))


def perhaps(text: str) -> bool:
    words = text.split()  # "Anubhav is late" is about him, not for the dogs
    return len(words) <= 4 and not any(map(said, words)) and bool(_PERHAPS.fullmatch(_letters(text)))


def teach(text: str) -> bool:
    """"Teach Anubhav", "learn my Anubhav", "learn how I say Anubhav"."""
    m = _TEACH.match(text.strip())
    return bool(m) and (said(m["name"]) or meant(m["name"]))

"""Email addresses the way people say them, and the way the speech model writes them down."""

from __future__ import annotations

import re
from typing import Optional

_OK = re.compile(r"[a-z0-9_](?:[a-z0-9._%+-]*[a-z0-9_])?@(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,24}")
_ONES = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
                                    "seventeen eighteen nineteen".split())}
_ONES["oh"] = 0
_TENS = {w: i * 10 for i, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)}
PROVIDERS = {"gmail": "gmail.com", "googlemail": "googlemail.com", "outlook": "outlook.com", "hotmail": "hotmail.com", "yahoo": "yahoo.com",
             "icloud": "icloud.com", "proton": "proton.me", "protonmail": "protonmail.com", "live": "live.com", "rediffmail": "rediffmail.com"}
_GMAIL = re.compile(r"(?:g-?mail|gmal|gmial|jmail|geemail|gee-?mail|g\.mail)(?:\.?(?:com|con|calm|kom|come))?")
AT = r"(?:\s+at\s+the\s+rate(?:\s+of)?\s+|\s+at\s+sign\s+|\s*@\s*|\s+at\s+)"


def _numbers(words: list[str]) -> list[str]:
    """"two thousand six" -> 2006, "four twenty" -> 420, "double five" -> 55. Other words stay."""
    out, i = [], 0
    while i < len(words):
        w = words[i]
        if w in ("double", "triple") and i + 1 < len(words) and (words[i + 1] in _ONES or len(words[i + 1]) == 1):
            nxt = words[i + 1]
            out.append(str(_ONES.get(nxt, nxt)) * (2 if w == "double" else 3))
            i += 2
        elif w in _TENS or w in _ONES:
            n = _TENS.get(w, _ONES.get(w))
            i += 1
            if w in _TENS and i < len(words) and 0 < _ONES.get(words[i], 0) < 10:
                n += _ONES[words[i]]
                i += 1
            if i < len(words) and words[i] in ("hundred", "thousand"):
                n *= 100 if words[i] == "hundred" else 1000
                i += 1
                if i < len(words) and words[i] == "and":
                    i += 1
                rest = _TENS.get(words[i], _ONES.get(words[i])) if i < len(words) else None
                if rest is not None:
                    i += 1
                    if rest >= 20 and i < len(words) and 0 < _ONES.get(words[i], 0) < 10:
                        rest += _ONES[words[i]]
                        i += 1
                    n += rest
            out.append(str(n))
        else:
            out.append(w)
            i += 1
    return out


def valid(address: str) -> bool:
    return len(address) <= 254 and ".." not in address and _OK.fullmatch(address) is not None


def parse(said: str) -> Optional[str]:
    """The address in these words, or None if they aren't one."""
    t = re.sub(r"\s+", " ", said.lower()).strip(" .,!?;:<>\"'“”")
    t = re.sub(r"\b([a-z0-9]) (?:as in|for) [a-z]+\b", r"\1", t)  # "b as in boy"
    t = re.sub(r"\b([a-z0-9])(?:[-.] ?(?=[a-z0-9]\b))", r"\1 ", t) if re.search(r"(?:\b[a-z0-9]-){2}", t) else t  # "M-A-Y-A"
    parts = re.split(AT, t)
    if len(parts) == 1:  # the "at" got lost: "maya gmail.com"
        m = re.fullmatch(rf"(.+?)\s+({_GMAIL.pattern}|(?:{'|'.join(PROVIDERS)})(?:\.\w+)?)", t)
        parts = [m[1], m[2]] if m else parts
    if len(parts) != 2:
        return None

    def join(x: str) -> str:
        x = re.sub(r"\s*\b(?:dot|period|point)\b\s*", " . ", x)
        x = re.sub(r"\s*\b(?:under ?score)\b\s*", " _ ", x)
        x = re.sub(r"\s*\b(?:dash|hyphen|minus)\b\s*", " - ", x)
        x = re.sub(r"\s*\bplus\b\s*", " + ", x)
        return "".join(_numbers(re.sub(r"\b(?:capital|small|lowercase|uppercase|all one word)\b", " ", x).split()))

    local, host = join(parts[0]), join(parts[1]).strip(",")
    if _GMAIL.fullmatch(host):
        host = "gmail.com"
    address = f"{local}@{PROVIDERS.get(host, host)}"
    return address if valid(address) else None


def aloud(address: str) -> str:
    """For the voice: "maya.k at gmail dot com"."""
    local, _, host = address.partition("@")
    return f"{re.sub(r'(?<=[a-z])(?=[0-9])', ' ', local).replace('.', ' dot ').replace('_', ' underscore ').replace('-', ' dash ')} at {host.replace('.', ' dot ')}"

"""What you say when you trip over your words, turned into what you meant.

    "set an alarm for 7, no wait, 8 am"  ->  "set an alarm for 8 am"
    "open Chrome, I mean Spotify"        ->  "open Spotify"
    "um set a set a timer"               ->  "set a timer"

A correction is used only if the sentence is a command Emerus knows once it's mended. Otherwise the
words stay as they were. Messages, emails and text to type are your own words, so those are never touched.
"""

from __future__ import annotations

import re
from typing import Callable, Optional

_UM = re.compile(r"(?:(?<=\s)|^)(?:u+m+|u+h+|umm+|uhm+|hmm+)(?!\s+huh)\b[,.]*\s*", re.I)
# Your own words from here on. What comes before may still be mended.
_OWN = re.compile(r"\b(?:saying|says?|typ(?:e|ing)|write down|that says|tell(?:ing)?|dictate|e-?mail|mail|subject|routine)\b", re.I)
_VERB = r"(?:open|close|quit|launch|start|stop|play|set|put on|remind me|wake me up|pause|skip|show|hide|add|move|message|text|search|take|turn|lock in|delete|cancel)"
_AGAIN = [
    (re.compile(rf"^(?P<x>{_VERB}(?: (?:an?|the|my|me|to))?)[,.]* (?P=x)\b(?= \w)", re.I), r"\g<x>"),
    (re.compile(rf"^(?P<x>{_VERB}) (?:an?|the|my)[,.]* (?P=x)\b(?= \w)", re.I), r"\g<x>"),
    (re.compile(rf"^(?P<x>{_VERB} (?:an?|the|my) \w+)[,.]* (?P=x)\b", re.I), r"\g<x>"),
    (re.compile(r"\b(?P<x>for|to|at|the|an?|my|me|of|in)[,]? (?P=x)\b(?= \w)(?! do\b)", re.I), r"\g<x>"),
]

_OOPS = r"(?:no|nah|oh|oops|sorry|wait|actually|my bad)"
_MEANT = r"(?:i mean(?:t)?(?: to say)?|i wanted to say|or rather|make (?:it|that)|scratch that|not that)"
_MARK = re.compile(rf"(?P<stop>[\s,.;!?-]*[,.;!?-]\s*|\s+)(?P<said>(?:{_OOPS}[\s,.!-]+)*{_MEANT}|{_OOPS}(?:[\s,.!-]+{_OOPS})*)(?=[\s,.!-]+\w)[\s,.!-]+", re.I)
_NUM = r"(?:\d+(?:\.\d+)?|an?|one|two|three|four|five|six|seven|eight|nine|ten|fifteen|twenty|thirty|forty|forty[ -]five|fifty|sixty|ninety|half an)"
_LENGTH = re.compile(rf"\b{_NUM}[ -](?:seconds?|secs?|minutes?|mins?|hours?|hrs?|days?|weeks?)\b", re.I)
_CLOCK = re.compile(r"\b(?:\d{1,2}(?::\d\d)?(?: ?[ap]\.?m\b\.?)?(?! ?(?:%|percent|seconds?|minutes?|mins?|hours?|days?|weeks?|songs?)\b)(?! \d)|noon|midnight)", re.I)
_DAY = re.compile(r"\b(?:(?:on |next |this )*(?:mon|tues|wednes|thurs|fri|satur|sun)day|today|tomorrow|tonight)\b", re.I)
_HALF = re.compile(r" ?[ap]\.?m\b\.?$", re.I)
_WAY = re.compile(r"\b(?:up|down|on|off)\b", re.I)
_LEVEL = re.compile(r"\b\d{1,3}(?: ?%| percent)?(?=$)", re.I)
_NAMED = re.compile(r"^(?P<verb>(?:open|close|quit|exit|launch|switch to|play|put on|(?:send )?(?:a )?(?:message|text|whatsapp)(?: to)?|open (?:my |the )?chat with)) (?P<name>.+)$", re.I)
_REST = re.compile(r"^(?P<name>.+?)(?P<rest>[\s,]+(?:on|in|via|from) (?:whats ?app|spotify|you ?tube|instagram|telegram|discord)\b.*|[\s,]+(?:saying|that says|at|by|tomorrow|today|on)\b.*)?$", re.I)


_OH = re.compile(rf"^\W*(?:{_OOPS}\b[\s,.!-]*)*(?:{_MEANT}\b[\s,.!-]*)?(?=\w)", re.I)


def after_all(before: str, now: str, plan: Callable[[str], list]) -> str:
    """The last request with what you say right after it worked in: "open Chrome", then "no, I meant Spotify". "" if it isn't that."""
    lead = _OH.match(now)
    if lead is None or not re.search(r"\w", lead[0]) or len(now.split()) > 9:
        return ""
    both = f"{before.strip(' .!?,')}, {now.strip()}"
    new = meant(both, plan)
    return "" if new == both else new


def steady(text: str) -> str:
    """Without the "um"s, and without the words you started twice."""
    own = _OWN.search(text)
    cut = own.start() if own else len(text)
    t = _UM.sub("", text[:cut])
    for rx, right in _AGAIN:
        t = rx.sub(right, t)
    return t + text[cut:]


def _last(rx: re.Pattern, text: str) -> Optional[re.Match]:
    found = list(rx.finditer(text))
    return found[-1] if found else None


def _at_start(rx: re.Pattern, text: str) -> Optional[re.Match]:
    return rx.match(re.sub(r"^(?:at|for|by|in|to|till|until) ", "", text, flags=re.I))


def _new_time(left: str, right: str, bare: bool) -> Optional[str]:
    """The sentence with the time you gave last. `bare`: no pause was heard, so the first time must come right before it."""
    swaps, rest = [], right
    while rest:
        for rx in (_LENGTH, _DAY, _CLOCK):
            if m := _at_start(rx, rest):
                swaps.append((rx, m[0]))
                rest = m.string[m.end():].lstrip(" ,.")
                break
        else:
            break
    if not swaps or rest and not re.match(r"(?:to|for|about|and|please)\b", rest, re.I):
        return None
    out = left
    for rx, new in swaps:
        old = _last(rx, out)
        if old is None and rx is _LENGTH:
            old = _last(re.compile(r"\b\d+$"), out)  # "a timer for 10, no 15 minutes"
        if old is None or bare and old.end() < len(out.rstrip(" ,.")):
            return None
        if rx is _CLOCK and (half := _HALF.search(old[0].rstrip())) and not _HALF.search(new) and new[0].isdigit():
            new += half[0]  # "7 am, no, 8"
        if rx is _DAY and old[0].lower().startswith("on ") and re.match(r"(?:mon|tues|wednes|thurs|fri|satur|sun)", new, re.I):
            new = "on " + new
        out = out[:old.start()] + new + out[old.end():]
    return f"{out} {rest}".strip()


def _new_name(left: str, right: str, meant: bool) -> Optional[str]:
    m, new = _NAMED.match(left), _REST.match(right)
    if m and new:
        return f"{m['verb']} {new['name'].strip(' ,.')}{re.sub(r'^[ ,]+', ' ', new['rest'] or '')}"
    words = new["name"].strip(" ,.").split() if new else []
    if meant and 1 <= len(words) <= 2 and len(left.split()) > len(words) + 2:  # "remind me to call dad, I mean mom, at 5"
        return " ".join(left.split()[:-len(words)] + words) + re.sub(r"^[ ,]+", " ", new["rest"] or "")
    return None


def meant(text: str, plan: Callable[[str], list]) -> str:
    """The sentence with your corrections worked in, or as it was."""
    t = text.strip()
    for _ in range(3):
        marks = list(_MARK.finditer(t))
        if not marks:
            break
        m = marks[-1]
        left, right = t[:m.start()].rstrip(" ,.;!?-"), t[m.end():].strip(" .!?")
        if len(left.split()) < 2 or _OWN.search(left):
            break
        bare, sure = not re.search(r"[,.;!?-]", m["stop"]), re.search(_MEANT, m["said"], re.I) is not None
        new = _new_time(left, right, bare and not sure)
        if new is None and (w := re.fullmatch(_WAY, right)) and (old := _last(_WAY, left)):
            new = left[:old.start()] + w[0] + left[old.end():]
        if new is None and _LEVEL.fullmatch(right) and (old := _last(_LEVEL, left)):
            new = left[:old.start()] + right
        starts = re.match(rf"{_VERB}\b|(?:unlock|close|write|find|google|snooze|do not disturb)\b", right, re.I)
        if new is None and starts and plan(right):  # "open Chrome, no, open Spotify"
            new = right
        if new is None and (sure or not bare):
            new = _new_name(left, right, sure)
        if new is None:
            break
        t = new
    return t if t != text.strip() and plan(t) else text

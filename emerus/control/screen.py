"""The app in front, as a list of named buttons and boxes, and how to find one by what you said."""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field
from typing import Any, Iterable, Optional

BUTTON, LINK, BOX, CHECK, RADIO, TAB, ITEM, MENU, COMBO = "button", "link", "box", "checkbox", "option", "tab", "item", "menu", "list"

# What you call it -> the kinds it may be.
SAID_KINDS = {
    "button": {BUTTON, LINK, MENU}, "icon": {BUTTON, LINK, ITEM}, "link": {LINK}, "tab": {TAB, LINK, BUTTON}, "option": {RADIO, ITEM, MENU, CHECK, BUTTON},
    "checkbox": {CHECK}, "menuitem": {MENU}, "menu": {MENU, BUTTON, COMBO}, "item": {ITEM, LINK}, "result": {ITEM, LINK}, "email": {ITEM, LINK},
    "message": {ITEM, LINK}, "chat": {ITEM, LINK}, "channel": {ITEM, LINK}, "row": {ITEM}, "picture": {LINK, BUTTON}, "image": {LINK, BUTTON},
    "video": {LINK, ITEM},
}


@dataclass(frozen=True)
class Window:
    hwnd: int
    exe: str
    app: str  # what to call it
    title: str = ""
    cls: str = ""


@dataclass
class Element:
    name: str
    kind: str
    rect: tuple[int, int, int, int] = (0, 0, 0, 0)  # left, top, right, bottom, in screen pixels
    value: str = ""
    password: bool = False
    read_only: bool = False
    ident: str = ""  # the program's own name for it
    hint: str = ""  # its help text
    enabled: bool = True
    ref: Any = field(default=None, repr=False, compare=False)

    @property
    def same(self) -> tuple:
        return self.name, self.kind, self.ident

    def label(self) -> str:
        return short(self.name) or "a button without a name"


def short(name: str, n: int = 60) -> str:
    s = re.sub(r"\s+", " ", name).strip()
    return s if len(s) <= n else s[:n].rsplit(" ", 1)[0] + "…"


def key(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w ]+", " ", s.lower().replace("&", " and ").replace("'", ""))).strip()


def _score(want: str, name: str) -> float:
    have = key(name)
    if not have:
        return 0.0
    if have == want:
        return 1.0
    if have.replace(" ", "") == want.replace(" ", ""):  # "log in" and "Login"
        return 0.98
    if re.match(rf"{re.escape(want)}\b", have):
        return 0.9 - min(0.1, 0.002 * len(have))
    if re.search(rf"\b{re.escape(want)}\b", have):
        return 0.8 - min(0.1, 0.002 * len(have))
    if len(want) >= 4:
        r = difflib.SequenceMatcher(None, want, have).ratio()
        if r >= 0.8:
            return 0.7 * r
    return 0.0


def find(elements: Iterable[Element], want: str, kind: str = "") -> list[Element]:
    """The elements that fit best, in reading order. More than one means it isn't clear which."""
    kinds = SAID_KINDS.get(kind)
    usable = [e for e in elements if e.enabled and (kinds is None or e.kind in kinds)]
    if not want:
        return reading_order(usable) if kinds else []
    scored = [(max(_score(key(want), e.name), 0.95 * _score(key(want), e.hint)), e) for e in usable]
    best = max((s for s, _ in scored), default=0)
    if best == 0:
        return []
    top = [e for s, e in scored if s >= best - (0.0 if best >= 0.98 else 0.03)]
    return reading_order(_one_each(top))


def _one_each(found: list[Element]) -> list[Element]:
    """A link around a button with the same name is one thing, not two."""
    out: list[Element] = []
    for e in sorted(found, key=lambda e: (e.rect[2] - e.rect[0]) * (e.rect[3] - e.rect[1])):
        x, y = (e.rect[0] + e.rect[2]) / 2, (e.rect[1] + e.rect[3]) / 2
        inside = lambda a, b: a.rect[0] <= b[0] <= a.rect[2] and a.rect[1] <= b[1] <= a.rect[3]  # noqa: E731
        if not any(key(o.name) == key(e.name) and (inside(o, (x, y)) or
                   inside(e, ((o.rect[0] + o.rect[2]) / 2, (o.rect[1] + o.rect[3]) / 2))) for o in out if any(o.rect)):
            out.append(e)
    return out


def reading_order(elements: Iterable[Element]) -> list[Element]:
    return sorted(elements, key=lambda e: (e.rect[1] // 12, e.rect[0]))


def find_box(elements: Iterable[Element], want: str) -> list[Element]:
    boxes = [e for e in elements if e.kind in (BOX, COMBO) and e.enabled and not e.read_only]
    return find(boxes, want) or (find(boxes, re.sub(r"\s*\b(?:bar|box|field)$", "", want)) if re.search(r"\b(?:bar|box|field)$", want) else [])

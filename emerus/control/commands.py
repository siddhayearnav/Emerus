"""What you can say to use the app in front: "click Reply", "type hello", "scroll down"."""

from __future__ import annotations

import re
from typing import Callable, Optional

from emerus.assistant.actions import Intent

_KIND = r"(?:button|link|tab|icon|option|check ?box|menu item|menu|item|result|email|message|chat|channel|row|picture|image|video)"
_FIELD = r"(?:text ?box|search ?box|box|field|search ?bar|address ?bar|bar|input|area)"
_SAVED = r"(?!(?:and|the)\b)[\w'’-]+(?: (?!(?:and|then|in|into|here|there|for|as)\b)[\w'’-]+){0,3}"  # what you call it
_THE = r"(?:(?:the|my|this|that|a|an)\s+)?"
ORDINALS = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6, "seventh": 7, "eighth": 8, "ninth": 9, "tenth": 10, "last": -1}
_ONES = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve", "thirteen", "fourteen",
         "fifteen", "sixteen", "seventeen", "eighteen", "nineteen"]
_TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90}

# Said words -> key. Only these keys can be pressed.
KEYS = {
    "enter": "enter", "return": "enter", "escape": "escape", "esc": "escape", "tab": "tab", "space": "space", "spacebar": "space",
    "space bar": "space", "backspace": "backspace", "delete": "delete", "up arrow": "up", "down arrow": "down", "left arrow": "left",
    "right arrow": "right", "arrow up": "up", "arrow down": "down", "page up": "page up", "page down": "page down",
}
_SHORTCUTS = [
    (r"select (?:all|everything)(?: of it)?(?: the text)?", "select all"),
    (r"copy (?:that|this|it|the (?:selected |highlighted )?text|the selection)|copy", "copy"),
    (r"paste(?: (?:that|this|it|here|it here|that here|it in|that in))?", "paste"),
    (r"cut (?:that|this|the) (?:text|selection)", "cut"),
    (r"undo (?:the|that|my) (?:typing|text|change|edit|last change)", "undo"),
    (r"redo(?: (?:that|it|the typing|the change))?", "redo"),
    (r"save (?:this|the|my) (?:file|document|doc|page|work)", "save"),
    (r"(?:open |make |start )?(?:a |another )?new tab|open a tab", "new tab"),
    (r"close (?:this |the |that )?(?:current )?tab", "close tab"),
    (r"(?:reopen|bring back) (?:the |that |my )?(?:last |closed )*tab", "reopen tab"),
    (r"(?:go to (?:the )?|switch to (?:the )?)?next tab", "next tab"),
    (r"(?:go to (?:the )?|switch to (?:the )?)?(?:previous|last) tab", "previous tab"),
    (r"(?:refresh|reload)(?: (?:the|this) (?:page|tab|site|website))?", "refresh"),
    (r"go back(?: a page| one page| to the (?:last|previous) page)?|previous page", "back"),
    (r"go forward(?: a page| one page)?", "forward"),
    (r"zoom in(?: more| a bit| a little)?", "zoom in"),
    (r"zoom out(?: more| a bit| a little)?", "zoom out"),
]
_SHORTCUTS = [(re.compile(p, re.I), key) for p, key in _SHORTCUTS]

# "press play" is about music, "click the screen" is a misheard screenshot, "hit the gym" isn't about the screen, and "click that" is how "clip that" gets misheard.
_NOT_A_TARGET = re.compile(r"(?:the\s+)?(?:play|pause|next|previous|skip|stop|resume|snooze|shuffle|repeat|(?:next|previous|last) (?:song|track))(?: button)?|(?:the\s+)?screen|that|this|it|me\b.*|here|there|on|"
                           r"(?:the\s+)?(?:gym|road|sack|hay|brakes?|gas|ball|link|button|nail.*)", re.I)
_NOT_TYPED = re.compile(r"(?:(?:a |some |my )?notes?|for me|faster|slower|quicker|louder|to\b.*|what(?:ever)? i\b.*|this|that|it|something|stuff|of\b.*|(?:this|that|it|something) down|"
                        r"(?:this|that|it|something) (?:out|up)(?: for me)?|down (?:this|that|what|my|something)\b.*|in|on)", re.I)


def number(words: str) -> Optional[int]:
    """12 for "12" and "twelve", 25 for "twenty five"."""
    w = words.lower().replace("-", " ").split()
    if len(w) == 1 and w[0].isdigit() and len(w[0]) <= 3:
        return int(w[0])
    if len(w) == 1 and w[0] in _ONES:
        return _ONES.index(w[0])
    if w and w[0] in _TENS and (len(w) == 1 or len(w) == 2 and w[1] in _ONES[1:10]):
        return _TENS[w[0]] + (_ONES.index(w[1]) if len(w) == 2 else 0)
    return None


def _target(said: str) -> dict:
    """{"target", "kind", "nth"} from "the second reply button"."""
    out: dict = {}
    t = re.sub(r"^(?:on\s+)?(?:the\s+|my\s+|a\s+|an\s+)?", "", said.strip(" .!?,\"'“”"), flags=re.I)
    m = re.match(rf"({'|'.join(ORDINALS)})\s+(?:one\s+)?(?=\S)", t, re.I)
    if m and len(t) > m.end():
        out["nth"], t = ORDINALS[m[1].lower()], t[m.end():]
    m = re.fullmatch(rf"(?:(.*\S)\s+)?({_KIND}|{_FIELD})", t, re.I)
    if m:
        out["kind"] = m[2].lower().replace(" ", "")
        t = m[1] or ""
    m = re.match(r"(?:button|link|tab|option|check ?box|item|menu)\s+(?:called|named|that says|saying)\s+(.+)", t, re.I)
    t = m[1] if m else t
    if not t and "nth" not in out and m is None and "kind" in out:
        t = out.pop("kind")  # "click message": that's its name
    if t:
        out["target"] = t
    return out


def match(text: str, is_app: Callable[[str], bool] = lambda _n: False) -> Optional[Intent]:
    t = re.sub(r"\s+", " ", text).strip(" .!?,")
    if not t:
        return None
    # ---- looking
    if re.fullmatch(r"what(?:'s| is)(?: there)? on (?:my|the|this) (?:screen|page|window)(?: right now)?|(?:describe|look at) (?:my|the|this) (?:screen|page|window)|"
                    r"what (?:app|window|page) (?:is this|am i (?:in|on))", t, re.I):
        return Intent("screen_read", {"what": "summary"})
    if re.fullmatch(r"read(?: me| out)? (?:(?:the |my |what'?s |what is )?(?:selected|highlighted)(?: text| part)?|the selection|what i(?:'ve| have)? (?:selected|highlighted))(?: out loud| aloud| to me)?", t, re.I):
        return Intent("screen_read", {"what": "selection"})
    if re.fullmatch(r"read(?: me| out)? (?:the|my|this)? ?(?:whole )?(?:screen|page|window|article|email|message)(?: out loud| aloud| to me| for me)?", t, re.I):
        return Intent("screen_read", {"what": "page"})
    if re.fullmatch(r"(?:show|turn on|put up)(?: me)? (?:the )?(?:click )?(?:numbers|labels)(?: on (?:the|my) screen)?|number everything|what can i click(?: on)?", t, re.I):
        return Intent("screen_marks")
    if re.fullmatch(r"(?:hide|remove|turn off|clear|get rid of) (?:the )?(?:click )?(?:numbers|labels)", t, re.I):
        return Intent("screen_marks", {"off": True})
    # ---- forms
    if re.fullmatch(r"(?:help me )?(?:fill|complete)(?: in| out| up)? (?:this|the|that|my)(?: whole)? (?:form|application|survey|details|info|information|page)(?: in| out)?(?: for me| with my (?:saved )?(?:details|info|information))?", t, re.I):
        return Intent("screen_fill")
    # "put my GitHub here", "enter my email", "put my school in the college box": something you saved
    m = re.fullmatch(rf"(?:put|type|fill|enter|use|insert|write|paste)(?: in)? my (?P<x>{_SAVED})(?: in| down)? (?:here|there|in (?:here|there|(?:this|that|the) (?:one|{_FIELD})))|"
                     rf"(?:put|fill|enter|use|insert)(?: in)? my (?P<y>{_SAVED}) (?:in|into|in to|for|as) (?:the|this|that) (?P<f>(?:\S+\s+){{1,4}}?{_FIELD})|"
                     rf"(?:fill in|enter|type in|insert) my (?P<z>{_SAVED})", t, re.I)
    if m:
        field = re.sub(r"\s*\b(?:text ?box|box|field|input|area)$", "", m["f"] or "", flags=re.I)
        return Intent("screen_type", {"mine": m["x"] or m["y"] or m["z"], **({"field": field} if field else {})})
    # ---- moving around
    m = re.fullmatch(r"(?:keep )?scroll(?:ing)?(?: (?P<d>up|down|left|right))?(?: (?:by )?(?P<n>a (?:little|tiny)(?: bit)?|a bit|a lot|way|a page|more|again|some more))?(?: (?P<e>up|down))?", t, re.I)
    if m:
        n = (m["n"] or "").lower()
        return Intent("screen_scroll", {"direction": (m["d"] or m["e"] or "down").lower(),
                                        "amount": "little" if re.search("bit|little", n) else "lot" if n in ("a lot", "way") else "page"})
    m = re.fullmatch(r"(?:scroll|go|jump)(?: all the way)?(?: back)? (?:up |down )?to the (?:very )?(top|bottom|end|start|beginning)(?: of (?:the|this) (?:page|document))?|scroll all the way (up|down)", t, re.I)
    if m:
        w = (m[1] or m[2]).lower()
        return Intent("screen_scroll", {"direction": "up" if w in ("top", "start", "beginning", "up") else "down", "amount": "end"})
    m = re.fullmatch(r"switch(?: over| back)? to (?P<a>the |my )?(?P<x>.+?)(?P<w> (?:app|window))?", t, re.I)
    if m and (m["w"] or is_app(m["x"])) and len(m["x"].split()) <= 4:
        return Intent("screen_switch", {"name": m["x"]})
    # ---- keys
    m = re.fullmatch(rf"(?:press|hit|tap|push)\s+{_THE}(.+?)(?: key)?(?: (twice|\w+ times))?", t, re.I)
    if m and m[1].lower() in KEYS:
        times = 2 if (m[2] or "").lower() == "twice" else number((m[2] or "one").split()[0]) or 1
        return Intent("screen_key", {"key": KEYS[m[1].lower()], "times": times})
    for rx, key in _SHORTCUTS:
        if rx.fullmatch(t):
            return Intent("screen_key", {"key": key})
    # ---- typing
    m = re.fullmatch(rf"(?:type|write|enter|put|input|fill in)(?: in)?\s+(?P<x>.+?)\s+(?:in|into|in to|for|as)\s+(?:the|my|this|that)\s+(?P<f>(?:\S+\s+){{0,4}}?{_FIELD})", t, re.I)
    if m and not (m["f"].lower() in ("bar", "area", "box") and not re.match("type", t, re.I)):
        field = re.sub(r"\s*\b(?:text ?box|box|field|input|area)$", "", m["f"], flags=re.I)
        return Intent("screen_type", {"text": m["x"].strip("\"“”"), **({"field": field} if field else {})})
    m = re.fullmatch(r"type(?: in| out)?[\s,:]+(?P<x>.+)", t, re.I)
    if m and not _NOT_TYPED.fullmatch(m["x"]):
        return Intent("screen_type", {"text": m["x"].strip("\"“”")})
    # ---- clicking
    m = re.fullmatch(r"(?:(?P<how>double|right)[\s-]*)?click(?: on)?\s+(?P<x>.+)", t, re.I)
    if m is None:
        m = re.fullmatch(r"(?P<how>\b)(?:press|tap(?: on)?)\s+(?P<x>.+)", t, re.I)
    if m is None:
        m = re.fullmatch(r"(?P<how>\b)hit\s+(?P<x>(?!the\b)\w+(?: \w+)?)", t, re.I)
    if m is None:
        m = re.fullmatch(rf"(?P<how>\b)(?:hit|push|select|choose|pick|tick|check|untick|uncheck)\s+(?P<x>(?:the\s+)?.*\S\s+(?:button|check ?box|option|tab|link|box))", t, re.I)
    if m is None:
        m = re.fullmatch(rf"(?P<how>\b)(?:open|go to)\s+(?P<x>the\s+(?:.*\S\s+)?(?:menu|link|tab|result)|the (?:{'|'.join(ORDINALS)}) (?:email|message|chat|video|item))", t, re.I)
    if m and len(m["x"].split()) <= 10 and not re.search(r"[,;]\s", m["x"]) and not _NOT_A_TARGET.fullmatch(m["x"].strip()):
        x = re.sub(r"^number\s+", "", m["x"].strip(), flags=re.I)
        args = {"number": number(x)} if number(x) is not None else _target(x)
        if m["how"]:
            args["how"] = m["how"].lower()
        if args.get("target") or args.get("number") is not None or args.get("nth"):
            return Intent("screen_click", args)
    return None

"""The daily checklist by voice: what was asked, and which task was meant.

    "add a task to my checklist: go to the gym"   "mark gym as completed"
    "what's left on my checklist?"                "uncheck reading"

The tasks are in storage/db.py, with one row for each task and day, so every day starts
unchecked and the days before stay as they were. Replies are in engine.py.
"""

from __future__ import annotations

import difflib
import re
from typing import Optional

from emerus.assistant.actions import Intent
from emerus.assistant.artists import key, sound
from emerus.assistant.wordings import durations

MAX_TITLE = 200
_MY = r"(?:(?:my|the|our|this|today'?s)\s+)*"
_LIST = rf"{_MY}(?:(?:daily|everyday|today'?s|routine)\s+)*(?:check[ -]?lists?|(?:tasks?|habits?|to[ -]?do)(?:\s+lists?)?)"
_NAMED = re.compile(r"\b(?:my|the|our|today'?s|daily)\s+(?:(?:daily|everyday|routine)\s+)*check[ -]?list\b|\bdaily tasks\b", re.I)
_A_TASK = r"(?:(?:a|an|another|one|the|this)\s+)?(?:new\s+|more\s+)*(?:daily\s+)?(?:task|item|habit|thing|something)"
_ADD = r"(?:add|put|include|write|save)"
_DONE = r"(?:completed?|done|finished|checked(?:\s+off)?)"
_WHERE = rf"(?:\s+(?:on|in|off|from|for)\s+{_LIST})"
_CHECK_OFF = r"(?:check|cross|tick)"
_UNCHECK = r"(?:un-?\s?check|un-?\s?tick|un-?\s?mark)"
_RENAME = r"(?:re-?\s?name|ren[eé]e)"  # "Renee" is how "rename" is sometimes heard

_RULES = [(action, re.compile(p, re.I)) for action, p in (
    ("checklist_add", rf"{_ADD}\s+(?:{_A_TASK}\s+)?(?:to|on|in)\s+{_LIST}\b(?:[\s:,.;-]+(?:(?:called|named|saying)\s+)?(?P<title>.+))?"),
    ("checklist_add", rf"{_ADD}\s+(?P<title>(?:(?!\s(?:to|on|in)\s+{_LIST}\b).)+)\s(?:to|on|in)\s+{_LIST}"),
    ("checklist_add", r"(?:add|create|make)\s+(?:a\s+|another\s+)?(?:new\s+)?(?:daily\s+)?(?:task|habit)\b(?:[\s:,.;-]+(?:(?:called|named)\s+)?(?P<title>.+))?"),
    ("checklist_mark", rf"(?P<off>{_UNCHECK})\s+(?P<target>.+?)(?P<sure>{_WHERE})?"),
    ("checklist_mark", rf"(?:mark|set)\s+(?P<target>.+?)\s+(?:(?:as|is|to)\s+)?(?P<off>not\s+(?:yet\s+)?{_DONE}|undone|incomplete|uncompleted|unfinished|unchecked)(?P<sure>{_WHERE})?"),
    ("checklist_mark", rf"(?:mark|set)\s+(?:off\s+)?(?P<target>.+?)\s+(?:(?:as|is|to)\s+)?{_DONE}(?P<sure>{_WHERE})?(?:\s+(?:for\s+)?today)?"),
    ("checklist_mark", rf"(?:{_CHECK_OFF}\s+off|tick)\s+(?P<target>.+?)(?P<sure>{_WHERE})?"),
    ("checklist_mark", rf"{_CHECK_OFF}\s+(?P<target>.+?)\s+off(?P<sure>(?:\s+(?:of|on|from))?\s+{_LIST})?"),
    ("checklist_mark", rf"(?:complete|finish)\s+(?P<target>.+?)(?P<sure>{_WHERE})"),
    ("checklist_remove", rf"(?:remove|delete|take|drop|erase|cross)\s+(?P<target>.+?)\s+(?:from|for|off|off of|out of|on|in)(?P<sure>\s+{_LIST})"),
    ("checklist_remove", r"(?:remove|delete)(?P<sure>\s+)(?:the\s+|my\s+)?(?:daily\s+)?(?:task|habit)\s+(?:called\s+|named\s+)?(?P<target>.+)"),
    ("checklist_rename", rf"(?:{_RENAME}|change|edit|update)\s+(?P<target>.+?)\s+(?:to|into|as)\s+(?P<title>.+?)(?P<sure>{_WHERE})"),
    ("checklist_rename", rf"{_RENAME}\s+(?P<target>.+?)\s+(?:to|into|as)\s+(?P<title>.+)"),
)]
_NOT_ONE = re.compile(r"(?:it|that|this|them|these|those|everything|all)(?:\s+one)?", re.I)

# Questions. Anything that names the checklist, or "how many tasks have I completed today".
_ASKS = re.compile(r"(?:what|which|how|read|show|list|tell|give|check|open|see|view|do i|did i|have i|am i|is|are|anything)\b", re.I)
_TASKS = re.compile(r"(?:what|which|how many)\s+(?:of\s+)?(?:my\s+)?(?:daily\s+)?(?:tasks|habits)\b(?=.*\b(?:left|remaining|pending|done|completed?|finish(?:ed)?|checked|have|to do)\b)"
                    r"(?:\s+(?:do|did|have|has|are|were|is|i|i'?ve|still|left|remaining|pending|to|for|already|so|far|done|completed?|finish(?:ed)?|checked|off|today|now|not|get))*", re.I)
_LEFT = re.compile(r"\b(?:left|remain\w*|pending|still|not|unfinished|undone|unchecked|to do|next)\b", re.I)
_FINISHED = re.compile(r"\b(?:done|complet\w*|finish\w*|checked|ticked)\b", re.I)
_OTHER = re.compile(r"how (?:do|can|to|does|would)\b|.*\b(?:word|excel|template|make|create|build|write|add|remove|delete)\b", re.I)


def tidy_title(said: str) -> str:
    """"to stretch." -> "Stretch"."""
    t = re.sub(r"^(?:to|that)\s+(?=\w)", "", " ".join(said.split()).strip(" .,:;!?\"“”"), flags=re.I)
    return (t[:1].upper() + t[1:])[:MAX_TITLE]


def match(text: str) -> Optional[Intent]:
    """`sure` in the result: the checklist was named. "Mark gym as done" alone counts only if there is such a task."""
    t = " ".join(text.replace("’", "'").split()).strip(" .!?,")
    for action, rx in _RULES:
        m = rx.fullmatch(t)
        if m is None:
            continue
        got = m.groupdict()
        args: dict = {}
        if got.get("title"):
            args["title"] = tidy_title(got["title"])
        if "target" in got:
            args["target"] = re.sub(r"^(?:the\s+|my\s+)?(?:task\s+(?=\w))?|\s+task$", "", got["target"].strip(" ,:\"“”"), flags=re.I)
            if not args["target"] or _NOT_ONE.fullmatch(args["target"]):
                return None
        if got.get("off"):
            args["off"] = True
        if got.get("sure") or action == "checklist_add":
            args["sure"] = True
        return Intent(action, args)
    if _ASKS.match(t) and not _OTHER.match(t) and len(t.split()) <= 14 and (_NAMED.search(t) or _TASKS.fullmatch(t)):
        return Intent("checklist_read", {"what": "left" if _LEFT.search(t) else "done" if _FINISHED.search(t) else "all", "sure": True})
    return None


_SMALL = {"the", "a", "an", "my", "to", "for", "go", "do", "of", "and", "task", "daily", "today", "one"}


def _words(text: str) -> list[str]:
    return re.sub(r"[^\w\s']", " ", durations(text.replace("’", "'")).lower()).split() if text.isascii() else text.lower().split()


def _close(a: str, b: str) -> bool:
    """"meditating" for "meditation", "jim" for "gym"."""
    a, b = sound(key(a)), sound(key(b))
    return bool(a and b) and (a == b or min(len(a), len(b)) >= 4 and difflib.SequenceMatcher(None, a, b, autojunk=False).ratio() >= 0.8)


def _bones(word: str) -> str:
    """"gym" and "jam" are both "gm"."""
    return re.sub(r"[aiu]", "", sound(key(word)))


def misheard(text: str) -> Optional[str]:
    """"And check reading" is how "uncheck reading" is often heard. Returns the task's name."""
    m = re.fullmatch(r"(?:and|on|an|in|i'm)\s+check\s+(?!off\b)(?P<target>.+?)[\s.!?]*", text.strip(), re.I)
    return m and m["target"]


def find(said: str, tasks: list) -> list:
    """The tasks these words could mean: the one with exactly this name, else those with all of the words, else those that sound like it."""
    words = _words(said)
    exact = [t for t in tasks if _words(t.title) == words]
    words = [w for w in words if w not in _SMALL] or words
    if exact or not words:
        return exact
    named = [(t, _words(t.title)) for t in tasks]
    hits = [t for t, have in named if all(any(h.startswith(w) for h in have) for w in words)] \
        or [t for t, have in named if all(any(_close(w, h) for h in have) for w in words)]
    if not hits and re.search(r"\w{2}[ai]s$", said, re.I):  # "gym as completed" is sometimes heard as "Jamis completed"
        bones = _bones(words[-1][:-2])
        hits = [t for t, have in named if len(bones) > 1 and bones in map(_bones, have)]
    return hits


def progress(tasks: list) -> tuple[int, int, int]:
    """(done, all, percent)"""
    n = sum(t.done for t in tasks)
    return n, len(tasks), round(100 * n / len(tasks)) if tasks else 0

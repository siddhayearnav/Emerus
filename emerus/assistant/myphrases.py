"""Your own words for Emerus's modes and commands: say "lock" instead of "lock in".

You set them on the Commands page. A phrase only stands for a request Emerus
already understands, written out in COMMANDS below, so it can't add abilities.
The usual words keep working next to yours.
"""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass
from typing import Callable, Optional

from emerus.assistant import rules

MAX_WORDS = 6
MAX_CHARS = 40
MAX_EACH = 5  # phrases for one command


@dataclass(frozen=True)
class Command:
    key: str
    group: str
    title: str
    do: str  # the usual words
    # What may follow it: "" nothing, "time" also "for 2 hours" or "until 6", "rest" always needs more ("play ...").
    more: str = ""
    example: str = ""  # for "rest": something to show after the phrase


COMMANDS = [
    Command("lockin_on", "Modes", "Start lock-in", "lock in", "time"),
    Command("lockin_off", "Modes", "End lock-in", "unlock"),
    Command("dnd_on", "Modes", "Turn on do not disturb", "do not disturb", "time"),
    Command("dnd_off", "Modes", "Turn off do not disturb", "do not disturb off"),
    Command("pomodoro_start", "Modes", "Start a Pomodoro", "start a pomodoro", "time"),
    Command("pomodoro_stop", "Modes", "Stop the Pomodoro", "stop the pomodoro"),
    Command("dictation", "Modes", "Start dictation", "start dictation"),
    Command("pause_listening", "Modes", "Pause the microphone", "stop listening"),
    Command("play", "Music", "Play something", "play", "rest", "Starboy"),
    Command("music_pause", "Music", "Pause", "pause the music"),
    Command("music_resume", "Music", "Resume", "resume the music"),
    Command("music_stop", "Music", "Stop", "stop the music"),
    Command("music_next", "Music", "Next song", "next song"),
    Command("volume_up", "Music", "Volume up", "volume up"),
    Command("volume_down", "Music", "Volume down", "volume down"),
    Command("island_hide", "Music", "Hide the music island", "hide the music island"),
    Command("island_show", "Music", "Show the music island", "show the music island"),
    Command("remind", "Everyday", "Set a reminder", "remind me to", "rest", "call Maya at 5 pm"),
    Command("alarm", "Everyday", "Set an alarm", "set an alarm for", "rest", "7 am"),
    Command("timer", "Everyday", "Set a timer", "set a timer for", "rest", "10 minutes"),
    Command("reminders", "Everyday", "Read my reminders", "what reminders do I have"),
    Command("deadlines", "Everyday", "Read my deadlines", "what deadlines do I have"),
    Command("checklist", "Everyday", "Read my checklist", "what's left on my checklist"),
    Command("checklist_add", "Everyday", "Add a daily task", "add to my checklist", "rest", "go to the gym"),
    Command("calendar", "Everyday", "Read my calendar", "what's on my calendar"),
    Command("brief", "Everyday", "Daily brief", "daily brief"),
    Command("time", "Everyday", "Tell the time", "what time is it"),
    Command("open", "Computer", "Open an app", "open", "rest", "Spotify"),
    Command("close", "Computer", "Close an app", "close", "rest", "Chrome"),
    Command("find", "Computer", "Find a file", "find", "rest", "my resume"),
    Command("tidy_downloads", "Computer", "Sort my downloads", "clean up my downloads"),
    Command("tidy_desktop", "Computer", "Sort my desktop", "clean up my desktop"),
    Command("files_back", "Computer", "Put sorted files back", "put the files back"),
    Command("screenshot", "Computer", "Take a screenshot", "take a screenshot"),
    Command("record_start", "Computer", "Record my screen", "record my screen"),
    Command("record_stop", "Computer", "Stop recording", "stop recording"),
]
BY_KEY = {c.key: c for c in COMMANDS}
GROUPS = list(dict.fromkeys(c.group for c in COMMANDS))
_TIME = re.compile(r"\s*,?\s*(?:for|until|till|til)\s+\S", re.I)


def clean(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w' ]+|_", " ", text.lower().replace("’", "'"))).strip()


def split(typed: str) -> list[str]:
    """"Lock, focus up" -> ["lock", "focus up"]."""
    return list(dict.fromkeys(p for p in (clean(x) for x in re.split(r"[,;\n]", typed)) if p))


def load(value: object) -> dict[str, list[str]]:
    """The saved setting, without anything that doesn't belong in it."""
    if not isinstance(value, dict):
        return {}
    out = {}
    for key, says in value.items():
        if key in BY_KEY and isinstance(says, list):
            good = [clean(s) for s in says if isinstance(s, str) and clean(s)]
            if good:
                out[key] = good[:MAX_EACH]
    return out


def _ending(word: str) -> str:
    """Roughly how a word sounds after its first consonants: "lock", "walk" and "block" are all "ak"."""
    w = re.sub(r"al(?=k)|aw|au|o(?!o)", "a", word)
    w = re.sub(r"ck|c(?![eiy])", "k", w)
    w = re.sub(r"^(?:qu|[^aeiouy])+", "", w)
    return w if len(w) > 1 else word


def _action(text: str) -> Optional[str]:
    hit = rules.match(text)
    if hit is None:
        return None
    return hit.action + ":" + str(hit.args.get("direction", ""))


def _usual(phrase: str, c: Command) -> bool:
    """Do these words already mean another command?"""
    tail = f" {c.example}" if c.more == "rest" else ""
    now = _action(phrase + tail)
    return now is not None and now != _action(c.do + tail)


def problem(key: str, phrases: list[str], saved: object) -> str:
    """Why these phrases can't be used for this command, or ""."""
    c = BY_KEY[key]
    if len(phrases) > MAX_EACH:
        return f"Use up to {MAX_EACH} phrases for one command."
    taken = {p: k for k, says in load(saved).items() if k != key for p in says}
    for p in phrases:
        if len(p) > MAX_CHARS or len(p.split()) > MAX_WORDS:
            return f"“{p}” is too long. Use up to {MAX_WORDS} words."
        if len(re.sub(r"[\W\d_]", "", p)) < 2:
            return f"“{p}” is too short to recognize."
        if rules.WAKE_PREFIX.match(p + " "):
            return "Leave out the wake word. Type only what comes after “Hey Emerus”."
        if clean(rules.normalize(p)) != p:
            return f"“{p}” has polite words Emerus skips, like “please”. Leave them out."
        if rules.YES_WORDS.fullmatch(p) or rules.CANCEL_WORDS.fullmatch(p) and p != "stop":
            return f"Emerus needs “{p}” for answering its questions. Pick something else."
        if p in taken:
            return f"“{p}” is already used for “{BY_KEY[taken[p]].title}”."
        if c.more == "rest" and _usual(p, c):
            return f"“{p} …” already starts another command. Pick something else."
    return ""


def warning(key: str, phrases: list[str]) -> str:
    """Said after saving, when a phrase used to mean something else."""
    c = BY_KEY[key]
    old = [p for p in phrases if c.more != "rest" and _usual(p, c)]
    return f"Saved. “{old[0]}” used to mean something else, and now does this instead." if old else ""


class MyPhrases:
    """Looks up your phrases. `get` reads the saved setting, so changes work right away."""

    def __init__(self, get: Callable[[], object] = dict):
        self._get = get

    def _all(self) -> list[tuple[str, Command]]:
        pairs = [(p, BY_KEY[k]) for k, says in load(self._get()).items() for p in says]
        return sorted(pairs, key=lambda x: -len(x[0]))  # "lock it down" before "lock"

    def expand(self, text: str) -> Optional[str]:
        """"lock for 2 hours" -> "lock in for 2 hours", or None if it isn't one of yours."""
        pairs = self._all()
        if not pairs:
            return None
        t = rules.normalize(text)
        whole = clean(t)
        for p, c in pairs:
            if c.more != "rest" and whole == p:
                return c.do
        for p, c in pairs:
            m = re.match(r"\W*" + r"[\W_]+".join(re.escape(w) for w in p.split()) + r"(?![\w'])", t.replace("’", "'"), re.I)
            tail = t[m.end():] if m else ""
            if c.more == "time" and _TIME.match(tail):
                return f"{c.do} {tail.strip(' ,')}"
            if c.more == "rest" and clean(tail) and not _usual(t, Command("", "", "", f"{c.do} {tail.strip(' ,.:')}")):
                return f"{c.do} {tail.strip(' ,.:')}"
        # Long phrases may be misheard by a letter or two. Short ones can't: "clock" isn't "lock".
        near = [(difflib.SequenceMatcher(None, whole, p).ratio(), c.do) for p, c in pairs if c.more != "rest" and len(p) >= 8]
        best = max(near, default=(0, ""))
        return best[1] if best[0] >= 0.88 else None

    def rhymes(self, text: str) -> Optional[str]:
        """"walk" or "block" -> "lock in", when "lock" is yours: the first sound of a short word is
        easily misheard. Only for a single word said to Emerus that means nothing else."""
        t = clean(rules.normalize(text))
        if not t or " " in t:
            return None
        hits = {c.do for p, c in self._all() if c.more != "rest" and " " not in p and _ending(p) == _ending(t)}
        return hits.pop() if len(hits) == 1 else None

    # ------------------------------------------------ without "Hey Emerus"
    def alone(self, text: str) -> bool:
        """Is this exactly one of your phrases, and nothing else?"""
        t = clean(text)
        return any(c.more != "rest" and (t == p or c.more == "time" and t.startswith(p) and bool(_TIME.match(t[len(p):])))
                   for p, c in self._all())

    def may_become(self, text: str) -> bool:
        """Could these be the first words of one of your phrases?"""
        t = clean(text)
        return any(c.more != "rest" and (p.startswith(t) or t.startswith(p)) for p, c in self._all())

    # ------------------------------------------------ for the speech model
    def names(self) -> list[str]:
        """Words to expect in a request. Never give these to the wake phrase check: whisper writes
        what it was told to expect when it hears only noise, and Emerus would wake up by itself."""
        return [p for p, _c in self._all()]

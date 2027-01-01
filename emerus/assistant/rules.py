"""Fast, deterministic intent matching for common requests.

This runs before the language model. It handles the everyday phrases
("remind me...", "play...", "pause the music", "what reminders do I have today")
instantly, and works even when Ollama is not installed.
"""

from __future__ import annotations

import re
from typing import Optional

from emerus.assistant import checklist, tidy
from emerus.assistant.actions import Intent
from emerus.assistant.recurrence import REPEAT_RE
from emerus.assistant.timeparse import WHEN_RE, strip_when
from emerus.calendar import talk as calendar_talk

_NUM = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "eight": 8, "ten": 10,
        "twelve": 12, "fifteen": 15, "twenty": 20, "twenty five": 25, "thirty": 30, "forty": 40,
        "forty five": 45, "fifty": 50, "sixty": 60, "ninety": 90}
_NUM_RE = r"(?:\d+|half an?|" + "|".join(sorted(_NUM, key=len, reverse=True)) + ")"
_IT = r"(?:it|that|this|that one|this one|the last one|that reminder|this reminder|that deadline|this deadline)"


def _minutes(qty: str, unit: str) -> int | None:
    q = qty.lower().strip()
    if q.startswith("half"):
        n = 0.5
    elif q.isdigit():
        n = int(q)
    elif q in _NUM:
        n = _NUM[q]
    else:
        return None
    return int(n * 60) if unit.lower().startswith("h") else int(n)


def _shift(text: str) -> int | None:
    """'an hour later' -> 60, '30 minutes earlier' -> -30, 'back an hour' -> 60."""
    m = re.search(rf"\b(?:by\s+)?({_NUM_RE})\s+(hours?|hrs?|minutes?|mins?)\s+(later|earlier|back|forward|ahead)\b", text, re.I)
    if m:
        n = _minutes(m.group(1), m.group(2))
        if n is None:
            return None
        return -n if m.group(3).lower() in ("earlier", "forward", "ahead") else n
    m = re.search(rf"\b(back|forward|up|later|earlier)\s+(?:by\s+)?({_NUM_RE})\s+(hours?|hrs?|minutes?|mins?)\b", text, re.I)
    if m:
        n = _minutes(m.group(2), m.group(3))
        if n is None:
            return None
        return -n if m.group(1).lower() in ("forward", "up", "earlier") else n
    return None


def match_followup(t: str) -> Optional[Intent]:
    """Short follow-ups about the reminder or deadline you just made or just heard."""
    low = re.sub(r"^(?:actually|no|nah|ok|okay|wait|oh|hmm)[,\s]+", "", t.lower())
    m = re.match(rf"^(?:move|push|change|reschedule|shift|make|set|put|bump|switch)\s+{_IT}\b\s*(.*)$", low)
    if m:
        rest = m.group(1).strip()
        if re.search(r"\b(?:louder|quieter|softer|lower|higher|loud|quiet|volume|music|song)\b", rest):
            return None  # that's about the volume
        sh = _shift(rest)
        if sh is not None:
            return Intent("followup_move", {"shift_minutes": sh})
        rest = re.sub(r"^(?:back\s+|forward\s+|up\s+)?(?:to|for|till|until|at|by|on)\s+", "", rest)
        if rest:
            return Intent("followup_move", {"when_text": rest})
        return Intent("followup_move", {})
    sh = _shift(low)
    if sh is not None and re.fullmatch(rf"(?:(?:make it|actually|no,?|do it)\s+)?(?:by\s+)?{_NUM_RE}\s+(?:hours?|hrs?|minutes?|mins?)\s+(?:later|earlier)", low):
        return Intent("followup_move", {"shift_minutes": sh})
    if re.fullmatch(rf"(?:actually\s+)?(?:cancel|delete|remove|scrap|forget|undo|drop)\s+{_IT}|never ?mind (?:that|that one)|undo", low):
        return Intent("followup_cancel")
    m = re.fullmatch(rf"snooze(?:\s+{_IT})?(?:\s+(?:for\s+)?({_NUM_RE})\s+(minutes?|mins?|hours?|hrs?))?", low)
    if m:
        n = _minutes(m.group(1), m.group(2)) if m.group(1) else 10
        return Intent("snooze", {"minutes": n} if n else {})
    return None


def match_pomodoro(low: str) -> Optional[Intent]:
    if re.fullmatch(r"skip (?:the |this )?(?:break|round|phase)", low):
        return Intent("pomodoro_skip")
    if re.search(r"\b(focus|focused|focusing)\b", low) and re.search(
            r"\b(stats|statistics|report|summary|how much|how long|how focused|time this week|time today)\b", low) \
            and not re.search(r"\b(start|begin)\b", low):
        rng = "today" if "today" in low else ("last_week" if "last week" in low else "week")
        return Intent("focus_report", {"range": rng})
    if not re.search(r"\b(pomodoros?|pomo|focus timer|focus session|tomato timer)\b", low) \
            or re.match(r"(?:why|who|what (?:is|are|does)|what's a|how (?:do|does|is|are))\b", low):
        return None
    if re.search(r"\b(stop|cancel|end|quit|finish|kill|abort|(?<!kick )off|close|disable)\b", low):
        return Intent("pomodoro_stop")
    if re.search(r"\bskip\b", low):
        return Intent("pomodoro_skip")
    if re.search(r"\b(how long|how much time|time left|left|status|where am i|which round)\b", low):
        return Intent("pomodoro_status")
    if re.search(r"\bhow many\b", low):
        return Intent("focus_report", {"range": "today" if "today" in low else "week"})
    args = {}
    m = re.search(rf"\b({_NUM_RE})[\s-]+(minutes?|mins?|hours?|hrs?)\b", low)
    if m:
        n = _minutes(m.group(1), m.group(2))
        if n:
            args["minutes"] = n
    m = re.search(rf"\b({_NUM_RE})\s+(?:rounds?|sessions?|pomodoros?|times)\b", low)
    if m and m.group(1) not in ("a", "an") and not m.group(1).startswith("half"):
        n = _minutes(m.group(1), "m")
        if n:
            args["rounds"] = n
    return Intent("pomodoro_start", args)

WAKE_PREFIX = re.compile(r"^\s*(?:hey\s+|hi\s+|yo\s+|ok\s+|okay\s+)?(?:emerus|jarvis)[,.!\s]*", re.I)
POLITE = re.compile(r"^\s*(?:please\s+|can you\s+|could you\s+|would you\s+|will you\s+)+", re.I)
TRAILING_POLITE = re.compile(r"[\s,]*(?:please|thanks|thank you)[.!?\s]*$", re.I)


def normalize(text: str) -> str:
    t = text.strip()
    t = WAKE_PREFIX.sub("", t)
    t = POLITE.sub("", t)
    t = TRAILING_POLITE.sub("", t)
    return t.strip(" .!?")


# Things people say around a command that don't change what they want.
_LEAD_FILLER = re.compile(
    r"^(?:(?:um+|uh+|er|and then|and|then|also|so|well|hey|hi|yo|ok|okay|alright|right|now|please|kindly|just|maybe|quickly|actually|bro|dude|man|"
    r"can you|could you|would you|will you|can we|could we|can i|could i|i want you to|i need you to|i'?d like you to|"
    r"i want to|i wanna|i'?d like to|i would like to|i feel like|i'?m trying to|let'?s|let us|lets|let me|go ahead and|"
    r"go and|would you mind|do me a favou?r and|"
    r"help me)\b[\s,]*)+", re.I)
_TAIL_FILLER = re.compile(r"[\s,]+(?:please|thanks|thank you|for me|real quick|bro|dude|if you can|would you|will you|okay|ok)$", re.I)


def loosen(text: str) -> str:
    """Drop polite and filler words: "um can you just open Spotify for me" -> "open Spotify"."""
    t = text.strip(" .!?")
    out = _LEAD_FILLER.sub("", t)
    while True:
        shorter = _TAIL_FILLER.sub("", out)
        if shorter == out:
            break
        out = shorter
    return out.strip(" .!?,") or t


_UNTIL = re.compile(r"\b(?:until|till|til)\s+(.*\d.*|noon|midnight|.*\b(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)\b.*)$", re.I)


_ASKS = re.compile(r"^(?:(?:so|wait|hey|and|but|um|uh)[\s,]+)*(?:am i|are (?:we|you)|is|was|were|why|when (?:does|do|will|is|am|did|was)|how (?:long|much time|much longer)(?= (?:is|do|does|will|left|until|till|before|have))|"
                   r"what(?:'?s| is| does| do| are| happens)|should i|did (?:you|i|we)|does|do i|have i)\b(?!.*\b(?:able|possible|ok|okay|alright|remind|mind)\b)", re.I)
_MODES = (("lockin", re.compile(r"\b(?:lock(?:ed|ing)?[ -]?in|focus mode|grind mode)\b", re.I)),
          ("dnd", re.compile(r"\b(?:do not disturb|don'?t disturb|dnd)\b", re.I)),
          ("pomodoro", re.compile(r"\bpomodoro\b", re.I)))


def asked_about(text: str) -> Optional[Intent]:
    """"Am I locked in?", "when does do not disturb end?": a question about a mode must never switch it on or off."""
    t = normalize(text)
    if _ASKS.match(t):
        for mode, name in _MODES:
            if name.search(t) and not (mode == "pomodoro" and re.match(r"what|why|should|do", t, re.I)):
                return Intent("pomodoro_status") if mode == "pomodoro" else Intent("mode_status", {"mode": mode})
    from emerus.assistant import routines  # it needs this module too
    if (new := routines.match_new(t)) is not None:
        return Intent("make_routine", {k: v for k, v in zip(("name", "said"), new) if v})
    return None


_MOVE = re.compile(r"^(?:(?:move|push|reschedule|postpone|delay|bump)\s+(?P<y>.+)|(?:move|push|change|reschedule|shift|bump|postpone|delay|switch|set|make|put|update|edit)\s+(?P<x>(?:the|my|that|this)\s+.+|(?:\d\S*\s+)?.+?\b(?:reminder|alarm|timer|deadline)s?\b.*))$", re.I)
_ITEM = r"(?:reminder|alarm|timer|deadline|one)"
_NOT_ITEMS = re.compile(r"\b(?:volume|sound|music|song|track|playlist|files?|folders?|pdfs?|photos?|pictures?|screenshots?|downloads|documents|desktop|island|widgets?|shark|window|brightness|"
                        r"name|voice|subject|email|mail|message|text|tab|app|screen|cursor|time|date|lock[ -]?in|pomodoro|language|colou?r|theme|mode)\b", re.I)


def match_move(text: str) -> Optional[Intent]:
    """"Move the vitamins one to 9 am", "push my gym reminder back an hour", "change the reminder to call Maya to 5 pm"."""
    t = loosen(normalize(text))
    m = _MOVE.match(t)
    if m is None or re.match(rf"^\w+\s+{_IT}\b", t, re.I) or re.match(rf"^\w+\s+(?:the|my)\s+{_ITEM}\s+(?:(?:to|by|until|till|for|at|back|up)\s+)?(?:\d|an?\b|noon|midnight|tomorrow)", t, re.I):
        return None  # the one you just made
    if re.match(r"^(?:a|an|another|new)\b", said := m["y"] or m["x"], re.I) or re.match(r"^(?:set|make|put)\b(?!\s+(?:the|my)\s.*\sto\s)", t, re.I):
        return None  # "set an alarm for 7"
    x = re.sub(r"^(?:the|my|that|this)\s+", "", said, flags=re.I)
    shift = re.search(rf"\s+(?P<s>(?:(?:back|forward|up|later|earlier)\s+(?:by\s+)?|by\s+)?{_NUM_RE}\s+(?:hours?|hrs?|minutes?|mins?|days?|weeks?)(?:\s+(?:later|earlier|back|forward|ahead))?)$", x, re.I)
    args: dict = {}
    if shift:  # days and weeks, as hours
        shift = {"s": re.sub(rf"({_NUM_RE})\s+(day|week)s?\b", lambda d: f"{(_minutes(d[1], 'hour') or 0) // 60 * (24 if d[2].lower() == 'day' else 168)} hours", shift["s"], flags=re.I), "at": shift.start()}
    sh = _shift(shift["s"]) if shift else None
    if shift and sh is None and shift["s"].lower().startswith("by "):  # "by an hour"
        sh = _shift(shift["s"] + " later")
    if sh:
        target, args["shift_minutes"] = x[:shift["at"]], sh
    else:
        cut = None
        for c in re.finditer(r"\s+(?:back\s+|up\s+|forward\s+)?(?:to|until|till|for|at|on|from .+? to)\s+|\s+(?=(?:tomorrow|tonight)\b)", x, re.I):
            rest = x[c.end():]
            if WHEN_RE.match(rest) and not re.search(r"\b(?:and|then)\b", rest) or re.fullmatch(r"\d{1,2}(?::\d\d)?(?:\s*(?:instead|[ap]\.?m\.?))*", rest, re.I):
                cut = c
                break
        if cut is None:
            return None
        target, args["when_text"] = x[:cut.start()], re.sub(r"\s+instead$", "", x[cut.end():])
        if re.fullmatch(r"\d{1,2}(?::\d\d)?", args["when_text"]):
            args["when_text"] = "at " + args["when_text"]
    kind = re.search(rf"\b{_ITEM}s?\b", target, re.I)
    if kind is None and (_NOT_ITEMS.search(target) or not re.match(r"^(?:move|push|reschedule|postpone|delay|bump)\b", t, re.I)):
        return None
    if kind:
        args["sure"] = True
        if (k := kind[0].lower().rstrip("s")) != "one":
            args["kind"] = "deadline" if k == "deadline" else "reminder"
        target = re.sub(rf"\b{_ITEM}s?\b(?:\s+(?:to|about|for|called|that says)\b)?", " ", target, count=1, flags=re.I)
    target = re.sub(r"\s+", " ", target).strip(" ,")
    if not target:
        return None
    return Intent("move_item", {"target": target, **args})


def match(text: str) -> Optional[Intent]:
    t = normalize(text)
    hit = _match(t)
    if hit is None:
        loose = loosen(t)
        if loose != t:
            hit = _match(loose)
    if hit is not None and hit.action in ("lockin_on", "dnd_on") and "minutes" not in hit.args:
        m = _UNTIL.search(t)  # "lock in until 6 pm"
        if m:
            hit.args["until"] = m.group(1)
    return hit


_ANY_MUSIC = {"", "music", "the music", "some music", "something", "anything", "a song", "songs", "some songs", "tunes",
              "some tunes", "a track", "something good", "my music", "whatever", "a random song"}
_PLAY = re.compile(r"^(?:play|put on|throw on|start playing|listen to|hear|blast|stick on|shuffle)\b\s*(.*)$", re.I)
_PUT_ON = re.compile(r"^(?:put|throw|stick)\s+(?!on\b)(.+?)\s+on(\s+spotify)?$", re.I)
_SERVICE = re.compile(r"[\s,]+(?:on|in|from|using|with|through|via)\s+(?:my\s+|the\s+)?spotify(?:\s+app)?$", re.I)


_KIND = re.compile(r"\b(?:love|sad|happy|party|workout|gym|study|sleep|chill|calm|slow|fast|old|new|latest|top|best|good|nice|hit|dance|"
                   r"rock|pop|rap|jazz|lofi|lo-fi|classical|romantic|christmas|kids|hindi|punjabi|bollywood|tamil|telugu|marathi|"
                   r"english|spanish|korean|k-?pop|road trip|driving|90s|80s|2000s|swan|the|funky|next|last|another|other|different|this|that|same|my|your|random|more|favou?rite)$", re.I)


def _songs_of(q: str) -> str:
    """"Some Arijit Singh songs", "the artist Drake", "Drake's music" -> just the artist's name.
    Kinds of music ("sad songs") keep the word, because that's what they're called."""
    q = re.sub(r"^(?:the\s+)?(?:artist|singer|band|rapper)\s+", "", q, flags=re.I)
    m = re.match(r"^(?:(?:some|a few|a|the|any)\s+)?(?:(?:of\s+)?)(.+?)(?:'s|s')?\s+(?:songs?|music|tracks?|tunes)$", q, re.I)
    if m and not _KIND.search(m.group(1)):
        return m.group(1)
    return q


_LIST_VERB = (r"(?:play|put on|throw on|toss on|stick on|slap on|start(?: playing)?|shuffle|open|queue(?: up)?|cue(?: up)?|bump|blast|run|spin|fire up|pull up|"
              r"listen to|hear|switch to|change to|go to|resume|turn on|drop|hit me with|give me|get)")
_LIKED = re.compile(r"(?:(?:all|some|the|my|of)\s+)*(?:(?:liked|favou?rited?|saved|hearted|loved)\s+(?:songs?|music|tracks?|ones|playlist)(?:\s+playlist)?|likes|(?<=my )favou?rites)", re.I)
_LIST_END = re.compile(r"\s+(?:on shuffle|shuffled|for me|now|please|real quick|bro|dude|if you can)$", re.I)


def match_playlist(t: str) -> Optional[Intent]:
    """"play my gym playlist", "put on the playlist called gym", "shuffle my liked songs": the playlist's name, "" if you didn't say it."""
    t = re.sub(r"^(?:(?:on|in|using)\s+)?spotify[\s,]+", "", t.strip(" .!?,"), flags=re.I)
    t = re.sub(r"^(?:put|throw|toss|stick|slap|turn|get)\s+(?P<x>(?!on\b).+\b(?:play ?list|liked songs|favou?rites))(?P<s>\s+on\s+spotify)?\s+on(?:\s+(?:shuffle|repeat|loop|spotify))?(?=\s|$)", r"play \g<x>", t, flags=re.I)
    t = re.sub(r"^(?P<v>\S+(?: on)?)\s+the (?P<x>.+?) (?:one|playlist) (?:from|in|out of) my play ?lists$", r"\g<v> my \g<x> playlist", t, flags=re.I)
    m = re.match(rf"^{_LIST_VERB}\s+(?:me\s+)?(?P<x>.+)$", t, re.I)
    if m is None:
        return None
    x = _SERVICE.sub("", " " + m["x"]).strip(" ,")
    while (shorter := _LIST_END.sub("", x)) != x:
        x = shorter
    x = re.sub(r"^(?:(?:some|a|any|the)\s+)?(?:songs?|something|music|tracks?|stuff|tunes)\s+(?:from|in|off|out of|on)\s+(?=.*\bplaylist\b|.*\bliked\b)", "", x, flags=re.I)
    if _LIKED.fullmatch(x):
        return Intent("music_play", {"query": "Liked Songs", "service": "spotify", "playlist": True})
    if not re.search(r"\bplay ?lists?\b", x, re.I) or re.match(r"(?:the )?(?:next|previous|last|another|new)\b", x, re.I):
        return None
    name = re.match(r"^(?:(?:the|a|my|this|that|our|spotify)\s+)*play ?list\s*(?:(?:called|named|titled|by the name(?: of)?)\s+)?(?P<n>.*)$", x, re.I) \
        or re.match(r"^(?:(?:the|a|an|my|this|that|our|some)\s+)*(?P<n>.+?)(?:\s+spotify)?\s+play ?lists?$", x, re.I)
    if name is None:
        return None
    n = name["n"].strip(" ,\"'")
    if n.lower() in {"spotify", "one", "of mine"}:
        n = ""
    return Intent("music_play", {"query": n, "service": "spotify", "playlist": True} if n else {"service": "spotify", "playlist": True})


def match_play(t: str) -> Optional[Intent]:
    """"play X", "put on some X", "put X on", "listen to X", with or without "on Spotify"."""
    if (hit := match_playlist(t)) is not None:
        return hit
    t = t.strip(" .!?,")
    service = False
    m = re.match(r"^(?:(?:on|in|using)\s+)?spotify[\s,]+(?=(?:play|put on|shuffle)\b)", t, re.I)
    if m:
        service, t = True, t[m.end():]
    m = re.match(r"^(?:search|look on|check)\s+spotify\s+for\s+(.+)$", t, re.I) or \
        re.match(r"^(?:search for|search|find|look up|look for)\s+(.+?)\s+(?:on|in)\s+spotify$", t, re.I)
    if m:
        return Intent("music_play", {"query": m.group(1).strip(), "service": "spotify"})
    m = _PUT_ON.match(t)
    if m:
        q = m.group(1)
        service = service or bool(m.group(2))
    else:
        m = _PLAY.match(t)
        if not m:
            return None
        q = m.group(1)
    q, n = _SERVICE.subn("", " " + q)
    service = service or bool(n)
    q = re.sub(r"\s+(?:for me|real quick|bro|dude|if you can)$", "", q.strip(" ,"), flags=re.I)
    q = re.sub(r"^me\s+", "", q, flags=re.I)
    q = re.sub(r"\s+(?:on|from)\s+(?:my\s+)?(?:computer|library|music|local music|pc)$", "", q, flags=re.I)
    if q.lower() not in _ANY_MUSIC:
        q = _songs_of(q)
        q = re.sub(r"^(?:some\s+|a\s+|the\s+|that\s+)?(?:(?:songs?|music|tracks?|something|anything|stuff)\s+(?:by|from|called|named)\s+)",
                   "", q, flags=re.I)
        q = re.sub(r"^(?:some\s+|(?:the|that)\s+(?:song|track)\s+)", "", q, flags=re.I)
    if q.lower() in {"spotify", "my spotify"}:  # "put Spotify on"
        return Intent("music_play", {"query": "music", "service": "spotify"})
    if q.lower() in {"another one", "another", "another song", "next song", "the next song", "the next one", "something else", "something different"}:
        return Intent("music_next")
    args = {"query": "music" if q.lower() in _ANY_MUSIC else q}
    if service:
        args["service"] = "spotify"
    return Intent("music_play", args)


_NOT_AN_APP = re.compile(
    r"\b(?:it|this|that|these|those|them|everything|all|every|window|windows|tabs?|computer|laptop|pc|system|music|songs?|tracks?|"
    r"mic|microphone|door|lights?|eyes|notifications?|alarms?|reminders?|deadlines?|dictation|routine|up|off|your|yourself)\b", re.I)


def _match(t: str) -> Optional[Intent]:
    low = t.lower()
    if not low:
        return None

    # ---- the daily checklist, when it's named ("mark gym as done" needs to know your tasks, see understand.py)
    c = checklist.match(t)
    if c is not None and c.args.get("sure"):
        return c
    # ---- sorting and moving files
    f = tidy.match(t)
    if f is not None:
        return f
    # ---- your online calendar (optional feature; the engine checks whether it's linked)
    c = calendar_talk.match(t)
    if c is not None:
        return c

    # ---- the song before, this one again, an exact volume
    if re.fullmatch(r"(?:go |skip |play |put on )?(?:back )?(?:to )?(?:the |my )?(?:previous|prev|last)(?: (?:song|track|one))(?: again)?|"
                    r"(?:go|skip) back (?:a|one) (?:song|track)|previous|go back to the (?:song|track) before", low):
        return Intent("music_previous")
    if re.fullmatch(r"(?:repeat|replay|restart|rewind)(?: (?:it|this|that|the (?:song|track|music)|this (?:song|track|one)|that (?:song|track|one)))?|"
                    r"(?:play|start) (?:this|that|the) (?:song|track|one) (?:again|over|from the (?:start|beginning))|play (?:it|this|that) from the (?:start|beginning)|"
                    r"start (?:it|this|that) over|one more time", low):
        return Intent("music_previous", {"again": True})
    m = re.fullmatch(r"(?:set |turn |put |change |make |bring |crank )?(?:the |my |it |that )?(?:computer'?s? )?(?:volume|sound|music|it)?\s*(?:up |down )?(?:level )?(?:to|at) (\d{1,3})(?: ?%| percent)?|"
                     r"(?:volume|sound) (\d{1,3})(?: ?%| percent)?", low)
    if m and re.search(r"volume|sound|music|%|percent|turn it (?:up|down)|crank", low) and int(m[1] or m[2]) <= 100:
        return Intent("volume_set", {"level": int(m[1] or m[2])})
    if re.fullmatch(r"(?:press|hit|click|push|tap) (?:the )?(?:next|skip)(?: button)?", low):
        return Intent("music_next")
    if re.fullmatch(r"mute|mute (?:the )?(?:sound|audio|volume)", low):
        return Intent("music_pause")
    if low == "unmute":
        return Intent("music_resume")

    # ---- a word back
    if re.fullmatch(r"(?:hello|hi|hey|yo|sup|good (?:morning|afternoon|evening))(?: there| emerus)?|what'?s up|are you (?:there|awake|listening|working)|can you hear me|"
                    r"you there|testing|test", low):
        return Intent("chat", {"reply": "I'm here. What can I do for you?"})
    if re.fullmatch(r"how are you(?: doing)?(?: today)?|how'?s it going|how do you do", low):
        return Intent("chat", {"reply": "I'm good. What can I do for you?"})
    if re.fullmatch(r"(?:what'?s|what is) your name|who are you|what are you", low):
        return Intent("chat", {"reply": "I'm Emerus, your voice assistant. Say help to hear what I can do."})

    # ---- reminders
    m = re.match(r"^(?:set (?:a |up a )?(?:repeating |recurring |daily )?reminder|remind me|create (?:a )?(?:repeating |recurring )?reminder|add (?:a )?(?:repeating |recurring )?reminder)\b[\s,:]*(.*)$", t, re.I)
    if m:
        rest = m.group(1)
        repeat = REPEAT_RE.search(rest)
        if repeat:
            rest = (rest[:repeat.start()] + " " + rest[repeat.end():]).strip()
        when_spans = [mm.group(0) for mm in WHEN_RE.finditer(rest)]
        subject = strip_when(rest)
        subject = re.sub(r"^(?:for me\s+)?(?:(?:to|that says|that|about|of|for|called|named|titled|saying|says)\s+)?(?:i\s+(?:have|need|got|want|am supposed)\s+to\s+|i'?ve got to\s+|i gotta\s+|i (?:must|should)\s+)?", "",
                         subject, flags=re.I)
        subject = re.sub(r"\s+for$", "", subject, flags=re.I)  # "named chai for 1 pm"
        args = {}
        if subject:
            args["text"] = subject
        if when_spans:
            args["when_text"] = " ".join(s.strip() for s in when_spans)
        if repeat:
            args["repeat_text"] = repeat.group(0)
            if re.search(r"\b(morning|afternoon|evening|night)\b", repeat.group(0), re.I):
                args["when_text"] = (args.get("when_text", "") + " " + repeat.group(0).split()[-1]).strip()
        return Intent("create_reminder", args)

    # ---- alarms are reminders that say "Alarm" ("set an alarm for 7 am", "wake me up at 6:30")
    m = re.match(r"^(?:set (?:an |a |my )?alarm|alarm|wake me(?: up)?|get me up)\b[\s,:]*(?:for\s+)?(.*)$", t, re.I)
    if m:
        rest = re.sub(r"^(?=\d{1,2}(?::\d{2})?(?:$|\s+(?!min|hour|hr|sec|day)))", "at ", m.group(1))  # "alarm for 7"
        repeat = REPEAT_RE.search(rest)
        if repeat:
            rest = (rest[:repeat.start()] + " " + rest[repeat.end():]).strip()
        spans = [mm.group(0) for mm in WHEN_RE.finditer(rest)]
        label = strip_when(rest)
        label = re.sub(r"^(?:called|named|labelled|labeled|to|for)\s+", "", label, flags=re.I)
        args = {"text": f"Alarm: {label}" if label else "Alarm"}
        if spans:
            args["when_text"] = " ".join(x.strip() for x in spans)
        if repeat:
            args["repeat_text"] = repeat.group(0)
        return Intent("create_reminder", args)

    # ---- timers are alarms a while from now ("set a timer for 10 minutes")
    m = re.match(r"^set a timer for (\d+(?:\.\d+)?) (second|minute|hour)s?$", low)
    if m and float(m.group(1)) > 0:
        return Intent("create_reminder", {"text": "Alarm: timer", "when_text": f"in {m.group(1)} {m.group(2)}s"})
    m = re.match(rf"^(?:set |start )?(?:a |an |the )?(?:timer (?:for|of)\s+)?({_NUM_RE})[\s-]+(minutes?|mins?|hours?|hrs?)(?:\s+timer)?$", low)
    if m and "timer" in low:
        n = _minutes(m.group(1), m.group(2))
        if n:
            return Intent("create_reminder", {"text": "Alarm: timer", "when_text": f"in {n} minutes"})

    # ---- "never mind", "thanks"
    if low == "never mind":
        return Intent("dismiss")

    # ---- a picture of the screen
    if low == "take a screenshot":
        return Intent("screenshot")

    # ---- the floating music player
    m = re.match(r"^(hide|tuck away|get rid of|remove|dismiss|close|show(?: me)?|unhide|bring back|open)\s+(?:the\s+|my\s+)?"
                 r"(?:(?:music|spotify)\s+)?(?:island|music player|music bar)(?:\s+(?:again|back))?$", low) or \
        re.match(r"^(bring|put)\s+(?:the\s+)?(?:(?:music|spotify)\s+)?(?:island|music player|music bar)\s+back$", low)
    if m:
        return Intent("island_show" if re.match(r"show|unhide|bring|open|put", m.group(1)) else "island_hide")

    # ---- anything that names Spotify is about music, not files
    if "spotify" in low:
        p = match_play(t)
        if p is not None:
            return p

    # ---- follow-ups about the reminder you just made ("move that to 5pm", "cancel it")
    f = match_followup(t)
    if f is not None:
        return f

    # ---- pomodoro and focus stats (optional feature)
    p = match_pomodoro(low)
    if p is not None:
        return p

    # ---- routines (optional feature; running one by name is handled by the engine)
    if re.search(r"\broutines?\b", low) and re.search(r"\b(what|which|list|show|tell me|do i have)\b", low):
        return Intent("list_routines")

    # ---- local file search (optional feature)
    m = re.match(r"^(?:find|search for|search|look for|locate|where(?:'s| is| are| did i (?:put|save))|"
                 r"search my (?:files|computer|notes|documents|pc) for|look up my)\s+(.+)$", t, re.I)
    if m and not re.match(r"^(?:music|songs?|a song)\b", m.group(1), re.I):
        return Intent("find_files", {"query": re.sub(r"\s+(?:for me|on my (?:pc|computer|laptop))$", "", m.group(1).strip(), flags=re.I)[:100]})

    if re.search(r"\b(reminders?|remind)\b", low) and re.search(
        r"\b(what|which|list|show|any|do i have|tell me|read)\b", low
    ):
        if re.search(r"\b(delete|cancel|remove|clear)\b", low):
            pass  # handled below
        else:
            rng = "today"
            if "tomorrow" in low:
                rng = "tomorrow"
            elif re.search(r"\b(week|upcoming|coming up)\b", low):
                rng = "week"
            elif re.search(r"\b(all|every)\b", low):
                rng = "all"
            return Intent("list_reminders", {"range": rng})

    m = re.match(r"^(?:delete|cancel|remove|clear)\s+(?:my\s+|the\s+)?(all\s+)?(?:my\s+)?reminders?\b\s*(?:to|about|for)?\s*(.*)$", t, re.I)
    if m:
        if m.group(1):
            return Intent("delete_reminder", {"target": "all"})
        target = m.group(2).strip()
        return Intent("delete_reminder", {"target": target} if target else {})

    # ---- deadlines (optional feature; the engine checks whether it's on)
    if re.search(r"\b(daily brief|morning brief|brief me|my brief|what'?s my day|how'?s my day|what'?s on today|plan for today|"
                 r"what(?:'s| is) (?:on )?my (?:schedule|agenda)(?: today)?|what do i have (?:going on )?today)\b", low):
        return Intent("daily_brief")
    if re.search(r"\bdeadlines?\b", low) and re.search(r"\b(what|which|list|show|any|upcoming|do i have|tell me)\b", low) \
            and not re.search(r"\b(delete|cancel|remove|clear|add|new)\b", low):
        rng = "tomorrow" if "tomorrow" in low else ("today" if "today" in low else ("all" if re.search(r"\b(all|every)\b", low) else "week"))
        return Intent("list_deadlines", {"range": rng})
    if re.fullmatch(r"what(?:'s| is| do i have) due(?: (today|tomorrow|this week|soon))?", low):
        m = re.fullmatch(r"what(?:'s| is| do i have) due(?: (today|tomorrow|this week|soon))?", low)
        rng = {"today": "today", "tomorrow": "tomorrow"}.get(m.group(1) or "", "week")
        return Intent("list_deadlines", {"range": rng})
    m = re.match(r"^(?:delete|cancel|remove|clear)\s+(?:my\s+|the\s+)?(all\s+)?(?:my\s+)?deadlines?\b\s*(?:for|to|about)?\s*(.*)$", t, re.I)
    if m:
        if m.group(1):
            return Intent("delete_deadline", {"target": "all"})
        target = m.group(2).strip()
        return Intent("delete_deadline", {"target": target} if target else {})
    m = re.match(r"^(?:add (?:a )?deadline|new deadline|deadline|track (?:a )?deadline)\b[\s,:]*(.*)$", t, re.I)
    if m:
        rest = m.group(1)
        rest = re.sub(r"\b(?:is\s+)?due\b", " ", rest, flags=re.I)
        spans = [mm.group(0) for mm in WHEN_RE.finditer(rest)]
        title = strip_when(rest).strip(" ,:")
        args = {}
        if title:
            args["title"] = title
        if spans:
            args["when_text"] = " ".join(s.strip() for s in spans)
        return Intent("add_deadline", args)
    m = re.match(r"^(?:my\s+)?(.+?)\s+(?:is\s+|are\s+)?due\s+(?:on\s+|by\s+)?(.+)$", t, re.I)
    if m and not re.match(r"^(?:what|when|which|is|are|anything)\b", m.group(1), re.I):
        spans = [mm.group(0) for mm in WHEN_RE.finditer(m.group(2))]
        if spans:
            return Intent("add_deadline", {"title": m.group(1).strip(), "when_text": " ".join(spans)})

    # ---- lock-in / focus mode (optional feature)
    if re.search(r"\b(lock(?:ed)?[\s-]?in|focus mode|grind mode|unlock|lock out)\b", low):
        if re.search(r"\b(unlock|lock out|off|disable|stop|end|exit|cancel|done|deactivate|over)\b|\b(?:don'?t|do not|(?:remove|get rid of)(?: the| my| this)?)\s+(?:lock|focus|grind)|^no\s+(?:lock|focus|grind)", low):
            return Intent("lockin_off")
        m = re.search(r"\bfor\s+(?:the\s+next\s+|about\s+)?(an?|\d+|one|two|three|four|five|six|thirty|forty five|ninety)\s*(hours?|hrs?|minutes?|mins?)\b", low)
        if m:
            nums = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
                    "thirty": 30, "forty five": 45, "ninety": 90}
            q = m.group(1)
            n = int(q) if q.isdigit() else nums[q]
            return Intent("lockin_on", {"minutes": n * 60 if m.group(2).startswith("h") else n})
        return Intent("lockin_on")

    # ---- do not disturb (optional feature)
    if re.search(r"\b(do not disturb|don'?t disturb|dnd)\b", low) and not re.match(r"(?:why|who|what|how|is|was)\b", low):
        if re.search(r"\b(off|disable|stop|end|cancel|deactivate)\b", low):
            return Intent("dnd_off")
        m = re.search(r"\bfor\s+(?:the\s+next\s+)?(an?|half an?|\d+|one|two|three|four|five|six|ten|fifteen|twenty|thirty|forty five|ninety)\s*(hours?|hrs?|minutes?|mins?)\b", low)
        if m:
            nums = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
                    "ten": 10, "fifteen": 15, "twenty": 20, "thirty": 30, "forty five": 45, "ninety": 90}
            q = m.group(1)
            if q.startswith("half"):
                n = 30 if m.group(2).startswith("h") else None
            else:
                n = int(q) if q.isdigit() else nums[q]
                if m.group(2).startswith("h"):
                    n *= 60
            return Intent("dnd_on", {"minutes": n} if n else {})
        if re.search(r"\b(on|enable|start|turn on|activate|go into|switch to)\b", low) or low in {"do not disturb", "dnd"}:
            return Intent("dnd_on")

    # ---- dictation pad (optional feature)
    if re.fullmatch(r"(?:stop|end|finish|close|turn off) (?:the )?(?:dictation|dictating|dictation pad)", low):
        return Intent("chat", {"reply": "Dictation isn't on."})  # while it's on, these words never get here
    if re.fullmatch(r"(?:start|begin|open)\s+(?:a\s+)?(?:dictation|dictating|brainstorm(?:ing)?(?: session)?|note ?taking|the (?:dictation|note) pad)"
                    r"|take (?:a |some )?notes?|let'?s brainstorm|i want to brainstorm|dictate|dictation", low):
        return Intent("start_dictation")

    # ---- close an app ("close Spotify", "quit Chrome and Discord")
    m = re.match(r"^(?:close|quit|exit|kill|shut|shut down|close down|close out(?: of)?|exit out of|get out of)\s+"
                 r"(?:down\s+)?(?:the\s+|my\s+)?([A-Za-z0-9][\w .&'+,-]{0,60}?)(?:\s+(?:app|application|program)s?)?$", t, re.I)
    if m and not _NOT_AN_APP.search(m.group(1)):
        names = [n for n in re.split(r"\s*,\s*(?:and\s+)?|\s+and\s+", m.group(1)) if n]
        if names and len(names) <= 4 and all(len(n.split()) <= 3 for n in names):
            return Intent("close_app", {"name": ", ".join(names)})

    # ---- app launcher (optional feature)
    # A short plain name only ("open spotify"); anything command-like falls through to "can't".
    m = re.match(r"^(?:open|launch|start)\s+(?:up\s+)?(?:the\s+|my\s+)?([A-Za-z0-9][\w .&'+]{0,39}?)(?:\s+(?:app|application|program))?$", t, re.I) or \
        re.match(r"^(?:fire up|pull up|bring up|switch to|go to)\s+(?:the\s+|my\s+)?(spotify)(?:\s+app)?$", t, re.I)
    if m and len(m.group(1).split()) <= 4 and not re.search(r"\b(?:and|then)\b", m.group(1), re.I) \
            and not re.search(r"\b(?:songs?|music|tracks?|playlist)\b", m.group(1), re.I) and not re.match(r"^(?:listening|the music|music|playing\\b.*)$", m.group(1), re.I):
        return Intent("open_app", {"name": m.group(1).strip()})

    # ---- Emerus control
    if re.fullmatch(r"(?:stop|pause) listening|go to sleep|mute (?:yourself|the mic(?:rophone)?)", low):
        return Intent("pause_listening")

    # ---- music
    if re.fullmatch(r"(?:pause|hold)(?: the)?(?: music| song| track| playback)?|pause it", low):
        return Intent("music_pause")
    if re.fullmatch(r"(?:resume|unpause|continue)(?: the)?(?: music| song| playback)?|keep playing|play it again", low):
        return Intent("music_resume")
    if re.fullmatch(r"stop(?: the)? (?:music|song|playback|playing)|stop", low):
        return Intent("music_stop")
    if re.fullmatch(r"(?:next|skip)(?: (?:song|track|this|this song|it))?|play (?:the )?next (?:song|track)", low):
        return Intent("music_next")
    if re.fullmatch(r"(?:turn (?:it |the volume |the music )?up|volume up|louder)", low):
        return Intent("music_volume", {"direction": "up"})
    if re.fullmatch(r"(?:turn (?:it |the volume |the music )?down|volume down|quieter|softer)", low):
        return Intent("music_volume", {"direction": "down"})
    p = match_play(t)
    if p is not None:
        return p

    # ---- misc
    if low == "what is the date":
        return Intent("get_time", {"what": "date"})
    if re.fullmatch(r"what(?:'s| is) the time|what time is it(?: now)?|time", low):
        return Intent("get_time")
    if re.fullmatch(r"help|what can you do|what do you do|what else can you do", low):
        return Intent("help")
    return None


CANCEL_WORDS = re.compile(r"^(?:no|nope|cancel|never ?mind|forget it|stop|nothing)\b", re.I)
YES_WORDS = re.compile(r"^(?:yes|yeah|yep|yup|sure|ok|okay|do it|confirm|go ahead|correct|right)\b", re.I)
_NOT_YES = re.compile(r"\b(?:no|nope|nah|not|never|wait|hold on|hang on|stop|cancel|nothing|leave (?:it|them)|do ?n[o']?t|\w+n't|dont|isnt)\b", re.I)
_SURELY = re.compile(r"\b(?:yes|yeah|yep|yup|do it|go ahead|confirm|delete|press|click|move|sort)\b", re.I)


def said_yes(text: str) -> bool:
    """A clear yes, for anything that is hard to undo. "Okay, wait, don't" and "right, so I told him ..." aren't."""
    t = text.replace("’", "'")
    return bool(YES_WORDS.match(t)) and not _NOT_YES.search(t) and (len(t.split()) <= 4 or bool(_SURELY.search(t)))

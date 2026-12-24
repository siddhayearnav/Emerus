"""The many ways people say the same thing, turned into the wording rules.py knows.

    "don't let me forget to call mom at 5"  ->  "remind me to call mom at 5"
    "get me out of lock in mode"            ->  "unlock"
    "put it on do not disturb for an hour"  ->  "do not disturb for 60 minutes"

This only rewords. What happens is still decided by rules.py and checked by
actions.validate(), so nothing here can add an ability.

Some wordings are ordinary statements ("I finished the essay"). Those count only
after "Hey Emerus": see said_to_emerus().
"""

from __future__ import annotations

import re
from typing import Callable, Iterable, Optional, Union

from emerus.assistant.timeparse import WHEN_RE

NUMBERS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
           "eleven": 11, "twelve": 12, "fifteen": 15, "twenty": 20, "twenty five": 25, "thirty": 30, "forty": 40, "forty five": 45,
           "fifty": 50, "sixty": 60, "ninety": 90, "a couple of": 2, "a couple": 2, "couple of": 2}
_N = r"(?:\d+(?:\.\d+)?|" + "|".join(sorted(NUMBERS, key=len, reverse=True)) + ")"
_UNIT = r"(?:hours?|hrs?|minutes?|mins?|seconds?|secs?)"
DUR = r"(?:\d+(?:\.\d+)?\s+(?:minutes?|hours?|seconds?|days?))"  # after durations() has run


def _number(word: str) -> float:
    word = re.sub(r"[\s-]+", " ", word.lower())
    return NUMBERS[word] if word in NUMBERS else float(word)


_HOUR = r"(?:1[0-2]|[1-9]|" + "|".join(k for k, v in NUMBERS.items() if 1 <= v <= 12 and k not in ("a", "an") and " " not in k) + ")"


def clock_times(text: str) -> str:
    """"half past 6" -> "6:30", "quarter to seven" -> "6:45", "at 5 30" -> "at 5:30"."""
    def past(m: re.Match) -> str:
        hour, by = int(_number(m["h"])), {"half": 30, "quarter": 15}.get(m["n"].lower()) or int(_number(m["n"]))
        if m["way"].lower() in ("to", "till", "before"):
            hour, by = (hour - 1 or 12), 60 - by
        return f"{hour}:{by:02d}"

    n = rf"(?P<n>half|quarter|{_N})(?:\s+minutes?)?"
    t = re.sub(rf"\b(?:a\s+)?(?P<n>half|quarter)\s+(?P<way>past|after)\s+(?P<h>{_HOUR})\b", past, text, flags=re.I)
    t = re.sub(rf"\b(?:a\s+)?(?P<n>quarter)\s+(?P<way>to|till|before)\s+(?P<h>{_HOUR})\b", past, t, flags=re.I)
    t = re.sub(rf"(?<=\bat )(?!a\b){n}\s+(?P<way>past|to)\s+(?P<h>{_HOUR})\b", past, t, flags=re.I)
    return re.sub(rf"\b(at|for|until|till|by|to|around)\s+({_HOUR})\s+([0-5]\d|fifteen|thirty|forty[ -]five)\b(?!\s*(?:{_UNIT}|days?|weeks?|rounds?|:))",
                  lambda m: f"{m[1]} {int(_number(m[2]))}:{int(_number(m[3])):02d}", t, flags=re.I)


def durations(text: str) -> str:
    """"an hour and a half" -> "90 minutes", "half an hour" -> "30 minutes", "two hours" -> "2 hours"."""
    def plain(minutes: float) -> str:
        n = int(minutes) if minutes == int(minutes) else round(minutes, 1)
        return f"{n} minute{'' if n == 1 else 's'}"

    t = re.sub(r"\b(twenty|forty)-five\b", r"\1 five", clock_times(text), flags=re.I)
    t = re.sub(rf"\b({_N})\s+(?:hours?|hrs?)\s+and\s+a\s+half\b|\b({_N})\s+and\s+a\s+half\s+(?:hours?|hrs?)\b",
               lambda m: plain(_number(m.group(1) or m.group(2)) * 60 + 30), t, flags=re.I)
    t = re.sub(rf"\b({_N})\s+(?:minutes?|mins?)\s+and\s+a\s+half\b|\b({_N})\s+and\s+a\s+half\s+(?:minutes?|mins?)\b",
               lambda m: f"{int(_number(m.group(1) or m.group(2)) * 60 + 30)} seconds", t, flags=re.I)
    t = re.sub(rf"\b({_N})\s+(?:hours?|hrs?)\s+(?:and\s+)?({_N})\s+(?:minutes?|mins?)\b",
               lambda m: plain(_number(m.group(1)) * 60 + _number(m.group(2))), t, flags=re.I)
    t = re.sub(rf"\b({_N})\s+(?:minutes?|mins?)\s+(?:and\s+)?({_N})\s+(?:seconds?|secs?)\b",
               lambda m: f"{int(_number(m.group(1)) * 60 + _number(m.group(2)))} seconds", t, flags=re.I)
    t = re.sub(r"\b(?:a\s+)?half\s+(?:an?\s+)?hour\b", "30 minutes", t, flags=re.I)
    t = re.sub(r"\b(?:a\s+)?quarter\s+(?:of\s+an?\s+)hour\b", "15 minutes", t, flags=re.I)

    def tidy(m: re.Match) -> str:
        n, unit = _number(m.group(1)), m.group(2).lower()
        unit = "hour" if unit[0] == "h" else ("minute" if unit[0] == "m" else "second")
        n = int(n) if n == int(n) else n
        return f"{n} {unit}{'' if n == 1 else 's'}"

    t = re.sub(rf"\b({_N}\s+{_UNIT})\s+from\s+now\b", r"in \1", t, flags=re.I)
    t = re.sub(rf"\b(in|for|at|by|after|of)\s+(?:like|about|around|roughly|maybe|exactly|just)\s+(?={_N}\b)", r"\1 ", t, flags=re.I)

    # "a minute" on its own is often just a figure of speech, so only real counts and "an hour".
    return re.sub(rf"\b(?!an? (?:min|sec))({_N})[\s-]+({_UNIT})\b", tidy, t, flags=re.I)


# ------------------------------------------------------------------ pieces
_W = rf"(?:{WHEN_RE.pattern})"
_SET = r"(?:i(?:'d|\s+would|\s+will)?\s+(?=need|want|like|have))?(?:set|like|put on|put|make|create|add|give|schedule|start|begin|run|do|keep|get|need|want|have)(?:\s+up)?(?:\s+me)?"
_THE = r"(?:(?:the|my|a|an|this|that|your|some)\s+)?"
_VOL = r"(?:the\s+|that\s+|this\s+|my\s+)?(?:volume|music|sound|song|audio|it|spotify)"
_BIT = r"(?:\s+(?:a\s+(?:little\s+|tiny\s+)?bit|a\s+little|a\s+lot|a\s+notch|some|more|again|way|now)){0,2}"
_NOTIF = r"(?:notifications?|notifs|alerts?|reminders|pings|pop-?ups)"
_LOCK = r"(?:lock(?:ed)?[\s-]?in(?:\s+mode)?|focus\s+mode|grind\s+mode)"
_POMO = r"(?:pomodoro|pomo|(?:focus|study|work|tomato)\s+(?:timer|session))"
_ISLAND = r"(?:(?:floating|little|small|music|spotify|black)\s+)*(?:island|music (?:player|bar|widget|thing|box)|player)"
_DOC = (r"(?:notes?|files?|docs?|documents?|pdfs?|ppts?|powerpoints?|slides?|presentations?|spreadsheets?|sheets?|essays?|assignments?|"
        r"resumes?|cv|reports?|photos?|pictures?|pics|screenshots?|homework|papers?|syllabus|timetable|worksheets?|project files?)")

Out = Union[str, Callable[[re.Match], Optional[str]]]


def _when_first(rest: str) -> str:
    """"for 5 pm to call mom" -> "at 5 pm to call mom", "for tomorrow" -> "tomorrow"."""
    rest = re.sub(rf"^(?:for|at|on|by)\s+(?=(?:\d|noon|midnight|midday))(?!{DUR})", "at ", rest.strip(), flags=re.I)
    rest = re.sub(rf"^for\s+(?={_W})", "", rest, flags=re.I)
    rest = re.sub(rf"^for\s+(?={DUR})", "in ", rest, flags=re.I)
    return re.sub(rf"\bafter\s+(?={DUR})", "in ", rest, flags=re.I)


def _remind(m: re.Match) -> str:
    rest = _when_first(m["x"])
    return "remind me " + (rest if re.match(rf"(?:to|that|about|of|every|each)\b|{_W}", rest, re.I) else "to " + re.sub(r"^for\s+", "", rest, flags=re.I))


def _needs_time(m: re.Match) -> Optional[str]:
    return _remind(m) if WHEN_RE.search(m["x"]) else None


def _alarm(m: re.Match) -> str:
    g = m.groupdict()
    when = " ".join(x.strip() for x in (g.get("w"), _when_first(g.get("x") or "")) if x and x.strip())
    return f"set an alarm {when}".strip()


def _due(m: re.Match) -> str:
    return f"{m['x']} due {m['w']}"


def _timer(m: re.Match) -> str:
    return f"set a timer for {m['d']}"


# (what was said, how rules.py says it). The first match wins. {named groups} work in the text.
_RULES: list[tuple[str, Out]] = [
    # ---- never mind, thanks
    (r"never ?mind|nvm|nothing|no,? nothing|forget it|no(?:pe)?|nah|no thanks?|that'?s (?:all|it)(?: for now)?|i'?m good|we'?re good|go away|you can go|you'?re good|(?:it'?s )?all good|cancel|dismiss|(?:okay |ok |thanks |thank you |no )*(?:that'?s|that is|that'?ll be|that will be) (?:all|it)|(?:nothing|no|nah|okay|ok|oh)?[,\s]*never ?mind(?: then)?|i (?:don'?t|do not) need (?:anything|you)(?: (?:else|right now|now))?|close|"
     r"shut up|be quiet|quiet|hush|shush|stop talking|close (?:yourself|this|the popup)|hide(?: yourself| the popup)?|bye|good ?bye|"
     r"good ?night|see (?:you|ya)(?: later)?|take a break|leave", "never mind"),

    # ---- screenshots ("click that" and "flip that" are how "clip that" gets misheard)
    (r"(?:clip|clips|clipped|click|flip|cliff|snap|screenshot|screen ?shot|screen ?grab|capture)(?:,)?\s+(?:that|this|it|dat|the (?:whole )?screen|my (?:whole )?screen)(?: for me| now| real quick)?|clip|clipped it|"
     r"(?:(?:take|grab|get|make|do|snap|capture|save|give me|get me|i (?:need|want))\s+)?(?:me\s+)?(?:a\s+|an\s+|another\s+|one\s+|the\s+)?(?:quick\s+|new\s+|full\s+)?(?:screen ?-?shots?|screen ?-?grabs?|screen ?-?caps?|screen capture|ss|s s)"
     r"(?: (?:of|on) (?:this|that|it|the screen|my screen|the whole screen|everything|the page|this page))?(?: (?:now|quick|real quick|for me))?|"
     r"(?:take|get|grab|snap|save)\s+(?:me\s+)?(?:a\s+)?(?:picture|photo|pic|image|shot|capture|clip)\s+of\s+(?:the|my|this)\s+(?:screen|page|window|display)|"
     r"(?:capture|grab|save)\s+(?:the|my|this)\s+(?:whole\s+|entire\s+)?(?:screen|page)|(?:take|get|make|save|grab)\s+(?:a|the|that|this)\s+clip(?: of (?:this|that|it))?", "take a screenshot"),

    # ---- timers
    (rf"(?:{_SET}\s+)?{_THE}(?P<d>{DUR})[\s-]*(?:timer|countdown|count down)", _timer),
    (rf"(?:{_SET}\s+)?(?:another\s+|{_THE})(?:new\s+)?(?:timer|countdown|count ?down)(?:\s+(?:on|set|going))?(?:\s+(?:for|of|from|to|at))?\s+(?P<d>{DUR})", _timer),
    (rf"(?:time|(?:start\s+)?count(?:ing)?(?: down)?)\s+(?:me\s+)?(?:from\s+|for\s+)?(?P<d>{DUR})", _timer),
    (rf"(?:let me know|tell me|ping me|alert me|notify me|buzz me|remind me|warn me|beep|ring)\s+(?:when|once|after|as soon as)\s+(?P<d>{DUR})\s+"
     r"(?:is|are|has|have)\s+(?:up|over|passed|done|gone(?: by)?|past|finished)", _timer),
    (rf"(?:let me know|tell me|ping me|alert me|notify me|buzz me|warn me)\s+(?:in|after)\s+(?P<d>{DUR})", _timer),

    # ---- snooze
    (rf"(?:give me\s+|just\s+)?(?P<n>{_N})\s+more\s+(?P<u>minutes?|mins?|hours?)", lambda m: f"snooze for {_number(m['n']):g} {m['u']}"),
    (r"(?:hit|press|tap) (?:the )?snooze(?: button)?", "snooze"),
    (r"snooze\s+(?:until|till|for)\s+(?:later|a (?:bit|while|minute|moment))", "snooze"),
    (r"snooze\s+(?:the\s+|my\s+|this\s+)?(?:alarm|reminder|timer)(?P<x>\s+for\s+.+)?", "snooze{x}"),
    (rf"(?:not now[,\s]+)?(?:remind|ask|tell|ping)\s+me\s+(?:again|later)\s+(?:in|after)\s+(?P<d>{DUR})", "snooze for {d}"),
    (r"(?:not now[,\s]+)?(?:remind|ask|tell|ping)\s+me\s+(?:again\s*)?(?:later|again|in a bit|in a while)|not now|(?:maybe )?later", "snooze"),

    # ---- alarms
    (rf"(?:{_SET}\s+)?{_THE}(?P<w>{_W})\s+(?:alarm|wake[- ]up call)(?P<x>\s+.+)?", _alarm),
    (rf"{_SET}\s+(?:the\s+|a\s+|an\s+|my\s+|another\s+|one\s+)?(?:new\s+)?(?:wake[- ]?up\s+|morning\s+)?alarm(?:\s+clock)?(?:\s+(?:set|on))?(?P<x>\s+.+)?", _alarm),
    (r"alarm\s+(?:set\s+|on\s+)?(?P<x>(?:for|at|to)\s+.+)", _alarm),
    (r"(?:i\s+(?:need|have|want|got|gotta|must|should)(?:\s+to)?|i'?ve got to|make sure (?:that )?i(?:'m| am)?)\s+"
     r"(?:wake up|get up|be up|be awake|up|awake)\b(?P<x>.*\d.*)", "wake me up{x}"),
    (r"(?:ring|buzz)\s+me\s+(?P<x>(?:at|by)\s+\d.*)", "wake me up {x}"),
    (r"wake me\s+(?!up)(?P<x>.+)", "wake me up {x}"),

    # ---- asking about, or removing, alarms and timers
    (r"(?!.*\b(?:focus|study|work|pomodoro|tomato)\b)(?:cancel|stop|delete|remove|turn off|switch off|clear|end|kill|get rid of|disable)\s+(?:all\s+)?(?:of\s+)?(?:the\s+|my\s+|that\s+|this\s+)?"
     r"(?:.*\s)?(?P<k>alarm|timer|countdown)s?(?:\s+(?:for|at)\s+.+)?",
     lambda m: "delete the reminder " + ("timer" if m["k"].lower() != "alarm" else "alarm")),
    (r"(?:turn|switch|shut)\s+(?:the\s+|my\s+|that\s+|this\s+)?(?P<k>alarm|timer)s?\s+off", "delete the reminder {k}"),
    (r"(?:what|which|when|show|list|do i have|did i|have i|is (?:my|the)|is there|are there|any|check|tell me|read|let me see|see)\b.*\b(?:alarms?|timers?)\b(?!.*\bfor \d).*"
     r"|my alarms|alarms|(?:how (?:much|long).*)\bon (?:the|my) timer", "show all my reminders"),

    # ---- removing reminders
    (r"(?:delete|remove|cancel|clear|erase|drop|wipe|get rid of|forget|scrap)\s+(?:out\s+)?(?:every|each|every single|all(?: of)?(?: the| my)?|(?:my|the) (?:entire|whole))\s+reminders?(?: list)?", "delete all reminders"),
    (r"(?:get rid of|forget|erase|drop|scrap|ditch)\s+(?:the\s+|my\s+)(?!(?:last|next|first|second|that|this|all|whole|entire|\d\S*)\b)(?P<x>\S.*?)\s+reminder", "delete the reminder to {x}"),
    (r"(?:get rid of|forget|erase|drop|scrap)\s+(?!me\b)(?P<x>(?:the\s+|my\s+|all\s+)?.*\breminders?\b.*)", "delete {x}"),
    (r"(?:delete|remove|cancel|clear)\s+(?:the\s+|my\s+)(?!(?:last|next|first|that|this|all)\b)(?P<x>\S.*?)\s+reminder", "delete the reminder to {x}"),
    (r"i (?:don'?t|do not|no longer) (?:need|want)\s+(?:the\s+|that\s+|my\s+)(?P<x>\S.*?)\s+reminder(?:\s+any ?more)?", "delete the reminder to {x}"),
    (r"i (?:don'?t|do not|no longer) (?:need|want)\s+(?:the\s+|that\s+|my\s+|a\s+)?reminder\s+(?:to|about|for)\s+(?P<x>.+?)(?:\s+any ?more)?",
     "delete the reminder to {x}"),

    # ---- reminders
    (r"(?:don'?t|do not|never) (?:let me|you dare let me) forget(?: to| about| that)?\s+(?P<x>.+)", _remind),
    (r"make sure (?:that )?i (?:don'?t|do not) (?:forget|miss)(?: to| about| that)?\s+(?P<x>.+)", _remind),
    (r"make sure (?:that )?i\s+(?:remember to\s+)?(?P<x>.+)", _needs_time),
    (rf"{_SET}\s+(?:(?:a|an|the|another|one|my|in a)\s+)?(?:new\s+|quick\s+)?reminder\b(?!s)(?P<x>\s+.+)", _remind),
    (r"(?:new\s+)?reminder(?:\s*:)?\s+(?P<x>(?!list|widget)\S.*)", _remind),
    (r"(?:tell|ask)\s+me\s+(?P<x>to\s+.+)", _needs_time),
    (r"(?:ping|nudge|notify|alert|buzz|poke|message|warn|text|bug|yell at|shout at|scream at|let me know|hit me up)(?:\s+me)?\s+(?P<x>.+)", _needs_time),
    (r"(?:give|send|shoot|drop|set|leave) me an?\s+(?:quick\s+)?(?:heads?[ -]?up|nudge|shout|ping|buzz|reminder|alert|notification)\s+(?P<x>.+)", _needs_time),
    (r"(?:help me\s+)?remember\s+(?:to|that i (?:have|need|got) to)\s+(?P<x>.+)", _remind),
    (r"(?:hey\s+)?i(?:'ve)?\s+(?:need|have|got|gotta|want|must|should|am supposed)(?:\s+to)?\s+(?P<x>.+?)[\s,.]+(?:so\s+)?(?:can you\s+|could you\s+)?(?:please\s+)?"
     r"remind me(?:\s+(?:please|then|about it|about that|of it|of that|to do (?:it|that)))?", _remind),
    (r"i (?:keep forgetting|always forget|might forget|will forget|'ll forget|'ll probably forget)(?: to| about)?\s+(?P<x>.+?)[\s,.]+(?:so\s+)?(?:please\s+)?remind me(?P<y>\s+.+)?",
     lambda m: f"remind me to {m['x']}{m['y'] or ''}"),
    (r"(?:put|add)\s+(?P<x>.+?)\s+(?:on|to|in)\s+(?:my\s+|the\s+)?reminders?(?: list)?(?P<y>\s+.+)?", lambda m: f"remind me to {m['x']} {_when_first(m['y'] or '')}"),
    (r"remind me\s+(?P<x>.+?)\s+(?:when (?:it'?s|it is|the time is)|once it'?s)\s+(?P<y>\d.*)", "remind me {x} at {y}"),
    (rf"(?P<y>remind me\s+.+?)\s+(?:before|for|until|till)\s+(?P<x>{_W})", "{y} by {x}"),
    (r"what do i (?:need|have) to be reminded (?:of|about)\b.*", "show my reminders"),
    (r"remind me\s+(?:later\s+)(?P<x>.+)", _remind),
    (r"remind me\s+(?P<x>(?:.*\s)?after\s+\d+\s+(?:minutes?|hours?|seconds?|days?)\b.*)", _remind),
    (r"what (?:do|did) i (?:have|need|want) to remember\b.*|what (?:should|must) i (?:not forget|remember)\b.*", "what reminders do i have"),
    (r"(?:the |my )?reminders?(?: list)?(?: (?:please|today))?", "show my reminders"),

    # ---- moving or dropping the last one
    (rf"(?:(?:no|wait|actually|sorry)[,\s]+)*(?:do it |have it |set it |make it |make that |(?:can|could) (?:we|you) (?:do|make it) |how about )?(?:at |for )?(?P<x>(?!{DUR}){_W}(?:\s+{_W})*)\s+instead", "move it to {x}"),
    (r"(?:actually\s+|no\s+|wait\s+)*(?:don'?t|do not) (?:do|set|add|make|save) (?:that|it|this)(?: one)?|(?:actually\s+|no\s+|wait\s+|oh\s+)*never ?mind[,\s]+(?:cancel|delete|remove|forget) (?:it|that|this)", "cancel it"),
    (r"(?:move|push|change|reschedule|shift|set|put|bump|switch|delay|postpone|bring|hold|update)\s+(?:back\s+)?"
     r"(?:(?:the|my|this|that|its)\s+(?:time|reminder|alarm|deadline|one|timer)|its time|it|that|this)\s*(?P<x>(?:back|forward|up|to|by|for|until|till|earlier|later|an|\d).*)",
     lambda m: None if re.search(r"\b(?:do not disturb|dnd|volume|percent|loud|quiet|bit|notch|speaker|spotify)\b|^(?:up|back|on)$|^up a\b", m["x"].strip(), re.I)
     else "move it " + re.sub(r"\bby\s+(?=\d+ (?:min|hour|sec|day))", "back ", re.sub(r"^back\s+by\b", "by", m["x"].strip()))),
    (r"(?:actually\s+|no\s+|wait\s+)*(?:forget about|take back|get rid of)\s+(?:it|that|this)(?: one)?|take (?:it|that) back|i changed my mind", "cancel it"),

    # ---- deadlines
    (r"(?:when(?:'s| is)|what(?:'s| is))\s+(?:my |the )?(?:next|nearest|closest|first) deadline|(?:check|read|see)\s+(?:me\s+)?(?:my |the )?deadlines", "what deadlines do i have"),
    (r"(?:is|are|do i have|have i got|there)?\s*(?:there\s+)?(?:anything|something|any (?:assignments?|homework|work|projects?))(?: is)? due(?P<x>\s+(?:today|tomorrow))?\b.*",
     "any deadlines{x}"),
    (r"what (?:assignments?|homework|projects?|submissions?)\b(?!.*\b(?:file|folder)\b).*|what (?:do|should) i (?:have|need) to (?:submit|turn in|hand in)\b.*", "what deadlines do i have"),
    (r"(?:delete|remove|cancel|clear|get rid of|drop|erase)\s+(?:the\s+|my\s+)?(?!all\b)(?P<x>\S.*?)\s+deadline", "delete the deadline for {x}"),
    (r"(?:delete|remove|take|cross|clear|get)\s+(?:the\s+|my\s+)?(?P<x>\S.*?)\s+(?:from|off|off of|out of)\s+(?:the\s+|my\s+)?deadlines?(?: list)?", "delete the deadline for {x}"),
    (r"(?:get rid of|drop|erase)\s+(?P<x>(?:the\s+|my\s+|all\s+).*\bdeadlines?\b.*)", "delete {x}"),
    (r"i(?:'ve| have)?\s+(?:already\s+)?(?:submitted|finished|completed|turned in|handed in|done)\s+(?:with\s+)?(?:the\s+|my\s+)?(?P<x>(?!it$|that$|this$).+)",
     "delete the deadline for {x}"),
    (rf"i(?:'m| am)\s+(?:done|finished)\s+with\s+(?:the\s+|my\s+)?(?P<x>(?!it$|that$|this$|you$|work$|.*(?:pomo|session|timer|lock|music|focus)).+)", "delete the deadline for {x}"),
    (r"(?:the\s+|my\s+)(?P<x>(?:\S+\s+){0,4}(?:assignment|project|essay|homework|report|lab|paper|presentation|quiz|worksheet|test|exam))\s+is\s+(?:all\s+)?(?:done|finished|complete|completed|submitted)", "delete the deadline for {x}"),
    (r"(?P<x>(?:\S+\s+){1,4}(?:assignment|project|essay|homework|report|lab|paper|presentation|quiz|worksheet))\s+is\s+(?:all\s+)?(?:done|finished|complete|completed|submitted)", "delete the deadline for {x}"),
    (r"mark\s+(?:the\s+|my\s+)?(?P<x>.+?)\s+(?:as\s+)?(?:done|finished|complete|completed|submitted)", "delete the deadline for {x}"),
    (rf"(?:{_SET}|new|track|note|log|save)\s+(?:down\s+)?(?:a\s+|an\s+|the\s+|my\s+)?(?:new\s+)?deadline\s+(?:for|of|to|on|called)?\s*(?:my\s+|the\s+)?(?P<x>.+)",
     "add deadline {x}"),
    (rf"(?:put|add)\s+(?:the\s+|my\s+)?(?P<x>.+?)\s+(?:to|on|in)\s+(?:the\s+|my\s+)?deadlines?(?: list)?\s+(?:due\s+|for\s+|by\s+|on\s+)*(?P<w>{_W}.*)", _due),
    (rf"(?:the\s+|my\s+)?(?:submission|due date|last date|deadline)\s+(?:for|of|to submit)\s+(?:my\s+|the\s+)?(?P<x>.+?)\s+(?:is|=)\s+(?:on\s+|by\s+)?(?P<w>{_W}.*)", _due),
    (r"(?:remember|keep in mind|don'?t forget|note)\s+(?:that\s+)?(?:my\s+|the\s+)?(?P<x>.+\bdue\b.+)", "{x}"),
    (r"when(?:'s| is| are)\s+(?:my\s+|the\s+)?.+?\bdue|when do i have to (?:submit|turn in|hand in)\b.*|what(?:'s| is) (?:coming up|next up)", "what deadlines do i have"),
    (rf"(?:the\s+|my\s+)?deadline\s+(?:for|of|to)\s+(?:my\s+|the\s+)?(?P<x>.+?)\s+(?:is|=)\s+(?:on\s+|by\s+)?(?P<w>{_W}.*)", _due),
    (rf"(?:the\s+|my\s+)?(?P<x>.+?)\s+deadline\s+(?:is\s+)?(?:on\s+|by\s+)?(?P<w>{_W}.*)", _due),
    (r"(?:track|note(?: down)?|put(?: down)?|add|log|save|write down)\s+(?:that\s+)?(?:my\s+|the\s+|a\s+|an\s+)?(?P<x>.+\bdue\b.+)", "{x}"),
    (r"(?:i have|i'?ve got|i got|there'?s|there is|we have)\s+(?:my\s+|the\s+|a\s+|an\s+|some\s+)?(?P<x>.+\bdue\b.+)", "{x}"),
    (rf"i(?:'ve)?\s+(?:need|have|got|gotta|must|should)(?:\s+to)?\s+(?:submit|turn in|hand in|finish|complete|deliver)\s+(?:my\s+|the\s+|a\s+|an\s+|this\s+)?(?P<x>.+?)\s+(?:by|before|on)\s+(?P<w>{_W}.*)", _due),
    (rf"(?:my\s+|the\s+)?(?P<x>.+?)\s+(?:has|have|needs?)\s+to\s+be\s+(?:submitted|turned in|handed in|done|finished|completed)\s+(?:by|before|on)\s+(?P<w>{_W}.*)", _due),

    # ---- the day
    (r"what (?:have i got|am i doing|do i have)(?: (?:on|for|planned))?(?: today)?", "daily brief"),
    (r"what (?:do|should|must|am) i (?:have to|need to|gotta|got to|supposed to|supposed to be) (?:do|doing|get done|finish)(?: today| for today)?|what(?:'s| is) (?:on )?(?:for )?today|what do i have (?:to do |on |going on )*today", "daily brief"),
    (r"what(?:'s| is)\s+(?:today'?s|the)\s+date(?: today)?|what date is it(?: today)?|what(?:'s| is) today|today'?s date|the date(?: please)?|"
     r"what day (?:is it|is today|of the week is it)(?: today)?|(?:which|what) (?:day|date) is (?:it|today)(?: today)?|what(?:'s| is) the day(?: today)?|tell me (?:the|today'?s) date",
     "what is the date"),
    (r"(?:do|does|have) i (?:have |got )?(?:anything|much|something)(?: planned| going on| on| scheduled| to do)?(?: for)?(?: today)?|catch me up|"
     r"(?:give me|what'?s) (?:an? |the )?(?:update|rundown|overview|summary)(?: (?:of|for|on) (?:my day|today))?|(?:read|show|tell)(?: me)? my (?:schedule|agenda|day|plan)(?: for today| today)?",
     "daily brief"),

    # ---- pomodoro
    (rf"(?:stop|cancel|end|quit|finish|kill|abort|turn off|switch off|leave|close|exit)\s+(?:the\s+|my\s+|this\s+)?{_POMO}.*|i'?m (?:done|finished) with (?:the |my |this )?{_POMO}", "stop the pomodoro"),
    (r"(?:let'?s\s+)?(?:skip|end|finish|cancel|stop)\s+(?:the\s+|my\s+|this\s+)?break(?: early| now| already)?|(?:i )?(?:don'?t|do not) (?:need|want) (?:a|the|this|any) break|no breaks?|"
     r"(?:skip|go|jump) to the next (?:round|session)|skip (?:the |this )?(?:focus )?(?:round|session)", "skip the break"),
    (rf"(?:how (?:much|long|many)\b.*\b(?:left|longer|remaining|remains|to go|until (?:my|the)(?: next)? break)|time (?:left|remaining)|how (?:far|deep)\b.*\b(?:pomo\w*|session)\b.*|how (?:much|long)\b.*\b(?:till|until|before) (?:the|my|a)(?: next)? break|"
     rf"when(?:'s| is| does) (?:my|the)(?: next)? (?:break|round|session)\b.*|(?:what|which) round\b.*|(?:am i|are we) (?:on|in) (?:a )?break)(?:\s+(?:on|in|for) .*{_POMO}?.*)?",
     "how long is left on the pomodoro"),
    (r"(?:let'?s\s+|time to\s+)?(?:start|begin|do|have|run|go into)\s+(?:a\s+|the\s+|another\s+|my\s+)?(?P<d>\d+ (?:minutes?|hours?)\s+)?(?:long\s+)?(?:study|studying|work|focus)\s+(?:session|timer|round)(?P<x>\s+(?:for|of)\s+.+)?",
     "start a {d}pomodoro{x}"),

    # ---- focus stats
    (r"how (?P<q>much|long|many hours|many minutes)\s+(?:time\s+)?(?:did|have|was|were|do) i\s+(?:been\s+|spend\s+|spent\s+)?(?:focus\w*|stud\w+|work\w*|lock\w*)(?:\s+in)?\b(?P<x>.*)",
     "how much did i focus{x}"),
    (r"(?:what(?:'s| is| was)|show(?: me)?|tell me) my (?:study|focus|focused|work) (?:time|hours|stats|total)(?P<x>.*)", "focus stats{x}"),
    (r"how(?:'s| is| are| was| has been) my (?:focus|studying|focus stats|study time|progress)(?: been)?(?P<x>.*)", "focus stats{x}"),
    (r"how (?:productive|focused) (?:was|am|have) i\b(?P<x>.*)|(?:show|read|give|tell)?(?: me)?\s*(?:my\s+)?(?:stats|statistics)(?P<y>.*)|how did i do (?P<z>today|this week|last week)",
     lambda m: "focus stats " + (m["x"] or m["y"] or m["z"] or "")),

    # ---- lock-in
    (r"(?:turn off|end|stop|remove|cancel|get rid of|take off|undo) (?:the |this |my )?lock|take (?:the |this |my )?lock off|lock off|"
     r"(?:go |get |take me |switch )?back to normal(?: mode)?", "unlock"),
    (rf"(?:let|get|take|break|bring) me out(?: of)?(?: (?:this|here|it|{_LOCK}))?", "unlock"),
    (r"(?:study|work|deep work|grind) mode(?: on| please)?|(?:turn on|start|enter|switch to|go into|enable) (?:study|work|deep work|grind) mode", "lock in"),
    (r"(?:turn|switch)\s+(?:the\s+)?focus(?: mode)?\s+off|(?:end|stop|exit) (?:the |my )?focus(?: mode| time)?", "unlock"),
    (rf"(?:turn off|switch off|stop|end|exit|leave|quit|disable|(?:come|snap) out of|get(?: me)? out of|take me out of|get(?: me)? off|break(?: me)? out of|cancel|close|deactivate|finish|no more)\s+(?:the\s+|this\s+|my\s+)?{_LOCK}"
     rf"|{_LOCK}\s+(?:off|over|done)|i'?m (?:done|finished|over)\s+(?:with\s+)?(?:{_LOCK}|locking in|focusing|studying|working|the grind)|(?:stop|quit) (?:focusing|locking(?: me)? in)|"
     r"(?:let|get|break) me out|unlock(?: me| my (?:laptop|screen|pc))?|(?:un|dis)block (?:the |my |all )?(?:sites|websites|distractions)", "unlock"),
    (rf"(?:lock (?:me|us) in|(?:let me|help me|i need to|i have to|i want to|time to|let'?s)?\s*(?:lock in|focus|grind|get to work)|(?:do|start|go into|time for)?\s*(?:some\s+)?deep work|"
     rf"grind time|(?:let'?s )?get (?:to|some) (?:work|studying)(?: done)?|(?:time to|let'?s|let me|i need to|i have to) (?:study|start studying|work|start working|start grinding))"
     rf"(?:\s+(?:in|now|today|tonight))?(?P<x>\s+(?:for|until)\s+.+)?", "lock in{x}"),
    (rf"(?:i'?m|i am|we'?re)\s+(?:gonna |going to |about to |trying to )?(?:lock(?:ing)? in|focus(?:ing)?|grind(?:ing)?|(?:start )?study(?:ing)?)(?: now)?(?P<x>\s+for\s+{DUR})?"
     rf"|(?:start|begin) (?:locking in|focusing|studying|grinding)(?: mode| now)?(?P<y>\s+for\s+{DUR})?|(?:help me|i need to|i have to|i want to|let me|time to) (?:concentrate|focus up|get (?:my |some |this |stuff |things )?(?:work|stuff|things|homework)?\s*done|be productive)(?: now)?(?P<z>\s+for\s+{DUR})?"
     r"|(?:get|put) me in (?:the|my) (?:zone|flow)|block (?:instagram|insta|youtube|tiktok|twitter|x|reddit|facebook|snapchat|netflix|games)(?: (?:and|,) \w+)*(?P<w>\s+for\s+.+)?",
     lambda m: "lock in" + next((m[g] for g in "xyzw" if m[g]), "")),
    (r"block\s+(?:all\s+)?(?:the\s+|my\s+)?(?:distractions|distracting (?:sites|apps|websites)|sites|websites|social media)(?P<x>\s+for\s+.+)?", "lock in{x}"),

    # ---- do not disturb
    (rf"(?:unmute|unsilence|resume|enable|allow|turn (?:back )?on|switch on|restore|let)\s+(?:all\s+)?(?:the\s+|my\s+)?{_NOTIF}(?:\s+(?:back\s+)?(?:on|again|through|in))?"
     rf"|(?:turn|switch|put)\s+(?:the\s+|my\s+)?{_NOTIF}\s+(?:back\s+)?on(?:\s+again)?|{_NOTIF}\s+(?:back\s+)?on|you (?:can|may) (?:disturb|bother|notify|interrupt|ping) me(?: (?:now|again))*|"
     r"(?:take|get|bring) me (?:off|out of) (?:do not disturb|dnd)|(?:i'?m (?:free|available|back)(?: now)?)", "turn off do not disturb"),
    (r"(?:remove|exit|leave|cancel|end|stop|disable|quit|get out of|take off|turn off)\s+(?:the\s+)?(?:do not disturb|don'?t disturb|dnd|quiet mode|silent mode|busy mode)(?:\s+mode)?|(?:start|begin) (?:notifying|alerting|pinging|bothering) me(?: again)?", "turn off do not disturb"),
    (rf"(?:i'?m|i am) in (?:a |an? \w+ )?(?:meeting|class|call|lecture|exam)(?P<x>\s+for\s+{DUR})?|(?:silence|mute) everything(?P<y>\s+for\s+{DUR})?|(?:go|stay|keep|be) (?:silent|quiet)(?P<z>\s+for\s+{DUR})|(?:go|stay) (?:silent|quiet)",
     lambda m: "turn on do not disturb" + next((m[g] for g in "xyz" if m[g]), "")),
    (r"(?:do not disturb|don'?t disturb|dnd|(?:do not|don'?t) (?:disturb|bother|interrupt) me)(?: mode)? (?:till|until)\s+(?P<x>.+)", "turn on do not disturb until {x}"),
    (r"i (?:don'?t|do not) want (?:to be (?:disturbed|bothered|interrupted)|anyone (?:to )?(?:disturb|bother|interrupt)\w* me)|(?:no ?one|nobody) (?:disturb|bother|interrupt) me", "turn on do not disturb"),
    (rf"(?:mute|silence|turn off|switch off|hold|stop|pause|block|disable|hide|no(?: more)?)\s+(?:all\s+)?(?:of\s+)?(?:the\s+|my\s+)?{_NOTIF}(?P<x>\s+for\s+.+)?"
     rf"|(?:don'?t|do not|stop)\s+(?:bother|disturb|interrupt|notify|bothering|disturbing|interrupting|notifying|pinging|ping|(?:send|sending|show|showing)(?: me)? (?:any )?notifications)(?:\s+me)?(?P<y>\s+for\s+.+)?"
     rf"|leave me alone(?P<z>\s+for\s+.+)?|(?:go (?:on|into)|put (?:me|it|this|yourself) (?:on|in|into)|switch to|turn on|enable|start|activate)?\s*(?:the\s+)?(?:do not disturb|don'?t disturb|dnd|quiet|silent|busy)(?:\s+mode)?(?:\s+on)?(?P<v>\s+for\s+.+)?"
     rf"|i'?m busy(?P<u>\s+for\s+.+)?|(?:no|zero) (?:interruptions|distractions)(?P<t>\s+for\s+.+)?",
     lambda m: "turn on do not disturb" + next((m[g] for g in "xyzvut" if m[g]), "")),

    # ---- dictation
    (r"(?:open|start|launch)\s+(?:up\s+)?(?:the\s+|my\s+)?(?:notes?|notepad|note pad)\s+so (?:that )?i can\b.*|(?:dictation|dictate|note|notes|typing) mode(?: on)?", "start dictation"),
    (r"(?:open|start|launch)\s+(?:up\s+)?(?:the\s+|my\s+)?(?:notes?|notepad|note pad)\s+(?:and|to)\s+(?:write|type|note|take|dictate|jot)\b.*|(?:start|begin) (?:voice )?(?:typing|writing|dictating)(?: for me| what i say)?|"
     r"i(?:'ve)? (?:need to|want to|have to|gotta|got to|wanna) (?:write|note|jot|type)(?: (?:something|this|that|stuff|some stuff|a few things|some things))?(?: down)?|(?:type|write) for me|i(?:'ve)? got (?:an idea|a thought|some ideas)|i just (?:had|got) an idea|write something(?: down)?", "start dictation"),
    (r"(?:open|start|begin|show)(?: up)?\s+(?:the\s+|a\s+)?(?:dictation|dictating|note ?taking|taking notes|writing notes|notes? pad|dictation pad|notepad to (?:dictate|write))(?:\s+(?:mode|pad|session))?|"
     r"(?:(?:i|i'?ve) (?:have|got|had) an idea[,\s]*)?(?:(?:please )?(?:write|note|jot|take|type|put)\s+(?:this|that|it|something|some things|these)\s+down|(?:write|note|jot|take|type) down (?:this|that|something|what i say|my (?:thoughts|ideas?))|note this)|"
     r"i(?:'ve| have) (?:got )?an idea|(?:type|write)(?: out| down)? what i(?:'m| am)? say(?:ing)?|listen and (?:type|write)|(?:take|make|write|create|add) (?:me )?(?:a|some|another|one)?\s*(?:quick |new |voice )?notes?(?: for me)?|"
     r"(?:let'?s |let me |time to |start |i want to |help me )?brainstorm(?:ing)?|speech to text|voice typing|(?:let me |i want to )?dictate(?: something)?", "start dictation"),

    # ---- the microphone
    (r"(?:turn|switch|shut)\s+(?:off\s+(?:the\s+|your\s+|my\s+)?(?:mic|microphone)|(?:the\s+|your\s+|my\s+)?(?:mic|microphone)\s+off)|(?:mic|microphone) off|(?:mute|disable|kill|cut|close) (?:the |your |my )?(?:mic|microphone)|mute yourself|"
     r"(?:you can )?stop (?:listening|hearing)(?: to me| now)?|(?:don'?t|do not) listen(?: to me)?|(?:go to )?sleep(?: mode| now)?|pause (?:yourself|emerus|listening)", "stop listening"),

    # ---- time and help
    (r"(?:what|which) time (?:is it|are we at|we at|you got|do you have)\b.*|(?:do you )?(?:know |have |got )?(?:what )?(?:the )?(?:current )?time(?: it is| is it)?(?: (?:right )?now| please)?|(?:check|give me|tell me|say)\s+(?:the |what )?time(?: it is)?(?: now)?|"
     r"what(?:'s| is) the (?:current )?time\b.*", "what time is it"),
    (r"(?:give me|show me|tell me)(?: some| a few)? (?:examples|sample commands|things (?:i can|to) say)|what are some (?:commands|examples|things (?:i can|to) say)", "what can you do"),
    (r"help(?: me)?(?: out)?|who are you|what are you|what(?: all| else)? (?:can|do) you do\b.*|(?:show|list|tell|give)(?: me)? (?:all )?(?:your|the) (?:commands|features|abilities|options)|"
     r"(?:what|which) (?:commands|features) (?:do you have|are there)|what are your (?:commands|features|abilities)|how do(?:es)? (?:this|it|you|i use (?:you|this|it)) work|how do i use (?:you|this|it|emerus)|"
     r"what (?:can|should) i (?:say|ask|do)(?: (?:to )?you| here)?|tell me what you can do|what are you (?:capable of|able to do)", "what can you do"),

    # ---- routines
    (r"(?:my |the )?routines|(?:show|list|read|tell me)(?: me)? (?:my |the |all )?routines", "list routines"),

    # ---- the floating music player
    (rf"(?:get|move|take|put)\s+{_THE}(?:{_ISLAND}|thing (?:at|on) (?:the )?top)\s+(?:out of (?:the|my) way|off (?:the|my) screen|away)|{_THE}{_ISLAND} is in (?:the|my) way|(?:hide|remove|close) {_THE}(?:thing|bar|box|pill) (?:at|on) (?:the )?top(?: of (?:the|my) screen)?", "hide the island"),
    (rf"(?:i want|i need|give me)\s+{_THE}{_ISLAND}(?: back| again)", "show the island"),
    (rf"(?:hide|tuck away|get rid of|remove|dismiss|close|minimi[sz]e|turn off|switch off|put away|take away|disable)\s+{_THE}{_ISLAND}"
     rf"|(?:take|put|make|move)\s+{_THE}{_ISLAND}\s+(?:away|go away|disappear|off|out of the way)|i (?:don'?t|do not) want (?:to see )?{_THE}{_ISLAND}(?: any ?more)?", "hide the island"),
    (rf"(?:show(?: me)?|unhide|bring back|open|turn on|switch on|enable|get back|restore)\s+{_THE}{_ISLAND}(?:\s+(?:again|back|please))?|(?:bring|put|get|turn)\s+{_THE}{_ISLAND}\s+(?:back(?: on)?|on)"
     rf"|where(?:'s| is| did| has)\s+{_THE}{_ISLAND}(?:\s+(?:go|gone))?", "show the island"),

    # ---- music that's on
    (rf"(?:a (?:little |tiny )?bit |a little |much |way |some )?more (?:volume|sound)|i (?:want|need|like) (?:it|this|that|the music) (?:a (?:little )?bit |a little |much |way )?louder|(?:speak|talk|play)(?: it)? (?:a bit |a little )?(?:louder|up)|full volume|blast it", "volume up"),
    (rf"i (?:want|need|like) (?:it|this|that|the music) (?:a (?:little )?bit |a little |much |way )?(?:quieter|softer|lower)|(?:speak|talk|play)(?: it)? (?:a bit |a little )?(?:quieter|softer)|(?:it'?s|this is|that'?s|{_VOL} is) (?:so |really |a bit |a little |kinda |very |pretty )?loud|my ears(?: hurt)?", "volume down"),
    (r"(?:turn|switch|shut) (?:that|this|it) off|enough (?:music|songs|of (?:this|the) (?:music|song))|i (?:don'?t|do not) want (?:any |the |to hear |to listen to )*(?:music|songs?)(?: any ?more| playing| now)*", "stop the music"),
    (r"play (?:it |that |the (?:song|music) )?(?:back|on)(?: again)?|start (?:it|that|this|playing) (?:back up|up again|again)|start (?:playing )?(?:the |my )?(?:music|song)(?: up)?(?: playing)? again", "resume"),
    (r"(?:nah|no|ew|ugh|nope|eh)[,\s]+(?:skip|next)(?: (?:it|this|that|song|one))?|(?:i )?(?:hate|am bored of|am tired of|am sick of) (?:this|that|it)(?: (?:song|track|one))?|i'?m (?:bored of|tired of|sick of) (?:this|that|it)(?: (?:song|track|one))?", "next song"),
    (r"play any (?:music|songs?|tunes|track)|(?:turn|switch|put) (?:the |some |my )?music on|(?:drop|spin) (?:a|some) (?:song|track|beat|music|tunes)", "play music"),
    (r"(?:play |put on )?(?:some |a |any )?(?:random|good|nice|cool|great|decent) (?:music|songs?|tunes|stuff|one)|gimme (?:some |a )?(?:music|songs?|tunes)|(?:gaana|gana|gaane|gane|music) (?:chalao|chala do|bajao|baja do|lagao|laga do)", "play music"),
    (r"(?P<x>.+?)\s+(?:ka gaana |ke gaane |ka gana |ke gane )?(?:chalao|chala do|bajao|baja do|lagao|laga do)|(?:gaana|gana|gaane|gane)\s+(?:chalao|bajao|lagao)\s+(?P<y>.+?)(?:\s+(?:ka|ke|ki))?", lambda m: f"play {m['x'] or m['y']}"),
    (r"(?:play|put on)\s+(?:this|that|the)\s+(?:song|track|music)\s+(?:called\s+|named\s+)?(?P<x>(?!again\b|back\b|on\b|now\b|please\b|for me\b).+)", "play {x}"),
    (rf"(?:turn|crank|bump|pump|bring|put|push|move)\s+{_VOL}\s+(?:back\s+)?up{_BIT}|(?:turn|crank|bump|pump|bring|push)\s+up{_BIT}(?:\s+{_VOL})?{_BIT}|(?:make {_VOL}\s+)?(?:a (?:little |tiny )?bit |a little |much |way |even |more )?louder{_BIT}|"
     rf"(?:raise|increase|boost|up|higher)\s+{_VOL}{_BIT}|(?:more|higher|full|max(?:imum)?) (?:volume|sound)|(?:volume|sound) (?:up|higher|increase|max){_BIT}|(?:it'?s|this is|that'?s|{_VOL} is|i think it'?s) (?:way |a bit |a little |still )?too (?:quiet|low|soft)|"
     rf"i (?:can'?t|cannot|can barely|can hardly) hear (?:it|the (?:music|song|sound)|anything|this|that)", "volume up"),
    (rf"(?:turn|bring|put|tone|push|move)\s+{_VOL}\s+(?:back\s+)?down{_BIT}|(?:turn|bring|tone)\s+down{_BIT}(?:\s+{_VOL})?{_BIT}|(?:make {_VOL}\s+)?(?:a (?:little |tiny )?bit |a little |much |way |even |more )?(?:quieter|softer|lower|less loud){_BIT}|"
     rf"(?:lower|decrease|reduce|drop|soften)\s+{_VOL}{_BIT}|(?:less|lower) (?:volume|sound)|(?:volume|sound) (?:down|lower|decrease|less){_BIT}|(?:it'?s|this is|that'?s|{_VOL} is|i think it'?s)?\s*(?:way |a bit |a little |still )?too loud|not so loud", "volume down"),
    (r"(?:mute|silence)\s+(?:it|this|that|the (?:music|song|sound)|spotify|music)|(?:stop|pause) (?:it|that|this|the (?:music|song)) (?:for|just for) (?:a|one|like a) (?:sec|second|bit|minute|moment)|(?:hold on|wait)[,\s]*(?:pause|stop)(?: (?:it|that|the (?:music|song)))?|pause (?:it|this|that|spotify|the \w+|music|playback)?(?: for (?:a|one) (?:sec|second|bit|minute|moment))", "pause"),
    (r"play (?:it|that|the (?:music|song|track))(?: again)?|play again|(?:put|turn|bring) (?:the |my )?(?:music|song) back(?: on)?|(?:keep|carry on|continue) (?:going|playing|it|with (?:the )?(?:music|song))|(?:continue|resume|unpause|un pause) (?:it|this|that|spotify|the \w+|playing|music)|"
     r"start (?:playing |the (?:music|song) )?again|carry on", "resume"),
    (r"(?:stop|end|cut|kill|quit|turn off|switch off|shut off|shut up)\s+(?:playing\s+)?(?:the |this |that |my )?(?:music|song|songs|tunes|track|playback|audio|playing|spotify music)(?: off| now| playing)?|(?:turn|switch|shut)\s+(?:the |this |that )?(?:music|song) off|"
     r"(?:quit|stop) playing(?: .{0,20})?|no more music|stop spotify", "stop the music"),
    (r"(?:play |put on |go to |skip to |switch to )?(?:the |a )?(?:next|another|different|new)(?: (?:song|track|one))?(?: please)?|(?:play|put on) something (?:else|different)|(?:change|switch|skip)(?: (?:the|this|that|it))?(?: (?:song|track|one|music))?|skip (?:ahead|forward|to the next(?: one| song| track)?)|"
     r"(?:i )?(?:don'?t|do not) (?:like|want) (?:this|that|it)(?: (?:song|track|one))?|not this(?: (?:one|song))?|(?:this|that) (?:song )?(?:sucks|is (?:trash|bad|boring|mid|ass))(?:[,\s]+skip(?: it)?)?", "next song"),
    (r"(?:turn on|start|start up|give me|i want|i need|get|play|play me|let'?s (?:hear|have|get)|how about|can i get)\s+(?:the |some |my |a bit of |a little )*(?:music|tunes|songs)(?:\s+(?:going|on|playing|please|for me|back on))*|(?:some )?music(?: please)?", "play music"),
    (r"(?:start playing|queue(?: up)?|spin|bump|hit me with|i'?m in the mood for|in the mood for|i feel like(?: listening to| hearing)|i wanna vibe to|vibe to|let'?s vibe to|let me hear|let'?s hear|play me)\s+(?P<x>(?!up$|down$).+)", "play {x}"),
    (r"(?:get|have|put)\s+(?P<x>.+?)\s+(?:playing|going)", "play {x}"),

    # ---- files
    (r"where(?:'s| is| are| did| has)\s+(?P<x>.+?)\s+(?:at|go|gone|saved|stored|kept|located)", "find {x}"),
    (r"(?:which|what) folder (?:is|are|has|did i (?:put|save|keep))\s+(?P<x>.+?)(?:\s+in)?|i(?:'ve)? (?:lost|misplaced)\s+(?P<y>my\s+.+)", lambda m: f"find {m['x'] or m['y']}"),
    (r"(?:find|search for|look for|get|show me|open)\s+(?:me\s+)?(?:the |a |my )?(?:file|document|doc|folder)\s+(?:called|named|about|with)\s+(?P<x>.+)", "find {x}"),
    (r"(?:search|look|check|dig)\s+(?:through\s+|in\s+|inside\s+)?(?:my\s+|the\s+)?(?:files?|computer|pc|laptop|documents?|notes|folders?|desktop|downloads)\s+(?:and find\s+|for\s+)(?P<x>.+)", "find {x}"),
    (r"(?:where (?:did|do|have) i\s+(?:keep|kept|leave|left|store|stored|put|save|saved)|i (?:can'?t|cannot|couldn'?t) find|i'?m (?:looking|searching) for|i am looking for|help me find|do you know where|can'?t find)\s+(?P<x>.+?)(?:\s+(?:is|are))?", "find {x}"),
    (rf"(?:get|show|open|pull up|bring up|give|find|i need|need|do i have|have i got)\s+(?:up\s+)?(?:me\s+)?(?:my\s+|the\s+|any\s+|a\s+|that\s+)?(?P<x>\S.*?\b{_DOC}(?:\s+(?:from|about|on|for)\s+.+)?)", "find {x}"),
    (rf"find\s+(?P<x>(?:my\s+|the\s+)?\S.*?\b(?:notes?|resume|cv|essay|report|assignment|homework|slides|presentation|pdf))\s+(?:files?|document|doc)", "find {x}"),
]
_COMPILED = [(re.compile(rf"(?:{p})", re.I), out) for p, out in _RULES]

# Said to someone else just as easily, so they need "Hey Emerus" in front...
_STATEMENT = re.compile(
    r"^(?:i(?:'ve| have|'m| am)?\s+(?:already\s+)?(?:done|submitted|finished|completed|turned in|handed in|have to|need to|got to|gotta|must|should|"
    r"busy|free|back|available|looking|in|gonna|about to|bored|tired|sick)\b|i (?:keep forgetting|hate|always|might|will|lost|misplaced|need|want|don'?t (?:need|want|like))\b|"
    r"make sure|(?:not now|later|leave|no|nah|nope|focus|me|let me out|get me out)$|there'?s|we have|don'?t (?:bother|disturb) me$|leave me alone$|"
    r"(?:the |my )?\S.* (?:has|have|needs?) to be|(?:the |my )\S.* is (?:all )?(?:done|finished|complete|completed|submitted)$|"
    r"(?:it'?s|that'?s|this is) (?:so |really |a bit |a little |kinda |very |pretty )?loud$|(?:you|he|she|they|we|his|her|their) (?!can\b))", re.I)
# ...unless they name something that's Emerus's job.
_ITS_JOB = re.compile(
    r"\b(?:remind me|reminders?|alarms?|timer|wake (?:me )?up at|get up at|be up (?:at|by)|notifications?|pomodoro|pomo|island|lock(?:ing|ed)? in|unlock|"
    r"music|songs?|spotify|hear|listen to|in the mood for|dictat\w+|take notes?|something down|open|close|louder|quieter)\b", re.I)
_ABOUT_OTHERS = re.compile(r"^(?:you|he|she|they|we|his|her|their)\b", re.I)
# Things around the house: "find my keys", "put your shoes on", "turn off the fan".
_HOUSE = re.compile(
    r"\b(?:your|his|him|her|their|them|brother|sister|keys?|phone|wallet|purse|charger|remote|glasses|shoes|socks|jacket|shirt|mask|bag|seat|chair|bed|table|kettle|stove|oven|"
    r"lights?|lamp|fan|ac|tv|door|gate|fridge|outside|water|food|lunch|dinner|breakfast|room|house|game|football|cricket|guitar)(?:\s+(?:on|off|at|down|up|please|now))?$", re.I)


_APP_ONLY = r"(?:let me see|jump to|go on|go into|hop onto|head to|check|see|put on)"
_APP_SAFE = r"(?:run|launch|boot(?: up)?|load(?: up)?|fire up|start up|open up)"
_APP_MAYBE = r"(?:pull up|bring up|switch(?: over)? to|go to|go back to|take me to|hop on|get on|show me|show|turn on|switch on|i need to open|i need|i want|start|need|get me|get|use)"
_APP_CLOSE = r"(?:stop|end|terminate|turn off|switch off|shut off|get rid of|leave|get out of|force close|force quit|kill off)"


def _apps(t: str, known: Callable[[str], bool]) -> Optional[str]:
    """Opening and closing apps. Vague verbs count only with the name of a real app."""
    m = re.fullmatch(r"(?P<v>open|launch|start|run)\s+(?:the\s+|my\s+)?(?:app|application|program)\s+(?:called\s+|named\s+)?(?P<x>.+)", t, re.I)
    if m:
        return f"open {m['x']}"
    m = re.fullmatch(r"(?P<x>.+?)\s+(?:app\s+)?(?:(?P<o>kholo|khol do|open karo|open kar do|open please|open)|(?P<c>band karo|band kar do|close karo|close kar do|close please|close))", t, re.I)
    if m and known(m["x"]):
        return f"{'open' if m['o'] else 'close'} {m['x']}"
    m = re.fullmatch(rf"{_APP_ONLY}\s+(?:my\s+|the\s+)?(?P<x>.+?)(?:\s+(?:app|application|now|for a (?:sec|second|minute)))*", t, re.I) or \
        re.fullmatch(r"(?:bring|pull|get|put|fire|boot|start|load)\s+(?:my\s+|the\s+)?(?P<x>.+?)(?:\s+(?:app|application))?\s+(?:up|open|running|on(?: (?:the|my) screen)?)", t, re.I)
    if m and known(m["x"]) and not re.fullmatch(r"(?:put|get) spotify on", t, re.I):
        return f"open {m['x']}"
    m = re.fullmatch(r"(?:close|exit|quit|shut|kill|put away|end|turn|switch|i'?m done (?:with|using)|i am done (?:with|using)|done with|finished with|stop using|get out of|i don'?t need|i do not need)\s+"
                     r"(?:up\s+|down\s+|off\s+|out of\s+)?(?:the\s+|my\s+|that\s+|this\s+)?(?P<x>.+?)(?:\s+(?:app|application|window|tab|program|off|down|away|now|for me|any ?more))*", t, re.I)
    if m and known(m["x"]) and not re.fullmatch(r"(?:turn|switch) spotify(?: off)?", t, re.I) and (not re.match(r"turn|switch", t, re.I) or t.lower().endswith(" off")):
        return f"close {m['x']}"
    m = re.fullmatch(r"(?:open|launch|start)(?:\s+up)?\s+(?:the\s+|my\s+)?(?P<x>.+?)(?:\s+(?:app|application))?(?:\s+(?:for me|now|real quick|up))+", t, re.I)
    if m:
        return f"open {m['x']}"
    m = re.fullmatch(rf"(?P<v>{_APP_SAFE}|{_APP_MAYBE})\s+(?:the\s+|my\s+)?(?P<x>.+?)(?:\s+(?:app|application))?(?:\s+(?:open|up|running|for me|now))*", t, re.I)
    if m and (known(m["x"]) or (re.fullmatch(_APP_SAFE, m["v"], re.I) and len(m["x"].split()) <= 3 and not re.match(r"(?:a|an|some)\b", m["x"], re.I))):
        return f"open {m['x']}"
    m = re.fullmatch(r"(?:close|exit|quit|kill|shut|shut down|make|end)\s+(?:out\s+(?:of\s+)?|down\s+|off\s+)?(?:the\s+|my\s+)?(?P<x>.+?)(?:\s+(?:app|application))?(?:\s+(?:down|out|off|close|for me|now|completely))+", t, re.I) or \
        re.fullmatch(r"(?:close|exit|quit|shut)\s+(?:out of|out|down)\s+(?:the\s+|my\s+)?(?P<x>.+)", t, re.I)
    if m and (known(m["x"]) or not re.match(r"make|end", t, re.I)):
        return f"close {m['x']}"
    m = re.fullmatch(rf"{_APP_CLOSE}\s+(?:the\s+|my\s+)?(?P<x>.+?)(?:\s+(?:app|application))?(?:\s+(?:now|for me))?", t, re.I)
    if m and known(m["x"]) and not re.match(r"stop spotify", t, re.I):
        return f"close {m['x']}"
    return None


def _artist(t: str, is_artist: Callable[[str], bool]) -> Optional[str]:
    """"Give me some Drake", "Drake please": only when it really is an artist's name."""
    m = re.fullmatch(r"(?:give me|gimme|get|put|turn on|start|start up|begin|how about|what about|i want|i need|i'?m feeling|i'?m in a|drop|run|do|get me|let'?s have|let me get|some|a bit of|a little)\s+(?:some\s+|a bit of\s+|a little\s+)?(?P<x>.+?)(?:\s+(?:on|songs?|music|please|playing|going))*", t, re.I) or \
        re.fullmatch(r"(?:some\s+)?(?P<x>.+?)\s+(?:please|songs?|music)", t, re.I)
    if m and is_artist(m["x"]):
        return f"play {m['x']}"
    if len(t.split()) >= 2 and is_artist(t):
        return f"play {t}"
    return None


def reword(text: str, known_app: Callable[[str], bool] = lambda _n: False,
           is_artist: Callable[[str], bool] = lambda _n: False) -> Optional[str]:
    """The same request in the words rules.py knows, or None if there's nothing to change."""
    t = re.sub(r"\s+", " ", text.strip(" .!?,"))
    if not t:
        return None
    special = _apps(t, known_app) or _artist(t, is_artist)
    if special:
        return special
    for pattern, out in _COMPILED:
        m = pattern.fullmatch(t)
        if m:
            new = out(m) if callable(out) else re.sub(r"\{(\w+)\}", lambda g: m[g.group(1)] or "", out)
            if new:
                return re.sub(r"\s+", " ", new).strip()
    return None


# What it's called -> how rules.py starts and stops it. "" = there's nothing to stop.
_NAMES: list[tuple[str, str, str]] = [(rf"\b(?:{n})\b", on, off) for n, on, off in (
    (r"dictation(?: (?:pad|note ?pad))?|dictating|dictate|note ?pad for dictation", "start dictation", "stop dictation"),
    (r"pomodoros?(?: timer)?", "start a pomodoro", "stop the pomodoro"),
    (r"do not disturb|don'?t disturb|dnd", "turn on do not disturb", "turn off do not disturb"),
    (r"lock(?:ed)?[ -]?in|focus mode", "lock in", "unlock"),
    (r"(?:music |spotify )?island", "show the music island", "hide the music island"),
    (r"focus (?:stats|statistics|report)", "show my focus stats", ""),
    (r"screen ?shots?", "take a screenshot", ""),
    (r"(?:daily |morning )?brief(?:ing)?", "daily brief", ""),
    (r"calendar", "what's on my calendar", ""),
    (r"deadlines", "show my deadlines", ""),
    (r"reminders", "show my reminders", ""),
    (r"routines", "list my routines", ""))]
_OFF = {"off", "stop", "close", "end", "exit", "quit", "disable", "deactivate", "cancel", "hide", "out", "kill", "finish", "leave", "remove", "shut",
        "delete", "clear", "erase"}
_ON = set("open start launch show bring turn switch on enable activate put give get need want use run pull up take go into mode pad feature please the a an my "
          "me i i'd like can could you now to for in of page window thing begin do make have see pop load fire set let us let's just would check "
          "read tell list view look at grab again back".split())
_MAKE = (r"(?:(?:please|can you|could you|just|i|i'd|we|need|want|would|like|to|put|set|make|create|add|new|give|get|send|save|keep|leave|write|throw|drop|stick|pop|"
         r"start|schedule|place|note|have|turn|on|in|up|down|another|quick|one|me|us|a|an|the|my)\s+)*")
_A_REMINDER = re.compile(rf"(?:(?P<w>(?:(?:today|tonight|tomorrow|on \w+day|next \w+day|at|in|by)\b).*?)[,\s]+)?{_MAKE}(?:reminder|remind)\s+(?:me\s+)?(?P<x>.+)", re.I)
_AN_ALARM = re.compile(rf"{_MAKE}alarm\s+(?P<x>.+)", re.I)
_A_DEADLINE = re.compile(rf"{_MAKE}(?P<x>.+?)\s+as\s+(?:a\s+|my\s+)?deadline\s+(?:for|on|by)\s+(?P<w>.+)", re.I)


def by_name(text: str) -> Optional[str]:
    """What you want, going by the feature's name when no known wording fits: "get me that dictation pad".

    Every other word must be a plain "open"/"stop" kind of word, so talk about a feature
    ("the dictation was hard today") isn't a command."""
    t = re.sub(r"\s+", " ", text.strip(" .!?,"))
    m = _A_REMINDER.fullmatch(t)
    if m and (not m["w"] or WHEN_RE.search(m["w"])) and re.match(rf"(?:to|for|about|that|at|in|on|by|today|tonight|tomorrow|every)\b|{_W}", m["x"], re.I):
        return re.sub(r"\s+", " ", f"{_remind(m)} {m['w'] or ''}").strip()
    m = _AN_ALARM.fullmatch(t)
    if m and WHEN_RE.match("at " + re.sub(r"^(?:for|at)\s+", "", m["x"])):  # not "my alarm didn't ring today"
        return f"set an alarm for {re.sub(r'^(?:for|at)\s+', '', m['x'])}"
    m = _A_DEADLINE.fullmatch(t)
    if m and WHEN_RE.search("on " + m["w"]):
        return f"add deadline {m['x']} on {m['w']}"
    for name, on, off in _NAMES:
        m = re.search(name, t, re.I)
        if m:
            rest = re.findall(r"[a-z']+|\d+", (t[:m.start()] + " " + t[m.end():]).lower())
            if len(rest) > 7 or set(rest) - _ON - _OFF:
                return None
            return (off or None) if _OFF & set(rest) else on
    return None


_SONG = re.compile(r".*\b(?:play|put on|hear|listen to)\s+(?!your\b|me$|outside$|with\b|(?:a |the |some )?(?:game|football|cricket|guitar|kettle|mask|jacket)$)|put\s+(?!your\b|my\b|the\b|it\b|them\b).+\s+on$", re.I)


def names_a_file(text: str) -> bool:
    return re.search(rf"\b{_DOC}\b", text, re.I) is not None


def said_to_emerus(text: str) -> bool:
    """False for wordings that people also say to each other, so they need "Hey Emerus" first."""
    t = text.strip(" .!?,")
    if _HOUSE.search(t) and not _SONG.match(t) or _ABOUT_OTHERS.match(t) and not t.lower().startswith("you can"):
        return False
    return bool(_ITS_JOB.search(t)) or not _STATEMENT.search(t)

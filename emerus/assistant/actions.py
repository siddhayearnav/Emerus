"""The complete list of things Emerus is allowed to do.

Every action has a fixed name and validated arguments. Requests from the
speech parser or the language model are only *proposals*: application code
checks them here before anything happens. There is no action that runs shell
commands, scripts or code, and none can be added by the model. Websites are opened
in your own browser, from the fixed list in emerus/compose/sites.py.

Optional features add a few narrow exceptions you switch on yourself: the file
search can open a document it found inside your approved search folders (never
programs or scripts), file sorting can move loose files between your own folders
after you say yes (never delete or replace one, see emerus/assistant/tidy.py), and plugins you approved file by file run their own code
(see emerus/plugins.py).

The optional app launcher can open a program only if you added that exact
file to the approved list yourself; it never passes arguments. Playing a song
"on Spotify" goes through emerus/music/spotify.py, which can only open Spotify,
search for that song, press its play button, and use pause/next. Closing an app asks its windows
to close, like the X button; nothing is ever force-ended.

The optional app control (emerus/control) can click, type, scroll and read in the
app in front, only in apps you said yes to, and only from words you said: the
language model can't propose any of the screen_ actions.

Emails and messages (emerus/compose) are only sent after you say yes to that one, and
only your own words can start one.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any

# name -> allowed argument names
ALLOWED_ACTIONS: dict[str, set[str]] = {
    "create_reminder": {"text", "when_text", "repeat_text"},
    "move_item": {"target", "kind", "when_text", "shift_minutes", "sure"},  # "move the gym reminder to 7". Without the word reminder it isn't sure
    "followup_move": {"when_text", "shift_minutes"},  # "move that to 5pm", "an hour later"
    "followup_cancel": set(),  # "cancel it", right after making or hearing a reminder
    "snooze": {"minutes"},
    "run_routine": {"name"},
    "list_routines": set(),
    "make_routine": {"name", "said"},  # said: its steps, in your words. Saved only after your yes
    "find_files": {"query"},
    "sort_files": {"folder", "how"},  # "clean up my downloads"; shows the plan and waits for your yes
    "move_files": {"what", "folder", "to", "into"},  # "move the PDFs from downloads to documents"; the same
    "files_back": set(),  # undoes the last of those two
    "pomodoro_start": {"minutes", "rounds"},
    "pomodoro_stop": set(),
    "pomodoro_skip": set(),
    "pomodoro_status": set(),
    "focus_report": {"range"},
    "list_reminders": {"range"},
    "delete_reminder": {"target"},
    "add_deadline": {"title", "when_text"},
    "list_deadlines": {"range"},
    "delete_deadline": {"target"},
    "checklist_add": {"title", "sure"},
    "checklist_mark": {"target", "off", "sure"},  # off: uncheck it. sure: you named the checklist
    "checklist_rename": {"target", "title", "sure"},
    "checklist_remove": {"target", "sure"},  # asks first
    "checklist_read": {"what", "sure"},  # "left", "done" or "all"
    "daily_brief": set(),
    "calendar_list": {"range", "when_text"},  # needs a linked calendar
    "calendar_add": set(),  # only explains that Emerus can't: the link is read only
    "music_play": {"query", "service", "show", "playlist"},  # playlist: the query is the name of one. show: "open Spotify and ...", so bring up its window as well
    "music_pause": set(),
    "music_resume": set(),
    "music_stop": set(),
    "music_next": set(),
    "music_volume": {"direction"},
    "volume_set": {"level"},  # percent
    "music_previous": {"again"},  # again: this song from the start
    "screenshot": set(),  # one picture of the screen, saved on this computer
    "record_start": {"sound"},  # a video of the screen, saved on this computer until you stop it (see screen_recorder.py)
    "record_stop": set(),
    "record_sound": {"sound"},  # laptop sound or the microphone, during a recording: "+mic", "-laptop,-mic"
    "record_show": set(),  # opens the folder with the last recording
    "dogs": set(),  # easter egg: a few seconds of pictures and barking, see ui/dogs.py
    "teach_dogs": set(),  # you say the name a few times and Emerus learns the sound, see audio/ownvoice.py
    "island_hide": set(),  # the floating music player
    "island_show": set(),
    "open_app": {"name"},  # only apps on your approved list
    "close_app": {"name"},  # asks the app's windows to close, never forces it
    "screen_click": {"target", "kind", "nth", "number", "how"},  # these work in the app in front, see emerus/control
    "screen_type": {"text", "field", "mine"},
    "screen_key": {"key", "times"},
    "screen_scroll": {"direction", "amount"},
    "screen_read": {"what"},
    "screen_marks": {"off"},
    "screen_fill": set(),
    "screen_switch": {"name"},
    "open_site": {"site", "browser"},  # only the fixed addresses in compose/sites.py
    "site_search": {"site", "query", "browser"},
    "compose_mail": {"said"},  # starts a draft. Sending needs your yes, see compose/session.py
    "compose_message": {"app", "who", "text", "show"},
    "compose_resume": set(),
    "open_chat": {"app", "who"},  # only shows a WhatsApp chat or group
    "dnd_on": {"minutes", "until"},  # until: "6 pm"
    "dnd_off": set(),
    "lockin_on": {"minutes", "until"},
    "lockin_off": set(),
    "mode_status": {"mode"},  # "am I locked in?": an answer, never a switch
    "start_dictation": set(),
    "pause_listening": set(),
    "get_time": {"what"},  # "date", or the time
    "dismiss": set(),  # "never mind": put the popup away
    "help": set(),
    "chat": {"reply"},  # a short spoken answer; performs no action
    "unknown": set(),
}

FILE_PLACES = {"downloads", "desktop", "documents", "pictures", "videos", "music"}
LIST_RANGES = {"today", "tomorrow", "week", "all"}
VOLUME_DIRECTIONS = {"up", "down"}
SCREEN_KEYS = {"enter", "escape", "tab", "space", "backspace", "delete", "up", "down", "left", "right", "page up", "page down", "select all",
               "copy", "paste", "cut", "undo", "redo", "save", "new tab", "close tab", "reopen tab", "next tab", "previous tab", "refresh",
               "back", "forward", "zoom in", "zoom out"}
MAX_TYPED_CHARS = 1000
MAX_SAID_CHARS = 2000
OWN_WORDS = {"open_chat", "compose_mail", "compose_message", "compose_resume", "open_site", "site_search"}
MAX_REMINDER_CHARS = 200
MAX_QUERY_CHARS = 100
MAX_REPLY_CHARS = 300


class ValidationError(ValueError):
    """The proposed action or its arguments are not acceptable."""


@dataclass
class Intent:
    action: str
    args: dict[str, Any] = field(default_factory=dict)
    source: str = "rules"  # "rules" | "llm"


def clean_text(value: Any, max_len: int) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValidationError("expected text")
    # Drop control / format characters, collapse whitespace.
    s = "".join(ch for ch in value if unicodedata.category(ch)[0] != "C" or ch == " ")
    s = re.sub(r"\s+", " ", s).strip()
    if len(s) > max_len:
        raise ValidationError(f"text is too long (max {max_len} characters)")
    return s


def _int_in(value: Any, lo: int, hi: int, what: str) -> int:
    try:
        n = int(value)
    except (TypeError, ValueError):
        raise ValidationError(f"{what} must be a number")
    if not lo <= n <= hi:
        raise ValidationError(f"{what} is out of range")
    return n


def _screen_args(a: str, args: dict[str, Any]) -> dict[str, Any]:
    def one_of(k: str, allowed: set[str], default: str = "") -> None:
        args[k] = args.get(k) or default
        if args[k] not in allowed:
            raise ValidationError(f"unknown {k} {args[k]!r}")

    for k, most in (("target", 80), ("kind", 20), ("field", 60), ("mine", 60), ("name", 40), ("text", MAX_TYPED_CHARS)):
        if k in args:
            args[k] = clean_text(args[k], most)
    for k, lo, hi in (("number", 0, 999), ("nth", -1, 99), ("times", 1, 20)):
        if k in args:
            args[k] = _int_in(args[k], lo, hi, k)
    if a == "screen_click":
        one_of("how", {"", "double", "right"})
    elif a == "screen_key":
        one_of("key", SCREEN_KEYS)
        if args["key"] in ("enter", "delete", "cut", "close tab"):
            args["times"] = 1
    elif a == "screen_scroll":
        one_of("direction", {"up", "down", "left", "right"}, "down")
        one_of("amount", {"little", "page", "lot", "end"}, "page")
    elif a == "screen_read":
        one_of("what", {"summary", "selection", "page"}, "summary")
    return args


def validate(intent: Intent) -> Intent:
    """Return a cleaned copy of the intent, or raise ValidationError."""
    if not isinstance(intent.action, str) or intent.action not in ALLOWED_ACTIONS:
        raise ValidationError(f"action {intent.action!r} is not allowed")
    if not isinstance(intent.args, dict):
        raise ValidationError("arguments must be an object")
    if intent.action.startswith("screen_") and intent.source != "rules":
        raise ValidationError("only your own words can use other apps")
    if (intent.action in OWN_WORDS or intent.action.startswith(("record_", "checklist_"))) and intent.source != "rules":
        raise ValidationError("only your own words can do that")
    allowed = ALLOWED_ACTIONS[intent.action]
    args: dict[str, Any] = {}
    for k, v in intent.args.items():
        if k not in allowed:
            continue  # silently drop unknown arguments; never pass them on
        if v is None or v == "":
            continue
        args[k] = v

    a = intent.action
    if a.startswith("record_") and not re.fullmatch(r"[+-](?:laptop|mic)(?:,[+-](?:laptop|mic))?", args.get("sound", "+mic")):
        raise ValidationError("that isn't a sound I can record")
    if a == "create_reminder":
        if "text" in args:
            args["text"] = clean_text(args["text"], MAX_REMINDER_CHARS)
        if "when_text" in args:
            args["when_text"] = clean_text(args["when_text"], 100)
        if "repeat_text" in args:
            args["repeat_text"] = clean_text(args["repeat_text"], 100)
    elif a == "make_routine":
        for key, longest in (("name", 40), ("said", 600)):
            if key in args:
                args[key] = clean_text(args[key], longest)
    elif a in ("followup_move", "move_item"):
        if "target" in args:
            args["target"] = clean_text(args["target"], 100)
        if "when_text" in args:
            args["when_text"] = clean_text(args["when_text"], 100)
        if "shift_minutes" in args:
            args["shift_minutes"] = _int_in(args["shift_minutes"], -7 * 24 * 60, 7 * 24 * 60, "shift")
    elif a == "snooze":
        if "minutes" in args:
            args["minutes"] = _int_in(args["minutes"], 1, 24 * 60, "snooze")
    elif a == "run_routine":
        args["name"] = clean_text(args.get("name", ""), 40)
    elif a == "find_files":
        args["query"] = clean_text(args.get("query", ""), MAX_QUERY_CHARS)
    elif a in ("sort_files", "move_files"):
        for key in ("folder", "to"):
            if key in args:
                places = [p for p in clean_text(args[key], 80).lower().split(",") if p]
                if not set(places) <= FILE_PLACES or key == "to" and len(places) != 1:
                    raise ValidationError("that isn't one of your folders")
                args[key] = ",".join(places)
        if args.get("how") != "month":
            args.pop("how", None)
        for key in ("what", "into"):
            if key in args:
                args[key] = clean_text(args[key], MAX_QUERY_CHARS)
    elif a == "pomodoro_start":
        if "minutes" in args:
            args["minutes"] = _int_in(args["minutes"], 1, 180, "pomodoro length")
        if "rounds" in args:
            args["rounds"] = _int_in(args["rounds"], 1, 12, "rounds")
    elif a == "focus_report":
        r = str(args.get("range", "week")).lower()
        if r not in {"today", "week", "last_week"}:
            raise ValidationError(f"unknown range {r!r}")
        args["range"] = r
    elif a == "add_deadline":
        if "title" in args:
            args["title"] = clean_text(args["title"], MAX_REMINDER_CHARS)
        if "when_text" in args:
            args["when_text"] = clean_text(args["when_text"], 100)
    elif a.startswith("checklist_"):
        for key in ("title", "target"):
            if key in args:
                args[key] = clean_text(args[key], MAX_REMINDER_CHARS)
    elif a == "calendar_list":
        if "when_text" in args:
            args["when_text"] = clean_text(args["when_text"], 100)
        r = str(args.get("range", "today")).lower()
        if r not in LIST_RANGES | {"next"}:
            raise ValidationError(f"unknown range {r!r}")
        args["range"] = r
    elif a == "delete_deadline":
        if "target" in args:
            args["target"] = clean_text(args["target"], MAX_REMINDER_CHARS)
    elif a == "list_deadlines":
        r = str(args.get("range", "week")).lower()
        if r not in LIST_RANGES:
            raise ValidationError(f"unknown range {r!r}")
        args["range"] = r
    elif a == "list_reminders":
        r = str(args.get("range", "today")).lower()
        if r not in LIST_RANGES:
            raise ValidationError(f"unknown range {r!r}")
        args["range"] = r
    elif a == "delete_reminder":
        if "target" in args:
            args["target"] = clean_text(args["target"], MAX_REMINDER_CHARS)
    elif a == "music_play":
        if "query" in args:
            args["query"] = clean_text(args["query"], MAX_QUERY_CHARS)
        if args.get("service") != "spotify":
            args.pop("service", None)
        for flag in ("show", "playlist"):
            if args.get(flag) is not True:
                args.pop(flag, None)
    elif a == "get_time":
        if args.get("what") != "date":
            args.pop("what", None)
    elif a == "volume_set":
        args["level"] = _int_in(args.get("level"), 0, 100, "volume")
    elif a == "music_previous":
        if args.get("again") is not True:
            args.pop("again", None)
    elif a == "music_volume":
        d = str(args.get("direction", "")).lower()
        if d not in VOLUME_DIRECTIONS:
            raise ValidationError("volume direction must be up or down")
        args["direction"] = d
    elif a == "open_app":
        if "name" in args:
            args["name"] = clean_text(args["name"], 40)
    elif a == "close_app":
        if "name" in args:
            args["name"] = clean_text(args["name"], 80)
    elif a.startswith("screen_"):
        args = _screen_args(a, args)
    elif a in OWN_WORDS:
        from emerus.compose import sites, talk

        for key, most in (("said", MAX_SAID_CHARS), ("text", MAX_SAID_CHARS), ("query", MAX_QUERY_CHARS), ("who", 60), ("browser", 40)):
            if key in args:
                args[key] = clean_text(args[key], most)
        if a in ("open_site", "site_search") and args.get("site") not in (sites.SITES if a == "open_site" else sites.SEARCH):
            raise ValidationError("that website isn't on the list")
        if a in ("compose_message", "open_chat") and args.get("app") not in talk.APPS:
            raise ValidationError("that isn't an app for messages")
    elif a in ("dnd_on", "lockin_on"):
        if "minutes" in args:
            try:
                m = int(args["minutes"])
            except (TypeError, ValueError):
                raise ValidationError("minutes must be a number")
            if not 1 <= m <= 24 * 60:
                raise ValidationError("do not disturb can last from 1 minute to 24 hours")
            args["minutes"] = m
    elif a == "chat":
        args["reply"] = clean_text(args.get("reply", ""), MAX_REPLY_CHARS)
    return Intent(a, {k: v for k, v in args.items() if v not in ("", None)}, intent.source)


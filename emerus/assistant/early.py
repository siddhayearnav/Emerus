"""Commands that may start before you've finished your sentence.

Only ones that can be taken back at once: if "next" turns out to be "next Friday, remind me
to call mom", the song goes back and the reminder is made. Everything else waits for the end.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Callable, Optional

from emerus.assistant.actions import Intent, validate
from emerus.assistant import features, routines, wordings

if TYPE_CHECKING:
    from emerus.assistant.engine import Engine, Reply

MUSIC = {"music_pause", "music_resume", "music_stop", "music_next", "music_volume"}
SAFE = MUSIC | {"lockin_on", "dnd_on", "island_hide", "island_show"}
# What follows these is only for how long, so there's no need to wait for a pause after them.
GOES_ON = {"lockin_on", "dnd_on"}


@dataclass
class Early:
    intent: Intent
    text: str
    reply: "Reply"
    undo: Callable[[], Optional[str]]  # may return a follow-up for the app, such as "unlock"


def find(engine: "Engine", text: str) -> Optional[Intent]:
    """The safe command in `text`, or None if it isn't exactly one, or has nothing to do right now."""
    if not text or engine.has_pending:
        return None
    u = engine.understanding
    text = u.fix_transcript(text, engine.app_names())
    if routines.find(text, engine._routines()):
        return None
    own = u.own_command(text)
    if own is None and not wordings.said_to_emerus(text):
        return None  # "I need to focus" may be the start of anything
    steps = u.plan(own or text)
    if len(steps) != 1 or steps[0].action not in SAFE:
        return None
    a, get = steps[0].action, engine.setting
    if a in MUSIC:
        on = engine.music_is_on()
        if a == "music_resume" and on or a in ("music_pause", "music_stop", "music_next") and not on:
            return None
        if a == "music_stop" and engine.music is not None and engine.music.has_queue():
            return None  # this empties the list of songs, which can't be taken back
    if a == "lockin_on" and (not get("feature_lockin") or get("lockin_block_music") or features.lockin_active(get, engine.clock())):
        return None
    if a == "dnd_on" and not get("feature_dnd"):
        return None
    return validate(steps[0])


def start(engine: "Engine", intent: Intent, text: str) -> Early:
    a, now = intent.action, engine.clock()
    engine._did = []
    local = engine.music is not None and engine.music.is_playing()
    keep = {"lockin_on": ("lockin_until", "lockin_started", "pomodoro_owns_lockin"), "dnd_on": ("dnd_until",)}.get(a, ())
    before = {k: engine.setting(k) for k in keep}

    def undo() -> Optional[str]:
        for k, v in before.items():
            engine.set_setting(k, v)
        if a in ("music_pause", "music_stop"):
            engine._do_music_resume(Intent("music_resume"), now)
        elif a == "music_resume" and engine.music_is_on():
            engine._do_music_pause(Intent("music_pause"), now)
        elif a == "music_next":
            (engine.music if local else engine.spotify).previous()
        elif a == "music_volume":
            other = "down" if intent.args["direction"] == "up" else "up"
            engine._do_music_volume(Intent(a, {"direction": other}), now)
        return {"lockin_on": "unlock", "island_hide": "show_island", "island_show": "hide_island"}.get(a)

    return Early(intent, text, engine._dispatch(intent, now), undo)


def finish(engine: "Engine", text: str, early: Early) -> "Reply":
    """The whole sentence is in. Do only what's left of it, or take the early start back."""
    from emerus.assistant.engine import Reply

    now, a = engine.clock(), early.intent.action
    done = Reply(early.reply.text, speak=early.reply.speak)
    raw = engine._understand(engine.understanding.fix_transcript(text, engine.app_names()))
    steps = raw.args["_steps"] if raw.action == "_steps" else [raw]
    if steps[0].action == a and steps[0].args.get("direction") == early.intent.args.get("direction"):
        if a in GOES_ON and validate(steps[0]).args != early.intent.args:  # "... for 2 hours"
            again = engine._dispatch(validate(steps[0]), now)
            done = Reply(again.text, speak=again.speak)
        return engine._run_steps(steps[1:], now, first=done) if steps[1:] else done
    if raw.action in ("unknown", "_maybe") and len(text.split()) <= len(early.text.split()):
        return done  # as short, but it couldn't be made out
    after = early.undo()
    reply = engine.handle(text)
    reply.after = ",".join(x for x in (after, reply.after) if x) or None
    return reply

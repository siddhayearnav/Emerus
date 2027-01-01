"""Turns one request into one validated action and a spoken reply.

Pipeline: text -> rules (fast) or local LLM -> validate() -> clarify or execute.

Memory: the engine keeps at most ONE pending follow-up (e.g. "9 AM or 9 PM?")
in RAM, for 90 seconds, plus a pointer (just the id) to the reminder or
deadline you last made, moved or heard, for 5 minutes, so "move that to 5pm"
and "cancel it" work. There is no conversation history and nothing is
written to disk except what you asked for.
"""

from __future__ import annotations

import difflib
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Callable, Collection, Optional

from dataclasses import replace as dc_replace

from emerus import screen_sound
from emerus.assistant import rules
from emerus.assistant import apps as applist
from emerus.assistant.artists import key, sound
from emerus.assistant import capture, checklist, closeapp, dictation, dogs, features, filesearch, mend, myphrases, people, pomodoro, recurrence, routines, slang, tidy, wordings
from emerus.assistant.actions import Intent, ValidationError, validate
from emerus.assistant.llm import LLMUnavailable, OllamaClient
from emerus.assistant.understand import ACT_AT, ASK_AT, QUESTIONS, Understanding, intent_for
from emerus.assistant.timeparse import WHEN_RE, When, describe, parse_when, resolve, strip_when
from emerus.calendar import talk as calendar_talk
from emerus.calendar.events import CalendarError
from emerus.music.player import MusicPlayer
from emerus.music import spotify as spotify_app
from emerus.storage.db import Database, Reminder, now_local
from emerus.control import forms
from emerus.control.handlers import Control, ControlMixin
from emerus.compose import sites
from emerus.compose import talk as compose_talk
from emerus.compose.handlers import COMPOSE, ComposeMixin

log = logging.getLogger("emerus.engine")

PENDING_TTL = timedelta(seconds=90)
LAST_ITEM_TTL = timedelta(minutes=5)
MAX_FOLLOWUPS = 3

HELP_TEXT = (
    "I can set reminders, including repeating ones like every weekday at 8, tell you what reminders you have, "
    "move or cancel the one you just made, keep your daily checklist, and play, pause, skip or stop music from your music folder. "
    "Turn on more in the Emerus window under Features, like Pomodoro, routines and file search. "
    "For example, say: remind me to call Maya tomorrow at 9 AM."
)
NUM_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "first": 1, "second": 2, "third": 3,
             "fourth": 4, "fifth": 5, "top": 1, "last": -1}
CANT_DO = (
    "Sorry, I can't do that. I can only do the things listed in Emerus, like reminders, music "
    "and the features you've turned on. Say help for examples."
)
CANT_DO_ALOUD = "Sorry, I can't do that."


@dataclass
class Reply:
    text: str
    after: Optional[str] = None  # "pause" -> pause listening after speaking
    expects_answer: bool = False
    speak: Optional[str] = None  # what to say aloud; None = the text, "" = nothing (you can see or hear it happened)
    stop: bool = False  # it didn't work, so later steps that count on it mustn't run

    @property
    def aloud(self) -> str:
        return self.text if self.speak is None else self.speak


@dataclass
class Pending:
    intent: Intent
    missing: str
    when: When = field(default_factory=When)
    options: list = field(default_factory=list)
    tries: int = 0
    expires: datetime = field(default_factory=lambda: now_local() + PENDING_TTL)
    heard: str = ""  # for "Did you mean ...?": the words that weren't clear


# Requests that say too little without this argument: "remind me to call mom" may go on with a time.
_NEEDS = {"create_reminder": "when_text", "add_deadline": "when_text", "followup_move": "when_text", "chat": "reply",
          "run_routine": "name", "find_files": "query", "checklist_add": "title"}
# "No, I said lock in": the right words for what Emerus just got wrong.
_CORRECTION = re.compile(r"^\W*(?:(?:no|nope|nah|not that|wait|sorry)\W+)*(?:what )?i (?:said|meant|mean)(?: was)?(?: to)?\W+(?P<right>.+)$", re.I)
_FORGET_WORDS = re.compile(r"forget (?:what|everything|all|the words|the phrases|all the words)(?: that)? you(?:'ve| have)? (?:learned|learnt)(?: from me)?", re.I)
# Misheard words may be remembered for these only: they carry no words of yours, and nothing is deleted, closed or moved.
_LEARNABLE = {"lockin_on", "lockin_off", "dnd_on", "dnd_off", "pomodoro_start", "pomodoro_stop", "pomodoro_skip", "pomodoro_status", "focus_report",
              "music_pause", "music_resume", "music_stop", "music_next", "music_previous", "music_volume", "island_hide", "island_show",
              "list_reminders", "list_deadlines", "calendar_list", "checklist_read", "daily_brief", "get_time", "screenshot", "start_dictation", "pause_listening", "snooze"}
MAX_LEARNED = 40
MISSED_TTL = timedelta(minutes=1)
# What "no, I meant ..." may change right after you asked for it. Nothing here sends, deletes or closes anything.
_CHANGEABLE = {"open_app", "music_play", "site_search", "find_files", "lockin_on", "dnd_on", "volume_set", "create_reminder", "add_deadline", "calendar_list"}
AFTER_ALL_TTL = timedelta(seconds=30)
_UNFINISHED = re.compile(r"(?:^|\s)(?:and|then|also|to|the|a|an|for|at|by|of|with|from|my|some|no wait|i mean|i meant|or rather|play|open|close|launch|"
                         r"called|that|about|or|but|is|put|set|remind me|search|find|me an?|hey|um+|uh+)$")


class Engine(ControlMixin, ComposeMixin):
    def __init__(
        self,
        db: Database,
        music: Optional[MusicPlayer] = None,
        llm: Optional[OllamaClient] = None,
        clock: Callable[[], datetime] = now_local,
        setting: Callable[[str], object] = lambda _k: None,
        set_setting: Callable[[str, object], None] = lambda _k, _v: None,
        launcher: Callable[[applist.App], None] = applist.launch,
        plugins=None,  # emerus.plugins.PluginManager
        search: Optional[filesearch.SearchIndex] = None,
        opener: Callable[[str, bool], None] = filesearch.open_file,
        understanding: Optional[Understanding] = None,
        spotify: Optional[spotify_app.Spotify] = None,
        closer: Optional[closeapp.AppCloser] = None,
        files: Optional[tidy.FileSorter] = None,
        calendar=None,  # emerus.calendar.service.CalendarService
        control: Optional[Control] = None,
        composer=None,  # emerus.compose.session.Composer
        recording: Callable[[], bool] = lambda: False,  # is the screen being recorded?
        recorded: Callable[[], Collection[str]] = tuple,  # with "laptop" sound, "mic" sound, both or neither?
    ):
        self.db = db
        self.setting = setting  # read feature switches (deadlines, daily brief, ...)
        self.set_setting = set_setting  # only used for do-not-disturb on/off
        self.launcher = launcher
        self.music = music
        self.llm = llm
        self.llm_status = "Language model not configured. Using built-in phrases only."
        self.clock = clock
        self.plugins = plugins
        self.search = search
        self.opener = opener
        self._pending: Optional[Pending] = None
        self._last: Optional[tuple[str, int, datetime]] = None  # (kind, id, expires)
        self._files_at: Optional[datetime] = None  # when files were last moved, so "undo that" means those
        self._in_routine = False
        self._before: Optional[tuple[str, datetime]] = None  # your last request, in memory only, in case you say "no, I meant ..."
        self._missed: Optional[tuple[str, datetime]] = None  # words that meant nothing just now, in memory only, in case you correct them
        self.understanding = understanding or Understanding()
        self.understanding.locked_in = lambda: features.lockin_active(self.setting, self.clock())
        self.recording = self.understanding.recording = recording
        self.understanding.recorded = recorded
        self.understanding.on_checklist = self._names_task
        self.people = people.People()
        self.spotify = spotify
        self.closer = closer
        self.files = files
        self.calendar = calendar
        self.composer = composer  # emails and messages you dictate (optional)
        if composer is not None:
            composer.people = self.people
        self.understanding.installed = lambda name: bool(applist.match(name, applist.load(self.setting("approved_apps"))))
        self.control = control  # clicks and types in other apps (optional)
        self._queue: list[Intent] = []  # later steps of a request, waiting for an answer to an earlier one
        self._did: list[str] = []  # the actions the current request led to
        self.progress: Callable[[str], None] = lambda _text: None  # shown while something takes a moment

    # ------------------------------------------------------------------ entry
    def handle(self, text: str) -> Reply:
        self._did, self._opened = [], None
        text = (text or "").strip()
        if not text:
            return Reply("Sorry, I didn't catch that.")
        now = self.clock()
        if self._pending and self._pending.expires < now:
            self._pending = None
        said, text = text, self.understanding.fix_transcript(text, self.app_names())
        if _FORGET_WORDS.fullmatch(rules.normalize(text)):
            self.cancel_pending()
            self.set_setting("learned_words", {})
            return Reply("Okay, I forgot the words I learned from you.")
        right = self._correction(said)
        missed, self._missed = self._missed, None
        before, self._before = self._before, None
        if right:
            self.cancel_pending()
            reply = self._new_request(right, now)
            return self._learn(missed[0], right, reply) if missed and missed[1] >= now else reply
        if self._pending is None and (changed := self._after_all(text, before)) is not None:
            self._before = (changed[1], now + AFTER_ALL_TTL)
            return self._dispatch(validate(changed[0]), now)
        if self._pending:
            queued, self._queue = self._queue, []
            reply = self._continue(text, now)
            if self._pending is not None:
                self._queue = queued  # still waiting for the answer
            elif queued and not reply.stop and not re.match(r"Okay, (?:cancelled|I didn't)|Sorry", reply.text):
                return self._run_steps(queued, now, first=reply)
            return reply
        self._queue = []
        self._before = (text, now + AFTER_ALL_TTL)
        return self._new_request(text, now)

    def _after_all(self, text: str, before: Optional[tuple[str, datetime]]) -> Optional[tuple[Intent, str]]:
        """"No, I meant Spotify" right after "open Chrome": (what to do now, the whole request as you meant it)."""
        if before is None or before[1] < self.clock():
            return None
        old = self.understanding.plan(before[0])
        if len(old) != 1 or old[0].action not in _CHANGEABLE:
            return None
        whole = mend.after_all(rules.normalize(before[0]), rules.normalize(text), self.understanding.plan)
        new = self.understanding.plan(whole) if whole else []
        if len(new) != 1 or new[0].action != old[0].action or new[0].args == old[0].args:
            return None
        if new[0].action not in ("create_reminder", "add_deadline"):
            return new[0], whole
        same = {k: v for k, v in new[0].args.items() if k != "when_text"} == {k: v for k, v in old[0].args.items() if k != "when_text"}
        if not same or "repeat_text" in new[0].args or self._last_item(self.clock()) is None:
            return None  # only the time of the one just made can be changed
        return Intent("followup_move", {"when_text": new[0].args.get("when_text", "")}), whole

    # ------------------------------------------------- learning what it mishears
    def _correction(self, text: str) -> str:
        """"No, I said lock in" -> "lock in", if that means something."""
        m = _CORRECTION.match(rules.normalize(text))
        right = self.understanding.fix_transcript(m["right"], self.app_names()) if m else ""
        return right if right and self.understanding.plan(right) else ""

    def _learned(self) -> dict[str, str]:
        saved = self.setting("learned_words")
        return {k: v for k, v in saved.items() if isinstance(k, str) and isinstance(v, str)} if isinstance(saved, dict) else {}

    def _learnable(self, right: str) -> bool:
        steps = self.understanding.plan(right)
        return len(steps) == 1 and steps[0].action in _LEARNABLE and not re.search(r"\d", right)

    def _learn(self, heard: str, right: str, reply: Reply) -> Reply:
        """Next time `heard` means `right`. Only whole sentences that mean nothing else are remembered."""
        if not self._learnable(right) or not 1 <= len(heard.split()) <= 7 or len(heard) > 50 or self.understanding.plan(heard):
            return reply
        words = {**self._learned(), heard: myphrases.clean(right)}
        self.set_setting("learned_words", dict(list(words.items())[-MAX_LEARNED:]))
        note = "I'll remember that."
        return dc_replace(reply, text=f"{reply.text} {note}", speak=f"{reply.aloud} {note}".strip())

    @property
    def last_action(self) -> str:
        """The kind of thing the last request was, such as "music_play". Never what was said."""
        return "+".join(self._did) or "answer"

    def spotify_on(self) -> bool:
        return self.spotify is not None and self.spotify.supported and self.setting("feature_spotify") is not False

    def app_names(self) -> list[str]:
        names = [a.name for a in applist.load(self.setting("approved_apps"))]
        if self.spotify_on() and not any(n.lower() == "spotify" for n in names):
            names.append("Spotify")
        return names

    def _known_app(self, name: str) -> bool:
        name = self.understanding.fix_app_name(name, self.app_names())
        return self.understanding.is_app(name) or bool(applist.match(name, applist.load(self.setting("approved_apps"))))

    def speech_prompt(self) -> str:
        """Names the speech model should expect: your apps, routines and most common artists."""
        hint = self.understanding.prompt(self.app_names() + [r["name"] for r in self._routines()]
                                         + (self.composer.names() if self._compose_on() else []) + self._library_artists())
        p = self._pending
        return f"{self._names_hint(p is not None and p.missing == 'screen_box' and self.asks_a_name(p))} {hint}".strip()

    def dictation_hint(self) -> str:
        return self._names_hint(False)

    def pad_hint(self) -> str:
        """The dictation pad's own phrases too. Without them "scratch that" is often written as "crash that"."""
        return f"{self.dictation_hint()} {dictation.HINT}".strip()

    def _names_hint(self, asked: bool) -> str:
        """Names to spell your way: the ones you added, yours from the form details, and people you write to."""
        d = forms.clean(self.setting("my_details"))
        mail, chats = self.setting("mail_contacts"), self.setting("chat_names")
        written = [str(n).title() for n in mail] if isinstance(mail, dict) else []
        written += [n for n in map(str, chats.values()) if n.istitle() and any(map(self.people.listed, n.split()))] if isinstance(chats, dict) else []
        self.people.asked = asked
        self.people.set_own(people.clean([*(self.setting("my_names") or []), d.get("name") or d.get("first_name") or d.get("last_name") or "", *written]))
        return self.people.hint()

    def _library_artists(self) -> list[str]:
        return self.music.library.artists() if hasattr(getattr(self.music, "library", None), "artists") else []

    def _run_steps(self, steps: list[Intent], now: datetime, first: Optional[Reply] = None) -> Reply:
        """Do several actions in order. A question pauses the rest until it's answered."""
        said = [first.text] if first else []
        aloud = [first.aloud] if first else []
        afters = [first.after] if first and first.after else []
        for i, step in enumerate(steps):
            try:
                rep = self._dispatch(validate(step), now)
            except ValidationError as e:
                log.info("Rejected proposed action: %s", e)
                rep = Reply(CANT_DO, speak=CANT_DO_ALOUD)
            said.append(rep.text)
            aloud.append(rep.aloud)
            if rep.after:
                afters.append(rep.after)
            if self._pending is not None:
                self._queue = steps[i + 1:]
                break
            if rep.stop:
                break
        return Reply(" ".join(said), after=",".join(afters) or None, expects_answer=self._pending is not None,
                     speak=" ".join(a for a in aloud if a))

    def music_is_on(self) -> bool:
        if self.music is not None and self.music.is_playing():
            return True
        return self.spotify_on() and bool(self.spotify.now_playing())

    def knows(self, text: str) -> bool:
        """Do these words already mean something, going by the built-in phrases and yours?"""
        if self._pending is not None:
            return True
        text = self.understanding.fix_transcript(text, self.app_names())
        return bool(self.understanding.own_command(text) or routines.find(text, self._routines()) or self.understanding.plan(text)
                    or self._plugin_match(rules.normalize(text) or text) or self.understanding.tail_command(text, self.app_names()))

    def is_request(self, text: str, strict: bool = False, asked: bool = False) -> bool:
        """Is this meant for Emerus? Used when no wake phrase was said, so other talk is ignored.

        `strict` is for when music is playing: a guess isn't enough, because lyrics get heard too.
        `asked` is for right after "How can I help you?", when you're surely talking to Emerus."""
        if self._pending is not None:
            return True
        text = self.understanding.fix_transcript(text, self.app_names())
        if _FORGET_WORDS.fullmatch(rules.normalize(text)):
            return True
        if self.understanding.own_command(text) or routines.find(text, self._routines()):
            return True
        if self._after_all(text, self._before) is not None:
            return True
        steps = self.understanding.plan(text)
        if any(x.action.startswith("screen_") and x.action != "screen_switch" for x in steps):
            theirs = not asked and any(x.action == "screen_fill" or "mine" in x.args for x in steps) and slang.to_someone_else(rules.normalize(text))
            return self.control_on() and not strict and not theirs
        if self._missed and self._missed[1] >= self.clock() and self._correction(text):
            return True
        if asked and not steps and dogs.meant(rules.normalize(text)):
            return True
        if len(steps) == 1 and steps[0].action.startswith("record_"):
            return asked or self.recording() or capture.names_the_screen(text)  # "record this" may be for a friend with a phone
        if not asked and (not wordings.said_to_emerus(text) or slang.to_someone_else(rules.normalize(text))):
            only = steps[0] if len(steps) == 1 else Intent("none")
            query = only.args.get("query", "")
            sure = (only.action == "music_play" and self.understanding.artists.exactly(query)  # "I want Drake"
                    or only.action in ("open_app", "close_app") and self.understanding.is_app(only.args.get("name", ""))
                    or only.action == "find_files" and wordings.names_a_file(query)
                    or only.action in ("compose_mail", "compose_resume", "open_site", "site_search")
                    or only.action in ("compose_message", "open_chat") and re.search(r"\bwhats ?app|instagram|telegram|discord|snapchat", text, re.I))
            if not sure:
                return False  # "I finished the essay" is probably said to someone else
        if self.understanding.better_than_open(steps, text, self.app_names()):
            return True
        if len(steps) == 1 and steps[0].action == "open_app":
            name = self.understanding.fix_app_name(steps[0].args.get("name", ""), self.app_names())
            return bool(applist.match(name, applist.load(self.setting("approved_apps")))) or name.lower() == "spotify"
        if len(steps) == 1 and steps[0].action == "close_app":  # not "get out of here"
            name = steps[0].args.get("name", "")
            return self.understanding.is_app(name) or self.closer is not None and self.closer.supported and self.closer.is_open(name)
        if len(steps) == 1 and steps[0].action.startswith("checklist_") and not steps[0].args.get("sure"):  # "uncheck that box over there"
            return bool(checklist.find(steps[0].args.get("target", ""), self.db.checklist(self.clock().date())))
        if len(steps) == 1 and steps[0].action == "move_item" and not steps[0].args.get("sure"):  # "move the table to five"
            return bool(self._items_called(steps[0].args.get("target", ""), "", self.clock()))
        if len(steps) == 1 and steps[0].action == "followup_move" and "shift_minutes" not in steps[0].args \
                and not re.search(rf"\d|{WHEN_RE.pattern}|\b(?:later|earlier|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)\b",
                                  steps[0].args.get("when_text", ""), re.I):
            return False  # "put it on the table"
        if len(steps) == 1 and steps[0].action == "chat":  # "hello" may be for someone else in the room
            return asked
        if steps or self._plugin_match(rules.normalize(text) or text) is not None:
            return True
        if self.understanding.tail_command(text, self.app_names()):
            return not strict
        label, sure = self.understanding.guess(text)
        return bool(label) and sure >= (0.75 if strict else 0.7)

    def ends_recording(self, text: str) -> bool:
        """"Stop the recording" while the screen is being recorded. That's clear enough without "Hey Emerus",
        and in the dictation pad. Just "stop" isn't."""
        if not self.recording() or not re.search(r"\brec(?:ord\w*)?\b", text, re.I):
            return False
        return [x.action for x in self.understanding.plan(self.understanding.fix_transcript(text, self.app_names()))] == ["record_stop"]

    def nearly_request(self, text: str) -> bool:
        """Not a clear request, but probably a misheard one, so worth a "Did you mean ...?" while the popup shows."""
        text = self.understanding.fix_transcript(text, self.app_names())
        if self._learned().get(myphrases.clean(rules.normalize(text))):
            return True
        return wordings.said_to_emerus(text) and self.understanding.might_mean(text, sure=True) is not None

    def sounds_finished(self, text: str) -> Optional[bool]:
        """Is this a whole request? True: act now. False: it stops mid-sentence. None: can't tell.

        Lets the pipeline answer sooner after "open Spotify" and wait longer after "remind me to"."""
        words = re.sub(r"[^\w' ]+$", "", text.strip().lower())
        if not words:
            return None
        if _UNFINISHED.search(words):
            return False
        if self._pending is not None:
            return True if rules.YES_WORDS.match(words) or rules.CANCEL_WORDS.match(words) else None
        text = self.understanding.fix_transcript(text, self.app_names())
        if self.understanding.own_command(text) or routines.find(text, self._routines()):
            return True
        steps = self.understanding.plan(text)
        if any(s.action == "make_routine" or s.action == "screen_type" and "mine" not in s.args for s in steps):
            return None  # there may be more words to type
        if any(s.action in COMPOSE for s in steps):
            mail = next((compose_talk.mail(s.args.get("said", "")) for s in steps if s.action == "compose_mail"), None)
            return False if mail is not None and mail.to and mail.subject is None and not mail.body else None  # "... with Sam as cc, the subject is ..."
        whole = steps and all(s.action not in _NEEDS or s.args.get(_NEEDS[s.action]) for s in steps)
        return True if whole else None

    def cancel_pending(self) -> None:
        self._pending = None
        self._queue = []

    @property
    def has_pending(self) -> bool:
        return self._pending is not None

    # ------------------------------------------------- "that" for follow-ups
    def remember(self, kind: str, item_id: int) -> None:
        """Note the reminder/deadline the user just made or heard (id only, in RAM)."""
        self._last = (kind, item_id, self.clock() + LAST_ITEM_TTL)
        self._files_at = None

    def note_fired(self, reminder: Reminder) -> None:
        self.remember("reminder", reminder.id)

    def _last_item(self, now: datetime):
        if not self._last or self._last[2] < now:
            self._last = None
            return None
        kind, iid, _ = self._last
        obj = self.db.get_reminder(iid) if kind == "reminder" else self.db.get_deadline(iid)
        if obj is None:
            self._last = None
            return None
        return kind, obj

    def _routines(self) -> list[dict]:
        return routines.load(self.setting("routines")) if self.setting("feature_routines") else []

    def _plugin_match(self, text: str):
        if self.plugins is None:
            return None
        try:
            return self.plugins.match(text)
        except Exception as e:  # a broken plugin must never break Emerus
            log.warning("Plugin matching failed: %s", e)
            return None

    def _understand(self, text: str) -> Intent:
        r = routines.find(text, self._routines())
        if r is not None:
            return Intent("run_routine", {"name": r["name"]})
        own = self.understanding.own_command(text)
        if own is not None:
            steps = self.understanding.plan(own)
            if steps:
                return steps[0] if len(steps) == 1 else Intent("_steps", {"_steps": steps})
            log.warning("A phrase in my_commands.json asks for something Emerus doesn't know.")
        right = self._learned().get(myphrases.clean(rules.normalize(text)))
        if right and self._learnable(right):
            return self.understanding.plan(right)[0]
        steps = self.understanding.plan(text)
        better = self.understanding.better_than_open(steps, text, self.app_names())
        if better is not None:
            return intent_for(better[0]) if better[1] >= ACT_AT else Intent("_maybe", {"_label": better[0]})
        if len(steps) == 1 and steps[0].action == "open_app" and not self._known_app(steps[0].args.get("name", "")):  # "start up a motor row"
            meant = self.understanding.sounds_like(text)
            steps = self.understanding.plan(meant) if meant else steps
            if not meant and (perhaps := self.understanding.might_mean(text)):  # "start vacation"
                return Intent("_maybe", {"_meant": perhaps})
        if steps:
            return steps[0] if len(steps) == 1 else Intent("_steps", {"_steps": steps})
        pm = self._plugin_match(rules.normalize(text) or text)
        if pm is not None:
            return Intent("_plugin", {"_match": pm, "_text": rules.normalize(text) or text})
        steps = self.understanding.tail_command(text, self.app_names())
        if steps:
            return steps[0] if len(steps) == 1 else Intent("_steps", {"_steps": steps})
        meant = self.understanding.mine.rhymes(text)  # "Hey Emerus, walk", when "lock" is your phrase
        if meant:
            return self.understanding.plan(meant)[0]
        if dogs.meant(rules.normalize(text)):
            return Intent("dogs")
        meant = self.understanding.sounds_like(text)
        if meant:
            return self.understanding.plan(meant)[0]
        label, sure = self.understanding.guess(text)
        if label and sure >= ACT_AT:
            return intent_for(label)
        meant = self.understanding.might_mean(text)
        if meant:
            return Intent("_maybe", {"_meant": meant})
        if self.llm is None:
            return Intent("_maybe", {"_label": label}) if label and sure >= ASK_AT else Intent("unknown")
        try:
            return self.llm.parse_intent(rules.normalize(text) or text)
        except LLMUnavailable as e:
            log.warning("LLM unavailable: %s", e)
            self.llm_status = str(e)
            return Intent("unknown", {"_llm_error": True})

    def _new_request(self, text: str, now: datetime) -> Reply:
        raw = self._understand(text)
        if raw.action == "_steps":
            return self._run_steps(raw.args["_steps"], now)
        heard = myphrases.clean(rules.normalize(text))
        if raw.action in ("_maybe", "unknown") and heard:
            self._missed = (heard, self.clock() + MISSED_TTL)
        if raw.action == "_maybe" and "_meant" in raw.args:
            meant = raw.args["_meant"]
            return self._ask(Pending(self.understanding.plan(meant)[0], "confirm_guess", options=[meant], heard=heard), f"Did you mean “{meant}”?")
        if raw.action == "_maybe":
            label = raw.args["_label"]
            return self._ask(Pending(intent_for(label), "confirm_guess"), f"Did you want me to {QUESTIONS[label]}?")
        if raw.action == "_plugin":
            info, m = raw.args["_match"]
            return Reply(self.plugins.run(info, raw.args["_text"], m))
        llm_error = raw.args.pop("_llm_error", False) if isinstance(raw.args, dict) else False
        try:
            intent = validate(raw)
        except ValidationError as e:
            log.info("Rejected proposed action: %s", e)
            return Reply(CANT_DO, speak=CANT_DO_ALOUD)
        if intent.source == "llm" and intent.action in ("create_reminder", "add_deadline", "followup_move", "calendar_list"):
            # Never trust model-made times: take time words from what the user actually said.
            norm = rules.normalize(text)
            spans = [m.group(0) for m in WHEN_RE.finditer(norm)]
            intent.args["when_text"] = " ".join(spans)
            intent.args.pop("shift_minutes", None)
            if intent.action == "create_reminder":
                rep = recurrence.REPEAT_RE.search(norm)
                if rep:
                    intent.args["repeat_text"] = rep.group(0)
                else:
                    intent.args.pop("repeat_text", None)
            if intent.action == "followup_move":
                sh = rules._shift(norm)
                if sh is not None:
                    intent.args = {"shift_minutes": sh}
        if intent.action == "unknown" and llm_error:
            return Reply(
                "I couldn't understand that with my built-in phrases, and the local language model "
                "isn't available. Try: remind me to ..., play ..., or what reminders do I have today."
            )
        return self._dispatch(intent, now)

    # -------------------------------------------------------------- dispatch
    def _dispatch(self, intent: Intent, now: datetime) -> Reply:
        a = intent.action
        self._did.append(a)
        handler = getattr(self, f"_do_{a}", None)
        if handler is None:
            return Reply(CANT_DO, speak=CANT_DO_ALOUD)
        return handler(intent, now)

    def _ask(self, pending: Pending, question: str) -> Reply:
        pending.expires = self.clock() + PENDING_TTL
        self._pending = pending
        return Reply(question, expects_answer=True)

    # -------------------------------------------------------------- reminders
    def _do_create_reminder(self, intent: Intent, now: datetime, when: Optional[When] = None) -> Reply:
        text = intent.args.get("text", "").strip()
        if when is None:
            when = parse_when(intent.args.get("when_text", ""), now)
        if not text:
            return self._ask(Pending(intent, "text", when), "What should I remind you about?")
        rule = recurrence.parse_rule(intent.args.get("repeat_text", ""), now)
        if rule:
            return self._create_repeating(intent, text, rule, when, now)
        res = resolve(when, now)
        if res.dt is None and res.missing == "day" and text.startswith("Alarm"):
            res = resolve(dc_replace(when, day=now.date() + timedelta(days=1)), now)  # "an alarm for 6 am", said at 9 pm
        if res.dt is None:
            return self._ask(Pending(intent, res.missing or "time", res.when), res.question or "When?")
        if res.dt - now > timedelta(days=366 * 2):
            return self._ask(Pending(intent, "past", When()), "That's more than two years away. When should I remind you?")
        r = self.db.add_reminder(text, res.dt)
        self._pending = None
        self.remember("reminder", r.id)
        if r.text == "Alarm: timer" and when.delta:
            m = re.search(r"\d+(?:\.\d+)? \w+?(?=s?$)", intent.args.get("when_text", ""))
            return Reply(f"Timer set for {m.group(0)}{'' if m.group(0).startswith('1 ') else 's'}." if m else "Timer set.")
        if r.text.startswith("Alarm"):
            return Reply(f"Alarm set for {describe(r.due_at, now)}.")
        return Reply(f"Okay. I'll remind you to {self._subject(r.text)} {describe(r.due_at, now)}.")

    def _create_repeating(self, intent: Intent, text: str, rule: str, when: When, now: datetime) -> Reply:
        every = recurrence.describe_rule(rule)
        if when.hour is None:
            return self._ask(Pending(intent, "time", dc_replace(when, day=None)), f"What time, {every}?")
        hour, minute = when.hour, when.minute or 0
        if 1 <= hour <= 12:
            if when.meridiem is None:
                return self._ask(Pending(intent, "ampm", dc_replace(when, day=None)),
                                 f"{hour}{f':{minute:02d}' if minute else ''} AM or PM?")
            hour = (hour % 12) + (12 if when.meridiem == "pm" else 0)
        from datetime import time as dtime

        first = recurrence.next_occurrence(rule, dtime(hour, minute), now)
        if first is None:
            return Reply("Sorry, I couldn't work out when that repeats.")
        r = self.db.add_reminder(text, first, repeat=rule)
        self._pending = None
        self.remember("reminder", r.id)
        t = first.strftime("%I:%M %p").lstrip("0")
        if r.text.startswith("Alarm"):
            return Reply(f"Alarm set for {t} {every}, starting {describe(first, now).rsplit(' at ', 1)[0]}.")
        return Reply(f"Okay. I'll remind you to {self._subject(r.text)} {every} at {t}, "
                     f"starting {describe(first, now).rsplit(' at ', 1)[0]}.")
    @staticmethod
    def _subject(text: str) -> str:
        return re.sub(r"^(?:to\s+)", "", text, flags=re.I)

    def _range(self, rng: str, now: datetime) -> tuple[datetime, datetime, str]:
        start_today = now.replace(hour=0, minute=0, second=0, microsecond=0)
        if rng == "today":
            return now - timedelta(minutes=1), start_today + timedelta(days=1), "today"
        if rng == "tomorrow":
            s = start_today + timedelta(days=1)
            return s, s + timedelta(days=1), "tomorrow"
        if rng == "week":
            return now - timedelta(minutes=1), start_today + timedelta(days=7), "in the next 7 days"
        return now - timedelta(days=3650), now + timedelta(days=3650), "in total"

    def _do_list_reminders(self, intent: Intent, now: datetime) -> Reply:
        start, end, label = self._range(intent.args.get("range", "today"), now)
        items = self.db.reminders_between(start, end)
        if not items:
            return Reply(f"You have no reminders {label}.")
        parts = [f"{self._subject(r.text)} {describe(r.due_at, now)}"
                 + (f" (repeats {recurrence.describe_rule(r.repeat)})" if r.repeat else "") for r in items[:8]]
        more = f", and {len(items) - 8} more" if len(items) > 8 else ""
        noun = "reminder" if len(items) == 1 else "reminders"
        return Reply(f"You have {len(items)} {noun} {label}: " + "; ".join(parts) + more + ".")

    def _match_reminders(self, target: str) -> list[Reminder]:
        words = [w for w in re.findall(r"[a-z0-9']+", target.lower()) if w not in {"the", "a", "my", "to", "about", "reminder"}]
        if not words:
            return []
        out = []
        for r in self.db.pending_reminders():
            hay = r.text.lower()
            if all(re.search(rf"\b{re.escape(w)}", hay) for w in words):
                out.append(r)
        return out

    def _do_delete_reminder(self, intent: Intent, now: datetime) -> Reply:
        target = intent.args.get("target", "")
        if not target:
            return self._ask(Pending(intent, "delete_target"), "Which reminder should I delete?")
        if target.lower() == "all":
            n = len(self.db.pending_reminders())
            if n == 0:
                return Reply("You don't have any reminders.")
            return self._ask(
                Pending(intent, "confirm_delete", options=self.db.pending_reminders()),
                f"Delete all {n} reminders? Say yes to confirm.",
            )
        matches = self._match_reminders(target)
        if not matches:
            return Reply(f"I couldn't find a reminder about {target}.")
        if len(matches) == 1:
            r = matches[0]
            return self._ask(
                Pending(intent, "confirm_delete", options=[r]),
                f"Delete the reminder to {self._subject(r.text)} {describe(r.due_at, now)}? Say yes to confirm.",
            )
        listing = "; ".join(f"{i + 1}: {self._subject(r.text)} {describe(r.due_at, now)}" for i, r in enumerate(matches[:5]))
        return self._ask(Pending(intent, "choose_delete", options=matches[:5]), f"I found several. Which one? {listing}.")

    # -------------------------------------------------- deadlines (optional)
    def _deadlines_off(self) -> Optional[Reply]:
        if not self.setting("feature_deadlines"):
            return Reply("The deadline tracker is turned off. You can turn it on in the Emerus window, under Features.")
        return None

    def _do_add_deadline(self, intent: Intent, now: datetime, when: Optional[When] = None) -> Reply:
        if (off := self._deadlines_off()) is not None:
            return off
        title = intent.args.get("title", "").strip()
        if when is None:
            when = parse_when(intent.args.get("when_text", ""), now)
        if not title:
            return self._ask(Pending(intent, "title", when), "What's the deadline for?")
        res = resolve(when, now)
        if res.dt is None:
            q = res.question or "When is it due?"
            if res.missing == "time":
                q = q.replace("What time", "What time is it due").replace("When should I remind you?", "When is it due?")
            return self._ask(Pending(intent, res.missing or "time", res.when), q)
        if res.dt - now > timedelta(days=366 * 2):
            return self._ask(Pending(intent, "past", When()), "That's more than two years away. When is it due?")
        labels = list(self.setting("deadline_alerts") or [])
        d = self.db.add_deadline(title, res.dt, features.initial_alerts_sent(res.dt, now, labels))
        self._pending = None
        self.remember("deadline", d.id)
        upcoming = [features.ALERT_LABELS[lb] for lb in labels if lb in features.ALERT_LABELS and lb not in d.alerts_sent]
        alerts = f" I'll remind you {', '.join(upcoming)} before." if upcoming else ""
        return Reply(f"Got it: {d.title}, due {describe(d.due_at, now)}.{alerts}")

    def _do_list_deadlines(self, intent: Intent, now: datetime) -> Reply:
        if (off := self._deadlines_off()) is not None:
            return off
        rng = intent.args.get("range", "week")
        start, end, label = self._range(rng, now)
        items = [d for d in self.db.pending_deadlines() if start <= d.due_at < end]
        if not items:
            return Reply(f"No deadlines {label}.")
        parts = [f"{d.title}, {describe(d.due_at, now)}" for d in items[:8]]
        noun = "deadline" if len(items) == 1 else "deadlines"
        return Reply(f"You have {len(items)} {noun} {label}: " + "; ".join(parts) + ".")

    def _do_delete_deadline(self, intent: Intent, now: datetime) -> Reply:
        if (off := self._deadlines_off()) is not None:
            return off
        target = intent.args.get("target", "")
        if not target:
            return self._ask(Pending(intent, "delete_target"), "Which deadline should I delete?")
        pending = self.db.pending_deadlines()
        if target.lower() == "all":
            if not pending:
                return Reply("You don't have any deadlines.")
            return self._ask(Pending(intent, "confirm_delete", options=pending),
                             f"Delete all {len(pending)} deadlines? Say yes to confirm.")
        words = [w for w in re.findall(r"[a-z0-9']+", target.lower()) if w not in {"the", "a", "my", "for", "deadline"}]
        matches = [d for d in pending if words and all(re.search(rf"\b{re.escape(w)}", d.title.lower()) for w in words)]
        if not matches:
            return Reply(f"I couldn't find a deadline for {target}.")
        if len(matches) == 1:
            d = matches[0]
            return self._ask(Pending(intent, "confirm_delete", options=[d]),
                             f"Delete the deadline for {d.title}, {describe(d.due_at, now)}? Say yes to confirm.")
        listing = "; ".join(f"{i + 1}: {d.title}, {describe(d.due_at, now)}" for i, d in enumerate(matches[:5]))
        return self._ask(Pending(intent, "choose_delete", options=matches[:5]), f"I found several. Which one? {listing}.")

    # ------------------------------------------------------- daily checklist
    def _names_task(self, target: str, surely: bool = False) -> bool:
        """"Mark gym as done" can also be about a deadline. It's about the checklist if there is such a task, or no deadline tracker."""
        tasks = self.db.checklist(self.clock().date())
        return bool(checklist.find(target, tasks)) or not surely and bool(tasks) and not self.setting("feature_deadlines")

    def _do_checklist_add(self, intent: Intent, now: datetime) -> Reply:
        title = intent.args.get("title", "")
        if not title:
            return self._ask(Pending(intent, "checklist_title"), "What should I add to your checklist?")
        if self.db.add_checklist_task(title) is None:
            return Reply(f"{title} is already on your checklist.")
        return Reply(f"Added {title} to your checklist.")

    def _do_checklist_read(self, intent: Intent, now: datetime) -> Reply:
        tasks = self.db.checklist(now.date())
        if not tasks:
            return Reply("Your checklist is empty. Say: add a task to my checklist.")
        n, total, _ = checklist.progress(tasks)
        left = [t.title for t in tasks if not t.done]
        if not left:
            return Reply(f"You've done everything on your checklist today, {n} of {total}.")
        if intent.args.get("what") == "done":
            return Reply(f"You've completed {n} of {total} tasks today.")
        names = "; ".join(left[:8]) + (f", and {len(left) - 8} more" if len(left) > 8 else "") + "."
        if intent.args.get("what") == "left":
            return Reply(f"You have {len(left)} task{'' if len(left) == 1 else 's'} left: {names}")
        return Reply(f"You've completed {n} of {total} tasks today. Still to do: {names}")

    def _checklist_task(self, intent: Intent, now: datetime) -> Reply:
        """Finds the task you named, and asks which one if several fit."""
        tasks, target = self.db.checklist(now.date()), intent.args.get("target", "")
        if not tasks:
            return Reply("Your checklist is empty. Say: add a task to my checklist.")
        found = checklist.find(target, tasks)
        if not found:
            return Reply(f"I couldn't find {target} on your checklist.")
        if len(found) == 1:
            return self._this_task(found[0], intent, now)
        listing = "; ".join(f"{i + 1}: {t.title}" for i, t in enumerate(found[:5]))
        return self._ask(Pending(intent, "checklist_which", options=found[:5]), f"I found several. Which one? {listing}.")

    _do_checklist_mark = _do_checklist_remove = _do_checklist_rename = _checklist_task

    def _this_task(self, task, intent: Intent, now: datetime) -> Reply:
        if intent.action == "checklist_remove":
            return self._ask(Pending(intent, "confirm_delete", options=[task]), f"Remove {task.title} from your checklist? Say yes to confirm.")
        self._pending = None
        if intent.action == "checklist_rename":
            title = intent.args["title"]
            if not self.db.rename_checklist_task(task.id, title):
                return Reply(f"{title} is already on your checklist.")
            return Reply(f"Renamed {task.title} to {title}.")
        on = not intent.args.get("off")
        if task.done == on:
            return Reply(f"{task.title} is already checked off. To undo it, say: mark {task.title} as not done." if on else f"{task.title} is already unchecked.")
        self.db.set_checklist_done(task.id, now.date(), on)
        if not on:
            return Reply(f"Unchecked {task.title}.")
        left = sum(not t.done for t in self.db.checklist(now.date()))
        return Reply(f"Checked off {task.title}. " + (f"{left} left." if left else "That's everything for today!"))

    def _continue_checklist(self, p: Pending, text: str, norm: str, now: datetime) -> Reply:
        if (new := rules.match(text)) is not None and (p.missing == "checklist_which" or new.action.startswith("checklist_")):
            self._pending = None
            return self._new_request(text, now)
        if p.missing == "checklist_title":  # anything else is the task, "play guitar" too
            self._pending = None
            return self._dispatch(validate(Intent(p.intent.action, {**p.intent.args, "title": checklist.tidy_title(norm)})), now)
        m = re.fullmatch(rf"(?:(?:the|number|task)\s+)*(\d|{'|'.join(NUM_WORDS)})(?:\s+one)?", norm.lower())
        i = (int(m[1]) if m[1].isdigit() else NUM_WORDS[m[1]]) if m else 0
        i = len(p.options) if i == -1 else i
        found = [p.options[i - 1]] if 1 <= i <= len(p.options) else checklist.find(norm, p.options)
        if len(found) == 1:
            return self._this_task(found[0], p.intent, now)
        p.tries += 1
        if p.tries > MAX_FOLLOWUPS:
            self._pending = None
            return Reply("Sorry, I still couldn't work that out, so I didn't change anything.")
        return self._ask(p, f"Please say a number from 1 to {len(p.options)}, or say cancel.")

    # ------------------------------------------------- daily brief (optional)
    def _do_daily_brief(self, intent: Intent, now: datetime) -> Reply:
        if not self.setting("feature_daily_brief"):
            return Reply("The daily brief is turned off. You can turn it on in the Emerus window, under Features.")
        events = None
        if self._calendar_on():
            midnight = now.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
            try:
                events = self.calendar.events(now, midnight)
            except CalendarError as e:  # the rest of the brief still works offline
                log.info("No calendar in the brief: %s", e)
        return Reply(features.brief_text(self.db, now, bool(self.setting("feature_deadlines")), events))

    # ----------------------------------------------------- calendar (optional)
    CALENDAR_OFF = "Your calendar isn't linked yet. You can link it in the Emerus window, under Features."

    def _calendar_on(self) -> bool:
        return self.calendar is not None and self.calendar.on()

    def _do_calendar_list(self, intent: Intent, now: datetime) -> Reply:
        rng, said = intent.args.get("range", "today"), intent.args.get("when_text", "")
        if not self._calendar_on():
            if rng == "today" and not said and self.setting("feature_daily_brief"):
                return self._do_daily_brief(intent, now)  # the closest thing without a calendar
            return Reply(self.CALENDAR_OFF)
        start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        when = parse_when(said, now) if said else When()
        try:
            if rng == "next":
                coming = [e for e in self.calendar.events(now, now + timedelta(days=30)) if e.start > now and not e.all_day]
                return Reply(f"Next is {calendar_talk.say(coming[0], now, day=True)}." if coming
                             else "Nothing on your calendar in the next 30 days.")
            if rng == "week" and not said:
                return Reply(calendar_talk.say_all(self.calendar.events(now, start + timedelta(days=7)), now,
                                                   "in the next 7 days", day=True))
            day = when.day or (now.date() + timedelta(days=1) if rng == "tomorrow" else now.date())
            first = start if day == now.date() else datetime.combine(day, datetime.min.time(), now.tzinfo)
            label = calendar_talk.day_name(day, now)
            label = label if label in ("today", "tomorrow") else f"on {label}"
            begin = now if day == now.date() else first
            return Reply(calendar_talk.say_all(self.calendar.events(begin, first + timedelta(days=1)), now, label))
        except CalendarError as e:
            return Reply(str(e))

    def _do_calendar_add(self, intent: Intent, now: datetime) -> Reply:
        """Emerus can only read the calendar, so say so rather than misunderstand."""
        if not self._calendar_on():
            return Reply(self.CALENDAR_OFF)
        return Reply("I can only read your calendar, not add to it. I can set a reminder instead: say remind me to, and when.")

    # ------------------------------------------------- app launcher (optional)
    def _do_open_app(self, intent: Intent, now: datetime) -> Reply:
        if intent.args.get("name"):
            intent.args["name"] = self.understanding.fix_app_name(intent.args["name"], self.app_names())
        if intent.args.get("name", "").lower() == "spotify" and self.spotify_on():
            self._note_opening("Spotify")
            got = self.spotify.bring_up()
            if got == spotify_app.SHOWN:
                return Reply("Spotify is open.", speak="")
            if got == spotify_app.BEHIND:
                return Reply("Spotify is open, but Windows kept it behind your other windows. Click it on the taskbar.")
            if got == spotify_app.HIDDEN:
                return Reply("I asked Spotify to open, but its window hasn't shown up. It may still be starting.")
            return Reply("I couldn't open Spotify. Is it installed on this computer?")
        if not self.setting("feature_app_launcher"):
            return Reply("The app launcher is turned off. You can turn it on in the Emerus window, under Features.")
        approved = applist.load(self.setting("approved_apps"))
        name = intent.args.get("name", "")
        if (site := sites.key(name)) and not applist.match(name, approved):
            return self._do_open_site(Intent("open_site", {"site": site}), now)
        if not approved:
            return Reply("You haven't approved any apps yet. Add them in the Emerus window, under Features.")
        if not name:
            return self._ask(Pending(intent, "choose_app", options=approved[:5]),
                             "Which app? " + ", ".join(a.name for a in approved[:5]) + ".")
        found = applist.match(name, approved)
        if not found:
            return Reply(f"{name} isn't on your approved app list, so I won't open it. "
                         "You can add it in the Emerus window, under Features.")
        if len(found) > 1:
            listing = "; ".join(f"{i + 1}: {a.name}" for i, a in enumerate(found[:5]))
            return self._ask(Pending(intent, "choose_app", options=found[:5]), f"Which one? {listing}.")
        return self._launch(found[0])

    def _launch(self, app: applist.App) -> Reply:
        self._pending = None
        self._note_opening(app.name)
        try:
            self.launcher(app)
        except (OSError, ValueError) as e:
            return Reply(f"I couldn't open {app.name}: {e}")
        return Reply(f"Opening {app.name}.", speak="")

    # --------------------------------------------------------- closing apps
    def _do_close_app(self, intent: Intent, now: datetime) -> Reply:
        if self.closer is None or not self.closer.supported:
            return Reply("I can only close apps on Windows.")
        names = [n for n in intent.args.get("name", "").split(", ") if n]
        if not names:
            return self._ask(Pending(intent, "close_which"), "Which app should I close?")
        said, aloud = [], []
        for i, n in enumerate(names):
            rep = self._close_one(n)
            said.append(rep.text)
            aloud.append(rep.aloud)
            if rep.expects_answer:  # "which one?" - drop back to this app's question
                self._queue = [Intent("close_app", {"name": x}) for x in names[i + 1:]] + self._queue
                return Reply(" ".join(said), expects_answer=True)
        return Reply(" ".join(said), speak=" ".join(a for a in aloud if a))

    def _close_one(self, name: str) -> Reply:
        if re.fullmatch(r"emerus|jarvis", name, re.I):
            return Reply("To close me, right-click my tray icon and choose Quit Emerus.")
        is_spotify = name.lower() == "spotify"
        try:
            res = self.closer.close(name)
            if is_spotify and res.status in (closeapp.CLOSED, closeapp.NOT_OPEN) and self.spotify is not None \
                    and self.spotify.now_playing():
                # Spotify can be set to keep playing in the tray after its window closes.
                self.spotify.pause()
                return Reply("Closed Spotify's window and paused the music. Spotify is set to stay in the tray.")
        except Exception as e:
            log.warning("Closing an app failed: %s", e)
            return Reply(f"Something went wrong while closing {name}.")
        if res.status == closeapp.CLOSED:
            return Reply(f"Closed {res.app}.", speak="")
        if res.status == closeapp.STILL_OPEN:
            return Reply(f"I asked {res.app} to close, but it's still open. It may be asking you to save something.")
        if res.status == closeapp.SEVERAL:
            opts = list(res.options[:5])
            return self._ask(Pending(Intent("close_app", {"name": name}), "close_which", options=opts),
                             f"Which one should I close: {', '.join(opts)}?")
        return Reply(f"{name[:1].upper() + name[1:]} isn't open.")

    # ------------------------------------------------ do not disturb (optional)
    @staticmethod
    def _how_long(intent: Intent, now: datetime) -> Optional[int]:
        """Minutes from "for an hour" or "until 6 pm", or None for "until I say so"."""
        if intent.args.get("minutes"):
            return int(intent.args["minutes"])
        until = intent.args.get("until")
        if not until:
            return None
        when = parse_when(f"at {until}", now)
        if when.hour is not None and when.meridiem is None and when.part_of_day is None and 1 <= when.hour <= 12:  # "until 6": the next 6 o'clock
            ends = [now.replace(hour=h, minute=when.minute or 0, second=0, microsecond=0) for h in (when.hour % 12, when.hour % 12 + 12)]
            end = min(e if e > now else e + timedelta(days=1) for e in ends)
        else:
            res = resolve(when, now)
            end = res.dt or (resolve(dc_replace(when, day=now.date() + timedelta(days=1)), now).dt if res.missing == "day" else None)
        minutes = round((end - now).total_seconds() / 60) if end is not None else 0
        return minutes if 1 <= minutes <= 24 * 60 else None

    def _do_dnd_on(self, intent: Intent, now: datetime) -> Reply:
        if not self.setting("feature_dnd"):
            return Reply("Do not disturb is turned off. You can turn it on in the Emerus window, under Features.")
        minutes = self._how_long(intent, now)
        if minutes:
            end = now + timedelta(minutes=int(minutes))
            self.set_setting("dnd_until", end.replace(microsecond=0).isoformat())
            until = f"until {describe(end, now)}"
        else:
            self.set_setting("dnd_until", "on")
            until = "until you turn it off"
        urgent = " Deadline alerts two hours or less before still come through." if self.setting("dnd_allow_urgent") else ""
        return Reply(f"Do not disturb is on {until}. I'll hold reminders and alerts and tell you afterwards.{urgent}",
                     speak=f"Do not disturb is on {until}.")

    def _do_dnd_off(self, intent: Intent, now: datetime) -> Reply:
        was = features.dnd_active(self.setting, now)
        self.set_setting("dnd_until", "")
        return Reply("Do not disturb is off." if was else "Do not disturb wasn't on.")

    # ------------------------------------------------- lock-in mode (optional)
    def _do_lockin_on(self, intent: Intent, now: datetime) -> Reply:
        if not self.setting("feature_lockin"):
            return Reply("Lock-in mode is turned off. You can turn it on in the Emerus window, under Features.")
        minutes = self._how_long(intent, now)
        if not features.lockin_active(self.setting, now) or self.setting("pomodoro_owns_lockin"):
            pomodoro.lockin_started(self.set_setting, now)
        self.set_setting("pomodoro_owns_lockin", False)  # you locked in yourself; a pomodoro break won't end it
        if minutes:
            end = now + timedelta(minutes=int(minutes))
            self.set_setting("lockin_until", end.replace(microsecond=0).isoformat())
            until = f" until {describe(end, now)}"
        else:
            self.set_setting("lockin_until", "on")
            until = ""
        extras = []
        if self.setting("lockin_blocked_sites"):
            extras.append("distracting sites are blocked")
        if self.setting("lockin_block_music"):
            if self.music is not None:
                self.music.stop()
            extras.append("music is off")
        tail = (" " + " and ".join(extras).capitalize() + ".") if extras else ""
        return Reply(f"Locked in{until}. I'll hold reminders and alerts.{tail} Say unlock when you're done.",
                     speak=f"Locked in{until}.", after="lockin")

    def _do_mode_status(self, intent: Intent, now: datetime) -> Reply:
        lockin = intent.args.get("mode") != "dnd"
        if not self.setting("feature_lockin" if lockin else "feature_dnd"):
            return Reply(f"{'Lock-in mode' if lockin else 'Do not disturb'} is turned off. You can turn it on in the Emerus window, under Features.")
        on = (features.lockin_status if lockin else features.dnd_status)(self.setting, now)
        if on:
            return Reply(f"{on}." if "until" in on else f"{on}, until you say {'unlock' if lockin else 'turn it off'}.")
        return Reply("You're not locked in. Say lock in to hold reminders and alerts while you focus." if lockin
                     else "Do not disturb is off. Say do not disturb to hold reminders and alerts.")

    def _do_lockin_off(self, intent: Intent, now: datetime) -> Reply:
        was = features.lockin_active(self.setting, now)
        old = str(self.setting("lockin_until") or "")
        self.set_setting("lockin_until", "")
        self.set_setting("pomodoro_owns_lockin", False)
        pomodoro.lockin_ended(self.setting, self.set_setting, self.db, now, old)
        return Reply("Lock-in is over. Nice work." if was else "Lock-in wasn't on.", after="unlock")

    # -------------------------------------------------- dictation (optional)
    def _do_start_dictation(self, intent: Intent, now: datetime) -> Reply:
        if not self.setting("feature_dictation"):
            return Reply("The dictation pad is turned off. You can turn it on in the Emerus window, under Features.")
        return Reply("Dictation on. Talk and I'll write it down. Say save as, then a name and folder, "
                     "or say stop dictation.", speak="Dictation on.", after="dictation")


    # ------------------------------------------- follow-ups ("move that", "cancel it")
    NO_LAST = ("I'm not sure which reminder you mean. Follow-ups like that work for a few minutes after "
               "you make a reminder or deadline, or after one goes off.")

    def _do_followup_move(self, intent: Intent, now: datetime, when: Optional[When] = None) -> Reply:
        item = self._last_item(now)
        if item is None:
            return Reply(self.NO_LAST)
        kind, obj = item
        shift = intent.args.get("shift_minutes")
        if shift:
            base = obj.due_at if obj.due_at > now else now
            new = base + timedelta(minutes=int(shift))
            if new <= now:
                return Reply("That would be in the past, so I left it as it is.")
            return self._apply_move(kind, obj, new, now)
        if when is None:
            when = parse_when(intent.args.get("when_text", ""), now)
        if when.empty:
            return self._ask(Pending(intent, "time", When()), "When should I move it to?")
        orig = obj.due_at
        if when.delta is None:
            if when.hour is None and when.day is not None:
                # "move it to Friday": keep the time it had.
                when = dc_replace(when, hour=orig.hour, minute=orig.minute,
                                  meridiem=None if orig.hour == 0 or orig.hour > 12 else ("pm" if orig.hour == 12 else "am"))
            elif when.hour is not None and when.day is None and orig > now and orig.date() != now.date():
                # "move it to 5pm": keep the day it was on.
                when = dc_replace(when, day=orig.date())
        res = resolve(when, now)
        if res.dt is None:
            q = (res.question or "When?").replace("When should I remind you?", "When should I move it to?")
            return self._ask(Pending(intent, res.missing or "time", res.when), q)
        return self._apply_move(kind, obj, res.dt, now)

    def _items_called(self, target: str, kind: str, now: datetime) -> list[tuple[str, object]]:
        """The reminders and deadlines you may mean by "vitamins", or by "7 am"."""
        found = [] if kind == "deadline" else [("reminder", r) for r in self._match_reminders(target)]
        if kind != "reminder" and self.setting("feature_deadlines"):
            words = [w for w in re.findall(r"[a-z0-9']+", target.lower()) if w not in {"the", "a", "my", "for", "to", "about"}]
            found += [("deadline", d) for d in self.db.pending_deadlines()
                      if words and all(re.search(rf"\b{re.escape(w)}", d.title.lower()) for w in words)]
        if not found:  # "Y-tamins": the one that sounds most like it, if only one does
            heard = sound(key(target))
            things = [] if kind == "deadline" else [("reminder", r, r.text) for r in self.db.pending_reminders()]
            if kind != "reminder" and self.setting("feature_deadlines"):
                things += [("deadline", d, d.title) for d in self.db.pending_deadlines()]
            near = [(k, o) for k, o, words in things if len(heard) >= 4 and any(
                difflib.SequenceMatcher(None, heard, sound(key(w)), autojunk=False).ratio() >= 0.8 for w in [words, *words.split()] if len(w) > 3)]
            found = near if len(near) == 1 else []
        if not found and (w := parse_when(f"at {target}" if target[:1].isdigit() else target, now)).hour is not None:
            things = [] if kind == "deadline" else [("reminder", r) for r in self.db.pending_reminders()]
            for k, o in things:
                hour = w.hour % 12 + (12 if w.meridiem == "pm" else 0) if w.meridiem else w.hour
                same = o.due_at.hour == hour if w.meridiem or w.hour > 12 else o.due_at.hour % 12 == hour % 12
                if same and o.due_at.minute == (w.minute or 0) and (w.day is None or o.due_at.date() == w.day):
                    found.append((k, o))
        return found

    def _do_move_item(self, intent: Intent, now: datetime) -> Reply:
        target, kind = intent.args.get("target", ""), intent.args.get("kind", "")
        found = self._items_called(target, kind, now)
        if not found:
            what = kind or ("reminder or deadline" if self.setting("feature_deadlines") else "reminder")
            return Reply(f"I couldn't find a {what} about {target}.")
        if len(found) > 1:
            listing = "; ".join(f"{i + 1}: {self._subject(o.text) if k == 'reminder' else o.title} {describe(o.due_at, now)}" for i, (k, o) in enumerate(found[:5]))
            return self._ask(Pending(intent, "choose_move", options=found[:5]), f"I found several. Which one should I move? {listing}.")
        return self._move_this(found[0], intent, now)

    def _move_this(self, item: tuple[str, object], intent: Intent, now: datetime) -> Reply:
        self._pending = None
        self.remember(item[0], item[1].id)
        return self._do_followup_move(Intent("followup_move", {k: v for k, v in intent.args.items() if k in ("when_text", "shift_minutes")}), now)

    def _apply_move(self, kind: str, obj, new: datetime, now: datetime) -> Reply:
        self._pending = None
        if new - now > timedelta(days=366 * 2):
            return Reply("That's more than two years away, so I left it as it is.")
        if kind == "deadline":
            labels = list(self.setting("deadline_alerts") or [])
            d = self.db.reschedule_deadline(obj.id, new, features.initial_alerts_sent(new, now, labels))
            self.remember("deadline", d.id)
            return Reply(f"Moved. {d.title} is now due {describe(d.due_at, now)}.")
        r = self.db.reschedule_reminder(obj.id, new)
        self.remember("reminder", r.id)
        if r.text in ("Alarm", "Alarm: timer") and not r.repeat:
            return Reply(f"Moved. Your {'timer' if 'timer' in r.text else 'alarm'} is set for {describe(r.due_at, now)}.")
        if r.repeat:
            t = r.due_at.strftime("%I:%M %p").lstrip("0")
            return Reply(f"Moved. I'll remind you to {self._subject(r.text)} {recurrence.describe_rule(r.repeat)} "
                         f"at {t}, next {describe(r.due_at, now)}.")
        return Reply(f"Moved. I'll remind you to {self._subject(r.text)} {describe(r.due_at, now)}.")

    def _do_followup_cancel(self, intent: Intent, now: datetime) -> Reply:
        if self._files_at is not None and now - self._files_at < LAST_ITEM_TTL:
            return self._do_files_back(intent, now)
        item = self._last_item(now)
        if item is None:
            return Reply(self.NO_LAST)
        kind, obj = item
        if kind == "deadline":
            return self._ask(Pending(Intent("delete_deadline"), "confirm_delete", options=[obj]),
                             f"Delete the deadline for {obj.title}, {describe(obj.due_at, now)}? Say yes to confirm.")
        if obj.status != "pending":
            return Reply("That reminder already went off, so there's nothing left to cancel.")
        if obj.repeat:
            q = (f"Delete the repeating reminder to {self._subject(obj.text)}, "
                 f"{recurrence.describe_rule(obj.repeat)}? That stops all of them. Say yes to confirm.")
        else:
            q = f"Cancel the reminder to {self._subject(obj.text)} {describe(obj.due_at, now)}? Say yes to confirm."
        return self._ask(Pending(Intent("delete_reminder"), "confirm_delete", options=[obj]), q)

    def _do_snooze(self, intent: Intent, now: datetime) -> Reply:
        item = self._last_item(now)
        if item is None or item[0] != "reminder":
            return Reply("There's no reminder to snooze right now.")
        r = item[1]
        minutes = int(intent.args.get("minutes") or 10)
        due = now + timedelta(minutes=minutes)
        if r.repeat or r.status == "pending":
            # Keep the original (repeating or still upcoming) and add a one-off copy.
            r = self.db.add_reminder(r.text, due)
        else:
            r = self.db.reschedule_reminder(r.id, due)
        self.remember("reminder", r.id)
        return Reply(f"Snoozed. I'll remind you again in {pomodoro.fmt_minutes(minutes)}.")

    # ----------------------------------------------------- routines (optional)
    def _do_list_routines(self, intent: Intent, now: datetime) -> Reply:
        if not self.setting("feature_routines"):
            return Reply("Routines are turned off. You can turn them on in the Emerus window, under Features.")
        rs = self._routines()
        if not rs:
            return Reply("You don't have any routines yet. Say make a routine, or add one in the Emerus window, under Features.")
        return Reply(f"You have {len(rs)} routine{'s' if len(rs) != 1 else ''}: "
                     + "; ".join(r["name"] for r in rs) + ". Say start, then the name.")

    def _step_fine(self, step: str) -> int:
        """How many things a routine step does, 0 if it can't be one."""
        steps = self.understanding.plan(step)
        if not steps:
            return int(self._plugin_match(rules.normalize(step)) is not None)
        return 0 if any(s.action in routines.NOT_IN_ROUTINES for s in steps) else len(steps)

    def _do_make_routine(self, intent: Intent, now: datetime) -> Reply:
        """Name, then steps, then your yes. Nothing is saved before that."""
        if not self.setting("feature_routines"):
            return Reply("Routines are turned off. You can turn them on in the Emerus window, under Features.")
        name, said = routines.clean_name(intent.args.get("name", "")), intent.args.get("said", "")
        if not name:
            return self._ask(Pending(intent, "routine_name"), "What should I call it?")
        existing = self._routines()
        if wrong := routines.validate(name, ["stop the music"], existing):  # the name alone, before you say all the steps
            if len(existing) >= routines.MAX_ROUTINES:
                return Reply(wrong)
            return self._ask(Pending(Intent("make_routine", {"said": said} if said else {}), "routine_name"), f"{wrong} What should I call it?")
        if not said:
            return self._ask(Pending(intent, "routine_steps"), f"What should {name} do? Say the steps, with then between them.")
        steps = routines.split_steps(said, self._step_fine)
        bad = [s for s in steps if not self._step_fine(s)]
        wrong = f"I can't use “{bad[0]}” in a routine." if bad else \
            routines.validate(name, steps, existing, plugin_match=self._step_fine)
        if wrong:
            return self._ask(Pending(Intent("make_routine", {"name": name}), "routine_steps"), f"{wrong} Say the steps again, or say cancel.")
        return self._ask(Pending(intent, "routine_ok", options=[name, steps]), f"Make a routine called {name}: {', then '.join(steps)}? Say yes to save it.")

    def _continue_routine(self, p: Pending, text: str, norm: str, now: datetime) -> Reply:
        self._pending = None
        if p.missing == "routine_name":
            name = re.sub(r"^(?:(?:call it|name it|it'?s|its name is|called|the name is)\s+)+|\s+(?:routine|please)$", "", norm, flags=re.I)
            return self._do_make_routine(Intent("make_routine", {**p.intent.args, "name": name[:40]}), now)
        if p.missing == "routine_steps":
            return self._do_make_routine(Intent("make_routine", {**p.intent.args, "said": norm[:600]}), now)
        if rules.said_yes(norm):
            name, steps = p.options
            existing = self._routines()
            if wrong := routines.validate(name, steps, existing, plugin_match=self._step_fine):
                return Reply(wrong)
            self.set_setting("routines", existing + [{"name": name, "steps": steps, "time": "", "days": "", "last_run": ""}])
            return Reply(f"Saved. Say start {name} to run it.")
        if self.understanding.plan(text):
            return self._new_request(text, now)
        return Reply("Okay, I didn't save it.")

    def _do_run_routine(self, intent: Intent, now: datetime) -> Reply:
        if not self.setting("feature_routines"):
            return Reply("Routines are turned off. You can turn them on in the Emerus window, under Features.")
        if self._in_routine:
            return Reply("A routine can't start another routine.")
        r = next((x for x in self._routines() if x["name"] == intent.args.get("name")), None)
        if r is None:
            return Reply(f"I couldn't find a routine called {intent.args.get('name', '')}.")
        said, afters = [], []
        self._in_routine, self._lost = True, False
        try:
            for step in r["steps"]:
                said.append(self._run_step(step, now, afters))
        finally:
            self._in_routine = False
            self._pending = None
        return Reply(f"Starting {r['name']}. " + " ".join(x for x in said if x),
                     after=",".join(afters) or None)

    def _run_step(self, step: str, now: datetime, afters: list) -> str:
        steps = self.understanding.plan(step)
        if len(steps) > 1:
            return " ".join(self._run_routine_intent(step, s, now, afters) for s in steps)
        it = steps[0] if steps else None
        if it is None:
            pm = self._plugin_match(rules.normalize(step))
            if pm is not None:
                return self.plugins.run(pm[0], rules.normalize(step), pm[1])
            return f"I skipped “{step}” because I don't understand it."
        return self._run_routine_intent(step, it, now, afters)

    def _run_routine_intent(self, step: str, it: Intent, now: datetime, afters: list) -> str:
        if it.action in routines.NOT_IN_ROUTINES:
            return f"I skipped “{step}” because routines can't do that."
        try:
            it = validate(it)
        except ValidationError:
            return f"I skipped “{step}”."
        if self._lost and it.action.startswith("screen_"):
            return ""  # an earlier click or word didn't land, so these would go to the wrong place
        rep = self._dispatch(it, now)
        self._lost = self._lost or rep.stop or rep.expects_answer and it.action.startswith("screen_")
        if self._pending is not None or rep.expects_answer:
            self._pending = None
            return f"I skipped “{step}” because it needed an answer."
        if rep.after:
            afters.append(rep.after)
        return rep.text

    # -------------------------------------------------- file search (optional)
    def _search_folders(self) -> list[str]:
        return list(self.setting("search_folders") or [])

    def _do_find_files(self, intent: Intent, now: datetime) -> Reply:
        if not self.setting("feature_file_search"):
            return Reply("File search is turned off. You can turn it on in the Emerus window, under Features.")
        if self.search is None:
            return Reply("File search isn't ready yet.")
        query = intent.args.get("query", "")
        q = filesearch.parse_query(query, now)
        if not q.terms and not q.exts and not q.since:
            return self._ask(Pending(intent, "search_query"), "What should I look for?")
        if not self._search_folders():
            return Reply("You haven't chosen any folders to search. Add them in the Emerus window, under Features.")
        hits = self.search.search(q, self._search_folders(), limit=5)
        if not hits:
            if self.search.building and self.search.count == 0:
                return Reply("I'm still building the search index for the first time. Try again in a minute.")
            what = " ".join(q.terms) or "files"
            return Reply(f"I couldn't find {what}{(' ' + q.label) if q.label else ''} in your search folders.")
        roots = filesearch.approved_roots(self._search_folders())
        listing = "; ".join(
            f"{i + 1}: {h.name} in {filesearch.folder_label(h.folder, roots)}, edited "
            f"{filesearch.when_label(h.mtime, now)}" for i, h in enumerate(hits[:3]))
        lead = "I found one" if len(hits) == 1 else f"I found {len(hits)}" + (", here are the top 3" if len(hits) > 3 else "")
        tail = " Say open it, or show it in its folder." if len(hits) == 1 else " Say open 1, or show 1 in its folder."
        return self._ask(Pending(intent, "choose_file", options=hits), f"{lead}. {listing}.{tail}")

    def _open_hit(self, hit, reveal: bool) -> Reply:
        self._pending = None
        folders = self._search_folders()
        if reveal:
            from pathlib import Path

            if not filesearch.inside(Path(hit.path), filesearch.approved_roots(folders)):
                return Reply("That file isn't in one of your search folders.")
        else:
            why = filesearch.can_open(hit.path, folders)
            if why:
                return Reply(why)
        try:
            self.opener(hit.path, reveal)
        except OSError as e:
            return Reply(f"I couldn't open it: {e}")
        return Reply(f"Showing {hit.name} in its folder." if reveal else f"Opening {hit.name}.")

    # ----------------------------------------------- sorting and moving files
    def _files_off(self) -> Optional[Reply]:
        if self.setting("feature_file_sorting") is False:
            return Reply("File sorting is turned off. You can turn it on in the Emerus window, under Features.")
        return None if self.files is not None else Reply("I can't sort files right now.")

    def _do_sort_files(self, intent: Intent, now: datetime) -> Reply:
        if (off := self._files_off()) is not None:
            return off
        keys = [k for k in intent.args.get("folder", "").split(",") if k]
        if not keys:
            return self._ask(Pending(intent, "which_folder"), "Which folder: Downloads, Desktop or Documents?")
        if any(k not in tidy.SORTABLE for k in keys):
            return Reply("I can sort Downloads, Desktop and Documents.")
        return self._offer(intent, self.files.sort(keys, intent.args.get("how", "type")))

    def _do_move_files(self, intent: Intent, now: datetime) -> Reply:
        if (off := self._files_off()) is not None:
            return off
        a = intent.args
        what = tidy.Wanted.said(a.get("what", ""))
        into = tidy.folder_name(a.get("into", ""))
        if what is None or not (a.get("to") or into):
            return Reply("Tell me which files and where to, like: move the PDFs from downloads to documents.")
        if a.get("to") and a["to"] not in self.files.places():
            return Reply(f"I couldn't find your {tidy.PLACES[a['to']]} folder.")
        keys = [k for k in a.get("folder", "").split(",") if k] or ["downloads", "desktop"]
        return self._offer(intent, self.files.move(keys, what, a.get("to", ""), into, now))

    def _offer(self, intent: Intent, plan: tidy.Plan) -> Reply:
        """Say what would move, and wait for a yes."""
        self._pending = None
        if not plan.sources:
            return Reply("I couldn't find that folder.")
        where = " and ".join(p.name for p in plan.sources)
        if not plan.moves:
            stay = f" {tidy.files(plan.left).capitalize()} there I'd leave alone." if plan.left else ""
            return Reply(f"There's nothing to {'sort' if plan.how else 'move'} in {where}.{stay}")
        if len(plan.moves) > tidy.MAX_FILES:
            return Reply(f"That's {len(plan.moves)} files, more than I move at once. Try one kind, like: move the pictures from {where} to pictures.")
        shown, spoken = tidy.describe(plan)
        rep = self._ask(Pending(intent, "confirm_files", options=[plan]), shown)
        rep.speak = spoken
        return rep

    def _files_answer(self, p: Pending, norm: str, now: datetime) -> Optional[Reply]:
        """Yes, no, or a change of plan. None if it's something else."""
        plan = p.options[0]
        smaller = tidy.changed_mind(plan, norm, now)
        if smaller is not None:
            if not smaller.moves:
                self._pending = None
                return Reply("Then there's nothing left to move, so I left everything where it is.")
            return self._offer(p.intent, smaller)
        way = tidy.other_way(norm)
        if way and p.intent.action == "sort_files":
            return self._do_sort_files(Intent("sort_files", {**p.intent.args, "how": way}), now)
        if rules.CANCEL_WORDS.match(norm):
            self._pending = None
            return Reply("Okay, I left everything where it is.")
        if not rules.said_yes(norm):
            return None
        self._pending = None

        def step(i: int, n: int) -> None:
            if n > 50 and i % 25 == 0:
                self.progress(f"Moving files: {i} of {n}")

        try:
            res = self.files.run(plan, now, step)
        except OSError:
            return Reply("I couldn't write down where the files go, so I didn't move anything.")
        if not res.moved:
            return Reply("I couldn't move them. They may be open in another app.")
        self._files_at = now
        text = f"Done. I moved {tidy.files(res.moved)}."
        if res.failed:
            text += f" {tidy.files(len(res.failed)).capitalize()} stayed, probably open or changed: {', '.join(res.failed[:3])}."
        return Reply(text + " Say put them back to undo it.", after="files_moved", speak=text.split(":")[0].rstrip(".") + ".")

    def _do_files_back(self, intent: Intent, now: datetime) -> Reply:
        self._files_at = None
        if self.files is None or (res := self.files.put_back(now)) is None:
            return Reply("I haven't moved any files that I can put back.")
        text = f"I put {tidy.files(res.moved)} back." if res.moved else "I couldn't put them back."
        if res.failed:
            text += f" {tidy.files(len(res.failed)).capitalize()} couldn't go back: {', '.join(res.failed[:3])}."
        return Reply(text, after="files_moved")

    # ----------------------------------------------- pomodoro and focus stats
    def _pomodoro_off(self) -> Optional[Reply]:
        if not self.setting("feature_pomodoro"):
            return Reply("The Pomodoro timer is turned off. You can turn it on in the Emerus window, under Features.")
        return None

    def apply_pomodoro_lock(self, ev: pomodoro.Event, now: datetime) -> Optional[str]:
        """Start or end the lock-in that goes with pomodoro focus rounds. Returns "lockin"/"unlock"/None."""
        if ev.unlock and self.setting("pomodoro_owns_lockin"):
            self.set_setting("lockin_until", "")
            self.set_setting("pomodoro_owns_lockin", False)
            return "unlock"
        if ev.lockin_until is not None and self.setting("pomodoro_lockin") and self.setting("feature_lockin"):
            if features.lockin_active(self.setting, now) and not self.setting("pomodoro_owns_lockin"):
                return None  # you're already locked in yourself
            self.set_setting("lockin_until", ev.lockin_until.isoformat())
            self.set_setting("pomodoro_owns_lockin", True)
            return "lockin"
        return None

    def _do_pomodoro_start(self, intent: Intent, now: datetime) -> Reply:
        if (off := self._pomodoro_off()) is not None:
            return off
        if pomodoro.active(self.setting):
            return Reply("A pomodoro is already running. " + pomodoro.status_text(self.setting, now))
        st = pomodoro.start(self.setting, self.set_setting, now, intent.args.get("minutes"), intent.args.get("rounds"))
        ends = pomodoro.ends_at(st)
        after = self.apply_pomodoro_lock(pomodoro.Event("", lockin_until=ends), now)
        locked = " Locked in." if after == "lockin" else ""
        rounds = f" Round 1 of {st['rounds']}." if st["rounds"] > 1 else ""
        return Reply(f"Pomodoro started: focus for {pomodoro.fmt_minutes(st['work'])}, until "
                     f"{ends.strftime('%I:%M %p').lstrip('0')}.{rounds}{locked}", after=after)

    def _do_pomodoro_stop(self, intent: Intent, now: datetime) -> Reply:
        if (off := self._pomodoro_off()) is not None:
            return off
        if not pomodoro.active(self.setting):
            return Reply("No pomodoro is running.")
        minutes = pomodoro.stop(self.setting, self.set_setting, self.db, now)
        after = self.apply_pomodoro_lock(pomodoro.Event("", unlock=True), now)
        logged = f" I logged {pomodoro.fmt_minutes(minutes)} of focus." if minutes else ""
        return Reply(f"Pomodoro stopped.{logged}", after=after)

    def _do_pomodoro_skip(self, intent: Intent, now: datetime) -> Reply:
        if (off := self._pomodoro_off()) is not None:
            return off
        if not pomodoro.active(self.setting):
            return Reply("No pomodoro is running.")
        ev = pomodoro.skip(self.setting, self.set_setting, self.db, now)
        if ev is None:
            return Reply("No pomodoro is running.")
        return Reply(ev.message, after=self.apply_pomodoro_lock(ev, now))

    def _do_pomodoro_status(self, intent: Intent, now: datetime) -> Reply:
        if (off := self._pomodoro_off()) is not None:
            return off
        return Reply(pomodoro.status_text(self.setting, now))

    def _do_focus_report(self, intent: Intent, now: datetime) -> Reply:
        if (off := self._pomodoro_off()) is not None:
            return off
        rng = intent.args.get("range", "week")
        if rng == "today":
            return Reply(pomodoro.today_text(self.db, now))
        return Reply(pomodoro.report_text(self.db, now, 1 if rng == "last_week" else 0))

    # ------------------------------------------------------------------ music
    def _music_ready(self) -> Optional[Reply]:
        if self.music is None:
            return Reply("Music isn't set up. Choose a music folder in Settings.")
        ok, why = self.music.available()
        if not ok:
            return Reply(why)
        return None

    def _music_blocked(self) -> Optional[Reply]:
        if self.setting("lockin_block_music") and features.lockin_active(self.setting, self.clock()):
            return Reply("Music is blocked while you're locked in. Say unlock to end lock-in.")
        return None

    def _do_music_play(self, intent: Intent, now: datetime) -> Reply:
        if (r := self._music_blocked()) is not None:
            return r
        q = intent.args.get("query", "")
        if intent.args.get("playlist"):
            return self._play_playlist(intent, q)
        if not q:
            return self._ask(Pending(intent, "music_query"), "What should I play?")
        if intent.args.get("service") == "spotify":
            if not self.spotify_on():
                return Reply("Playing on Spotify is turned off, or isn't supported on this computer.")
            return self._play_on_spotify(q, show=bool(intent.args.get("show")))
        r = self._music_ready()
        tracks = self.music.find(q) if r is None else []
        if r is None and not tracks:
            tracks = self.music.find(self.understanding.music_request(q, self._library_artists())[0])
        if not tracks and self.spotify_on():
            return self._play_on_spotify(q)
        if r is not None:
            return r
        if not tracks:
            return Reply(f"I couldn't find {q} in your music folder.")
        self.music.play_tracks(tracks[:200])
        if q == "music":
            return Reply(f"Playing music from your library, starting with {tracks[0].label}.", speak="")
        extra = f", plus {len(tracks) - 1} more" if len(tracks) > 1 else ""
        return Reply(f"Playing {tracks[0].label}{extra}.", speak="")

    def _play_playlist(self, intent: Intent, q: str) -> Reply:
        if not self.spotify_on():
            return Reply("Playlists come from Spotify, and playing on Spotify is turned off or isn't supported on this computer.")
        if not q:
            return self._ask(Pending(intent, "music_query"), "Which playlist?")
        if self.music is not None:
            self.music.pause()
        self.progress(f"Looking for your {q} playlist…" if q != "Liked Songs" else "Opening your liked songs…")
        try:
            res = self.spotify.play_playlist(q, restarting=lambda: self.progress("Restarting Spotify, so that I can see your playlists…"))
        except Exception as e:
            log.warning("Spotify control failed: %s", e)
            return Reply("Something went wrong while controlling Spotify.")
        whose = f" by {res.by}" if res.by and not re.match(r"[\d,.]+ songs?$", res.by) else ""
        what = "your liked songs" if res.playlist == "Liked Songs" else f"the playlist {res.playlist}{whose}"
        if res.status == spotify_app.PLAYING:
            return Reply(f"Playing {what}.", speak="")
        if res.status == spotify_app.NO_LIST:
            return Reply(f"I couldn't find a playlist called {q} on Spotify, so I didn't start anything.")
        if res.status == spotify_app.NO_NAMES:
            return Reply("I can't see your playlists right now. Close Spotify completely, then ask me again and I'll open it myself.")
        if res.status == spotify_app.MISSING:
            return Reply("I couldn't open Spotify. Is it installed on this computer?")
        return Reply(f"I opened {what}, but couldn't start it. Press play once.")

    def _play_on_spotify(self, q: str, show: bool = False) -> Reply:
        """`show`: you said "open Spotify", so its window should be there too, not only the music."""
        if self.music is not None:
            self.music.pause()  # never two songs at once
        q, wanted = self.understanding.music_request(q)
        try:
            if q != "music":
                self.progress(f"Looking for {q} on Spotify…")
            elif not self.spotify.is_open():
                self.progress("Opening Spotify…")
            res = self.spotify.play(q, wanted, show=show)
        except Exception as e:
            log.warning("Spotify control failed: %s", e)
            return Reply("Something went wrong while controlling Spotify.")
        if res.status == spotify_app.PLAYING:
            artist, _, song = res.title.partition(" - ")
            return Reply(f"Playing {song} by {artist} on Spotify." if song else f"Playing {res.title} on Spotify.", speak="")
        if res.status == spotify_app.WRONG:
            artist, _, song = res.title.partition(" - ")
            return Reply(f"Spotify started {song} by {artist} instead of {wanted}, so I paused it. "
                         f"The search for {q} is open in Spotify.")
        if res.status == spotify_app.MISSING:
            return Reply("I couldn't open Spotify. Is it installed on this computer?")
        if q == "music":
            return Reply("Spotify is open, but I couldn't start the music. Press play once and I can take it from there.")
        return Reply(f"I searched Spotify for {q}, but couldn't start it. The results are open, so you can press play.")

    def _do_music_pause(self, intent: Intent, now: datetime) -> Reply:
        if self.music is None or not self.music.pause():
            if self.spotify_on() and self.spotify.pause():
                return Reply("Paused Spotify.", speak="")
            return Reply("Nothing is playing.")
        return Reply("Paused the music.", speak="")

    def _do_music_resume(self, intent: Intent, now: datetime) -> Reply:
        if (r := self._music_blocked()) is not None:
            return r
        if self.music is None or not self.music.resume():
            if self.spotify_on() and self.spotify.resume():
                return Reply("Resuming Spotify.", speak="")
            return Reply("There's nothing paused to resume.")
        return Reply("Resuming.", speak="")

    def _do_music_stop(self, intent: Intent, now: datetime) -> Reply:
        if self.music is None or not self.music.stop():
            if self.spotify_on() and self.spotify.pause():
                return Reply("Stopped Spotify.", speak="")
            return Reply("Nothing is playing.")
        return Reply("Stopped the music.", speak="")

    def _do_screenshot(self, intent: Intent, now: datetime) -> Reply:
        return Reply("Taking a screenshot.", speak="", after="screenshot")  # app.py takes it and says how it went

    def _do_record_start(self, intent: Intent, now: datetime) -> Reply:
        sound = intent.args.get("sound", "")
        if self.recording() and sound:  # "record with my mic", halfway
            return self._do_record_sound(intent, now)
        if self.recording():
            return Reply("I'm already recording. Say \"stop recording\" when you're done.", speak="Already recording.")
        return Reply("Recording your screen. Say \"stop recording\" when you're done.", speak="", after=f"record_start:{sound}" if sound else "record_start")

    def _do_record_sound(self, intent: Intent, now: datetime) -> Reply:
        sound = intent.args["sound"]
        on = screen_sound.spoken(x[1:] for x in sound.split(",") if x[0] == "+")
        off = screen_sound.spoken(x[1:] for x in sound.split(",") if x[0] == "-")
        return Reply(f"Recording {on} too." if "+" in sound else f"Leaving {off} out of the recording.", speak="", after=f"record_sound:{sound}")

    def _do_record_stop(self, intent: Intent, now: datetime) -> Reply:
        if not self.recording():
            return Reply("Your screen isn't being recorded.")
        return Reply("Stopping the recording.", speak="", after="record_stop")  # app.py says where it is

    def _do_record_show(self, intent: Intent, now: datetime) -> Reply:
        return Reply("Here are your recordings.", speak="", after="record_show")

    def _do_dogs(self, intent: Intent, now: datetime) -> Reply:
        return Reply("Woof.", speak="", after="dogs")

    def _do_teach_dogs(self, intent: Intent, now: datetime) -> Reply:
        return Reply("Let me hear how you say it.", speak="", after="teach")

    def _do_island_hide(self, intent: Intent, now: datetime) -> Reply:
        return Reply("I've hidden the music island. Say \"show the island\" to bring it back.", speak="", after="hide_island")

    def _do_island_show(self, intent: Intent, now: datetime) -> Reply:
        return Reply("The music island is back. You'll see it whenever music is playing.", speak="", after="show_island")

    def _do_music_next(self, intent: Intent, now: datetime) -> Reply:
        if self.music is None or not self.music.is_playing():
            if self.spotify_on() and self.spotify.now_playing():
                title = self.spotify.next()
                return Reply(f"Next up: {title}." if title else "I asked Spotify for the next song.", speak="")
        if self.music is None or not self.music.has_queue():
            return Reply("Nothing is playing.")
        t = self.music.next()
        return Reply(f"Next up: {t.label}." if t else "That was the last song in the queue.")

    def _do_music_previous(self, intent: Intent, now: datetime) -> Reply:
        """The song before, or with `again` this one from the start."""
        again = bool(intent.args.get("again"))
        if self.music is not None and self.music.has_queue() and (self.music.is_playing() or not self.spotify_on()):
            t = self.music.restart() if again else self.music.previous()
            return Reply(f"Playing {t.label}." if t else "There's no song before this one.", speak="")
        if self.spotify_on() and self.spotify.now_playing():
            title = self.spotify.back(again)
            return Reply("From the start." if again else f"Playing {title}." if title else "I asked Spotify for the song before.", speak="")
        return Reply("Nothing is playing.")

    def _do_volume_set(self, intent: Intent, now: datetime) -> Reply:
        level = intent.args["level"]
        if self.music is not None and self.music.is_playing():
            self.music.change_volume(level / 100 - self.music.volume)
        elif self.spotify is not None and self.spotify.supported:
            self.spotify.set_volume(level)
        else:
            return Reply("I can't change the volume right now.")
        return Reply(f"Volume {level} percent.", speak="")

    def _do_music_volume(self, intent: Intent, now: datetime) -> Reply:
        # Whatever is making the sound (Spotify, a video, a game), the computer's volume is the one that counts.
        if (self.music is None or not self.music.is_playing()) and self.spotify is not None and self.spotify.supported:
            up = intent.args["direction"] == "up"
            self.spotify.volume(up)
            return Reply("Turned the computer's volume up." if up else "Turned the computer's volume down.", speak="")
        if self.music is None:
            return Reply("Music isn't set up.")
        v = self.music.change_volume(0.1 if intent.args["direction"] == "up" else -0.1)
        return Reply(f"Volume {round(v * 100)} percent.", speak="")

    # ------------------------------------------------------------------- misc
    def _do_pause_listening(self, intent: Intent, now: datetime) -> Reply:
        return Reply("Okay, I've stopped listening. Click the microphone when you need me.", after="pause")

    def _do_get_time(self, intent: Intent, now: datetime) -> Reply:
        if intent.args.get("what") == "date":
            return Reply(f"It's {now:%A}, {now:%B} {now.day}, {now.year}.")
        return Reply(f"It's {now.strftime('%I:%M %p').lstrip('0')}.")

    def _do_dismiss(self, intent: Intent, now: datetime) -> Reply:
        return Reply("Okay.", speak="", after="dismiss")

    def _do_help(self, intent: Intent, now: datetime) -> Reply:
        return Reply(HELP_TEXT)

    def _do_chat(self, intent: Intent, now: datetime) -> Reply:
        reply = intent.args.get("reply") or ""
        return Reply(reply) if reply else self._do_unknown(intent, now)

    def _do_unknown(self, intent: Intent, now: datetime) -> Reply:
        return Reply(CANT_DO, speak=CANT_DO_ALOUD)

    # -------------------------------------------------------------- follow-up
    def _continue(self, text: str, now: datetime) -> Reply:
        p = self._pending
        assert p is not None
        norm = rules.normalize(text)
        if p.missing == "confirm_files":
            answer = self._files_answer(p, norm, now)
            if answer is not None:
                return answer
        if p.missing == "which_folder" and (where := tidy._places(norm)):
            self._pending = None
            return self._do_sort_files(Intent("sort_files", {**p.intent.args, "folder": where}), now)
        if p.missing.startswith("screen_"):
            return self._continue_screen(p, text, norm, now)
        if p.missing == "which_chat" and (answer := self._which_chat(p, text, now)) is not None:
            return answer
        if p.missing == "message_allow" and rules.said_yes(norm):
            self._pending = None
            self.set_setting("message_apps", sorted({*(self.setting("message_apps") or []), p.intent.args["app"]}))
            return self._dispatch(p.intent, now)
        if p.missing == "checklist_title" and not re.match(r"(?:cancel|never ?mind|forget it)\b", norm, re.I) and not rules.CANCEL_WORDS.fullmatch(norm):
            return self._continue_checklist(p, text, norm, now)  # "no sugar" is a task, "no" isn't
        if rules.CANCEL_WORDS.match(norm) and p.missing != "confirm_delete":
            self._pending = None
            return Reply("Okay, cancelled.")

        if p.missing.startswith("routine_"):
            return self._continue_routine(p, text, norm, now)
        if p.missing == "checklist_which":
            return self._continue_checklist(p, text, norm, now)

        if p.missing == "choose_move":
            m = re.search(r"\b(\d|one|two|three|four|five|first|second|third|fourth|fifth|last)\b", norm.lower())
            i = (int(m[1]) if m[1].isdigit() else NUM_WORDS[m[1]]) if m else 0
            i = len(p.options) if i == -1 else i
            if 1 <= i <= len(p.options):
                return self._move_this(p.options[i - 1], p.intent, now)

        if p.missing == "choose_file":
            low = norm.lower()
            m = re.search(r"\b(\d|one|two|three|four|five|first|second|third|fourth|fifth|top|last)\b", low)
            wants = re.search(r"\b(open|show|reveal|folder|where|that|it|number)\b", low) or m
            if wants:
                reveal = bool(re.search(r"\b(show|reveal|folder|where|explorer)\b", low))
                i = 1
                if m:
                    tok = m.group(1)
                    i = int(tok) if tok.isdigit() else NUM_WORDS[tok]
                    if i == -1:
                        i = len(p.options)
                if 1 <= i <= len(p.options):
                    return self._open_hit(p.options[i - 1], reveal)
                return self._ask(p, f"Please say a number from 1 to {len(p.options)}, or say cancel.")

        if p.missing == "confirm_guess":
            self._pending = None
            if rules.said_yes(norm):
                reply = self._dispatch(validate(p.intent), now)
                return self._learn(p.heard, p.options[0], reply) if p.options and p.heard else reply
            if self.understanding.plan(text):
                return self._new_request(text, now)
            return Reply("Okay. Tell me again in other words.")

        if p.missing == "site_query" and not self.understanding.plan(text):
            self._pending = None
            query = re.sub(r"^(?:(?:search|look)(?: up| it)?(?: for)?|play|find|put on|watch)\s+", "", norm, flags=re.I)[:100]
            return self._dispatch(validate(Intent("site_search", {**p.intent.args, "query": query})), now)
        if p.missing == "message_allow":
            self._pending = None
            return self._new_request(text, now) if self.understanding.plan(text) else Reply("Okay, I didn't touch it.", stop=True)

        # A clearly new, different request replaces the pending question.
        new = rules.match_move(text) or rules.match(text)
        # Nothing gets deleted then: only a yes does that.
        if new is not None and new.action != p.intent.action and not (
                p.missing == "confirm_delete" and rules.said_yes(norm)):
            self._pending = None
            return self._new_request(text, now)

        p.tries += 1
        if p.tries > MAX_FOLLOWUPS:
            self._pending = None
            return Reply("Sorry, I still couldn't work that out, so I didn't do anything. Please try again.")

        if p.missing in ("time", "ampm", "day", "past"):
            if new is not None and new.action in ("create_reminder", "add_deadline"):
                self._pending = None
                return self._new_request(text, now)
            answer = parse_when(norm, now)
            if p.missing == "day":
                if re.search(r"\b(yes|yeah|yep|sure|ok|okay)\b", norm.lower()) and answer.day is None:
                    answer = When(day=now.date() + timedelta(days=1))
                merged = When(day=answer.day, hour=p.when.hour, minute=p.when.minute, meridiem=p.when.meridiem).merged(answer)
            elif p.missing == "past":
                merged = answer
            else:
                merged = p.when.merged(answer)
            if merged == p.when:
                res = resolve(merged, now)
                return self._ask(p, f"Sorry, I didn't get that. {res.question or 'When?'}")
            self._pending = None
            finish = {"add_deadline": self._do_add_deadline,
                      "followup_move": self._do_followup_move}.get(p.intent.action, self._do_create_reminder)
            reply = finish(p.intent, now, when=merged)
            if self._pending is not None:
                self._pending.tries = p.tries
            return reply

        if p.missing == "title":
            title = strip_when(norm) or norm
            if not title:
                return self._ask(p, "What's the deadline for?")
            p.intent.args["title"] = title[:200]
            self._pending = None
            return self._do_add_deadline(p.intent, now, when=p.when.merged(parse_when(norm, now)))

        if p.missing == "text":
            subject = re.sub(r"^(?:to|that|about)\s+", "", norm, flags=re.I).strip()
            if not subject:
                return self._ask(p, "What should I remind you about?")
            extra = parse_when(subject, now)
            subject = strip_when(subject) or subject
            p.intent.args["text"] = subject[:200]
            self._pending = None
            return self._do_create_reminder(p.intent, now, when=p.when.merged(extra))

        if p.missing == "confirm_delete":
            self._pending = None
            if rules.said_yes(norm):
                if p.intent.action == "checklist_remove":
                    self.db.remove_checklist_task(p.options[0].id)
                    return Reply(f"Removed {p.options[0].title} from your checklist.")
                if p.intent.action == "delete_deadline":
                    n = sum(1 for d in p.options if self.db.delete_deadline(d.id))
                    return Reply("Deleted." if n == 1 else f"Deleted {n} deadlines.")
                n = sum(1 for r in p.options if self.db.delete_reminder(r.id))
                return Reply("Deleted." if n == 1 else f"Deleted {n} reminders.")
            return Reply("Okay, I didn't delete anything.")

        if p.missing == "choose_move":
            return self._ask(p, f"Please say a number from 1 to {len(p.options)}, or say cancel.")

        if p.missing == "choose_delete":
            m = re.search(r"\b(\d|one|two|three|four|five|first|second|third|fourth|fifth)\b", norm.lower())
            idx_map = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "first": 1, "second": 2,
                       "third": 3, "fourth": 4, "fifth": 5}
            if m:
                tok = m.group(1)
                i = int(tok) if tok.isdigit() else idx_map[tok]
                if 1 <= i <= len(p.options):
                    r = p.options[i - 1]
                    what = (f"the deadline for {r.title}" if p.intent.action == "delete_deadline"
                            else f"the reminder to {self._subject(r.text)}")
                    return self._ask(
                        Pending(p.intent, "confirm_delete", options=[r]),
                        f"Delete {what} {describe(r.due_at, now)}? Say yes to confirm.",
                    )
            return self._ask(p, f"Please say a number from 1 to {len(p.options)}, or say cancel.")

        if p.missing == "delete_target":
            self._pending = None
            if p.intent.action == "delete_deadline":
                return self._do_delete_deadline(Intent("delete_deadline", {"target": norm}), now)
            return self._do_delete_reminder(Intent("delete_reminder", {"target": norm}), now)

        if p.missing == "choose_app":
            low = norm.lower()
            m = re.search(r"\b(\d|one|two|three|four|five|first|second|third|fourth|fifth)\b", low)
            idx_map = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "first": 1, "second": 2,
                       "third": 3, "fourth": 4, "fifth": 5}
            if m:
                tok = m.group(1)
                i = int(tok) if tok.isdigit() else idx_map[tok]
                if 1 <= i <= len(p.options):
                    return self._launch(p.options[i - 1])
            found = applist.match(norm, p.options)
            if len(found) == 1:
                return self._launch(found[0])
            return self._ask(p, "Please say the app's name or number, or say cancel.")

        if p.missing == "close_which":
            self._pending = None
            m = re.fullmatch(r"(?:the\s+)?(one|two|three|four|five|first|second|third|fourth|fifth|last|\d)(?:\s+one)?", norm.lower())
            if m and p.options:
                i = int(m.group(1)) if m.group(1).isdigit() else NUM_WORDS[m.group(1)]
                i = len(p.options) if i == -1 else i
                if 1 <= i <= len(p.options):
                    return self._close_one(p.options[i - 1])
            return self._close_one(re.sub(r"^(?:close|quit|the)\s+", "", norm, flags=re.I)[:40])

        if p.missing == "search_query":
            self._pending = None
            return self._do_find_files(Intent("find_files", {"query": norm[:100]}), now)

        if p.missing == "music_query":
            self._pending = None
            if p.intent.args.get("playlist"):  # "Which playlist?" "the gym one": still a playlist, not a song called that
                hit = rules.match_playlist(f"play {norm}")
                name = (hit.args.get("query", "") if hit is not None else "") or re.sub(r"^(?:(?:the|my|play)\s+)+(?=\S)|\s+(?:one|please)$", "", norm, flags=re.I)
                return self._do_music_play(Intent("music_play", {**p.intent.args, "query": name[:100]}), now)
            return self._do_music_play(Intent("music_play", {"query": norm[:100]}), now)

        if p.missing == "confirm_files":
            return self._ask(p, "Should I move them? Say yes or no, or something like: only the pictures.")
        if p.missing == "which_folder":
            return self._ask(p, "Please say Downloads, Desktop or Documents, or say cancel.")

        self._pending = None
        return Reply("Sorry, something went wrong. Please try again.")

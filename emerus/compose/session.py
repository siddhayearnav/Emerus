"""One email or message from the first word to "sent".

A state machine without threads or windows. It is told what you said and how long you've been
quiet, and answers with what to say. The voice thread runs it; the card on screen shows snapshot().

What can send something: only a whole sentence that means yes, in answer to "Should I send it?",
or the Send button on the card. Any change after that question asks it again.
The draft is only in memory. Emerus keeps no copy, and doesn't write down who you wrote to
unless you gave a name and its address, which is saved so you don't have to spell it again.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Callable, Optional

from emerus.compose import address, talk
from emerus.compose.chats import Chats
from emerus.compose.files import File, FileError, Files
from emerus.compose.mailer import MailError
from emerus.control import safety

log = logging.getLogger("emerus.compose")

TO, CC, SUBJECT, BODY, REVIEW = "to", "cc", "subject", "body", "review"
WHO, PICK = "who", "pick"  # for messages: which chat
FILE, PICK_FILE = "file", "pick_file"  # which file to attach
MOST = 20_000  # letters in one email
PARK_AFTER = 30.0  # seconds of quiet before the microphone goes off and the draft waits
SPOKEN_BODY = 45  # words. A longer text is on the card, so it isn't read out
NOT_SURE = "Say send it, or tell me what to change."


@dataclass
class Say:
    text: str = ""
    speak: Optional[str] = None  # None = the text, "" = only shown
    after: str = ""  # "copy" the text, or fill it in in "gmail"

    @property
    def aloud(self) -> str:
        return self.text if self.speak is None else self.speak


@dataclass
class Draft:
    kind: str = "mail"  # or "message"
    to: list[str] = field(default_factory=list)
    cc: list[str] = field(default_factory=list)
    bcc: list[str] = field(default_factory=list)
    subject: Optional[str] = None  # None: not asked yet
    body: str = ""
    app: str = ""
    who: str = ""  # as you said it
    chat: str = ""  # the chat's real name
    files: list[File] = field(default_factory=list)


class ChatError(Exception):
    pass


class Composer:
    """`chats` sends messages in an app: find(who) -> names, open(name), write(text), send(). None: Emerus can't there."""

    def __init__(self, mailer, get: Callable[[str], object], set_: Callable[[str, object], None],
                 chats: Callable[[str], Optional[object]] = lambda _app: None, on_change: Callable[[dict], None] = lambda _d: None,
                 working: Callable[[str], None] = lambda _t: None, files: Optional[Files] = None):
        self.mailer, self.get, self.set, self.chats, self.on_change, self.working = mailer, get, set_, chats, on_change, working
        self.files = files or Files(get)
        self.people = None  # how names are usually spelled (emerus.assistant.people.People)
        self.draft: Optional[Draft] = None
        self.step = ""
        self.listening = False  # False while the draft waits for "continue the email"
        self.busy = False
        self.note = ""
        self._need: list[tuple[str, str]] = []  # (to/cc/bcc, name) people without an address
        self._undo: list[str] = []
        self._new: dict[str, str] = {}  # names you gave an address for in this email
        self._options: list[str] = []
        self._want: list[str] = []  # files you asked for that aren't attached yet
        self._found: list[File] = []  # the ones it can be
        self._back = ""  # where you were when you asked for a file
        self._quiet_review = False  # the question came because you paused, not because you said you're done
        self._quiet = 0.0
        self._thrown: Optional[tuple[Draft, str]] = None  # the last one you cancelled, until Emerus closes or you start another
        self._written = None  # what was last put into the app's own message box

    # -------------------------------------------------------------- for the card
    @property
    def active(self) -> bool:
        return self.draft is not None and self.listening

    @property
    def asking(self) -> bool:
        """Has it asked something you haven't answered? "Go ahead" isn't a question."""
        return self.active and self.step not in ("", BODY)

    @property
    def has_draft(self) -> bool:
        return self.draft is not None

    def snapshot(self) -> dict:
        d = self.draft
        if d is None:
            return {"open": False, "note": self.note}
        return {"open": True, "kind": d.kind, "to": list(d.to), "cc": list(d.cc), "bcc": list(d.bcc), "subject": d.subject or "", "body": d.body,
                "app": talk.APPS.get(d.app, ""), "chat": d.chat or d.who, "step": self.step, "listening": self.listening, "busy": self.busy, "note": self.note,
                "files": [f.name for f in d.files], "need": self._need[0][1] if self._need else "", "can_send": self._ready() and self._can_send(), "options": list(self._options)}

    def _tell(self, note: str = "") -> None:
        self.note = note
        self.on_change(self.snapshot())

    def _say(self, text: str, speak: Optional[str] = None, after: str = "") -> Say:
        self._quiet = 0.0
        # The card already shows the email itself, so there it's enough to ask.
        self._tell("Should I send it?" if text.endswith("Should I send it?") else text)
        return Say(text, speak, after)

    # --------------------------------------------------------------- starting
    def start_mail(self, said: str) -> Say:
        if self.draft is not None:
            return self._already()
        asked = talk.mail(said) or talk.Asked()
        self._begin(Draft("mail", subject=asked.subject, body=talk.join("", asked.body)))
        for kind in ("to", "cc", "bcc"):
            for who in getattr(asked, kind):
                self._person(kind, who)
        self._want = list(asked.files)
        return self._next()

    def start_message(self, app: str, who: str = "", text: str = "") -> Say:
        if self.draft is not None:
            return self._already()
        self._begin(Draft("message", app=app, who=who, body=talk.join("", text)))
        return self._find(who) if who else self._next()

    def _already(self) -> Say:
        self.listening = True
        kind = self._noun()
        return self._say(f"You still have {'an' if kind == 'email' else 'a'} {kind} open. Finish it, or say cancel the {kind}.")

    def _begin(self, d: Draft) -> None:
        self.draft, self.listening, self.busy = d, True, False
        self._need, self._undo, self._new, self._options, self._written = [], [], {}, [], None
        self._want, self._found, self._back = [], [], ""
        self._quiet, self._quiet_review = 0.0, False
        self.step, self._thrown = "", None

    def _noun(self) -> str:
        return "email" if self.draft is not None and self.draft.kind == "mail" else "message"

    # ----------------------------------------------------------- people
    def _contacts(self) -> dict[str, str]:
        saved = self.get("mail_contacts")
        return {str(k): str(v) for k, v in saved.items() if address.valid(str(v))} if isinstance(saved, dict) else {}

    def _person(self, kind: str, said: str) -> bool:
        """Add someone by address or by a name you used before. Unknown names are asked about."""
        a = address.heard(said, self.people) or self._new.get(self._key(said)) or self._contacts().get(self._key(said))
        if a is None:
            self._need.append((kind, said.strip(" .,")))
            return False
        for other in (self.draft.to, self.draft.cc, self.draft.bcc):
            if a in other:
                other.remove(a)
        getattr(self.draft, kind).append(a)
        return True

    def names(self) -> list[str]:
        """Names you use for people and chats, so the speech model expects them."""
        chats = self.get("chat_names")
        return [n.title() for n in self._contacts()] + [k.partition(":")[2] for k in (chats if isinstance(chats, dict) else {})] \
            + (self._options if self.step == PICK else [])

    @staticmethod
    def _key(name: str) -> str:
        return re.sub(r"[^\w ]+", "", name.lower()).strip()

    # -------------------------------------------------------------- the next question
    def _next(self, lead: str = "") -> Say:
        """Ask for whatever is missing. With nothing missing, it's time for the text, or for the last question."""
        d, lead = self.draft, lead + " " if lead else ""
        if d.kind == "message":
            if not d.chat:
                self.step = WHO
                return self._say(f"{lead}Who should I message on {talk.APPS[d.app]}?")
        elif self._need:
            self.step = TO
            who = self._need[0][1]
            if re.search(r"@|\bat\b|\bdot\b", who):  # it was meant to be an address
                return self._say(f"{lead}I didn't get that address: {who}. Say it again, or type it on the card.", "I didn't get that address. Say it again?")
            return self._say(f"{lead}What's {who[:1].upper() + who[1:]}'s email address?")
        elif not d.to:
            self.step = TO
            return self._say(f"{lead}Who is it to?")
        elif d.subject is None:
            self.step = SUBJECT
            return self._say(f"{lead}What's the subject?")
        elif self._want:
            return self._attach(self._want.pop(0), lead)
        if d.body:
            return self._review(lead)
        self.step = BODY
        return self._say(f"{lead}Go ahead.")

    def _review(self, lead: str = "", again: bool = False) -> Say:
        d = self.draft
        self.step = REVIEW
        self._quiet_review = False
        if not self._ready():
            return self._next()
        words = d.body.split()
        text = d.body.replace("\n", " ") if len(words) <= SPOKEN_BODY else f"The text is on the screen, {len(words)} words."
        if not self._can_send():
            if d.kind == "mail":
                return self._say(f"{lead}Your Gmail isn't linked yet, so I can't send it myself. Should I open it in Gmail, filled in, so you can press Send?"
                                 + (f" You'll have to attach {self._file_names()} there." if d.files else ""))
            return self._say(f"{lead}I can't press Send in {talk.APPS[d.app]}. Should I copy the text so you can paste it?")
        if again:
            return self._say(f"{lead}Should I send it?")
        if d.kind == "message":
            return self._say(f"{lead}To {d.chat}: {text} Should I send it?")
        cc = "".join(f", {k} {self._names(getattr(d, k))}" for k in ("cc", "bcc") if getattr(d, k))
        cc_aloud = "".join(f", {'c c' if k == 'cc' else 'b c c'} {self._names(getattr(d, k), True)}" for k in ("cc", "bcc") if getattr(d, k))
        about = f"Subject: {d.subject}." if d.subject else "No subject."
        if d.files:
            text += ("" if text.rstrip().endswith((".", "!", "?")) else ".") + f" With {self._file_names()} attached."
        aloud = text.replace(f" With {self._file_names()} attached.", f" With {self._file_names(True)} attached.") if d.files else text
        return self._say(f"{lead}To {self._names(d.to)}{cc}. {about} {text} Should I send it?",
                         f"{lead}To {self._names(d.to, True)}{cc_aloud}. {about} {aloud} Should I send it?")

    def _file_names(self, aloud: bool = False) -> str:
        return " and ".join(f.aloud if aloud else f.name for f in self.draft.files)

    @staticmethod
    def _names(who: list[str], aloud: bool = False) -> str:
        return " and ".join(address.aloud(a) if aloud else a for a in who)

    def _ready(self) -> bool:
        d = self.draft
        return d is not None and bool(d.body.strip()) and not self._need and (bool(d.chat) if d.kind == "message" else bool(d.to))

    def _can_send(self) -> bool:
        d = self.draft
        return self.mailer.linked() if d.kind == "mail" else self.chats(d.app) is not None

    # --------------------------------------------------------------- what you say
    def hear(self, said: str) -> Say:
        self._quiet = 0.0
        said = said.strip()
        if self.draft is None or not said:
            return Say()
        if self.step in (FILE, PICK_FILE) and re.match(r"^(?:cancel|never ?mind|forget it|skip(?: it)?|none|no|nope|nothing|leave it)[\s.!]*$", said, re.I):
            return self._no_file()  # just the file, not the whole email
        if talk.CANCEL.match(said):
            return self.cancel()
        if talk.LATER.match(said) and self.step != BODY:
            return self.park()
        return getattr(self, f"_in_{self.step}")(said)

    def _in_to(self, said: str) -> Say:
        d, need = self.draft, self._need
        words = re.sub(r"^(?:it'?s|to|send it to|the address is|it is|that'?s|no)[\s,]+", "", said, flags=re.I)
        if self._later(said):
            return self._next("Okay.")
        if need:
            kind, name = need[0]
            a = address.heard(words, self.people) or self._contacts().get(self._key(words))
            if a is None:
                if (e := talk.edit(said)) and e.what in ("to", "drop"):
                    self._need.pop(0)
                    return self._edit(e)
                return self._say("I didn't get that. Say it like maya dot k at gmail dot com, or type it on the card.")
            need.pop(0)
            if not re.search(r"@|\bat\b|\bdot\b", name) and address.heard(words, self.people):
                self._new[self._key(name)] = a
            self._person(kind, a)
            return self._next()
        asked = talk._fields(words, "to")
        d.subject = asked.subject or d.subject
        for kind in ("to", "cc", "bcc"):
            for who in getattr(asked, kind):
                self._person(kind, who)
        return self._next()

    def _later(self, said: str) -> bool:
        """"Attach my report" while it still asks for something else: that comes first, then the file."""
        e = talk.attach(said)
        if e is None or e.what != "attach" or e.other or self.draft.kind != "mail":
            return False
        self._want += talk._files(e.value)
        return True

    def _in_subject(self, said: str) -> Say:
        if self._later(said):
            return self._next("Okay.")
        if e := talk.edit(said):
            return self._edit(e)
        words = re.sub(r"^(?:the subject is|it'?s|subject)[\s,:]+", "", said, flags=re.I)
        self.draft.subject = "" if talk.NONE.match(words) else talk.subject(words)
        return self._next()

    def _in_who(self, said: str) -> Say:
        return self._find(re.sub(r"^(?:it'?s|to|message|text)\s+", "", said.strip(" .,!?"), flags=re.I))

    def _in_pick(self, said: str) -> Say:
        i = talk.choice(said, self._options)
        if i is None and (alike := Chats(self._options).match(said))[1]:
            i = self._options.index(alike[0][0])
        if i is None:
            return self._find(said.strip(" .!?"))
        if i >= 0:
            return self._open(self._options[i])
        self._options = []
        return self._next()

    # ------------------------------------------------------------- files
    def _attach(self, said: str, lead: str = "", maybe: bool = False) -> Optional[Say]:
        """Find the file and attach it, or ask which. `maybe`: None if there's no such file, because the words
        may belong in the text."""
        d = self.draft
        if d.kind != "mail":
            return self._say("I can only attach files to emails. " + (NOT_SURE if self.step == REVIEW else "Go ahead."))
        if self.step in (BODY, REVIEW):
            self._back = self.step
        name = talk.file_name(said)
        if not name:
            self.step = FILE
            return self._say(f"{lead}Which file should I attach?")
        self._tell(f"Looking for {name}…")
        try:
            found, sure = self.files.find(name)
        except FileError as e:
            return None if maybe else self._after_file(f"{lead}{e}")
        if not found:
            if maybe:
                return None
            self.step = FILE
            return self._say(f"{lead}I couldn't find {name} in your search folders. Say its name again, click Attach, or say skip.")
        if sure and not safety.secret(found[0].name):  # a passport or bank card is asked about first
            return self._add_file(found[0], lead)
        if maybe and self._back == BODY and self.step == BODY:
            return None
        self._found, self.step = found, PICK_FILE
        if len(found) == 1:
            return self._say(f"{lead}Do you mean {found[0].name} in {found[0].where}?", f"{lead}Do you mean {found[0].aloud}?")
        return self._say(f"{lead}Which one? " + ", ".join(f"{i + 1}: {f.name} in {f.where}" for i, f in enumerate(found)) + ".",
                         f"{lead}Which one? " + ", ".join(f"{i + 1}: {f.aloud} in {f.where}" for i, f in enumerate(found)) + ".")

    def _add_file(self, f: File, lead: str = "") -> Say:
        d = self.draft
        if any(x.path == f.path for x in d.files):
            return self._after_file(f"{lead}{f.name} is already attached.")
        try:
            self.files.check(f, sum(x.size for x in d.files))
        except FileError as e:
            return self._after_file(f"{lead}{e}")
        d.files.append(f)
        return self._after_file(f"{lead}Attached {f.name}.", f"{lead}Attached {f.aloud}.")

    def _after_file(self, text: str, aloud: str = "") -> Say:
        """Back to where you were: dictating, the last question, or whatever is still missing."""
        back, self._back, self._found = self._back, "", []
        if self._want:
            self._back = back
            return self._attach(self._want.pop(0), text + " ")
        if back == BODY:
            self.step = BODY
            say = self._say(f"{text} Go on.", f"{aloud or text} Go on.")
        elif back == REVIEW:
            self.step, self._quiet_review = REVIEW, False
            say = self._say(f"{text} Should I send it?", f"{aloud or text} Should I send it?") if self._ready() else self._next(text)
        else:
            say = self._next(text)
            if aloud:
                say.speak = say.aloud.replace(text, aloud, 1)
        return say

    def _no_file(self) -> Say:
        return self._after_file("Okay, no file.")

    def _in_file(self, said: str) -> Say:
        e = talk.attach(said)
        return self._attach(e.value if e and e.what == "attach" else re.sub(r"^(?:it'?s|the one called|it is)\s+", "", said, flags=re.I))

    def _in_pick_file(self, said: str) -> Say:
        i = talk.choice(said, [f.name for f in self._found])
        if i is None:
            spoken = [n for n, f in enumerate(self._found) if self._key(f.where) == self._key(re.sub(r"^(?:the one )?(?:in|from) (?:the )?", "", said, flags=re.I))]
            i = spoken[0] if len(spoken) == 1 else None
        if i is None:
            return self._in_file(said)
        if i < 0:
            self.step, self._found = FILE, []
            return self._say("Okay. Which file, then? Or say skip.")
        return self._add_file(self._found[i])

    def _file_edit(self, said: str, writing: bool = False) -> Optional[Say]:
        """"Attach ..." or "remove the attachment". None: that isn't what you said."""
        e = talk.attach(said, writing)
        if e is None:
            return None
        if e.what == "attach":
            names = talk._files(e.value)
            say = self._attach(names[0], maybe=bool(e.other))
            if say is not None and len(names) > 1:
                self._want += names[1:]
                if self.step not in (FILE, PICK_FILE):
                    self._back = self._back or (BODY if self.step == BODY else REVIEW)
                    return self._after_file(say.text.replace(" Go on.", "").replace(" Should I send it?", ""))
            return say
        d = self.draft
        if not d.files:
            return None if writing else self._say("There's no file attached." + (" Should I send it?" if self.step == REVIEW and self._ready() else ""))
        gone = [f for f in d.files if not e.value or all(w in f.aloud.lower() for w in e.value.lower().split() if w not in ("my", "the"))]
        if not gone:
            return None
        return self._drop_files(gone)

    def _drop_files(self, gone: list[File]) -> Say:
        d = self.draft
        d.files = [f for f in d.files if f not in gone]
        self._back = self.step if self.step in (BODY, REVIEW) else ""
        return self._after_file("Okay, " + " and ".join(f.name for f in gone) + (" isn't" if len(gone) == 1 else " aren't") + " attached any more.")

    def attach_path(self, path: str) -> Optional[Say]:
        """The Attach button on the card."""
        if self.draft is None or self.draft.kind != "mail" or self.busy:
            return None
        if self.step in (BODY, REVIEW):
            self._back = self.step
        try:
            return self._add_file(self.files.by_hand(path))
        except FileError as e:
            return self._after_file(str(e))

    def drop_file(self, i: int) -> Optional[Say]:
        d = self.draft
        return self._drop_files([d.files[i]]) if d is not None and not self.busy and i in range(len(d.files)) else None

    def _in_body(self, said: str) -> Say:
        d = self.draft
        if talk.DONE.match(said):
            return self._review() if d.body.strip() else self._say("There's no text yet. Go ahead.")
        if d.kind == "mail" and (say := self._file_edit(said, writing=True)) is not None:
            return say
        if e := talk.edit(said, d.body):
            return self._edit(e, writing=True)
        words, done = talk.split_done(said)
        if words:
            self._add(words)
        problem = self._show()
        if problem:
            return problem
        if done:
            return self._review() if d.body.strip() else self._say("There's no text yet. Go ahead.")
        self._tell()
        return Say()

    def _in_review(self, said: str) -> Say:
        d = self.draft
        if talk.YES.match(said):
            return self.send()
        if talk.NO.match(said):
            self._quiet_review = False
            return self._say("Okay, not sent. What should I change?")
        if (say := self._file_edit(said)) is not None:
            return say
        t = re.sub(r"^(?:no|wait|actually)[\s,.]+", "", said, flags=re.I)
        if e := talk.edit(t, d.body):
            return self._edit(e)
        if (who := talk.drop_who(t)) and (gone := [f for f in d.files if re.sub(r"^(?:my|the) | (?:file|document)$", "", self._key(who)) in f.aloud.lower()]):
            return self._drop_files(gone)
        if (who := talk.drop_who(t)) and self._remove(who):
            return self._review("Okay.", again=True) if d.to else self._next("Okay.")
        if (extra := talk.more(t)) is None and self._quiet_review and len(said.split()) >= 3:
            extra = said  # you only paused, and went on
        if extra:
            words, _ = talk.split_done(extra)
            self._add(words)
            return self._show() or (self._back_to_body() if self._quiet_review else self._review("Added.", again=True))
        return self._say(NOT_SURE)

    def _back_to_body(self) -> Say:
        self.step = BODY
        self._tell()
        return Say()

    # ----------------------------------------------------------- changing it
    def _add(self, words: str) -> None:
        d = self.draft
        self._undo.append(d.body)
        d.body = talk.join(d.body, words)[:MOST]

    def _edit(self, e: talk.Edit, writing: bool = False) -> Say:
        d = self.draft
        if e.what == "go_on":
            self.step = BODY
            return self._say("Go ahead.")
        if e.what == "undo":
            if not self._undo:
                return self._say("There's nothing to take back.")
            d.body = self._undo.pop()
        elif e.what == "clear":
            self._undo.append(d.body)
            d.body = ""
            self._show()
            self.step = BODY
            return self._say("Okay, from the top. Go ahead.")
        elif e.what == "swap":
            self._undo.append(d.body)
            new = re.sub(r"[.]$", "", e.other)
            d.body = re.sub(rf"(?<!\w){re.escape(e.value)}(?!\w)", lambda _m: new, d.body, flags=re.I)
        elif e.what == "body":
            self._undo.append(d.body)
            d.body = talk.join("", e.value)
        elif d.kind == "message":
            if e.what != "to":
                return self._say("A message has no subject or cc. " + (NOT_SURE if self.step == REVIEW else "Go ahead."))
            d.chat = ""
            return self._find(e.value)
        elif e.what == "subject":
            d.subject = talk.subject(e.value)
        elif e.what == "drop":
            if e.value == "subject":
                d.subject = ""
            else:
                getattr(d, e.value).clear()
        else:
            kind = e.what.removeprefix("add_")
            if e.what == kind:
                getattr(d, kind).clear()
            for who in talk.people(e.value):
                self._person(kind, who)
            if self._need:
                return self._next()
        if problem := self._show():
            return problem
        if writing and self.step == BODY:
            return self._say("Okay.", "" if e.what in ("undo", "swap") else None)
        if not self._ready():
            return self._next("Okay.")
        what = {"subject": f"The subject is now: {d.subject}." if d.subject else "No subject now."}.get(e.what)
        if what is None and e.what in ("to", "cc", "bcc", "add_to", "add_cc", "add_bcc"):
            kind = e.what.removeprefix("add_")
            label = {"to": "To", "cc": "Cc", "bcc": "Bcc"}[kind]
            text = f"{label} {self._names(getattr(d, kind))}. Should I send it?"
            self.step = REVIEW
            return self._say(text, f"{label} {self._names(getattr(d, kind), True)}. Should I send it?")
        if what is None and e.what in ("swap", "body", "undo") and len(d.body.split()) <= SPOKEN_BODY:
            what = f"Now it says: {d.body}"
        return self._review(what or "Okay.", again=True)

    def _remove(self, who: str) -> bool:
        a = address.heard(who, self.people) or self._new.get(self._key(who)) or self._contacts().get(self._key(who))
        lists = [x for x in (self.draft.to, self.draft.cc, self.draft.bcc) if a in x]
        for x in lists:
            x.remove(a)
        return bool(lists)

    def typed(self, what: str, value: str) -> Optional[Say]:
        """You changed something on the card by hand. Sending is then asked again."""
        d = self.draft
        if d is None or self.busy:
            return None
        self._quiet = 0.0
        if what == "body":
            if value == d.body:
                return None
            self._undo.append(d.body)
            d.body = value[:MOST]
            self._written = None if d.kind == "message" else self._written
        elif what == "subject":
            d.subject = talk.subject(value) if value.strip() else ""
        elif what in ("to", "cc", "bcc"):
            people = [p for p in re.split(r"[,;\s]+", value.lower()) if p]
            bad = [p for p in people if not address.valid(p)]
            if bad:
                self._tell(f"{bad[0]} isn't a full email address.")
                return None
            if what == "to" and self._need and people and not re.search(r"@|\bat\b|\bdot\b", self._need[0][1]):
                self._new[self._key(self._need[0][1])] = people[-1]
            setattr(d, what, list(dict.fromkeys(people)))
            self._need = [n for n in self._need if n[0] != what]
        if self.step in (TO, SUBJECT, FILE, PICK_FILE) and self._ready() is False and self.listening:
            return self._next()
        self._tell()
        return None

    # -------------------------------------------------------------- quiet
    def quiet(self, seconds: float) -> Optional[Say]:
        """Nothing was said for `seconds` more. A pause after the text means you're done."""
        self._quiet += seconds
        if self.draft is None:
            return None
        if self.step == BODY and self._ready() and self._quiet >= float(self.get("compose_pause_seconds") or 8):
            say = self._review()
            self._quiet_review = True
            return say
        return self.park() if self._quiet >= PARK_AFTER else None

    def park(self) -> Say:
        self.listening = False
        kind = self._noun()
        return self._say(f"I kept your {kind}. Say continue the {kind} when you're ready.", "")

    def resume(self) -> Say:
        if self.draft is None and self._thrown is not None:  # "cancel" was a mistake, or misheard
            self.draft, self.step, self._thrown = *self._thrown, None
        if self.draft is None:
            return Say("There's no email or message open.")
        self.listening = True
        if self.step == REVIEW:
            return self._review()
        if self.step == BODY and self.draft.body:
            return self._say("Go on.")
        return self._next()

    def cancel(self) -> Say:
        d, kind = self.draft, self._noun()
        if d is None:
            return Say()
        if d.kind == "message" and self._written and (chats := self.chats(d.app)) is not None:
            try:
                chats.write("")  # take the text out of the box again
            except ChatError as e:
                log.info("Couldn't empty the message box: %s", e)
        self._thrown = (d, self.step)
        self.draft, self.listening, self._written = None, False, None
        return self._say(f"Okay, {kind} cancelled. Nothing was sent. Say continue the {kind} to get it back.", f"Okay, {kind} cancelled.")

    # ------------------------------------------------------------- messages in an app
    def _find(self, who: str) -> Say:
        d = self.draft
        d.who, d.chat, self._options = who, "", []
        chats = self.chats(d.app)
        if chats is None:  # Emerus can't use this app itself: you paste the text
            d.chat = who
            return self._next()
        self.working(f"Looking for {who} in {talk.APPS[d.app]}…")
        try:
            found, sure = self.look(chats, d.app, who)
        except ChatError as e:
            return self._stuck(str(e))
        if not found:
            self.step = WHO
            return self._say(f"I couldn't find {who} in {talk.APPS[d.app]}. Who should I message?")
        if len(found) == 1 and not sure:
            self._options, self.step = found, PICK
            return self._say(f"Do you mean {found[0]}?")
        if len(found) > 1:
            self._options, self.step = found[:5], PICK
            return self._say("Which one? " + ", ".join(f"{i + 1}: {n}" for i, n in enumerate(self._options)) + ".")
        return self._open(found[0])

    def look(self, chats, app: str, who: str) -> tuple[list[str], bool]:
        """(the chats this can be, sure). A name you picked a chat for before is that chat."""
        names = self.get("chat_names")
        known = names.get(f"{app}:{self._key(who)}") if isinstance(names, dict) else None
        if known:
            return [known], True
        found = chats.find(who)
        return found[:5], getattr(chats, "sure", True)

    def learn(self, app: str, who: str, chat: str) -> None:
        if self._key(chat) != self._key(who):  # "gsqa 2" was that chat: no need to ask next time
            names = self.get("chat_names")
            self.set("chat_names", {**(names if isinstance(names, dict) else {}), f"{app}:{self._key(who)}": chat})

    def _open(self, name: str) -> Say:
        d = self.draft
        self.working(f"Opening {name} in {talk.APPS[d.app]}…")
        try:
            self.chats(d.app).open(name)
        except ChatError as e:
            return self._stuck(str(e))
        d.chat, self._options = name, []
        if d.body and (problem := self._show()):
            return problem
        return self._next(f"{name}.")

    def _show(self) -> Optional[Say]:
        """Put a message's text into the app's own box, so you see it there too. Emails stay on the card."""
        d = self.draft
        if d.kind != "message" or not d.chat or (chats := self.chats(d.app)) is None or d.body == self._written:
            return None
        try:
            chats.write(d.body)
        except ChatError as e:
            return self._stuck(str(e))
        self._written = d.body
        return None

    def _stuck(self, why: str) -> Say:
        self.listening = False
        return self._say(f"{why} Your text is still on the card." if self.draft.body else why)

    # ---------------------------------------------------------------- sending
    def send(self) -> Say:
        """Only from a yes to "Should I send it?" or the Send button."""
        d = self.draft
        if d is None or self.busy:
            return Say()
        if not self._ready():
            return self._next()
        if not self._can_send():
            self.listening = False
            if d.kind == "mail":
                return self._say("It's in Gmail. Check it and press Send there.", after="gmail")
            return self._say(f"Copied. Paste it in {talk.APPS[d.app]}.", after="copy")
        self.busy = True
        self.working("Sending…")
        self._tell("Sending… Big files can take a minute." if sum(f.size for f in d.files) > 2_000_000 else "Sending…")
        try:
            if d.kind == "mail":
                files = [(f.name, self.files.read(f)) for f in d.files]
                self.mailer.send(d.to, d.cc, d.bcc, d.subject or "", d.body, *([files] if files else []))
            else:
                chats = self.chats(d.app)
                if d.body != self._written:
                    chats.write(d.body)
                    self._written = d.body
                chats.send(d.chat, d.body)
        except FileError as e:
            self.busy, self.step = False, REVIEW
            return self._say(f"{e} Should I send it anyway?" if "changed" in str(e) else f"{e} Remove it or attach it again.")
        except MailError as e:
            return self._not_sent(str(e), e.maybe_sent)
        except ChatError as e:
            return self._not_sent(str(e), False)
        finally:
            self.busy = False
        if d.kind == "message" and d.who and d.chat:
            self.learn(d.app, d.who, d.chat)  # only once it's sent, so a wrong match isn't kept
        if self._new:
            self.set("mail_contacts", {**self._contacts(), **self._new})
        self.draft, self.listening = None, False
        return self._say("Sent." if d.kind == "mail" else f"Sent to {d.chat}.", "Sent.")

    def _not_sent(self, why: str, maybe: bool) -> Say:
        self.busy, self.step, self._quiet_review = False, REVIEW, False
        self.listening = False  # it takes a click or "continue the email" to try again, never a stray yes
        return self._say(why if maybe else f"{why} Your {self._noun()} is still on the card.", why)

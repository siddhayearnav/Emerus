"""The voice loop's part while you dictate an email or a message (see emerus/compose/session.py).

The microphone stays open between your sentences, and no wake phrase is needed. Start a sentence
with "Hey Emerus" to ask for something else in between. Your keyboard and mouse aren't used.
"""

from __future__ import annotations

import logging
import time

from emerus.compose import address, sites, talk
from emerus.compose.session import BODY, FILE, PICK, PICK_FILE, REVIEW, TO, WHO, Say

log = logging.getLogger("emerus.pipeline")

SLICE = 2.0  # seconds of quiet after which the draft hears about it
QUICK, SENTENCE, SHORT, THINKING = 0.45, 1.1, 0.8, 1.4  # seconds of quiet that end what you're saying


class ComposingMixin:
    @property
    def composing(self) -> bool:
        c = self.engine.composer
        return c is not None and c.active

    def compose(self, what: str, *args) -> None:
        """From the card on screen: typed, send, cancel, park, resume, start. The voice thread does it."""
        self._cmds.put(("compose", (what, args)))

    def _compose_cmd(self, what: str, args: tuple) -> None:
        c = self.engine.composer
        if c is None:
            return
        say = {"typed": c.typed, "send": c.send, "cancel": c.cancel, "park": c.park, "resume": c.resume, "attach": c.attach_path, "drop_file": c.drop_file,
               "mail": lambda: c.start_mail("write an email")}[what](*args)
        self._compose_say(say)
        self._idle_state()

    def _compose_say(self, say: Say | None) -> None:
        if say is None:
            return
        if say.after:
            self._follow_up(say.after)
        if say.text:
            self.replied.emit(say.text)
        if say.aloud and not self.paused:
            self.mic.close()
            self._speak(say.aloud)
        if not self.composing:
            self.mic.close()

    def _compose_pause(self, text: str) -> float:
        """How much quiet means you're done with this sentence."""
        c = self.engine.composer
        if talk.CANCEL.match(text) or talk.DONE.match(text):
            return QUICK
        if c.step == REVIEW:
            return QUICK if talk.YES.match(text) or talk.NO.match(text) else SENTENCE
        if c.step == BODY:
            return SENTENCE
        if c.step == TO:
            return SHORT if address.heard(text) else THINKING  # letters are said slowly
        return SHORT if c.step in (WHO, PICK, FILE, PICK_FILE) else SENTENCE

    def _compose_tick(self) -> None:
        if not self.voice_ok or time.monotonic() < self._deaf_until:
            self._handle_cmds(block=True)
            return
        self._ptt.clear()
        self._dismissed.clear()
        began = time.monotonic()
        audio = self._record(wait=SLICE, composing=True)
        if audio is None or self._voiced < 0.25:
            if self.paused or self._stop.is_set() or self._handle_cmds(block=False):
                return
            if audio is None and self.composing:
                self._compose_say(self.engine.composer.quiet(time.monotonic() - began))
                if not self.composing:
                    self._idle_state()
            return
        text = self._text_of(audio)
        del audio
        if text:
            self._compose_text(text, spoken=True)

    def _compose_text(self, text: str, spoken: bool) -> None:
        from emerus.audio.wakephrase import match_wake

        c = self.engine.composer
        began = time.monotonic()
        called = match_wake(text)
        if called == "":
            return
        words = called or text
        mine = talk.edit(words) or talk.attach(words) or any(rx.match(words) for rx in (talk.YES, talk.NO, talk.DONE, talk.CANCEL, talk.LATER))
        if (called or not spoken) and not mine and self.engine.knows(words):
            self._process_text(words, spoken=spoken, aside=True)  # "Hey Emerus, pause the music"
            return
        self.heard.emit(words)
        say = c.hear(words)
        done = time.monotonic()
        self._compose_say(say)
        self.times.add(request=f"compose_{c.step or 'end'}", understood=began - self._quiet_since if spoken else None,
                       done=done - began, talked=time.monotonic() - done)
        self._idle_state()

    def _compose_after(self, what: str) -> None:
        """You said yes, but Emerus can't send this one itself: hand it to you."""
        d = self.engine.composer.draft
        if d is None:
            return
        if what == "gmail":
            url = sites.gmail_draft(d.to, d.cc, d.bcc, d.subject or "", d.body)
            if url:
                try:
                    self.engine.open_url(url)
                    return
                except (OSError, ValueError) as e:
                    log.warning("Couldn't open Gmail: %s", type(e).__name__)
        self.compose_copy.emit(d.body)

"""Wake phrase "Hey Emerus" or just "Emerus" using the local speech model.

openWakeWord has no pretrained "Emerus" model, so this detector listens for
short bursts of speech and transcribes them with the same local whisper.cpp
model used for requests. If the text starts with the wake phrase, Emerus wakes.
Anything else is thrown away immediately.

- Audio and text stay in memory and are discarded after each check.
- It only runs whisper when it hears something louder than the room noise,
  but it does use more CPU than openWakeWord while people are talking nearby.
- You can say the request in the same breath: "Hey Emerus, lock in".
- Told to expect "Emerus", the speech model writes it for many similar words too ("memories",
  "Emma", "numerous"). So without "Hey" the sound is checked a second time, against those words.
- If you switched it on (Commands page), your own phrases also work alone. Then
  the whole burst has to be exactly that phrase, with a pause after it.
- "Stop the recording" works alone while your screen is being recorded.
- "Anubhav" always works alone, in the same way.
"""

from __future__ import annotations

import difflib
import re
from typing import Optional

import numpy as np

from emerus.assistant import dogs

FRAME = 1280  # 80 ms at 16 kHz
SAMPLE_RATE = 16000
PREROLL_FRAMES = 4  # keep ~0.3 s before speech starts
END_SILENCE = 0.45  # seconds of quiet that ends a burst
CHECK_PAUSE = 0.16  # a pause this short is enough for a first check, so the popup isn't kept waiting
CHECK_AT = 1.2  # seconds; if you're still talking by now, check anyway and pop up mid-sentence
MAX_BURST = 3.0  # seconds; longer bursts are checked, then continued by the pipeline
PROMPT = "Hey Emerus. Emerus, lock in. Hey Emerus, open Spotify and play a song."
# For the second listen to "Emerus" without "Hey": similar words, so that they're written as what they are.
NAME_PROMPT = "Hey Emma. America. Emirates, Emerus, numerous, amorous, summer. Marcus."

# For the first, early look. Similar names are in here too, so that "Hey Emma" is written as
# "Hey Emma" instead of being bent into "Hey Emerus".
EARLY_PROMPT = "Hey Emerus, open Spotify. Hey Emma, are you there? Emerus, play some music. Hey Marcus. Okay, America."
OTHER_NAMES = {"emma", "marcus", "america", "siri", "alexa", "google", "mirror", "amir", "emily", "mary", "merry"}

NOT_THE_NAME = {"emirates", "numerous", "embers", "emerson", "emeritus", "emmers", "camaros"}  # spelled a lot like it
PREFIXES = {"hey", "hi", "ok", "okay", "hay", "a", "yeah"}
NEARLY_HEY = {"pay", "gay", "ay", "aye", "they", "say", "day", "hate", "head"}  # only right before a clear "Emerus"
KNOWN_MISHEARINGS = {"emerus", "emeris", "emirus", "emmerus", "amerus", "emerest", "emarus", "emeras",
                     "imerus", "emerous", "amaris", "emiris", "emerys", "emmeris", "hamorous", "amorous"}


def _is_emerus(word: str, bar: float = 0.72) -> bool:
    w = re.sub(r"[^a-z]", "", word.lower())
    if not w:
        return False
    if w in KNOWN_MISHEARINGS:
        return True
    return len(w) >= 5 and difflib.SequenceMatcher(None, w, "emerus").ratio() >= bar


def could_be_wake(text: str) -> bool:
    """False when it's clear already that this isn't the start of the wake phrase."""
    words = re.findall(r"[a-z']+", text.lower())[:3]
    if len(words) < 2:
        return True
    if OTHER_NAMES.intersection(words):
        return False
    return any(difflib.SequenceMatcher(None, w, "emerus").ratio() >= 0.5 for w in words + [words[0] + words[1], words[-2] + words[-1]])


def match_wake(text: str) -> Optional[str]:
    """If `text` starts with the wake phrase, return what came after it ("" if nothing).

    "hey emerus ..." always counts. A bare "emerus" counts here only when a
    request follows ("emerus lock in"); see just_the_name() for the name alone.
    """
    found = list(re.finditer(r"[A-Za-z0-9']+", text))
    words = [m.group(0) for m in found]
    if not words:
        return None
    i = 0
    prefixed = False
    if words[0].lower() in PREFIXES and len(words) > 1:
        prefixed, i = True, 1
    elif words[0].lower() in NEARLY_HEY and len(words) > 1 and words[1].lower() == "emerus":
        prefixed, i = True, 1
    bar = 0.72 if prefixed else 0.8  # without "hey", "Emery Christmas to you" is not a call
    if i < len(words) and _is_emerus(words[i], bar):
        used = i + 1
    elif i + 1 < len(words) and not _is_emerus(words[i + 1]) and _is_emerus(words[i] + words[i + 1], bar):
        used = i + 2  # "a merits" -> "amerits"
    else:
        return None
    # Keep the rest exactly as it was heard: times ("6:30") and commas matter.
    rest = text[found[used - 1].end():].strip(" ,.!?-")
    if not prefixed and not rest:
        return None
    if rest and prefixed:  # said (or heard) twice: "Hey Emerus. Hey Emerus, lock in"
        again = match_wake(rest)
        return rest if again is None else again
    return rest


def just_the_name(text: str) -> bool:
    """Is this "Emerus" and nothing else?"""
    words = re.findall(r"[A-Za-z0-9']+", text)
    return len(words) == 1 and _is_emerus(words[0], 0.8)


class WakePhrase:
    """Drop-in replacement for WakeWord with the same detect()/reset() interface."""

    phrase = "Hey Emerus"

    def __init__(self, stt, threshold: float = 0.5, mine=None, alone=lambda: False, name=None):
        self.stt = stt
        self.mine = mine  # assistant.myphrases.MyPhrases
        self.alone = alone  # may your phrases be said without "Hey Emerus"?
        self.name = name  # audio.ownvoice.OwnVoice: how you say "Anubhav", once you've taught it
        self.recording = lambda: False  # is the screen being recorded? Set by app.py, with the next one
        self.ends_recording = lambda _text: False  # was that "stop the recording"?
        self.sensitivity = threshold
        self._frames: list[np.ndarray] = []
        self._pre: list[np.ndarray] = []
        self._noise: Optional[float] = None
        self._speaking = False
        self._quiet = 0.0
        self.audio: Optional[np.ndarray] = None  # the burst that woke Emerus, until the pipeline takes it
        self.prompt = PROMPT
        self.remainder = ""  # words said after the wake phrase in the same burst
        self.cut_off = False  # you were still talking when the phrase was recognized
        self.quiet = 0.0  # seconds of quiet at the end of `audio`
        self._voiced = 0.0  # speech since the last check
        self._early = 0  # checks done before this burst was over
        self._levels = []  # loudness of the last second
        self._skip = False  # this burst isn't for us; wait for it to end
        self.error: Optional[str] = None

    def check(self) -> tuple[bool, str]:
        if self.stt is None:
            return False, "Hey Emerus needs the speech model."
        ok, msg = self.stt.check()
        if not ok:
            return False, msg
        return True, "Listening for “Hey Emerus” or “Emerus” with the local speech model"

    def load(self) -> None:
        ok, msg = self.check()
        if not ok:
            raise RuntimeError(msg)
        if not self.stt.ready:
            self.stt.load()

    def reset(self) -> None:
        self._frames, self._pre = [], []
        self._speaking = self._skip = False
        self._quiet = self._voiced = 0.0
        self._early = 0
        self._levels: list[float] = []

    def _rms(self, f: np.ndarray) -> float:
        return float(np.sqrt(np.mean((f.astype(np.float32) / 32768.0) ** 2)))

    @property
    def _taught(self) -> bool:
        return self.name is not None and self.name.ready

    def _wake_for_the_name(self, quiet: float) -> bool:
        self.reset()
        self.audio, self.remainder, self.quiet, self.cut_off = None, "Anubhav", quiet, False
        return True

    def _is_the_name(self, audio: np.ndarray, text: str) -> bool:
        """Was it just "Anubhav"? That works without "Hey Emerus". Only something short that already
        looks like it is listened to again, so other talk costs nothing extra."""
        if dogs.said(text):
            return True
        if self._taught:  # then the sound has been compared already, which is surer than spelling
            return False
        if len(audio) > SAMPLE_RATE * 2.2 or not (dogs.meant(text) or dogs.perhaps(text)):
            return False
        return dogs.said(self.stt.transcribe(audio, prompt=dogs.PROMPT))

    def surely_emerus(self, audio: np.ndarray, rest: str) -> bool:
        """A second listen, for "Emerus" without "Hey". `rest` is what came after it the first time."""
        words = re.findall(r"[a-z']+", self.stt.transcribe(audio, prompt=NAME_PROMPT).lower())
        if rest and words == re.findall(r"[a-z']+", rest.lower()) or words[1:2] == ["emerus"]:
            return True  # it left the name out, or wrote a similar one first
        return bool(words) and words[0] not in NOT_THE_NAME and (words[0] == "emmaus" or _is_emerus(words[0]))

    def detect(self, frame: np.ndarray) -> bool:
        rms = self._rms(frame)
        if self._noise is None:
            self._noise = rms
        if not self._speaking:
            self._noise = min(self._noise * 1.01 + 1e-6, rms) if rms < (self._noise or 0) * 4 else self._noise
        # Higher "sensitivity" (0..1) means a lower loudness bar.
        threshold = max(0.010, self._noise * (4.5 - 3 * self.sensitivity))
        dur = FRAME / SAMPLE_RATE
        if not self._speaking:
            self._pre = (self._pre + [frame])[-PREROLL_FRAMES:]
            if rms > threshold:
                self._speaking = True
                self._frames = list(self._pre)
                self._quiet = 0.0
                self._voiced = dur
            return False
        self._frames.append(frame)
        self._levels = (self._levels + [rms])[-12:]
        if len(self._levels) == 12 and max(self._levels) < 2 * min(self._levels):
            # A steady noise (a fan, rain) isn't speech: that's how the room sounds now.
            self._noise = sorted(self._levels)[6]
            self.reset()
            return False
        if rms <= threshold:
            self._quiet += dur
        else:
            self._quiet = 0.0
            self._voiced += dur
        length = len(self._frames) * dur
        over = self._quiet >= END_SILENCE or length >= MAX_BURST
        if self._skip:
            if over or self._quiet >= CHECK_PAUSE:
                quiet = self._quiet
                if self._taught and self.name.is_it(np.concatenate(self._frames), sure=True):
                    return over and self._wake_for_the_name(quiet)  # a slow "Anubhav" that got its first look too soon
                self.reset()  # whatever comes after this pause is worth a fresh look
            return False
        if not over:
            # Don't wait for silence before the first look: the sooner the phrase is recognized,
            # the sooner the popup shows. Sound recorded meanwhile stays queued.
            paused = self._quiet >= CHECK_PAUSE and self._voiced >= 0.4
            talking = self._early == 0 and length >= CHECK_AT
            if self._early >= 2 or not (paused or talking):
                return False
            self._early += 1
            self._voiced = 0.0
        audio = np.concatenate(self._frames)
        quiet = self._quiet
        if over:
            self.reset()
        if len(audio) < SAMPLE_RATE * 0.35:
            return False
        if quiet >= CHECK_PAUSE and self._taught and self.name.is_it(audio, sure=True):
            return over and self._wake_for_the_name(quiet)  # not over yet: "Anubhav is coming" isn't a call
        text = self.stt.transcribe(audio, prompt=self.prompt if over else EARLY_PROMPT)
        rest = match_wake(text)
        if rest is None and over and just_the_name(text):
            rest = ""
        if rest is not None and _is_emerus(re.findall(r"[A-Za-z0-9']+", text)[0]) and not self.surely_emerus(audio, rest):
            rest = None
        if rest is not None and not over and quiet >= CHECK_PAUSE and len(re.findall(r"\bhey\b", text, re.I)) > 1:
            # Whisper repeats itself when it isn't sure, so look again when the pause is over.
            # (While you're still talking, the whole request is checked again anyway.)
            return False
        if rest is None:  # not for us; the text is dropped here
            mine = self.mine is not None and self.alone()
            if over and (self.recording() and self.ends_recording(text) or mine and self.mine.alone(text)):
                self.reset()
                self.audio, self.remainder, self.quiet, self.cut_off = None, text.strip(), quiet, False
                return True
            if over and self._is_the_name(audio, text):
                return self._wake_for_the_name(quiet)
            self._skip = not self.recording() and not dogs.perhaps(text) and not over and not could_be_wake(text) and not (mine and self.mine.may_become(text))
            return False
        self.reset()
        self.audio = audio
        self.remainder = rest
        self.quiet = quiet
        self.cut_off = quiet < CHECK_PAUSE
        return True

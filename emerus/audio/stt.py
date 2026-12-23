"""Local speech recognition with whisper.cpp (via the pywhispercpp binding).

Audio is passed in memory as a NumPy array and discarded after transcription.
Nothing is written to disk. The model file must already be in models/whisper;
Emerus never downloads it at runtime (scripts/setup.ps1 does that, once, when
you run it).
"""

from __future__ import annotations

import logging
import re
import threading
import time
from pathlib import Path
from typing import Optional

import numpy as np

from emerus.assistant.artists import key
from emerus.audio.load import ProcessorLoad
from emerus.audio.smaller import faster_copy

log = logging.getLogger("emerus.stt")

SAMPLE_RATE = 16000
MIN_STEPS = 384  # below this, whisper starts to mishear short clips (and the clips after them)
LONG = 12.0  # seconds; only longer recordings get whisper's slow second attempts
# "play", then a name: "play some ...", "songs by ...", "I want to listen to ..."
_PLAY = re.compile(r"^(?P<before>(?:.*\b)?(?:play|put on|listen to|listening to|hear|shuffle)(?:\s+(?:me|some|the artist|artist))*"
                   r"(?:\s+(?:songs?|music|something|anything|tracks?)\s+by)?)\s+(?P<words>[^.!?]+?)"
                   r"(?P<after>(?:\s+(?:songs?|music))?(?:\s+on\s+spotify)?(?:\s+please)?[\s.!?]*)$", re.I)
_STUCK = re.compile(r"^(?P<before>play)(?!(?:ing|ed|er|ers|s|list|lists|back|ground|offs?|time|mate|room|store|station)\b)(?P<words>[a-z][^.!?]*[a-z])(?P<after>[\s.!?]*)$", re.I)
_PLAIN = re.compile(r"^(?:it|that|this|music|songs?|something.*|anything.*|(?:the\s+|my\s+|a\s+)?(?:next|music|song|playlist|track|radio|another).*|.*\b(?:songs|music|playlist|beats|mix|vibes|radio|album|soundtrack|podcast|lyrics))$", re.I)
_LOOP = re.compile(r"\b([\w' ]{3,}),(?: \1,){2,}")
# Songs and apps can sound like people: "play Kesariya", "open Zerodha".
_NOT_PEOPLE = re.compile(r"^\W*(?:(?:hey\W+)?emerus\W+)?(?:(?:please|can you|could you)\s+)?(?:play|put on|listen to|shuffle|open|launch|close|quit)\b", re.I)
_ADDRESS = re.compile(r"@|\bg-?mail\b|\bdot\b|\.com\b", re.I)  # an email address is spelled the way you say it
_NOISE = re.compile(r"\[[^\]]*(?:\]|$)|\((?:[^)]*)\)", re.I)  # "[silence]", "[sound of a": nobody says brackets


def once(text: str) -> str:
    """Whisper sometimes repeats a short clip: "Play BTS. Play BTS. Play BT" -> "Play BTS.", or starts with a stray "dot"."""
    text = re.sub(r"^(?:dot\s+|[.,]\s*)(?=play\b)", "", text, flags=re.I)
    m = re.match(r"^\W*(?P<one>(?P<words>.{3,}?)[.!?,])(?:\s*(?P=words)[.!?,]?)+\s*(?P<cut>.*)$", text, re.I)
    return m["words"] + "." if m and m["words"].lower().startswith(m["cut"].lower().rstrip(" .")) else text


class SpeechToText:
    def __init__(self, model_path: Path, threads: int = 4):
        self.model_path = Path(model_path)
        self.threads = threads  # at most; fewer while other programs need the processor
        self._load = ProcessorLoad()
        self._model = None
        self._lock = threading.Lock()  # the model does one recording at a time
        self.took = 0.0  # seconds the last recording needed
        self.error: Optional[str] = None
        self.artists = None  # assistant.artists.Artists: names to listen for after "play"
        self._names = None

    def check(self) -> tuple[bool, str]:
        try:
            import pywhispercpp  # noqa: F401
        except Exception:
            return False, "Speech recognition library missing. Run: pip install pywhispercpp"
        if not self.model_path.is_file():
            return False, (
                f"Speech model not found at {self.model_path}. "
                "Run scripts\\setup.ps1 -DownloadModels, or download a ggml model from the whisper.cpp project."
            )
        return True, f"Speech recognition ready ({self.model_path.name})"

    def load(self) -> None:
        ok, msg = self.check()
        if not ok:
            self.error = msg
            raise RuntimeError(msg)
        from pywhispercpp.model import Model

        def start(path: Path):
            # Passing a direct file path means pywhispercpp will not try to download anything.
            return Model(
                str(path),
                n_threads=self.threads,
                print_progress=False,
                print_realtime=False,
                redirect_whispercpp_logs_to=None,
                language="en",
                single_segment=False,
                no_context=True,
            )

        path = faster_copy(self.model_path)
        try:
            self._model = start(path)
        except Exception as e:
            if path == self.model_path:
                raise
            log.warning("The faster copy of the speech model didn't load, so the original is used: %s", e)
            self._model = start(self.model_path)
        self._load.start()
        log.info("Whisper model loaded: %s", self.model_path.name)
        try:
            from emerus.audio.names import NameCheck

            self._names = NameCheck(self._model, self.threads)
            if self.artists is not None:
                self._names.set_names(self.artists.spellings())  # now, not while you wait for your first song
        except Exception as e:  # names are then only corrected by their spelling
            log.warning("No second listen for names: %s", e)

    @property
    def ready(self) -> bool:
        return self._model is not None

    def transcribe(self, audio: np.ndarray, prompt: Optional[str] = None, names=None) -> str:
        """`prompt` nudges spelling of unusual words (e.g. "Emerus"); it isn't stored.
        `names` (assistant.people.People) also gets people's names right."""
        if self._model is None:
            raise RuntimeError("Speech model not loaded")
        if audio.dtype != np.float32:
            audio = audio.astype(np.float32) / 32768.0
        # Whisper normally works through a full 30 seconds however short the clip is. Limiting it
        # to the clip's own length (50 steps a second, plus some room) is several times faster.
        seconds = len(audio) / SAMPLE_RATE
        steps = min(1500, max(MIN_STEPS, int(seconds * 50) + 128))
        with self._lock:
            began = time.perf_counter()
            threads = self._load.threads(self.threads)
            if self._names is not None:
                self._names.threads = threads
            try:
                # All of them are always passed, because the binding keeps the values from the last call.
                # When whisper isn't sure it tries up to five more times, which can take many seconds,
                # and it can repeat itself endlessly. Neither helps with a short request.
                segments = self._model.transcribe(
                    audio, n_threads=threads, initial_prompt=prompt or "", audio_ctx=steps,
                    temperature_inc=0.0 if seconds < LONG else 0.2, max_tokens=int(16 + 8 * seconds))
            except (TypeError, AttributeError):  # older pywhispercpp without these parameters
                segments = self._model.transcribe(audio)
            self.took = time.perf_counter() - began
            text = _NOISE.sub(" ", " ".join(s.text for s in segments))
            text = once(re.sub(r"\s+", " ", text).strip())
            if names is not None and not _NOT_PEOPLE.match(text) and not _ADDRESS.search(text):
                return self._right_people(text, names, seconds < LONG)
            return self._right_artist(text) if seconds < LONG else text

    def _right_people(self, text: str, people, again: bool) -> str:
        """"Call Wickram Agraval." -> "Call Vikram Agarwal.", if that's what the recording sounds like."""
        if people.asked and _LOOP.search(text):
            return ""  # "Aarav Sharma, Aarav Sharma, ...": it didn't hear a name, only the hint
        if self._names is not None and again:
            try:
                start, maybe = people.maybe(text, self._names.familiar)
                rest = self._names.again(text[:start], maybe) if maybe else None
                if rest:
                    text = text[:start] + people.merge(text[start:], rest, self._names.familiar)
                text = people.respell(text, self._names.familiar)
            except Exception as e:
                log.warning("Second listen for names failed: %s", e)
                self._names = None
        return people.yours(text)

    def _right_artist(self, text: str) -> str:
        """"Play warehouse." -> "Play The Weeknd.", if that's what the recording sounds like."""
        if self.artists is None:
            return text
        stuck = _STUCK.match(text)
        m = stuck or _PLAY.match(text)
        if m is None or _PLAIN.match(m["words"]):
            return text
        before, words, after = m["before"], m["words"], m["after"]
        song, by, who = words.rpartition(" by ")
        if by:
            before, words = f"{before} {song} by", who
        if self.artists.find(words):
            return f"{before} {words}{after}" if stuck else text
        if self._names is None or len(words.split()) > 7:
            return text
        try:
            self._names.set_names(self.artists.spellings())
            name = self._names.better(before, words)
        except Exception as e:
            log.warning("Second listen failed: %s", e)
            self._names = None
            return text
        if name is None:
            return text
        # A name much shorter than what was heard leaves part of it unexplained.
        longest = max(len(key(w)) for w, n in self.artists.spellings() if n == name)
        return f"{before} {name}{after}" if longest >= 0.6 * len(key(words)) else text

"""The voice loop: wake word -> record -> transcribe -> act -> speak.

Runs on a background thread so the popup stays responsive. It reports state
to the UI through Qt signals.

Microphone rules:
- The microphone stream is opened ONLY while Emerus waits for the wake word or
  records your request, and closed while it acts, speaks and is paused.
  Recognition already starts in the pause after your words, while the stream is
  still open, so that going on talking is noticed and nothing is cut off.
- `mic_active` is emitted every time the stream opens or closes, so the popup
  and tray always show the truth.
- Pause closes the stream within ~80 ms and stops wake-word detection, even if
  the popup is hidden.
- Audio frames live only in memory and are dropped after each request.
"""

from __future__ import annotations

import difflib
import logging
import queue
import random
import re
import threading
import time
from dataclasses import dataclass
from typing import Callable, Optional

import numpy as np
from PySide6.QtCore import QObject, Signal

from emerus.assistant.dictation import DictationSession
from emerus.assistant import dogs, early
from emerus.assistant.actions import Intent
from emerus.assistant.engine import Engine, Reply
from emerus.audio import ownvoice
from emerus.audio.composing import ComposingMixin
from emerus.audio.ownvoice import OwnVoice
from emerus.audio.stt import SAMPLE_RATE, SpeechToText
from emerus.audio.times import ResponseTimes
from emerus.audio.tts import TextToSpeech
from emerus.audio.wakeword import FRAME, WakeWord

log = logging.getLogger("emerus.pipeline")

LISTENING, PROCESSING, SPEAKING, PAUSED, ERROR = "Listening", "Processing", "Speaking", "Paused", "Error"
GREETINGS = ["Hey! How can I help?", "Hi! What can I do for you?"]
IN_CONVERSATION = "Go ahead, no need to say Hey Emerus."
WRITING = "Writing with you. Say “that’s it” when you’re done."
FIN_WAIT = 1.1  # the most a click in another app waits for the fin to get there
GUESS_AFTER = 0.16  # seconds of quiet before recognition starts (it's thrown away if you go on)
QUICK_END = 0.45  # quiet needed after something that is clearly a whole request
SLOW_END = 1.2  # quiet needed after something that stops mid-sentence ("remind me to ...")
BREATH = 0.6  # a pause this short after "Hey Emerus" is a breath: what follows belongs to the same sentence
GREET_AFTER = 3.0  # quiet after "Hey Emerus" before Emerus greets you. Start talking sooner and it won't.
# With music or a game on it never gets truly quiet. Sound this far below your voice is then taken for the room,
# but only after a little longer, because the end of a sentence can be soft too.
SOFT = 0.35  # times your loudest moment
SOFT_GUESS_AFTER = 0.4
SOFT_EXTRA = 0.2  # seconds on top of the quiet that's needed otherwise
SHORTEST, SHORT_STOP = 0.25, 0.15  # seconds of sound that may be a request, and a "stop" while the screen is being recorded
EARLY_LOOK = 0.4  # seconds of speech after which "pause" or "lock in" may already be recognized
LOOK_WITHIN = 0.4  # only if recognition is this quick now. With a game open, the look would hold up the real one.
EARLY_REST = 0.32  # speech after that look which can still be the rest of the same short command
LONGEST_HOLD = 6.0  # seconds a sound may keep the popup open; longer is noise, not a request
READY = "Ready"  # voice works, wake word off: mic stays closed until you press Talk


@dataclass
class Components:
    stt: Optional[SpeechToText]
    tts: Optional[TextToSpeech]
    wake: Optional[WakeWord]
    name: Optional[OwnVoice] = None  # how you say "Anubhav"


class _Guess:
    """Recognizes what was said so far in the background, while the microphone keeps listening."""

    def __init__(self, transcribe: Callable[[np.ndarray], str], audio: np.ndarray, text: Optional[str] = None):
        self.text = text
        self.done = threading.Event()
        self._work = (transcribe, audio)
        if text is not None:
            self.done.set()

    def run(self) -> None:
        transcribe, audio = self._work
        try:
            self.text = transcribe(audio)
        except Exception as e:
            log.warning("Recognition failed: %s", e)  # text stays None, so it's tried again afterwards
        finally:
            self._work = None  # drop the audio
            self.done.set()

    def start(self) -> "_Guess":
        """Run on another thread. (Tests call run() instead: their microphone is faster than time.)"""
        threading.Thread(target=self.run, name="emerus-recognize", daemon=True).start()
        return self


def _loudness(f: np.ndarray) -> float:
    return float(np.sqrt(np.mean((f.astype(np.float32) / 32768.0) ** 2)))


def _steady(levels: list[float]) -> Optional[float]:
    """The loudness of a steady noise (a fan, rain), or None. Speech goes up and down within a second."""
    last = levels[-12:]
    return sorted(last)[6] if len(last) == 12 and max(last) < 2 * min(last) else None


class Microphone:
    """sounddevice input stream delivering 80 ms int16 frames into a queue."""

    def __init__(self, device=None, on_change: Callable[[bool], None] = lambda _: None):
        self.device = device
        self.on_change = on_change
        self._stream = None
        self.frames: "queue.Queue[np.ndarray]" = queue.Queue(maxsize=200)

    @property
    def active(self) -> bool:
        return self._stream is not None

    @property
    def behind(self) -> float:
        """Seconds of sound that were recorded but not looked at yet."""
        return self.frames.qsize() * FRAME / SAMPLE_RATE

    def _cb(self, indata, frames, time_info, status):
        try:
            self.frames.put_nowait(indata[:, 0].copy())
        except queue.Full:
            pass

    def open(self) -> None:
        if self._stream is not None:
            return
        import sounddevice as sd

        self._drain()
        self._stream = sd.InputStream(
            samplerate=SAMPLE_RATE, channels=1, dtype="int16", blocksize=FRAME,
            device=self.device, callback=self._cb,
        )
        self._stream.start()
        self.on_change(True)

    def close(self) -> None:
        s, self._stream = self._stream, None
        if s is not None:
            try:
                s.abort()
                s.close()
            except Exception:
                pass
            self.on_change(False)
        self._drain()

    def _drain(self) -> None:
        try:
            while True:
                self.frames.get_nowait()
        except queue.Empty:
            pass

    def read(self, timeout: float = 0.2) -> Optional[np.ndarray]:
        try:
            return self.frames.get(timeout=timeout)
        except queue.Empty:
            return None


class VoicePipeline(ComposingMixin, QObject):
    state_changed = Signal(str, str)  # state, detail
    mic_active = Signal(bool)
    heard = Signal(str)  # shown briefly in the popup, never stored
    replied = Signal(str)
    working = Signal(str)  # what it's doing, while that takes a moment
    behind = Signal(str)  # the same, for work in a window you don't see
    pointing = Signal(tuple, str, object)  # a place in another app, a question about it, and what to call on arrival
    component_status = Signal(str, bool, str)  # name, ok, message
    paused_changed = Signal(bool)
    woken = Signal()  # the wake phrase was heard
    false_alarm = Signal()  # it turned out not to be the wake phrase after all
    conversation_ended = Signal()  # quiet for a while: the wake phrase is needed again
    compose_changed = Signal(dict)  # the email or message on the card
    compose_copy = Signal(str)  # put this text on the clipboard
    dictation_active = Signal(bool)  # dictation pad on/off
    dictation_text = Signal(str)  # full pad text (kept in memory only)
    dictation_saved = Signal(str)  # path the text was saved to by voice
    action_after = Signal(str)  # e.g. "lockin" / "unlock": the app does the UI part
    dictation_prompt = Signal(str)  # a save question waiting for yes/cancel ("" = none)

    def __init__(self, engine: Engine, components: Components, settings_get: Callable[[str], object],
                 on_after: Callable[[str], None] = lambda _: None):
        super().__init__()
        self.engine = engine
        self.engine.progress = self.working.emit
        if self.engine.composer is not None:
            self.engine.composer.on_change = self.compose_changed.emit
            self.engine.composer.working = self._behind
        if self.engine.control is not None:
            self.engine.control.show = self._point
        self.c = components
        self.get = settings_get
        self.on_after = on_after
        self._cmds: "queue.Queue[tuple[str, object]]" = queue.Queue()
        self._paused = threading.Event()
        self._stop = threading.Event()
        self._ptt = threading.Event()
        self._dismissed = threading.Event()  # sent to the tray: quiet until the wake phrase
        self._thread: Optional[threading.Thread] = None
        self.mic = Microphone(self.get("input_device"), on_change=self.mic_active.emit)
        self.voice_ok = False
        self.wake_ok = False
        self._dictating = threading.Event()
        self.started = False  # everything is loaded
        self._sound_since: Optional[float] = None  # when the sound being recorded began
        self._talk_until = 0.0  # while this is in the future, no wake phrase is needed
        self._asked = False  # you just said "Hey Emerus" and nothing else, so the next thing said is for Emerus
        self._greet_at: Optional[float] = None  # when to greet you, if you haven't said anything by then
        self._quiet_since = 0.0  # when you stopped talking
        self._early: Optional[early.Early] = None  # a command started before the end of the sentence
        self._early_at = 0.0
        self.times = ResponseTimes()
        self._deaf_until = 0.0  # the dogs are barking until then, so the microphone stays off
        self._showing = False  # is the popup on screen?
        self._ignore_until = 0.0  # Emerus's own greeting is playing until then
        self._more_said = False
        self._voiced = 0.0
        self._guess: Optional[_Guess] = None  # what the last recording said, if already recognized
        self._greetings: list[tuple[str, np.ndarray, int]] = []
        self.dictation = DictationSession(
            allowed_folders=lambda: list(self.get("dictation_folders") or []),
            on_change=self.dictation_text.emit,
            on_stop=self._end_dictation,
        )

    # ------------------------------------------------------------- public API
    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="emerus-voice", daemon=True)
        self._thread.start()

    def shutdown(self) -> None:
        self._stop.set()
        self._cmds.put(("noop", None))
        if self.c.tts:
            self.c.tts.stop()
        if self._thread:
            self._thread.join(timeout=3)
        self.mic.close()

    def pause(self) -> None:
        self._paused.set()
        self._greet_at = None
        if self.c.tts:
            self.c.tts.stop()
        self._cmds.put(("noop", None))
        self.paused_changed.emit(True)

    def resume(self) -> None:
        self._paused.clear()
        self._cmds.put(("noop", None))
        self.paused_changed.emit(False)

    def dismiss(self) -> None:
        """The popup was closed: stop talking, and don't listen again until the wake phrase."""
        self._dismissed.set()
        self._talk_until = 0.0
        self._asked = False
        self._greet_at = None
        self.stop_speaking()

    @property
    def paused(self) -> bool:
        return self._paused.is_set()

    @property
    def recording(self) -> bool:
        """Is something being said (or making noise) right now?"""
        return self._sound_since is not None

    @property
    def expects_you(self) -> bool:
        """You're in the middle of a request, or it's still your turn."""
        now, since = time.monotonic(), self._sound_since
        return (since is not None and now - since < LONGEST_HOLD) or (self.in_conversation and now < self._talk_until)

    def end_conversation(self) -> None:
        """The wake phrase is needed again. Something you're saying right now is still heard out."""
        if self._talk_until > 0:
            self._talk_until = min(self._talk_until, time.monotonic())

    def push_to_talk(self) -> None:
        if not self.paused:
            self._dismissed.clear()
            self._greet_at = None
            self._ptt.set()
            self._cmds.put(("noop", None))

    def submit_text(self, text: str) -> None:
        self._dismissed.clear()
        self._cmds.put(("text", text))

    def say(self, text: str) -> None:
        """Speak a notification (e.g. a due reminder)."""
        self._cmds.put(("say", text))

    # Dictation pad. Called from the GUI; the voice thread does the work.
    @property
    def dictating(self) -> bool:
        return self._dictating.is_set()

    def start_dictation(self) -> None:
        self._cmds.put(("dict_start", None))

    def stop_dictation(self) -> None:
        self._cmds.put(("dict_stop", None))

    def dictation_set_text(self, text: str) -> None:
        """The pad was edited by hand: that text becomes the dictation text."""
        self._cmds.put(("dict_set", text))

    def dictation_clear(self) -> None:
        self._cmds.put(("dict_clear", None))

    def _begin_dictation(self) -> None:
        if not self.get("feature_dictation"):
            return
        self.engine.cancel_pending()
        self._dictating.set()
        self.dictation_active.emit(True)

    def _end_dictation(self) -> None:
        self._dictating.clear()
        self.dictation._pending = None
        self.dictation_active.emit(False)

    def stop_speaking(self) -> None:
        if self.c.tts:
            self.c.tts.stop()

    # --------------------------------------------------------------- internals
    def _state(self, state: str, detail: str = "") -> None:
        self.state_changed.emit(state, detail)

    def _idle_state(self) -> None:
        if self.paused:
            self._state(PAUSED, "Click the microphone to turn it back on.")
        elif self.dictating and self.voice_ok:
            self._state(LISTENING, "Dictation on. Say stop dictation to finish.")
        elif self.composing and self.voice_ok:
            self._state(LISTENING, WRITING)
        elif self.in_conversation and self.voice_ok:
            self._state(LISTENING, IN_CONVERSATION)
        elif self.wake_ok:
            self._state(LISTENING, f"Say “{self.c.wake.phrase}” to start.")
        elif self.voice_ok:
            self._state(READY, "Click the microphone to talk.")
        elif self.c.stt is None:
            self._state(READY, "Text-only mode. Type your request below.")
        else:
            self._state(ERROR, "Voice input unavailable (see the setup notes). Typing still works.")

    def _load_components(self) -> None:
        if self.c.stt is None:
            self.component_status.emit("Speech recognition", False, "Voice input is off (text-only mode).")
        else:
            self._state(PROCESSING, "Loading speech recognition…")
            try:
                self.c.stt.load()
                self.voice_ok = True
                self.component_status.emit("Speech recognition", True, self.c.stt.check()[1])
            except Exception as e:
                self.component_status.emit("Speech recognition", False, str(e))
            try:
                import sounddevice  # noqa: F401
            except Exception as e:
                self.voice_ok = False
                self.component_status.emit("Microphone", False, f"Audio library unavailable: {e}")

        if self.c.tts is not None:
            self._state(PROCESSING, "Loading voice…")
            try:
                self.c.tts.load()
                self.component_status.emit("Voice", True, self.c.tts.check()[1])
            except Exception as e:
                self.component_status.emit("Voice", False, f"{e} Replies will be shown as text.")
        else:
            self.component_status.emit("Voice", False, "Spoken replies are turned off in Settings.")

        if self.c.wake is not None and self.voice_ok:
            self._state(PROCESSING, "Loading wake word…")
            try:
                self.c.wake.load()
                self.wake_ok = True
                self.component_status.emit("Wake word", True, self.c.wake.check()[1])
            except Exception as e:
                self.component_status.emit("Wake word", False, str(e))
        elif self.c.wake is None:
            self.component_status.emit("Wake word", False, "Wake word is turned off. Use Talk or the shortcut.")

        if self.c.tts is not None and self.c.tts.ready and self.wake_ok and self.get("greet_on_wake"):
            threading.Thread(target=self._prepare_greetings, name="emerus-greeting", daemon=True).start()

        self.engine.understanding.get_ready()
        if self.engine.llm is not None:
            self._state(PROCESSING, "Checking local language model…")
            ok, msg = self.engine.llm.check()
            self.engine.llm_status = msg
            if ok:
                self._state(PROCESSING, "Loading language model into memory…")
                try:
                    self.engine.llm.warm_up()
                except Exception as e:
                    ok, msg = False, f"Could not load model: {e}"
            self.component_status.emit("Language model", ok, msg if ok else msg + " Built-in phrases still work.")
            if not ok:
                self.engine.llm = None
        else:
            self.component_status.emit("Language model", False, "Turned off. Built-in phrases still work.")

    # ------------------------------------------------ one "Hey Emerus", many requests
    def _prepare_greetings(self) -> None:
        """Make the greeting audio once, so it starts the moment you say the wake phrase."""
        for text in GREETINGS:
            try:
                audio, rate = self.c.tts.render(text)
                self._greetings.append((text, audio, rate))
            except Exception as e:
                log.warning("Couldn't prepare a greeting: %s", e)
                return

    def set_showing(self, showing: bool) -> None:
        """The popup opened or closed. While it shows, no wake phrase is needed, however it was opened."""
        self._showing = showing
        if showing:
            self._dismissed.clear()
            self._cmds.put(("noop", None))

    @property
    def in_conversation(self) -> bool:
        return (self._talk_until > 0 or self._showing and self.wake_ok) and not self.paused and not self._dismissed.is_set()

    def _keep_talking(self) -> None:
        """Start or extend the time in which no wake phrase is needed."""
        if not self.paused and not self._dismissed.is_set():
            # Counted from the end of the greeting if one is playing.
            self._talk_until = max(time.monotonic(), self._ignore_until, self._deaf_until) + float(self.get("conversation_seconds"))

    def _called(self, quiet: float = 0.0) -> None:
        """You said "Hey Emerus" and nothing else, `quiet` seconds ago. It's your turn: Emerus
        listens, and greets you only if you stay silent."""
        self._asked = True
        self._greet_at = time.monotonic() - quiet + GREET_AFTER if self.get("greet_on_wake") else None
        self._keep_talking()

    def _greet(self) -> None:
        """Say hello without making you wait for it: the microphone stays open."""
        self._greet_at = None
        text, audio, rate = random.choice(self._greetings) if self._greetings else (GREETINGS[0], None, 0)
        self.replied.emit(text)
        if audio is not None and len(audio):
            try:
                self.c.tts.play(audio, rate)
                self._ignore_until = time.monotonic() + len(audio) / rate + 0.25
            except Exception as e:
                log.warning("Couldn't play the greeting: %s", e)

    def _music_on(self) -> bool:
        try:
            return self.engine.music_is_on()
        except Exception:
            return False

    def _conversation_tick(self) -> None:
        """Listen for the next request. Ends the conversation after a quiet spell."""
        if self._greet_at is not None and time.monotonic() >= self._greet_at:
            self._greet()
            self._keep_talking()
        left = self._talk_until - time.monotonic()
        if left <= 0 and self._showing and self.wake_ok:
            # The quiet time is over, but you can still see the popup. autohide.py decides when it goes.
            self._talk_until = self._talk_until or time.monotonic()
            self._asked = False
            left = 1.0
        if left <= 0:
            self._talk_until = 0.0
            self._asked = False
            self._greet_at = None
            self.mic.close()
            self.conversation_ended.emit()
            self._idle_state()
            return
        if self._greet_at is not None:
            left = min(left, self._greet_at - time.monotonic())
        audio = self._record(wait=left, clean=self._after_greeting)
        if audio is None:
            self._handle_cmds(block=False)  # typed text, a reminder to read out, pause, ...
            return
        if self._voiced < self._shortest():
            return  # a click or a cough
        short = self._voiced < SHORTEST
        self._greet_at = None
        self.mic.close()
        self._state(PROCESSING, "Transcribing…")
        text = self._without_greeting(self._text_of(audio))
        del audio
        from emerus.audio.wakephrase import match_wake

        called = match_wake(text) if text else None
        if self._early is not None:
            self._asked = False
            self._process_text(called or text or self._early.text, spoken=True)
        elif called == "":  # "Hey Emerus" again
            self._called(time.monotonic() - self._quiet_since)
        elif called or text and self._for_me(text) and not (short and self.engine.understanding.plan(text) != [Intent("record_stop")]):
            self._asked = False
            self._process_text(called or text, spoken=True)
        # Anything else is talk in the room or a song's lyrics: leave it alone.
        self._idle_state()

    def _shortest(self) -> float:
        """How much sound may be a request. A quick "stop" is shorter than most, so it counts while the screen is being recorded."""
        return SHORT_STOP if self.engine.recording() else SHORTEST

    def _for_me(self, text: str) -> bool:
        music = self._music_on()  # lyrics get heard too, so then only clear commands count
        return self.engine.is_request(text, strict=music, asked=self._asked) or not music and self.engine.nearly_request(text)

    def _after_greeting(self, text: str) -> str:
        from emerus.audio.wakephrase import match_wake

        text = self._without_greeting(text)
        called = match_wake(text)
        return text if called is None else called

    @staticmethod
    def _without_greeting(text: str) -> str:
        """The microphone can hear the greeting; cut it off the front of what you said."""
        words = list(re.finditer(r"[A-Za-z0-9']+", text))
        for g in GREETINGS:
            want = re.findall(r"[a-z0-9']+", g.lower())
            for skip in range(len(want)):  # the start may be missing
                tail = want[skip:]
                got = [w.group(0).lower() for w in words[:len(tail)]]
                if len(tail) >= 2 and difflib.SequenceMatcher(None, " ".join(got), " ".join(tail)).ratio() >= 0.85:
                    return text[words[len(tail) - 1].end():].strip(" ,.!?") if len(words) >= len(tail) else ""
        return text

    def _run(self) -> None:
        try:
            self._load_components()
        except Exception as e:  # pragma: no cover
            log.exception("Startup failed")
            self._state(ERROR, f"Startup failed: {e}")
        self._idle_state()
        self.started = True

        while not self._stop.is_set():
            try:
                self._tick()
            except Exception as e:
                log.exception("Voice loop error")
                self.mic.close()
                if "PortAudio" in type(e).__name__ or "PortAudio" in str(e) or "device" in str(e).lower():
                    detail = ("Couldn't open the microphone. Check that one is connected and that "
                              "Windows Settings > Privacy & security > Microphone allows desktop apps. "
                              "Retrying in 10 seconds. Typing still works.")
                    wait = 10
                else:
                    detail, wait = f"{type(e).__name__}: {e}. Retrying in 3 seconds.", 3
                self._state(ERROR, detail)
                end = time.monotonic() + wait
                while time.monotonic() < end and not self._stop.is_set():
                    self._handle_cmds(block=True)  # typed requests still work
                self._idle_state()
        self.mic.close()

    def _handle_cmds(self, block: bool) -> bool:
        """Process queued commands. Returns True if a request was handled."""
        try:
            cmd, arg = self._cmds.get(timeout=0.25) if block else self._cmds.get_nowait()
        except queue.Empty:
            return False
        if cmd == "text":
            self.mic.close()
            self._process_text(str(arg), spoken=False)
            return True
        if cmd == "teach":
            self._greet_at = None
            try:
                self._teach_name()
            finally:
                self.mic.close()
            self._keep_talking()
            self._idle_state()
            return True
        if cmd == "compose":
            self._compose_cmd(*arg)
            return True
        if cmd == "dict_start":
            self._begin_dictation()
            self._idle_state()
            return False
        if cmd == "dict_stop":
            self._end_dictation()
            self._idle_state()
            return False
        if cmd == "dict_set":
            self.dictation.set_text(str(arg))
            return False
        if cmd == "dict_clear":
            self.dictation.clear()
            return False
        if cmd == "say":
            self._greet_at = None
            self.mic.close()
            self.replied.emit(str(arg))
            self._speak(str(arg))
            self._idle_state()
            return True
        return False

    def _tick(self) -> None:
        if self.paused:
            self.mic.close()
            self._idle_state()
            # Wait until resumed; still accept typed requests while paused.
            while self.paused and not self._stop.is_set():
                self._handle_cmds(block=True)
            self._idle_state()
            return

        if self.dictating:
            if self.voice_ok:
                self._ptt.clear()
                self._listen_and_process(dictation=True)
                self._handle_cmds(block=False)
            else:
                self._handle_cmds(block=True)  # typed text still goes to the pad
            return

        if self.composing:
            self._compose_tick()
            return

        if self._ptt.is_set() and self.voice_ok:
            self._ptt.clear()
            self._listen_and_process()
            return

        if time.monotonic() < self._deaf_until:
            self.mic.close()
            self._handle_cmds(block=True)  # typed requests and reminders still work
            return

        if self.in_conversation and self.voice_ok:
            self._conversation_tick()
            return

        if self.wake_ok:
            self.mic.open()
            frame = self.mic.read(timeout=0.2)
            if frame is not None and self.c.wake.detect(frame):
                self._dismissed.clear()
                self.woken.emit()  # the popup shows now; the rest is worked out while you see it
                self._after_wake()
                return
            self._handle_cmds(block=False)
        else:
            self.mic.close()
            self._handle_cmds(block=True)

    def _after_wake(self) -> None:
        """The wake phrase was heard. Was there more, are you still talking, or is it time to say hello?"""
        w = self.c.wake
        rest, cut = getattr(w, "remainder", ""), getattr(w, "cut_off", False)
        audio, quiet = getattr(w, "audio", None), getattr(w, "quiet", 0.45)
        self._quiet_since = time.monotonic() - quiet
        if audio is not None:
            w.audio = None
        w.reset()
        if not rest and not cut:
            more = self._goes_on(quiet)
            if more is None:
                self._called(max(quiet, BREATH))
                return
            audio, cut, quiet = more if audio is None else np.concatenate([audio, more]), True, 0.0
        if audio is None:
            self._process_text(rest, spoken=True)
            return
        self._finish_request(rest, audio, cut, quiet)

    def _goes_on(self, quiet: float) -> Optional[np.ndarray]:
        """After "Hey Emerus" and a short pause: the start of what you say next, or None if you wait."""
        level = max(0.012, (getattr(self.c.wake, "_noise", None) or 0.0) * 3)
        frames, loud = [], 0
        end = time.monotonic() + 1.5
        while quiet < BREATH and time.monotonic() < end and not self._stop.is_set() and not self.paused:
            f = self.mic.read(timeout=0.3)
            if f is None:
                continue
            frames.append(f)
            if _loudness(f) > level:
                loud, quiet = loud + 1, 0.0
                if loud >= 2:
                    return np.concatenate(frames)
            else:
                quiet += FRAME / SAMPLE_RATE
        return None

    def _finish_request(self, rest: str, audio: np.ndarray, cut: bool, quiet: float) -> None:
        """The wake burst already holds (the start of) a request: hear it out, then handle it."""
        from emerus.audio.wakephrase import match_wake

        # Recognized just now, up to its last word? Then that needn't be done again.
        known = None if cut or not self.engine.sounds_finished(rest) else rest
        more = self._record(seed=audio, seed_quiet=quiet, known=known, clean=lambda t: match_wake(t) or "", first=rest)
        self.mic.close()
        if self.paused or more is None:
            return
        if known is None or self._more_said:
            self._state(PROCESSING, "Transcribing…")
            whole = match_wake(self._text_of(more))
            if whole is None and (cut or self._more_said or not rest):
                # The first look at half a sentence was wrong: "Hey Emma, are you there?"
                self._take_back()
                self.false_alarm.emit()
                self._idle_state()
                return
            rest = whole if whole is not None else rest
        del more, audio  # discard the recording
        if not rest and self._early is None:
            self._called(time.monotonic() - self._quiet_since)
            return
        self._process_text(rest or self._early.text, spoken=True)

    def _text_of(self, audio: np.ndarray) -> str:
        """The recording's text, from the recognition that ran during the last pause if there was one."""
        guess, self._guess = self._guess, None
        if guess is not None:
            guess.done.wait(10)
            if guess.text is not None:
                return guess.text
        return self._transcribe(audio)

    def _pause_needed(self, text: str, normal: float) -> float:
        """How much quiet means you're done, given what you said so far."""
        if self.composing:
            return self._compose_pause(text)
        try:
            finished = self.engine.sounds_finished(text)
        except Exception as e:
            log.warning("Couldn't judge a request: %s", e)
            finished = None
        if finished is None:
            return normal
        return min(QUICK_END, normal) if finished else max(SLOW_END, normal)

    def _transcribe(self, audio: np.ndarray) -> str:
        if self.composing:
            return self._heard(audio, self.engine.dictation_hint)  # your own words: no hints about commands
        return self._or_the_name(audio, self._heard(audio, self.engine.speech_prompt))

    def _heard(self, audio: np.ndarray, hints: Callable[[], str]) -> str:
        prompt = None
        try:
            prompt = hints() or None
        except Exception as e:  # a missing hint must never stop speech recognition
            log.warning("No speech hints: %s", e)
        return self.c.stt.transcribe(audio, prompt=prompt, names=self.engine.people)

    def _or_the_name(self, audio: np.ndarray, text: str) -> str:
        """The text, unless it means nothing and the sound was you saying "Anubhav"."""
        if self.c.name is None or not self.c.name.ready:
            return text
        from emerus.audio.wakephrase import match_wake

        rest = match_wake(text)
        said = text if rest is None else rest
        try:
            if rest == "" or said and (dogs.said(said) or self.engine.knows(said)):
                return text
            if self.c.name.is_it(audio, sure=rest is None and not self._asked):
                return "Anubhav" if rest is None else "Hey Emerus, Anubhav"
            return "Hey Emerus, Anubhav" if rest and self.c.name.ends_with(audio) else text
        except Exception as e:
            log.warning("Couldn't compare the sound: %s", e)
            return text

    # ------------------------------------------------ "teach Anubhav"
    def _teach_name(self) -> None:
        """Listen to you saying it a few times, and learn the sound. The recordings are dropped."""
        if self.c.name is None or not self.voice_ok:
            self.replied.emit("I need the microphone for that, and voice input isn't working.")
            return
        takes: list[np.ndarray] = []
        self.replied.emit(f"Say “Anubhav” {ownvoice.SAMPLES} times. Wait for me after each one. First one: go.")
        misses = 0
        while len(takes) < ownvoice.SAMPLES:
            take = self._one_word()
            if self.paused or self._dismissed.is_set() or self._stop.is_set():
                return
            if take is None or not self.c.name.usable(take):
                misses += 1
                if misses >= 4:
                    self.replied.emit("I couldn't hear it well enough, so I stopped. Type “teach Anubhav” to try again.")
                    return
                self.replied.emit("I didn't get that one. Say just “Anubhav”, a bit closer to the microphone.")
                continue
            takes.append(take)
            left = ownvoice.SAMPLES - len(takes)
            if left:
                self.replied.emit(f"Got it. {left} more: say “Anubhav”.")
        self.mic.close()
        try:
            learned = self.c.name.teach(takes)
        except OSError as e:
            log.warning("Couldn't save what was taught: %s", e)
            self.replied.emit("I learned it, but couldn't save it. It works until Emerus restarts.")
            return
        self.replied.emit("Learned it. Now just say “Anubhav”." if learned else
                          "Those sounded too different from each other. Type “teach Anubhav” to try again.")

    def _one_word(self, wait: float = 8.0) -> Optional[np.ndarray]:
        """Record one short thing you say, or None after `wait` seconds of quiet."""
        self.mic.open()
        self._state(LISTENING, "Say “Anubhav”.")
        self._talk_until = time.monotonic() + wait  # keeps the popup open
        end, room = time.monotonic() + wait, getattr(self.c.wake, "_noise", None) or 0.0
        frames: list[np.ndarray] = []
        voiced, quiet = 0, 0.0
        while time.monotonic() < end and not (self.paused or self._dismissed.is_set() or self._stop.is_set()):
            f = self.mic.read(timeout=0.3)
            if f is None:
                continue
            frames.append(f)
            if _loudness(f) > max(0.012, room * 3):
                voiced, quiet = voiced + 1, 0.0
            elif voiced:
                quiet += FRAME / SAMPLE_RATE
                if quiet >= 0.5:
                    if voiced >= 3:
                        return np.concatenate(frames)
                    voiced, quiet = 0, 0.0  # a click
            else:
                frames = frames[-4:]
            if len(frames) * FRAME > 4 * SAMPLE_RATE:
                return np.concatenate(frames)
        return None

    # ------------------------------------------------ before you've finished the sentence
    def _may_start(self, text: str) -> Optional[early.Intent]:
        try:
            return early.find(self.engine, text)
        except Exception as e:  # then it simply waits for the end
            log.warning("Couldn't judge an early start: %s", e)
            return None

    def _start_early(self, intent, text: str) -> None:
        self._greet_at = None
        self._early_at = time.monotonic()
        self.heard.emit(text)
        self._early = early.start(self.engine, intent, text)
        self.replied.emit(self._early.reply.text)
        if self._early.reply.after:
            self._follow_up(self._early.reply.after)

    def _take_back(self) -> None:
        started, self._early = self._early, None
        if started is not None and (after := started.undo()):
            self._follow_up(after)

    def _record(self, *args, **kw) -> Optional[np.ndarray]:
        self._early = None
        try:
            return self._listen(*args, **kw)
        finally:
            self._sound_since = None

    def _listen(self, dictation: bool = False, seed: Optional[np.ndarray] = None,
                seed_quiet: float = 0.0, wait: Optional[float] = None, known: Optional[str] = None,
                clean: Callable[[str], str] = str, first: str = "", composing: bool = False) -> Optional[np.ndarray]:
        """Record until the user stops talking. Returns None if nothing was said.

        `wait` is set between requests in a conversation: how long to wait for speech.
        `seed` is speech already recorded, `seed_quiet` the silence at its end, `known` its text.
        `clean` takes the wake phrase or the greeting off the text before it's judged.
        `first` is what's known of the request so far. Safe commands may start before the end (see early.py).
        Afterwards `_more_said` tells whether anything was said beyond the seed."""
        self._more_said = False
        self._voiced = 0.0
        self._guess = _Guess(self._transcribe, seed, known) if known is not None else None
        needed: Optional[float] = None  # set once the guess is in
        self.mic.open()
        silence_needed = float(self.get("silence_seconds"))
        max_secs = float(self.get("max_utterance_seconds"))
        if dictation:
            # Longer pauses and sentences are normal when thinking out loud.
            silence_needed, max_secs = max(silence_needed, 1.5), max(max_secs, 30.0)
            self._state(LISTENING, "Dictating… say stop dictation to finish.")
        elif composing:
            max_secs = max(max_secs, 30.0)
            self._state(LISTENING, WRITING)
        elif wait is not None:
            self._state(LISTENING, IN_CONVERSATION)
        else:
            self._state(LISTENING, "I'm listening…")
        frames: list[np.ndarray] = []
        started = False
        quiet_time = 0.0
        t0 = time.monotonic()
        noise_floor = None
        if seed is not None or wait is not None:
            # The room's noise level is already known; the first sound here may be a voice.
            noise_floor = getattr(self.c.wake, "_noise", None)
        if seed is not None:
            frames, started, quiet_time = [seed], True, seed_quiet
        loudest = max((_loudness(seed[i:i + FRAME]) for i in range(0, len(seed) - FRAME + 1, FRAME)), default=0.0) \
            if seed is not None else 0.0
        soft_time = quiet_time  # time since you were last clearly louder than the room
        stale = False  # there was sound, maybe you, after recognition started
        levels: list[float] = []
        # Lyrics say "pause" and "next" too, so with music on only what follows "Hey Emerus" may start early.
        may_start = not dictation and not composing and not self.engine.has_pending and (seed is not None or wait is None or self._asked or not self._music_on())
        look: Optional[_Guess] = None  # a first look while you're still talking
        ready = (self._may_start(first), first) if first and may_start else (None, "")
        judged = None  # the last guess that was checked for a command
        since_look = 0.0  # speech after what `ready` is based on
        over_greeting = 0  # frames of sound while the greeting played: its echo, or you
        recorded = len(seed) if seed is not None else 0
        while not self._stop.is_set():
            if self.paused or (dictation and not self.dictating):
                return None
            if self._dismissed.is_set() and not dictation and not composing:
                return None
            if wait is not None and not started and (not self._cmds.empty() or self._ptt.is_set()):
                return None
            f = self.mic.read(timeout=0.3)
            if f is None:
                continue
            rms = _loudness(f)
            if not started and time.monotonic() < self._ignore_until:
                frames.append(f)  # our own greeting: keep it in case you talk over it, but don't react
                recorded += len(f)
                if rms > max(0.012, (noise_floor or 0.0) * 3):
                    over_greeting, quiet_time = over_greeting + 1, 0.0
                else:
                    quiet_time += FRAME / SAMPLE_RATE
                continue
            if over_greeting >= 3 and not started:
                # You may have given a request over the greeting: hear it out instead of dropping it.
                started, self._voiced = True, over_greeting * FRAME / SAMPLE_RATE
            if noise_floor is None:
                noise_floor = rms
            noise_floor = min(noise_floor * 1.01 + 1e-6, rms) if not started else noise_floor
            levels.append(rms)
            noise_floor = max(noise_floor, _steady(levels) or 0.0)  # something started humming: that's the room now
            threshold = max(0.012, noise_floor * 3)
            if started and self._sound_since is None:
                self._sound_since = time.monotonic()
            if not started and wait is not None and len(frames) > 12 and rms <= threshold:
                recorded -= sum(len(x) for x in frames[:-6])
                frames = frames[-6:]  # only the last half second before you speak matters
            frames.append(f)
            recorded += len(f)
            dur = recorded / SAMPLE_RATE
            # A room that got noisier isn't you: sound far below your voice counts as quiet.
            if rms > (max(threshold, loudest * 0.1) if started else threshold):
                loudest = max(loudest, rms)
                self._more_said = True
                self._voiced += FRAME / SAMPLE_RATE
                since_look += FRAME / SAMPLE_RATE
                started, quiet_time = True, 0.0
                if dictation or rms > loudest * SOFT:
                    soft_time = 0.0
                    self._guess = needed = None  # you went on, so it's out of date
                else:
                    soft_time, stale = soft_time + FRAME / SAMPLE_RATE, True
            elif started:
                quiet_time += FRAME / SAMPLE_RATE
                soft_time += FRAME / SAMPLE_RATE
            if started and (quiet_time > 0 or soft_time > 0):
                spoke = seed is not None or self._voiced >= self._shortest()  # more than a click or a cough
                if stale and quiet_time >= GUESS_AFTER and soft_time < SOFT_GUESS_AFTER + SOFT_EXTRA:
                    self._guess = needed = None  # it may have missed a soft last word
                if self._guess is None and spoke and not dictation \
                        and (quiet_time >= GUESS_AFTER or soft_time >= SOFT_GUESS_AFTER):
                    self._guess, stale = self._start_guess(np.concatenate(frames)), False
                waiting = self._guess is not None and not self._guess.done.is_set()
                if needed is None and self._guess is not None and not waiting:
                    needed = self._pause_needed(clean(self._guess.text or ""), silence_needed)
                # Until the text is in, keep listening: you may go on.
                enough = silence_needed if needed is None else needed
                if not waiting and (quiet_time >= enough or soft_time >= enough + SOFT_EXTRA):
                    break
            if may_start and started:
                g = self._guess if self._guess is not None and self._guess.done.is_set() else None
                if g is not None and g is not judged:
                    said, judged, since_look = clean(g.text or ""), g, 0.0
                    ready = self._may_start(said), said
                elif look is not None and look.done.is_set():
                    said, look = clean(look.text or ""), None
                    ready = self._may_start(said), said
                if ready[0] is not None and (ready[0].action in early.GOES_ON or quiet_time > 0 and since_look <= EARLY_REST):
                    self._start_early(*ready)
                    may_start = False
            if may_start and started and look is None and not first and getattr(self.c.stt, "took", 0.0) <= LOOK_WITHIN and self._guess is None \
                    and EARLY_LOOK <= self._voiced < EARLY_LOOK + FRAME / SAMPLE_RATE and quiet_time == 0:
                look, since_look = self._start_look(np.concatenate(frames)), 0.0
            if not started and time.monotonic() - t0 > (5 if wait is None else wait):
                return None
            if dur >= max_secs:
                break
        if not started:
            return None
        self._quiet_since = time.monotonic() - quiet_time - getattr(self.mic, "behind", 0.0)
        return np.concatenate(frames)

    def _start_guess(self, audio: np.ndarray) -> _Guess:
        return _Guess(self._transcribe, audio).start()

    def _start_look(self, audio: np.ndarray) -> _Guess:
        """Is it "pause" or "lock in"? Asked once, while you may still be talking."""
        return self._start_guess(audio)

    def _listen_and_process(self, dictation: bool = False) -> None:
        audio = self._record(dictation=dictation)
        if audio is None and dictation and self.dictating and not self.paused:
            return  # nothing said yet; keep the mic open and keep dictating
        self.mic.close()
        if audio is None and dictation:
            return
        if audio is None:
            if self.engine.has_pending:
                quietly = self.engine._pending.missing == "site_query"  # you only wanted the page open
                self.engine.cancel_pending()
                if not self._dismissed.is_set() and not quietly:
                    self.replied.emit("I didn't hear an answer, so I didn't do anything.")
            self._idle_state()
            return
        self._state(PROCESSING, "Transcribing…")
        text = self._heard(audio, self.engine.pad_hint) if dictation else self._text_of(audio)
        del audio  # discard the recording
        if not text and dictation:
            return
        if not text and self._early is not None:
            text = self._early.text
        if not text:
            self.replied.emit("Sorry, I didn't catch that.")
            self._idle_state()
            return
        self._process_text(text, spoken=True)

    def _process_text(self, text: str, spoken: bool, aside: bool = False) -> None:
        if (self.composing or self.dictating) and not aside and not self.engine.has_pending:
            from emerus.audio.wakephrase import match_wake

            words = match_wake(text) or text
            if self.engine.ends_recording(words):
                self._process_text(words, spoken, aside=True)
                return
        if self.composing and not aside and not self.engine.has_pending:
            self._compose_text(text, spoken)
            return
        if self.dictating and not aside:
            self.heard.emit(text)
            before = self.dictation.last_saved
            reply, expects = self.dictation.handle(text)
            self.dictation_prompt.emit(reply if expects else "")
            if self.dictation.last_saved is not None and self.dictation.last_saved != before:
                self.dictation_saved.emit(str(self.dictation.last_saved))
            if reply:
                self.replied.emit(reply)
                if not self.paused:
                    self._speak(reply)
            self._idle_state()
            return
        self._greet_at = None
        started, self._early = self._early, None
        began = time.monotonic()
        if started is None or text != started.text:
            self.heard.emit(text)
        self._state(PROCESSING, "Thinking…")
        reply: Reply = self.engine.handle(text) if started is None else early.finish(self.engine, text, started)
        if started is not None:
            began = self._early_at  # so "understood" is below zero if it began before you stopped talking
        if started is None or text != started.text or reply.text != started.reply.text:
            self.replied.emit(reply.text)
        # Act first, then talk. Only turning the microphone off comes last, because it cuts off the voice.
        # A routine can carry several follow-up actions, comma-separated ("lockin,pause").
        afters = [a for a in (reply.after or "").split(",") if a]
        for after in afters:
            if after != "pause":
                self._follow_up(after)
        acted = time.monotonic()
        aloud = reply.aloud
        if aloud and not self.paused and not self._dismissed.is_set():
            self._speak(aloud)
        self.times.add(request=self.engine.last_action, understood=began - self._quiet_since if spoken else None,
                       done=acted - began, talked=time.monotonic() - acted)
        if spoken or self.in_conversation:
            self._keep_talking()  # counted from the end of the reply
        if "pause" in afters:
            self._follow_up("pause")
        if reply.expects_answer and spoken and self.voice_ok and not self.paused:
            # Follow-up question: listen straight away, no wake word needed.
            self._listen_and_process()
            return
        self._idle_state()

    def _behind(self, text: str) -> None:
        self.working.emit(text)
        self.behind.emit(text)

    def _point(self, rect: tuple, question: str, wait: bool) -> None:
        """Show where the next click or word goes. Waits for the fin, but never for long."""
        there = threading.Event()
        self.pointing.emit(rect, question, there.set)
        if wait:
            there.wait(FIN_WAIT)

    def _follow_up(self, after: str) -> None:
        self.on_after(after)
        if after == "pause":
            self.pause()
        elif after == "dictation":
            self._begin_dictation()
        elif after in ("copy", "gmail"):
            self._compose_after(after)
        elif after == "teach":
            self._cmds.put(("teach", None))
        else:
            if after == "dogs":
                self._deaf_until = time.monotonic() + dogs.SECONDS
            self.action_after.emit(after)

    def _speak(self, text: str) -> None:
        if self.c.tts is None or not self.c.tts.ready or self.paused:
            return
        self._state(SPEAKING, text)
        try:
            self.c.tts.speak(text)
        except Exception as e:
            log.warning("TTS failed: %s", e)
            self.component_status.emit("Voice", False, f"Playback failed: {e}")

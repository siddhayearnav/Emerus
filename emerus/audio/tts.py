"""Local text-to-speech with Kokoro or Piper. Audio is generated in memory and played
directly; nothing is saved. If the chosen voice can't load, Emerus uses
the Piper voice. If that is missing too, it shows the reply as text only and says so in the popup.
"""

from __future__ import annotations

import importlib.util
import logging
import os
import queue
import re
import threading
import time
from collections import OrderedDict
from pathlib import Path
from typing import Iterator, Optional

import numpy as np

log = logging.getLogger("emerus.tts")


def _import_piper():
    try:
        from piper_tts import PiperVoice, SynthesisConfig  # piper-tts >= 1.4 name
    except ImportError:
        from piper import PiperVoice, SynthesisConfig  # older name
    return PiperVoice, SynthesisConfig


KOKORO_MODEL = "kokoro-v1.0.fp16.onnx"  # sounds the same as the full model, and is faster
KOKORO_VOICES = "voices-v1.0.bin"
KOKORO_PACE = 1.1  # Kokoro talks slower than the Piper voices; this evens them out
BACKUP_VOICE = "en_US-lessac-medium.onnx"

# Short openings that many replies share. Made once in the background, so they play at once.
OPENINGS = ["Okay.", "Got it:", "Moved.", "Snoozed.", "Sorry, I didn't catch that."]
MAX_CACHED = 64  # pieces of speech kept in memory (never on disk)
PAUSE = 0.12  # seconds between sentences


class PiperBackend:
    """A Piper voice: one .onnx file with its .json config next to it."""

    def __init__(self, voice_path: Path, speed: float = 1.0):
        self.voice_path = Path(voice_path)
        self.speed = speed
        self._voice = None

    def check(self) -> tuple[bool, str]:
        try:
            _import_piper()
        except Exception:
            return False, "Voice library missing. Run: pip install piper-tts"
        if not self.voice_path.is_file():
            return False, f"Voice not found at {self.voice_path}. Run scripts\\setup.ps1 -DownloadModels."
        cfg = self.voice_path.with_suffix(self.voice_path.suffix + ".json")
        if not cfg.is_file():
            return False, f"Voice config missing: {cfg.name} must sit next to the .onnx file."
        return True, f"Voice ready ({self.voice_path.stem})"

    def load(self) -> None:
        PiperVoice, _ = _import_piper()
        self._voice = PiperVoice.load(str(self.voice_path))

    def synthesize(self, text: str) -> Iterator[tuple[np.ndarray, int]]:
        _, SynthesisConfig = _import_piper()
        normal = getattr(getattr(self._voice, "config", None), "length_scale", None) or 1.0
        for chunk in self._voice.synthesize(text, SynthesisConfig(length_scale=normal / self.speed)):
            yield np.frombuffer(chunk.audio_int16_bytes, dtype=np.int16), chunk.sample_rate


class KokoroBackend:
    """A Kokoro voice, such as am_onyx. All its voices share one model file."""

    def __init__(self, folder: Path, voice: str, speed: float = 1.0):
        self.folder = Path(folder)
        self.voice = voice
        self.speed = speed * KOKORO_PACE
        self._model = None

    def check(self) -> tuple[bool, str]:
        if importlib.util.find_spec("kokoro_onnx") is None:
            return False, "Kokoro voice library missing. Run: pip install kokoro-onnx"
        for name in (KOKORO_MODEL, KOKORO_VOICES):
            if not (self.folder / name).is_file():
                return False, f"Voice file not found: {self.folder / name}. Run scripts\\setup.ps1 -DownloadModels."
        return True, f"Voice ready ({self.voice})"

    def load(self) -> None:
        import onnxruntime
        from kokoro_onnx import Kokoro

        options = onnxruntime.SessionOptions()
        # More threads were no faster on a laptop, and slowed everything else down.
        options.intra_op_num_threads = min(4, os.cpu_count() or 1)
        session = onnxruntime.InferenceSession(
            str(self.folder / KOKORO_MODEL), options, providers=["CPUExecutionProvider"])
        model = Kokoro.from_session(session, str(self.folder / KOKORO_VOICES))
        if self.voice not in model.get_voices():
            raise RuntimeError(f"Kokoro has no voice called {self.voice!r}.")
        # The first run is slow, and it proves the voice really works on this PC.
        model.create("Ready.", voice=self.voice, speed=self.speed, lang=self._lang)
        self._model = model

    @property
    def _lang(self) -> str:
        return "en-gb" if self.voice.startswith("b") else "en-us"

    def synthesize(self, text: str) -> Iterator[tuple[np.ndarray, int]]:
        samples, rate = self._model.create(text, voice=self.voice, speed=self.speed, lang=self._lang)
        yield (np.clip(samples, -1.0, 1.0) * 32767).astype(np.int16), rate


def split_sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\"'])", text.strip())
    return [p for p in parts if re.search(r"\w", p)]


def speech_pieces(text: str) -> list[str]:
    """What to make and play one after the other: sentences, with a long first one cut at its
    first comma, so the voice starts sooner."""
    pieces = split_sentences(text)
    if pieces:
        for opening in OPENINGS:
            if pieces[0].startswith(opening + " "):
                return [opening, pieces[0][len(opening) + 1 :], *pieces[1:]]
        m = re.match(r"(.{12,}?[,;:])\s+(\S+\s+\S+\s+\S.*)$", pieces[0], re.S)
        if m:
            pieces[:1] = [m.group(1), m.group(2)]
    return pieces


def trim_silence(audio: np.ndarray, rate: int, keep: float = 0.04) -> np.ndarray:
    """Cut the silence voices leave at both ends (about half a second after a sentence)."""
    if not len(audio):
        return audio
    level = np.abs(audio.astype(np.int32))
    loud = np.flatnonzero(level > max(1, level.max() * 0.015))
    if not len(loud):
        return audio[:0]
    pad = int(rate * keep)
    return audio[max(0, loud[0] - pad) : loud[-1] + 1 + pad]


def _read_ahead(chunks: Iterator) -> Iterator:
    """Make the next sentence while the current one plays, so there are no long gaps."""
    items: queue.Queue = queue.Queue(maxsize=1)
    cancelled = threading.Event()

    def put(item) -> bool:
        while not cancelled.is_set():
            try:
                items.put(item, timeout=0.1)
                return True
            except queue.Full:
                pass
        return False

    def work() -> None:
        try:
            for chunk in chunks:
                if not put((chunk, None)):
                    return
            put((None, None))
        except Exception as e:
            put((None, e))

    threading.Thread(target=work, name="emerus-voice", daemon=True).start()
    try:
        while True:
            chunk, error = items.get()
            if error is not None:
                raise error
            if chunk is None:
                return
            yield chunk
    finally:
        cancelled.set()


class TextToSpeech:
    """Speaks with the first voice that loads. Later ones are fallbacks."""

    def __init__(self, *backends):
        self._backends = list(backends)
        self._active = None
        self._stop = threading.Event()
        self._cache: "OrderedDict[str, tuple[np.ndarray, int]]" = OrderedDict()
        self._cache_lock = threading.Lock()
        self._speaking = threading.Event()
        self.error: Optional[str] = None

    @classmethod
    def from_settings(cls, models_dir: Path, get) -> "TextToSpeech":
        speed = min(2.0, max(0.5, float(get("voice_speed"))))
        files = dict.fromkeys([get("piper_voice_file"), BACKUP_VOICE])
        voices = [PiperBackend(models_dir / "piper" / f, speed) for f in files]
        if get("voice_engine") == "kokoro":
            voices.insert(0, KokoroBackend(models_dir / "kokoro", get("kokoro_voice"), speed))
        return cls(*voices)

    def check(self) -> tuple[bool, str]:
        try:
            import sounddevice  # noqa: F401
        except Exception as e:
            return False, f"Audio output unavailable: {e}"
        if self._active is not None:
            _, msg = self._active.check()
            return True, msg + (f". {self.error}" if self.error else "")
        problems = []
        for backend in self._backends:
            ok, msg = backend.check()
            if ok:
                return True, f"{msg}. Using the backup voice: {' '.join(problems)}" if problems else msg
            problems.append(msg)
        return False, " ".join(problems)

    def load(self) -> None:
        import sounddevice  # noqa: F401

        self._active = None
        problems = []
        for backend in self._backends:
            ok, msg = backend.check()
            if ok:
                try:
                    backend.load()
                except Exception as e:
                    ok, msg = False, f"Voice failed to load: {e}"
            if ok:
                with self._cache_lock:
                    self._cache.clear()
                self._active = backend
                threading.Thread(target=self._prepare_openings, name="emerus-openings", daemon=True).start()
                self.error = f"Using the backup voice: {' '.join(problems)}" if problems else None
                log.info("%s", self.check()[1])
                return
            log.warning("%s", msg)
            problems.append(msg)
        self.error = " ".join(problems)
        raise RuntimeError(self.error)

    @property
    def ready(self) -> bool:
        return self._active is not None

    def stop(self) -> None:
        self._stop.set()
        try:
            import sounddevice as sd

            sd.stop()  # a greeting started with play()
        except Exception:
            pass

    def _prepare_openings(self) -> None:
        for text in OPENINGS:
            while self._speaking.is_set():  # a real reply comes first
                time.sleep(0.1)
            try:
                self._piece(text)
            except Exception as e:
                log.warning("Couldn't prepare %r: %s", text, e)
                return

    def _piece(self, text: str) -> tuple[np.ndarray, int]:
        """The audio for one piece of speech, from memory if it was said before."""
        with self._cache_lock:
            if text in self._cache:
                self._cache.move_to_end(text)
                return self._cache[text]
        parts, rate = [], 22050
        for audio, rate in self._active.synthesize(text):
            parts.append(audio)
        audio = trim_silence(np.concatenate(parts), rate) if parts else np.zeros(0, dtype=np.int16)
        if len(text) <= 80:
            with self._cache_lock:
                self._cache[text] = (audio, rate)
                while len(self._cache) > MAX_CACHED:
                    self._cache.popitem(last=False)
        return audio, rate

    def _chunks(self, text: str) -> Iterator[tuple[np.ndarray, int]]:
        """Every piece of `text` in order, with a short pause after each one but the last."""
        pieces = speech_pieces(text)
        for i, piece in enumerate(pieces):
            audio, rate = self._piece(piece)
            if i < len(pieces) - 1 and piece[-1] in ".!?":
                audio = np.concatenate([audio, np.zeros(int(rate * PAUSE), dtype=np.int16)])
            yield audio, rate

    def render(self, text: str) -> tuple[np.ndarray, int]:
        """Make the audio for `text` without playing it, for phrases that must start instantly."""
        parts, rate = [], 22050
        for audio, rate in self._chunks(text):
            parts.append(audio)
        return (np.concatenate(parts) if parts else np.zeros(0, dtype=np.int16)), rate

    def play(self, audio: np.ndarray, rate: int) -> None:
        """Start playing ready-made audio and return at once."""
        import sounddevice as sd

        sd.play(audio, rate, latency="low")

    def speak(self, text: str) -> None:
        """Blocking: synthesize and play. Returns early if stop() is called."""
        if self._active is None or not text:
            return
        import sounddevice as sd

        self._stop.clear()
        self._speaking.set()
        stream = None
        try:
            for audio, rate in _read_ahead(self._chunks(text)):
                if self._stop.is_set():
                    break
                if stream is None:
                    stream = sd.OutputStream(samplerate=rate, channels=1, dtype="int16", latency="low")
                    stream.start()
                # Write in small blocks so stop() takes effect quickly.
                block = rate // 10
                for i in range(0, len(audio), block):
                    if self._stop.is_set():
                        break
                    stream.write(audio[i : i + block])
        finally:
            self._speaking.clear()
            if stream is not None:
                try:
                    if self._stop.is_set():
                        stream.abort()
                    else:
                        stream.stop()
                    stream.close()
                except Exception:
                    pass

"""Local wake-word detection with openWakeWord (ONNX runtime, CPU).

Pretrained phrases that ship with openWakeWord: "hey_jarvis", "alexa",
"hey_mycroft". There is no pretrained "Emerus" model; you can train a custom
one with openWakeWord's training notebook and point the wake_word setting at
the resulting .onnx file. See README.md.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Optional

import numpy as np

from emerus.paths import INSTALLED

log = logging.getLogger("emerus.wake")

# The other wake words' models may not be used commercially, so the installed app comes without them.
NOT_INSTALLED = "The installed Emerus only listens for Hey Emerus. Choose it in Settings, or use the Talk button."
FRAME = 1280  # 80 ms at 16 kHz
PRETTY = {"hey_jarvis": "Hey Jarvis", "alexa": "Alexa", "hey_mycroft": "Hey Mycroft"}


class WakeWord:
    def __init__(self, name_or_path: str, threshold: float = 0.5):
        self.name_or_path = name_or_path
        self.threshold = threshold
        self._model = None
        self._key: Optional[str] = None
        self.error: Optional[str] = None

    @property
    def phrase(self) -> str:
        if self.name_or_path in PRETTY:
            return PRETTY[self.name_or_path]
        return Path(self.name_or_path).stem.replace("_", " ").title()

    def _model_path(self) -> Optional[str]:
        p = Path(self.name_or_path)
        if p.suffix == ".onnx":
            return str(p) if p.is_file() else None
        import openwakeword

        # openWakeWord 0.4 exposes `models`; 0.5+ exposes `MODELS` with .tflite paths
        # and keeps the matching .onnx file next to it after download_models().
        table = getattr(openwakeword, "MODELS", None) or getattr(openwakeword, "models", {})
        info = table.get(self.name_or_path)
        if not info:
            return None
        onnx = Path(info["model_path"]).with_suffix(".onnx")
        return str(onnx) if onnx.is_file() else None

    def check(self) -> tuple[bool, str]:
        try:
            import openwakeword  # noqa: F401
        except Exception:
            return False, NOT_INSTALLED if INSTALLED else "Wake word library missing. Run: pip install openwakeword. Use the Talk button meanwhile."
        if self._model_path() is None:
            return False, f"Wake word model '{self.name_or_path}' not found. Use the Talk button or shortcut."
        return True, f"Wake word ready: say '{self.phrase}'"

    def load(self) -> None:
        ok, msg = self.check()
        if not ok:
            self.error = msg
            raise RuntimeError(msg)
        from openwakeword.model import Model

        path = self._model_path()
        import inspect

        params = inspect.signature(Model.__init__).parameters
        if "wakeword_models" in params:  # openWakeWord 0.5+
            self._model = Model(wakeword_models=[path], inference_framework="onnx")
        else:  # openWakeWord 0.4.x
            self._model = Model(wakeword_model_paths=[path])
        log.info("Wake word model loaded: %s", path)

    @property
    def ready(self) -> bool:
        return self._model is not None

    def reset(self) -> None:
        if self._model is not None and hasattr(self._model, "reset"):
            self._model.reset()

    def detect(self, frame: np.ndarray) -> bool:
        if self._model is None:
            return False
        scores = self._model.predict(frame)
        return any(v >= self.threshold for v in scores.values())

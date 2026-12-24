"""Makes a faster copy of the speech model: numbers of 8 bits instead of 16.

It's the same model with slightly rounded numbers (whisper.cpp calls the format "q8_0"). It is about
half the size, recognizes speech roughly a fifth faster, and understood as much as the original in our
tests. The copy is made once, on this computer, next to the original, which stays as it is.
"""

from __future__ import annotations

import logging
import os
import struct
from pathlib import Path

import numpy as np

log = logging.getLogger("emerus.stt")

MAGIC = 0x67676D6C
F32, F16, Q8_0 = 0, 1, 8
Q8_FILE = 2007  # "q8_0, second version of the format" in the file's header
BLOCK = 32  # numbers that share one scale
KEEP = {"encoder.positional_embedding", "decoder.positional_embedding"}  # whisper.cpp wants these in full


def small_copy(model: Path) -> Path:
    return model.with_name(f"{model.stem}-q8_0.bin")


def faster_copy(model: Path) -> Path:
    """The faster copy of `model`, made now if there is none. The original if that isn't possible."""
    model = Path(model)
    copy = small_copy(model)
    if model.stem.endswith(("-q8_0", "-q5_0", "-q5_1")):
        return model
    if copy.is_file() and not model.is_file():
        return copy
    try:
        if copy.is_file() and copy.stat().st_mtime >= model.stat().st_mtime:
            return copy
        part = copy.with_suffix(f".{os.getpid()}.part")
        try:
            _convert(model, part)
            os.replace(part, copy)  # only a complete file ever gets the real name
        finally:
            part.unlink(missing_ok=True)
        log.info("Made a faster copy of the speech model: %s", copy.name)
        return copy
    except (OSError, ValueError, struct.error) as e:
        log.warning("Using the original speech model: %s", e)
        return model


def _rounded(x: np.ndarray) -> bytes:
    x = x.astype(np.float32).reshape(-1, BLOCK)
    scale = np.abs(x).max(axis=1) / 127
    v = x * np.divide(1.0, scale, out=np.zeros_like(scale), where=scale > 0)[:, None]
    out = np.empty(len(x), dtype=[("scale", "<f2"), ("numbers", "i1", BLOCK)])
    out["scale"], out["numbers"] = scale, np.round(v)
    return out.tobytes()


def _convert(src: Path, dst: Path) -> None:
    with open(src, "rb") as f, open(dst, "wb") as g:
        def take(n: int) -> bytes:
            b = f.read(n)
            if len(b) != n:
                raise ValueError("the model file is incomplete")
            return b

        def copy(n: int) -> bytes:
            b = take(n)
            g.write(b)
            return b

        if struct.unpack("<I", copy(4))[0] != MAGIC:
            raise ValueError("not a whisper.cpp model")
        header = list(struct.unpack("<11i", take(44)))
        if header[10] not in (F32, F16):
            raise ValueError("the model is already a smaller kind")
        header[10] = Q8_FILE
        g.write(struct.pack("<11i", *header))
        mels, bins = struct.unpack("<2i", copy(8))
        copy(4 * mels * bins)
        for _ in range(struct.unpack("<i", copy(4))[0]):  # the vocabulary
            copy(struct.unpack("<I", copy(4))[0])
        done = 0
        while head := f.read(12):
            dims, length, kind = struct.unpack("<3i", head)
            shape = struct.unpack(f"<{dims}i", take(4 * dims))
            name = take(length)
            if kind not in (F32, F16):
                raise ValueError(f"unexpected kind of numbers: {kind}")
            data = take(int(np.prod(shape)) * (4 if kind == F32 else 2))
            if dims == 2 and shape[0] % BLOCK == 0 and name.decode() not in KEEP and not name.endswith(b".bias"):
                data, kind, done = _rounded(np.frombuffer(data, "<f4" if kind == F32 else "<f2")), Q8_0, done + 1
            g.write(struct.pack("<3i", dims, length, kind) + struct.pack(f"<{dims}i", *shape) + name + data)
        if not done:
            raise ValueError("nothing in the model could be made smaller")

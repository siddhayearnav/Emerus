"""A second listen for names: "play warehouse", or was that "play The Weeknd"?

The speech model writes down ordinary words sooner than names it rarely saw, so a
short name often comes out as something else that sounds alike. But the model can
also be asked the other way round: how well does this recording fit "play The
Weeknd"? This asks that for every name on a list, right after the normal
recognition, while the model still holds the recording.

If a name fits about as well as the words the model wrote, the name wins. If the
words fit clearly better, they stay, so real song titles aren't touched.

pywhispercpp has no call for this, so it uses the whisper library underneath it
directly. When anything about that isn't as expected, it switches itself off and
recognition works as before.
"""

from __future__ import annotations

import ctypes
import heapq
import logging
import re
import sys
import time
from pathlib import Path
from typing import Iterable, Optional

import numpy as np

log = logging.getLogger("emerus.names")

TESTED = "1.5."  # the pywhispercpp versions whose layout this knows
MARGIN = 4.0  # how much worse (natural log) a name may fit than the words that were written
FLOOR = -8.5  # a name that fits worse than this isn't what was said, whatever else was written
# Being reminded of names like these makes the model better at telling names apart.
CONTEXT = "Artists: Drake, Arijit Singh, Billie Eilish, AP Dhillon, Coldplay, Karan Aujla, SZA, Pritam."
MAX_LOOKS = 60  # stop searching after this many steps...
MAX_TIME = 0.25  # ...or seconds, so an answer never takes long, even on a busy computer
MAX_AGAIN = 0.6  # seconds for listening to the rest of a sentence again...
MAX_WORDS = 80  # ...and pieces of words
ENDS = (".", ",", "!", "?", " on", " in", " and", " please", " for", " by")


def _pointer(ctx) -> int:
    """The whisper context inside pywhispercpp's object, or 0 if it isn't laid out as expected."""
    size = type(ctx).__basicsize__
    if size not in (48, 56, 64) or sys.maxsize < 2 ** 32:
        return 0
    words = (ctypes.c_uint64 * (size // 8)).from_address(id(ctx))
    holder = words[2]
    if not holder or holder % 8 or words[3] != holder:  # the object, and the owner of the same object
        return 0
    return ctypes.c_uint64.from_address(holder).value


class NameCheck:
    def __init__(self, model, threads: int = 4):
        """`model` is a loaded pywhispercpp Model."""
        import importlib.metadata

        import _pywhispercpp as pw

        version = importlib.metadata.version("pywhispercpp")
        if not version.startswith(TESTED):
            raise RuntimeError(f"not tried with pywhispercpp {version}")
        near = Path(pw.__file__).parent
        files = [*near.glob("whisper*.dll"), *near.glob("pywhispercpp.libs/*whisper*")]
        if not files:
            raise RuntimeError("no separate whisper library")
        self._ctx = ctypes.c_void_p(_pointer(model._ctx))
        if not self._ctx.value:
            raise RuntimeError("unexpected object layout")
        lib = self._lib = ctypes.CDLL(str(files[0]))
        ints = ctypes.POINTER(ctypes.c_int)
        for name, result, args in (
            ("whisper_n_vocab", ctypes.c_int, []), ("whisper_token_sot", ctypes.c_int, []), ("whisper_token_eot", ctypes.c_int, []),
            ("whisper_token_not", ctypes.c_int, []), ("whisper_token_prev", ctypes.c_int, []), ("whisper_get_logits", ctypes.POINTER(ctypes.c_float), []),
            ("whisper_tokenize", ctypes.c_int, [ctypes.c_char_p, ints, ctypes.c_int]), ("whisper_token_to_str", ctypes.c_char_p, [ctypes.c_int]),
            ("whisper_decode", ctypes.c_int, [ints, ctypes.c_int, ctypes.c_int, ctypes.c_int]),
        ):
            fn = getattr(lib, name)
            fn.restype, fn.argtypes = result, [ctypes.c_void_p, *args]
        self._n = lib.whisper_n_vocab(self._ctx)
        if self._n != pw.whisper_n_vocab(model._ctx):
            raise RuntimeError("unexpected answer from the whisper library")
        self.threads = threads
        self._eot = lib.whisper_token_eot(self._ctx)
        self._start = [lib.whisper_token_prev(self._ctx), *self.tokens(" " + CONTEXT), lib.whisper_token_sot(self._ctx),
                       lib.whisper_token_not(self._ctx)]
        self._ends = [self._eot, *(t[0] for t in map(self.tokens, ENDS) if len(t) == 1)]
        self._tree: dict = {}
        self._names: tuple = ()
        self._whole: dict[str, bool] = {}

    def tokens(self, text: str) -> list[int]:
        buf = (ctypes.c_int * 256)()
        n = self._lib.whisper_tokenize(self._ctx, text.encode("utf-8"), buf, 256)
        return list(buf[:max(n, 0)])

    def familiar(self, word: str) -> bool:
        """Does the speech model know this word as a whole? Rare names it has to piece together."""
        if word not in self._whole:
            self._whole[word] = len(self.tokens(" " + word)) == 1
        return self._whole[word]

    def again(self, before: str, names: Iterable[str]) -> Optional[str]:
        """What the last recording says after `before`, now that these names may come up. None if it takes too long."""
        end = time.perf_counter() + MAX_AGAIN
        path = [self._start[0], *self.tokens(f" Hello, this is {', '.join(names)}."), *self._start[-2:]]
        path += self.tokens(" " + before.strip()) if before.strip() else []
        lp, said = self._logprobs(path, 0), b""
        for _ in range(MAX_WORDS):
            t = int(lp[:self._eot + 1].argmax())
            if t == self._eot:
                return said.decode("utf-8", "replace").strip()
            if time.perf_counter() > end:
                break
            said += self._lib.whisper_token_to_str(self._ctx, t)
            path.append(t)
            lp = self._logprobs(path, len(path) - 1)
        return None

    def set_names(self, names: Iterable[tuple[str, str]]) -> None:
        """(how it may be written, the name it stands for)."""
        names = tuple(names)
        if names == self._names:
            return
        self._names, self._tree = names, {}
        for written, name in names:
            capitals = " ".join(w[:1].upper() + w[1:] for w in written.split())
            for form in {written, capitals, written.lower()}:
                node = self._tree
                for t in self.tokens(" " + form):
                    node = node.setdefault(t, {})
                node.setdefault(None, name)

    def _logprobs(self, tokens: list[int], past: int) -> np.ndarray:
        """How likely each next token is, after `tokens`. Everything before `past` was sent already."""
        new = tokens[past:]
        if self._lib.whisper_decode(self._ctx, (ctypes.c_int * len(new))(*new), len(new), past, self.threads):
            raise RuntimeError("whisper_decode failed")
        at = ctypes.addressof(self._lib.whisper_get_logits(self._ctx).contents)
        row = np.ctypeslib.as_array((ctypes.c_float * self._n).from_address(at + 4 * self._n * (len(new) - 1))).astype(np.float64)
        row -= row.max()
        return row - np.log(np.exp(row).sum())

    def better(self, before: str, words: str) -> Optional[str]:
        """The name that was probably said after `before`, if one fits about as well as `words`."""
        return self.fits(before, words)[0] if self._tree else None

    def fits(self, before: str, words: str) -> tuple[Optional[str], float, float]:
        """(the best name, how well it fits, how well `words` fit) after `before`, in the last recording."""
        end = time.perf_counter() + MAX_TIME
        start = self._start + self.tokens(" " + before.strip())
        n = len(start)
        first = self._logprobs(start, 0)
        ends = lambda lp: float(np.logaddexp.reduce(lp[self._ends]))  # noqa: E731
        path, lp, written = list(start), first, 0.0
        for t in self.tokens(" " + words.strip()):
            written += float(lp[t])
            path.append(t)
            lp = self._logprobs(path, n)
        written += ends(lp)
        # Always go on with the likeliest beginning. A longer one is never likelier, so the first
        # complete name to come up is the best one.
        queue = [(-float(first[t]), i, [t], node) for i, (t, node) in enumerate(self._tree.items())]
        heapq.heapify(queue)
        count, looks = len(queue), 0
        while queue:
            cost, _, tail, node = heapq.heappop(queue)
            if isinstance(node, str):
                return node, -cost, written
            if -cost < max(written - MARGIN, FLOOR) or looks >= MAX_LOOKS or time.perf_counter() > end:
                break
            looks += 1
            lp = self._logprobs(start + tail, n)
            for t, nxt in node.items():
                count += 1
                if t is None:
                    heapq.heappush(queue, (cost - ends(lp), count, tail, nxt))
                else:
                    heapq.heappush(queue, (cost - float(lp[t]), count, tail + [t], nxt))
        return None, -np.inf, written

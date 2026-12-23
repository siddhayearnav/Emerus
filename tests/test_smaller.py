"""The faster copy of the speech model: right numbers, made once, and never in the way."""

import struct

import numpy as np

from emerus.audio.smaller import MAGIC, Q8_FILE, faster_copy

RNG = np.random.default_rng(0)


def tensor(name, x, kind):
    head = struct.pack("<3i", x.ndim, len(name), kind) + struct.pack(f"<{x.ndim}i", *reversed(x.shape))
    return head + name.encode() + x.astype("<f2" if kind == 1 else "<f4").tobytes()


def model(path, weights, extra=b""):
    header = struct.pack("<I", MAGIC) + struct.pack("<11i", 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 1)
    mels = struct.pack("<2i", 2, 3) + np.zeros(6, "<f4").tobytes()
    words = struct.pack("<i", 2) + b"".join(struct.pack("<I", len(w)) + w for w in (b"hey", b"emerus"))
    path.write_bytes(header + mels + words + tensor("a.weight", weights, 1)
                     + tensor("a.bias", weights[0], 0) + tensor("encoder.positional_embedding", weights, 0) + extra)
    return path


def test_numbers_stay_close_and_the_rest_is_untouched(tmp_path):
    w = RNG.normal(size=(4, 64))
    w[1] = 0
    src = model(tmp_path / "m.bin", w)
    out = faster_copy(src)
    assert out.name == "m-q8_0.bin"
    a, b = src.read_bytes(), out.read_bytes()
    start = a.index(b"a.weight") + 8
    assert struct.unpack_from("<i", b, 4 + 40)[0] == Q8_FILE
    assert a[48:start - 20] == b[48:start - 20]  # everything before the kind of numbers
    got = np.frombuffer(b[start:start + 8 * 34], dtype=[("s", "<f2"), ("n", "i1", 32)])
    back = (got["s"][:, None].astype(np.float32) * got["n"]).reshape(4, 64)
    assert np.abs(back - w).max() < 0.03
    assert b[start + 8 * 34:] == a[start + 4 * 64 * 2:]  # biases and positions
    assert not list(tmp_path.glob("*.part"))


def test_it_is_made_once_and_again_for_a_new_model(tmp_path):
    src = model(tmp_path / "m.bin", RNG.normal(size=(4, 64)))
    out = faster_copy(src)
    first = out.stat().st_mtime_ns
    assert faster_copy(src) == out and out.stat().st_mtime_ns == first
    assert faster_copy(out) == out


def test_the_original_is_used_when_no_copy_can_be_made(tmp_path):
    bad = tmp_path / "bad.bin"
    bad.write_bytes(b"not a model")
    cut = model(tmp_path / "cut.bin", RNG.normal(size=(4, 64)))
    cut.write_bytes(cut.read_bytes()[:-10])
    for p in (bad, cut):
        assert faster_copy(p) == p
    assert {p.name for p in tmp_path.iterdir()} == {"bad.bin", "cut.bin"}

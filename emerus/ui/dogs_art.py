"""The pixel dogs: gold chain, "thug life" glasses, mouth shut or barking.

Drawn as text, one letter per pixel. COATS says which color each letter gets.
"""

from __future__ import annotations

import numpy as np

_TOP = [
    "........KKKKKKKKKKKK........",
    "...KKKKKFFFFFFFFFFFFKKKKK...",
    "..KEEEEKFFFFFFFFFFFFKEEEEK..",
    ".KEEEEEKFFFFFFFFFFFFKEEEEEK.",
    ".KEEEEEKFFFFFFFFFFFFKEEEEEK.",
    "KEEEEEKFFFFFFFFFFFFFFKEEEEEK",
    "KEEEGGGGGGGGGGGGGGGGGGGGEEEK",
    "KEEEGGGGGGGGGGGGGGGGGGGGEEEK",
    "KEEEEEKGWGWGGFFGWGWGGKEEEEEK",
    "KEEEEEKGGWGWGFFGGWGWGKEEEEEK",
    "KEEEEKFGGGGGFFFFGGGGGFKEEEEK",
    "KEEEEKFFGGGFLLLLFGGGFFKEEEEK",
]
_SHUT = [
    "KEEEEKFFFFLLNNNNLLFFFFKEEEEK",
    "KEEEEKFFFLLLNNNNLLLFFFKEEEEK",
    ".KEEEKFFFLLLLNNLLLLFFFKEEEK.",
    ".KEEEKKFFLLKLKKLKLLFFKKEEEK.",
    "..KKK.KKFFLLKLLKLLFFKK.KKK..",
    ".......KKFFLLLLLLFFKK.......",
]
_OPEN = [
    "KEEEEKFFFLLLNNNNLLLFFFKEEEEK",
    "KEEEEKFFFLLLLNNLLLLFFFKEEEEK",
    ".KEEEKFFLKKKKKKKKKKLFFKEEEK.",
    ".KEEEKFFLKTMMMMMMTKLFFKEEEK.",
    "..KKK.KFLLKMRRRRMKLLFK.KKK..",
    ".......KFLLKRRRRKLLFK.......",
]
_BODY = [
    "......KYyKKKKKKKKKKyYK......",
    ".....KFYYyFFFFFFFFyYYFK.....",
    ".....KFFYYyFFFFFFyYYFFK.....",
    "....KFFFFYYyLLLLyYYFFFFK....",
    "....KFFFFFYYyLLyYYFFFFFK....",
    "....KFFFFFLYYYYYYLFFFFFK....",
    "....KFFFFFLLYyyYLLFFFFFK....",
    "....KFFFFFLYYYYYYLFFFFFK....",
    "....KFFKFFLYYyyYYLFFKFFK....",
    "....KFFKFFLLYYYYLLFFKFFK....",
    "....KFLKLFKKKKKKKKFLKLFK....",
    ".....KKKKKK......KKKKKK.....",
]
SHUT, OPEN = _TOP + _SHUT + _BODY, _TOP + _OPEN + _BODY
WIDE, HIGH = len(SHUT[0]), len(SHUT)

_SAME = {"K": "#1a1216", "G": "#050505", "W": "#ffffff", "N": "#0d0a0c", "Y": "#ffc81f", "y": "#b87800",
         "M": "#4a0f18", "R": "#ff6f86", "T": "#ffffff"}
# F fur, E ears, L muzzle and chest. The dark dogs spell the word, the light ones are all around them.
DARK = [
    {"F": "#2b2830", "E": "#17151b", "L": "#a8652f"},
    {"F": "#5f3318", "E": "#3c1f0e", "L": "#a8652f"},
]
LIGHT = [
    {"F": "#f0d9ac", "E": "#e3bf82", "L": "#fffaf0"},
    {"F": "#f3ece0", "E": "#d9cdbb", "L": "#ffffff"},
    {"F": "#f5cd8e", "E": "#e8b566", "L": "#fff4e2"},
]
COATS = DARK + LIGHT

# One dog per X
_LETTERS = {
    "A": [".X.", "X.X", "X.X", "XXX", "X.X", "X.X", "X.X"],
    "N": ["X..X", "XX.X", "XX.X", "X.XX", "X.XX", "X..X", "X..X"],
    "U": ["X.X", "X.X", "X.X", "X.X", "X.X", "X.X", "XXX"],
    "B": ["XX.", "X.X", "X.X", "XX.", "X.X", "X.X", "XX."],
    "H": ["X.X", "X.X", "X.X", "XXX", "X.X", "X.X", "X.X"],
    "V": ["X.X", "X.X", "X.X", "X.X", "X.X", ".X.", ".X."],
}
WORD = ["..".join(_LETTERS[c][r] for c in "ANUBHAV") for r in range(7)]


def picture(rows: list[str], coat: dict[str, str]) -> np.ndarray:
    """(rows, columns, 4) bytes, blue green red alpha."""
    colors = {k: [int(c[i:i + 2], 16) for i in (5, 3, 1)] + [255] for k, c in {**_SAME, **coat}.items()}
    colors["."] = [0, 0, 0, 0]
    return np.array([[colors[c] for c in row] for row in rows], np.uint8)

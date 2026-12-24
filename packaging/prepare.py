"""Writes the two files the build needs into packaging/out: the .exe's version details and everyone's licences."""

import importlib.metadata as md
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "packaging" / "out"
sys.path.insert(0, str(ROOT))
from emerus import __version__  # noqa: E402

BUNDLED = ["PySide6", "PySide6_Essentials", "PySide6_Addons", "shiboken6", "numpy", "sounddevice", "cffi", "pycparser", "pywhispercpp", "piper-tts",
           "onnxruntime", "mutagen", "icalendar", "recurring-ical-events", "x-wr-timezone", "python-dateutil", "six", "tzdata",
           "typing_extensions", "comtypes", "requests", "urllib3", "idna", "certifi", "charset-normalizer", "tqdm", "platformdirs", "pathvalidate",
           "winrt-runtime", "winrt-Windows.Media.Control", "winrt-Windows.Storage.Streams", "winrt-Windows.Foundation", "pyinstaller"]
OTHERS = """Speech model: ggml-base.en (whisper.cpp's version of OpenAI Whisper), made smaller by Emerus. MIT License, Copyright (c) 2022 OpenAI.
Voice: en_US-joe-medium, from rhasspy/piper-voices. Public domain (CC0).
Speech sounds: eSpeak NG, inside Piper. GNU General Public License, version 3 or later.
FFmpeg, inside Qt Multimedia: GNU Lesser General Public License, version 2.1 or later. Source: https://ffmpeg.org
Python: Python Software Foundation License, version 2. See https://docs.python.org/3/license.html
"""


def notices() -> str:
    parts = ["Emerus is made with the work of other people. Their licences are below.\n", OTHERS]
    for name in BUNDLED:
        try:
            d = md.distribution(name)
        except md.PackageNotFoundError:
            print(f"Not installed, so not listed: {name}")
            continue
        m = d.metadata
        kind = m.get("License-Expression") or (m.get("License") or "").strip().split("\n")[0][:120] or ", ".join(
            c.rsplit(" :: ", 1)[-1] for c in m.get_all("Classifier") or [] if c.startswith("License"))
        texts = [f for f in d.files or [] if re.search(r"dist-info.*(licen[sc]e|copying|notice)", str(f), re.I)]
        parts.append(f"{'=' * 78}\n{m['Name']} {d.version}: {kind or 'see below'}\n")
        for f in texts:
            p = Path(d.locate_file(f))
            if p.is_file():
                parts.append(p.read_text(encoding="utf-8", errors="replace"))
        if not texts:
            print(f"No licence text in the package: {m['Name']} ({kind})")
    parts.append(f"{'=' * 78}\nInter font: SIL Open Font License 1.1\n")
    parts.append((ROOT / "emerus/ui/fonts/LICENSE-Inter.txt").read_text(encoding="utf-8"))
    return "\n".join(parts)


def version_info() -> str:
    four = tuple([*map(int, __version__.split(".")), 0, 0, 0, 0][:4])
    strings = {"CompanyName": "Emerus", "FileDescription": "Emerus", "FileVersion": __version__, "InternalName": "Emerus",
               "OriginalFilename": "Emerus.exe", "ProductName": "Emerus", "ProductVersion": __version__}
    rows = ", ".join(f"StringStruct({k!r}, {v!r})" for k, v in strings.items())
    return (f"VSVersionInfo(ffi=FixedFileInfo(filevers={four}, prodvers={four}, mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1, subtype=0x0, "
            f"date=(0, 0)), kids=[StringFileInfo([StringTable('040904B0', [{rows}])]), VarFileInfo([VarStruct('Translation', [1033, 1200])])])")


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "THIRD-PARTY-NOTICES.txt").write_text(notices(), encoding="utf-8")
    (OUT / "version.txt").write_text(version_info(), encoding="utf-8")

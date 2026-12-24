# PyInstaller recipe: Emerus, Python and everything it needs in one folder (dist/Emerus).
# Run it through packaging/build.ps1.
import os
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules, copy_metadata

ROOT = Path(SPECPATH).parent
MODELS = Path(os.environ.get("EMERUS_MODELS_DIR", ROOT / "models"))
UI = ROOT / "emerus" / "ui"

# Only files that may be passed on to other people. Not here on purpose: the bark recordings (a real person's
# voice notes), the openWakeWord models (not for commercial use) and the Lessac voice (for research only).
datas = [(str(f), "emerus/assistant") for f in (ROOT / "emerus" / "assistant").glob("*.json")]
datas += [(str(f), "emerus/ui") for f in UI.glob("*.svg")]
datas += [(str(UI / "fonts"), "emerus/ui/fonts"), (str(UI / "mascot"), "emerus/ui/mascot")]
datas += [(str(f), "plugins_examples") for f in (ROOT / "plugins_examples").glob("*.py")]
datas += [(str(MODELS / "whisper" / "ggml-base.en-q8_0.bin"), "models/whisper")]
datas += [(str(MODELS / "piper" / f"en_US-joe-medium.onnx{x}"), "models/piper") for x in ("", ".json")]
datas += [(str(ROOT / "packaging" / "out" / "THIRD-PARTY-NOTICES.txt"), ".")]
datas += collect_data_files("piper_tts", includes=["espeak-ng-data/**"])
datas += collect_data_files("tzdata")
datas += copy_metadata("pywhispercpp")  # emerus/audio/names.py checks its version
missing = [src for src, _ in datas if not os.path.exists(src)]
if missing:
    raise SystemExit(f"Missing: {missing}")

a = Analysis(
    [str(ROOT / "packaging" / "start.py")],
    pathex=[str(ROOT)],
    datas=datas,
    hiddenimports=["piper", "piper_tts", "_pywhispercpp", *collect_submodules("emerus"), *collect_submodules("winrt.windows.media.control"),
                   "winrt.windows.foundation", "winrt.windows.foundation.collections", "winrt.windows.storage.streams"],
    excludes=["openwakeword", "scipy", "sklearn", "joblib", "kokoro_onnx", "phonemizer", "espeakng_loader", "pytest", "_pytest", "pygments",
              "pip", "setuptools", "tkinter", "piper_tts.train", "torch", "flask", "matplotlib", "IPython", "PySide6.QtWebEngineCore",
              "PySide6.QtWebEngineWidgets", "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtPdf", "PySide6.Qt3DCore", "PySide6.QtCharts"],
)
# Parts of Qt that come along but Emerus never uses.
UNUSED = ("opengl32sw", "qt6quick", "qt6qml", "qt6pdf", "qpdf", "virtualkeyboard",
          "libcrypto-3-x64", "libssl-3-x64")  # OpenSSL for Qt, picked up from whatever program is on PATH. Python has its own
a.binaries = [b for b in a.binaries if not any(u in b[0].lower() for u in UNUSED)]
a.datas = [d for d in a.datas if "translations" not in d[0].lower()]
exe = EXE(PYZ(a.pure), a.scripts, exclude_binaries=True, name="Emerus", console=False, upx=False,
          icon=str(UI / "mascot" / "emerus.ico"), version=str(ROOT / "packaging" / "out" / "version.txt"))
COLLECT(exe, a.binaries, a.datas, name="Emerus", upx=False)

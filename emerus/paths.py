"""Where Emerus keeps files.

- User data (settings + reminders database): %USERPROFILE%\\.emerus  (Windows)
  or ~/.local/share/emerus elsewhere. Override with EMERUS_DATA_DIR.
  Not in AppData on purpose: Windows redirects AppData for programs started from inside
  packaged apps, which gave Emerus two different sets of settings.
- Models (speech, voice): <project>/models. Override with EMERUS_MODELS_DIR.

- If you teach Emerus how you say "Anubhav": an outline of the sound (see audio/ownvoice.py), in the data folder.

Nothing else is written. Audio, transcripts and conversations are never saved.
"""

from __future__ import annotations

import os
import sys
import zlib
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
INSTALLED = bool(getattr(sys, "frozen", False))  # the installed app, not the project folder run with Python
# What to do when a program file is missing.
REPAIR = "Install Emerus again to repair it." if INSTALLED else "Run scripts\\setup.ps1 -DownloadModels."


def instance_name() -> str:
    """The local pipe that keeps Emerus to one copy per set of data."""
    folder = os.environ.get("EMERUS_DATA_DIR")
    return "emerus-single-instance" + (f"-{zlib.crc32(str(Path(folder).resolve()).lower().encode()):08x}" if folder else "")


def data_dir() -> Path:
    override = os.environ.get("EMERUS_DATA_DIR")
    if override:
        p = Path(override)
    elif sys.platform == "win32":
        p = Path.home() / ".emerus"
    else:
        p = Path.home() / ".local" / "share" / "emerus"
    p.mkdir(parents=True, exist_ok=True)
    return p


def old_data_dirs() -> list[Path]:
    """Folders earlier versions used on Windows (see emerus/storage/migrate.py)."""
    if sys.platform != "win32" or os.environ.get("EMERUS_DATA_DIR"):
        return []
    base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    return [base / "Emerus", *sorted(base.glob("Packages/Claude_*/LocalCache/Local/Emerus"))]


def models_dir() -> Path:
    override = os.environ.get("EMERUS_MODELS_DIR")
    p = Path(override) if override else PROJECT_DIR / "models"
    p.mkdir(parents=True, exist_ok=True)
    return p


def db_path() -> Path:
    return data_dir() / "emerus.db"

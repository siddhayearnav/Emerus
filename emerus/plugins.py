"""Plugins (optional feature): small Python "skills" you drop into a folder.

A plugin is one .py file in the plugins folder (Privacy page > Open data folder
> plugins, or the button under Features > Plugins). It looks like this:

    NAME = "Coin flip"
    DESCRIPTION = "Say 'flip a coin'."
    PHRASES = [r"flip a coin", r"heads or tails"]      # regular expressions

    def handle(text, match, ctx):
        import random
        return random.choice(["Heads.", "Tails."])     # the spoken reply

`ctx` gives a few helpers: ctx.now(), ctx.add_reminder(text, when),
ctx.reminders(), ctx.data_dir (a folder just for this plugin) and ctx.log.

Read this before approving a plugin
-----------------------------------
A plugin is ordinary Python code. It runs inside Emerus with the same access to
your files as Emerus itself; ctx is a convenience, not a sandbox. So:

- Plugins are off until you switch the feature on, and each file must be
  approved by you. Emerus records the file's SHA-256 fingerprint when you
  approve it. If the file changes afterwards, it's treated as unapproved and
  won't load until you approve it again.
- Built-in phrases always win, so a plugin can't take over "delete all
  reminders" or other built-in commands. Plugins only see requests nothing else
  understood, before the language model is asked.
- Emerus's network guard still blocks outbound connections made through
  Python's socket module, but a plugin is code you're trusting and could undo
  that. Only approve files you wrote or have read.
"""

from __future__ import annotations

import hashlib
import importlib.util
import logging
import re
import shutil
import sys
import threading
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from types import ModuleType
from typing import Callable, Optional

log = logging.getLogger("emerus.plugins")

MAX_PLUGINS = 30
MAX_PHRASES = 20
MAX_REPLY = 300
EXAMPLES_DIR = Path(__file__).resolve().parent.parent / "plugins_examples"


def plugins_dir(base: Path) -> Path:
    p = base / "plugins"
    p.mkdir(parents=True, exist_ok=True)
    return p


def fingerprint(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@dataclass
class PluginInfo:
    file: str  # file name inside the plugins folder
    path: Path
    sha256: str
    name: str = ""
    description: str = ""
    status: str = "new"  # new | approved | changed | error | off
    error: str = ""
    phrases: list[re.Pattern] = field(default_factory=list)
    module: Optional[ModuleType] = None


class PluginContext:
    """Helpers handed to a plugin's handle(). Convenience only, not a security boundary."""

    def __init__(self, info: PluginInfo, db, clock: Callable[[], datetime], base: Path):
        self._db = db
        self._clock = clock
        self.name = info.name
        self.data_dir = base / "plugin-data" / re.sub(r"[^\w-]", "_", Path(info.file).stem)
        self.log = logging.getLogger(f"emerus.plugin.{Path(info.file).stem}")

    def now(self) -> datetime:
        return self._clock()

    def add_reminder(self, text: str, when) -> str:
        """when: a timezone-aware datetime, or a number of minutes from now. Returns a description."""
        from emerus.assistant.actions import MAX_REMINDER_CHARS, clean_text
        from emerus.assistant.timeparse import describe

        now = self._clock()
        if isinstance(when, (int, float)):
            when = now + timedelta(minutes=float(when))
        if not isinstance(when, datetime) or when.tzinfo is None:
            raise ValueError("when must be minutes from now or a timezone-aware datetime")
        if not now < when < now + timedelta(days=732):
            raise ValueError("reminders must be in the future and within two years")
        r = self._db.add_reminder(clean_text(text, MAX_REMINDER_CHARS), when)
        return f"{r.text} {describe(r.due_at, now)}"

    def reminders(self) -> list[tuple[str, datetime]]:
        return [(r.text, r.due_at) for r in self._db.pending_reminders()]


class PluginManager:
    def __init__(self, base: Path, get: Callable[[str], object], set_: Callable[[str, object], None],
                 db=None, clock: Callable[[], datetime] = lambda: datetime.now().astimezone()):
        self.base = base
        self.get = get
        self.set = set_
        self.db = db
        self.clock = clock
        self._lock = threading.RLock()
        self.plugins: list[PluginInfo] = []

    @property
    def folder(self) -> Path:
        return plugins_dir(self.base)

    def enabled(self) -> bool:
        return bool(self.get("feature_plugins"))

    def _approved(self) -> dict:
        v = self.get("approved_plugins") or {}
        return dict(v) if isinstance(v, dict) else {}

    def scan(self) -> list[PluginInfo]:
        """Find plugin files and load the approved, unchanged ones."""
        approved = self._approved()
        found: list[PluginInfo] = []
        files = sorted(p for p in self.folder.glob("*.py") if not p.name.startswith("_"))[:MAX_PLUGINS]
        for p in files:
            try:
                info = PluginInfo(p.name, p, fingerprint(p))
            except OSError as e:
                found.append(PluginInfo(p.name, p, "", status="error", error=str(e)))
                continue
            info.name = p.stem.replace("_", " ")
            want = approved.get(p.name)
            if want is None:
                info.status = "new"
            elif want != info.sha256:
                info.status = "changed"
            elif not self.enabled():
                info.status = "off"
            else:
                self._load(info)
            found.append(info)
        with self._lock:
            self.plugins = found
        return found

    def _load(self, info: PluginInfo) -> None:
        modname = f"emerus_plugin_{re.sub(r'[^0-9a-zA-Z_]', '_', info.path.stem)}"
        try:
            # Load exactly the bytes we fingerprinted, so the file can't change between check and load.
            source = info.path.read_bytes()
            if hashlib.sha256(source).hexdigest() != info.sha256:
                raise RuntimeError("the file changed while loading")
            spec = importlib.util.spec_from_loader(modname, loader=None, origin=str(info.path))
            mod = importlib.util.module_from_spec(spec)
            mod.__file__ = str(info.path)
            exec(compile(source, str(info.path), "exec"), mod.__dict__)  # noqa: S102 - approved plugin code
            phrases = getattr(mod, "PHRASES", None)
            handler = getattr(mod, "handle", None)
            if not callable(handler):
                raise ValueError("it has no handle(text, match, ctx) function")
            if not isinstance(phrases, (list, tuple)) or not phrases:
                raise ValueError("PHRASES must be a list of patterns")
            compiled = [re.compile(str(x), re.I) for x in list(phrases)[:MAX_PHRASES]]
            info.name = str(getattr(mod, "NAME", info.name))[:40]
            info.description = str(getattr(mod, "DESCRIPTION", ""))[:200]
            info.phrases = compiled
            info.module = mod
            info.status = "approved"
            sys.modules.pop(modname, None)
        except Exception as e:
            info.status = "error"
            info.error = f"{type(e).__name__}: {e}"[:200]
            log.warning("Plugin %s failed to load: %s", info.file, info.error)

    def approve(self, file: str) -> Optional[str]:
        p = self.folder / file
        if p.parent != self.folder or not p.is_file():
            return "That plugin file isn't there."
        approved = self._approved()
        approved[file] = fingerprint(p)
        self.set("approved_plugins", approved)
        self.scan()
        info = next((i for i in self.plugins if i.file == file), None)
        return info.error if info and info.status == "error" else None

    def revoke(self, file: str) -> None:
        approved = self._approved()
        approved.pop(file, None)
        self.set("approved_plugins", approved)
        self.scan()

    def install_examples(self) -> int:
        n = 0
        for src in sorted(EXAMPLES_DIR.glob("*.py")):
            dst = self.folder / src.name
            if not dst.exists():
                shutil.copyfile(src, dst)
                n += 1
        self.scan()
        return n

    # ----------------------------------------------------------- matching
    def match(self, text: str) -> Optional[tuple[PluginInfo, re.Match]]:
        if not self.enabled():
            return None
        with self._lock:
            plugins = list(self.plugins)
        for info in plugins:
            if info.status != "approved":
                continue
            for rx in info.phrases:
                m = rx.search(text)
                if m:
                    return info, m
        return None

    def run(self, info: PluginInfo, text: str, m: re.Match) -> str:
        from emerus.assistant.actions import clean_text

        ctx = PluginContext(info, self.db, self.clock, self.base)
        try:
            out = info.module.handle(text, m, ctx)
        except Exception as e:
            log.warning("Plugin %s raised %s", info.file, e)
            return f"The {info.name} plugin had a problem: {type(e).__name__}."
        if out is None:
            return "Done."
        try:
            return clean_text(str(out)[:MAX_REPLY], MAX_REPLY) or "Done."
        except Exception:
            return "Done."

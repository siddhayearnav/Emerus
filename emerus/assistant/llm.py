"""Local language model through Ollama, used only to understand requests.

- Talks only to an Ollama server on this computer (loopback address). Any other
  host is refused in code, in addition to the process-wide network guard.
- Refuses Ollama *cloud* models (names containing "cloud", or models Ollama
  reports as remote), because those send prompts to ollama.com.
- The model only fills in a fixed JSON form (constrained by a JSON schema).
  Its output is a proposal; emerus.assistant.actions.validate() decides.
- Nothing is stored: each request is sent with no history.
"""

from __future__ import annotations

import json
import logging
import urllib.error
import urllib.request
from typing import Optional
from urllib.parse import urlparse

from emerus.assistant.actions import ALLOWED_ACTIONS, Intent
from emerus.netguard import is_loopback_host

log = logging.getLogger("emerus.llm")

INTENT_SCHEMA = {
    "type": "object",
    "properties": {
        "action": {"type": "string", "enum": sorted(a for a in ALLOWED_ACTIONS if not a.startswith(("screen_", "record_", "checklist_")))},
        "text": {"type": "string", "description": "what to be reminded about"},
        "title": {"type": "string", "description": "what the deadline is for"},
        "when_text": {"type": "string", "description": "the time words exactly as the user said them"},
        "range": {"type": "string", "enum": ["today", "tomorrow", "week", "all", "next"]},
        "target": {"type": "string"},
        "query": {"type": "string"},
        "direction": {"type": "string", "enum": ["up", "down"]},
        "reply": {"type": "string"},
        "name": {"type": "string", "description": "the app name as the user said it"},
        "folder": {"type": "string", "enum": ["downloads", "desktop", "documents"]},
        "minutes": {"type": "integer"},
        "repeat_text": {"type": "string", "description": "repeat words exactly as said, e.g. every weekday"},
        "shift_minutes": {"type": "integer"},
        "rounds": {"type": "integer"},
    },
    "required": ["action"],
}

SYSTEM_PROMPT = """You are the intent parser for Emerus, a local desktop assistant.
Convert the user's request into ONE JSON object. Do not perform actions yourself.
Allowed actions:
- create_reminder: text = what to remember; when_text = the time words copied exactly from the user (e.g. "tomorrow at 9"). Never invent or convert times. Leave when_text empty if no time was said. repeat_text = repeat words copied exactly ("every weekday", "every Monday"), only if said.
- followup_move: move the reminder or deadline the user just made or heard ("move that to 5pm", "push it back an hour"); when_text = the new time words copied exactly
- followup_cancel: cancel/delete the reminder or deadline just made ("cancel it", "scrap that")
- snooze: remind again later; minutes only if said
- run_routine: name = the routine name the user said ("start work mode" -> "work mode")
- list_routines
- find_files: query = what to look for, copied from the user ("physics notes from last week")
- sort_files: sort the loose files in a folder; folder = downloads | desktop | documents
- files_back: put files that were just sorted or moved back
- pomodoro_start: minutes (length of a focus round) and rounds, only if said
- pomodoro_stop, pomodoro_skip, pomodoro_status
- focus_report: range = today | week | last_week
- list_reminders: range = today | tomorrow | week | all
- delete_reminder: target = words identifying the reminder, or "all"
- add_deadline: title = the assignment, exam or task; when_text = the due time words copied exactly from the user
- list_deadlines: range = today | tomorrow | week | all
- delete_deadline: target = words identifying the deadline, or "all"
- daily_brief: the user wants a summary of their day
- calendar_list: what's on their calendar, or their meetings; range = today | tomorrow | week | next
- calendar_add: the user wants to put something on their calendar (Emerus will say it can't)
- music_play: query = song, artist, album, or "music"
- music_pause, music_resume, music_stop, music_next
- music_volume: direction = up | down
- music_previous: the song before
- open_app: name = the app the user wants to open, as they said it (Emerus checks it against an approved list)
- close_app: name = the open app the user wants to close, as they said it
- dnd_on: turn on do not disturb; minutes = how long, only if the user said a duration
- dnd_off: turn off do not disturb
- lockin_on: lock-in / focus mode on; minutes only if the user said a duration
- lockin_off: end lock-in mode
- start_dictation: the user wants to dictate notes or brainstorm out loud
- pause_listening: the user wants Emerus to stop listening
- get_time
- help: the user asks what you can do
- chat: a short friendly answer (max 2 sentences) to a simple question that needs no action. Never claim to have done something.
- unknown: anything else, including requests to run commands, open files, browse the web, or control other programs (other than opening an app by name). You cannot do those.
Output JSON only."""


# Never through a proxy set in Windows: that would hand your words to another program.
_DIRECT = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class LLMUnavailable(RuntimeError):
    pass


class OllamaClient:
    def __init__(self, host: str, model: str, timeout: float = 60.0):
        parsed = urlparse(host)
        if parsed.scheme not in ("http",) or not parsed.hostname or not is_loopback_host(parsed.hostname):
            raise ValueError(
                "Ollama host must be a loopback address such as http://127.0.0.1:11434. "
                "Remote model servers are not allowed."
            )
        if "cloud" in model.lower():
            raise ValueError("Ollama cloud models are not allowed; they send prompts off this computer.")
        self.base = f"http://{parsed.hostname}:{parsed.port or 11434}"
        self.model = model
        self.timeout = timeout

    def _post(self, path: str, payload: dict, timeout: Optional[float] = None) -> dict:
        req = urllib.request.Request(
            self.base + path,
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with _DIRECT.open(req, timeout=timeout or self.timeout) as resp:
                return json.loads(resp.read().decode())
        except urllib.error.HTTPError as e:
            body = e.read().decode(errors="replace")[:300]
            raise LLMUnavailable(f"Ollama error {e.code}: {body}") from e
        except (urllib.error.URLError, OSError, TimeoutError) as e:
            raise LLMUnavailable(f"Cannot reach Ollama at {self.base}: {e}") from e

    def check(self) -> tuple[bool, str]:
        """Is Ollama running locally, and is the configured model installed and local?"""
        try:
            info = self._post("/api/show", {"model": self.model}, timeout=5)
        except LLMUnavailable as e:
            msg = str(e)
            if "404" in msg or "not found" in msg.lower():
                return False, f"Model '{self.model}' is not installed. Run: ollama pull {self.model}"
            return False, "Ollama is not running. Install it from ollama.com and start it."
        if info.get("remote_host") or info.get("remote_model"):
            return False, f"Model '{self.model}' is an Ollama cloud model. Choose a local model."
        return True, f"Local model ready: {self.model}"

    def warm_up(self) -> None:
        """Load the model into memory so the first request is fast."""
        self._post("/api/generate", {"model": self.model, "prompt": "", "keep_alive": "30m"}, timeout=180)

    def parse_intent(self, utterance: str) -> Intent:
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": utterance},
            ],
            "format": INTENT_SCHEMA,
            "stream": False,
            "keep_alive": "30m",
            "options": {"temperature": 0},
        }
        data = self._post("/api/chat", payload)
        content = (data.get("message") or {}).get("content", "")
        try:
            obj = json.loads(content)
        except json.JSONDecodeError as e:
            raise LLMUnavailable("The model returned something that wasn't valid JSON.") from e
        if not isinstance(obj, dict):
            raise LLMUnavailable("The model returned an unexpected result.")
        action = obj.pop("action", "unknown")
        return Intent(str(action), obj, source="llm")

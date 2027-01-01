"""Typed access to Emerus settings with safe defaults.

Defaults are privacy-first: network off, no online integrations, local models.
"""

from __future__ import annotations

from typing import Any

from emerus.storage.db import Database

DEFAULTS: dict[str, Any] = {
    # Global shortcut that opens the popup (and starts listening if push_to_talk_on_hotkey).
    "hotkey": "Ctrl+Alt+Space",
    "hotkey_push_to_talk": False,
    # Wake word: "hey_emerus" (Hey Emerus / Emerus, uses the local speech model),
    # one of the openWakeWord pretrained names, or a path to a custom .onnx model.
    "wake_word": "hey_emerus",
    "wake_word_enabled": True,
    "wake_threshold": 0.5,
    # Speech recognition (whisper.cpp ggml model file inside models/whisper).
    "whisper_model_file": "ggml-base.en.bin",
    "whisper_threads": 8,  # app.py keeps two processor threads free on smaller PCs
    # Local language model served by Ollama on this computer.
    "ollama_host": "http://127.0.0.1:11434",
    "ollama_model": "llama3.2:3b",
    "llm_enabled": True,
    # Spoken voice: "piper" (starts almost at once) or "kokoro" (deeper, but takes about two
    # seconds to start on a laptop; files in models/kokoro).
    "voice_engine": "piper",
    "kokoro_voice": "am_onyx",
    "voice_speed": 1.15,  # 1.0 is the voice's own pace
    # Piper .onnx file inside models/piper.
    "piper_voice_file": "en_US-joe-medium.onnx",
    "tts_enabled": True,
    # Audio input device (None = system default).
    "input_device": None,
    # Screen recordings: what they start with. Each can be switched during a recording too.
    "record_laptop_sound": False,
    "record_mic": False,
    # Local music: folder Emerus may scan for audio files to play. Nothing else is read.
    "music_folder": "",
    "music_volume": 0.6,
    # Optional features (off until you turn them on).
    "feature_deadlines": False,
    "deadline_alerts": ["3d", "1d", "2h"],  # any of 7d, 3d, 1d, 2h, 1h
    "feature_daily_brief": False,
    "daily_brief_time": "08:00",
    "daily_brief_speak": True,
    "daily_brief_last": "",  # date of the last brief, so it runs once a day
    # Optional: app launcher. Opens only programs you added here yourself.
    "feature_app_launcher": False,
    "feature_spotify": True,
    "approved_apps": [],  # [{"name": "Spotify", "path": "C:/.../Spotify.lnk"}]
    # Optional: click, type, scroll and read in the app in front, only in apps you said yes to.
    "feature_compose": False,  # emails and messages by voice, see emerus/compose
    "mail_address": "",
    "mail_secret": "",  # your Gmail app password, encrypted by Windows
    "mail_contacts": {},  # names you gave an address for: {"maya": "maya@example.com"}
    "chat_names": {},  # what you call a chat -> its real name, e.g. {"whatsapp:mum": "Mum 2"}
    "whatsapp_chats": {},  # {"names": your chats, "read": the day the whole list was read}, to find a misheard name
    "message_apps": [],  # apps you let Emerus type and press Send in
    "compose_pause_seconds": 8,  # quiet after the text before Emerus asks whether to send
    "feature_control": False,
    "control_apps": [],  # [{"exe": "chrome", "name": "Google Chrome"}]
    "my_details": {},  # what "fill in this form" may use, e.g. {"email": "..."}; see control/forms.py
    "my_info": [],  # your own saved info for forms, e.g. [{"label": "GitHub", "value": "github.com/maya"}]
    # Optional: do not disturb. "" = off, "on" = until you turn it off, or an ISO end time.
    "feature_dnd": False,
    "dnd_until": "",
    "dnd_allow_urgent": True,  # deadline alerts 2 hours or less before still come through
    # Optional: lock-in (focus) mode. "emerus lock in". Holds alerts like do not disturb,
    # can block websites you list and (if you want) music, and shows a quick-access bar.
    "feature_lockin": False,
    "lockin_until": "",
    "lockin_blocked_sites": [],  # e.g. ["instagram.com"]
    "lockin_block_music": False,
    "lockin_quick_sites": [],  # [{"name": "Docs", "url": "https://docs.google.com"}]
    "lockin_bar_pos": [],
    "lockin_intro": True,  # play a full-screen animation when you lock in
    "lockin_animation": "void_rift",  # which one; see EFFECTS in ui/lockin_fx.py
    "lockin_saved_proxy": {},  # your previous Windows proxy setting, to restore it
    # Optional: dictation pad. Voice saving only writes .txt files into these folders.
    "feature_dictation": False,
    "dictation_folders": ["~/Documents", "~/Desktop"],
    # Optional: routines. [{"name", "steps": [...], "time": "08:30" or "", "days": "weekdays", "last_run"}]
    "feature_routines": False,
    "routines": [],
    # Optional: local file and notes search. Only these folders are indexed.
    "feature_file_search": False,
    "search_folders": ["~/Documents", "~/Desktop"],
    # Sorting and moving loose files in your own folders. Always asks before it moves anything.
    "feature_file_sorting": True,
    # Optional: Pomodoro timer and focus stats.
    "feature_pomodoro": False,
    "pomodoro_work": 25,
    "pomodoro_short": 5,
    "pomodoro_long": 15,
    "pomodoro_rounds": 4,
    "pomodoro_lockin": True,  # lock in during focus rounds (if lock-in mode is on)
    "pomodoro_state": {},
    "pomodoro_owns_lockin": False,  # the running lock-in was started by the pomodoro
    "focus_weekly_report": True,  # Monday morning summary of last week's focus time
    "focus_report_last": "",
    "lockin_started": "",  # when a lock-in you started began, for focus stats
    # Optional: plugins (Python files you approve one by one; see emerus/plugins.py).
    "feature_plugins": False,
    "approved_plugins": {},  # file name -> SHA-256 of the approved version
    # Optional: phone handoff over your local network (see emerus/handoff.py).
    "feature_phone_handoff": False,
    "handoff_port": 8765,
    "handoff_token": "",
    "handoff_events": {"reminders": True, "deadlines": True, "pomodoro": True, "brief": False},
    # Optional desktop widgets (off until you switch them on).
    "widget_reminders": False,
    "widget_deadlines": False,
    "widget_today": False,
    "widget_checklist": False,
    "widget_positions": {},
    "widget_edges": {},  # the screen edge each one is docked at, "" for none (see emerus/ui/dock.py)
    # Floating music island: appears at the top of the screen while music plays.
    "widget_music": True,
    "music_island_pos": [],
    "music_island_edge": None,  # "left" or "right" stands it upright; None until it was moved
    # Optional: a link to your online calendar (see emerus/calendar/service.py). Goes online, so it needs your OK.
    "feature_calendar": False,
    "calendar_secret": "",  # its secret address (read only), encrypted by Windows for your account
    # Network. Off by default. Online integrations require explicit opt-in.
    "network_access": False,
    "online_integrations": {},  # name -> {"approved": bool, "approved_at": iso}
    # UI
    # Outline color for every Emerus window and card.
    "outline_color": "#2a2a2a",
    "outline_reset": False,  # has the old white default been replaced?
    "start_hidden": False,
    "silence_seconds": 0.8,  # shorter after a clear request, longer after half a sentence (see pipeline.py)
    # After "Hey Emerus", keep taking requests without the wake phrase until it's been quiet this long.
    "conversation_seconds": 7,
    # Your own words for modes and commands, from the Commands page (see assistant/myphrases.py).
    "my_phrases": {},  # e.g. {"lockin_on": ["lock"]}
    # How Emerus misheard you, learned when you correct it: {"walk in": "lock in"}.
    "learned_words": {},
    # People you talk about, spelled your way: ["Asha Rao"]. See assistant/people.py.
    "my_names": [],
    "phrases_without_wake": False,  # may they also be said without "Hey Emerus"?
    "greet_on_wake": True,  # "Hey! How can I help?" when you say only the wake phrase
    "max_utterance_seconds": 12,
}


class Settings:
    def __init__(self, db: Database):
        self._db = db

    def get(self, key: str) -> Any:
        if key not in DEFAULTS:
            raise KeyError(f"Unknown setting: {key}")
        return self._db.get_setting(key, DEFAULTS[key])

    def set(self, key: str, value: Any) -> None:
        if key not in DEFAULTS:
            raise KeyError(f"Unknown setting: {key}")
        self._db.set_setting(key, value)

    def as_dict(self) -> dict[str, Any]:
        stored = self._db.all_settings()
        return {k: stored.get(k, v) for k, v in DEFAULTS.items()}

"""Websites Emerus may open by name. Only these fixed addresses: nothing you say can become another one.

Emerus doesn't connect to them itself. It hands the address to your browser.
"""

from __future__ import annotations

import os
import re
import sys
from typing import Optional
from urllib.parse import quote, quote_plus

from emerus.assistant.apps import App, validate_entry

SITES: dict[str, tuple[str, str]] = {
    "gmail": ("Gmail", "https://mail.google.com/"), "youtube": ("YouTube", "https://www.youtube.com/"),
    "youtube music": ("YouTube Music", "https://music.youtube.com/"), "google": ("Google", "https://www.google.com/"),
    "google calendar": ("Google Calendar", "https://calendar.google.com/"), "google drive": ("Google Drive", "https://drive.google.com/"),
    "google docs": ("Google Docs", "https://docs.google.com/document/"), "google sheets": ("Google Sheets", "https://docs.google.com/spreadsheets/"),
    "google slides": ("Google Slides", "https://docs.google.com/presentation/"), "google maps": ("Google Maps", "https://www.google.com/maps"),
    "google classroom": ("Google Classroom", "https://classroom.google.com/"), "google meet": ("Google Meet", "https://meet.google.com/"),
    "google photos": ("Google Photos", "https://photos.google.com/"), "whatsapp web": ("WhatsApp Web", "https://web.whatsapp.com/"),
    "instagram": ("Instagram", "https://www.instagram.com/"), "facebook": ("Facebook", "https://www.facebook.com/"),
    "twitter": ("X", "https://x.com/"), "reddit": ("Reddit", "https://www.reddit.com/"), "linkedin": ("LinkedIn", "https://www.linkedin.com/"),
    "snapchat": ("Snapchat", "https://web.snapchat.com/"), "telegram": ("Telegram", "https://web.telegram.org/"),
    "discord": ("Discord", "https://discord.com/app"), "threads": ("Threads", "https://www.threads.net/"),
    "pinterest": ("Pinterest", "https://www.pinterest.com/"), "twitch": ("Twitch", "https://www.twitch.tv/"),
    "claude": ("Claude", "https://claude.ai/"), "chatgpt": ("ChatGPT", "https://chatgpt.com/"), "github": ("GitHub", "https://github.com/"),
    "wikipedia": ("Wikipedia", "https://en.wikipedia.org/"), "netflix": ("Netflix", "https://www.netflix.com/"),
    "amazon": ("Amazon", "https://www.amazon.in/"), "notion": ("Notion", "https://www.notion.so/"),
}
OTHER_NAMES = {"g mail": "gmail", "google mail": "gmail", "my mail": "gmail", "my email": "gmail", "my inbox": "gmail", "you tube": "youtube", "yt": "youtube",
               "insta": "instagram", "x": "twitter", "x.com": "twitter", "linked in": "linkedin", "snap": "snapchat", "chat gpt": "chatgpt",
               "git hub": "github", "docs": "google docs", "drive": "google drive", "maps": "google maps", "classroom": "google classroom",
               "sheets": "google sheets", "slides": "google slides", "fb": "facebook"}
SEARCH = {"youtube": "https://www.youtube.com/results?search_query={}", "google": "https://www.google.com/search?q={}",
          "youtube music": "https://music.youtube.com/search?q={}", "reddit": "https://www.reddit.com/search/?q={}",
          "amazon": "https://www.amazon.in/s?k={}", "wikipedia": "https://en.wikipedia.org/w/index.php?search={}",
          "google maps": "https://www.google.com/maps/search/{}", "pinterest": "https://www.pinterest.com/search/pins/?q={}",
          "github": "https://github.com/search?q={}", "gmail": "https://mail.google.com/mail/u/0/#search/{}"}
ASK = {"youtube", "youtube music"}  # opened to look something up, so Emerus asks what
BROWSERS = {"brave", "chrome", "google chrome", "edge", "microsoft edge", "firefox", "opera", "opera gx", "vivaldi", "arc", "browser", "my browser"}


def key(name: str) -> Optional[str]:
    """"the YouTube website" -> "youtube", or None if it isn't a site on the list."""
    n = re.sub(r"\s+", " ", name.lower()).strip(" .!?,")
    n = re.sub(r"^(?:the|my)\s+(?=\S+ (?:site|website|page)$)|\s+(?:site|website|page|\.com|dot com)$|\.com$", "", n)
    n = OTHER_NAMES.get(n, n)
    return n if n in SITES else None


def label(site: str) -> str:
    return SITES[site][0]


def is_browser(name: str) -> bool:
    return re.sub(r"\s+(?:browser|app)$", "", name.lower().strip()) in BROWSERS


def url(site: str, query: str = "") -> str:
    return SEARCH[site].format(quote_plus(query)) if query and site in SEARCH else SITES[site][1]


def gmail_draft(to: list[str], cc: list[str], bcc: list[str], subject: str, body: str) -> str:
    """Gmail's own "new message" page with everything filled in, for you to send there. "" if it's too long for that."""
    parts = {"to": ",".join(to), "cc": ",".join(cc), "bcc": ",".join(bcc), "su": subject, "body": body}
    u = SITES["gmail"][1] + "mail/?view=cm&fs=1" + "".join(f"&{k}={quote(v)}" for k, v in parts.items() if v)
    return u if len(u) <= 7000 else ""


def open_url(address: str, browser: Optional[App] = None) -> None:
    """Open an address made by url() above, in the browser you named or your usual one."""
    if not any(address.startswith(start) for start in [u for _, u in SITES.values()] + [u.split("{")[0] for u in SEARCH.values()]):
        raise ValueError("that address isn't on the list")
    if sys.platform != "win32":
        raise OSError("Opening websites is only supported on Windows.")
    if browser is None:
        os.startfile(address)  # noqa: S606 - from the fixed list above
        return
    if err := validate_entry(browser.name, browser.path):
        raise ValueError(err)
    os.startfile(browser.path, "open", address)  # noqa: S606 - your approved browser and a fixed address

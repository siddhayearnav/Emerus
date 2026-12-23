"""The only code in Emerus that talks to an online calendar.

It downloads your calendar from its "Secret address in iCal format", over HTTPS
and from calendar.google.com only. That address can only read, so there is no
code here that could change your calendar.

Redirects are refused, so the secret address can't lead to another host. Windows' proxy setting is ignored, because lock-in mode uses it
to block sites.
"""

from __future__ import annotations

import re
import urllib.error
import urllib.request
from datetime import datetime
from urllib.parse import urlsplit

from emerus.calendar.events import CalendarError, Event, parse

TIMEOUT = 8.0
MAX_BYTES = 20_000_000
HOST = "calendar.google.com"

OFFLINE = "I couldn't reach your calendar. Check your internet connection."


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_a, **_k):
        return None


_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirects)


def _get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "Emerus"})
    try:
        with _opener.open(req, timeout=TIMEOUT) as r:
            data = r.read(MAX_BYTES + 1)
    except urllib.error.HTTPError as e:
        e.close()
        if e.code in (401, 403, 404, 410):
            raise CalendarError("Your calendar link doesn't work any more. Copy it from Google again and link it under Features.") from None
        raise CalendarError(f"Your calendar answered with an error ({e.code}).") from None
    except OSError:  # no connection, a timeout, or the network guard
        raise CalendarError(OFFLINE) from None
    if len(data) > MAX_BYTES:
        raise CalendarError("That calendar is too big for me to read.")
    return data


class CalendarLink:
    host = HOST

    def __init__(self, url: str, get=_get):
        url = re.sub(r"^webcal://", "https://", url.strip(), flags=re.I)
        parts = urlsplit(url)
        if parts.scheme != "https" or parts.netloc.lower() != HOST or not parts.path.lower().endswith(".ics"):
            raise CalendarError("That isn't a Google Calendar secret address. It starts with https://calendar.google.com and ends with .ics.")
        self._url = url
        self._get = get

    def events(self, start: datetime, end: datetime) -> list[Event]:
        data = self._get(self._url)
        if b"BEGIN:VCALENDAR" not in data[:2000]:
            raise CalendarError("That link didn't open a calendar. Copy it again.")
        return parse([data.decode("utf-8", "replace")], start, end)

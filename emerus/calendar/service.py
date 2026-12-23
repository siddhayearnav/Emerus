"""The calendar link as the rest of Emerus sees it.

Nothing here touches the network until you link a calendar under Features and
agree to it. Only then is that calendar's one host let through the network
guard, and turning the feature off or unlinking closes it again.

Events are kept in memory only, never on disk.
"""

from __future__ import annotations

import logging
import threading
from datetime import datetime, timedelta
from typing import Callable, Optional

from emerus import netguard
from emerus.calendar import secret
from emerus.calendar.events import CalendarError, Event
from emerus.calendar.remote import CalendarLink
from emerus.storage.db import now_local

log = logging.getLogger("emerus.calendar")

FRESH = timedelta(minutes=5)
AHEAD = timedelta(days=60)


class CalendarService:
    def __init__(self, get: Callable[[str], object], set_: Callable[[str, object], None],
                 clock: Callable[[], datetime] = now_local, connect=CalendarLink, vault=secret):
        self.get, self.set, self.clock = get, set_, clock
        self._connect, self._vault = connect, vault
        self._lock = threading.RLock()
        self._remote = None
        self._events: list[Event] = []
        self._span: Optional[tuple[datetime, datetime]] = None
        self._read_at: Optional[datetime] = None
        self._busy = False
        self.problem = ""

    # ------------------------------------------------------------- linking
    def linked(self) -> bool:
        return bool(self.get("calendar_secret"))

    def on(self) -> bool:
        return bool(self.get("feature_calendar")) and self.linked()

    def check(self, url: str) -> None:
        """Raises CalendarError if this can't be a calendar link. Doesn't use the network."""
        self._connect(url)

    def link(self, url: str) -> None:
        """Try the calendar and, if it answers, save the link. Call only after the user agreed."""
        remote = self._connect(url)
        now = self.clock()
        old = self._remote
        netguard.allow_host(remote.host)
        try:
            remote.events(now, now + timedelta(days=1))
            stored = self._vault.hide(url)
        except Exception as e:
            if old is None or old.host != remote.host:
                netguard.revoke_host(remote.host)
            if isinstance(e, CalendarError):
                raise
            log.warning("Linking the calendar failed: %s", type(e).__name__)
            raise CalendarError("I couldn't save that link on this computer.") from None
        self._close()
        self.set("calendar_secret", stored)
        self.set("online_integrations", {**(self.get("online_integrations") or {}),
                                         "calendar": {"approved": True, "approved_at": now.isoformat(), "host": remote.host}})
        self.set("feature_calendar", True)
        self.sync()

    def unlink(self) -> None:
        self._close()
        self.set("calendar_secret", "")
        self.set("online_integrations", {k: v for k, v in (self.get("online_integrations") or {}).items() if k != "calendar"})
        self.set("feature_calendar", False)
        self.set("network_access", False)
        self.problem = ""

    def _close(self) -> None:
        with self._lock:
            if self._remote is not None:
                netguard.revoke_host(self._remote.host)
            self._remote = None
            self._events, self._span, self._read_at = [], None, None

    def sync(self) -> None:
        """Open or close the connection to match the switch."""
        approved = (self.get("online_integrations") or {}).get("calendar") or {}
        if not self.on() or not approved.get("approved"):
            self._close()
            if self.get("network_access"):
                self.set("network_access", False)
            return
        with self._lock:
            if self._remote is not None:
                return
            try:
                remote = self._connect(self._vault.reveal(str(self.get("calendar_secret"))))
                if remote.host != approved.get("host"):
                    raise CalendarError("host changed")
            except Exception as e:
                log.warning("The saved calendar link can't be used: %s", type(e).__name__)
                self.problem = "The saved link can't be read any more. Link your calendar again."
                return
            netguard.allow_host(remote.host)
            self._remote = remote
            self.problem = ""
        self.set("network_access", True)
        self.refresh_soon()

    def host(self) -> str:
        with self._lock:
            return self._remote.host if self._remote is not None else ""

    # ------------------------------------------------------------- reading
    def _need(self):
        with self._lock:
            if self._remote is None:
                raise CalendarError(self.problem or "Your calendar isn't linked.")
            return self._remote

    def _load(self, end: datetime) -> None:
        remote = self._need()
        now = self.clock()
        first = now.replace(hour=0, minute=0, second=0, microsecond=0)
        last = max(end, first + AHEAD)
        try:
            found = remote.events(first, last)
        except CalendarError as e:
            self.problem = str(e)
            raise
        with self._lock:
            if self._remote is remote:  # still the same link
                self._events, self._span, self._read_at = found, (first, last), now
                self.problem = ""

    def events(self, start: datetime, end: datetime) -> list[Event]:
        """Events from start to end. Asks the calendar if the copy in memory is old."""
        with self._lock:
            fresh = (self._read_at is not None and self.clock() - self._read_at < FRESH
                     and self._span[0] <= start and end <= self._span[1])
        if not fresh:
            self._load(end)
        return self.known(start, end) or []

    def known(self, start: datetime, end: datetime) -> Optional[list[Event]]:
        """What's already in memory. Never uses the network, so it can't hold up the window."""
        with self._lock:
            if self._read_at is None:
                return None
            return [e for e in self._events if e.start < end and (e.end > start or e.start >= start)]

    def refresh_soon(self) -> None:
        """Read the calendar in the background."""
        with self._lock:
            if self._busy or self._remote is None:
                return
            self._busy = True

        def run():
            try:
                self._load(self.clock())
            except CalendarError as e:
                log.info("Calendar refresh failed: %s", e)
            except Exception:
                log.exception("Calendar refresh failed")
            finally:
                self._busy = False

        threading.Thread(target=run, name="emerus-calendar", daemon=True).start()

"""The calendar link, against a pretend calendar. Nothing here uses the network."""

import socket
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

pytest.importorskip("recurring_ical_events")

from emerus import netguard
from emerus.assistant import features
from emerus.assistant.engine import Engine
from emerus.calendar import remote, talk
from emerus.calendar.events import CalendarError, Event, parse
from emerus.calendar.remote import HOST, CalendarLink
from emerus.calendar.service import CalendarService
from emerus.storage.db import Database
from emerus.storage.settings import Settings

NOW = datetime(2026, 12, 16, 8, 0).astimezone()  # Wednesday


def at(day, hour, minute=0):
    return (NOW + timedelta(days=day)).replace(hour=hour, minute=minute)


def ics(*events):
    return "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:x\r\n" + "".join(
        "BEGIN:VEVENT\r\n" + "\r\n".join(e) + "\r\nEND:VEVENT\r\n" for e in events) + "END:VCALENDAR\r\n"


def utc(t):
    return t.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


URL = "https://calendar.google.com/calendar/ical/me%40gmail.com/private-1/basic.ics"


class Server:
    """Answers like Google's secret address."""

    def __init__(self):
        self.events, self.calls, self.fail = [], [], None

    def __call__(self, url):
        self.calls.append(url)
        if self.fail:
            raise CalendarError(self.fail)
        return ics(*self.events).encode()


VAULT = SimpleNamespace(hide=lambda s: "hidden:" + s[::-1], reveal=lambda s: s[7:][::-1])


@pytest.fixture
def env(tmp_path):
    db = Database(tmp_path / "c.db")
    s = Settings(db)
    s.set("feature_daily_brief", True)
    server = Server()

    cal = CalendarService(s.get, s.set, lambda: NOW, lambda url: CalendarLink(url, server), VAULT)
    cal.refresh_soon = lambda: None
    eng = Engine(db, clock=lambda: NOW, setting=s.get, set_setting=s.set, calendar=cal)
    yield SimpleNamespace(db=db, s=s, server=server, cal=cal, eng=eng)
    cal._close()
    db.close()


@pytest.fixture
def linked(env):
    env.server.events = [["UID:a", "SUMMARY:Physics lab", f"DTSTART:{utc(at(0, 15))}", f"DTEND:{utc(at(0, 17))}"],
                         ["UID:b", "SUMMARY:Dentist", f"DTSTART:{utc(at(1, 10))}", f"DTEND:{utc(at(1, 11))}"]]
    env.cal.link(URL)
    return env


# ------------------------------------------------------------------ reading
def test_repeats_changed_days_all_day_and_cancelled():
    s = at(0, 9)
    weekly = ics(["UID:r", "SUMMARY:Class", f"DTSTART:{utc(s)}", f"DTEND:{utc(s + timedelta(hours=1))}", "RRULE:FREQ=DAILY;COUNT=5",
                  f"EXDATE:{utc(s + timedelta(days=1))}"],
                 ["UID:r", "SUMMARY:Class moved", f"RECURRENCE-ID:{utc(s + timedelta(days=2))}",
                  f"DTSTART:{utc(s + timedelta(days=2, hours=3))}", f"DTEND:{utc(s + timedelta(days=2, hours=4))}"])
    other = ics(["UID:h", "SUMMARY:Holiday", "DTSTART;VALUE=DATE:20261218", "DTEND;VALUE=DATE:20261219"],
                ["UID:x", "SUMMARY:Gone", "STATUS:CANCELLED", f"DTSTART:{utc(at(0, 12))}", f"DTEND:{utc(at(0, 13))}"])
    got = [(e.title, (e.start - at(0, 0)).days, e.start.hour, e.all_day) for e in parse([weekly, other, "junk"], at(0, 0), at(7, 0))]
    assert got == [("Class", 0, 9, False), ("Holiday", 2, 0, True), ("Class moved", 2, 12, False), ("Class", 3, 9, False),
                   ("Class", 4, 9, False)]


def test_says_whats_on(linked):
    say = lambda t: linked.eng.handle(t).text
    assert say("what's on my calendar") == "You have 1 event today: Physics lab at 3 PM."
    assert say("what's on my calendar tomorrow") == "You have 1 event tomorrow: Dentist at 10 AM."
    assert say("do I have any meetings on Friday") == "Nothing on your calendar on Friday."
    assert say("what's my next meeting") == "Next is Physics lab today at 3 PM."
    assert say("what's on my calendar this week").startswith("You have 2 events in the next 7 days: Physics lab today at 3 PM; Dentist tomorrow")
    assert "Physics lab at 3 PM" in say("brief me")


def test_memory_copy_saves_requests_and_the_window_never_waits(linked):
    linked.eng.handle("what's on my calendar")
    n = len(linked.server.calls)
    linked.eng.handle("what's on my calendar tomorrow")
    assert len(linked.server.calls) == n
    linked.cal._read_at = None
    assert linked.cal.known(NOW, at(1, 0)) is None and len(linked.server.calls) == n


def test_offline(linked):
    linked.server.fail = remote.OFFLINE
    assert linked.eng.handle("what's on my calendar").text == remote.OFFLINE
    assert "No reminders today" in linked.eng.handle("brief me").text


def test_adding_is_explained(linked):
    r = linked.eng.handle("add lunch to my calendar tomorrow at 1 pm")
    assert "only read" in r.text and not linked.db.pending_reminders()


def test_reminders_stay_reminders(linked):
    for said in ("remind me to schedule a meeting tomorrow at 5 pm", "schedule a reminder to call mom at 5 pm", "schedule an alarm for 9 am"):
        linked.eng.handle(said)
    assert len(linked.db.pending_reminders()) == 3


# ------------------------------------------------------- off, privacy, network
def test_not_linked_stays_offline(env):
    assert "isn't linked" in env.eng.handle("add lunch to my calendar tomorrow at 1 pm").text
    assert env.eng.handle("what's on my calendar").text.startswith("Good morning")  # the brief, as before
    env.s.set("feature_calendar", True)  # the switch alone isn't enough
    env.cal.sync()
    assert not env.server.calls and not env.cal.host()


def test_only_the_calendar_host_is_let_through_and_off_closes_it(linked):
    host = HOST
    assert netguard._host_allowed(host) and linked.s.get("network_access")
    assert URL not in linked.s.get("calendar_secret")
    linked.s.set("feature_calendar", False)
    linked.cal.sync()
    assert not netguard._host_allowed(host) and not linked.s.get("network_access")
    linked.s.set("feature_calendar", True)
    linked.cal.sync()
    assert netguard._host_allowed(host)
    linked.cal.unlink()
    assert not netguard._host_allowed(host) and not linked.s.get("calendar_secret")


def test_a_failed_link_saves_nothing(env):
    env.server.fail = "no"
    with pytest.raises(CalendarError):
        env.cal.link(URL)
    assert not env.s.get("calendar_secret") and not netguard._host_allowed(HOST)


def test_guard_knows_the_address_of_an_allowed_host(monkeypatch):
    monkeypatch.setattr(netguard, "_orig_getaddrinfo", lambda *_a, **_k: [(2, 1, 6, "", ("203.0.113.7", 443))])
    netguard.allow_host("cal.example")
    try:
        netguard._guarded_getaddrinfo("cal.example", 443)
        netguard._check(("203.0.113.7", 443))
        with pytest.raises(netguard.NetworkBlocked):
            netguard._check(("203.0.113.8", 443))
    finally:
        netguard.revoke_host("cal.example")
    with pytest.raises(netguard.NetworkBlocked):
        netguard._check(("203.0.113.7", 443))


def test_links(env):
    good = URL.replace("https", "webcal")
    link = CalendarLink(good, lambda _u: ics(["UID:a", "SUMMARY:Lab", f"DTSTART:{utc(at(0, 15))}"]).encode())
    assert link.host == "calendar.google.com" and [e.title for e in link.events(NOW, at(1, 0))] == ["Lab"]
    for bad in ("http://calendar.google.com/a.ics", "https://evil.example/a.ics", "https://calendar.google.com@evil.example/a.ics",
                "https://calendar.google.com:444/a.ics", "https://calendar.google.com/calendar/u/0", "https://outlook.live.com/a.ics"):
        with pytest.raises(CalendarError):
            CalendarLink(bad)


def test_redirects_are_refused_and_errors_are_plain():
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(302 if self.path == "/r" else 401)
            self.send_header("Location", "http://127.0.0.1:1/stolen")
            self.end_headers()

        def log_message(self, *_a):
            pass

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        base = f"http://127.0.0.1:{srv.server_port}"
        with pytest.raises(CalendarError, match=r"\(302\)"):
            remote._get(base + "/r")
        with pytest.raises(CalendarError, match="doesn't work any more"):
            remote._get(base + "/no")
    finally:
        srv.shutdown()
        srv.server_close()
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    with pytest.raises(CalendarError, match="couldn't reach"):
        remote._get(f"http://127.0.0.1:{port}/")


def test_brief_without_a_calendar_is_unchanged(env):
    assert "calendar" not in features.brief_text(env.db, NOW, False)
    assert "Nothing on your calendar today." in features.brief_text(env.db, NOW, False, [])


def test_words():
    ev = Event("u", "Lab", at(0, 7), at(0, 9))
    assert talk.say(ev, NOW) == "Lab, on now until 9 AM"

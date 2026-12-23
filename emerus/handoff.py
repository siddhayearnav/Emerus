"""Phone handoff (optional feature): reminders also ping your phone, over your Wi-Fi only.

When you switch it on, Emerus runs a tiny web server on your PC. You open the
link Emerus shows (or scan its QR code) on your phone, on the same Wi-Fi, and
leave that page open. Reminders, deadline alerts and Pomodoro changes then show
up there, with a vibration and a sound.

What it does and doesn't do:
- No cloud, no account, no app to install. The phone talks straight to your PC.
- The link holds a random secret key. Requests without it are refused, and so
  are requests from outside your local network (only private addresses such
  as 192.168.x.x are answered). "New link" makes a new key and the old link
  stops working.
- The page receives only the alert text (for example "Reminder: call Maya")
  and the time. Alerts are kept in memory (the last 50) and are gone when you
  turn this off or quit. Nothing is written to disk.
- It's plain HTTP on your local network, not encrypted. Someone else on the
  same Wi-Fi who captures traffic could read the alert text. Use it on a home
  network you trust, not public Wi-Fi.
- Phones pause web pages in the background, so alerts arrive while the page
  is open (screen on, or the browser recently used). Treat it as a second
  screen, not a guaranteed push notification.
- Emerus's network guard stays on: the server only answers; Emerus still
  doesn't open connections to the internet.
"""

from __future__ import annotations

import base64
import hmac
import ipaddress
import json
import logging
import secrets
import socket
import threading
from collections import deque
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import parse_qs, urlparse

log = logging.getLogger("emerus.handoff")

# Hidden for now: the Features card isn't shown and the server never starts, even if
# the setting is on. Set to True to bring the feature back.
AVAILABLE = False

MAX_EVENTS = 50


def new_token() -> str:
    return secrets.token_urlsafe(18)


def is_local_client(addr: str) -> bool:
    try:
        ip = ipaddress.ip_address(addr.split("%")[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip.is_private or ip.is_loopback or ip.is_link_local


def lan_addresses() -> list[str]:
    """This PC's private IPv4 addresses (no network traffic: asks the OS for its own names)."""
    out = []
    try:
        _name, _alias, addrs = socket.gethostbyname_ex(socket.gethostname())
    except OSError:
        addrs = []
    for a in addrs:
        try:
            ip = ipaddress.ip_address(a)
        except ValueError:
            continue
        if ip.is_private and not ip.is_loopback and not ip.is_link_local and a not in out:
            out.append(a)
    # Prefer typical home-router ranges first.
    return sorted(out, key=lambda a: (not a.startswith("192.168."), not a.startswith("10."), a))


def _picture(name: str) -> str:
    """A mascot drawing as a data: address, so the page needs no other request."""
    f = Path(__file__).parent / "ui" / "mascot" / f"{name}.png"
    try:
        return "data:image/png;base64," + base64.b64encode(f.read_bytes()).decode()
    except OSError:
        return "data:,"


PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="referrer" content="no-referrer">
<title>Emerus</title>
<link rel="icon" href="READY_PICTURE">
<style>
 :root { color-scheme: dark; }
 body { margin:0; background:#000; color:#fff; font:16px/1.4 system-ui, -apple-system, "Segoe UI", sans-serif; }
 header { display:flex; align-items:center; gap:12px; padding:18px 18px 8px; }
 .mascot { width:64px; height:64px; image-rendering:pixelated; background:url(READY_PICTURE) center/contain no-repeat; }
 .mascot.off { background-image:url(ERROR_PICTURE); }
 h1 { font-size:18px; letter-spacing:4px; margin:0; font-weight:800; }
 #status { color:#8c8c8c; font-size:13px; padding:0 18px 12px; }
 button { margin:0 18px 14px; padding:12px 16px; font:700 15px system-ui, sans-serif; color:#000; background:#fff;
          border:2px solid #fff; border-radius:12px; box-shadow:4px 4px 0 #8c8c8c; }
 ul { list-style:none; margin:0; padding:0 18px 30px; }
 li { border:2px solid #fff; border-radius:14px; padding:12px 14px; margin-bottom:12px; box-shadow:4px 4px 0 #3a3a3a; }
 li.new { border-color:#00e676; box-shadow:4px 4px 0 #00e676; }
 .t { color:#8c8c8c; font-size:12px; margin-bottom:4px; }
 .empty { color:#8c8c8c; padding:0 18px; }
</style></head><body>
<header><div class="mascot" id="mascot"></div><h1>EMERUS</h1></header>
<div id="status">Connecting…</div>
<button id="enable">Turn on sound and vibration</button>
<div class="empty" id="empty">No alerts yet. Keep this page open and reminders from your PC will show up here.</div>
<ul id="list"></ul>
<script>
const key = new URLSearchParams(location.search).get("t") || "";
let since = 0, sound = false, ctx = null;
const list = document.getElementById("list"), statusEl = document.getElementById("status");
document.getElementById("enable").onclick = async (e) => {
  sound = true;
  try { ctx = new (window.AudioContext || window.webkitAudioContext)(); } catch (err) {}
  if ("Notification" in window && window.isSecureContext) { try { await Notification.requestPermission(); } catch (err) {} }
  e.target.textContent = "Sound and vibration on";
  beep();
};
function beep() {
  if (navigator.vibrate) navigator.vibrate([180, 90, 180]);
  if (!ctx) return;
  const o = ctx.createOscillator(), g = ctx.createGain();
  o.frequency.value = 880; o.connect(g); g.connect(ctx.destination);
  g.gain.setValueAtTime(0.25, ctx.currentTime); g.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.5);
  o.start(); o.stop(ctx.currentTime + 0.5);
}
function add(ev, fresh) {
  document.getElementById("empty").style.display = "none";
  const li = document.createElement("li");
  if (fresh) li.className = "new";
  const t = document.createElement("div"); t.className = "t"; t.textContent = ev.title + " · " + ev.time;
  const b = document.createElement("div"); b.textContent = ev.text;
  li.append(t, b); list.prepend(li);
  while (list.children.length > 50) list.lastChild.remove();
  if (fresh && sound) {
    beep();
    if ("Notification" in window && Notification.permission === "granted") new Notification(ev.title, { body: ev.text });
  }
}
let first = true;
async function poll() {
  try {
    const r = await fetch("events?t=" + encodeURIComponent(key) + "&since=" + since, { cache: "no-store" });
    if (r.status === 403) { statusEl.textContent = "This link no longer works. Open the new link from Emerus."; document.getElementById("mascot").className = "mascot off"; return; }
    const data = await r.json();
    for (const ev of data.events) { add(ev, !first); since = Math.max(since, ev.id); }
    first = false;
    statusEl.textContent = "Connected to " + data.pc + " · " + new Date().toLocaleTimeString([], {hour: "numeric", minute: "2-digit"});
    document.getElementById("mascot").className = "mascot";
  } catch (err) {
    statusEl.textContent = "Can't reach your PC. Is Emerus running, and are you on the same Wi-Fi?";
    document.getElementById("mascot").className = "mascot off";
  }
  setTimeout(poll, 4000);
}
poll();
</script></body></html>
""".replace("READY_PICTURE", _picture("ready")).replace("ERROR_PICTURE", _picture("error"))


class HandoffServer:
    def __init__(self, get_token: Callable[[], str], port: int = 8765, pc_name: str = ""):
        self.get_token = get_token
        self.port = port
        self.pc_name = pc_name or socket.gethostname()
        self._events: deque = deque(maxlen=MAX_EVENTS)
        self._next_id = 1
        self._lock = threading.Lock()
        self._httpd: Optional[ThreadingHTTPServer] = None
        self._thread: Optional[threading.Thread] = None
        self.error = ""
        self.last_seen: Optional[datetime] = None  # when a phone last checked in

    @property
    def running(self) -> bool:
        return self._httpd is not None

    def urls(self) -> list[str]:
        t = self.get_token()
        return [f"http://{a}:{self.port}/?t={t}" for a in lan_addresses()]

    def push(self, title: str, text: str) -> None:
        if not self.running:
            return
        with self._lock:
            self._events.append({"id": self._next_id, "title": title[:60], "text": text[:300],
                                 "time": datetime.now().strftime("%I:%M %p").lstrip("0")})
            self._next_id += 1

    def events_since(self, since: int) -> list[dict]:
        with self._lock:
            return [e for e in self._events if e["id"] > since]

    def start(self) -> tuple[bool, str]:
        if self.running:
            return True, "Running."
        server = self

        class Handler(BaseHTTPRequestHandler):
            server_version = "Emerus"
            sys_version = ""

            def log_message(self, fmt, *args):  # never log URLs (they hold the key)
                return

            def _send(self, code: int, body: bytes, ctype: str) -> None:
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Frame-Options", "DENY")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("Content-Security-Policy",
                                 "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
                                 "img-src data:; connect-src 'self'")
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):  # noqa: N802
                if not is_local_client(self.client_address[0]):
                    return self._send(403, b"Local network only.", "text/plain")
                u = urlparse(self.path)
                key = (parse_qs(u.query).get("t") or [""])[0]
                token = server.get_token()
                if not token or not hmac.compare_digest(key.encode(), token.encode()):
                    return self._send(403, b"Open the link shown in Emerus (Features > Phone handoff).",
                                      "text/plain; charset=utf-8")
                if u.path == "/":
                    return self._send(200, PAGE.encode(), "text/html; charset=utf-8")
                if u.path == "/events":
                    try:
                        since = int((parse_qs(u.query).get("since") or ["0"])[0])
                    except ValueError:
                        since = 0
                    server.last_seen = datetime.now().astimezone()
                    body = json.dumps({"events": server.events_since(since), "pc": server.pc_name}).encode()
                    return self._send(200, body, "application/json")
                return self._send(404, b"Not found.", "text/plain")

            def do_POST(self):  # noqa: N802
                self._send(405, b"", "text/plain")

        try:
            httpd = ThreadingHTTPServer(("0.0.0.0", self.port), Handler)
        except OSError as e:
            self.error = f"Couldn't start on port {self.port}: {e}"
            return False, self.error
        httpd.daemon_threads = True
        self._httpd = httpd
        self._thread = threading.Thread(target=httpd.serve_forever, name="emerus-handoff", daemon=True)
        self._thread.start()
        self.error = ""
        log.info("Phone handoff listening on port %d (local network only)", self.port)
        return True, "Running."

    def stop(self) -> None:
        if self._httpd is None:
            return
        self._httpd.shutdown()
        self._httpd.server_close()
        self._httpd = None
        with self._lock:
            self._events.clear()  # alerts live in memory only
        self.last_seen = None

"""Lock-in site blocker: keeps chosen websites from loading while you focus.

How it works (Windows, no administrator rights):
- Emerus starts a tiny web server on 127.0.0.1 (this PC only) that serves a
  proxy auto-config (PAC) file.
- Your per-user Windows proxy setting is pointed at that PAC file. Browsers
  that follow the Windows setting (Edge, Chrome, Firefox by default) then send
  requests for blocked sites to Emerus, which refuses them. Every other site
  goes DIRECT, exactly as before: Emerus never sees, forwards or logs that traffic.
- When lock-in ends, or Emerus quits, your previous setting is put back. If
  Emerus crashes, the PAC address stops answering and Windows goes direct again;
  the old setting is restored the next time Emerus starts.

It's a focus aid, not a security control: you can turn it off in Windows
settings, use a browser that ignores the system proxy, or use a VPN.
"""

from __future__ import annotations

import json
import logging
import re
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Callable, Optional

log = logging.getLogger("emerus.siteblock")

HOST_RE = re.compile(r"^(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")
REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Internet Settings"

BLOCK_PAGE = """<!doctype html><html><head><meta charset="utf-8"><title>Locked in</title>
<style>body{background:#000;color:#fff;font-family:Segoe UI,Arial,sans-serif;display:flex;height:100vh;
margin:0;align-items:center;justify-content:center}.c{border:3px solid #fff;border-radius:26px;padding:40px 56px;
box-shadow:8px 8px 0 #fff;text-align:center}h1{margin:0 0 8px;font-size:34px}p{color:#9a9a9a}</style></head>
<body><div class="c"><h1>&#128274; Locked in</h1><p>{host} is blocked until lock-in ends.</p></div></body></html>"""


def normalize_site(text: str) -> Optional[str]:
    """'https://www.Instagram.com/reels' -> 'instagram.com'. None if it isn't a site name."""
    t = (text or "").strip().lower()
    t = re.sub(r"^[a-z]+://", "", t)
    t = t.split("/")[0].split("?")[0].split("#")[0].split(":")[0]
    t = re.sub(r"^www\d?\.", "", t).strip(".")
    return t if HOST_RE.match(t) else None


def is_blocked(host: str, blocked: list[str]) -> bool:
    h = (host or "").lower().strip(".")
    h = re.sub(r"^www\d?\.", "", h)
    return any(h == b or h.endswith("." + b) for b in blocked)


def pac_script(blocked: list[str], port: int) -> str:
    sites = json.dumps(sorted(set(blocked)))
    return (
        "function FindProxyForURL(url, host) {\n"
        "  host = host.toLowerCase();\n"
        f"  var blocked = {sites};\n"
        "  for (var i = 0; i < blocked.length; i++) {\n"
        "    var b = blocked[i];\n"
        "    if (host == b || dnsDomainIs(host, '.' + b)) return 'PROXY 127.0.0.1:" + str(port) + "';\n"
        "  }\n"
        "  return 'DIRECT';\n"
        "}\n"
    )


class _Handler(BaseHTTPRequestHandler):
    server_version = "EmerusLockIn"
    blocked: list[str] = []

    def log_message(self, *_a):  # never log which sites were requested
        pass

    def _host(self) -> str:
        p = self.path
        if p.startswith("http://"):
            return p[7:].split("/")[0].split(":")[0]
        return p.split(":")[0]

    def do_GET(self):  # noqa: N802
        if self.path.startswith("/emerus.pac"):
            body = pac_script(self.server.blocked, self.server.server_address[1]).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ns-proxy-autoconfig")
            self.send_header("Cache-Control", "no-store")
        else:  # a blocked plain-http page came through the proxy
            body = BLOCK_PAGE.replace("{host}", re.sub(r"[^a-z0-9.-]", "", self._host().lower())).encode()
            self.send_response(403)
            self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_POST = do_HEAD = do_PUT = do_GET

    def do_CONNECT(self):  # noqa: N802  (https to a blocked site: refuse the tunnel)
        self.send_response(403)
        self.send_header("Content-Length", "0")
        self.end_headers()


class PacServer:
    """The loopback-only PAC server. Only ever binds 127.0.0.1."""

    def __init__(self, blocked: list[str]):
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.httpd.blocked = list(blocked)
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        self._t = threading.Thread(target=self.httpd.serve_forever, name="emerus-lockin-pac", daemon=True)
        self._t.start()

    @property
    def pac_url(self) -> str:
        return f"http://127.0.0.1:{self.port}/emerus.pac"

    def update(self, blocked: list[str]) -> None:
        self.httpd.blocked = list(blocked)

    def close(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()


# ------------------------------------------------------------ Windows setting
def _refresh_wininet() -> None:
    import ctypes

    wininet = ctypes.windll.wininet
    wininet.InternetSetOptionW(None, 39, None, 0)  # INTERNET_OPTION_SETTINGS_CHANGED
    wininet.InternetSetOptionW(None, 37, None, 0)  # INTERNET_OPTION_REFRESH


def read_proxy() -> dict:
    import winreg

    out = {"AutoConfigURL": None, "ProxyEnable": 0}
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, REG_PATH) as k:
        for name in out:
            try:
                out[name] = winreg.QueryValueEx(k, name)[0]
            except FileNotFoundError:
                pass
    return out


def write_pac(url: Optional[str]) -> None:
    import winreg

    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, REG_PATH, 0, winreg.KEY_SET_VALUE) as k:
        if url:
            winreg.SetValueEx(k, "AutoConfigURL", 0, winreg.REG_SZ, url)
        else:
            try:
                winreg.DeleteValue(k, "AutoConfigURL")
            except FileNotFoundError:
                pass
    _refresh_wininet()


class SiteBlocker:
    """Turns blocking on and off. `save`/`load` keep the previous Windows setting
    in Emerus's settings so it can be restored after a crash."""

    def __init__(self, save: Callable[[dict], None], load: Callable[[], dict]):
        self._save, self._load = save, load
        self.server: Optional[PacServer] = None

    @staticmethod
    def supported() -> tuple[bool, str]:
        if sys.platform != "win32":
            return False, "Site blocking works on Windows only."
        return True, ""

    def recover(self) -> None:
        """If a previous run didn't clean up, put the old proxy setting back."""
        saved = self._load() or {}
        if not saved or sys.platform != "win32":
            return
        try:
            cur = read_proxy().get("AutoConfigURL") or ""
            if cur.startswith("http://127.0.0.1:") and cur.endswith("/emerus.pac"):
                write_pac(saved.get("AutoConfigURL"))
        except OSError as e:
            log.warning("Couldn't restore proxy setting: %s", e)
        self._save({})

    def start(self, blocked: list[str]) -> tuple[bool, str]:
        ok, why = self.supported()
        if not ok:
            return False, why
        if not blocked:
            return True, ""
        try:
            prev = read_proxy()
        except OSError as e:
            return False, f"Couldn't read the Windows proxy setting: {e}"
        if prev.get("ProxyEnable"):
            return False, ("You have a manual proxy set in Windows, so I didn't block sites "
                           "(it would break your proxy).")
        if self.server is None:
            self.server = PacServer(blocked)
            self._save({"AutoConfigURL": prev.get("AutoConfigURL")})
        else:
            self.server.update(blocked)
        try:
            write_pac(self.server.pac_url)
        except OSError as e:
            self.stop()
            return False, f"Couldn't change the Windows proxy setting: {e}"
        return True, f"Blocking {len(blocked)} site{'s' if len(blocked) != 1 else ''}."

    def stop(self) -> None:
        saved = self._load() or {}
        if sys.platform == "win32" and self.server is not None:
            try:
                write_pac(saved.get("AutoConfigURL"))
            except OSError as e:
                log.warning("Couldn't restore proxy setting: %s", e)
        if self.server is not None:
            self.server.close()
            self.server = None
        self._save({})

    @property
    def active(self) -> bool:
        return self.server is not None

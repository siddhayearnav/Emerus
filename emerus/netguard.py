"""In-process network guard.

Emerus is local-only. This module patches Python's socket layer so that any
attempt *from inside the Emerus process* to connect to a non-loopback address
is refused and logged, unless that host was explicitly allowed through an
opt-in integration the user approved.

Limits (documented honestly in PRIVACY.md):
- It only covers code running in this Python process. It cannot police other
  programs, such as the Ollama server, Windows, or your music player.
- Native libraries that open sockets without going through Python's `socket`
  module are not covered. None of the libraries Emerus uses at runtime need
  the network once models are installed.
"""

from __future__ import annotations

import ipaddress
import logging
import socket
import threading

log = logging.getLogger("emerus.netguard")

_lock = threading.Lock()
_installed = False
_allowed_hosts: set[str] = set()
_addresses: dict[str, set[str]] = {}  # allowed host -> the addresses it was looked up as
_blocked_attempts: list[str] = []

_orig_connect = socket.socket.connect
_orig_connect_ex = socket.socket.connect_ex
_orig_getaddrinfo = socket.getaddrinfo
_orig_sendto = socket.socket.sendto
_orig_by_name = {f: getattr(socket, f) for f in ("gethostbyname", "gethostbyname_ex")}

LOOPBACK_NAMES = {"localhost", "localhost.localdomain"}


class NetworkBlocked(ConnectionRefusedError):
    """Raised when Emerus code tries to reach the network without opt-in."""


def is_loopback_host(host: str) -> bool:
    if host is None:
        return False
    h = str(host).strip("[]").lower()
    if h in LOOPBACK_NAMES:
        return True
    try:
        return ipaddress.ip_address(h).is_loopback
    except ValueError:
        return False


def _host_allowed(host) -> bool:
    if host is None:
        return True  # AF_UNIX or similar
    h = str(host).strip("[]").lower()
    if is_loopback_host(h) or h in _allowed_hosts:
        return True
    # A connection is made to an address, not a name, so remember which addresses belong to allowed hosts.
    with _lock:
        return any(h in found for found in _addresses.values())


def _check(address) -> None:
    host = address[0] if isinstance(address, tuple) and address else None
    if isinstance(address, (str, bytes)):
        return  # unix socket path / named pipe style
    if not _host_allowed(host):
        msg = f"Blocked outbound connection to {host!r} (network access is off)"
        with _lock:
            _blocked_attempts.append(str(host))
        log.warning(msg)
        raise NetworkBlocked(msg)


def _guarded_connect(self, address):
    _check(address)
    return _orig_connect(self, address)


def _guarded_connect_ex(self, address):
    _check(address)
    return _orig_connect_ex(self, address)


def _guarded_sendto(self, data, *where):  # where: (address) or (flags, address)
    _check(where[-1] if where else None)
    return _orig_sendto(self, data, *where)


def _guarded_by_name(lookup):
    def look(host):
        if not _host_allowed(host or "localhost") and host != socket.gethostname():
            _check((host, 0))
        return lookup(host)
    return look


def _guarded_getaddrinfo(host, *args, **kwargs):
    # Block DNS lookups for non-allowed names too, so names don't leak via DNS.
    if host is not None and not _host_allowed(host):
        try:
            ipaddress.ip_address(str(host).strip("[]"))
        except ValueError:
            with _lock:
                _blocked_attempts.append(str(host))
            log.warning("Blocked DNS lookup for %r (network access is off)", host)
            raise NetworkBlocked(f"DNS lookup for {host!r} blocked (network access is off)")
    found = _orig_getaddrinfo(host, *args, **kwargs)
    name = str(host).lower()
    with _lock:
        if name in _allowed_hosts:
            _addresses.setdefault(name, set()).update(str(f[4][0]).lower() for f in found)
    return found


def install() -> None:
    global _installed
    with _lock:
        if _installed:
            return
        socket.socket.connect = _guarded_connect  # type: ignore[method-assign]
        socket.socket.connect_ex = _guarded_connect_ex  # type: ignore[method-assign]
        socket.socket.sendto = _guarded_sendto  # type: ignore[method-assign]
        for name, lookup in _orig_by_name.items():
            setattr(socket, name, _guarded_by_name(lookup))
        socket.getaddrinfo = _guarded_getaddrinfo  # type: ignore[assignment]
        _installed = True
    log.info("Network guard active: only loopback connections are allowed.")


def allow_host(host: str) -> None:
    """Allow one host. Only call this after the user approved an integration."""
    with _lock:
        _allowed_hosts.add(host.lower())


def revoke_host(host: str) -> None:
    with _lock:
        _allowed_hosts.discard(host.lower())
        _addresses.pop(host.lower(), None)


def blocked_attempts() -> list[str]:
    with _lock:
        return list(_blocked_attempts)

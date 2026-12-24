"""The only code in Emerus that sends email, and only after you said yes to that one email.

It signs in to smtp.gmail.com with an app password you make in your Google account and type into
Emerus yourself. The password is encrypted by Windows for your account. The network guard lets that
host through only while an email is being sent or the link is being tested, then closes it again.
"""

from __future__ import annotations

import logging
import mimetypes
import re
import smtplib
import ssl
import threading
from datetime import datetime
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid
from typing import Callable, Sequence

from emerus import netguard
from emerus.calendar import secret
from emerus.compose import address as addr
from emerus.storage.db import now_local

log = logging.getLogger("emerus.mail")

HOST, PORT, TIMEOUT = "smtp.gmail.com", 465, 12.0


class MailError(Exception):
    """`maybe_sent`: the connection broke at a point where Gmail may already have taken the email."""

    def __init__(self, message: str, maybe_sent: bool = False):
        super().__init__(message)
        self.maybe_sent = maybe_sent


NOT_LINKED = "Your Gmail isn't linked yet. Link it in the Emerus window, under Features, Email and messages."
OFFLINE = "I couldn't reach Gmail. Check your internet connection."
REFUSED = "Gmail didn't accept the app password. Make a new one and link it again under Features."


def _connect():
    return smtplib.SMTP_SSL(HOST, PORT, timeout=TIMEOUT, context=ssl.create_default_context())


class Mailer:
    def __init__(self, get: Callable[[str], object], set_: Callable[[str, object], None], connect=_connect, vault=secret,
                 clock: Callable[[], datetime] = now_local):
        self.get, self.set, self._connect, self._vault, self._clock = get, set_, connect, vault, clock
        self._lock = threading.Lock()  # one connection at a time

    def linked(self) -> bool:
        return bool(self.get("mail_address") and self.get("mail_secret"))

    @staticmethod
    def check(address: str, password: str) -> tuple[str, str]:
        """The address and app password, tidied. Raises MailError if they can't be right. Doesn't use the network."""
        a, p = address.strip().lower(), re.sub(r"\s+", "", password)
        if not addr.valid(a):
            raise MailError("That isn't a full email address.")
        if not re.fullmatch(r"[A-Za-z]{16}", p):
            raise MailError("That isn't an app password. It has 16 letters. Don't use your normal Google password here.")
        return a, p

    def link(self, address: str, password: str) -> None:
        """Sign in once to see that it works, then save. Call only after the user agreed."""
        a, p = self.check(address, password)
        with self._lock, _online():
            self._quit(self._sign_in(a, p))
        try:
            stored = self._vault.hide(p)
        except Exception as e:
            log.warning("Saving the app password failed: %s", type(e).__name__)
            raise MailError("I couldn't save that on this computer.") from None
        self.set("mail_secret", stored)
        self.set("mail_address", a)
        self.set("online_integrations", {**(self.get("online_integrations") or {}),
                                         "mail": {"approved": True, "approved_at": self._clock().isoformat(), "host": HOST}})

    def unlink(self) -> None:
        self.set("mail_secret", "")
        self.set("mail_address", "")
        self.set("online_integrations", {k: v for k, v in (self.get("online_integrations") or {}).items() if k != "mail"})

    def _sign_in(self, a: str, p: str):
        try:
            smtp = self._connect()
        except (OSError, smtplib.SMTPException) as e:
            log.info("No connection to Gmail: %s", type(e).__name__)
            raise MailError(OFFLINE) from None
        try:
            smtp.login(a, p)
        except smtplib.SMTPAuthenticationError:
            self._quit(smtp)
            raise MailError(REFUSED) from None
        except (OSError, smtplib.SMTPException):
            self._quit(smtp)
            raise MailError(OFFLINE) from None
        return smtp

    @staticmethod
    def _quit(smtp) -> None:
        try:
            smtp.quit()
        except (OSError, smtplib.SMTPException):
            pass

    def send(self, to: list[str], cc: list[str], bcc: list[str], subject: str, body: str,
             files: Sequence[tuple[str, bytes]] = ()) -> None:
        """Send one email, once. It never tries again by itself. `files`: (name, what's in it)"""
        approved = (self.get("online_integrations") or {}).get("mail") or {}
        if not self.linked() or not approved.get("approved") or approved.get("host") != HOST:
            raise MailError(NOT_LINKED)
        everyone = [*to, *cc, *bcc]
        if not to or not all(addr.valid(a) for a in everyone):
            raise MailError("One of the addresses isn't right.")
        me = str(self.get("mail_address"))
        try:
            password = self._vault.reveal(str(self.get("mail_secret")))
        except Exception:
            raise MailError("The saved app password can't be read any more. Link your Gmail again.") from None
        msg = EmailMessage()
        msg["From"] = formataddr((str((self.get("my_details") or {}).get("name") or ""), me))
        msg["To"] = ", ".join(to)
        if cc:
            msg["Cc"] = ", ".join(cc)
        msg["Subject"] = re.sub(r"\s+", " ", subject).strip()
        msg["Date"] = formatdate(localtime=True)
        msg["Message-ID"] = make_msgid(domain=me.partition("@")[2])
        msg.set_content(body.rstrip() + "\n")
        for name, data in files:
            kind = (mimetypes.guess_type(name)[0] or "application/octet-stream").split("/")
            msg.add_attachment(data, maintype=kind[0], subtype=kind[1], filename=name)
        with self._lock, _online():
            smtp = self._sign_in(me, password)
            if files and getattr(smtp, "sock", None) is not None:  # the limit counts for the whole upload, so slow internet needs more
                smtp.sock.settimeout(TIMEOUT * 2 + sum(len(d) for _, d in files) / 60_000)
            try:
                refused = smtp.send_message(msg, me, everyone)
            except smtplib.SMTPRecipientsRefused:
                raise MailError("Gmail didn't accept the address, so nothing was sent.") from None
            except (smtplib.SMTPSenderRefused, smtplib.SMTPDataError, smtplib.SMTPHeloError, smtplib.SMTPNotSupportedError) as e:
                raise MailError(f"Gmail didn't take the email ({getattr(e, 'smtp_code', 'no reason given')}). Nothing was sent.") from None
            except (OSError, smtplib.SMTPException):  # cut off halfway: nobody can tell from here
                raise MailError("The connection broke while sending. Check your Sent folder before you try again.", maybe_sent=True) from None
            finally:
                threading.Thread(target=self._quit, args=(smtp,), daemon=True).start()  # Gmail has it, so you don't wait for the goodbye
        if refused:
            raise MailError(f"It went out, but not to {', '.join(refused)}: Gmail didn't accept that address.", maybe_sent=True)


class _online:
    """Gmail's host is reachable only inside this."""

    def __enter__(self):
        netguard.allow_host(HOST)

    def __exit__(self, *_):
        netguard.revoke_host(HOST)

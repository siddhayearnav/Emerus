"""How the engine starts emails, messages and websites. The writing itself is in session.py."""

from __future__ import annotations

import logging
import re
from datetime import datetime
from typing import TYPE_CHECKING, Callable, Optional

from emerus.assistant import apps as applist
from emerus.assistant.actions import Intent
from emerus.compose import sites, talk
from emerus.compose.session import ChatError

if TYPE_CHECKING:
    from emerus.compose.session import Composer

log = logging.getLogger("emerus.compose")

OFF = "Emails and messages are turned off. You can turn them on in the Emerus window, under Features."
COMPOSE = {"compose_mail", "compose_message", "compose_resume"}
_WHATSAPP = re.compile(r"\bwhat'?s[ -]?app\b|(?<=\bopen )what'?s up(?= and\b| then\b|,)|(?<=\bon )what'?s up$", re.I)  # how the speech model writes it


def plan(text: str, installed: Callable[[str], bool]) -> list[Intent]:
    """The steps of a request that writes something or opens a website, or [] if it's another kind of request."""
    text = _WHATSAPP.sub("WhatsApp", text)
    if talk.RESUME.match(text):
        return [Intent("compose_resume")]
    if talk.mail(text) is not None:
        return [Intent("compose_mail", {"said": text})]
    c = talk.chain(text, installed)
    if (c is None or not c.then) and (who := talk.open_chat(text, installed)):
        return [Intent("open_chat", {"app": "whatsapp", "who": who})]
    if c is not None:
        if c.then == "message":
            return [Intent("compose_message", {"app": talk.app_key(c.app or c.site), "who": c.who, "text": c.text, "show": True})]
        if c.then == "search":
            return [Intent("site_search", {"site": c.site, "query": c.text, "browser": c.browser})]
        if not c.then and not c.browser:
            return []  # just "open YouTube": the usual rules know that one
        first = Intent("open_app", {"name": c.app}) if c.app else Intent("open_site", {"site": c.site, "browser": c.browser})
        return [first] + ([Intent("compose_mail", {"said": c.said})] if c.then == "mail" else [])
    if (m := talk.message(text)) is not None:
        return [Intent("compose_message", {"app": m[0], "who": m[1], "text": m[2]})]
    if (s := talk.search(text)) is not None and s[0] != "youtube music":
        return [Intent("site_search", {"site": s[0], "query": s[1]})]
    return []


class ComposeMixin:
    composer: "Optional[Composer]"
    open_url: Callable = staticmethod(sites.open_url)

    def _compose_on(self) -> bool:
        return self.composer is not None and bool(self.setting("feature_compose"))

    def _said(self, say):
        from emerus.assistant.engine import Reply

        return Reply(say.text, speak=say.speak, after=say.after or None)

    def _do_compose_mail(self, intent: Intent, now: datetime):
        from emerus.assistant.engine import Reply

        if not self._compose_on():
            return Reply(OFF)
        self._pending = None
        return self._said(self.composer.start_mail(intent.args.get("said", "")))

    def _do_compose_resume(self, intent: Intent, now: datetime):
        from emerus.assistant.engine import Reply

        return self._said(self.composer.resume()) if self._compose_on() else Reply(OFF)

    def _do_compose_message(self, intent: Intent, now: datetime):
        from emerus.assistant.engine import Pending, Reply

        if not self._compose_on():
            return Reply(OFF)
        app, who, text = intent.args["app"], intent.args.get("who", ""), intent.args.get("text", "")
        self._pending = None
        chats = self.composer.chats(app)
        if chats is not None and app not in (self.setting("message_apps") or []):
            return self._ask(Pending(intent, "message_allow"), f"Can I type and press Send in {talk.APPS[app]} from now on? I'll always ask before I send.")
        opening = None
        if intent.args.get("show"):
            if chats is not None:
                try:
                    chats.show()
                except (ChatError, OSError) as e:
                    return Reply(f"I couldn't open {talk.APPS[app]}: {e}", stop=True)
            else:
                opening = self._open_named(app, now)
        said = self._said(self.composer.start_message(app, who, text))
        if opening is not None and opening.aloud:
            said.text = f"{opening.text} {said.text}"
        return said

    def _do_open_chat(self, intent: Intent, now: datetime):
        """"Open the physics squad group": show WhatsApp with that chat open, and leave it at that."""
        from emerus.assistant.engine import Pending, Reply

        if not self._compose_on():
            return Reply(OFF)
        app, who = intent.args["app"], intent.args["who"]
        self._pending = None
        chats, label = self.composer.chats(app), talk.APPS[app]
        if chats is None:
            return Reply(f"I can't open chats in {label}.", stop=True)
        if app not in (self.setting("message_apps") or []):
            return self._ask(Pending(intent, "message_allow"), f"Can I type and press Send in {label} from now on? I'll always ask before I send.")
        if self.composer.draft is not None and self.composer.draft.app == app:
            return Reply("You still have a message open. Finish it, or say cancel the message.", stop=True)
        self.composer.working(f"Looking for {who} in {label}…")
        try:
            chats.show()
            found, sure = self.composer.look(chats, app, who)
            if not found:
                return Reply(f"I couldn't find {who} in {label}.", stop=True)
            if len(found) > 1 or not sure:
                ask = f"Do you mean {found[0]}?" if len(found) == 1 else "Which one? " + ", ".join(f"{i + 1}: {n}" for i, n in enumerate(found)) + "."
                return self._ask(Pending(intent, "which_chat", options=found), ask)
            chats.go(found[0])
        except (ChatError, OSError) as e:
            return Reply(str(e), stop=True)
        return Reply(f"{found[0]} is open.")

    def _which_chat(self, p, text: str, now: datetime):
        """The answer to "Which one?". None: it wasn't one."""
        from emerus.assistant.engine import Reply

        i = talk.choice(text, p.options)
        if i is None:
            return None
        self._pending = None
        if i < 0:
            return Reply("Okay, I left it.")
        try:
            self.composer.chats(p.intent.args["app"]).go(p.options[i])
        except (ChatError, OSError) as e:
            return Reply(str(e), stop=True)
        self.composer.learn(p.intent.args["app"], p.intent.args["who"], p.options[i])
        return Reply(f"{p.options[i]} is open.")

    def _open_named(self, app: str, now: datetime):
        """An app Emerus can't type in: open your approved app of that name, or its website."""
        if self.setting("feature_app_launcher") and applist.match(talk.APPS[app], applist.load(self.setting("approved_apps"))):
            return self._do_open_app(Intent("open_app", {"name": talk.APPS[app]}), now)
        key = sites.key(app)
        return self._do_open_site(Intent("open_site", {"site": key}), now) if key else None

    # --------------------------------------------------------------- websites
    def _browser(self, name: str) -> tuple[Optional[applist.App], str]:
        """(the approved browser you named, a note if it isn't approved)"""
        if not name or re.fullmatch(r"(?:my )?browser", name, re.I):
            return None, ""
        found = [a for a in applist.match(name, applist.load(self.setting("approved_apps"))) if sites.is_browser(re.sub(r"\s+browser$", "", a.name, flags=re.I))]
        if len(found) == 1 and not found[0].path.startswith("shell:"):
            return found[0], ""
        return None, "" if found else f"{name[:1].upper() + name[1:]} isn't on your approved app list, so I used your usual browser."

    def _go(self, site: str, query: str, browser: str, done: str):
        from emerus.assistant.engine import Reply

        if not self.setting("feature_app_launcher"):
            return Reply("The app launcher is turned off. You can turn it on in the Emerus window, under Features.", stop=True)
        app, note = self._browser(browser)
        try:
            self.open_url(sites.url(site, query), app)
        except (OSError, ValueError) as e:
            return Reply(f"I couldn't open {sites.label(site)}: {e}", stop=True)
        return Reply(f"{done} {note}".strip(), speak=note)

    def _do_open_site(self, intent: Intent, now: datetime):
        site = intent.args["site"]
        if site in sites.ASK:  # you open YouTube to look something up
            return self._do_site_search(Intent("site_search", dict(intent.args)), now)
        return self._go(site, "", intent.args.get("browser", ""), f"Opening {sites.label(site)}.")

    def _do_site_search(self, intent: Intent, now: datetime):
        from emerus.assistant.engine import Pending

        site, query, browser = intent.args["site"], intent.args.get("query", ""), intent.args.get("browser", "")
        if query:
            self._pending = None
            return self._go(site, query, browser, f"Searching {sites.label(site)} for {query}.")
        opened = self._go(site, "", browser, f"Opening {sites.label(site)}.")
        if opened.stop:
            return opened
        asked = self._ask(Pending(intent, "site_query"), f"What should I search for on {sites.label(site)}?")
        asked.text = f"{opened.aloud} {asked.text}".strip()
        return asked

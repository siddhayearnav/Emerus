"""What you say to write an email or a message: the request, the corrections, and the exact words that send it."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable, Optional

from emerus.assistant import dictation
from emerus.compose import address, sites

# ---------------------------------------------------------------- the request
_KIND = r"(?:e-?mail|mail|gmail)"
_MAIL = re.compile(rf"^(?:(?:send|write|draft|compose|start|make|type|do|shoot|create|prepare|begin)(?: me| up| out)?(?: an?| the| another| my)?(?: new| quick| short)*\s+{_KIND}"
                   rf"(?: message| draft)?\b|{_KIND}(?=\s+(?!me\b|is\b|was\b|app\b|from\b|address\b|it\b|came\b|comes\b|has\b|got\b|will\b|isn|wasn|does|did)\S))(?P<rest>.*)$", re.I | re.S)
_MAIL_WHO = re.compile(rf"^(?:send|write|shoot|drop)\s+(?P<who>(?!me\b|an?\b|the\b|my\b|out\b|up\b|off\b).+?)\s+an?\s+(?:new |quick |short )*{_KIND}\b(?P<rest>.*)$", re.I | re.S)
_CC = r"(?:b\.?\s?c\.?\s?c\b\.?|c\.?\s?c\b\.?|see see|carbon copy|copy)"
# Where one part ends and the next begins. The body comes last: nothing after it is looked at.
_CC_AS = re.compile(rf"[\s,.]*\b(?:and |then )?(?:with|w/?|include|including|keep|put|add|have)\s+(?P<x>(?:(?!\b(?:subject|with|cc|bcc)\b).)+?)\s+(?:as|in|on|to)\s+(?:the\s+|an?\s+)?(?P<cc>{_CC})(?=[\s,.]|$)", re.I)
_PARTS = re.compile(
    rf"[\s,.;]*\b(?:and\s+|then\s+|also\s+)*(?:"
    rf"(?P<cc>(?:with\s+)?(?:a\s+)?{_CC})(?:\s+(?:to|is|it to|in))?[\s,:]+"
    r"|(?P<subject>(?:with\s+)?(?:the\s+|a\s+)?subject(?:\s+line)?)(?:\s+(?:is|as|of|being|should be|will be|to|says))?(?:[\s,:]+|$)"
    r"|(?P<body>(?:with\s+)?(?:the\s+)?(?:body|message|text)\s*(?:is|should be|should say|says|saying|:)|saying(?:\s+that)?|(?:and\s+)?say|that says|(?:and\s+)?tell(?:ing)?\s+(?:him|her|them)(?:\s+that)?)[\s,:]+"
    r"|(?P<to>to|for)\s+"
    r"|(?P<about>about|regarding|titled)\s+)", re.I)
_WITH = re.compile(r"^(?P<a>.+?)\s+with\s+(?P<b>.+?)(?:\s*(?:/|\bas\b|\bis\b)\s*\S{0,6})?$", re.I | re.S)
_END = " \t\r\n,.;:"


@dataclass
class Asked:
    """What a request for an email already says. Names and addresses are still as they were said."""

    to: list[str] = field(default_factory=list)
    cc: list[str] = field(default_factory=list)
    bcc: list[str] = field(default_factory=list)
    subject: Optional[str] = None
    body: str = ""


def people(said: str) -> list[str]:
    """"maya and sam at gmail dot com" -> each person. Spelled letters with commas stay together."""
    said = said.strip(_END)
    if not said:
        return []
    if len(re.findall(r"@|\bat\b", said)) <= 1 and address.heard(re.sub(r"[,]", " ", said)) and not re.search(r"\band\b", said):
        return [said]
    return [p for x in re.split(r"\s*,\s*(?:and\s+)?|\s+and\s+(?:also\s+)?(?:to\s+)?", said, flags=re.I) if (p := x.strip(_END))]


def _fields(rest: str, first: str = "") -> Asked:
    got, now, at = Asked(), first, 0

    def put(kind: str, words: str) -> None:
        words = words.strip(_END)
        if kind in ("to", "cc", "bcc"):
            if kind == "to" and (m := _WITH.match(words)) and address.heard(m["b"]):  # "to Maya with sam@example.com", where "as cc" got lost
                words = m["a"]
                got.cc.extend(people(m["b"]))
            getattr(got, kind).extend(people(words))
        elif kind == "subject":
            got.subject = subject(words) if words else got.subject
        elif kind == "body":
            got.body = words

    # "with X as cc" first, because the person comes before the word that says what they are.
    head = re.split(r"\b(?:subject|saying|body is|message is)\b", rest, maxsplit=1, flags=re.I)[0]
    tail = rest[len(head):]
    for part in (head, tail):
        for m in list(_CC_AS.finditer(part)):
            who = people(m["x"])
            if part is head or all(address.heard(w) for w in who):
                (got.bcc if m["cc"].lower().startswith("b") else got.cc).extend(who)
                rest = rest.replace(m.group(0), " ", 1)
    for m in _PARTS.finditer(rest):
        kind = m.lastgroup
        if m.start() and rest[m.start()].isalnum() and rest[m.start() - 1].isalnum():
            continue
        if now == "subject" and (kind in ("to", "about") or kind == "body" and re.fullmatch(r"\W*(?:and\s+)?(?:say|tell\w*.*|text.*)\W*", m.group(0), re.I)):
            continue  # "the subject is notes about physics"
        if now == "subject" and kind == "cc" and not all(address.heard(w) for w in people(_PARTS.split(rest[m.end():])[0])):
            continue
        if now in ("to", "cc", "bcc") and kind == "to" and m["to"].lower() == "for":
            continue
        put(now, rest[at:m.start()])
        now = "bcc" if kind == "cc" and re.search(r"\bb", m["cc"], re.I) else "subject" if kind == "about" else kind
        at = m.end()
        if now == "body":
            break
    put(now, rest[at:])
    return got


def mail(text: str) -> Optional[Asked]:
    """The email this asks for, or None if it asks for something else."""
    t = text.strip()
    first = " ".join(t.split()[:4])
    if (again := t.find(". " + first)) > 0:  # the speech model sometimes writes a short sentence several times
        t = t[:again]
    if m := _MAIL_WHO.match(t):
        got = _fields(m["rest"])
        got.to = people(m["who"]) + got.to
        return got
    m = _MAIL.match(t)
    if m is None:
        return None
    rest = m["rest"].strip()
    if rest and not re.match(r"[,.:;!?]|(?:to|for|with|w/|about|regarding|titled|and|then|saying|say|cc|c\.?c|bcc|copy|subject|the subject|that says|using|on|in|from)\b", rest, re.I):
        if not re.match(rf"^{_KIND}\b", t, re.I):
            return None  # "write an email app"
        return _fields(rest, "to")  # "email maya about the notes"
    rest = re.sub(r"^(?:on|in|from|using)\s+(?:my\s+)?g-?mail\b", "", rest, flags=re.I)
    return _fields(rest)


def subject(words: str) -> str:
    s = re.sub(r"\s+", " ", words).strip(" \t\r\n,;:\"“”")
    s = re.sub(r"(?<![.])\.$", "", s)
    return (s[:1].upper() + s[1:])[:200]


# ------------------------------------------------------------ messages in other apps
APPS = {"whatsapp": "WhatsApp", "instagram": "Instagram", "telegram": "Telegram", "discord": "Discord", "snapchat": "Snapchat",
        "linkedin": "LinkedIn", "messenger": "Messenger", "facebook": "Facebook", "twitter": "X", "reddit": "Reddit"}
_APP = r"(?:whats ?app|what's ?app|instagram|insta|telegram|discord|snap ?chat|snap|linked ?in|messenger|facebook|twitter|reddit)"
_VERB = r"(?:message|text|dm|d\.m\.|msg|whats ?app|write to|write|reply to|ping)"
_SAYING = r"(?:[\s,]+(?:saying|and say|that says|and tell (?:him|her|them)|tell(?:ing)? (?:him|her|them))(?:\s+that)?[\s,:]+(?P<body>.+))?"
_MESSAGES = [
    re.compile(rf"^(?:send|write|draft|type|compose)\s+(?:an?\s+|the\s+)?(?:new\s+|quick\s+)?(?:(?P<app>{_APP})\s+)?(?:message|text|dm|msg)\s+(?:to|for)\s+(?P<who>.+?)(?:\s+(?:on|in|over|through|via)\s+(?P<app2>{_APP}))?{_SAYING}[.!]*$", re.I | re.S),
    re.compile(rf"^(?:send|write|drop|shoot)\s+(?P<who>.+?)\s+an?\s+(?:quick\s+)?(?:(?P<app>{_APP})\s+)?(?:message|text|dm|msg)(?:\s+(?:on|in|over|via)\s+(?P<app2>{_APP}))?{_SAYING}[.!]*$", re.I | re.S),
    re.compile(rf"^(?P<verb>{_VERB})\s+(?P<who>.+?)(?:\s+(?:on|in|over|through|via)\s+(?P<app2>{_APP}))?{_SAYING}[.!]*$", re.I | re.S),
]
_BLANK = re.compile(rf"^(?:send|write) an? (?:{_APP} )?message(?: (?:on|in) (?P<app>{_APP}))?[.!]*$", re.I)  # to whom comes next
_NOT_WHO = re.compile(r"^(?:me\b.*|you|us|it|this|that|him|her|them|someone|anyone|everyone|back|down|an?\b.*|the (?:essay|code|text).*|my (?:essay|homework).*|is\b.*|from\b.*|when\b.*)$", re.I)


_BODY_STARTS = re.compile(r"[\s,]+(?=(?:i|i'm|i'll|i've|i'd|we|we're|we'll|can you|could you|are you|do you|did you|where|what's|when|how|please|don't|hey|hi|hello|yes|no|ok|okay|thanks|sorry)\b)", re.I)


def app_key(name: str) -> str:
    n = re.sub(r"[^a-z]", "", name.lower())
    n = {"insta": "instagram", "snap": "snapchat", "whatsap": "whatsapp", "x": "twitter"}.get(n, n)
    return n if n in APPS else ""


def message(text: str, within: str = "") -> Optional[tuple[str, str, str]]:
    """(app, who, what to say) for "message Sam on WhatsApp". `within` is the app you just asked to open."""
    t = text.strip()
    if m := _BLANK.match(t):
        return app_key(m["app"] or "") or within or "whatsapp", "", ""
    for rx in _MESSAGES:
        m = rx.match(t)
        if m is None:
            continue
        g = m.groupdict()
        verb = (g.get("verb") or "").lower()
        app = app_key(g.get("app") or g.get("app2") or "") or within or ("whatsapp" if verb.startswith("what") else "")
        if not app and verb not in ("message", "text", "msg", "dm", "") or verb in ("write", "write to") and not app:
            return None
        who = re.sub(r"^(?:to|my friend|the (?:group|chat|contact))\s+", "", m["who"].strip(" ,.!?\"“”"), flags=re.I)
        body = (g.get("body") or "").strip()
        if not body and (cut := _BODY_STARTS.search(who)):  # "text Sam I'm outside"
            who, body = who[:cut.start()].strip(" ,"), who[cut.start():].strip(" ,")
        if not who or verb.startswith("what") and re.match(r"(?:close|open|quit|web|call|is|please|now|app)\b", who, re.I) or len(who) > 60 or len(who.split()) > 6 or _NOT_WHO.match(who):
            return None
        return app or "whatsapp", who, body
    if within and _DRAFT.match(t):
        return within, "", ""
    return None


_DRAFT = re.compile(r"^(?:draft|write|compose|dictate|type)(?: (?:it|one|something|an?(?: new)? (?:message|mail|e-?mail|one)|a (?:reply|draft)))?[.!]*$", re.I)


# --------------------------------------------------- "open Brave, then Gmail and draft it"
@dataclass
class Chain:
    browser: str = ""
    site: str = ""  # a key of sites.SITES
    app: str = ""  # an app to open, when it isn't a website
    then: str = ""  # "mail", "message", "search" or "" for just opening
    said: str = ""  # the words of that last part
    who: str = ""
    text: str = ""
    ask: bool = False  # you want to search, but didn't say for what


_OPEN = re.compile(r"^(?:open|launch|start|go to|go on|pull up|bring up|fire up|load|get on|head to|visit)\s+(?:up\s+)?(?:the\s+|my\s+)?(?P<name>.+)$", re.I)
_ON = re.compile(r"^(?P<a>.+?)\s+(?:in|on|using|with)\s+(?:the\s+|my\s+)?(?P<b>\w+(?: \w+)?)$", re.I)
_JOIN = re.compile(r"[\s,.;]+(?:and then|and also|after that|then|and|also)[\s,]+|\s*[,.;]+\s+", re.I)
_SEARCH = re.compile(r"^(?:(?:do a )?search(?: up)?(?: (?:it|there|youtube|google))?(?: for)?|look up|look for|find(?: me)?|play|put on|watch|google)\b\s*(?P<q>.*)$", re.I)
_LISTEN = re.compile(r"^(?:wait(?: for me)?(?: to .*)?|listen|i'?ll (?:tell you|say it)|let me (?:talk|dictate|say it|search)|ask me.*|search something|play something)[.!]*$", re.I)


def chain(text: str, installed: Callable[[str], bool]) -> Optional[Chain]:
    """One request that opens something and goes on in it. None: this isn't one, so the usual rules handle it."""
    t = text.strip().rstrip(".!?")
    out, rest = Chain(), t
    while rest:
        first = _JOIN.search(rest)
        part, after = (rest[:first.start()], rest[first.end():]) if first else (rest, "")
        m = _OPEN.match(part)
        name = (m["name"] if m else part).strip()
        if not m and not (out.browser or out.site or out.app):
            return None  # it has to begin with opening something
        inside = _ON.match(name) if m else None
        if inside and sites.is_browser(inside["b"]) and not out.browser:
            out.browser, name = inside["b"], inside["a"]
        name = re.sub(r"\s+(?:app|website|site)$", "", name, flags=re.I)
        key = sites.key(name)
        if sites.is_browser(name) and not out.site and not out.app and not out.browser:
            out.browser = name
        elif key and not out.site and not out.app:
            # Your own app of that name wins, unless you said which browser to use.
            if installed(name) and not out.browser:
                out.app = name
                if key in sites.SEARCH:
                    out.site = key
            else:
                out.site = key
        elif app_key(name) and not out.site and not out.app and (m or out.browser):
            out.app = name
        else:
            break
        rest = after
    if not (out.site or out.app) or out.app.lower() == "spotify":
        return None
    last = re.sub(r"^(?:then|and)\s+", "", rest.strip(), flags=re.I)
    if not last:
        return out if out.site else None
    where = out.site or app_key(out.app)
    if out.site == "gmail" or not where and re.search(r"outlook|mail", out.app, re.I):
        if mail(last) is not None or _DRAFT.match(last):
            out.then, out.said = "mail", last if mail(last) else "write an email"
            return out
    if (app := app_key(out.app or out.site or "")) and (got := message(last, app)):
        out.then, out.who, out.text = "message", got[1], got[2]
        return out
    if out.site in sites.SEARCH:
        s = _SEARCH.match(last)
        if _LISTEN.match(last) or s and not s["q"].strip(" ."):
            out.then, out.ask = "search", True
            return out
        if s:
            out.then, out.text = "search", re.sub(r"\s+(?:on|in)\s+(?:youtube|google|there|it)$", "", s["q"], flags=re.I).strip()
            return out
    return None


def search(text: str) -> Optional[tuple[str, str]]:
    """(site, query) for "search YouTube for lofi" and "play lofi on YouTube"."""
    t = text.strip().rstrip(".!?")
    m = re.match(r"^search\s+(?:on\s+|in\s+)?(?P<s>.+?)\s+for\s+(?P<q>.+)$", t, re.I) or \
        re.match(r"^(?:search(?: for)?|look up|find|play|put on|watch)\s+(?P<q>.+?)\s+(?:on|in)\s+(?P<s>[\w ]+)$", t, re.I) or \
        re.match(r"^(?P<s>google|youtube)\s+(?P<q>(?!(?:is|was|has|are|does|did|will|says|isn't|wasn't)\b).+)$", t, re.I)
    site = sites.key(m["s"]) if m else None
    return (site, m["q"].strip()) if site in sites.SEARCH and not (site == "gmail" and not re.match("search", t, re.I)) else None


# ------------------------------------------------------------- while you dictate
_LEAD = r"(?:(?:ok(?:ay)?|and|now|alright|all right|please|yeah|yes)[\s,.]+)*"
_TAIL = r"(?:[\s,.]+(?:please|now|thanks|emerus))*[\s.!]*"
YES = re.compile(rf"^(?:(?:yes|yeah|yep|yup|sure|ok|okay|perfect|great|correct|right|good|please|emerus)[\s,.!]+)*"
                 rf"(?:yes|yeah|yep|yup|sure|ok(?:ay)?|correct|send(?: it| that| the (?:email|mail|message))?|(?:yes )?go ahead(?: and send it)?|do it|confirm(?:ed)?|"
                 rf"(?:that'?s |it'?s |it is |all |that looks |looks |sounds )(?:correct|right|good|fine|great|perfect)|perfect){_TAIL}$", re.I)
NO = re.compile(r"^(?:no|nope|nah|not yet|don'?t(?: send(?: it)?)?|wait|hold on|stop|not quite|that'?s (?:wrong|not right|not correct)|it'?s wrong)(?:[\s,.!]+(?:wait|don'?t(?: send(?: it)?)?|not yet|that'?s (?:wrong|not right)|no|it'?s wrong))*[\s.!]*$", re.I)
DONE = re.compile(rf"^{_LEAD}(?:that'?s it|that'?s all|that is (?:it|all)|that'?s the (?:email|mail|message|body)|i'?m done|i am done|done|finished|send(?: it| that| the (?:email|mail|message))?|read it back|end (?:of )?(?:email|mail|message))(?: send it)?{_TAIL}$", re.I)
_DONE_NOISE = re.compile(r"^that'?s (?:it|all)[.!]\s+\w+[.!]?$", re.I)  # a word the speech model made up after it
_DONE_TAIL = re.compile(r"(?<=[.!?,])\s*(?:and\s+|ok(?:ay)?[\s,]+)?(?:that'?s it|that'?s all|i'?m done|send it|end of (?:email|message))[\s.!]*$", re.I)
CANCEL = re.compile(rf"^{_LEAD}(?:no[\s,]+)?(?:cancel(?: it| that| (?:the|this) (?:e-?mail|mail|message|draft))?|(?:delete|discard|throw away|forget|drop) (?:the|this) (?:e-?mail|mail|message|draft)|never ?mind|forget it|don'?t send (?:it )?at all){_TAIL}$", re.I)
LATER = re.compile(rf"^{_LEAD}(?:pause|save it for later|later|hold it|keep it for later|finish (?:it )?later){_TAIL}$", re.I)
RESUME = re.compile(r"^(?:continue|resume|go back to|finish|carry on with|open)\s+(?:with\s+)?(?:the|my|that|this)\s+(?:e-?mail|mail|message|draft)[\s.!]*$", re.I)
NONE = re.compile(r"^(?:no|none|nope|skip(?: it| that)?|nothing|no subject|without(?: one| a subject)?|leave it (?:empty|blank))[\s.!]*$", re.I)
_UNDO = re.compile(rf"^{_LEAD}(?:scratch|delete|undo|remove|strike)\s+(?:that|the last (?:line|sentence|bit|part)){_TAIL}$", re.I)
_AGAIN = re.compile(rf"^{_LEAD}(?:start over|start again|clear (?:it|the (?:body|message|text))|redo the (?:body|message)){_TAIL}$", re.I)
_LINE = re.compile(r"[\s,.]*\bnew (?P<k>line|paragraph)\b[\s,.]*", re.I)
_SET = re.compile(r"^(?:no[\s,.]+)?(?:actually[\s,.]+)?(?:can you\s+)?(?:please\s+)?(?:change|make|set|update|correct|fix|edit)\s+(?:the\s+)?(?P<f>subject(?: line)?|recipient|address|to(?: address| line)?|e-?mail address|cc|bcc|body|message|name|person)\s+(?:to\s+be|to|as|into|:)\s+(?P<x>.+)$", re.I | re.S)
_IS = re.compile(r"^(?:no[\s,.]+)?(?:the\s+)?(?P<f>subject(?: line)?|address|recipient|cc|bcc)\s+(?:is|should be|should say)\s+(?P<x>.+)$", re.I | re.S)
_SENDTO = re.compile(r"^(?:no[\s,.]+)?send it to\s+(?P<x>.+?)(?:\s+instead)?[.!]*$", re.I)
_ADD = re.compile(rf"^(?:no[\s,.]+)?(?:also\s+)?(?:(?:add|put|include|keep)\s+(?P<x>.+?)\s+(?:to|in|on|as)\s+(?:the\s+|an?\s+)?(?P<f>{_CC}|recipients?|to(?: line)?)|(?P<f2>{_CC})\s+(?P<x2>.+))[.!]*$", re.I)
_DROP = re.compile(rf"^(?:no[\s,.]+)?(?:(?:remove|delete|take out|drop|clear)\s+(?:the\s+|everyone from\s+)?|no\s+)(?P<f>{_CC}|subject)[.!]*$", re.I)
_DROPX = re.compile(rf"^(?:no[\s,.]+)?(?:remove|delete|take out|drop)\s+(?P<x>.+?)(?:\s+from\s+(?:the\s+)?(?:{_CC}|recipients?|e-?mail|list))?[.!]*$", re.I)
_SWAP = re.compile(r"^(?:no[\s,.]+)?(?:please\s+)?(?:replace|change|swap)\s+(?:the word\s+)?[\"“]?(?P<a>.+?)[\"”]?\s+(?:with|to|for|by)\s+[\"“]?(?P<b>.+?)[\"”]?[.!]*$", re.I)
_MORE = re.compile(r"^(?:no[\s,.]+)?(?:also\s+)?(?:add|write|say|include|put)(?:\s+(?:that|at the end|to the (?:end|body|message)|in the (?:body|message)))?[\s,:]+(?P<x>.+)$", re.I | re.S)
_GO_ON = re.compile(rf"^{_LEAD}(?:keep going|i'?m not done|not done(?: yet)?|there'?s more|more|continue|let me (?:add|finish).*){_TAIL}$", re.I)


@dataclass
class Edit:
    what: str  # to, cc, bcc, subject, body, add_to, add_cc, add_bcc, drop, drop_who, swap, undo, clear, more, go_on
    value: str = ""
    other: str = ""


def _field(f: str) -> str:
    f = f.lower().replace(".", "").replace(" ", "")
    return ("bcc" if f == "bcc" else "cc" if f in ("cc", "seesee", "carboncopy", "copy") else "subject" if f.startswith("subject")
            else "body" if f in ("body", "message") else "to")


def edit(text: str, body: str = "") -> Optional[Edit]:
    """The correction this asks for, or None if the words belong in the email. `body` is what's written so far."""
    t = text.strip()
    if _UNDO.match(t) or dictation.UNDO_RE.match(t):
        return Edit("undo")
    if _AGAIN.match(t):
        return Edit("clear")
    if _GO_ON.match(t):
        return Edit("go_on")
    if m := _DROP.match(t):
        return Edit("drop", _field(m["f"]))
    if m := _SET.match(t) or _IS.match(t):
        return Edit(_field(m["f"]), m["x"].strip())
    if m := _ADD.match(t):
        f = _field(m["f"] or m["f2"])
        return Edit(f"add_{f}", (m["x"] or m["x2"]).strip())
    if m := _SENDTO.match(t):
        return Edit("to", m["x"].strip())
    if m := _SWAP.match(t):
        a = m["a"].strip(" ,.")
        if re.search(rf"(?<!\w){re.escape(a)}(?!\w)", body, re.I):
            return Edit("swap", a, m["b"].strip())
    return None


def drop_who(text: str) -> Optional[str]:
    m = _DROPX.match(text.strip())
    return m["x"].strip() if m else None


def more(text: str) -> Optional[str]:
    m = _MORE.match(text.strip())
    return m["x"].strip() if m else None


def split_done(text: str) -> tuple[str, bool]:
    """"See you there. That's it." -> ("See you there.", True)"""
    if _DONE_NOISE.match(text.strip()):
        return "", True
    cut = _DONE_TAIL.search(text)
    return (text[:cut.start()].rstrip(" ,"), True) if cut and text[:cut.start()].strip() else (text, False)


def join(body: str, said: str) -> str:
    """Add what you just said to the body, with "new line" and "new paragraph" as real breaks."""
    out = body
    at = 0
    pieces: list[tuple[str, str]] = []
    for m in _LINE.finditer(said):
        lead = said[at:m.start()] + ("." if re.match(r"\s*\.", said[m.start():]) else "")
        pieces += [("text", lead), ("break", "\n\n" if m["k"].lower() == "paragraph" else "\n")]
        at = m.end()
    pieces.append(("text", said[at:]))
    for kind, words in pieces:
        if kind == "break":
            out = out.rstrip(" ") + words
            continue
        words = re.sub(r"\s+", " ", words).strip()
        if not words:
            continue
        if not out or out.endswith("\n") or re.search(r"[.!?]$", out):
            words = words[:1].upper() + words[1:]
        out += ("" if not out or out.endswith("\n") else " ") + words
    return out

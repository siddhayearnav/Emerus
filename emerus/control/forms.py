"""Which of your details goes in which box of a form.

Two sources: the fixed details (name, email, ...) and your own saved info ("GitHub", "T-shirt size").
A clear match is filled in. A likely one is only offered, and you say yes or no.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from typing import Optional

from emerus.control.safety import secret
from emerus.control.screen import Element

# key, title on the Features page, and what forms call it (first match wins, so the narrow ones come first)
DETAILS: list[tuple[str, str, str]] = [
    ("first_name", "First name", r"first name|given names?|fore ?name|f ?name"),
    ("last_name", "Last name", r"last name|sur ?name|family name|l ?name"),
    ("email", "Email", r"e ?mail(?: address| id)?"),
    ("phone", "Phone", r"(?:tele)?phone(?: number| no)?|mobile(?: number| no)?|cell(?: phone)?|contact (?:number|no)|whatsapp(?: number)?"),
    ("birthday", "Date of birth", r"date of birth|birth ?da(?:y|te)|d ?o ?b"),
    ("postcode", "Postcode", r"post(?:al)? ?code|zip(?: code)?|pin ?code"),
    ("city", "City", r"city|town"),
    ("state", "State", r"state|province|county|region"),
    ("country", "Country", r"country(?: of residence| region)?|nation"),
    ("address", "Street address", r"(?:street |home |postal |mailing |residential )?address(?: line)?(?: 1| one)?|street"),
    ("school", "School or college", r"school(?: name)?|college(?: name)?|university(?: name)?|institut(?:e|ion)(?: name)?"),
    ("name", "Full name", r"(?:your |full |student |candidate |applicant |contact )?name"),
]
_SOMEONE = re.compile(r"father|mother|parent|guardian|emergency|friend|spouse|nominee|referr?er|manager|teacher|sibling|brother|sister", re.I)
TITLES = {k: t for k, t, _ in DETAILS}
_NOT_YOU = re.compile(r"\b(?:user ?name|company|father|mother|parent|guardian|emergency|friend|spouse|nominee|referr?er|manager|teacher|event|file|project|product|"
                      r"domain|host|line 2|line two|2nd|alternate|secondary)\b", re.I)


_FILLER = re.compile(r"\([^)]*\)|\b(?:required question|required|optional|enter|please|here|your)\b|[^\w ]+|_")
# "What is your name?" and "Current city" ask for the same thing as "Name" and "City".
_LEAD = re.compile(r"^(?:what(?: ?s| is| are)?|which|current|present|permanent|personal|primary|preferred|confirm|verify)\s+")
_YOU = r"(?:applicant|candidate|student|participant|attendee)"


def _versions(label: str) -> list[str]:
    """The label as it is, then with the words of a name like "firstName" pulled apart."""
    apart = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", label)
    return [label] if apart == label else [label, apart]


def _plain(label: str) -> str:
    t = re.sub(r"\s+", " ", _FILLER.sub(" ", re.sub(r"[’']s\b|\bre-? ?(?:enter|type)\b", "", label.lower()))).strip()
    while (cut := _LEAD.sub("", t)) != t:
        t = cut
    t = re.sub(rf"^name of (?:the )?({_YOU}|school|college|university|institution|institute)$", r"\1 name", t)
    return re.sub(rf"^{_YOU} (?=\w)", "", t)


def detail_for(label: str) -> Optional[str]:
    """The detail a box asks for, or None if it isn't clearly one of yours."""
    for said in _versions(label):
        if k := _detail(_plain(said)):
            return k
        # "City / District": every half has to be yours, or at least harmless, and one has to match
        halves = [_plain(h) for h in re.split(r"\s*/\s*|\s+or\s+", re.sub(r"\([^)]*\)", " ", said)) if _plain(h)]
        if 1 < len(halves) <= 3 and not any(_NOT_YOU.search(h) or secret(h) and h != "pin code" for h in halves):
            found = {k for h in halves if (k := _detail(h))}
            if len(found) == 1:
                return found.pop()
    return None


def _detail(t: str) -> Optional[str]:
    if not t or _NOT_YOU.search(t):
        return None
    if re.fullmatch(r"pin ?code|postal pin(?: code)?", t):  # an address in India, not a secret
        return "postcode"
    if secret(t):
        return None
    for k, _, rx in DETAILS:
        if re.fullmatch(rf"(?:{rx})", t):
            return k
    return None


def wants_a_name(label: str) -> bool:
    """Does this box ask for a person's name, yours or someone else's?"""
    return detail_for(label) in ("name", "first_name", "last_name") or bool(_SOMEONE.search(label) and re.search(r"name", label, re.I))


def clean(details: object) -> dict[str, str]:
    d = {k: str(v).strip()[:200] for k, v in details.items() if k in TITLES and str(v).strip()} if isinstance(details, dict) else {}
    if "name" in d and " " in d["name"]:
        d.setdefault("first_name", d["name"].split()[0])
        d.setdefault("last_name", d["name"].split()[-1])
    if "name" not in d and "first_name" in d and "last_name" in d:
        d["name"] = f"{d['first_name']} {d['last_name']}"
    return d


def asks_for(e: Element) -> str:
    return e.name or e.hint or e.ident


# ------------------------------------------------------------------ your own saved info
MOST_INFO = 60
SEARCH = re.compile(r"^\W*(?:search|filter|find(?: in)?)\b(?! us)|\bsearch (?:box|bar|field|for|the|this)\b|\baddress (?:bar|and search)\b", re.I)  # not part of the form
_ASKING = set("a an the of for to in on at is are was do does did you your yours me my i we us what which who how where when if any have has "
              "please enter here required optional question current currently and or with as this that it be can will would list give tell provide "
              "write add type select choose name's".split())
_FORM_OF = {"url", "link", "links", "profile", "page", "username", "user", "handle", "id", "account"}  # GitHub "url", GitHub "username"
_LINKS, _HANDLES = {"url", "link", "links", "page"}, {"username", "user", "handle", "id"}


@dataclass(frozen=True)
class Info:
    label: str  # what forms call it; several names with commas between them
    value: str


def info(saved: object) -> list[Info]:
    """Your saved info, without anything that shouldn't be kept or typed."""
    out = []
    for x in saved[:MOST_INFO] if isinstance(saved, list) else []:
        if isinstance(x, dict):
            label, value = (re.sub(r"\s+", " ", str(x.get(k) or "")).strip() for k in ("label", "value"))
            if label and value and not why_not(label, value):
                out.append(Info(label[:120], value[:1000]))
    return out


def why_not(label: str, value: str) -> str:
    """Why this must not be saved, or ""."""
    if not _words(label):
        return "Give it the name forms use, such as GitHub or T-shirt size."
    if any(secret(n) and detail_for(n) != "postcode" for n in _names(label)):
        return "Emerus doesn’t save passwords, cards, codes or ID numbers."
    digits = re.sub(r"[ -]", "", value)
    if re.fullmatch(r"\d{13,19}", digits) and _card(digits):
        return "That looks like a card number, so it wasn’t saved."
    return ""


def _card(digits: str) -> bool:
    """The check digit every payment card has."""
    twice = [int(d) * (2 if i % 2 else 1) for i, d in enumerate(reversed(digits))]
    return sum(d - 9 if d > 9 else d for d in twice) % 10 == 0


def _names(label: str) -> list[str]:
    return [n.strip() for n in re.split(r"[,;]", label) if n.strip()]


def _words(label: str) -> frozenset[str]:
    t = re.sub(r"\([^)]*\)", " ", re.sub(r"[’']s\b", "", label.lower()))
    words = [w for w in re.sub(r"[^\w]+|_", " ", t).split() if w not in _ASKING]
    return frozenset(w[:-1] if len(w) > 4 and w.endswith("s") and not w.endswith("ss") else w for w in words)


def _fits(asked: frozenset[str], value: str) -> bool:
    """A box for a link takes a link, and a box for a username doesn't."""
    link = bool(re.search(r"://|^www\.|\w\.\w+/|^[\w-]+(?:\.[\w-]+)*\.(?:com|org|net|in|io|dev|me|app|co)$", value, re.I))
    return not (asked & _LINKS and not link or asked & _HANDLES and link)


def info_for(label: str, saved: list[Info]) -> tuple[Optional[Info], bool]:
    """(what you saved for this box, is it sure?). (None, False) if nothing fits, or it isn't clear which."""
    if secret(label) and detail_for(label) != "postcode":
        return None, False
    likely: list[Info] = []
    for said in _versions(label):
        asked = _words(said)
        core = asked - _FORM_OF
        if not asked:
            continue
        sure = []
        for x in saved:
            for n in _names(x.label):
                have = _words(n)
                mine = have - _FORM_OF
                if have == asked or mine and mine == core and _fits(asked - have, x.value):
                    sure.append(x)
                elif mine and core and (mine <= core and len(core) <= len(mine) + 3 or core < mine) and bool(_SOMEONE.search(said)) == bool(_SOMEONE.search(n)):
                    likely.append(x)
        exact = [x for x in sure if any(_words(n) == asked for n in _names(x.label))]
        sure = list(dict.fromkeys(exact or sure))
        if len(sure) == 1:
            return sure[0], True
        likely += sure
    likely = list(dict.fromkeys(likely))
    return (likely[0], False) if len(likely) == 1 else (None, False)


def offer(label: str, mine: dict[str, str], saved: list[Info]) -> Optional[tuple[str, str]]:
    """(name, value) worth offering for a box that isn't a clear match, such as your email for "School email"."""
    x, _ = info_for(label, saved)
    if x:
        return _names(x.label)[0], x.value
    if secret(label) or _SOMEONE.search(label):
        return None
    words = _words(label)
    found = [k for k, rx in (("email", r"e ?mail|gmail"), ("phone", r"phone|mobile"), ("school", r"school|college|university")) if k in mine
             and any(re.fullmatch(rx, w) for w in words)]
    return (TITLES[found[0]], mine[found[0]]) if found and len(words) <= 5 and ("email" in found[0] or len(found) == 1) else None


# What people call them out loud.
_SHORT = {"insta": "Instagram", "ig": "Instagram", "addy": "address", "bday": "birthday", "mail": "email", "gmail": "email", "cell": "phone", "uni": "university", "zip": "zip code"}


def lookup(said: str, mine: dict[str, str], saved: list[Info]) -> Optional[tuple[str, str]]:
    """(name, value) for "put my GitHub here"."""
    said = re.sub(r"\b(?:" + "|".join(_SHORT) + r")\b", lambda m: _SHORT[m[0].lower()], said, flags=re.I)
    x, sure = info_for(said, saved)
    if x and sure:
        return _names(x.label)[0], x.value
    k = "phone" if re.fullmatch(r"(?:phone |cell )?(?:number|digits)", said, re.I) else detail_for(said)
    return (TITLES[k], mine[k]) if k in mine else None


# ------------------------------------------------------------------ dates
_MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()


def _date(text: str) -> Optional[date]:
    """The date in "5 March 2008" or "2008-03-05". None for 05/03/2008, which could be two dates."""
    t = text.lower()
    if m := re.fullmatch(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", t):
        y, mo, d = map(int, m.groups())
    elif m := re.fullmatch(r"(\d{1,2})(?:st|nd|rd|th)?[ -]([a-z]{3,9})\.?,?[ -](\d{4})", t):
        d, mo, y = int(m[1]), m[2][:3], int(m[3])
    elif m := re.fullmatch(r"([a-z]{3,9})\.? (\d{1,2})(?:st|nd|rd|th)?,? (\d{4})", t):
        d, mo, y = int(m[2]), m[1][:3], int(m[3])
    elif m := re.fullmatch(r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})", t):
        a, b, y = map(int, m.groups())
        if a <= 12 and b <= 12 and a != b:
            return None
        d, mo = (a, b) if a > 12 or a == b else (b, a)
    else:
        return None
    try:
        return date(y, _MONTHS.index(mo) + 1 if isinstance(mo, str) else mo, d)
    except ValueError:
        return None


def birthday_for(label: str, value: str) -> Optional[str]:
    """Your date of birth the way the box wants it, or None if that isn't clear."""
    m = re.search(r"\b(d{1,2}|m{1,2}|y{4})([-/. ])(d{1,2}|m{1,2})\2(d{1,2}|y{4})\b", label.lower())
    if not m:
        return value
    d = _date(value)
    if d is None:
        return None
    return m[2].join({"d": f"{d.day:02}", "m": f"{d.month:02}", "y": f"{d.year:04}"}[m[i][0]] for i in (1, 3, 4))


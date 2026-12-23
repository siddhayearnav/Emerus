"""Which of your details goes in which box of a form."""

from __future__ import annotations

import re
from typing import Optional

from emerus.control.safety import secret
from emerus.control.screen import Element

# key, title on the Features page, and what forms call it (first match wins, so the narrow ones come first)
DETAILS: list[tuple[str, str, str]] = [
    ("first_name", "First name", r"first name|given name|fore ?name|f ?name"),
    ("last_name", "Last name", r"last name|sur ?name|family name|l ?name"),
    ("email", "Email", r"e ?mail(?: address| id)?"),
    ("phone", "Phone", r"(?:tele)?phone(?: number| no)?|mobile(?: number| no)?|cell(?: phone)?|contact (?:number|no)|whatsapp(?: number)?"),
    ("birthday", "Date of birth", r"date of birth|birth ?da(?:y|te)|dob"),
    ("postcode", "Postcode", r"post(?:al)? ?code|zip(?: code)?|pin ?code"),
    ("city", "City", r"city|town"),
    ("state", "State", r"state|province|county|region"),
    ("country", "Country", r"country(?: of residence)?|nation"),
    ("address", "Street address", r"(?:street |home |postal |mailing |residential )?address(?: line)?(?: 1| one)?|street"),
    ("school", "School or college", r"school(?: name)?|college(?: name)?|university(?: name)?|institut(?:e|ion)(?: name)?"),
    ("name", "Full name", r"(?:your |full |student |candidate |applicant |contact )?name"),
]
_SOMEONE = re.compile(r"father|mother|parent|guardian|emergency|friend|spouse|nominee|referr?er|manager|teacher", re.I)
TITLES = {k: t for k, t, _ in DETAILS}
_NOT_YOU = re.compile(r"\b(?:user ?name|company|father|mother|parent|guardian|emergency|friend|spouse|nominee|referr?er|manager|teacher|event|file|project|product|"
                      r"domain|host|line 2|line two|2nd|alternate|secondary)\b", re.I)


def detail_for(label: str) -> Optional[str]:
    """The detail a box asks for, or None if it isn't clearly one of yours."""
    t = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", label)
    t = re.sub(r"\s+", " ", re.sub(r"\([^)]*\)|\b(?:required|optional|enter|please|here|your)\b|[^\w ]+|_", " ", t.lower())).strip()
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

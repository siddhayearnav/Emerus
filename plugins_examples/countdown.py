"""Example Emerus plugin: days until a date, and a quick water-break reminder.

Shows the two ctx helpers most plugins need: ctx.now() and ctx.add_reminder().
"""

import re
from datetime import date

NAME = "Countdown"
DESCRIPTION = "Say “how many days until December 25” or “water break”."
PHRASES = [
    r"how many days (?:until|till|to) (?P<month>[a-z]+) (?P<day>\d{1,2})",
    r"^water break$",
]

MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august",
          "september", "october", "november", "december"]


def handle(text, match, ctx):
    if "water" in text.lower():
        desc = ctx.add_reminder("drink some water", 45)
        return f"Okay. I'll remind you to {desc}."
    month = match.group("month").lower()
    names = [m for m in MONTHS if m.startswith(month[:3])]
    if not names:
        return "I didn't catch the month."
    today = ctx.now().date()
    try:
        target = date(today.year, MONTHS.index(names[0]) + 1, int(match.group("day")))
    except ValueError:
        return "That date doesn't exist."
    if target < today:
        target = target.replace(year=today.year + 1)
    days = (target - today).days
    return "That's today." if days == 0 else f"{days} day{'s' if days != 1 else ''} until {names[0].capitalize()} {target.day}."

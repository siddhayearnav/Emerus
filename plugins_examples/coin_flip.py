"""Example Emerus plugin: flip a coin or roll dice.

Copy this file into your Emerus plugins folder (Features > Plugins > Add example
plugins), then approve it there.
"""

import random

NAME = "Coin flip and dice"
DESCRIPTION = "Say “flip a coin” or “roll a die” / “roll two dice”."
PHRASES = [
    r"\b(?:flip|toss) a coin\b|\bheads or tails\b",
    r"\broll (?:a |one |(?P<n>two|three|\d) )?(?:die|dice)\b",
]

WORDS = {"two": 2, "three": 3}


def handle(text, match, ctx):
    if "coin" in text.lower() or "heads" in text.lower():
        return random.choice(["Heads.", "Tails."])
    n = match.groupdict().get("n")
    count = WORDS.get(n, int(n) if n and n.isdigit() else 1)
    count = max(1, min(count, 6))
    rolls = [random.randint(1, 6) for _ in range(count)]
    if count == 1:
        return f"You rolled a {rolls[0]}."
    return f"You rolled {', '.join(map(str, rolls))}. That's {sum(rolls)} in total."

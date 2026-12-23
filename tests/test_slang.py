"""Casual ways to ask (slang.txt), spoken email addresses (spoken_addresses.txt), and what the speech model made of them."""
from pathlib import Path

import pytest

from emerus.assistant.people import People
from emerus.assistant.understand import Understanding
from emerus.compose import address, talk
from test_misheard import APPS, does, eng, shared  # noqa: F401
from test_wordings import understood

HERE = Path(__file__).parent


def read(name):
    return [x for x in (HERE / name).read_text(encoding="utf-8").splitlines() if x]


def test_every_casual_way_to_ask():
    want, wrong = "", []
    for line in read("slang.txt"):
        if line.startswith("# "):
            want = line[2:]
            continue
        got = understood(line)
        if not got or got[-1].action != want:
            wrong.append((want, line, got))
    assert not wrong


@pytest.mark.parametrize("said, who, text", [
    ("yo hit up maya on whatsapp", "maya", ""), ("text maya that I'm running late", "maya", "I'm running late"), ("lemme text maya real quick", "maya", ""),
    ("tell maya on whatsapp that I'm coming", "maya", "I'm coming"), ("send hi to maya on whatsapp", "maya", "hi"), ("send a whatsapp message", "", ""),
    ("let maya know I'm late on whatsapp", "maya", "I'm late")])
def test_a_message_keeps_who_and_what(eng, said, who, text):
    args = does(eng, said).args
    assert (args["who"], args["text"]) == (who, text)


@pytest.mark.parametrize("said, to, body", [
    ("gotta email maya", ["maya"], ""), ("send out an email to maya", ["maya"], ""), ("mail maya that I'm late", ["maya"], "I'm late"), ("can you email maya for me", ["maya"], "")])
def test_an_email_keeps_who_and_what(eng, said, to, body):
    got = talk.mail(does(eng, said).args["said"])
    assert (got.to, got.body) == (to, body)


@pytest.mark.parametrize("said, action, args", [
    ("lemme get chrome open", "open_app", {"name": "chrome"}), ("hop off chrome", "close_app", {"name": "chrome"}), ("find me the song starboy", "music_play", {"query": "starboy"}),
    ("search the web for pizza near me", "site_search", {"site": "google", "query": "pizza near me"}), ("search up how to tie a tie", "site_search", {"site": "google", "query": "how to tie a tie"}),
    ("yt search lofi", "site_search", {"site": "youtube", "query": "lofi"}), ("throw on a 10 minute timer", "create_reminder", {"text": "Alarm: timer", "when_text": "in 10 minutes"}),
    ("i have a physics test on friday", "add_deadline", {"title": "physics test"})])
def test_it_keeps_your_words(eng, said, action, args):
    got = does(eng, said)
    assert got.action == action and args.items() <= got.args.items(), got


@pytest.mark.parametrize("said, text", [
    ("remind me to text maya at 5 pm", "text maya"), ("remind me at 5 pm to hit up maya", "hit up maya"), ("remind me to google how to tie a tie at 5 pm", "google how to tie a tie"),
    ("remind me to call the gang at 5 pm", "call the gang"), ("remind me at 5 pm to email my sir", "email my sir"), ("remind me to turn of the stove at 5 pm", "turn of the stove")])
def test_a_reminder_is_left_alone(eng, said, text):
    got = does(eng, said)
    assert got.action == "create_reminder" and got.args["text"] == text


@pytest.mark.parametrize("heard, meant", [
    ("turn of lock in mode", "unlock"), ("play lock in music for studying", "play lofi music for studying"), ("YouTube, lock in.", "search youtube for lofi"),
    ("search for Spotify for Starboy", "search spotify for Starboy"), ("choose a message to Maya", "shoot a message to Maya"), ("bring me at 5 p.m. to call Mom", "ping me at 5 p.m. to call Mom"),
    ("at the deadline physics Friday", "add a deadline physics friday"), ("what alums do I have", "what alarms do I have"), ("drop Maya and email", "drop Maya an email"),
    ("unused notifications", "unmute notifications"), ("Hey Emerus, you open Chrome", "open Chrome"), ("Hey Emerus, your message Maya that I'm late", "message Maya that I'm late")])
def test_misheard(eng, heard, meant):
    a, b = does(eng, heard), does(eng, meant)
    assert a.action == b.action != "none" and {k: str(v).lower() for k, v in a.args.items()} == {k: str(v).lower() for k, v in b.args.items()}


@pytest.mark.parametrize("said", ["hit up the gym", "bet he won't come", "text book", "message received", "youtube is fun", "mail came today", "time to eat", "tell mom i'm coming home"])
def test_talk_to_someone_else_needs_the_wake_word(eng, said):
    assert not eng.is_request(said)


@pytest.fixture(scope="module")
def names():
    return People()


@pytest.mark.parametrize("line", read("spoken_addresses.txt"))
def test_spoken_addresses(names, line):
    want, said = line.split("|")
    assert (address.heard(said, names) or "-") == want


@pytest.mark.parametrize("heard, want", [
    ("nihasherma99@gmail.com", "nehasharma99@gmail.com"), ("m a y r a o at gmail dot com", "mayrao@gmail.com"), ("infodesk at gmail.com", "infodesk@gmail.com"),
    ("Neha Sharma at the rategmail.com", "nehasharma@gmail.com"), ("Rohan at female.com", "rohan@gmail.com"), ("rohan@email.com", "rohan@email.com")])
def test_names_in_an_address(names, heard, want):
    assert address.heard(heard, names) == want


def test_what_you_type_is_never_changed():
    assert address.parse("nihasherma@female.com") == "nihasherma@female.com"

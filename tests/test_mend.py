"""Tripping over your words: "set an alarm for 7, no wait, 8 am", "um open open Chrome", "off the music"."""

from datetime import datetime, timedelta

import pytest

from emerus.assistant.engine import Engine
from emerus.assistant.understand import Understanding
from emerus.storage.db import Database
from emerus.storage.settings import DEFAULTS

NOW = datetime(2026, 12, 23, 15, 0).astimezone()  # Wednesday
APPS = ["Spotify", "Chrome", "WhatsApp", "Discord"]


@pytest.fixture(scope="module")
def shared():
    return Understanding()


@pytest.fixture
def eng(tmp_path, shared):
    s = {**DEFAULTS, **{k: True for k in DEFAULTS if k.startswith("feature_")}, "feature_calendar": False}
    clock = [NOW]
    e = Engine(Database(tmp_path / "m.db"), setting=s.get, set_setting=s.__setitem__, clock=lambda: clock[0], understanding=shared)
    e.now = clock
    return e


def does(e, text):
    i = e._understand(e.understanding.fix_transcript("Hey Emerus, " + text, APPS))
    return [(x.action, {k: v.lower() if isinstance(v, str) else v for k, v in x.args.items()}) for x in i.args.get("_steps", [i])]


SLIPS = """
set an alarm for 7, no wait, 8 am | set an alarm for 8 am
set an alarm for 7 am, I mean 7 pm | set an alarm for 7 pm
set an alarm for 6 am no 6:30 am | set an alarm for 6:30 am
set an alarm for 7 am, sorry, 8 am | set an alarm for 8 am
set an alarm for 7 am actually make it 8 am | set an alarm for 8 am
set a timer for 10 minutes, no, 15 minutes | set a timer for 15 minutes
set a timer for 10, no 15 minutes | set a timer for 15 minutes
remind me to call mom at 5, sorry, 6 pm | remind me to call mom at 6 pm
remind me to call mom tomorrow at 5 pm, no, at 6 pm | remind me to call mom tomorrow at 6 pm
remind me tomorrow, no, on Friday to call mom | remind me on Friday to call mom
remind me to call dad, I mean mom, at 5 pm | remind me to call mom at 5 pm
open Chrome, no, open Spotify | open Spotify
open Chrome, I mean Spotify | open Spotify
open Chrome, no wait, Discord | open Discord
open Chrome sorry I meant WhatsApp | open WhatsApp
close Chrome, no, close Discord | close Discord
play Drake, no, play Coldplay | play Coldplay
play Drake, actually play Coldplay | play Coldplay
play Drake, I mean Coldplay | play Coldplay
lock in for 30 minutes, no, 45 minutes | lock in for 45 minutes
lock in for 1 hour, I mean 2 hours | lock in for 2 hours
turn the volume up, no, down | turn the volume down
volume up I mean down | volume down
message Rohan, no, Aditya | message Aditya
message Rohan, I mean Aditya, on WhatsApp | message Aditya on WhatsApp
text Rohan sorry text Aditya saying hi | text Aditya saying hi
add a deadline for physics on Thursday, no, Friday | add a deadline for physics on Friday
my physics assignment is due Thursday, I mean Friday | my physics assignment is due Friday
what's on my calendar today, I mean tomorrow | what's on my calendar tomorrow
move it to 6 pm, no, 7 pm | move it to 7 pm
um open um Chrome | open Chrome
uh set an alarm for uh 7 am | set an alarm for 7 am
set an uh alarm for 7 am | set an alarm for 7 am
remind me to um call mom at like 5 pm | remind me to call mom at 5 pm
open open Chrome | open Chrome
open the open Chrome | open Chrome
set a set a timer for 5 minutes | set a timer for 5 minutes
set a timer for for 5 minutes | set a timer for 5 minutes
remind me remind me to call mom at 5 pm | remind me to call mom at 5 pm
play play Drake | play Drake
can you can you open Chrome | open Chrome
I want you to open Chrome | open Chrome
set a timer for 7 am | set an alarm for 7 am
set a timer at 7 pm | set an alarm for 7 pm
set a reminder for 7 am | reminder for 7 am
remind me an alarm at 7 am | set an alarm for 7 am
put an alarm for 7 am | set an alarm for 7 am
keep an alarm for 7 am | set an alarm for 7 am
make an alarm for 7 am | set an alarm for 7 am
make a timer for 5 minutes | set a timer for 5 minutes
keep a reminder for 5 pm to call mom | remind me to call mom at 5 pm
put a timer of 5 minutes | set a timer for 5 minutes
wake me at 6 am | wake me up at 6 am
remember me to call mom at 5 pm | remind me to call mom at 5 pm
remind to call mom at 5 pm | remind me to call mom at 5 pm
reminder me to call mom at 5 pm | remind me to call mom at 5 pm
open the Chrome | open Chrome
on Chrome | open Chrome
start Chrome | open Chrome
off Chrome | close Chrome
cut Chrome | close Chrome
switch off the music | stop the music
off the music | stop the music
on the music | resume the music
increase volume | turn the volume up
increase the sound | turn the volume up
decrease the sound | turn the volume down
make the volume less | turn the volume down
volume increase | turn the volume up
volume decrease | turn the volume down
raise volume | turn the volume up
low the volume | turn the volume down
change song | next song
change the music | next song
next music | next song
forward the song | next song
back song | previous song
last song | previous song
put next song | next song
lock out | unlock
lock off | unlock
locking | lock in
start locking in | lock in
unlock in | unlock
lock me in | lock in
unlock the lock in | unlock
do not disturb off | turn off do not disturb
don't disturb | do not disturb
no disturb | do not disturb
do not disturbed | do not disturb
stop don't disturb | turn off do not disturb
start dictating | start dictation
open dictation | open dictation pad
dictate | start dictation
open the notepad dictation | open dictation pad
screenshot take | take a screenshot
take screen shot | take a screenshot
take a screen | take a screenshot
capture screenshot | take a screenshot
start screen recording | record my screen
screen record | record my screen
stop screen recording | stop recording
off the recording | stop recording
do a mail to Rohan | send an email to Rohan
send WhatsApp to Rohan | send a message to Rohan on WhatsApp
do a WhatsApp to Rohan | send a message to Rohan on WhatsApp
WhatsApp Rohan | message Rohan on WhatsApp
message to Rohan | message Rohan
put a message to Rohan | message Rohan
tell to Rohan that I am late on WhatsApp | tell Rohan that I am late on WhatsApp
cancel my alarm of 7 am | delete the 7 am alarm
remove alarm | cancel the alarm
off the alarm | cancel the alarm
alarm off | cancel the alarm
stop the alarm | cancel the alarm
show me the reminder | show my reminders
tell my reminders | show my reminders
what is the time now | what time is it
time | what time is it
tell time | what time is it
date today | what's the date today
which day today | what's the date today
what is today date | what's the date today
"""


@pytest.mark.parametrize("line", SLIPS.strip().split("\n"))
def test_slips(eng, line):
    said, meant = (x.strip() for x in line.split("|"))
    assert does(eng, said) == does(eng, meant)


@pytest.mark.parametrize("text", [
    "remind me to say no to Rohan at 5 pm", "remind me to tell mom sorry at 5 pm", "remind me to buy milk, no sugar, at 5 pm",
    "remind me at 7 that there's no 8 am class", "remind me to make it to class at 9 am", "remind me that I mean business at 5 pm",
    "remind me to go to to do meeting at 5 pm", "add a deadline for the no plastic campaign on Friday",
    "play No Wait", "play Sorry", "play Sorry by Justin Bieber", "play I Mean It", "play No Lie by Sean Paul", "play Oh No", "play Wait a Minute",
    "play Bye Bye Bye", "play Oops I Did It Again", "play No No No", "play Uh Huh", "play 7 Years", "open Spotify and play Sorry",
    "text Maya saying no wait for me at 5", "text Maya saying sorry I'm late, I mean really late", "message Rohan saying um I don't know",
    "type hello no wait type hi", "type um okay", "send an email to Rohan saying I will come at 5, no, 6",
    "search YouTube for sorry not sorry", "google what does no wait mean", "find the file from Monday, not the Tuesday one",
    "set an alarm for 7 am, then open Chrome", "lock in for 30 minutes and play lofi", "no thanks", "actually no",
])
def test_your_own_words_stay(shared, text):
    assert shared.fix_transcript("Hey Emerus, " + text, APPS) == "Hey Emerus, " + text


@pytest.mark.parametrize("fix", ["no, 8 pm", "no wait, 8 pm", "I mean 8 pm", "sorry, 8 pm", "oh sorry I meant 8 pm", "no, make it 8 pm"])
def test_the_time_right_after(eng, fix):
    eng.handle("remind me to call mom at 7 pm")
    assert eng.is_request(fix)
    eng.handle(fix)
    (r,) = eng.db.pending_reminders()
    assert (r.text, r.due_at.hour) == ("call mom", 20)


def test_a_timer_right_after(eng):
    eng.handle("set a timer for 10 minutes")
    eng.handle("no, 15 minutes")
    (r,) = eng.db.pending_reminders()
    assert r.due_at - NOW == timedelta(minutes=15)


def test_the_app_right_after(eng, monkeypatch):
    opened = []
    monkeypatch.setattr(eng, "_do_open_app", lambda i, n: opened.append(i.args["name"]) or eng._do_get_time(i, n))
    eng.handle("open Chrome")
    eng.handle("no, I meant Discord")
    assert opened == ["Chrome", "Discord"]


def test_too_late_or_about_something_else(eng):
    eng.handle("remind me to call mom at 7 pm")
    eng.now[0] = NOW + timedelta(minutes=2)
    assert eng._after_all("no, 8 pm", eng._before) is None
    eng.handle("what time is it")
    assert eng._after_all("no, 8 pm", eng._before) is None


@pytest.mark.parametrize("text", ["set an alarm for 7, no wait", "open Chrome, I mean"])
def test_waits_for_the_rest(eng, text):
    assert eng.sounds_finished(text) is False

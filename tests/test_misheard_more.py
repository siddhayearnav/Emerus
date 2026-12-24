"""More commands the way the speech model wrote them, in four computer voices, quiet and noisy."""

import pytest

from test_mend import does, eng, shared  # noqa: F401 - fixtures

HEARD = """
along at 9 PM | alarm at 9 PM
Alan at 9 PM | alarm at 9 PM
Alon for 10-30 PM | alarm for 10:30 PM
set an alarm for 6 AM. Sorry. 6 30 AM | set an alarm for 6:30 AM
start Uttam for 45 seconds | start a timer for 45 seconds
time off for 15 minutes | set a timer for 15 minutes
set an alarm for 7 PM in the morning | set an alarm for 7 in the morning
reminder for 4 PM. Jim | reminder for 4 PM, gym
at the deadline, English essay, due next Thursday | add a deadline, English essay, due next Thursday
other deadline English essay. Do next Thursday | add a deadline for English essay due next Thursday
my maths assignment is Dewan Monday at 5 PM | my maths assignment is due Monday at 5 PM
what's 2 tomorrow | what's due tomorrow
any deadline to move | any deadlines tomorrow
do I have to be reminded | do I have any reminders
news is for 10 minutes | snooze it for 10 minutes
news | snooze
close this time | close this tab
open a new time | open a new tab
go down | scroll down
close to the bottom | scroll to the bottom
fill in this bone | fill in this form
fill this bond with my info | fill this form with my info
make a routine gold study time that locks in for 30 minutes | make a routine called study time that locks in for 30 minutes
use the volume | mute the volume
play my light songs | play my liked songs
play some Loffee | play some lofi
record my stream with audio | record my screen with audio
we start the song | restart the song
hit the song | skip this song
drop the music | stop the music
talk to the Pomodoro | stop the pomodoro
start a pamudero for 15 minutes | start a pomodoro for 15 minutes
start up a motor row for 50 minutes | start a pomodoro for 50 minutes
start a 25 minute per moodyro | start a 25 minute pomodoro
get the break | skip the break
stop locking | stop lock in
lock in for 2 times | lock in for 2 hours
start vocal mode | start focus mode
do not get there for 1 hour | do not disturb for 1 hour
what an awesome set | what alarms are set
watch my calendar tomorrow | what's on my calendar tomorrow
sort my downbeat | sort my downloads
undo the moon | undo the move
close drone | close Chrome
close to Spotify | close Spotify
open this gold | open Discord
open note pad | open Notepad
open via the Explorer | open file explorer
open dictation plan | open dictation pad
quick Spotify | quit Spotify
wait for 2 Chrome | switch to Chrome
switch the chrome | switch to Chrome
"""


@pytest.mark.parametrize("line", HEARD.strip().split("\n"))
def test_heard(eng, line):  # noqa: F811
    heard, meant = (x.strip() for x in line.split("|"))
    assert does(eng, heard) == does(eng, meant)


def test_one_wrong_word_is_asked_about(shared):  # noqa: F811
    assert shared.might_mean("turn the volume cup") == "turn the volume up"
    assert shared.might_mean("turn off the fan") != "turn off the song"


def test_and_focus_mode_ends_it_only_while_locked_in(shared, monkeypatch):  # noqa: F811
    assert shared.fix_transcript("Hey Emerus, and focus mode.") == "Hey Emerus, and focus mode."
    monkeypatch.setattr(shared, "locked_in", lambda: True)
    assert shared.plan(shared.fix_transcript("Hey Emerus, and focus mode."))[0].action == "lockin_off"


@pytest.mark.parametrize("text", ["open the door", "Jim called me at 4 pm", "remind me to call Jim at 4 pm", "play Laufey", "play Light", "open settings", "play the news"])
def test_left_alone(shared, text):  # noqa: F811
    assert shared.fix_transcript("Hey Emerus, " + text) == "Hey Emerus, " + text

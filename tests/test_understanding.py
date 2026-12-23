"""Phrases here are NOT in phrases.json: they check that Emerus generalises instead of memorising."""

import json

import numpy as np
import pytest

from emerus.assistant import rules
from emerus.assistant.engine import Engine
from emerus.assistant.understand import ACT_AT, ASK_AT, PHRASES_FILE, Understanding
from emerus.audio.wakephrase import match_wake
from emerus.music import spotify as sp
from emerus.storage.db import Database

U = Understanding()

HELD_OUT = {
    "music_pause": ["pause it for a minute", "could you pause the track", "pause that song please"],
    "music_resume": ["start the song again", "continue the music please", "unpause it"],
    "music_stop": ["shut off the music", "turn this music off", "stop the song now"],
    "music_next": ["play the next track", "skip to the next one", "i hate this song skip it", "next one please"],
    "music_volume:up": ["turn the volume up a bit", "make the music louder", "volume higher"],
    "music_volume:down": ["it's way too loud", "make it a little quieter", "turn the music down a bit"],
    "get_time": ["can you tell me what time it is", "what's the current time"],
    "help": ["what kind of stuff can you do", "tell me what you can do"],
    "daily_brief": ["what does my day look like", "what's going on today", "give me the rundown for today"],
    "list_reminders": ["read me my reminders", "do i have reminders"],
    "list_deadlines": ["which assignments are due soon", "what do i need to submit this week"],
    "lockin_on": ["i need to lock in", "help me concentrate", "turn on focus mode"],
    "lockin_off": ["i'm done studying", "turn focus mode off"],
    "dnd_on": ["silence my notifications", "please don't disturb me"],
    "dnd_off": ["turn my notifications back on", "turn do not disturb off"],
    "start_dictation": ["write down what i say", "take some notes"],
    "pause_listening": ["turn the microphone off", "stop listening to me"],
}
NOT_FOR_EMERUS = [
    "what's the weather like tomorrow", "who won the world cup", "how far is the moon", "text my brother i'm outside",
    "order some food", "is it going to rain", "what's the square root of nine", "i think he already left",
    "she told me about it yesterday", "delete everything on my computer", "shut down my laptop", "can dogs eat chocolate",
    "i'll be there in ten minutes", "that was a good movie", "what's your favourite colour", "email my teacher",
    "how do you make pancakes", "we should go out tonight", "translate this into french", "turn the lights off",
]


def understood(text):
    steps = U.plan(text) or U.tail_command(text)
    better = U.better_than_open(steps, text, ["Spotify"])
    if better:
        return better
    if steps:
        a = steps[0]
        return a.action + (":" + a.args["direction"] if a.action == "music_volume" else ""), 1.0
    return U.guess(text)


def test_held_out_phrases():
    total = wrong = right = 0
    misses = []
    for want, texts in HELD_OUT.items():
        for t in texts:
            total += 1
            got, p = understood(t)
            if got == want and p >= ACT_AT:
                right += 1
            elif got != want and p >= ACT_AT and got:
                wrong += 1
                misses.append(("WRONG", t, got, round(p, 2)))
            else:
                misses.append(("unsure", t, got, round(p, 2)))
    print(f"\n{right}/{total} right, {wrong} wrong", misses)
    assert wrong <= 1
    assert right >= 0.8 * total


def test_other_talk_does_nothing():
    acted = [(t, understood(t)) for t in NOT_FOR_EMERUS if understood(t)[0] and understood(t)[1] >= ACT_AT]
    asked = [t for t in NOT_FOR_EMERUS if understood(t)[0] and ASK_AT <= understood(t)[1] < ACT_AT]
    print("acted", acted, "asked", asked)
    assert not acted
    assert len(asked) <= 2


# The second check set. Its misses showed which kinds of examples were missing.
FINAL = {
    "music_pause": ["pause the tune", "can we pause this for a moment"],
    "music_resume": ["resume playback", "let the music continue"],
    "music_stop": ["please stop the music now", "turn off this song"],
    "music_next": ["go to the next song", "i'm tired of this song play another one", "skip the track"],
    "music_volume:up": ["can you turn the sound up", "raise the music volume"],
    "music_volume:down": ["the music is too loud", "lower the sound"],
    "get_time": ["do you know what time it is", "time check"],
    "daily_brief": ["what do i have today", "tell me about my day"],
    "list_reminders": ["tell me my reminders", "are there any reminders"],
    "list_deadlines": ["do i have homework due", "what is due soon"],
    "lockin_on": ["i want to focus now", "let's lock in"],
    "lockin_off": ["stop focus mode", "i finished my work"],
    "dnd_on": ["no notifications for now", "silence everything"],
    "start_dictation": ["let me dictate something", "write a note"],
    "pause_listening": ["turn your mic off", "stop listening for now"],
}
FINAL_OTHER = ["what's the tallest building in the world", "did you finish your homework", "i left my keys in the car",
               "how much is a new phone", "my sister is coming over", "is the shop open on sunday", "tell mom i love her",
               "what's the best pizza place", "remember when we went to goa", "the food was too spicy", "install chrome",
               "who sings this song", "that song was great", "we have an exam next month"]


# Written last, after all examples and settings were fixed. Don't tune against it.
FRESH = {
    "music_pause": ["pause my music", "pause this one for a second"],
    "music_resume": ["okay continue the music", "resume my song"],
    "music_stop": ["stop this song", "music off"],
    "music_next": ["skip that track", "can we hear the next song"],
    "music_volume:up": ["increase the sound", "turn it up a little bit"],
    "music_volume:down": ["it's too loud turn it down", "drop the volume"],
    "get_time": ["what's the time right now", "tell me what the time is"],
    "daily_brief": ["what's my plan today", "give me a summary of my day"],
    "list_reminders": ["read out my reminders", "what are my reminders"],
    "list_deadlines": ["what assignments do i have due", "tell me my deadlines"],
    "lockin_on": ["i need to study", "start focusing"],
    "lockin_off": ["turn off lock in", "i'm done with my homework"],
    "dnd_on": ["mute all notifications", "stop bothering me"],
    "start_dictation": ["note something down", "start taking notes"],
    "pause_listening": ["mute your microphone", "please stop listening"],
}
FRESH_OTHER = ["where did i park the car", "what's the exchange rate for dollars", "he is studying in delhi",
               "is the library open right now", "my phone is dead", "what year did the war end", "can you order a cab",
               "she plays the guitar really well", "write me a poem", "how many days until new year",
               "the volume of a sphere", "i finished the book", "turn off the oven", "what's her name"]


def test_fresh_check():
    res = [(want, t, *understood(t)) for want, ts in FRESH.items() for t in ts]
    right = [r for r in res if r[0] == r[2] and r[3] >= ACT_AT]
    asks = [r for r in res if r[0] == r[2] and ASK_AT <= r[3] < ACT_AT]
    wrong = [r for r in res if r[0] != r[2] and r[2] and r[3] >= ACT_AT]
    acted = [(t, understood(t)) for t in FRESH_OTHER if understood(t)[0] and understood(t)[1] >= ACT_AT]
    print(f"\nFRESH {len(right)}/{len(res)} right, {len(asks)} would ask, wrong {wrong}, "
          f"rest {[r for r in res if r not in right + wrong + asks]}, other talk acted on: {acted}")
    assert len(right) >= 0.7 * len(res) and len(wrong) <= 2 and len(acted) <= 1


def test_final_check():
    res = [(want, t, *understood(t)) for want, ts in FINAL.items() for t in ts]
    right = [r for r in res if r[0] == r[2] and r[3] >= ACT_AT]
    wrong = [r for r in res if r[0] != r[2] and r[2] and r[3] >= ACT_AT]
    acted = [(t, understood(t)) for t in FINAL_OTHER if understood(t)[0] and understood(t)[1] >= ACT_AT]
    asked = [(t, understood(t)) for t in FINAL_OTHER if understood(t)[0] and ASK_AT <= understood(t)[1] < ACT_AT]
    print(f"\nFINAL {len(right)}/{len(res)} right, wrong {wrong}, not sure {[r for r in res if r not in right + wrong]}, "
          f"other talk: acted {acted}, asked {asked}")
    assert len(right) >= 0.75 * len(res) and len(wrong) <= 1 and len(acted) <= 1


def test_held_out_phrases_are_not_training_examples():
    ex = {e for v in json.loads(PHRASES_FILE.read_text(encoding="utf-8"))["examples"].values() for e in v}
    assert not ex & ({t for d in (HELD_OUT, FINAL, FRESH) for v in d.values() for t in v} | set(NOT_FOR_EMERUS))


def acts(text, names=("Spotify",)):
    return [(i.action, {k: v for k, v in i.args.items()}) for i in U.plan(U.fix_transcript(text, names))]


SPOT = lambda q: [("music_play", {"query": q, "service": "spotify"})]  # noqa: E731


@pytest.mark.parametrize("text,want", [
    ("Open Spotify and play Blinding Lights.", SPOT("Blinding Lights")),
    ("Open Spotify, play Starboy.", SPOT("Starboy")),
    ("Open Spotify. Play Starboy.", SPOT("Starboy")),
    ("open spotify play starboy", SPOT("starboy")),
    ("Launch Spotify and then put on some Drake", SPOT("Drake")),
    ("Play Blinding Lights on Spotify", SPOT("Blinding Lights")),
    ("Can you put on some Drake on Spotify?", SPOT("Drake")),
    ("um can you just open spotify and play the song Yellow by Coldplay for me", SPOT("Yellow by Coldplay")),
    ("I want to listen to Kesariya by Arijit Singh on Spotify", SPOT("Kesariya by Arijit Singh")),
    ("search Spotify for lofi beats", SPOT("lofi beats")),
    ("open Spotify and search for lofi beats", SPOT("lofi beats")),
    ("play some music on Spotify", SPOT("music")),
    ("Open Spotify and play Rock and Roll", SPOT("Rock and Roll")),
    ("open spotify", [("open_app", {"name": "spotify"})]),
    ("Open sport event", [("open_app", {"name": "Spotify"})]),
    ("Open Sportify and play Starboy", SPOT("Starboy")),
    ("Can you open sport event and play Starboy?", SPOT("Starboy")),
    ("Play Starboy on sport event.", SPOT("Starboy")),
    ("Hey Emerus, open spot fine.", [("open_app", {"name": "Spotify"})]),
])
def test_spotify_requests(text, want):
    assert acts(text) == want


@pytest.mark.parametrize("text,want", [
    ("play Hide and Seek", [("music_play", {"query": "Hide and Seek"})]),
    ("play Drive and open your eyes", [("music_play", {"query": "Drive and open your eyes"})]),
    ("play stop and stare", [("music_play", {"query": "stop and stare"})]),
    ("put Drake on", [("music_play", {"query": "Drake"})]),
    ("play lofi and lock in for 50 minutes", [("music_play", {"query": "lofi"}), ("lockin_on", {"minutes": 50})]),
    ("lock in for an hour, turn on do not disturb and play lofi",
     [("lockin_on", {"minutes": 60}), ("dnd_on", {}), ("music_play", {"query": "lofi"})]),
    ("remind me to buy milk and play chess", [("create_reminder", {"text": "buy milk and play chess"})]),
    ("set an alarm for 7 am and play some music",
     [("create_reminder", {"text": "Alarm", "when_text": "at 7 am"}), ("music_play", {"query": "music"})]),
    ("Set an alarm for 6.30am.", [("create_reminder", {"text": "Alarm", "when_text": "at 6:30 am"})]),
    ("set a timer for 10 minutes", [("create_reminder", {"text": "Alarm: timer", "when_text": "in 10 minutes"})]),
])
def test_plans(text, want):
    assert acts(text) == want


def test_real_sport_event_is_left_alone():
    for t in ("Remind me about the sport event tomorrow at 5 PM", "find my notes about the sport event",
              "remind me to put a notice on the sport event"):
        assert U.fix_transcript(t, ["Spotify"]) == t
    assert "Spot" in U.fix_transcript("open Spot", ["Spot"]) and "Spotify" not in U.fix_transcript("open Spot", ["Spot"])


def test_lead_in_before_a_command():
    assert U.tail_command("I'm so bored, play some Drake")[0].args == {"query": "Drake"}
    assert U.tail_command("she said don't play that") == []
    assert U.tail_command("my brother wants to play chess") == []


def test_wake_phrase_keeps_times_and_commas():
    assert match_wake("Hey Emerus, set an alarm for 6:30 AM.") == "set an alarm for 6:30 AM"
    assert match_wake("Hey, Amorous, open Spotify and play Starboy.") == "open Spotify and play Starboy"
    assert match_wake("Hey Emerus.") == ""
    assert match_wake("we were talking about homework") is None


def test_own_commands_file(tmp_path):
    f = tmp_path / "my_commands.json"
    f.write_text(json.dumps({"commands": [{"say": ["gym time"], "do": "open spotify and play workout mix"}],
                             "heard_as": {"kesariya": ["case area"]}}))
    u = Understanding(user_file=f)
    assert u.own_command("Gym time!") == "open spotify and play workout mix"
    assert u.fix_transcript("play case area") == "play Kesariya"
    f.write_text("{broken")
    import os
    os.utime(f, (1, 1))
    assert u.own_command("gym time") is None  # a typo in the file doesn't break Emerus


class Desk:
    """A pretend Windows desktop with Spotify."""

    def __init__(self, title="Spotify Premium", installed=True, front=True, plays=True, song="The Weeknd - Starboy"):
        self.title, self.installed, self.front, self.plays, self.song = title, installed, front, plays, song
        self.log = []

    def open_uri(self, uri):
        if not self.installed:
            raise OSError("no handler")
        self.log.append(uri)

    def spotify_window(self):
        return (1, self.title, True) if self.title else None

    def play_buttons(self, hwnd):
        return None  # can't be read, so the keyboard is used

    def in_front(self):
        return self.front

    def focus(self, hwnd):
        self.log.append("focus")

    def keys(self, *vks):
        self.log.append(vks)
        if vks == (sp.VK_SHIFT, sp.VK_ENTER) and self.plays:
            self.title = self.song

    def type_text(self, t):
        self.log.append(t)

    def media(self, hwnd, cmd):
        self.log.append(("media", cmd))
        self.title = "Spotify Premium" if " - " in self.title else self.song


def engine(tmp_path, desk, **settings):
    t = [0.0]

    def sleep(s):
        t[0] += s

    return Engine(Database(tmp_path / "e.db"), setting=settings.get,
                  spotify=sp.Spotify(desk, sleep=sleep, clock=lambda: t[0]))


def test_open_spotify_and_play_a_song(tmp_path):
    d = Desk()
    r = engine(tmp_path, d).handle("Open sport event and play Starboy")
    assert r.text == "Playing Starboy by The Weeknd on Spotify."
    assert d.log[0] == "spotify:search:Starboy" and "".join(x for x in d.log[1:] if isinstance(x, str)) == "Starboy"


def test_never_types_into_another_window(tmp_path):
    d = Desk(front=False)
    r = engine(tmp_path, d).handle("play Starboy on Spotify")
    assert "couldn't start it" in r.text
    assert not [x for x in d.log if isinstance(x, tuple) or x == "Starboy"]


def test_says_so_when_it_did_not_play(tmp_path):
    assert "couldn't start it" in engine(tmp_path, Desk(plays=False)).handle("play Starboy on Spotify").text
    assert "installed" in engine(tmp_path, Desk(installed=False)).handle("play Starboy on Spotify").text


def test_switch_and_lock_in_block_spotify(tmp_path):
    d = Desk()
    assert "turned off" in engine(tmp_path, d, feature_spotify=False).handle("play Starboy on Spotify").text
    assert "blocked" in engine(tmp_path, d, feature_lockin=True, lockin_until="on",
                               lockin_block_music=True).handle("play Starboy on Spotify").text
    assert d.log == []


def test_pause_and_next_reach_spotify(tmp_path):
    d = Desk(title="Coldplay - Yellow")
    e = engine(tmp_path, d)
    assert e.handle("pause the music").text == "Paused Spotify."
    assert e.handle("resume the music").text == "Resuming Spotify."


def test_question_in_the_middle_then_the_rest(tmp_path):
    e = engine(tmp_path, Desk())
    r = e.handle("Set an alarm for 7 and play Starboy on Spotify")
    assert r.expects_answer and "Playing" not in r.text
    r = e.handle("7 PM tomorrow")
    if r.expects_answer:
        r = e.handle("tomorrow")
    assert "Alarm set" in r.text and "Playing Starboy" in r.text


def test_unsure_asks_first(tmp_path):
    e = engine(tmp_path, Desk())
    e.understanding = Understanding()
    e.understanding.guess = lambda t: ("lockin_on", 0.45)
    r = e.handle("blah blah")
    assert r.expects_answer and "lock-in" in r.text
    assert not e.handle("no").expects_answer


def test_library_near_miss(tmp_path):
    from emerus.music.player import MusicLibrary
    (tmp_path / "Arijit Singh - Tum Hi Ho.mp3").touch()
    (tmp_path / "Coldplay - Yellow.mp3").touch()
    lib = MusicLibrary(tmp_path)
    lib.scan()
    assert [t.title for t in lib.search("Tom Hi Ho")] == ["Tum Hi Ho"]
    assert [t.title for t in lib.search("Yellow by Coldplay")] == ["Yellow"]
    assert lib.search("Blinding Lights") == []


def test_model_is_not_just_memorising():
    ex = U.base["examples"]
    hits = [U.model.guess(t)[0] == lb for lb, ts in ex.items() for t in ts]
    assert np.mean(hits) > 0.95  # not underfit; the held-out tests above check for overfit
    assert rules.loosen("can you play x please") == "play x"


@pytest.mark.skipif(__import__("sys").platform != "win32", reason="Windows only")
def test_windows_calls_load():
    """Only looks (window list, what's in front); sends no keys and starts nothing."""
    d = sp.WindowsDesktop()
    assert d.c.sizeof(d.INPUT) == 40
    assert d.spotify_window() is None or len(d.spotify_window()) == 3
    assert isinstance(d.in_front(), bool)

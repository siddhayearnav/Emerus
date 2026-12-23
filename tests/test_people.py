"""People's names: spelled the usual way or yours, without ordinary words turning into names."""

import time

import numpy as np
import pytest

from emerus.assistant import people
from emerus.assistant.engine import Engine, Pending
from emerus.assistant.people import People
from emerus.audio.stt import SpeechToText
from emerus.control import forms
from emerus.control import screen as s
from emerus.control.screen import Element
from emerus.storage.db import Database
from emerus.storage.settings import DEFAULTS

P = People()
WHOLE = {"I", "Set", "Rahul", "Priya", "Maria", "Arnold", "Chrome", "Remind", "Goa", "Kabul", "The", "Karen", "Netflix", "Patel"}  # words the speech model knows whole


def familiar(word):
    return word in WHOLE or word.islower()


@pytest.mark.parametrize("heard, right", [
    ("Wickram", "Vikram"), ("Agraval", "Agarwal"), ("Akulkarni", "Kulkarni"), ("Jatterjee", "Chatterjee"), ("Jadarv", "Jadhav"), ("Rutoja", "Rutuja"),
    ("Shraya", "Shreya"), ("Turesh", "Suresh"), ("Khadam", "Kadam"), ("Subramanyan", "Subramanian"), ("Dhilon", "Dhillon"), ("Moocherjee", "Mukherjee")])
def test_a_name_is_found_by_its_sound(heard, right):
    assert right in P.like(heard, 5, people.NEAR)


def test_only_odd_words_get_a_second_listen():
    assert P.maybe("I met Maria and Karen in Goa.", familiar) == (0, [])
    assert P.maybe("The meeting went well, so we walked home.", familiar) == (0, [])
    assert P.maybe("I met Rahul Patel.", familiar) == (0, [])  # right already
    at, names = P.maybe("I met Wickram today.", familiar)
    assert at == 6 and "Vikram" in names
    at, names = P.maybe("I met Priya Kabul.", familiar)  # an ordinary word, but right after a name
    assert at == 6 and "Kapoor" in names


@pytest.mark.parametrize("old, new, out", [
    ("I met Wickram Agraval, then left.", "I met Vikram Agarwal then we left.", "I met Vikram Agarwal, then left."),
    ("I met Rutu Jha Khadam.", "I met Rutuja Kadam.", "I met Rutuja Kadam."),
    ("Call Wickram's brother.", "Call Vikram's brother.", "Call Vikram's brother."),
    ("I met Priya Kabul.", "I met Priya Kapoor.", "I met Priya Kapoor."),
    ("The arena is noisy.", "Karina is noisy.", "The arena is noisy."),  # ordinary words stay
    ("Maria said so.", "Meera said so.", "Maria said so."),
    ("Zuckerberg spoke.", "Sagar Bhagat spoke.", "Zuckerberg spoke."),  # doesn't sound like it
    ("I met Wickram.", "I met Wickrum.", "I met Wickram."),  # not a name either
    ("Is Rahul ready?", "Is Rahul Reddy?", "Is Rahul ready?"),
    ("Kathmandu is far.", "Chandu is far.", "Kathmandu is far.")])
def test_only_names_come_through(old, new, out):
    assert P.merge(old, new, familiar) == out


@pytest.mark.parametrize("old, new", [
    ("I met Sachin Komble.", "I met Sachin Kamble."), ("Call Bizwas's office.", "Call Biswas's office."), ("Call Wignesh.", "Call Vignesh."),
    ("Maria and Karen met Arnold.", "Maria and Karen met Arnold."), ("Ariana likes Zuckerberg.", "Ariana likes Zuckerberg."), ("the komble is here", "the komble is here")])
def test_the_usual_spelling(old, new):
    assert P.respell(old, familiar) == new


def test_your_spelling_wins():
    mine = People()
    assert mine.yours("Call Mira.") == "Call Mira." and mine.hint() == ""
    mine.set_own(["Meera Shah"])
    assert mine.yours("Call Mira Shah, not Maria. Mira's here.") == "Call Meera Shah, not Maria. Meera's here."
    assert mine.yours("the mira is a star") == "the mira is a star"
    assert mine.hint() == "Hello, this is Meera Shah. Meera said yes."


def test_own_names_are_tidied():
    assert people.clean(["  Asha   Rao ", "asha rao", "", "x", 5, "<b>Om</b>", "N. T. D'Souza"]) == ["Asha Rao", "b Om b", "N. T. D'Souza"]
    assert people.clean("Asha") == [] and len(people.clean([f"Asha{'a' * i}" for i in range(80)])) == people.MAX_OWN


def test_looking_names_up_is_quick():
    P.like("Warmup", 5, .3)
    began = time.perf_counter()
    for w in ("Wickram", "Agraval", "Khadam", "Jatterjee"):
        P.like(w, 5, .3)
    assert time.perf_counter() - began < 0.2


# ------------------------------------------------------------ hints and forms
@pytest.fixture
def engine(tmp_path):
    settings = dict(DEFAULTS)
    e = Engine(Database(tmp_path / "t.db"), setting=settings.get, set_setting=settings.__setitem__)
    e.settings = settings
    return e


def test_your_names_are_hinted_everywhere(engine):
    assert engine.dictation_hint() == ""
    engine.settings.update(my_names=["Kabir Rao"], my_details={"name": "Meera Shah", "email": "m@example.com"})
    assert engine.dictation_hint() == "Hello, this is Kabir Rao, Meera Shah. Kabir said yes."
    assert engine.speech_prompt().startswith("Hello, this is Kabir Rao") and "Hey Emerus" in engine.speech_prompt()
    assert "example" not in engine.speech_prompt()


def test_people_you_write_to_are_names_too(engine):
    engine.settings.update(mail_contacts={"maya rao": "maya@example.com"},
                           chat_names={"whatsapp:rohan": "Rohan Sen", "whatsapp:team 2": "TEAM 2", "whatsapp:home": "Family Group"})
    engine.dictation_hint()
    assert engine.people.own == ["Maya Rao", "Rohan Sen"] and engine.people.yours("To Mayah.") == "To Maya."


@pytest.mark.parametrize("label, asked", [("First name", True), ("Father's name", True), ("Full name *", True), ("Username", False), ("Company name", False),
                                          ("Email", False), ("School name", False)])
def test_a_box_for_a_name_expects_a_name(engine, label, asked):
    assert forms.wants_a_name(label) is asked
    engine._pending = Pending(None, "screen_box", options=[None, [Element(label, s.BOX, (0, 0, 9, 9))]])
    assert ("Priya Patel" in engine.speech_prompt()) is asked and engine.people.asked is asked
    engine._pending = None
    engine.speech_prompt()
    assert not engine.people.asked


# ------------------------------------------------------------ the second listen
class Listen:
    """Stands in for the speech model's second look at a recording."""

    def __init__(self, says):
        self.says, self.asked, self.threads = says, [], 1

    familiar = staticmethod(familiar)

    def again(self, before, names):
        self.asked.append((before, names))
        if isinstance(self.says, Exception):
            raise self.says
        return self.says


def heard(first, second, own=(), seconds=2, box=False):
    class Model:
        def transcribe(self, audio, **kw):
            return [type("S", (), {"text": first})]

    stt, who = SpeechToText("x"), People()
    who.set_own(list(own))
    who.asked = box
    stt._model, stt._names = Model(), Listen(second)
    listen = stt._names
    return stt.transcribe(np.zeros(16000 * seconds, np.int16), names=who), listen.asked


def test_a_misspelled_name_is_heard_again():
    text, asked = heard("Remind me to call Wickram at 5.", "Vikram at five")
    assert text == "Remind me to call Vikram at 5." and asked[0][0] == "Remind me to call "


def test_no_second_listen_without_a_name_or_for_songs_and_apps():
    for said in ("Remind me to call Rahul at 5.", "Set a timer for 5 minutes.", "Play Wickram.", "Hey Emerus, open Wickram.", "Wickram at gmail.com", "Wickram dot Rao at outlook"):
        assert heard(said, "Vikram") == (said, [])


def test_only_the_hint_is_not_an_answer():
    assert heard("Anu, Aarav Sharma, Aarav Sharma, Aarav Sharma, Aarav", "", box=True)[0] == ""
    assert heard("Rahul Patel.", "", box=True)[0] == "Rahul Patel."


def test_trouble_leaves_the_text_alone():
    assert heard("I met Rudeish.", RuntimeError("no"))[0] == "I met Rudeish."
    assert heard("I met Rudeish.", None)[0] == "I met Rudeish."
    assert heard("I met Wickram.", None)[0] == "I met Vikram."
    text, asked = heard("I met Wickram and Mira.", "Vikram and Mira", own=["Meera"], seconds=14)
    assert text == "I met Wickram and Meera." and asked == []  # too long to look at twice, but your spelling still counts

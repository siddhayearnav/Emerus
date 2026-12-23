"""Using other apps: what's understood, what's found on screen, and above all what needs a yes."""

import re

import pytest

from emerus.assistant import closeapp
from emerus.assistant.actions import Intent, ValidationError, validate
from emerus.assistant.engine import Engine
from emerus.assistant.llm import INTENT_SCHEMA
from emerus.assistant.understand import Understanding
from emerus.control import commands, forms, safety, screen as s
from emerus.control.handlers import Control
from emerus.control.screen import Element, Window
from emerus.storage.db import Database
from emerus.storage.settings import DEFAULTS

U = Understanding()
CHROME = Window(1, "chrome", "Google Chrome", "Inbox - Google Chrome")
DISCORD = Window(2, "discord", "Discord", "#general - Discord")
NOTEPAD = Window(3, "notepad", "Notepad", "Untitled - Notepad")


def el(name, kind=s.BUTTON, row=0, x=0, **kw):
    return Element(name, kind, (x, row * 40, x + 100, row * 40 + 30), **kw)


class Desktop:
    """A pretend Windows that writes down everything done to it."""

    def __init__(self, win=CHROME, elements=(), focus=None):
        self.win, self.els, self.at, self.did, self.words = win, {win.hwnd if win else 0: list(elements)}, focus, [], "Some words."
        self.windows, self.later, self.steals = [CHROME, DISCORD, NOTEPAD], [], False

    def front(self):
        if self.later:
            wait, win = self.later[0]
            self.later[0] = (wait - 1, win)
            if wait <= 0:
                self.win = win
                self.later.pop(0)
        return self.win

    def open_windows(self):
        return [closeapp.Window(w.hwnd, 9, w.exe, w.app, w.title) for w in self.windows]

    def is_front(self, hwnd):
        return not self.steals and self.win.hwnd == hwnd

    def bring(self, hwnd):
        self.win = next(w for w in self.windows if w.hwnd == hwnd)
        return not self.steals

    def elements(self, hwnd, page=False):
        return self.els.get(hwnd, [])

    def focused(self, hwnd):
        return self.at

    def text(self, hwnd, selected=False):
        return self.words

    def still_there(self, e):
        return e in self.els.get(self.win.hwnd, [])

    def press(self, hwnd, e):
        self.did.append(("press", e.name))
        if e.kind == s.BOX:
            self.at = e
        return True

    def click(self, hwnd, e, how=""):
        self.did.append((how, e.name))
        return True

    def set_focus(self, e):
        self.at = e
        return True

    def pick(self, e, text):
        self.did.append(("pick", e.name, text))
        return True

    def type_into(self, hwnd, text):
        self.did.append(("type", self.at.name, text))
        return True

    def press_key(self, hwnd, key, times=1):
        self.did.append(("key", key))
        return True

    def scroll(self, hwnd, way, notches):
        self.did.append(("scroll", way, notches))
        return True


def make(tmp_path, desktop, allowed=("chrome", "discord", "notepad"), **settings):
    t = [0.0]
    kept = {**DEFAULTS, "feature_control": True, "feature_app_launcher": True, "control_apps": [{"exe": x, "name": x} for x in allowed],
            "approved_apps": [{"name": "Notepad", "path": "C:\\x\\notepad.exe"}], **settings}
    e = Engine(Database(tmp_path / "e.db"), setting=kept.get, set_setting=kept.__setitem__, understanding=U, launcher=lambda a: None,
               control=Control(desktop, sleep=lambda x: t.__setitem__(0, t[0] + x), clock=lambda: t[0]))
    e.kept = kept
    return e


# ------------------------------------------------------------------ wording
@pytest.mark.parametrize("said, action, args", [
    ("click Reply", "screen_click", {"target": "Reply"}),
    ("Hey Emerus, click on the send button.", "screen_click", {"target": "send", "kind": "button"}),
    ("can you click the second reply button", "screen_click", {"target": "reply", "kind": "button", "nth": 2}),
    ("open the last link", "screen_click", {"kind": "link", "nth": -1}),
    ("open the File menu", "screen_click", {"target": "File", "kind": "menu"}),
    ("click twelve", "screen_click", {"number": 12}),
    ("click number 25", "screen_click", {"number": 25}),
    ("double click Report", "screen_click", {"target": "Report", "how": "double"}),
    ("right click on Report", "screen_click", {"target": "Report", "how": "right"}),
    ("tick the newsletter checkbox", "screen_click", {"target": "newsletter", "kind": "checkbox"}),
    ("press submit", "screen_click", {"target": "submit"}),
    ("type hello there", "screen_type", {"text": "hello there"}),
    ("type I'll open the door and play music", "screen_type", {"text": "I'll open the door and play music"}),
    ("type cats in the search bar", "screen_type", {"text": "cats", "field": "search bar"}),
    ("put Maya in the first name field", "screen_type", {"text": "Maya", "field": "first name"}),
    ("scroll down", "screen_scroll", {"direction": "down", "amount": "page"}),
    ("scroll up a little", "screen_scroll", {"direction": "up", "amount": "little"}),
    ("scroll to the bottom", "screen_scroll", {"direction": "down", "amount": "end"}),
    ("press enter", "screen_key", {"key": "enter"}),
    ("press tab three times", "screen_key", {"key": "tab", "times": 3}),
    ("open a new tab", "screen_key", {"key": "new tab"}),
    ("go back", "screen_key", {"key": "back"}),
    ("copy that", "screen_key", {"key": "copy"}),
    ("what's on my screen", "screen_read", {"what": "summary"}),
    ("read this page", "screen_read", {"what": "page"}),
    ("read the selected text", "screen_read", {"what": "selection"}),
    ("show numbers", "screen_marks", {}),
    ("fill in this form for me", "screen_fill", {}),
    ("switch to the paint window", "screen_switch", {"name": "paint"}),
])
def test_wording(said, action, args):
    steps = U.plan(said)
    assert [x.action for x in steps] == [action]
    assert {k: v for k, v in validate(steps[0]).args.items() if k != "times" or v != 1} == args


@pytest.mark.parametrize("said, action", [
    ("click that", "screenshot"), ("press play", None), ("hit the gym", None), ("type what I say", "start_dictation"), ("write this down", "start_dictation"),
    ("push it back an hour", "followup_move"), ("hit snooze", "snooze"), ("switch to focus mode", "lockin_on"), ("next", "music_next"),
    ("check my reminders", None), ("pick a song", None), ("open spotify", "open_app"), ("stop", "music_stop"),
])
def test_other_requests_stay_what_they_were(said, action):
    steps = U.plan(said)
    assert not any(x.action.startswith("screen_") for x in steps)
    assert action is None or [x.action for x in steps] == [action]


def test_several_steps():
    steps = U.plan("click message, type hi mom and press enter")
    assert [x.action for x in steps] == ["screen_click", "screen_type", "screen_key"]
    assert steps[1].args["text"] == "hi mom"


# ------------------------------------------------------- the rules that matter
def test_off_means_off(tmp_path):
    d = Desktop(elements=[el("Reply")])
    e = make(tmp_path, d, feature_control=False)
    assert "turned off" in e.handle("click Reply").text and d.did == []
    assert not e.is_request("click Reply") and not e.is_request("type hello")


def test_the_language_model_cant_use_apps():
    assert not [a for a in INTENT_SCHEMA["properties"]["action"]["enum"] if a.startswith("screen_")]
    with pytest.raises(ValidationError):
        validate(Intent("screen_type", {"text": "x"}, source="llm"))


def test_each_app_needs_a_yes_once(tmp_path):
    d = Desktop(elements=[el("Reply")])
    e = make(tmp_path, d, allowed=())
    assert e.handle("click Reply").text == "Can I click and type in Google Chrome from now on?" and d.did == []
    assert e.handle("no").stop and d.did == [] and e.kept["control_apps"] == []
    e.handle("click Reply")
    assert e.handle("yes").text == "Clicked Reply."
    assert e.kept["control_apps"] == [{"exe": "chrome", "name": "Google Chrome"}]
    e.handle("click Reply")
    assert d.did == [("press", "Reply")] * 2


@pytest.mark.parametrize("win", [Window(9, "valorant-win64-shipping", "VALORANT"), Window(9, "windowsterminal", "Terminal"),
                                 Window(9, "explorer", "Run", "Run", "#32770"), Window(9, "bitwarden", "Bitwarden"), Window(9, "consent", "UAC")])
def test_never_touched(tmp_path, win):
    d = Desktop(win, [el("Reply")], el("box", s.BOX))
    e = make(tmp_path, d, allowed=(win.exe,))
    for said in ("click Reply", "type hello", "press enter", "scroll down", "read the screen", "show numbers"):
        assert e.handle(said).stop, said
    assert d.did == []


@pytest.mark.parametrize("name", ["Send", "Send Message", "Delete", "Buy now", "Place order", "Pay ₹499", "Submit", "Post", "Publish", "Move to trash",
                                  "Log out", "Don't save", "Confirm", "Leave server", "Empty Recycle Bin", "Yes", "OK", "Uninstall", "Check out", "sendButton"])
def test_risky_buttons_need_a_yes(tmp_path, name):
    d = Desktop(elements=[el(name)])
    e = make(tmp_path, d)
    r = e.handle(f"click {name}")
    assert r.expects_answer and name in r.text and d.did == []
    assert e.handle("no").text.startswith("Okay, I didn't") and d.did == []
    e.handle(f"click {name}")
    assert not e.handle("hmm what").expects_answer and d.did == []
    e.handle(f"click {name}")
    e.handle("yes do it")
    assert d.did == [("press", name)]


@pytest.mark.parametrize("name", ["Reply", "Inbox", "Next page", "Settings", "Compose", "Back", "Friends", "Weekend plans", "Playlist"])
def test_ordinary_buttons_dont(tmp_path, name):
    d = Desktop(elements=[el(name)])
    make(tmp_path, d).handle(f"click {name}")
    assert d.did == [("press", name)]


def test_a_yes_doesnt_count_if_the_screen_changed(tmp_path):
    d = Desktop(elements=[el("Delete")])
    e = make(tmp_path, d)
    e.handle("click delete")
    d.win = DISCORD
    assert "isn't in front" in e.handle("yes").text
    d.win = CHROME
    e.handle("click delete")
    d.els[1] = [el("Delete account")]
    assert "changed" in e.handle("yes").text and d.did == []


def test_unnamed_buttons_need_a_yes(tmp_path):
    d = Desktop(elements=[el("", ident="x1"), el("Reply", row=1)])
    e = make(tmp_path, d)
    e.handle("show numbers")
    assert e.handle("click 1").expects_answer and d.did == []


def test_enter_asks_where_it_could_send(tmp_path):
    d = Desktop(DISCORD, focus=el("Message #general", s.BOX))
    e = make(tmp_path, d)
    r = e.handle("type hello and press enter")
    assert r.expects_answer and d.did == [("type", "Message #general", "hello")]
    e.handle("yes")
    assert d.did[-1] == ("key", "enter")
    d.at = el("Search", s.BOX)
    assert not e.handle("press enter").expects_answer
    d.at = el("Report.docx", s.ITEM)
    assert e.handle("press delete").expects_answer


@pytest.mark.parametrize("box", [el("Password", s.BOX, password=True), el("Card number", s.BOX), el("CVV", s.BOX), el("", s.BOX, ident="otp"), el("PIN", s.BOX)])
def test_never_types_secrets(tmp_path, box):
    d = Desktop(elements=[box], focus=box)
    e = make(tmp_path, d, my_details={"name": "Maya Rao"})
    assert e.handle("type 1234").stop
    e.handle("fill in this form")
    assert d.did == []


def test_a_failed_step_stops_the_rest(tmp_path):
    d = Desktop(DISCORD, [el("Friends")], focus=el("Message", s.BOX))
    e = make(tmp_path, d)
    assert "can't find maya" in e.handle("click maya and type secret plans").text.lower()
    assert d.did == []
    e.handle("click delete it and type hi")
    d.els[2] = [el("Send")]
    e.handle("click send and type more")
    e.handle("no")
    assert d.did == []


def test_words_wait_for_the_app_that_was_opened(tmp_path):
    d = Desktop(DISCORD, focus=el("Text editor", s.BOX))
    d.later = [(8, NOTEPAD)]
    e = make(tmp_path, d)
    e.handle("open notepad and type hello")
    assert d.win is NOTEPAD and d.did == [("type", "Text editor", "hello")]
    d.win, d.did = DISCORD, []
    assert "didn't come up" in e.handle("open notepad and type hello").text and d.did == []


def test_typing_needs_a_box_and_the_right_window(tmp_path):
    d = Desktop(focus=el("Reply"))
    e = make(tmp_path, d)
    assert "text box" in e.handle("type hello").text
    d.at, d.steals = el("Body", s.BOX), True
    assert e.handle("type hello").stop and d.did == []


# ----------------------------------------------------------- finding things
def test_which_one(tmp_path):
    d = Desktop(elements=[el("Reply", row=2), el("Reply", row=1), el("Reply all", row=3)])
    e = make(tmp_path, d)
    r = e.handle("click reply")
    assert r.after == "show_marks" and "I see 2 called Reply" in r.text
    e.handle("the second one")
    assert d.did == [("press", "Reply")]
    e.handle("click the first reply")
    assert len(d.did) == 2


def test_find():
    els = [el("Save as…"), el("Save", row=1), el("Sign in", s.LINK, 2), el("File", s.MENU, 3)]
    names = lambda *a: [e.name for e in s.find(els, *a)]  # noqa: E731
    assert names("save") == ["Save"] and names("save as") == ["Save as…"] and names("signin") == ["Sign in"]
    assert names("file", "menu") == ["File"] and names("nothing like it") == [] and names("save", "link") == []
    around = [Element("Post", s.LINK, (0, 0, 300, 60)), Element("Post", s.BUTTON, (10, 10, 200, 50))]
    assert len(s.find(around, "post")) == 1  # a button inside a link of the same name


def test_numbers(tmp_path):
    d = Desktop(elements=[el("Inbox"), el("Reply", row=1)])
    e = make(tmp_path, d)
    assert e.handle("show numbers").after == "show_marks"
    assert "1 to 2" in e.handle("click 7").text
    e.handle("click two")
    assert d.did == [("press", "Reply")]


# -------------------------------------------------------------------- forms
@pytest.mark.parametrize("label, want", [
    ("First name *", "first_name"), ("Your full name", "name"), ("E-mail address (required)", "email"), ("Mobile number", "phone"), ("PIN code", "postcode"),
    ("PIN", None), ("Father's name", None), ("Username", None), ("Company name", None), ("Emergency contact number", None), ("firstName", "first_name"),
    ("ZIP code", "postcode"), ("Card number", None), ("Address line 1", "address"), ("Address line 2", None), ("Password", None), ("Name of the event", None),
])
def test_which_detail(label, want):
    assert forms.detail_for(label) == want


def test_fill_in_a_form(tmp_path):
    boxes = [el("Full name", s.BOX), el("Email", s.BOX, 1), el("City", s.BOX, 2, value="Pune"), el("Country", s.COMBO, 3), el("Password", s.BOX, 4, password=True),
             el("Why do you want to join?", s.BOX, 5), el("Second email of a friend", s.BOX, 6), el("Submit", row=7)]
    d = Desktop(elements=boxes)
    e = make(tmp_path, d, my_details={"name": "Maya Rao", "email": "m@example.com", "city": "Delhi", "country": "India"})
    r = e.handle("fill in this form")
    assert d.did == [("type", "Full name", "Maya Rao"), ("type", "Email", "m@example.com"), ("pick", "Country", "India")]
    assert "3 boxes" in r.text and "password" in r.text and "Why do you want to join?" in r.text and r.expects_answer
    r = e.handle("I like chess.")
    assert d.did[-1] == ("type", "Why do you want to join?", "I like chess") and "Second email" in r.text
    r = e.handle("skip")
    assert "submit it yourself" in r.text and not e.has_pending
    assert ("press", "Submit") not in d.did


def test_form_stops_when_you_go_elsewhere(tmp_path):
    d = Desktop(elements=[el("Hobby", s.BOX), el("Pet", s.BOX, 1)])
    e = make(tmp_path, d)
    e.handle("fill out this form")
    d.win = DISCORD
    assert e.handle("chess").stop and d.did == []


# ------------------------------------------------------------------ the rest
def test_reading(tmp_path):
    d = Desktop(elements=[el("Compose")])
    e = make(tmp_path, d)
    assert e.handle("what's on my screen").text == "You're in Google Chrome: Inbox. You can click Compose."
    d.els[CHROME.hwnd] = [el("Close"), el("First name", s.BOX), el("Newsletter", s.CHECK), el("Reply"), el("Minimize")]
    assert e.handle("what's on my screen").text.endswith("You can click Newsletter, Reply, First name, Close, Minimize.")
    d.words = "word " * 300
    r = e.handle("read the page")
    assert len(r.text.split()) < 100 and r.text.endswith("That's the start of it.")


def test_switch(tmp_path):
    d = Desktop(DISCORD, focus=el("Body", s.BOX))
    e = make(tmp_path, d)
    e.handle("switch to chrome and type hi")
    assert d.win is CHROME and d.did == [("type", "Body", "hi")]
    assert make(tmp_path, d, feature_control=False).handle("switch to notepad").text == "Opening Notepad."


def test_routine_steps_dont_land_in_the_wrong_place(tmp_path):
    d = Desktop(DISCORD, [el("Friends")], focus=el("Message", s.BOX))
    e = make(tmp_path, d, feature_routines=True, routines=[{"name": "standup", "steps": ["click general", "type good morning"], "time": "", "days": ""}])
    e.handle("run standup")
    assert d.did == []
    d.els[2].append(el("general", row=1))
    e.handle("run standup")
    assert d.did == [("press", "general"), ("type", "Message", "good morning")]


def test_a_crash_in_windows_is_just_an_answer(tmp_path):
    d = Desktop()
    d.elements = lambda *a, **k: 1 / 0
    assert "went wrong" in make(tmp_path, d).handle("click reply").text


def test_safety_words():
    assert not safety.risky("Reply") and safety.risky("") and safety.risky("Compose", "Send now")
    assert not re.search("reply", safety.RISKY.pattern.replace("reply all", ""))


@pytest.mark.parametrize("said", ["click the screen", "hit shuffle", "press repeat", "press next song"])
def test_music_and_screenshots_are_not_taken_for_clicks(said):
    assert commands.match(said) is None

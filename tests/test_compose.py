"""Emails and messages by voice: what's understood, what's asked, and above all what is never sent."""
import smtplib

import pytest

from emerus import netguard
from emerus.assistant.engine import Engine
from emerus.compose import address, sites, talk
from emerus.compose.mailer import HOST, Mailer, MailError
from emerus.compose.session import BODY, REVIEW, SUBJECT, TO, ChatError, Composer
from emerus.compose.whatsapp import WhatsApp, closest, one_line, without_time
from emerus.storage.db import Database
from emerus.storage.settings import Settings


# ------------------------------------------------------------------ addresses
@pytest.mark.parametrize("said, right", [
    ("maya dot k at gmail dot com", "maya.k@gmail.com"), ("Maya@Example.com.", "maya@example.com"),
    ("M-A-Y-A at gmail.com", "maya@gmail.com"), ("g s q a 2 at example dot com", "gsqa2@example.com"),
    ("maya two thousand six at the rate gmail dot com", "maya2006@gmail.com"),
    ("sam underscore lee ninety nine at school dot edu dot in", "sam_lee99@school.edu.in"),
    ("maya gmail.com", "maya@gmail.com"), ("maya at gmail", "maya@gmail.com"), ("double e four at example dot com", "ee4@example.com"),
    ("hello there", None), ("meet me at home", None), ("maya at", None), ("", None),
])
def test_addresses(said, right):
    assert address.parse(said) == right


# ------------------------------------------------------------------- requests
@pytest.mark.parametrize("said, to, cc, subject, body", [
    ("send an email to maya@example.com with sam@example.com as cc the subject is lab notes", ["maya@example.com"], ["sam@example.com"], "Lab notes", ""),
    ("Send an email to maya at example dot com w sam at example dot com as CC. The subject is notes about cells and DNA.",
     ["maya at example dot com"], ["sam at example dot com"], "Notes about cells and DNA", ""),
    ("email maya saying I'll be late to the lab", ["maya"], [], None, "I'll be late to the lab"),
    ("write an email to maya and sam about the trip, cc lee@example.com", ["maya", "sam"], ["lee@example.com"], "The trip", ""),
    ("draft a mail", [], [], None, ""),
    # what the speech model really wrote
    ("Send an email to maya@example.com with Sam Lee at outlook.com/sc. The subject is live notes.", ["maya@example.com"], ["Sam Lee at outlook.com"], "Live notes", ""),
    ("Send an email to Maya. Send an email to Maya. Send an email to my...", ["Maya"], [], None, ""),
])
def test_what_an_email_request_says(said, to, cc, subject, body):
    got = talk.mail(said)
    assert (got.to, got.cc, got.subject, got.body) == (to, cc, subject, body)


@pytest.mark.parametrize("said", ["email me the file", "write an email app", "mail is broken", "open my email", "remind me to email maya", "text is too small", "write to me",
                                  "message me later", "whatsapp close"])
def test_not_a_request_to_write(said):
    assert talk.mail(said) is None and talk.message(said) is None


@pytest.mark.parametrize("said", ["yes", "Yes, send it.", "send it", "Yeah", "looks good", "that's correct", "okay, send it please"])
def test_yes(said):
    assert talk.YES.match(said)


@pytest.mark.parametrize("said", ["yes but change the subject", "yes I told him yesterday", "send it to sam", "okay so the thing is", "no", "don't send it", "wait", "right after class",
                                  "he said send it tomorrow", "send it later", "not good", "yes or no", "sure, if he comes"])
def test_not_a_yes(said):
    assert not talk.YES.match(said)


# --------------------------------------------------------------------- drafting
class Post:
    """Pretends to be the mailer."""

    def __init__(self, linked=True):
        self.on, self.sent, self.fail = linked, [], None

    def linked(self):
        return self.on

    def send(self, *mail):
        if self.fail:
            raise self.fail
        self.sent.append(mail)


class Chat:
    names = ["Maya", "gsqa 2", "Gsqa 2026", "Sam Lee", "Samir"]

    def __init__(self):
        self.opened, self.box, self.sent, self.shown, self.fail = None, "", [], 0, None

    def show(self):
        self.shown += 1

    def find(self, who):
        return closest(who, self.names)

    def open(self, name):
        self.opened = name

    def write(self, text):
        if self.fail:
            raise ChatError(self.fail)
        self.box = text

    def send(self, name, text):
        assert name == self.opened and text == self.box
        self.sent.append((name, text))
        self.box = ""


@pytest.fixture
def c():
    keep = {}
    chat = Chat()
    comp = Composer(Post(), keep.get, keep.__setitem__, chats={"whatsapp": chat}.get)
    comp.keep, comp.chat = keep, chat
    return comp


def test_the_whole_way(c):
    say = c.start_mail("send an email to maya at example dot com with sam at example dot com as cc the subject is lab notes")
    assert say.text == "Go ahead." and c.step == BODY
    assert c.hear("Hi Maya, new paragraph, here are the notes.").aloud == ""
    say = c.hear("That's it")
    assert c.step == REVIEW and "Should I send it?" in say.text and "sam@example.com" in say.text and "here are the notes" in say.text.lower()
    assert not c.mailer.sent
    assert c.hear("yes").text == "Sent."
    assert c.mailer.sent == [(["maya@example.com"], ["sam@example.com"], [], "Lab notes", "Hi Maya\n\nHere are the notes.")]
    assert not c.has_draft


def test_missing_parts_are_asked_for_and_names_remembered(c):
    assert "Maya's email" in c.start_mail("email maya").text and c.step == TO
    assert "subject" in c.hear("maya at example dot com").text and c.step == SUBJECT
    assert c.hear("Lab on Friday.").text == "Go ahead."
    c.hear("See you there")
    assert c.keep == {}  # nothing is saved before it's used
    c.hear("done")
    c.hear("send it")
    assert c.keep["mail_contacts"] == {"maya": "maya@example.com"}
    c.start_mail("email maya about lunch")
    assert c.draft.to == ["maya@example.com"] and c.step == BODY


def test_it_knows_when_it_has_asked_something(c):
    assert not c.asking
    c.start_mail("send an email to maya@example.com")
    assert c.step == SUBJECT and c.asking
    c.hear("lab notes")
    assert c.step == BODY and not c.asking  # "Go ahead": the text on the shark can go
    c.hear("the results are in")
    c.hear("done")
    assert c.step == REVIEW and c.asking  # "Should I send it?"
    c.cancel()
    assert not c.asking


@pytest.mark.parametrize("words", ["and then I said yes to him", "send the parcel to my aunt", "no", "yes", "I would send it tomorrow", "okay"])
def test_words_in_the_text_never_send(c, words):
    c.start_mail("send an email to maya@example.com the subject is x")
    c.hear("Hello.")
    c.hear(words)
    assert not c.mailer.sent and c.step == BODY and words.lower() in c.draft.body.lower()


def test_a_change_asks_again(c):
    c.start_mail("send an email to maya@example.com the subject is lab")
    c.hear("See you on Monday.")
    c.hear("that's it")
    for said, check in [("change the subject to physics lab", lambda d: d.subject == "Physics lab"), ("add sam at example dot com to cc", lambda d: d.cc == ["sam@example.com"]),
                        ("change Monday to Tuesday", lambda d: d.body == "See you on Tuesday."), ("remove the cc", lambda d: d.cc == []),
                        ("no, send it to lee@example.com instead", lambda d: d.to == ["lee@example.com"]), ("add bring your books", lambda d: d.body.endswith("Bring your books"))]:
        say = c.hear(said)
        assert check(c.draft), said
        assert "Should I send it?" in say.text, said
        assert not c.mailer.sent
    assert "What should I change?" in c.hear("no").text
    assert c.hear("the weather is nice").text.startswith("Say send it") and not c.mailer.sent


def test_a_pause_asks_and_going_on_goes_on(c):
    c.start_mail("send an email to maya@example.com the subject is lab")
    assert c.quiet(20) is None  # nothing written yet
    c.hear("First thing.")
    assert c.quiet(4) is None
    assert "Should I send it?" in c.quiet(5).text
    c.hear("And the second thing is this.")
    assert c.step == BODY and c.draft.body == "First thing. And the second thing is this." and not c.mailer.sent


def test_left_alone_it_waits_with_the_microphone_off(c):
    c.start_mail("send an email to maya@example.com the subject is lab")
    c.quiet(31)
    assert not c.active and c.has_draft
    c.resume()
    assert c.active


def test_cancel_and_get_it_back(c):
    c.start_mail("send an email to maya@example.com the subject is lab")
    c.hear("Hello")
    c.hear("cancel the email")
    assert not c.has_draft and not c.mailer.sent
    c.resume()
    assert c.draft.body == "Hello"


def test_typing_on_the_card(c):
    c.start_mail("draft a mail")
    c.typed("to", "maya@example.com, sam@example.com")
    c.typed("subject", "Hi")
    c.typed("body", "Typed text")
    assert c.draft.to == ["maya@example.com", "sam@example.com"]
    c.typed("cc", "not an address")
    assert c.draft.cc == []
    assert c.send().text == "Sent."


def test_when_sending_fails_the_draft_stays(c):
    c.start_mail("send an email to maya@example.com the subject is lab saying hello")
    c.mailer.fail = MailError("The connection broke while sending. Check your Sent folder before you try again.", maybe_sent=True)
    say = c.hear("yes")
    assert "Check your Sent folder" in say.text and c.has_draft and not c.active  # a stray "yes" can't send it twice


def test_not_linked_hands_it_to_gmail(c):
    c.mailer.on = False
    assert "isn't linked" in c.start_mail("send an email to maya@example.com the subject is lab saying hello").text
    assert c.hear("yes").after == "gmail" and not c.mailer.sent
    url = sites.gmail_draft(["maya@example.com"], [], [], "A & B", "Line 1\nLine 2")
    assert url.startswith("https://mail.google.com/") and "A%20%26%20B" in url and "%0A" in url
    assert sites.gmail_draft([], [], [], "", "x" * 9000) == ""


# ------------------------------------------------------------------- messages
def test_a_message(c):
    say = c.start_message("whatsapp", "gsqa 2")
    assert c.chat.opened == "gsqa 2" and say.text.endswith("Go ahead.")
    c.hear("Hey, are you coming?")
    assert c.chat.box == "Hey, are you coming?" and not c.chat.sent  # it's in the box, not sent
    assert "Should I send it?" in c.hear("that's it").text
    c.hear("yes")
    assert c.chat.sent == [("gsqa 2", "Hey, are you coming?")]


def test_several_chats_match(c):
    say = c.start_message("whatsapp", "sam")
    assert "Which one?" in say.text and c.chat.opened is None
    c.hear("the second one")
    assert c.chat.opened == "Samir"
    assert "couldn't find" in Composer(Post(), {}.get, {}.__setitem__, chats={"whatsapp": Chat()}.get).start_message("whatsapp", "zed").text


def test_cancelling_empties_the_box(c):
    c.start_message("whatsapp", "maya", "hello")
    c.hear("cancel")
    assert c.chat.box == "" and not c.chat.sent


def test_an_app_it_cant_use_only_copies(c):
    c.start_message("instagram", "lee", "hello")
    assert c.hear("yes").after == "copy"


# --------------------------------------------------------- WhatsApp's checks
class Screen:
    """A pretend WhatsApp window."""

    def __init__(self):
        self.chats, self.now, self.text, self.search, self.sent, self.lose = ["Maya", "Sam Lee"], "", "", "", [], False

    def window(self):
        return 7

    def launch(self):
        pass

    def surface(self, h):
        pass

    def rows(self, h):
        return [x for x in self.chats if self.search.lower() in x.lower()]

    def box(self, h, name):
        return "search" if name.search("Search or start a new chat") else "message" if self.now else None

    def read(self, box):
        return self.search if box == "search" else self.text

    def focus(self, h, box):
        self.at = box
        return True

    def clear(self, h, box):
        self.type(h, "", True)

    def type(self, h, text, clear=False):
        if self.lose and text:
            text = text[:-1]
        if self.at == "search":
            self.search = text if clear else self.search + text
        else:
            self.text = text if clear else self.text + text

    def open_chat(self, h):  # the real label leaves "(You)" out
        return [self.now.replace(" (You)", "")] if self.now else []

    def titled(self, h, name, more=False):
        return self.now == (name + " (You)" if more else name)

    def open_row(self, h, name, how):
        self.now = name
        return True

    def press(self, h, name):
        self.sent.append((self.now, self.text))
        self.text = ""
        return True


@pytest.fixture
def wa():
    t = [0.0]
    return WhatsApp(Screen(), clock=lambda: t[0], sleep=lambda s: t.__setitem__(0, t[0] + s))


def test_whatsapp_sends_only_what_you_said_to_whom_you_said(wa):
    assert wa.find("sam") == ["Sam Lee"]
    wa.open("Sam Lee")
    wa.write("two\nlines")
    assert wa.d.text == "two lines" == one_line("two\nlines")
    wa.d.now = "Maya"  # you clicked another chat meanwhile
    with pytest.raises(ChatError):
        wa.send("Sam Lee", "two lines")
    wa.d.now, wa.d.text = "Sam Lee", "two linesx"  # you typed something there
    with pytest.raises(ChatError):
        wa.send("Sam Lee", "two lines")
    assert not wa.d.sent
    wa.d.text = "two lines"
    wa.send("Sam Lee", "two lines")
    assert wa.d.sent == [("Sam Lee", "two lines")]


def test_whatsapp_lost_letters_and_your_own_unsent_text(wa):
    wa.open("Maya")
    wa.d.lose = True
    with pytest.raises(ChatError):
        wa.write("hello")
    wa.d.now, wa.d.text = "", "my own unsent words"
    with pytest.raises(ChatError):
        wa.open("Maya")
    assert wa.d.text == "my own unsent words" and not wa.d.sent


def test_your_own_chat_is_not_a_contact_with_the_same_name(wa):
    wa.d.chats = ["Maya (You)", "Maya"]
    wa.open("Maya (You)")
    wa.write("note to self")
    assert wa._is_open(7, "Maya (You)") and not wa._is_open(7, "Maya")
    wa.d.now = "Maya"
    with pytest.raises(ChatError):
        wa.send("Maya (You)", "note to self")
    assert not wa.d.sent


def test_search_waits_for_the_new_list(wa):
    """The old list shows only one Maya at first. The results have two, so Emerus must ask which."""
    old, new, t0 = ["Maya Rao", "Sam Lee"], ["Maya Rao", "Maya Iyer"], []

    def rows(h):
        if not wa.d.search:
            return old
        t0.append(wa.clock())
        late = wa.clock() - t0[0]
        return old if late < 1.0 else [] if late < 1.3 else new
    wa.d.rows = rows
    assert wa.find("maya") == new
    wa.d.rows = lambda h: [] if wa.d.search else old
    assert wa.find("zed") == [] and wa.d.search == ""


def test_the_time_is_not_part_of_a_name():
    assert without_time("Maya 6:02 pm", "6:02 pm") == "Maya"
    assert without_time("Gym Monday", "") == "Gym Monday" == without_time("Gym Monday Yesterday", "Yesterday")


# ------------------------------------------------------------------ the mailer
class Smtp:
    log = []

    def __init__(self, fail=None):
        self.fail = fail

    def login(self, a, p):
        assert HOST in netguard._allowed_hosts
        if self.fail == "login":
            raise smtplib.SMTPAuthenticationError(535, b"no")

    def send_message(self, msg, me, to):
        if self.fail == "drop":
            raise smtplib.SMTPServerDisconnected("gone")
        self.log.append((msg, me, to))
        return {}

    def quit(self):
        pass


class Vault:
    hide = staticmethod(lambda p: "sealed:" + p[::-1])
    reveal = staticmethod(lambda s: s[7:][::-1])


@pytest.fixture
def mail():
    Smtp.log = []
    keep = {}
    m = Mailer(keep.get, keep.__setitem__, connect=lambda: Smtp(m.fail), vault=Vault)
    m.fail, m.keep = None, keep
    return m


def test_mailer_links_sends_and_goes_offline_again(mail):
    with pytest.raises(MailError):
        mail.send(["maya@example.com"], [], [], "x", "y")  # not linked
    with pytest.raises(MailError):
        mail.link("me@example.com", "Hunter2 is mine")
    mail.link("me@example.com", "abcd efgh ijkl mnop")
    assert "abcdefghijklmnop" not in str(mail.keep) and HOST not in netguard._allowed_hosts
    mail.send(["maya@example.com"], ["sam@example.com"], ["lee@example.com"], "Hi\r\nBcc: evil@example.com", "Text")
    msg, me, to = Smtp.log[0]
    assert to == ["maya@example.com", "sam@example.com", "lee@example.com"] and msg["Subject"] == "Hi Bcc: evil@example.com"
    assert msg["Bcc"] is None and "lee@example.com" not in str(msg) and HOST not in netguard._allowed_hosts
    mail.unlink()
    assert not mail.linked()


def test_mailer_problems(mail):
    mail.fail = "login"
    with pytest.raises(MailError):
        mail.link("me@example.com", "abcdefghijklmnop")
    assert not mail.linked() and HOST not in netguard._allowed_hosts
    mail.fail = None
    mail.link("me@example.com", "abcdefghijklmnop")
    mail.fail = "drop"
    with pytest.raises(MailError) as e:
        mail.send(["maya@example.com"], [], [], "x", "y")
    assert e.value.maybe_sent and HOST not in netguard._allowed_hosts


# ------------------------------------------------------------------ the engine
@pytest.fixture
def e(tmp_path, monkeypatch):
    db = Database(tmp_path / "x.db")
    s = Settings(db)
    brave = tmp_path / "brave.exe"
    brave.write_bytes(b"")
    for k, v in {"feature_compose": True, "feature_app_launcher": True, "approved_apps": [{"name": "Brave", "path": str(brave)}]}.items():
        s.set(k, v)
    chat = Chat()
    en = Engine(db, setting=s.get, set_setting=s.set, composer=Composer(Post(), s.get, s.set, chats={"whatsapp": chat}.get))
    en.went, en.chat, en.s = [], chat, s
    en.open_url = lambda url, app=None: en.went.append((url, app.name if app else ""))
    return en


def test_brave_then_gmail_then_draft(e):
    r = e.handle("open Brave, then Gmail and draft it")
    assert e.went == [("https://mail.google.com/", "Brave")] and "Who is it to?" in r.text and e.composer.active


def test_brave_then_gmail_with_everything(e):
    r = e.handle("open brave then gmail and draft an email to maya@example.com about the lab")
    assert e.went and r.aloud.strip() == "Go ahead." and e.composer.draft.subject == "The lab"


def test_youtube(e):
    assert "What should I search for" in e.handle("open YouTube").text
    e.handle("lofi beats")
    e.handle("open brave then youtube and play physics lectures")
    assert [u for u, _ in e.went] == ["https://www.youtube.com/", "https://www.youtube.com/results?search_query=lofi+beats",
                                      "https://www.youtube.com/results?search_query=physics+lectures"]


def test_whatsapp_asks_once_then_opens_the_chat(e):
    assert "from now on?" in e.handle("open whatsapp and message gsqa 2").text and not e.chat.shown
    r = e.handle("yes")
    assert e.chat.shown == 1 and e.chat.opened == "gsqa 2" and "Go ahead" in r.text
    e.composer.cancel()
    e.handle("message Maya")
    assert e.chat.opened == "Maya" and e.chat.shown == 1  # not told to open it, so it stays in the background


def test_no_to_the_question_does_nothing(e):
    e.handle("message Maya")
    e.handle("no")
    assert e.chat.opened is None and not e.composer.has_draft


def test_switched_off(e):
    e.s.set("feature_compose", False)
    assert "turned off" in e.handle("send an email to maya@example.com").text and not e.composer.has_draft


def test_only_your_own_words_can_start_one():
    from emerus.assistant.actions import OWN_WORDS, Intent, ValidationError, validate
    for a in OWN_WORDS:
        with pytest.raises(ValidationError):
            validate(Intent(a, {"site": "gmail", "app": "whatsapp"}, source="llm"))
    with pytest.raises(ValidationError):
        validate(Intent("open_site", {"site": "evil.example.com"}))
    with pytest.raises(ValueError):
        sites.open_url("https://evil.example.com/")


def test_pausing_after_the_address_waits_for_the_rest(e):
    assert e.sounds_finished("send an email to maya@example.com") is False
    assert e.sounds_finished("send an email to maya@example.com the subject is") is False
    assert e.sounds_finished("send an email to maya@example.com the subject is lab") is None


def test_a_made_up_word_after_thats_it(c):
    c.start_mail("send an email to maya@example.com the subject is x")
    c.hear("Hello.")
    assert "Should I send it?" in c.hear("That's it. customary.").text and c.draft.body == "Hello."


def test_names_you_use_are_hints_for_the_speech_model(e):
    e.s.set("mail_contacts", {"maya": "maya@example.com"})
    assert "Maya" in e.speech_prompt()


def test_two_chats_with_the_very_same_name_are_not_guessed(wa):
    wa.d.chats = ["Maya", "Sam Lee", "Maya"]
    with pytest.raises(ChatError, match="Two chats are called Maya"):
        wa.find("maya")


def test_a_chat_match_is_kept_only_once_the_message_is_sent(c):
    c.start_message("whatsapp", "sam l", "hello there")
    if c.step == "pick":
        c.hear("the first one")
    assert c.draft.chat == "Sam Lee" and not c.keep.get("chat_names")
    if c.step != REVIEW:
        c.hear("that's it")
    assert c.hear("yes").text == "Sent to Sam Lee."
    assert list(c.keep["chat_names"].values()) == ["Sam Lee"]

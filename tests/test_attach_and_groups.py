"""Attaching files to emails and opening WhatsApp groups by voice: the right file, the right chat, or a question."""
import os
import time

import pytest

from emerus import netguard
from emerus.assistant.engine import Engine
from emerus.assistant.filesearch import SearchIndex
from emerus.assistant.understand import Understanding
from emerus.compose import talk
from emerus.compose.files import MOST_BYTES, FileError, Files
from emerus.compose.mailer import HOST, Mailer
from emerus.compose.session import BODY, FILE, PICK_FILE, REVIEW, ChatError, Composer
from emerus.compose.whatsapp import WhatsApp, closest, to_search
from emerus.storage.db import Database
from emerus.storage.settings import Settings
from test_compose import Chat, Post, Screen, Smtp, Vault

U = Understanding()
APPS = ["Brave", "WhatsApp", "Spotify", "Chrome"]


def plan(said):
    return [(i.action, i.args) for i in U.plan(U.fix_transcript(said, APPS))]


# ------------------------------------------------------------------ groups
@pytest.mark.parametrize("said, who", [
    ("open the physics squad group on whatsapp", "physics squad group"), ("open whatsapp and open the physics squad group", "physics squad group"),
    ("open whatsapp group physics squad", "physics squad"), ("open physics squad on whatsapp", "physics squad"),
    ("go to the physics squad group in WhatsApp.", "physics squad group"), ("yo pull up the physics squad gc on whatsapp", "physics squad group"),
    ("open my chat with maya on whatsapp", "maya"), ("open maya's chat on what's app", "maya"), ("open whatsapp and go to physics squad", "physics squad"),
    ("lemme see the physics squad gc", "physics squad group"), ("open the group physics squad", "physics squad"), ("open the physics squad group chat", "physics squad group"),
    ("take me to physics squad on whats app please", "physics squad"), ("can you open the gsqa two group on whatsapp", "gsqa two group"),
    # what the speech model really wrote
    ("You'll open the NZ films group chat on WhatsApp.", "NZ films group"), ("Open my chat with Mayank and WhatsApp.", "Mayank"), ("Pull up the GSQ-A2 group on WhatsApp.", "GSQ-A2 group"),
    ("switch to the book club group on whatsapp", "book club group"), ("hop on whatsapp and open the book club group", "book club group"),
])
def test_opening_a_chat(said, who):
    assert plan(said) == [("open_chat", {"app": "whatsapp", "who": who})]


@pytest.mark.parametrize("said, who, text", [
    ("message the physics squad group on whatsapp", "physics squad group", ""), ("drop a message in the physics squad group", "physics squad group", ""),
    ("hit up the physics squad gc", "physics squad group", ""), ("text the group physics squad saying i'm late", "physics squad", "i'm late"),
    ("tell the physics squad group on whatsapp that i'm late", "physics squad group", "i'm late"),
    ("drop a text in the physics squad gc saying who's up", "physics squad group", "who's up"), ("send a whatsapp to the physics squad group", "physics squad group", ""),
    ("open what's app and message the gsqa 2 group", "gsqa 2 group", ""), ("text maya on whatsapp i'm outside", "maya", "i'm outside"),
])
def test_messaging_a_group_or_a_person(said, who, text):
    (action, args), = plan(said)
    assert (action, args["who"], args["text"]) == ("compose_message", who, text)


@pytest.mark.parametrize("said", ["open whatsapp", "open the group project folder", "open spotify", "open chat gpt", "open snapchat", "open whatsapp and play some music", "open whatsapp web",
                                  "open brave", "open youtube", "show me my reminders", "open the chat settings", "go to the group study page", "open whatsapp settings"])
def test_not_a_chat(said):
    assert "open_chat" not in [a for a, _ in plan(said)]


CHATS = ["GSQA 1", "GSQA 2", "GSQA 20", "Physics Squad", "Physics Study Group", "NZ Films", "NZ Fishing", "Maya", "Maya Rao", "Mayank", "The Book Club"]


@pytest.mark.parametrize("who, right", [
    ("physics squad group", ["Physics Squad"]), ("the physics squad gc", ["Physics Squad"]), ("physics study group", ["Physics Study Group"]),
    ("gsqa two", ["GSQA 2"]), ("g s q a 2", ["GSQA 2"]), ("G.S.Q.A. 2 group", ["GSQA 2"]), ("gsqa one group", ["GSQA 1"]), ("gsqa", ["GSQA 1", "GSQA 2", "GSQA 20"]),
    ("nz films group", ["NZ Films"]), ("n z films", ["NZ Films"]), ("nz f", ["NZ Films", "NZ Fishing"]), ("maya", ["Maya"]), ("maya rao", ["Maya Rao"]),
    ("the book club", ["The Book Club"]), ("book club group", ["The Book Club"]), ("physics group", ["Physics Squad", "Physics Study Group"]), ("chess club", []),
])
def test_the_right_chat_among_names_that_look_alike(who, right):
    assert closest(who, CHATS) == right
    assert all(all(any(p.startswith(w) for p in n.lower().split()) for w in to_search(who).split()) for n in right)  # and WhatsApp's own search shows it


class Phone(Screen):
    """Shows only the first chats until you search, like the real list."""

    def __init__(self):
        super().__init__()
        self.chats = CHATS

    def rows(self, h):
        return [x for x in self.chats if all(any(p.startswith(w) for p in x.lower().split()) for w in self.search.lower().split())][:4 if not self.search else None]


def whatsapp():
    t = [0.0]
    return WhatsApp(Phone(), clock=lambda: t[0], sleep=lambda s: t.__setitem__(0, t[0] + s))


def test_a_chat_further_down_the_list_opens_too():
    wa = whatsapp()
    assert wa.find("the nz films group") == ["NZ Films"]
    wa.d.search = ""
    wa.go("NZ Films")  # remembered from last time, and not on screen now
    assert wa.d.now == "NZ Films" and wa.d.search == ""


def test_two_chats_with_one_name_are_never_guessed():
    wa = whatsapp()
    wa.d.chats = [*CHATS, "Quiz Team", "Quiz Team"]
    for way in (lambda: wa.find("quiz team"), lambda: wa.go("Quiz Team")):  # further down the list, so only a search shows both
        with pytest.raises(ChatError, match="Two chats are called Quiz Team"):
            way()
        assert wa.d.now == "" and wa.d.search == ""
    wa.d.chats = ["Quiz Team", "Quiz Team"]
    with pytest.raises(ChatError):
        wa.go("Quiz Team")  # both on screen
    assert wa.d.now == ""


def test_opening_leaves_your_unsent_words_alone():
    wa = whatsapp()
    wa.d.text = "half a sentence"
    wa.go("GSQA 2")
    assert wa.d.now == "GSQA 2" and wa.d.text == "half a sentence" and not wa.d.sent


class Chats(Chat):
    names = CHATS
    sure = True
    go = Chat.open


@pytest.fixture
def e(tmp_path):
    db = Database(tmp_path / "x.db")
    s = Settings(db)
    s.set("feature_compose", True)
    s.set("message_apps", ["whatsapp"])
    chat = Chats()
    en = Engine(db, setting=s.get, set_setting=s.set, composer=Composer(Post(), s.get, s.set, chats={"whatsapp": chat}.get))
    en.chat, en.s = chat, s
    return en


def test_open_a_group_and_nothing_else(e):
    assert e.handle("open the physics squad group on whatsapp").text == "Physics Squad is open."
    assert e.chat.opened == "Physics Squad" and e.chat.shown and not e.composer.has_draft and not e.chat.box
    assert "couldn't find" in e.handle("open the chess club group on whatsapp").text


def test_which_group(e):
    assert "Which one?" in e.handle("open the physics group on whatsapp").text and e.chat.opened is None
    assert e.handle("the second one").text == "Physics Study Group is open."
    e.chat.opened = None
    assert e.handle("open the physics group on whatsapp").text == "Physics Study Group is open."  # remembered


def test_a_guess_is_asked_about_even_alone(e):
    e.chat.sure = False
    e.chat.find = lambda who: ["NZ Films"]
    assert e.handle("open the look at films group on whatsapp").text == "Do you mean NZ Films?" and e.chat.opened is None
    assert e.handle("yes").text == "NZ Films is open."
    e.handle("message the cook at films group on whatsapp")
    assert e.chat.opened == "NZ Films" and e.composer.draft.chat == ""
    e.composer.hear("no")
    assert e.composer.draft.chat == "" and "Who should I message" in e.composer.note


def test_whatsapp_needs_your_yes_first(e):
    e.s.set("message_apps", [])
    assert "from now on?" in e.handle("open the physics squad group on whatsapp").text and not e.chat.shown
    assert "is open" in e.handle("yes").text


# ------------------------------------------------------------- finding files
NAMES = ["School/lab_report.pdf", "School/Lab report final.docx", "School/Physics notes ch 3.pdf", "School/Physics notes ch 30.pdf", "School/Week2Slides.pptx", "resume.pdf", "Old/resume.pdf",
         "run me.exe", "Screenshot 2026-01-02.png", "Screenshot 2026-01-05.png", "essay.docx", "essay notes.txt", "secret plan.ps1"]


@pytest.fixture
def files(tmp_path):
    root = tmp_path / "Documents"
    for i, n in enumerate(NAMES):
        p = root / n
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(f"what's in {n}".encode())
        os.utime(p, (time.time() - 1000 + i,) * 2)
    (tmp_path / "private.pdf").write_bytes(b"not yours")
    keep = {"feature_file_search": True, "search_folders": [str(root)]}
    ix = SearchIndex(tmp_path / "ix.db")
    ix.update(keep["search_folders"])
    f = Files(keep.get, ix)
    f.keep, f.root = keep, root
    yield f
    ix.close()


@pytest.mark.parametrize("said, right, sure", [
    ("lab report", ["Lab report final.docx", "lab_report.pdf"], None), ("lab report pdf", ["lab_report.pdf"], True), ("lab report final", ["Lab report final.docx"], True),
    ("physics notes chapter 3", [], None), ("physics notes ch three", ["Physics notes ch 3.pdf"], True), ("week two slides", ["Week2Slides.pptx"], True), ("week 2 slides", ["Week2Slides.pptx"], True),
    ("resume", ["resume.pdf", "resume.pdf"], False), ("my latest screenshot", ["Screenshot 2026-01-05.png"], True), ("essay", ["essay.docx"], True),
    ("essay dot docx", ["essay.docx"], True), ("lap report final", ["Lab report final.docx"], False), ("run me", [], None), ("secret plan", [], None), ("private", [], None),
])
def test_finding_the_file(files, said, right, sure):
    found, is_sure = files.find(talk.file_name(said))
    if said == "lab report":  # the file called exactly that
        assert [f.name for f in found] == ["lab_report.pdf"] and is_sure
    elif not right:
        assert not (found and is_sure) and not {f.name for f in found} & {"run me.exe", "secret plan.ps1", "private.pdf"}
    else:
        assert sorted(f.name for f in found) == sorted(right) and is_sure is sure


def test_a_file_made_a_second_ago(files):
    (files.root / "poster idea.png").write_bytes(b"x")
    assert [f.name for f in files.find("poster idea")[0]] == ["poster idea.png"]


def test_only_your_folders_and_never_programs(files, tmp_path):
    with pytest.raises(FileError):
        files.by_hand(str(files.root / "run me.exe"))
    assert files.by_hand(str(tmp_path / "private.pdf")).by_hand  # you clicked it yourself
    f = files.find("essay")[0][0]
    files.keep["search_folders"] = [str(tmp_path / "nowhere")]
    with pytest.raises(FileError):
        files.read(f)
    files.keep["feature_file_search"] = False
    with pytest.raises(FileError, match="off"):
        files.find("essay")


def test_a_link_out_of_the_folder_is_not_followed(files, tmp_path):
    try:
        os.symlink(tmp_path / "private.pdf", files.root / "holiday.pdf")
    except OSError:
        pytest.skip("this account can't make links")
    assert files.find("holiday")[0] == []


# ------------------------------------------------------------- in an email
@pytest.fixture
def c(files):
    keep = {}
    comp = Composer(Post(), keep.get, keep.__setitem__, files=files)
    comp.root = files.root
    return comp


def attached(c):
    return [f.name for f in c.draft.files]


@pytest.mark.parametrize("said", [
    "send an email to maya@example.com the subject is lab and attach my lab report", "send an email to maya at example dot com with my lab report attached the subject is lab",
    "send my lab report to maya@example.com, subject lab", "email maya@example.com my lab report subject lab", "send an email to maya@example.com, attach the file called lab report, subject is lab",
])
def test_in_the_first_sentence(c, said):
    say = c.start_mail(said)
    assert attached(c) == ["lab_report.pdf"] and c.draft.subject == "Lab" and c.step == BODY and "Attached lab_report.pdf." in say.text
    c.hear("Here it is.")
    say = c.hear("that's it")
    assert "With lab_report.pdf attached." in say.text and "lab report pdf attached" in say.aloud
    c.hear("yes")
    assert c.mailer.sent[0][5] == [("lab_report.pdf", b"what's in School/lab_report.pdf")]


@pytest.mark.parametrize("said", ["attach my lab report", "can you attach the lab report please", "yo attach the file called lab report", "add my lab report as an attachment", "a touch my lab report", "You'll attach my lab report.", "And my lab report is an attachment."])
def test_while_you_dictate(c, said):
    c.start_mail("send an email to maya@example.com the subject is lab")
    c.hear("Hi Maya.")
    assert "Go on." in c.hear(said).text
    c.hear("See you soon.")
    assert attached(c) == ["lab_report.pdf"] and c.draft.body == "Hi Maya. See you soon." and c.step == BODY


@pytest.mark.parametrize("said", ["I attached the report.", "Attached is my report.", "Attach the photo to the form.", "Include the notes from monday.", "Attack the problem early.", "Add my notes to yours."])
def test_words_for_the_text_stay_in_the_text(c, said):
    c.start_mail("send an email to maya@example.com the subject is lab")
    c.hear(said)
    assert c.draft.body == said and not c.draft.files and c.step == BODY


def test_at_the_question_it_asks_again(c):
    c.start_mail("send an email to maya@example.com the subject is lab")
    c.hear("Hi.")
    c.hear("that's it")
    assert c.hear("attach the essay").text == "Attached essay.docx. Should I send it?" and not c.mailer.sent
    assert "Which one?" in c.hear("throw in my resume").text and c.step == PICK_FILE
    c.hear("yes")  # not an answer to "Which one?", and never a yes to sending
    assert not c.mailer.sent
    c.hear("resume")
    assert "Attached resume.pdf" in c.hear("the first one").text and c.step == REVIEW
    assert "isn't attached any more" in c.hear("remove the essay").text and attached(c) == ["resume.pdf"]
    assert "any more" in c.hear("don't attach it").text and attached(c) == []


def test_which_file_and_skip(c):
    say = c.start_mail("send maya@example.com an email with an attachment, subject lab")
    assert "Which file" in say.text and c.step == FILE
    assert "couldn't find" in c.hear("zebra crossing").text
    assert "Go ahead." in c.hear("skip").text and c.has_draft and not c.draft.files


def test_two_files(c):
    c.start_mail("send an email to maya@example.com with my lab report and the essay attached the subject is lab")
    assert attached(c) == ["lab_report.pdf", "essay.docx"] and c.step == BODY


def test_a_changed_file_is_asked_about_again(c):
    c.start_mail("send my essay to maya@example.com, subject lab, saying here you go")
    (c.root / "essay.docx").write_bytes(b"something else entirely")
    assert "was changed" in c.hear("yes").text and not c.mailer.sent and c.active
    c.hear("yes")
    assert c.mailer.sent[0][5] == [("essay.docx", b"something else entirely")]


def test_a_missing_file_stops_the_email(c):
    c.start_mail("send my essay to maya@example.com, subject lab, saying here you go")
    (c.root / "essay.docx").unlink()
    assert "can't read" in c.hear("yes").text and not c.mailer.sent


def test_too_big(c):
    with open(c.root / "movie night.mp4", "wb") as f:
        f.truncate(MOST_BYTES + 1)
    c.start_mail("send an email to maya@example.com, attach movie night, subject lab")
    assert "too big" in c.note and not c.draft.files


def test_the_attach_button(c, tmp_path):
    assert c.attach_path("x") is None
    c.start_mail("send an email to maya@example.com the subject is lab")
    c.hear("Hi.")
    c.attach_path(str(tmp_path / "private.pdf"))
    assert attached(c) == ["private.pdf"] and c.snapshot()["files"] == ["private.pdf"] and c.step == BODY
    c.drop_file(0)
    assert not c.draft.files


def test_messages_have_no_attachments(files):
    comp = Composer(Post(), {}.get, {}.__setitem__, chats={"whatsapp": Chat()}.get, files=files)
    comp.start_message("whatsapp", "maya", "hello")
    assert "only attach files to emails" in comp.hear("attach my essay").text


def test_what_gmail_gets():
    Smtp.log, keep = [], {}
    m = Mailer(keep.get, keep.__setitem__, connect=Smtp, vault=Vault)
    m.link("me@example.com", "abcdefghijklmnop")
    m.send(["maya@example.com"], [], [], "Lab", "Text", [("lab r\u00e9port.pdf", b"%PDF\x00\xff"), ("odd.zzz", b"1")])
    msg = Smtp.log[0][0]
    assert [(a.get_filename(), a.get_content_type(), a.get_payload(decode=True)) for a in msg.iter_attachments()] == \
        [("lab r\u00e9port.pdf", "application/pdf", b"%PDF\x00\xff"), ("odd.zzz", "application/octet-stream", b"1")]
    assert msg.get_body().get_content() == "Text\n" and HOST not in netguard._allowed_hosts


def test_the_card(qapp=None):
    from PySide6.QtWidgets import QApplication

    from emerus.ui.compose_card import ComposeCard

    app = QApplication.instance() or QApplication([])
    did = []
    card = ComposeCard(lambda *a: did.append(a))
    d = {"open": True, "kind": "mail", "to": ["maya@example.com"], "cc": [], "bcc": [], "subject": "Lab", "body": "Hi", "app": "", "chat": "", "step": BODY, "listening": True,
         "busy": False, "note": "", "need": "", "can_send": True, "options": [], "files": ["a.pdf", "b.pdf"]}
    card.show_draft(d)
    low = card.height()
    from PySide6.QtWidgets import QPushButton

    [b for b in card.findChildren(QPushButton) if b.accessibleName() == "Remove b.pdf"][0].click()
    assert did == [("drop_file", 1)]
    card.show_draft({**d, "files": []})
    assert card.height() < low and not card.files_label.isVisible()
    card.show_draft({**d, "kind": "message", "app": "WhatsApp", "chat": "Maya", "files": []})
    assert not card.b_attach.isVisible()
    card.close()
    app.processEvents()


def test_a_secret_looking_file_is_asked_about_first(files, monkeypatch):
    keep = {}
    comp = Composer(Post(), keep.get, keep.__setitem__, files=files)
    f = files.find("lab report")[0][0]
    f.name = "Passport_scan.pdf"
    monkeypatch.setattr(files, "find", lambda said: ([f], True))
    comp.start_mail("email maya at example dot com the subject is trip")
    say = comp.hear("attach my passport scan")
    assert "Passport_scan.pdf" in say.text and not comp.draft.files, say.text
    comp.hear("yes")
    assert [x.name for x in comp.draft.files] == ["Passport_scan.pdf"]

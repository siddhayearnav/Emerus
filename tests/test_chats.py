"""Which chat was meant, by sound. All names are made up."""

from datetime import date

import pytest

from emerus.assistant.understand import Understanding
from emerus.compose.chats import ChatList, Chats, read_all
from emerus.compose.session import ChatError, Composer
from emerus.compose.whatsapp import WhatsApp
from test_compose import Post, Screen

NAMES = ["Kavya", "Riya", "Priya", "Coding Club", "US Stocks", "Hrithik", "Joseph Marley", "Farhan Sheikh", "Gauri Naik", "Growth Fund 🚀",
         "Dhruv Chauhan", "Physics Batch 2", "Physics Batch 3", "Family Group", "Study Group", "Tanvi Deshpande", "Omkar Shinde"]


@pytest.mark.parametrize("heard,right", [
    ("Kavya", "Kavya"), ("US stock", "US Stocks"), ("Farhan Shake", "Farhan Sheikh"), ("Gorynayak", "Gauri Naik"), ("growth fund", "Growth Fund 🚀"),
    ("Grover Chauhan", "Dhruv Chauhan"), ("physics batch two", "Physics Batch 2"), ("Joseph Marly", "Joseph Marley")])
def test_misheard_but_clear(heard, right):
    found, sure = Chats(NAMES).match(heard)
    assert sure and found[0] == right


@pytest.mark.parametrize("heard", ["Book Club", "physics batch", "Rhea", "the group", "Jotis Malini", "Swimming Class"])
def test_not_clear_is_never_sure(heard):
    assert not Chats(NAMES).match(heard)[1]


def test_two_chats_that_sound_the_same_are_never_sure():
    found, sure = Chats(["Meera", "Mira", "Office"]).match("Mira")
    assert not sure and {"Meera", "Mira"} <= set(found)


def test_nothing_alike_and_no_names():
    assert Chats(NAMES).match("zebra xylophone kingdom") == ([], False)
    assert Chats([]).match("Kavya") == ([], False)
    assert Chats(["🚀", "Kavya"]).match("...") == ([], False)


def test_reading_a_long_list():
    names, at, now = [f"Chat {i}" for i in range(60)], [0], [0.0]

    def down():
        at[0] = min(at[0] + 7, 50)
        return True

    def sleep(s):
        now[0] += s

    rows = lambda: names[at[0]:at[0] + 10]  # noqa: E731
    assert read_all(rows, down, lambda: now[0], sleep, 60) == (names, True)
    at[0] = 0
    some, whole = read_all(rows, down, lambda: now[0], sleep, 0.3)
    assert len(some) < 60 and not whole  # time is up


@pytest.mark.parametrize("heard,right", [
    ("Hey Emerus, take Kavya saying I am late", "text Kavya saying I am late"), ("Hey Emerus, Jack Oliver Hayes saying I am late", "text Oliver Hayes saying I am late"),
    ("Hey Emerus, method group fund on WhatsApp", "message group fund on WhatsApp")])
def test_text_and_message_misheard(heard, right):
    assert Understanding().fix_transcript(heard).endswith(right)


@pytest.mark.parametrize("heard", ["Hey Emerus, take a note saying buy milk", "Hey Emerus, check my calendar", "Hey Emerus, take the note saying hi"])
def test_other_requests_stay(heard):
    assert "text" not in Understanding().fix_transcript(heard)


# ------------------------------------------------------------ with WhatsApp
class Phone(Screen):
    """Shows six chats at a time, like the real list. Search finds words that begin like this."""

    def __init__(self, chats):
        super().__init__()
        self.chats, self.top, self.front, self.searched = chats, 0, False, []

    def rows(self, h):
        if self.search:
            self.searched.append(self.search)
            return [x for x in self.chats if all(any(p.startswith(w) for p in x.lower().split()) for w in self.search.lower().split())]
        return self.chats[self.top:self.top + 6]

    def scroll(self, h, up):
        self.top = max(0, min(len(self.chats) - 6, self.top + (-3 if up else 3)))

    def in_front(self):
        return self.front


FILL = [f"{a} {b}" for a in ("Bhavesh", "Laundry", "Chess", "Movie") for b in ("One", "Uncle", "Team", "Pune")]


def phone(chats=FILL + NAMES, saved=None):
    t, s = [0.0], saved if saved is not None else {}
    w = WhatsApp(Phone(list(chats)), clock=lambda: t[0], sleep=lambda x: t.__setitem__(0, t[0] + x), known=ChatList(s.get, s.__setitem__, lambda: date(2026, 1, 9)))
    w.saved, w.t = s, t
    return w


ALL = {"whatsapp_chats": {"names": FILL + NAMES, "read": "2026-01-08"}}


def test_a_misheard_name_is_found_at_once_when_the_list_is_known():
    wa = phone(saved=dict(ALL))
    assert wa.find("Grover Chauhan") == ["Dhruv Chauhan"] and wa.sure
    assert wa.t[0] < 0.5 and not wa.d.searched
    wa.open("Dhruv Chauhan")
    assert wa.d.now == "Dhruv Chauhan"


def test_not_clear_is_asked_and_said_twice_is_searched():
    wa = phone(saved=dict(ALL))
    assert wa.find("Jotis Malini")[0] == "Joseph Marley" and not wa.sure
    wa.find("Jotis Malini")
    assert wa.d.searched


def test_the_real_name_never_goes_by_sound():
    wa = phone(saved=dict(ALL))
    assert wa.find("physics batch 3") == ["Physics Batch 3"] and wa.sure
    wa.d.chats.append("Book Club")  # a new chat
    assert wa.find("Book Club") == ["Book Club"]


def test_without_a_list_it_reads_one():
    wa = phone()
    assert wa.find("Gorynayak")[0] == "Gauri Naik"
    assert len(wa.known.names()) > 12 and wa.known.old  # it stopped as soon as it had the name
    assert wa.find("zebra xylophone kingdom") == []
    assert wa.known.names() and set(wa.known.names()) == set(FILL + NAMES) and not wa.known.old
    assert wa.d.top == 0  # the list is back at the top


def test_after_a_message_the_list_is_read_unless_you_use_whatsapp():
    wa = phone()
    wa.open("Kavya")
    wa.write("hello")
    wa.d.front = True
    wa.send("Kavya", "hello")
    assert wa._reading is None
    wa.d.front = False
    wa.write("hello")
    wa.send("Kavya", "hello")
    wa._reading.join(5)
    assert set(wa.known.names()) == set(FILL + NAMES) and wa.d.sent == [("Kavya", "hello")] * 2


def test_names_add_up_and_nothing_saved_is_fine():
    s = {"whatsapp_chats": {"names": ["Kavya", "Old Chat"], "read": "nonsense"}}
    k = ChatList(s.get, s.__setitem__, lambda: date(2026, 1, 9))
    assert k.old
    k.add(["Riya"])
    assert k.names() == ["Riya", "Kavya", "Old Chat"] and k.old
    k.add(["Kavya", "Riya"], whole=True)
    assert k.names() == ["Kavya", "Riya", "Old Chat"] and not k.old  # reading the list can miss one, so it stays...
    k.drop("Old Chat")
    assert k.names() == ["Kavya", "Riya"] and not k.old
    for bad in (None, [], {}, {"names": 3}):
        s["whatsapp_chats"] = bad
        assert k.names() == [] and k.old and k.match("Kavya") == ([], False)


def composer(wa):
    return Composer(Post(), wa.saved.get, wa.saved.__setitem__, chats={"whatsapp": wa}.get)


def test_a_guess_is_named_before_sending_and_learned_only_after():
    wa = phone(saved=dict(ALL))
    c = composer(wa)
    c.start_message("whatsapp", "Grover Chauhan", "I'm late")
    assert c.draft.chat == "Dhruv Chauhan" and not wa.d.sent and not wa.saved.get("chat_names")
    c.hear("yes")
    assert wa.d.sent == [("Dhruv Chauhan", "I'm late")] and list(wa.saved["chat_names"].values()) == ["Dhruv Chauhan"]


def test_unclear_asks_then_learns_what_you_picked():
    wa = phone(saved=dict(ALL))
    c = composer(wa)
    say = c.start_message("whatsapp", "Jotis Malini", "I'm late")
    assert "Joseph Marley" in say.text and say.text.endswith((".", "?")) and wa.d.now == "" and not wa.d.sent
    assert "Joseph Marley" in c.names()  # the speech model expects the answer
    c.hear("Joseph Marly")
    assert c.draft.chat == "Joseph Marley" and not wa.saved.get("chat_names")
    c.hear("yes")
    assert list(wa.saved["chat_names"].values()) == ["Joseph Marley"]
    c.start_message("whatsapp", "Jotis Malini", "hi")
    assert c.draft.chat == "Joseph Marley"


@pytest.mark.parametrize("heard,right", [("meer", "Maya"), ("Mire", "Maya"), ("Mollie", "Molly"), ("Manko", "Mayank")])
def test_short_names_other_tests_got_wrong(heard, right):
    """Too short to be sure, but the right one is offered."""
    assert right in Chats(["Maya", "Molly", "Mayank", *NAMES]).match(heard)[0]


def test_a_list_left_halfway_is_not_taken_for_all_of_it():
    """If it can't get to the top in time, the names it didn't see aren't forgotten."""
    many = [f"Person {i} {n}" for i in range(12) for n in FILL]
    wa = phone(many, {"whatsapp_chats": {"names": many, "read": "2025-01-01"}})
    wa.d.top = len(many) - 6
    wa._read(7, 6.0)
    assert set(wa.known.names()) == set(many) and wa.known.old
    wa._read(7, 90.0)
    assert set(wa.known.names()) == set(many) and not wa.known.old and wa.d.top == 0


def test_a_chat_that_is_gone_is_forgotten_when_you_ask_for_it():
    wa = phone(saved={"whatsapp_chats": {"names": ["Dhruv Chauhan", "Kavya"], "read": "2026-01-08"}})
    wa.d.chats, wa.d.open_row = ["Kavya"], lambda h, name, how: False
    with pytest.raises(ChatError, match="any more"):
        wa.open(wa.find("Grover Chauhan")[0])
    assert wa.known.names() == ["Kavya"] and not wa.d.sent


def test_two_chats_with_the_same_name_stop_it():
    wa = phone(["Dhruv Chauhan", "Kavya", "Dhruv Chauhan"], {"whatsapp_chats": {"names": ["Dhruv Chauhan", "Kavya"], "read": "2026-01-08"}})
    with pytest.raises(ChatError, match="can't tell them apart"):
        wa.open(wa.find("Grover Chauhan")[0])
    assert wa.d.now == ""


def test_search_results_are_not_saved_as_chats():
    """They can have a date stuck to the name."""
    wa = phone(["Kavya", "Kavya 12/03/2025"])
    wa.d.search = "kav"
    wa.find("Kavya")
    wa.d.search = "kav"
    wa._read(7, 5.0)
    assert wa.known.names() == []


def test_two_far_down_chats_with_the_same_name_stop_it_too():
    """The saved names have it once, but only a search shows both."""
    wa = phone([*FILL, *NAMES, "Quiz Team", "Quiz Team"], {"whatsapp_chats": {"names": [*FILL, *NAMES, "Quiz Team"], "read": "2026-01-08"}})
    for heard in ("quiz team", "Quizz Teem"):
        with pytest.raises(ChatError, match="Two chats are called Quiz Team"):
            wa.open(wa.find(heard)[0])
        assert wa.d.now == ""


def test_another_number_is_another_chat():
    from emerus.compose.chats import Chats, numbers
    for name, heard, sure in (("Physics Batch 2", "physics batch two", True), ("Physics Batch 2", "fizzix batch two", True), ("Physics Batch 2", "physics batch three", False),
                              ("Physics Batch 20", "physics batch 20", True), ("Physics Batch Twenty", "physics batch 21", False), ("Physics Batch 20", "physics batch 30", False),
                              ("Physics Batch 21", "physics batch 22", False), ("Physics Batch 12", "physics batch thirteen", False), ("Physics Batch 2", "physics batch 20", False),
                              ("Physics Batch 20", "physics batch 2", False), ("Physics Batch", "physics batch 2", False)):
        assert Chats([name, "Rohan Sen"]).match(heard)[1] == sure, (name, heard)
    for text, want in (("Batch 20", [20]), ("batch twenty", [20]), ("twenty-one", [21]), ("batch 2026", [2026]), ("two zero", [2, 0]), ("Class 9B", [9]), ("Maya", [])):
        assert numbers(text) == want, text

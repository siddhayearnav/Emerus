"""The daily checklist: saved tasks, a fresh start every day, and doing it all by voice."""

import os
from datetime import datetime, timedelta

import pytest

from emerus.assistant import checklist, routines
from emerus.assistant.actions import Intent, ValidationError, validate
from emerus.assistant.engine import Engine
from emerus.storage.db import Database

NOW = datetime(2026, 12, 16, 8, 0).astimezone()
TODAY, TOMORROW = NOW.date(), NOW.date() + timedelta(days=1)


@pytest.fixture
def db(tmp_path):
    d = Database(tmp_path / "c.db")
    yield d
    d.close()


@pytest.fixture
def eng(db):
    e = Engine(db, llm=None, clock=lambda: e.now)
    e.now = NOW
    return e


def titles(db, day=TODAY):
    return [t.title for t in db.checklist(day)]


def done(db, day=TODAY):
    return [t.title for t in db.checklist(day) if t.done]


# ---------------------------------------------------------------- what's saved
def test_tasks_and_checks_survive_a_restart(tmp_path):
    a = Database(tmp_path / "x.db")
    gym = a.add_checklist_task("Gym")
    a.add_checklist_task("Read")
    a.set_checklist_done(gym.id, TODAY, True)
    a.close()
    b = Database(tmp_path / "x.db")
    assert titles(b) == ["Gym", "Read"] and done(b) == ["Gym"]
    b.close()


def test_a_new_day_starts_unchecked_and_keeps_the_old_one(db):
    gym = db.add_checklist_task("Gym")
    db.set_checklist_done(gym.id, TODAY, True)
    assert titles(db, TOMORROW) == ["Gym"] and done(db, TOMORROW) == []
    db.set_checklist_done(gym.id, TOMORROW, True)
    db.set_checklist_done(gym.id, TOMORROW, False)
    assert done(db, TODAY) == ["Gym"] and done(db, TOMORROW) == []


def test_removing_a_task_keeps_its_history(db):
    gym = db.add_checklist_task("Gym")
    db.set_checklist_done(gym.id, TODAY, True)
    assert db.remove_checklist_task(gym.id) and not db.remove_checklist_task(gym.id)
    assert titles(db) == []
    assert db._conn.execute("SELECT COUNT(*) FROM checklist_done WHERE is_completed=1").fetchone()[0] == 1
    again = db.add_checklist_task("Gym")
    assert again.id != gym.id and done(db) == []


def test_no_duplicates(db):
    gym = db.add_checklist_task("Go to the gym")
    read = db.add_checklist_task("Read")
    assert db.add_checklist_task("  go to  the GYM. ") is None
    assert not db.rename_checklist_task(read.id, "go to the gym")
    assert db.rename_checklist_task(gym.id, "Go to the Gym")  # its own name, written differently
    assert titles(db) == ["Go to the Gym", "Read"]
    assert db.add_checklist_task("पढ़ना") and db.add_checklist_task("पढ़ने")  # only the vowel signs differ


def test_renaming_keeps_the_check(db):
    gym = db.add_checklist_task("Gym")
    db.set_checklist_done(gym.id, TODAY, True)
    db.rename_checklist_task(gym.id, "Workout")
    assert done(db) == ["Workout"]


def test_delete_everything(db):
    gym = db.add_checklist_task("Gym")
    db.set_checklist_done(gym.id, TODAY, True)
    assert db.delete_all_checklist() == 1
    assert titles(db) == [] and db._conn.execute("SELECT COUNT(*) FROM checklist_done").fetchone()[0] == 0


def test_an_older_database_gets_the_new_tables(tmp_path):
    a = Database(tmp_path / "x.db")
    a.add_reminder("Call Maya", NOW)
    a._conn.execute("DROP TABLE checklist_tasks")
    a._conn.execute("DROP TABLE checklist_done")
    a.close()
    b = Database(tmp_path / "x.db")
    assert b.pending_reminders()[0].text == "Call Maya" and b.add_checklist_task("Gym")
    b.close()


# ------------------------------------------------------------------- by voice
@pytest.mark.parametrize("said, title", [
    ("Add a task to my checklist: Go to the gym.", "Go to the gym"),
    ("Hey Emerus, add a task to my checklist, go to the gym", "Go to the gym"),
    ("add a task to my check list. Go to the gym", "Go to the gym"),
    ("add a new task to my daily checklist called go to the gym", "Go to the gym"),
    ("Add reading for 30 minutes to my daily tasks.", "Reading for 30 minutes"),
    ("can you please add meditation to my checklist", "Meditation"),
    ("put drink water on my checklist", "Drink water"),
    ("add play guitar to my checklist", "Play guitar"),
    ("add a daily task: call mom at 5 pm", "Call mom at 5 pm"),
    ("add remind me to breathe to my checklist", "Remind me to breathe"),
])
def test_adding(eng, said, title):
    reply = eng.handle(said)
    assert titles(eng.db) == [title], reply.text
    assert title in reply.aloud and not eng.db.pending_reminders()


def test_adding_twice_says_so(eng):
    eng.handle("add gym to my checklist")
    assert "already" in eng.handle("add Gym to my checklist").aloud
    assert titles(eng.db) == ["Gym"]


@pytest.mark.parametrize("answer, title", [("play guitar", "Play guitar"), ("No sugar.", "No sugar"), ("to stretch", "Stretch")])
def test_it_asks_what_to_add(eng, answer, title):
    assert eng.handle("add a task to my checklist").expects_answer
    eng.handle(answer)
    assert titles(eng.db) == [title] and not eng.has_pending


def test_adding_can_be_cancelled(eng):
    eng.handle("add a task to my checklist")
    eng.handle("never mind")
    assert titles(eng.db) == [] and not eng.has_pending


@pytest.fixture
def three(eng):
    for t in ("Go to the gym", "Reading for 30 minutes", "Meditation"):
        eng.db.add_checklist_task(t)
    return eng


@pytest.mark.parametrize("said", ["Mark gym as completed.", "mark the gym as done", "check off gym", "tick off go to the gym", "check gym off my checklist",
                                  "mark gym as complete on my checklist", "tick gym"])
def test_checking_off(three, said):
    reply = three.handle(said)
    assert done(three.db) == ["Go to the gym"], reply.text
    assert "Go to the gym" in reply.aloud and "2 left" in reply.aloud


@pytest.mark.parametrize("said", ["Uncheck reading.", "untick reading", "mark reading as not done", "mark reading as incomplete", "un-check reading on my checklist"])
def test_unchecking(three, said):
    three.db.set_checklist_done(2, TODAY, True)
    reply = three.handle(said)
    assert done(three.db) == [] and "Reading for 30 minutes" in reply.aloud


def test_all_done(three):
    three.handle("mark gym as done")
    three.handle("mark reading as done")
    assert "everything" in three.handle("mark meditation as done").aloud
    assert "already" in three.handle("mark meditation as done").aloud
    assert "everything" in three.handle("what's left on my checklist").aloud


@pytest.mark.parametrize("said", ["What's left on my checklist?", "what is left on my daily checklist today", "what tasks do I have left", "what do I still have to do on my checklist"])
def test_whats_left(three, said):
    three.handle("mark gym as done")
    reply = three.handle(said).aloud
    assert "2 tasks left" in reply and "Reading for 30 minutes" in reply and "gym" not in reply


@pytest.mark.parametrize("said", ["How many tasks have I completed today?", "how many tasks did I finish today", "how many daily tasks are done", "what have I done on my checklist"])
def test_how_many_done(three, said):
    three.handle("mark gym as done")
    assert "1 of 3" in three.handle(said).aloud


@pytest.mark.parametrize("said", ["read my checklist", "what's on my checklist", "show me my daily tasks", "how is my checklist going"])
def test_the_whole_list(three, said):
    reply = three.handle(said).aloud
    assert "0 of 3" in reply and "Meditation" in reply


@pytest.mark.parametrize("said", ["what's left on my checklist", "how many tasks have I completed today", "read my checklist", "mark gym as done on my checklist"])
def test_an_empty_list(eng, said):
    assert "checklist is empty" in eng.handle(said).aloud


@pytest.mark.parametrize("said", ["Remove meditation from my checklist.", "delete meditation from my daily tasks", "take meditation off my checklist", "remove the task meditation"])
def test_removing_asks_first(three, said):
    assert three.handle(said).expects_answer and len(titles(three.db)) == 3
    assert "Removed Meditation" in three.handle("yes").aloud
    assert titles(three.db) == ["Go to the gym", "Reading for 30 minutes"]


def test_removing_needs_a_yes(three):
    three.handle("remove meditation from my checklist")
    three.handle("no")
    assert len(titles(three.db)) == 3 and not three.has_pending


@pytest.mark.parametrize("said", ["rename meditation to morning walk on my checklist", "change meditation to morning walk in my checklist", "rename meditation to morning walk"])
def test_renaming(three, said):
    three.handle(said)
    assert titles(three.db)[2] == "Morning walk"


@pytest.mark.parametrize("answer", ["the second one", "2", "gym bag", "the bag"])
def test_alike_names_ask_which(three, answer):
    three.db.add_checklist_task("Pack gym bag")
    reply = three.handle("mark gym as completed")
    assert reply.expects_answer and "Go to the gym" in reply.text and "Pack gym bag" in reply.text and not done(three.db)
    three.handle(answer)
    assert done(three.db) == ["Pack gym bag"]


def test_the_exact_name_wins(three):
    three.db.add_checklist_task("Gym")
    three.handle("mark gym as completed")
    assert done(three.db) == ["Gym"]


def test_which_one_then_remove(three):
    three.db.add_checklist_task("Pack gym bag")
    three.handle("remove gym from my checklist")
    assert three.handle("first").expects_answer and len(titles(three.db)) == 4
    three.handle("yes")
    assert "Go to the gym" not in titles(three.db)


def test_which_one_gives_up(three):
    three.db.add_checklist_task("Pack gym bag")
    three.handle("mark gym as completed")
    for _ in range(6):
        three.handle("hmm blue")
    assert not three.has_pending and not done(three.db)


def test_misheard_and_differently_worded_names(three):
    for said, title in (("mark meditating as done", "Meditation"), ("mark jim as done on my checklist", "Go to the gym"),
                        ("mark reading for thirty minutes as done", "Reading for 30 minutes")):
        three.handle(said)
        assert title in done(three.db), said


def test_a_task_that_isnt_there(three):
    assert "couldn't find" in three.handle("mark swimming as done on my checklist").aloud
    assert "couldn't find" in three.handle("uncheck swimming").aloud
    assert not done(three.db)


def test_the_day_changes_while_emerus_runs(three):
    three.handle("mark gym as done")
    three.now = NOW + timedelta(days=1)
    assert "3 tasks left" in three.handle("what's left on my checklist").aloud
    assert done(three.db, TODAY) == ["Go to the gym"]


def test_two_things_at_once(three):
    three.handle("mark gym as done and uncheck reading")
    assert done(three.db) == ["Go to the gym"]
    three.handle("add stretching to my checklist and mark meditation as done")
    assert titles(three.db)[3] == "Stretching" and done(three.db) == ["Go to the gym", "Meditation"]


@pytest.mark.parametrize("said, action", [
    ("mark the physics assignment as done", "delete_deadline"), ("open task manager", "open_app"), ("remind me to check my checklist at 5 pm", "create_reminder"),
    ("play the checklist", "music_play"), ("check my calendar", "calendar_list"), ("add a deadline for the checklist on friday", "add_deadline"),
])
def test_other_requests_stay_what_they_were(three, said, action):
    three.setting = {"feature_deadlines": True}.get  # "mark ... as done" may be a deadline
    assert [s.action for s in three.understanding.plan(said)] == [action]


@pytest.mark.parametrize("said", ["how do I make a checklist in word", "mark is coming over", "mark that as done", "I have so many tasks today", "check the door", "he has a checklist for that"])
def test_talk_that_isnt_about_it(three, said):
    assert not [s for s in three.understanding.plan(said) if s.action.startswith("checklist")]


def test_without_the_wake_phrase(three):
    for said in ("what's left on my checklist", "mark gym as completed", "add yoga to my checklist"):
        assert three.is_request(said), said
    assert not three.is_request("uncheck the wallet thing")


def test_only_your_own_words_change_it():
    for a in ("checklist_add", "checklist_remove", "checklist_mark", "checklist_rename"):
        with pytest.raises(ValidationError):
            validate(Intent(a, {"title": "x", "target": "x"}, source="llm"))
    with pytest.raises(ValidationError):
        validate(Intent("checklist_add", {"title": "x" * 300}))


def test_routines_may_read_it_but_not_remove():
    assert routines.check_step("what's left on my checklist") is None
    assert routines.check_step("remove gym from my checklist")


def test_progress_words():
    assert checklist.progress([]) == (0, 0, 0)


# ------------------------------------------------------------------ the window
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture
def win(tmp_path, monkeypatch):
    pytest.importorskip("PySide6.QtWidgets")
    from PySide6.QtWidgets import QApplication

    from emerus.storage.settings import Settings
    from emerus.ui import main_window

    app = QApplication.instance() or QApplication([])
    day = {"now": NOW}
    monkeypatch.setattr(main_window, "now_local", lambda: day["now"])
    monkeypatch.setattr("emerus.ui.checklist_page.now_local", lambda: day["now"])
    db = Database(tmp_path / "w.db")
    hooks = {n: (lambda *_a: None) for n in main_window.Hooks.__dataclass_fields__}
    hooks.update(plugins=None, search=None, handoff=None, calendar=None, mailer=None)
    w = main_window.MainWindow(Settings(db), db, main_window.Hooks(**hooks))
    w.day = day
    w.show()
    w.go("Checklist")
    yield w
    w._refresh_timer.stop()
    w.hide()
    w.deleteLater()
    app.processEvents()
    db.close()


def type_task(w, title):
    w.check_input.setText(title)
    w.check_add.click()


def test_window_add_check_edit_remove(win):
    assert "No tasks yet" in win.check_left.text() and win.check_bar.value() == 0
    for t in ("Gym", "Read", "Gym"):
        type_task(win, t)
    assert titles(win.db) == ["Gym", "Read"] and not win.check_err.isHidden()  # the second Gym isn't added
    win.check_rows[1].box.click()
    assert done(win.db) == ["Gym"] and win.check_count.text() == "1/2 completed"
    assert win.check_left.text() == "50% · 1 task left" and win.check_bar.value() == 50
    assert win.check_rows[1].title.property("done") and not win.check_rows[2].title.property("done")
    win.check_rows[2].box.click()
    assert win.check_bar.value() == 100 and "All done" in win.check_left.text()
    win.check_rows[2].box.click()  # by mistake
    assert win.check_count.text() == "1/2 completed"
    win.check_rows[1].start_edit()
    win.check_rows[1].field.setText("Workout")
    win.check_rows[1].finish_edit()
    assert titles(win.db) == ["Workout", "Read"] and done(win.db) == ["Workout"]
    win.check_rows[1].remove.click()
    assert titles(win.db) == ["Read"] and win.check_count.text() == "0/1 completed"


def test_clicking_the_name_checks_it_off(win):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    type_task(win, "Gym")
    row = win.check_rows[1]
    QApplication.processEvents()  # lays it out
    for on in (["Gym"], []):
        QTest.mouseClick(win.windowHandle(), Qt.LeftButton, pos=row.title.mapTo(win, row.title.rect().center()))
        assert done(win.db) == on


def test_window_says_whats_wrong(win):
    type_task(win, "   ")
    assert not win.check_err.isHidden() and titles(win.db) == []
    type_task(win, "x" * 300)
    assert "too long" in win.check_err.text() and titles(win.db) == []


def test_window_starts_fresh_at_midnight(win):
    type_task(win, "Gym")
    win.check_rows[1].box.click()
    win.day["now"] = NOW + timedelta(days=1)
    for _ in range(5):  # it looks every 5 seconds
        win._second()
    assert win.check_count.text() == "0/1 completed" and not win.check_rows[1].box.isChecked()
    assert done(win.db, TODAY) == ["Gym"]


def test_window_keeps_what_youre_typing(win):
    type_task(win, "Gym")
    row = win.check_rows[1]
    row.start_edit()
    row.field.setText("Work")
    win.db.add_checklist_task("Read")  # said aloud meanwhile
    win.refresh()
    assert win.check_rows[1] is row and row.field.text() == "Work"
    row.cancel_edit()
    assert titles(win.db) == ["Gym", "Read"] and set(win.check_rows) == {1, 2}


def test_window_shows_what_voice_did(win):
    win.db.add_checklist_task("Gym")
    win.db.set_checklist_done(1, TODAY, True)
    assert win._snapshot() != win._seen
    win.refresh()
    assert win.check_rows[1].box.isChecked() and win.check_count.text() == "1/1 completed"


# ---------------------------------------------------------------- as the speech model writes it
@pytest.mark.parametrize("heard, before, after", [
    ("Mark Jamis completed.", [], ["Go to the gym"]),  # "mark gym as completed"
    ("Mark Jemis completed.", [], ["Go to the gym"]),
    ("Mark Jim is completed.", [], ["Go to the gym"]),
    ("Mark reading is done.", [], ["Reading"]),
    ("And check Jim.", ["Go to the gym"], []),  # "uncheck gym"
    ("And check reading.", ["Reading"], []),
    ("On check reading.", ["Reading"], []),
    ("Check reading.", [], ["Reading"]),
    ("Check gym.", ["Go to the gym"], ["Go to the gym"]),  # could be "uncheck gym" cut short: nothing changes
])
def test_misheard_checking(eng, db, heard, before, after):
    for name in ("Go to the gym", "Reading"):
        task = db.add_checklist_task(name)
        db.set_checklist_done(task.id, TODAY, name in before)
    eng.handle(heard)
    assert done(db) == after


def test_misheard_remove_and_rename(eng, db):
    db.add_checklist_task("Meditation")
    db.add_checklist_task("Reading")
    assert "say yes" in eng.handle("Remove meditation for my checklist.").text.lower()
    eng.handle("Yes.")
    eng.handle("Renee reading to read a book on my checklist.")
    assert titles(db) == ["Read a book"]


@pytest.mark.parametrize("text", ["check my email", "and check my email", "check the weather", "check my calendar", "check my battery"])
def test_checking_other_things_is_as_before(eng, db, text):
    before = eng.understanding.plan(text)
    db.add_checklist_task("Reading")
    assert eng.understanding.plan(text) == before

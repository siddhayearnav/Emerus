"""Follow-ups, repeating reminders, routines, file search, Pomodoro, plugins and phone handoff."""

import json
import urllib.request
import zipfile
from datetime import datetime, time, timedelta

import pytest

from emerus.assistant import filesearch, pomodoro, recurrence, routines, rules
from emerus.assistant.engine import Engine
from emerus.handoff import HandoffServer, is_local_client
from emerus.plugins import PluginManager
from emerus.storage.db import Database
from emerus.storage.settings import Settings

# Monday 21 December 2026, 9:00 AM local time
NOW = datetime(2026, 12, 21, 9, 0).astimezone()


class Clock:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t


@pytest.fixture
def env(tmp_path):
    db = Database(tmp_path / "e.db")
    cfg = Settings(db)
    clock = Clock(NOW)
    opened = []
    eng = Engine(db, clock=clock, setting=cfg.get, set_setting=cfg.set,
                 opener=lambda p, reveal: opened.append((p, reveal)))
    return eng, cfg, db, clock, opened, tmp_path


# ------------------------------------------------------------------ follow-ups
def test_move_that_to_5pm_keeps_the_day(env):
    eng, cfg, db, *_ = env
    eng.handle("remind me to call Maya tomorrow at 9 am")
    r = eng.handle("move that to 5pm")
    assert r.text == "Moved. I'll remind you to call Maya tomorrow at 5:00 PM."
    (rem,) = db.pending_reminders()
    assert rem.due_at.hour == 17 and rem.due_at.date() == NOW.date() + timedelta(days=1)


def test_move_to_another_day_keeps_the_time(env):
    eng, _, db, *_ = env
    eng.handle("remind me to call Maya tomorrow at 9 am")
    eng.handle("actually move it to friday")
    (rem,) = db.pending_reminders()
    assert rem.due_at.strftime("%A %H:%M") == "Friday 09:00"


def test_push_back_an_hour_and_ambiguous_time_asks(env):
    eng, _, db, *_ = env
    eng.handle("remind me to stretch in 20 minutes")
    eng.handle("push it back an hour")
    assert db.pending_reminders()[0].due_at == NOW + timedelta(minutes=80)
    r = eng.handle("change it to 6")
    assert r.expects_answer and "AM or" in r.text
    assert "6:00 PM" in eng.handle("pm").text


def test_cancel_it_confirms_first(env):
    eng, _, db, *_ = env
    eng.handle("remind me to water plants at 6 pm")
    r = eng.handle("cancel it")
    assert r.expects_answer and "water plants" in r.text
    assert len(db.pending_reminders()) == 1
    assert eng.handle("yes").text == "Deleted."
    assert db.pending_reminders() == []


def test_followup_without_recent_item(env):
    eng, _, _, clock, *_ = env
    assert "not sure which" in eng.handle("move that to 5pm").text
    eng.handle("remind me to read at 8 pm")
    clock.t = NOW + timedelta(minutes=6)  # the "that" pointer expires after 5 minutes
    assert "not sure which" in eng.handle("cancel it").text


def test_followup_on_deadline(env):
    eng, cfg, db, *_ = env
    cfg.set("feature_deadlines", True)
    eng.handle("essay due friday at 5 pm")
    r = eng.handle("move it to saturday")
    assert "Saturday at 5:00 PM" in r.text
    assert db.pending_deadlines()[0].due_at.strftime("%A") == "Saturday"


def test_snooze_after_reminder_fires(env):
    eng, _, db, clock, *_ = env
    eng.handle("remind me to take a break in 5 minutes")
    clock.t = NOW + timedelta(minutes=5)
    (r,) = db.due_reminders(clock.t)
    db.mark_fired(r.id)
    eng.note_fired(r)
    assert "10 minutes" in eng.handle("snooze").text
    (again,) = db.pending_reminders()
    assert again.due_at == clock.t + timedelta(minutes=10)


# ------------------------------------------------------------ repeating reminders
def test_parse_rules():
    assert recurrence.parse_rule("every weekday") == "weekdays"
    assert recurrence.parse_rule("every monday and thursday") == "days:0,3"
    assert recurrence.parse_rule("daily") == "daily"
    assert recurrence.parse_rule("every weekend") == "weekends"
    assert recurrence.parse_rule("on saturdays") == "days:5"
    assert recurrence.parse_rule("tomorrow at 9") is None


def test_next_occurrence_skips_weekend():
    fri_evening = datetime(2026, 12, 25, 20, 0).astimezone()
    nxt = recurrence.next_occurrence("weekdays", time(8, 0), fri_evening)
    assert nxt.strftime("%A %H:%M") == "Monday 08:00"


def test_create_repeating_reminder(env):
    eng, _, db, *_ = env
    r = eng.handle("remind me to stand up every weekday at 8")
    assert r.expects_answer and "AM or PM" in r.text
    r = eng.handle("am")
    assert "every weekday at 8:00 AM" in r.text
    (rem,) = db.pending_reminders()
    assert rem.repeat == "weekdays" and rem.due_at.strftime("%a %H:%M") == "Tue 08:00"
    assert "repeats every weekday" in eng.handle("what reminders do i have this week").text


def test_repeating_without_time_asks(env):
    eng, _, db, *_ = env
    r = eng.handle("remind me to journal every day")
    assert r.text == "What time, every day?"
    eng.handle("9 pm")
    assert db.pending_reminders()[0].due_at == NOW.replace(hour=21)


# -------------------------------------------------------------------- routines
def _routine(cfg, name="work mode", steps=("lock in for 50 minutes", "play focus"), **kw):
    cfg.set("feature_routines", True)
    cfg.set("feature_lockin", True)
    cfg.set("routines", [{"name": name, "steps": list(steps), **kw}])


def test_routine_runs_steps_in_order(env):
    eng, cfg, *_ = env
    _routine(cfg, steps=("lock in for 50 minutes", "remind me to stretch in 25 minutes"))
    r = eng.handle("start work mode")
    assert r.text.startswith("Starting work mode. Locked in until")
    assert "stretch" in r.text and r.after == "lockin"
    assert cfg.get("lockin_until")


def test_routine_skips_steps_that_need_an_answer(env):
    eng, cfg, db, *_ = env
    _routine(cfg, steps=("remind me to call mom tomorrow at 9",))
    r = eng.handle("run work mode")
    assert "needed an answer" in r.text and db.pending_reminders() == []
    assert not eng.has_pending


def test_routine_validation():
    assert routines.validate("work mode", ["lock in", "play lofi"], []) is None
    assert "built-in phrases" in routines.validate("x", ["format my hard drive"], [])
    assert "can't be used" in routines.validate("x", ["delete all reminders"], [])
    assert "already means" in routines.validate("lock in", ["play lofi"], [])


def test_scheduled_routine_due():
    rs = routines.load([{"name": "morning", "steps": ["brief me"], "time": "08:30", "days": "weekdays"}])
    assert routines.due(rs, NOW) and not routines.due(rs, NOW.replace(hour=10))
    rs[0]["last_run"] = NOW.date().isoformat()
    assert not routines.due(rs, NOW)


def test_routines_off_by_default(env):
    eng, cfg, *_ = env
    cfg.set("routines", [{"name": "work mode", "steps": ["lock in"]}])
    assert "Starting work mode" not in eng.handle("start work mode").text  # treated as an ordinary phrase
    assert "turned off" in eng.handle("what routines do i have").text


# ----------------------------------------------------------------- file search
def _docx(path, text):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("word/document.xml", f"<w:document xmlns:w='x'><w:body><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:body></w:document>")


@pytest.fixture
def search_env(env):
    eng, cfg, db, clock, opened, tmp = env
    docs = tmp / "Documents"
    (docs / "School").mkdir(parents=True)
    (docs / "School" / "physics notes week 3.txt").write_text("momentum and impulse")
    _docx(docs / "School" / "chem lab.docx", "titration results and physics constants")
    (docs / "budget.csv").write_text("rent,food")
    (docs / "tool.exe").write_bytes(b"MZ")
    cfg.set("feature_file_search", True)
    cfg.set("search_folders", [str(docs)])
    idx = filesearch.SearchIndex(tmp / "search.db")
    idx.update([str(docs)])
    eng.search = idx
    return eng, cfg, idx, opened, docs


def test_search_finds_by_name_and_content(search_env):
    eng, cfg, idx, opened, docs = search_env
    r = eng.handle("find my physics notes")
    assert r.expects_answer and "physics notes week 3.txt" in r.text
    r = eng.handle("open 1")
    assert r.text == "Opening physics notes week 3.txt."
    assert opened[-1] == (str(docs / "School" / "physics notes week 3.txt"), False)
    eng.handle("search for titration")
    assert "chem lab.docx" in eng.search.search(filesearch.parse_query("titration", NOW), [str(docs)])[0].name


def test_search_never_opens_programs(search_env):
    eng, cfg, idx, opened, docs = search_env
    eng.handle("find tool")
    r = eng.handle("open it")
    assert "not programs" in r.text and opened == []


def test_search_time_filter_and_kinds():
    q = filesearch.parse_query("my physics notes from last week", NOW)
    assert q.terms == ["physics"] and ".docx" in q.exts
    assert q.since.strftime("%a %d") == "Mon 14" and q.until.strftime("%a %d") == "Mon 21"


def test_search_respects_removed_folder(search_env):
    eng, cfg, idx, opened, docs = search_env
    cfg.set("search_folders", [str(docs / "School")])
    assert idx.search(filesearch.parse_query("budget", NOW), cfg.get("search_folders")) == []


def test_search_index_delete(search_env, tmp_path):
    _, _, idx, _, _ = search_env
    idx.delete()
    assert not (tmp_path / "search.db").exists()


# -------------------------------------------------------------------- pomodoro
def test_pomodoro_cycle_with_lockin(env):
    eng, cfg, db, clock, *_ = env
    cfg.set("feature_pomodoro", True)
    cfg.set("feature_lockin", True)
    r = eng.handle("start a pomodoro")
    assert "until 9:25 AM" in r.text and r.after == "lockin"
    assert cfg.get("pomodoro_owns_lockin")
    clock.t = NOW + timedelta(minutes=25)
    (ev,) = pomodoro.tick(cfg.get, cfg.set, db, clock.t)
    assert "5 minute break" in ev.message
    assert eng.apply_pomodoro_lock(ev, clock.t) == "unlock" and cfg.get("lockin_until") == ""
    clock.t += timedelta(minutes=5)
    (ev,) = pomodoro.tick(cfg.get, cfg.set, db, clock.t)
    assert "Round 2 of 4" in ev.message and eng.apply_pomodoro_lock(ev, clock.t) == "lockin"
    assert "25 minutes" in pomodoro.report_text(db, clock.t)
    r = eng.handle("stop the pomodoro")
    assert r.after == "unlock"


def test_pomodoro_catches_up_after_sleep(env):
    eng, cfg, db, clock, *_ = env
    cfg.set("feature_pomodoro", True)
    eng.handle("start a 25 minute pomodoro for 2 rounds")
    events = pomodoro.tick(cfg.get, cfg.set, db, NOW + timedelta(hours=3))
    assert events[-1].finished and "2 rounds" in events[-1].message
    assert pomodoro.week_stats(db, NOW).pomodoros == 2


def test_lockin_counts_as_focus_time(env):
    eng, cfg, db, clock, *_ = env
    cfg.set("feature_lockin", True)
    cfg.set("feature_pomodoro", True)
    eng.handle("lock in")
    clock.t = NOW + timedelta(minutes=90)
    eng.handle("unlock")
    assert "1 hour 30 minutes" in eng.handle("focus stats").text


def test_weekly_report_due(env):
    _, cfg, *_ = env
    cfg.set("feature_pomodoro", True)
    assert pomodoro.weekly_report_due(cfg.get, NOW)
    cfg.set("focus_report_last", pomodoro.week_start(NOW).date().isoformat())
    assert not pomodoro.weekly_report_due(cfg.get, NOW + timedelta(days=2))


# --------------------------------------------------------------------- plugins
PLUGIN = '''
NAME = "Greeter"
PHRASES = [r"^say hi to (?P<who>\\w+)$"]
def handle(text, match, ctx):
    return "Hi, " + match.group("who") + "!"
'''


@pytest.fixture
def plug_env(env):
    eng, cfg, db, clock, opened, tmp = env
    mgr = PluginManager(tmp, cfg.get, cfg.set, db=db, clock=clock)
    (mgr.folder / "greeter.py").write_text(PLUGIN)
    eng.plugins = mgr
    return eng, cfg, mgr


def test_plugin_needs_feature_and_approval(plug_env):
    eng, cfg, mgr = plug_env
    mgr.scan()
    assert mgr.plugins[0].status == "new"
    assert "can't do that" in eng.handle("say hi to Sam").text
    cfg.set("feature_plugins", True)
    assert mgr.approve("greeter.py") is None
    assert eng.handle("say hi to Sam").text == "Hi, Sam!"


def test_changed_plugin_is_unapproved(plug_env):
    eng, cfg, mgr = plug_env
    cfg.set("feature_plugins", True)
    mgr.approve("greeter.py")
    (mgr.folder / "greeter.py").write_text(PLUGIN + "\n# edited\n")
    mgr.scan()
    assert mgr.plugins[0].status == "changed"
    assert "can't do that" in eng.handle("say hi to Sam").text


def test_builtins_beat_plugins(plug_env):
    eng, cfg, mgr = plug_env
    (mgr.folder / "greedy.py").write_text('PHRASES=[r".*"]\ndef handle(t, m, c):\n    return "hijacked"\n')
    cfg.set("feature_plugins", True)
    mgr.approve("greedy.py")
    assert eng.handle("what time is it").text.startswith("It's")


def test_plugin_errors_are_contained(plug_env):
    eng, cfg, mgr = plug_env
    (mgr.folder / "broken.py").write_text('PHRASES=[r"^boom$"]\ndef handle(t, m, c):\n    raise RuntimeError("x")\n')
    cfg.set("feature_plugins", True)
    mgr.approve("broken.py")
    assert "had a problem" in eng.handle("boom").text


def test_example_plugins_load(plug_env):
    eng, cfg, mgr = plug_env
    cfg.set("feature_plugins", True)
    assert mgr.install_examples() >= 2
    for p in list(mgr.plugins):
        assert mgr.approve(p.file) is None, p.file
    assert eng.handle("flip a coin").text in ("Heads.", "Tails.")
    assert "days until" in eng.handle("how many days until january 1").text


# --------------------------------------------------------------- phone handoff
def test_handoff_requires_key():
    srv = HandoffServer(lambda: "secret-key", port=0)
    ok, _ = srv.start()
    assert ok
    port = srv._httpd.server_address[1]
    try:
        srv.push("Emerus reminder", "Reminder: call Maya")
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/events?t=wrong")
        assert e.value.code == 403
        data = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}/events?t=secret-key&since=0").read())
        assert data["events"][0]["text"] == "Reminder: call Maya"
        page = urllib.request.urlopen(f"http://127.0.0.1:{port}/?t=secret-key").read().decode()
        assert "EMERUS" in page
    finally:
        srv.stop()
    assert srv.events_since(0) == []  # kept in memory only, cleared on stop


@pytest.mark.parametrize("addr,ok", [("192.168.1.20", True), ("10.0.0.5", True), ("127.0.0.1", True),
                                     ("8.8.8.8", False), ("fe80::1", True), ("::ffff:192.168.0.2", True)])
def test_handoff_local_clients_only(addr, ok):
    assert is_local_client(addr) == ok


def test_followup_rules():
    assert rules.match("move that to 5pm").args == {"when_text": "5pm"}
    assert rules.match("push it back 30 minutes").args == {"shift_minutes": 30}
    assert rules.match("make it an hour earlier").args == {"shift_minutes": -60}
    assert rules.match("scrap that").action == "followup_cancel"
    assert rules.match("start a 50 minute pomodoro").args == {"minutes": 50}


# ------------------------------------------------- works with no language model
def test_alarm_phrases_without_llm(env):
    eng, _, db, *_ = env
    assert eng.llm is None
    assert eng.handle("set an alarm for 7 am tomorrow").text == "Alarm set for tomorrow at 7:00 AM."
    assert rules.match("what is on my schedule").action == "daily_brief"

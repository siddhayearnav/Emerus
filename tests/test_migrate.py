import sys
from datetime import timedelta
from pathlib import Path

from emerus import paths
from emerus.storage.db import Database, now_local
from emerus.storage.migrate import merge_old_data
from emerus.storage.settings import Settings


def _old(folder: Path, **settings) -> Database:
    folder.mkdir(parents=True)
    db = Database(folder / "emerus.db")
    for k, v in settings.items():
        db.set_setting(k, v)
    return db


def test_switches_from_both_copies_stay_on(tmp_path):
    normal, private, new = tmp_path / "normal", tmp_path / "private", tmp_path / "new"
    # Left open, so the changes are still in the -wal file, as with a running Emerus.
    a = _old(normal, feature_app_launcher=True, feature_dnd=False, hotkey="Ctrl+Alt+E")
    b = _old(private, feature_dnd=True, feature_lockin=True, hotkey="Ctrl+Alt+J", lockin_until="on")
    due = now_local() + timedelta(days=1)
    a.add_reminder("call Maya", due)
    b.add_reminder("call Maya", due)
    b.add_reminder("water plants", due)
    (private / "my_commands.json").write_text("{}")
    before = (private / "emerus.db").read_bytes()

    new.mkdir()
    db = Database(new / "emerus.db")
    assert merge_old_data(db, [normal, private, tmp_path / "missing"]) == 2
    s = Settings(db)
    assert s.get("feature_app_launcher") and s.get("feature_dnd") and s.get("feature_lockin")
    assert s.get("hotkey") == "Ctrl+Alt+E"
    assert s.get("lockin_until") == ""  # doesn't lock you in by surprise
    assert sorted(r.text for r in db.pending_reminders()) == ["call Maya", "water plants"]
    assert (new / "my_commands.json").exists()
    assert (private / "emerus.db").read_bytes() == before

    # Close and reopen: on stays on, and what you turn off later stays off.
    s.set("feature_dnd", False)
    s.set("feature_routines", True)
    db.close()
    db = Database(new / "emerus.db")
    assert merge_old_data(db, [normal, private]) == 0
    s = Settings(db)
    assert s.get("feature_lockin") and s.get("feature_routines") and not s.get("feature_dnd")


def test_copy_found_later_never_overrides_current_choice(tmp_path):
    _old(tmp_path / "old", feature_dnd=True, feature_lockin=True)
    db = Database(tmp_path / "emerus.db")
    db.set_setting("feature_dnd", False)
    assert merge_old_data(db, [tmp_path / "old"]) == 1
    assert db.get_setting("feature_dnd") is False and db.get_setting("feature_lockin") is True


def test_broken_old_copy_does_not_stop_emerus(tmp_path):
    (tmp_path / "bad").mkdir()
    (tmp_path / "bad" / "emerus.db").write_bytes(b"not a database" * 100)
    _old(tmp_path / "good", feature_dnd=True)
    db = Database(tmp_path / "emerus.db")
    assert merge_old_data(db, [tmp_path / "bad", tmp_path / "good"]) == 1
    assert db.get_setting("feature_dnd") is True


def test_windows_data_folder_is_not_in_appdata(tmp_path, monkeypatch):
    monkeypatch.delenv("EMERUS_DATA_DIR", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "AppData" / "Local"))
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(paths.Path, "home", classmethod(lambda cls: tmp_path))
    private = tmp_path / "AppData/Local/Packages/Claude_x/LocalCache/Local/Emerus"
    private.mkdir(parents=True)
    assert paths.data_dir() == tmp_path / ".emerus"
    assert paths.old_data_dirs() == [tmp_path / "AppData/Local/Emerus", private]

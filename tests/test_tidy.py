"""Sorting and moving files: what's understood, what's asked, what moves, and putting it back."""

import os
import time
from datetime import datetime, timedelta

import pytest

from emerus.assistant import rules, tidy
from emerus.assistant.actions import Intent, ValidationError, validate
from emerus.assistant.engine import Engine
from emerus.assistant.tidy import FileSorter
from emerus.storage.db import Database
from emerus.storage.settings import DEFAULTS

NAMES = ["a.png", "b.jpg", "Screenshot 2026-12-01.png", "essay.docx", "physics notes.pdf", "maths.pdf", "song.mp3",
         "setup.exe", "bundle.zip", "strange.xyz", "game.lnk", "film.mp4.crdownload"]


@pytest.fixture
def home(tmp_path):
    root = tmp_path / "home"
    for d in ("Downloads", "Desktop", "Documents", "Pictures"):
        (root / d).mkdir(parents=True)
    for n in NAMES:
        (root / "Downloads" / n).write_text(n)
    (root / "Downloads" / "Project").mkdir()
    (root / "Downloads" / "Project" / "inside.png").write_text("x")
    return root


@pytest.fixture
def engine(tmp_path, home):
    settings = dict(DEFAULTS)
    clock = {"now": datetime.now().astimezone()}
    places = lambda: {d.lower(): home / d for d in ("Downloads", "Desktop", "Documents", "Pictures")}  # noqa: E731
    e = Engine(Database(tmp_path / "t.db"), setting=settings.get, set_setting=settings.__setitem__, clock=lambda: clock["now"],
               files=FileSorter(tmp_path / "note.json", places))
    e.test_clock, e.test_settings = clock, settings
    return e


def tree(root):
    return {str(p.relative_to(root)): p.read_text() for p in root.rglob("*") if p.is_file()}


def test_nothing_moves_without_a_yes(engine, home):
    before = tree(home)
    r = engine.handle("clean up my downloads")
    assert r.expects_answer and "Go ahead?" in r.text and "2 into PDFs" in r.text
    assert tree(home) == before
    assert "left everything" in engine.handle("no").text and tree(home) == before


def test_sort_and_put_back(engine, home):
    before = tree(home)
    engine.handle("sort my downloads folder")
    r = engine.handle("yes")
    d = home / "Downloads"
    assert "moved 9 files" in r.text and r.after == "files_moved"
    assert (d / "Pictures" / "a.png").exists() and (d / "PDFs" / "maths.pdf").exists() and (d / "Installers" / "setup.exe").exists()
    for stays in ("strange.xyz", "game.lnk", "film.mp4.crdownload", "Project/inside.png"):
        assert (d / stays).exists()
    r = engine.handle("put them back")
    assert "9 files back" in r.text and tree(home) == before
    assert sorted(p.name for p in d.iterdir() if p.is_dir()) == ["Project"]  # its empty folders are gone
    assert "haven't moved" in engine.handle("put them back").text


def test_undo_that_means_the_files_only_when_they_were_last(engine, home):
    before = tree(home)
    engine.handle("clean up my downloads")
    engine.handle("yes")
    engine.handle("remind me to call mom tomorrow at 5 pm")
    assert "Cancel the reminder" in engine.handle("undo that").text
    engine.handle("no")
    engine._last, engine._files_at = None, engine.clock()
    engine.handle("undo that")
    assert tree(home) == before


def test_change_of_plan(engine, home):
    engine.handle("clean up my downloads")
    r = engine.handle("only the pictures")
    assert r.expects_answer and "3 files" in r.text
    r = engine.handle("no, not the screenshots")
    assert "2 files" in r.text
    r = engine.handle("by month instead")
    assert datetime.now().strftime("%Y-%m") in r.text and "9 files" in r.text
    r = engine.handle("yes but leave the PDFs alone")
    assert r.expects_answer and "7 files" in r.text
    engine.handle("go ahead")
    assert (home / "Downloads" / "maths.pdf").exists()


def test_never_replaces(engine, home):
    (home / "Documents" / "maths.pdf").write_text("mine")
    engine.handle("move the pdfs from downloads to documents")
    engine.handle("yes")
    assert (home / "Documents" / "maths.pdf").read_text() == "mine"
    assert (home / "Documents" / "maths (2).pdf").read_text() == "maths.pdf"
    engine.handle("put the files back")
    assert (home / "Documents" / "maths.pdf").read_text() == "mine" and (home / "Downloads" / "maths.pdf").read_text() == "maths.pdf"


def test_a_file_that_changed_since_is_left(engine, home):
    engine.handle("move the pdfs from downloads to documents")
    (home / "Downloads" / "maths.pdf").write_text("still being written")
    r = engine.handle("yes")
    assert "moved 1 file" in r.text and "maths.pdf" in r.text and (home / "Downloads" / "maths.pdf").exists()


def test_new_folder_and_names(engine, home):
    engine.handle("put my physics files from downloads in a folder called school work")
    engine.handle("yes")
    assert (home / "Downloads" / "School work" / "physics notes.pdf").exists()


@pytest.mark.parametrize("name", ["..", "../../etc", "C:\\Windows", "con", "...", "a/b"])
def test_folder_name_cannot_point_elsewhere(name):
    out = tidy.folder_name(name)
    assert not any(c in out for c in "/\\:.") and out.lower() != "con"


def test_older_than(engine, home):
    old = time.time() - 90 * 86400
    os.utime(home / "Downloads" / "a.png", (old, old))
    r = engine.handle("move pictures older than 2 months from downloads to pictures")
    assert "1 file " in r.text and "a.png" in r.text


def test_a_link_out_of_your_folders_is_refused(engine, home, tmp_path):
    (tmp_path / "elsewhere").mkdir()
    try:
        (home / "Downloads" / "PDFs").symlink_to(tmp_path / "elsewhere", target_is_directory=True)
    except OSError:
        pytest.skip("links need extra rights here")
    engine.handle("clean up my downloads")
    engine.handle("yes")
    assert not list((tmp_path / "elsewhere").iterdir()) and (home / "Downloads" / "maths.pdf").exists()


def test_cut_off_halfway_can_be_undone(engine, home, monkeypatch):
    before, real, n = tree(home), os.rename, []

    def rename(a, b):
        n.append(a)
        if len(n) == 4:
            raise KeyboardInterrupt  # Emerus is stopped here
        real(a, b)

    engine.handle("clean up my downloads")
    monkeypatch.setattr(tidy.os, "rename", rename)
    with pytest.raises(KeyboardInterrupt):
        engine.handle("yes")
    monkeypatch.setattr(tidy.os, "rename", real)
    r = engine.handle("put the files back")
    assert "3 files back" in r.text and tree(home) == before


def test_undo_is_forgotten_after_a_week(engine, home, tmp_path):
    engine.handle("clean up my downloads")
    engine.handle("yes")
    engine.test_clock["now"] += timedelta(days=8)
    assert "haven't moved" in engine.handle("put the files back").text and not (tmp_path / "note.json").exists()


def test_asks_which_folder(engine):
    assert "Which folder" in engine.handle("organize my files").text
    assert "Go ahead?" in engine.handle("downloads").text


def test_switch(engine):
    engine.test_settings["feature_file_sorting"] = False
    assert "turned off" in engine.handle("clean up my downloads").text


def test_only_your_folders():
    for args in ({"folder": "windows"}, {"folder": "downloads,c:\\"}, {"to": "system32"}):
        with pytest.raises(ValidationError):
            validate(Intent("move_files", args))


@pytest.mark.parametrize("said", ["clean up my room", "clean the kitchen", "move that to 5pm", "put my shoes on", "sort it out", "put the kettle on",
                                  "put my music on", "move my meeting to friday", "organize my thoughts", "put on some music", "move to the desktop",
                                  "bring the music back", "put it back", "put my phone on the table"])
def test_not_about_files(said):
    assert tidy.match(rules.normalize(said)) is None


def test_onedrive_is_mentioned(tmp_path):
    one = tmp_path / "OneDrive" / "Documents"
    p = tidy.Plan([tidy.Move(tidy.File(tmp_path / "Downloads" / "a.pdf", 1, 1), one)], [tmp_path / "Downloads"], "")
    assert "OneDrive" in tidy.describe(p)[0]

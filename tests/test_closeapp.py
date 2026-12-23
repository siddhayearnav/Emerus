import sys

import pytest

from emerus.assistant import closeapp as ca
from emerus.assistant import rules
from emerus.assistant.engine import Engine
from emerus.assistant.understand import Understanding
from emerus.storage.db import Database

U = Understanding()


class System:
    def __init__(self, stubborn=()):
        self.open = [ca.Window(1, 10, "chrome", "Google Chrome", "Inbox"), ca.Window(2, 10, "chrome", "Google Chrome", "News"),
                     ca.Window(3, 11, "spotify", "Spotify", "Spotify Premium"), ca.Window(4, 12, "winword", "Microsoft Word", "Essay about Spotify"),
                     ca.Window(5, 13, "applicationframehost", "Application Frame Host", "Calculator"),
                     ca.Window(6, 14, "msedge", "Microsoft Edge", "Discord")]
        self.stubborn = stubborn

    def windows(self):
        return list(self.open)

    def ask_to_close(self, hwnd):
        if hwnd not in self.stubborn:
            self.open = [w for w in self.open if w.hwnd != hwnd]

    def is_open(self, hwnd):
        return any(w.hwnd == hwnd for w in self.open)


def engine(tmp_path, s):
    t = [0.0]
    e = Engine(Database(tmp_path / "c.db"), setting={}.get, understanding=U,
               closer=ca.AppCloser(s, sleep=lambda x: t.__setitem__(0, t[0] + x), clock=lambda: t[0]))
    return e, lambda: {w.hwnd for w in s.open}


@pytest.mark.parametrize("said,reply,left", [
    ("Close Spotify.", "Closed Spotify.", {1, 2, 4, 5, 6}),
    ("close sport event", "Closed Spotify.", {1, 2, 4, 5, 6}),
    ("can you quit chrome please", "Closed Google Chrome.", {3, 4, 5, 6}),
    ("close Word", "Closed Microsoft Word.", {1, 2, 3, 5, 6}),
    ("close the calculator app", "Closed Calculator.", {1, 2, 3, 4, 6}),
    ("close Chrome and Spotify", "Closed Google Chrome. Closed Spotify.", {4, 5, 6}),
    ("close Discord", "Discord isn't open.", {1, 2, 3, 4, 5, 6}),  # a tab titled Discord isn't the app
    ("close Emerus", "To close me, right-click my tray icon and choose Quit Emerus.", {1, 2, 3, 4, 5, 6}),
])
def test_close(tmp_path, said, reply, left):
    e, rest = engine(tmp_path, System())
    assert e.handle(said).text == reply
    assert rest() == left


def test_unsaved_work_is_reported_not_forced(tmp_path):
    e, rest = engine(tmp_path, System(stubborn=(4,)))
    assert "still open" in e.handle("close word").text and 4 in rest()


def test_ambiguous_name_asks(tmp_path):
    e, rest = engine(tmp_path, System())
    r = e.handle("close Microsoft")
    assert r.expects_answer and rest() == {1, 2, 3, 4, 5, 6}
    assert e.handle("the first one").text == "Closed Microsoft Word."
    assert rest() == {1, 2, 3, 5, 6}


@pytest.mark.parametrize("text", ["shut down the computer", "close this window", "close everything", "close all apps", "close your eyes",
                                  "close the door", "kill the lights", "close it"])
def test_not_an_app(text):
    m = rules.match(text)
    assert m is None or m.action != "close_app"


@pytest.mark.parametrize("text,action", [("kill the music", "music_stop"), ("exit lock in", "lockin_off"), ("quit the pomodoro", "pomodoro_stop"),
                                         ("shut the music off", "music_stop"), ("close the microphone", "pause_listening")])
def test_other_commands_still_win(text, action):
    m = rules.match(text)
    assert (m.action if m else U.guess(text)[0]) == action


def test_with_other_steps():
    acts = lambda t: [(i.action, i.args.get("name") or i.args.get("query")) for i in U.plan(t)]  # noqa: E731
    assert acts("close chrome and lock in") == [("close_app", "chrome"), ("lockin_on", None)]
    assert acts("play lofi and close chrome") == [("music_play", "lofi"), ("close_app", "chrome")]
    assert acts("play Drive and close your eyes") == [("music_play", "Drive and close your eyes")]


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_closes_a_real_window():
    """Opens a small window of its own in another process and closes only that one."""
    import subprocess
    import time

    p = subprocess.Popen([sys.executable, "-c", "import tkinter as t; r=t.Tk(); r.title('Emerus close test'); r.after(15000, r.destroy); r.mainloop()"])
    try:
        s = ca.WindowsApps()
        only = lambda: [w for w in ca.WindowsApps.windows(s) if w.title == "Emerus close test"]  # noqa: E731
        for _ in range(50):
            if only():
                break
            time.sleep(0.2)
        assert len(only()) == 1
        s.windows = only
        name = only()[0].app
        assert ca.AppCloser(s).close(name).status == ca.CLOSED
        p.wait(timeout=5)
    finally:
        if p.poll() is None:
            p.terminate()

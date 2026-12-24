"""Finds a chat in the WhatsApp app, puts your words in its message box, and presses Send after your yes.

It works in WhatsApp's own window while you use another one: nothing comes to the front, your mouse
doesn't move and your keyboard stays yours. It uses the names and boxes screen readers see (UI
Automation), and sends letters to WhatsApp's window only. It never reads your messages: the only
things it looks at are chat names, the box it types in, and the name at the top of the open chat.

Before Send it checks two things again: the right chat is open, and the box holds exactly your text.
"""

from __future__ import annotations

import logging
import os
import re
import sys
import threading
import time
import unicodedata
from typing import Callable, Optional

from emerus.compose.chats import ChatList, Chats, each_word, read_all
from emerus.compose.session import ChatError

log = logging.getLogger("emerus.whatsapp")

LOOK = 4.0  # seconds to wait for something to show up
OLD_LIST = 1.2  # seconds after typing in the search box that the list can still be the old one
SEARCHING = 4.0  # nothing in the list for this long: nobody found
START = 15.0  # seconds WhatsApp may take to start
SEARCH_BOX = re.compile(r"^search\b(?!.*\bresults?\b)", re.I)
MESSAGE_BOX = re.compile(r"^type a message", re.I)
SEND = re.compile(r"^send$", re.I)
CLEAR = re.compile(r"^(?:cancel search|clear search|clear|back)$", re.I)
OWN = re.compile(r"^(.+?)\s*\([^()]+\)$")  # "Maya (You)"
MOST_FOUND = 5
READ_NOW = 12.0  # seconds to look through the chat list while you wait
ALMOST = 0.15  # a name that sounds this close ends the search early
READ_LATER = 90.0  # ...and when you don't


def plain(name: str) -> str:
    """For comparing names: no accents, emoji, invisible marks or capitals."""
    s = "".join(c for c in unicodedata.normalize("NFKD", name) if unicodedata.category(c)[0] in "LNZ")
    return re.sub(r"\s+", " ", s).strip().casefold()


def one_line(text: str) -> str:
    """Enter would send a message in WhatsApp, so line breaks become spaces."""
    return re.sub(r"\s+", " ", text).strip()


def without_time(cell: str, time_: str) -> str:
    """"Maya 6:02 pm" -> "Maya"."""
    return cell[:-len(time_)].strip() if time_ and cell.endswith(time_) else cell


NUMBERS = dict(zip("one two three four five six seven eight nine ten eleven twelve".split(), map(str, range(1, 13))))
GROUP = re.compile(r"^(?:the |my |our )|^(?:(?:the )?(?:whatsapp )?(?:group chat|group|gc) (?:called |named )?)|(?: (?:group chat|group|gc|chat))$")


def spoken(name: str) -> str:
    """Like plain(), with "G S Q A two" and "GSQA 2" the same."""
    s = re.sub(r"\b[a-z](?: [a-z]\b)+", lambda m: m[0].replace(" ", ""), plain(name))
    return " ".join(NUMBERS.get(w, w) for w in s.split())


def short_name(who: str) -> str:
    """"the physics squad group" -> "physics squad". The same words if nothing would be left."""
    s = spoken(who)
    while (less := GROUP.sub("", s, count=1).strip()) != s and less:
        s = less
    return s


def closest(who: str, names: list[str]) -> list[str]:
    """The chats that `who` can mean: the exact name alone if there is one, else every name with those words."""
    for want in dict.fromkeys((spoken(who), re.sub(r"^(?:the|my|our) ", "", spoken(who)), short_name(who))):  # a chat can really be called "Study Group"
        exact = [n for n in names if spoken(n).replace(" ", "") == want.replace(" ", "")]
        if exact:
            return exact
    words = short_name(who).split()
    return [n for n in names if words and all(any(part == w if w.isdigit() else part.startswith(w) for part in spoken(n).split()) for w in words)][:MOST_FOUND]


def to_search(who: str) -> str:
    """What to type in the search box. Without numbers, because "GSQA Two" and "GSQA 2" both have to come up."""
    words = short_name(who).split()
    return " ".join(w for w in words if not w.isdigit()) if any(len(w) > 2 and not w.isdigit() for w in words) else " ".join(words)


class WhatsApp:
    """`d` does the Windows part (see Desktop below); tests use a pretend one."""

    def __init__(self, d=None, clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep,
                 known: Optional[ChatList] = None):
        self._d, self.clock, self.sleep, self.known = d, clock, sleep, known
        self._chat = ""
        self.sure = True  # False: ask, even if find() came back with one chat
        self._asked = ""
        self._reading: Optional[threading.Thread] = None
        self._stop = threading.Event()

    @property
    def d(self):
        if self._d is None:
            self._d = Desktop()
        return self._d

    def _until(self, look: Callable[[], object], seconds: float = LOOK):
        end = self.clock() + seconds
        while True:
            got = look()
            if got or self.clock() >= end:
                return got
            self.sleep(0.05)

    def _window(self) -> int:
        self._leave_list()
        h = self.d.window()
        if not h:
            self.d.launch()
            h = self._until(self.d.window, START)
        if not h:
            raise ChatError("WhatsApp didn't open. Is it installed and linked to your phone?")
        self.d.surface(h)
        return h

    def show(self) -> None:
        """"Open WhatsApp": bring its window up, because you asked to see it."""
        self.d.launch()
        self._until(self.d.window, START)

    def _box(self, h: int, name: re.Pattern, seconds: float = LOOK):
        return self._until(lambda: self.d.box(h, name), seconds)

    def _fill(self, h: int, box, text: str) -> bool:
        """Replace what's in the box. True once the box really holds this text."""
        if self.d.read(box) == text:
            return True
        for _ in range(2):
            if not self.d.focus(h, box):
                continue
            if self.d.read(box):
                self.d.clear(h, box)
                if self._until(lambda: not self.d.read(box), 1.0) is not True or not self.d.focus(h, box):
                    continue
            if text:
                self.d.type(h, text)
            if self._until(lambda: self.d.read(box) == text, 1.0 + len(text) / 400):
                return True
        return False

    def find(self, who: str) -> list[str]:
        self.sure = True
        h = self._window()
        shown = self.d.rows(h)
        self._no_twins(h, closest(who, shown))
        if self.known is not None:
            if set(shown) - set(self.known.names()) and not self._searching(h):  # search results can have a date stuck to a name
                self.known.add(shown)
            shown = list(dict.fromkeys([*shown, *self.known.names()]))
        names = closest(who, shown)
        if len(names) == 1 and spoken(names[0]) in (spoken(who), short_name(who)):
            return names  # already in the list: no need to search
        alike, sure = self._alike(who)
        again, self._asked = who == self._asked, who
        if alike and not names and (sure or not again and not self.known.old and each_word(who, alike[0])):  # the same name twice: it was not one of those
            return self._by_sound(alike, sure)
        found = self._look_up(h, who)
        if found or self.known is None:
            return found
        if self.known.old:
            self._read(h, READ_NOW, lambda new: any(d <= ALMOST for d, _ in Chats(new).ranked(who)[:1]))
            alike, sure = self._alike(who)
        return self._by_sound(alike, sure)

    def _searching(self, h: int) -> bool:
        """Is there something in the search box? Then the list shows results. Not being able to tell counts as yes."""
        box = self._box(h, SEARCH_BOX)
        return not box or bool(self.d.read(box))

    def _no_twins(self, h: int, names: list[str]) -> None:
        # Each chat is there once, in search results too: see _rows.
        if len(set(names)) < len(names):
            twice = next(n for n in names if names.count(n) > 1)
            if (box := self._box(h, SEARCH_BOX)) and self.d.read(box):
                self._fill(h, box, "")
            raise ChatError(f"Two chats are called {twice}, and I can't tell them apart. Rename one in WhatsApp first.")

    def _alike(self, who: str) -> tuple[list[str], bool]:
        """(chats that sound like this, is it surely the first?)"""
        if self.known is None:
            return [], False
        got, sure = self.known.match(who)
        return (got, sure) if sure or short_name(who) == spoken(who) else self.known.match(short_name(who))

    def _by_sound(self, alike: list[str], sure: bool) -> list[str]:
        self.sure = sure
        return alike[:1] if sure else alike

    def _read(self, h: int, seconds: float, enough: Optional[Callable[[list[str]], bool]] = None) -> None:
        """Go through the chat list and remember the names. It leaves the list at the top."""
        def scroll(up: bool) -> Callable[[], None]:
            return lambda: self.d.scroll(h, up)

        def busy(new: list[str]) -> bool:
            if enough is not None:  # you're waiting for this one
                return enough(new)
            return self._stop.is_set() or self.d.in_front()  # Emerus needs WhatsApp, or you're using it yourself

        if self._searching(h):
            return
        look = lambda: self.d.rows(h)  # noqa: E731
        above, top = read_all(look, scroll(True), self.clock, self.sleep, 3.0 if enough else seconds, enough=busy)
        below, bottom = read_all(look, scroll(False), self.clock, self.sleep, seconds, enough=busy)
        self.known.add([*above, *below], whole=top and bottom)
        read_all(look, scroll(True), self.clock, self.sleep, seconds, enough=lambda _new: self._stop.is_set())

    def _leave_list(self) -> None:
        """Stop reading the list in the background: Emerus needs WhatsApp for something else."""
        if self._reading is not None and self._reading is not threading.current_thread():
            self._stop.set()
            self._reading.join(3.0)
        self._reading = None
        self._stop.clear()

    def read_later(self) -> None:
        """After a message, read the chat names if that's due, so the next misheard name is matched at once."""
        if self.known is None or not self.known.old or self.d.in_front():
            return

        def job() -> None:
            try:
                self._read(self.d.window(), READ_LATER)
            except Exception as e:  # a window that closed meanwhile. The names wait for the next time.
                log.info("Couldn't read the chat names: %s", type(e).__name__)

        self._reading = threading.Thread(target=job, daemon=True, name="chat names")
        self._reading.start()

    def _look_up(self, h: int, who: str) -> list[str]:
        words = to_search(who)
        found = self._search(h, who, words)
        if not found and " " in words:  # one word may be misheard: look with the longest, and pick from what comes up
            found = self._search(h, who, max(words.split(), key=len))
        return found

    def _search(self, h: int, who: str, words: str) -> list[str]:
        search = self._box(h, SEARCH_BOX)
        if not search:
            raise ChatError("I can't find WhatsApp's search box.")
        if not self._fill(h, search, words):
            raise ChatError("I couldn't search in WhatsApp.")
        # WhatsApp shows the old list for about a second, then nothing, then the results. Stopping too soon
        # could miss a second chat with the same name, so the answer has to stay the same for two looks.
        start, last, found = self.clock(), None, []
        while (spent := self.clock() - start) < SEARCHING:
            now = self.d.rows(h)
            if spent > OLD_LIST and now and now == last:
                found = closest(who, now)
                break
            last = now
            self.sleep(0.15)
        if not found:
            self._fill(h, search, "")  # leave WhatsApp as it was
        self._no_twins(h, found)
        return found

    def _is_open(self, h: int, name: str) -> bool:
        """Is this chat the open one? Its name is in the message box's label, or at the top of the chat.
        Your own chat is "Maya (You)" in the list and at the top, but only "Maya" in the label."""
        own = OWN.match(name)
        titles = [plain(t) for t in self.d.open_chat(h)]
        if plain(name) in titles:
            return bool(own) or not self.d.titled(h, name, more=True)  # a contact with your name isn't your own chat
        return bool(own) and plain(own[1]) in titles and self.d.titled(h, name)

    def go(self, name: str) -> int:
        """Open this chat and leave it at that."""
        h = self._window()
        self._chat = ""
        if not self._is_open(h, name):
            shown = self.d.rows(h)
            self._no_twins(h, [n for n in shown if n == name])
            if name not in shown:  # a chat you picked before can be further down the list
                self._search(h, name, plain(name))
            for how in ("select", "enter", "press"):  # the first is what works in the real app
                if not self.d.open_row(h, name, how):
                    continue
                if self._until(lambda: self._is_open(h, name), 1.2):
                    break
            else:
                if self.known is not None and name not in self.d.rows(h):
                    self.known.drop(name)
                    raise ChatError(f"I can't find {name} in WhatsApp any more.")
                raise ChatError(f"I found {name} in WhatsApp but couldn't open the chat.")
        search = self.d.box(h, SEARCH_BOX)
        if search and self.d.read(search):
            self._fill(h, search, "")
        return h

    def open(self, name: str) -> None:
        """Open it to write something."""
        h = self.go(name)
        box = self._box(h, MESSAGE_BOX)
        if not box:
            raise ChatError(f"I can't find the message box for {name}. In some groups only admins can write.")
        if self.d.read(box):
            raise ChatError(f"There's already something typed for {name} in WhatsApp. Send or clear that first.")
        self._chat = name

    def _ready(self) -> tuple[int, object]:
        h = self.d.window()
        if not h or not self._chat or not self._is_open(h, self._chat):
            raise ChatError(f"{self._chat or 'That chat'} isn't the open chat in WhatsApp any more, so I stopped.")
        box = self._box(h, MESSAGE_BOX, 1.0)
        if not box:
            raise ChatError("I can't find WhatsApp's message box any more.")
        return h, box

    def write(self, text: str) -> None:
        h, box = self._ready()
        if not self._fill(h, box, one_line(text)):
            raise ChatError("The text didn't arrive in WhatsApp's message box.")

    def send(self, name: str, text: str) -> None:
        """Press Send. Checks the chat and the text one last time."""
        h, box = self._ready()
        want = one_line(text)
        if name != self._chat or not want or self.d.read(box) != want:
            raise ChatError("What's in WhatsApp's message box isn't what you said, so I didn't send it.")
        if not self.d.press(h, SEND):
            raise ChatError("I couldn't press Send in WhatsApp.")
        if not self._until(lambda: not self.d.read(box), 2.0):
            raise ChatError("I pressed Send, but the text is still in the box. Check WhatsApp.")
        self.read_later()


class Desktop:
    """The Windows calls. Everything goes to WhatsApp's window, which may be behind others or closed to the tray."""

    TITLE = re.compile(r"whatsapp", re.I)

    def __init__(self, title: Optional[re.Pattern] = None):
        from emerus.control import windows as w

        self.w = w
        self.o = w.Windows()
        self.uia = self.o._uia
        self.title = title or self.TITLE

    def launch(self) -> None:
        if sys.platform == "win32":
            os.startfile("whatsapp:")  # noqa: S606 - the app's own fixed address, nothing added

    def window(self) -> int:
        """WhatsApp draws itself in a web view with a window of its own."""
        o, got = self.o, []

        def each(h, _):
            if o._text(o.u.GetClassNameW, h).startswith("Chrome_WidgetWin") and self.title.search(o._text(o.u.GetWindowTextW, h)) and self._ours(h):
                got.append(int(h))
            return True

        o.u.EnumWindows(o.enum_proc(each), 0)
        return got[0] if got else 0

    def _ours(self, h) -> bool:
        """Not a browser tab called WhatsApp: that's a different window you may be using."""
        return self.o._apps._path(self.o._pid(h)).lower().endswith("msedgewebview2.exe")

    def surface(self, h: int) -> None:
        """A window that's minimized or closed to the tray stops drawing, and letters sent to it get lost.
        So it's shown behind your other windows, without becoming the active one."""
        o, tops = self.o, [h]

        def each(top, _):
            if o._text(o.u.GetClassNameW, top).startswith("WinUIDesktop") and self.title.search(o._text(o.u.GetWindowTextW, top)):
                tops[0] = int(top)
            return True

        o.u.EnumWindows(o.enum_proc(each), 0)
        top = tops[0]
        if o.u.IsIconic(top) or not o.u.IsWindowVisible(top):
            o.u.ShowWindow(top, 4)  # show it, but leave the active window alone
            o.u.SetWindowPos(top, 1, 0, 0, 0, 0, 0x13)  # behind everything else
            time.sleep(0.25)

    def _find(self, h: int, kinds: tuple[int, ...], name: re.Pattern):
        w = self.w

        def job():
            uia = self.uia._start()
            cache = uia.CreateCacheRequest()
            cache.AddProperty(w.NAME)
            f = uia.ElementFromHandle(h).FindAllBuildCache(w.DESCENDANTS, self.o._or(uia, w.TYPE, kinds), cache)
            for i in range(min(f.Length, w.MOST)):
                e = f.GetElement(i)
                if name.search(e.CachedName or ""):
                    return e
            return None

        return self.uia._run(job)

    def box(self, h: int, name: re.Pattern):
        return self._find(h, (50004, 50003), name) or (self._unnamed_search(h) if name is SEARCH_BOX else None)

    def _unnamed_search(self, h: int):
        """The search box has a name only until you've used it. It's a one-line box at the top left; the message box
        has more lines."""
        w = self.w

        def job():
            uia = self.uia._start()
            root = uia.ElementFromHandle(h)
            win = root.CurrentBoundingRectangle
            boxes = root.FindAll(w.DESCENDANTS, uia.CreatePropertyCondition(w.TYPE, 50004))
            got = []
            for i in range(min(boxes.Length, 10)):
                e = boxes.GetElement(i)
                b = e.CurrentBoundingRectangle
                if not (e.CurrentName or "").strip() and "multiline=false" in str(e.GetCurrentPropertyValue(30102)) \
                        and b.bottom < win.top + (win.bottom - win.top) * 0.4:
                    got.append((b.left, i, e))
            return min(got)[2] if got else None

        return self.uia._run(job)

    def _clear_button(self, h: int, box):
        """The X at the end of the search box."""
        w = self.w

        def job():
            uia = self.uia._start()
            if "multiline=false" not in str(box.GetCurrentPropertyValue(30102)):
                return None
            s = box.CurrentBoundingRectangle
            f = uia.ElementFromHandle(h).FindAll(w.DESCENDANTS, uia.CreatePropertyCondition(w.TYPE, 50000))
            for i in range(min(f.Length, w.MOST)):
                b = f.GetElement(i).CurrentBoundingRectangle
                if -5 <= b.left - s.right <= 40 and b.top < (s.top + s.bottom) / 2 < b.bottom:
                    return f.GetElement(i)
            return None

        return self.uia._run(job)

    def read(self, box) -> str:
        """The text in a box, without the grey hint."""
        def job() -> str:
            p = box.GetCurrentPattern(self.w.TEXT_P)
            t = p.QueryInterface(self.uia._u.IUIAutomationTextPattern).DocumentRange.GetText(-1) if p else ""
            t = re.sub(r"[\ufffc\u200b\ufeff\r\n]+", " ", t or "").replace("\u00a0", " ").strip()
            return "" if t == (box.CurrentName or "").strip() else t

        return self.uia._run(job) or ""

    def _wake(self, h: int) -> None:
        """Tell the web view that it has the keyboard, without giving it yours."""
        u = self.o.u
        for m, a in ((0x86, 1), (0x06, 1), (0x07, 0)):
            u.SendMessageW(h, m, a, 0)

    def focus(self, h: int, box) -> bool:
        self._wake(h)

        ok = self._do(box, "focus")
        time.sleep(0.03)
        return ok

    def _do(self, e, what: str) -> bool:
        """Focus or press something. This older interface answers at once; the usual one waits 2 seconds for the
        window to come to the front, which is just what must not happen."""
        def job():
            p = e.GetCurrentPattern(10018)
            if not p:
                return False
            p = p.QueryInterface(self.uia._u.IUIAutomationLegacyIAccessiblePattern)
            p.Select(1) if what == "focus" else p.DoDefaultAction()
            return True

        return bool(self.uia._run(job))

    def clear(self, h: int, box) -> None:
        x = self._clear_button(h, box)
        if x is not None and self._do(x, "press"):
            return

        def job():
            p = box.GetCurrentPattern(self.w.TEXT_P)
            p.QueryInterface(self.uia._u.IUIAutomationTextPattern).DocumentRange.Select()
            return True

        if self.uia._run(job):
            time.sleep(0.08)
            self._key(h, 0x08)

    def _key(self, h: int, vk: int) -> None:
        self.o.u.PostMessageW(h, 0x100, vk, 1)
        self.o.u.PostMessageW(h, 0x101, vk, 0xC0000001 - (1 << 32))

    def type(self, h: int, text: str) -> None:
        raw = text.encode("utf-16-le")
        for i in range(0, len(raw), 2):
            self.o.u.PostMessageW(h, 0x102, raw[i] | raw[i + 1] << 8, 1)

    def rows(self, h: int) -> list[str]:
        """The chat names in the list. The name is the first cell; the rest (time, last message) isn't kept."""
        return [n for n, *_ in self._rows(h)]

    def in_front(self) -> bool:
        """Are you using WhatsApp yourself right now?"""
        return bool(self.title.search(self.o._text(self.o.u.GetWindowTextW, self.o.u.GetForegroundWindow())))

    def scroll(self, h: int, up: bool) -> None:
        """Move the chat list on by about half a page."""
        rows = self._rows(h)

        def job():
            p = rows[0 if up else -1][1].GetCurrentPattern(10017)
            if p:
                p.QueryInterface(self.uia._u.IUIAutomationScrollItemPattern).ScrollIntoView()

        if rows:
            self.uia._run(job)

    def _rows(self, h: int) -> list[tuple[str, object, object]]:
        """Name, row, and the cell with the name."""
        w = self.w

        def job():
            uia = self.uia._start()
            cache = uia.CreateCacheRequest()
            for p in (w.NAME, 30101):  # 30101: what the page says it is, "row" or "gridcell"
                cache.AddProperty(p)
            f = uia.ElementFromHandle(h).FindAllBuildCache(w.DESCENDANTS, uia.CreatePropertyCondition(w.TYPE, 50029), cache)
            out, row, cells = [], None, 0
            for i in range(min(f.Length, w.MOST)):
                e = f.GetElement(i)
                name, role = (e.CachedName or "").strip(), str(e.GetCachedPropertyValue(30101) or "")
                if name == "Messages" and out:  # a title in the search results. Below it the same chats come again, once per message
                    break
                if role.startswith("row"):
                    row, cells = (name, e), 0
                    continue
                cells += 1
                # A row holds one cell with everything, then one with the name and time. With no message
                # to show, both say the same.
                if row and name and row[0].startswith(name) and (name != row[0] or cells == 2):
                    name = without_time(name, self._last_part(uia, e))
                    if name:
                        out.append((name, row[1], e))
                    row = None
            return out

        return self.uia._run(job) or []

    @staticmethod
    def _last_part(uia, cell) -> str:
        """The time in a name cell: it's in a group of its own after the name. "" if there's only a name."""
        w = uia.RawViewWalker
        first, last = w.GetFirstChildElement(cell), w.GetLastChildElement(cell)
        if not first or not last or uia.CompareElements(first, last) or last.CurrentControlType != 50026:
            return ""
        while last and not (last.CurrentName or "").strip():
            last = w.GetLastChildElement(last)
        return (last.CurrentName or "").strip() if last else ""

    def open_chat(self, h: int) -> list[str]:
        """Names that say which chat is open: from the box's label, and the button at the top of the chat."""
        box = self.box(h, MESSAGE_BOX)
        if not box:
            return []
        label = self.uia._run(lambda: box.CurrentName or "") or ""
        m = re.match(r"type a message to (?:group )?(.+?)\.?$", label, re.I)
        return [m[1]] if m else self._header(h)

    def titled(self, h: int, name: str, more: bool = False) -> bool:
        """Does a button (the one at the top of the chat) end with this name? `more`: with the name and "(You)"?"""
        end = re.compile(re.escape(name).replace(r"\ ", r"\s+") + (r"\s*\([^()]+\)$" if more else "$"), re.I)
        return self._find(h, (50000,), end) is not None

    def _header(self, h: int) -> list[str]:
        w = self.w

        def job():
            uia = self.uia._start()
            cond = uia.CreatePropertyCondition(30101, "banner")
            f, out = uia.ElementFromHandle(h).FindAll(w.DESCENDANTS, cond), []
            for i in range(f.Length):
                t = f.GetElement(i).FindAll(w.DESCENDANTS, self.o._or(uia, w.TYPE, (w.TEXT, 50000)))
                out += [n for j in range(min(t.Length, 6)) if (n := (t.GetElement(j).CurrentName or "").strip())]
            return out

        return self.uia._run(job) or []

    def open_row(self, h: int, name: str, how: str) -> bool:
        row, cell = next(((r, c) for n, r, c in self._rows(h) if n == name), (None, None))
        if row is None:
            return False
        if how == "select":
            def job():
                p = cell.GetCurrentPattern(10010)
                if not p:
                    return False
                p.QueryInterface(self.uia._u.IUIAutomationSelectionItemPattern).Select()
                return True

            return bool(self.uia._run(job))
        if how == "press":
            return self._do(row, "press")
        self._wake(h)
        if not self._do(row, "focus"):
            return False
        time.sleep(0.05)
        self._key(h, 0x0D)
        return True

    def press(self, h: int, name: re.Pattern) -> bool:
        b = self._find(h, (50000,), name)
        return b is not None and self._do(b, "press")

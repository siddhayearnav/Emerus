"""The engine's side of app control: finds what you named, checks it's safe, asks if it isn't, then does it.

- It only works in apps you said yes to, one app at a time ("control_apps" in the settings).
- Games, command windows, password managers and Windows' own security screens are never touched.
- Anything whose name suggests sending, deleting, paying and the like is read back to you first,
  and so are the Enter and Delete keys where they could do that.
- Password, card and code boxes are never read or typed in.
- If one step of a longer request doesn't work, the rest isn't done.
"""

from __future__ import annotations

import logging
import re
import sys
import time
from datetime import datetime
from typing import Callable, Optional

from emerus.assistant import closeapp, rules
from emerus.assistant.actions import Intent
from emerus.control import forms, safety
from emerus.control import screen as s
from emerus.control.commands import ORDINALS, number
from emerus.control.screen import Element, Window

log = logging.getLogger("emerus.control")

LOOK = 2.0  # seconds to keep looking for a button that isn't there yet
OPENING = 12.0  # ... for an app that was just opened
MARKS_LAST = 120.0
OFF = "Using other apps is turned off. You can turn it on in the Emerus window, under Features."


class Control:
    """What the handlers remember between requests: only what's on screen as numbers, in memory."""

    def __init__(self, desktop=None, sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.monotonic):
        self._d, self.sleep, self.clock = desktop, sleep, clock
        self.marks: list[Element] = []
        self.marks_in: Optional[Window] = None
        self.marks_until = 0.0
        self.show: Optional[Callable[[tuple, str, bool], None]] = None  # (place, question, wait): the fin goes there first

    def point(self, e: Element, question: str = "", wait: bool = True) -> None:
        """Let the fin show what is used next. It's only a picture, so nothing may fail or hang because of it."""
        if self.show is not None:
            try:
                where = getattr(self.d, "where", None)
                self.show(where(e) if where else e.rect, question, wait)
            except Exception as err:
                log.info("Couldn't show the fin: %s", type(err).__name__)

    @property
    def supported(self) -> bool:
        return self._d is not None or sys.platform == "win32"

    @property
    def d(self):
        if self._d is None:
            from emerus.control.windows import Windows
            self._d = Windows()
        return self._d

    def set_marks(self, win: Optional[Window], elements: list[Element]) -> None:
        self.marks, self.marks_in, self.marks_until = elements, win, self.clock() + MARKS_LAST

    def marked(self, win: Window) -> list[Element]:
        return self.marks if self.marks_in and self.marks_in.hwnd == win.hwnd and self.clock() < self.marks_until else []


class ControlMixin:
    """Part of Engine. Uses its _ask, setting, set_setting and dispatch."""

    control: Optional[Control] = None
    _opened: Optional[tuple[str, int]] = None  # the app this request opened, and the window in front before that

    # -------------------------------------------------------- what's in front
    def control_on(self) -> bool:
        return bool(self.setting("feature_control")) and self.control is not None and self.control.supported

    def _note_opening(self, name: str) -> None:
        """Later steps of this request are meant for this app, so they must wait for it."""
        if self.control_on():
            try:
                front = self.control.d.front()
            except Exception as e:
                log.info("Couldn't see which app is in front: %s", e)
                front = None
            self._opened = (name, front.hwnd if front else 0)

    def _fail(self, text: str):
        from emerus.assistant.engine import Reply
        return Reply(text, stop=True)

    def _front(self):
        """The window to work in, or the Reply that says why not."""
        from emerus.assistant.engine import Pending
        c = self.control
        win = c.d.front()
        if self._opened:
            name, before = self._opened
            end, changed = c.clock() + OPENING, None
            while not (win and closeapp.find(name, [closeapp.Window(win.hwnd, 0, win.exe.removeprefix("store:"), win.app, win.title)])):
                if win and win.hwnd != before:  # it may go by another name than the one you gave it
                    changed = changed or c.clock()
                    if c.clock() - changed >= 1.5:
                        break
                else:
                    changed = None
                if c.clock() >= end:
                    return self._fail(f"{name} didn't come up, so I stopped there.")
                c.sleep(0.15)
                win = c.d.front()
            self._opened = None
        if win is None:
            return self._fail("There's no app in front to use. Open one first.")
        if why := safety.off_limits(win.exe, win.cls):
            return self._fail(why)
        if win.exe not in self._control_apps():
            return self._ask(Pending(self._step, "screen_allow", options=[win]), f"Can I click and type in {win.app} from now on?")
        return win

    def _control_apps(self) -> dict[str, str]:
        saved = self.setting("control_apps")
        return {a["exe"]: a.get("name") or a["exe"] for a in saved if isinstance(a, dict) and a.get("exe")} if isinstance(saved, list) else {}

    def _look(self, win: Window, choose: Callable[[list[Element]], list], seconds: float = LOOK) -> tuple[list, bool]:
        """(what `choose` found, could the window be read at all). Pages and menus take a moment, so it looks again."""
        c, seen = self.control, False
        end = c.clock() + seconds
        while True:
            elements = c.d.elements(win.hwnd)
            if elements is None:
                return [], False
            seen = seen or bool(elements)
            found = choose(elements)
            if found or c.clock() >= end:
                return found, seen
            c.sleep(0.15)

    # -------------------------------------------------------------- entry
    def _screen(self, intent: Intent, now: datetime, do: Callable):
        if not self.control_on():
            return self._fail(OFF if self.control is None or self.control.supported else "I can only use other apps on Windows.")
        self._step = intent
        try:
            win = self._front()
            return do(win, intent) if isinstance(win, Window) else win
        except Exception as e:  # a window that closes halfway must never take Emerus down
            log.warning("Using an app failed: %s", type(e).__name__)
            return self._fail("Something went wrong while using that app, so I stopped.")

    def _do_screen_click(self, intent, now):
        return self._screen(intent, now, self._click)

    def _do_screen_type(self, intent, now):
        return self._screen(intent, now, self._type)

    def _do_screen_key(self, intent, now):
        return self._screen(intent, now, self._key)

    def _do_screen_scroll(self, intent, now):
        return self._screen(intent, now, self._scroll)

    def _do_screen_read(self, intent, now):
        return self._screen(intent, now, self._read)

    def _do_screen_fill(self, intent, now):
        return self._screen(intent, now, self._fill)

    def _do_screen_marks(self, intent, now):
        from emerus.assistant.engine import Reply
        if intent.args.get("off"):
            if self.control is not None:
                self.control.set_marks(None, [])
            return Reply("Okay.", speak="", after="hide_marks")
        return self._screen(intent, now, self._marks)

    def _do_screen_switch(self, intent, now):
        from emerus.assistant.engine import Reply
        name = intent.args.get("name", "")
        if self.control_on():
            try:
                found = closeapp.find(name, self.control.d.open_windows())
                if len(found) == 1:
                    w = next(iter(found.values()))[0]
                    if self.control.d.bring(w.hwnd):
                        self._opened = (w.app, 0)
                        return Reply(f"Switched to {w.app}.", speak="")
                    return self._fail(f"Windows didn't let me bring {w.app} to the front.")
            except Exception as e:
                log.info("Couldn't switch: %s", type(e).__name__)
        return self._do_open_app(Intent("open_app", {"name": name}), now)

    # -------------------------------------------------------------- clicking
    def _click(self, win: Window, intent: Intent):
        from emerus.assistant.engine import Pending
        a = intent.args
        n, how = a.get("number"), a.get("how", "")
        if n is not None and (marks := self.control.marked(win)):
            if not 1 <= n <= len(marks):
                return self._fail(f"The numbers go from 1 to {len(marks)}.")
            return self._press(win, marks[n - 1], how)
        want, kind = a.get("target", "") if n is None else str(n), a.get("kind", "")
        nth = a.get("nth")

        def choose(elements):
            if kind.endswith(("box", "bar", "field", "input", "area")) and kind != "checkbox":
                boxes = [e for e in elements if e.kind in (s.BOX, s.COMBO) and e.enabled]
                return s.find_box(elements, want) if want else s.reading_order(boxes)
            return s.find(elements, want, kind) or (s.find(elements, f"{want} {kind}".strip()) if want and kind else [])

        found, seen = self._look(win, choose)
        called = want or f"{kind or 'button'}"
        if not found:
            return self._fail(f"I can't find {called} in {win.app}. Say \"show numbers\" and I'll number what I can click." if seen else
                              f"I can't see any buttons in {win.app}. Some apps don't share them with other programs.")
        if nth:
            if abs(nth) > len(found):
                return self._fail(f"I only see {len(found)} of those in {win.app}.")
            return self._press(win, found[nth - 1 if nth > 0 else -1], how)
        if len(found) > 1:
            self.control.set_marks(win, found[:20])
            same = len({s.key(e.name) for e in found}) == 1
            q = f"I see {len(found)} called {found[0].label()}. Which number?" if same else \
                "Which one: " + ", ".join(f"{i}: {e.label()}" for i, e in enumerate(found[:4], 1)) + "?"
            reply = self._ask(Pending(intent, "screen_which", options=[win, found[:20]]), q)
            reply.after = "show_marks"
            return reply
        return self._press(win, found[0], how)

    def _press(self, win: Window, e: Element, how: str = "", sure: bool = False):
        from emerus.assistant.engine import Pending, Reply
        d = self.control.d
        into = e.kind in (s.BOX, s.COMBO)
        opens_file = win.exe == "explorer" and how == "double"
        if not sure and how != "right" and (opens_file or not into and safety.risky(e.name, e.hint)):
            what = f"press {e.label()}" if not opens_file else f"open {e.label()}"
            return self._ask(Pending(self._step, "screen_confirm", options=[win, e, how]), f"Should I {what} in {win.app}? Say yes to confirm.")
        self.control.set_marks(None, [])
        self.control.point(e)
        if (front := d.front()) is None or front.hwnd != win.hwnd:  # something else came up on the way
            return self._fail(f"{win.app} isn't in front any more, so I didn't press it.")
        done = d.click(win.hwnd, e, how) if how else d.press(win.hwnd, e)
        if not done:
            return self._fail(f"I found {e.label()}, but couldn't press it.")
        verb = {"right": "Right-clicked", "double": "Double-clicked"}.get(how, "Clicked")
        return Reply(f"{verb} {e.label()}.", speak="", after="hide_marks")

    # --------------------------------------------------------------- typing
    def _type(self, win: Window, intent: Intent):
        from emerus.assistant.engine import Reply
        d, text, want = self.control.d, intent.args.get("text", ""), intent.args.get("field", "")
        mine = intent.args.get("mine", "")
        if mine and safety.secret(mine) and forms.detail_for(mine) != "postcode":
            return self._fail("I don't save or type passwords, cards, codes or ID numbers.")
        if mine:
            got = forms.lookup(mine, *self._my_info())
            if got is None:
                return self._fail(f"I don't have your {mine} saved. You can add it in the Emerus window, under Features, Use other apps.")
            mine, text = got
        if not text:
            return self._fail("What should I type?")
        if not d.bring(win.hwnd):
            return self._fail(f"{win.app} didn't come to the front, so I didn't type anything.")
        if want:
            found, _ = self._look(win, lambda els: s.find_box(els, want))
            if not found:
                return self._fail(f"I can't find a box called {want} in {win.app}.")
            if len(found) > 1:
                return self._fail(f"There are {len(found)} boxes called {want}. Click the right one, then say type and the words.")
            box = found[0]
            if self._private(box):
                return self._fail("I don't type into password, card or code boxes.")
            if not d.set_focus(box):
                return self._fail(f"I couldn't get into the {want} box.")
            self.control.sleep(0.05)
        if (box := d.focused(win.hwnd)) is not None and box.kind in (s.BOX, s.COMBO) and not self._private(box):
            self.control.point(box)
        box = d.focused(win.hwnd)
        if box is None or box.kind not in (s.BOX, s.COMBO) or box.read_only or not box.enabled:
            return self._fail("I don't see a text box to type in. Click the one you want first.")
        if self._private(box):
            return self._fail("I don't type into password, card or code boxes.")
        if not d.type_into(win.hwnd, text):
            return self._fail("Another window came to the front, so I stopped typing.")
        return Reply(f"Typed your {mine}." if mine else f"Typed “{s.short(text)}”.", speak="")

    @staticmethod
    def _private(e: Element) -> bool:
        if e.password or not safety.secret(e.name, e.hint, e.ident):
            return e.password
        k = forms.detail_for(forms.asks_for(e))
        # "PIN code" is part of an address, and "Name (as per Aadhaar)" is only your name
        return not (k == "postcode" or k == "name" and not safety.secret(re.sub(r"\((?:as )?(?:per|on|in)(?: your)? (?:aadhaar|passport)(?: card)?\)", "",
                                                                                " ".join((e.name, e.hint, e.ident)), flags=re.I)))

    # ----------------------------------------------------------------- keys
    def _key(self, win: Window, intent: Intent, sure: bool = False):
        from emerus.assistant.engine import Pending, Reply
        d, key, times = self.control.d, intent.args["key"], intent.args.get("times", 1)
        if not d.bring(win.hwnd):
            return self._fail(f"{win.app} didn't come to the front, so I didn't press anything.")
        if not sure and self._key_needs_a_yes(win, key):
            why = "It could send or submit what's there." if key in ("enter", "space") else "It could delete something."
            return self._ask(Pending(intent, "screen_confirm", options=[win, None, key]),
                             f"Should I press {key.capitalize()} in {win.app}? {why} Say yes to confirm.")
        if not d.press_key(win.hwnd, key, times):
            return self._fail("Another window came to the front, so I stopped.")
        return Reply(f"Pressed {key.capitalize()}." if key in ("enter", "escape", "tab", "space", "backspace", "delete", "up", "down", "left", "right")
                     else f"Done: {key}.", speak="")

    def _key_needs_a_yes(self, win: Window, key: str) -> bool:
        if key not in ("enter", "space", "delete", "backspace", "cut"):
            return False
        at = self.control.d.focused(win.hwnd)
        in_text = at is not None and at.kind in (s.BOX, s.COMBO) and not at.read_only
        if key != "enter":
            return not in_text  # in a list of files or emails, Delete deletes them; on a button, Space presses it
        if in_text and (safety.LOOKUP.search(" ".join((at.name, at.hint, at.ident))) or win.exe in safety.WRITERS):
            return False
        return True

    # ------------------------------------------------------------- scrolling
    def _scroll(self, win: Window, intent: Intent):
        from emerus.assistant.engine import Reply
        d, way, amount = self.control.d, intent.args["direction"], intent.args["amount"]
        if amount == "end":
            at = d.focused(win.hwnd)
            if at is None or at.kind not in (s.BOX, s.COMBO) or at.read_only:  # in a text box, these keys would move the cursor instead
                if d.bring(win.hwnd) and d.press_key(win.hwnd, "top" if way == "up" else "bottom"):
                    return Reply(f"Scrolled to the {'top' if way == 'up' else 'bottom'}.", speak="")
        if not d.scroll(win.hwnd, way, {"little": 2, "page": 5, "lot": 15, "end": 60}[amount]):
            return self._fail(f"Something is covering {win.app}, so I couldn't scroll it.")
        return Reply(f"Scrolled {way}.", speak="")

    # --------------------------------------------------------------- reading
    def _read(self, win: Window, intent: Intent):
        from emerus.assistant.engine import Reply
        d, what = self.control.d, intent.args.get("what", "summary")
        if what == "summary":
            title = s.short(re.sub(rf"\s+[-–—]\s+{re.escape(win.app)}$", "", win.title), 90)
            names, _ = self._look(win, lambda els: [e for e in s.reading_order(els) if e.name and e.kind in (s.BUTTON, s.LINK, s.TAB, s.CHECK, s.BOX)], 1.0)
            # what the app is for comes first: its buttons, then its boxes, then the window's own corner buttons
            names.sort(key=lambda e: (e.name in ("Minimize", "Maximize", "Restore", "Close"), e.kind == s.BOX))
            some = list(dict.fromkeys(s.short(e.name, 30) for e in names))[:6]
            return Reply(f"You're in {win.app}{f': {title}' if title and title != win.app else ''}."
                         + (f" You can click {', '.join(some)}{' and more' if len(names) > 6 else ''}." if some else ""),
                         speak=f"You're in {win.app}{f', on {title}' if title and title != win.app else ''}.")
        got = re.sub(r"\s+", " ", d.text(win.hwnd, selected=what == "selection")).strip()
        if not got:
            return self._fail("Nothing is selected, or this app doesn't share it." if what == "selection" else f"I can't read any text in {win.app}.")
        words = got.split()
        most = 150 if what == "selection" else 90
        return Reply(" ".join(words[:most]) + ("… That's the start of it." if len(words) > most else ""))

    def _marks(self, win: Window, intent: Intent):
        from emerus.assistant.engine import Reply
        found, _ = self._look(win, lambda els: s.reading_order(e for e in els if e.enabled))
        if not found:
            return self._fail(f"I can't see anything to click in {win.app}.")
        self.control.set_marks(win, found[:200])
        return Reply(f"Say click and a number, from 1 to {len(self.control.marks)}.", speak="", after="show_marks")

    # ----------------------------------------------------------------- forms
    def _my_info(self) -> tuple[dict[str, str], list[forms.Info]]:
        return forms.clean(self.setting("my_details")), forms.info(self.setting("my_info"))

    @staticmethod
    def _answer_for(label: str, mine: dict[str, str], saved: list[forms.Info]) -> str:
        """What goes in this box for sure. What you saved yourself comes before the fixed details."""
        x, sure = forms.info_for(label, saved)
        if x and sure:
            return x.value
        k = forms.detail_for(label)
        return (forms.birthday_for(label, mine[k]) or "") if k == "birthday" and k in mine else mine.get(k or "", "")

    def _fill(self, win: Window, intent: Intent):
        from emerus.assistant.engine import Reply
        d = self.control.d
        c, boxes = self.control, None
        end = c.clock() + LOOK
        while not boxes:
            on_page = d.elements(win.hwnd, page=True) or []
            boxes = [e for e in on_page if e.kind in (s.BOX, s.COMBO) and e.enabled and not e.read_only and forms.asks_for(e)
                     and not forms.SEARCH.search(forms.asks_for(e))]
            if boxes or c.clock() >= end:
                break
            c.sleep(0.2)
        if not boxes:
            return self._fail(f"I don't see a form in {win.app}.")
        if not d.bring(win.hwnd):
            return self._fail(f"{win.app} didn't come to the front, so I didn't fill in anything.")
        (mine, saved), done, left, private, asked = self._my_info(), [], [], 0, set()
        for e in boxes:
            label = forms.asks_for(e)
            if self._private(e):
                private += 1
            elif e.value.strip() and not re.match(r"(?:select|choose|--)", e.value.strip(), re.I):
                continue  # already has something in it
            else:
                # a second box with the very same name is often about someone else, so it's asked about
                value = self._answer_for(label, mine, saved) if s.key(label) not in asked else ""
                asked.add(s.key(label))
                got = self._put(win, e, value) if value else None
                if got is None and value and not d.is_front(win.hwnd):
                    return self._fail(f"Another window came to the front, so I stopped after {self._boxes(len(done))}.")
                (done if got else left).append(e)
        names = ", ".join(s.short(forms.asks_for(e).strip(" *:"), 30) for e in done[:6])
        said = f"I filled in {self._boxes(len(done))}: {names}{' and more' if len(done) > 6 else ''}." if done else \
            "I don't have your details for this one." if left else "Everything here is filled in already."
        if private:
            said += " I left the password or card boxes to you."
        if any(e.kind in (s.CHECK, s.RADIO) and e.enabled for e in on_page):
            said += " I didn't touch the choices you tick."
        return self._next_box(win, left, said) if left else Reply(f"{said} Check it, then submit it yourself or say click submit.")

    @staticmethod
    def _boxes(n: int) -> str:
        return "1 box" if n == 1 else f"{n} boxes"

    def _put(self, win: Window, e: Element, text: str) -> Optional[bool]:
        d = self.control.d
        if e.kind == s.COMBO and d.in_view(win.hwnd, e, scrolled=False):
            self.control.point(e)
            if d.pick(e, text):
                return True
        if not d.set_focus(e):
            return None
        self.control.sleep(0.04)
        end = self.control.clock() + 0.5  # a page may take a moment to scroll there
        while not d.in_view(win.hwnd, e):  # a page can hide a box to collect what you didn't mean to give
            if self.control.clock() >= end:
                return None
            self.control.sleep(0.05)
        if e.kind != s.COMBO:
            self.control.point(e)  # now that it has scrolled into view
        at = d.focused(win.hwnd)
        if at is None or at.same != e.same or at.kind == s.COMBO and at.read_only:
            return None
        return d.type_into(win.hwnd, text) or None

    def _next_box(self, win: Window, left: list[Element], said: str = ""):
        from emerus.assistant.engine import Pending, Reply
        if not left:
            return Reply(f"{said} That's all of them. Check it, then submit it yourself or say click submit.".strip())
        label = forms.asks_for(left[0])
        box = s.short(label.strip(" *:"), 50)
        offer = forms.offer(label, *self._my_info())
        q = f"Should I put your {offer[0]} for {box}?" if offer else f"What should I put for {box}?"
        aloud = f"{said} {q}".strip()  # what you saved is shown, never read out
        if offer:
            q += f" It's “{s.short(offer[1], 40)}”. Say yes, or tell me what to put."
        if said:
            q = f"{said} {q} Say skip to leave it, or stop."
        self.control.point(left[0], q, wait=False)
        reply = self._ask(Pending(self._step, "screen_box", options=[win, left, offer[1] if offer else ""]), q)
        reply.speak = aloud if offer else None
        return reply

    # ------------------------------------------------------------ your answers
    def _continue_screen(self, p, text: str, norm: str, now: datetime):
        from emerus.assistant.engine import Reply
        self._pending, self._step = None, p.intent
        no = bool(rules.CANCEL_WORDS.match(norm))
        try:
            if p.missing == "screen_box":
                return self._answer_box(p, text, norm)
            if p.missing == "screen_which":
                win, found = p.options
                n = number(re.sub(r"^(?:click |press )?(?:on )?(?:the )?(?:number )?|(?: one)?$", "", norm.lower().strip()))
                first = norm.lower().replace("the ", "").split()
                n = n if n is not None else ORDINALS.get(first[0]) if first else None
                n = len(found) if n == -1 else n
                if n is None and not no and len(match := s.find(found, norm)) == 1:
                    n = found.index(match[0]) + 1
                if n is not None and 1 <= n <= len(found):
                    return self._press(win, found[n - 1], p.intent.args.get("how", ""))
                return self._other_request(text, now, no) or Reply("Okay, I didn't click anything.", after="hide_marks", stop=True)
            if no or not rules.said_yes(norm):
                what = "touch that app" if p.missing == "screen_allow" else "press it"
                return self._other_request(text, now, no) or Reply(f"Okay, I didn't {what}.", stop=True)
            if p.missing == "screen_allow":
                win = p.options[0]
                apps = [{"exe": k, "name": v} for k, v in self._control_apps().items() if k != win.exe]
                self.set_setting("control_apps", apps + [{"exe": win.exe, "name": win.app}])
                return self._dispatch(p.intent, now)
            win, e, how = p.options
            front = self.control.d.front()
            if front is None or front.hwnd != win.hwnd:
                return self._fail(f"{win.app} isn't in front any more, so I didn't press it.")
            if e is None:
                return self._key(win, p.intent, sure=True)
            if not self.control.d.still_there(e):
                return self._fail(f"{e.label()} has changed since I asked, so I didn't press it.")
            return self._press(win, e, how, sure=True)
        except Exception as e:
            log.warning("Using an app failed: %s", type(e).__name__)
            return self._fail("Something went wrong while using that app, so I stopped.")

    def _other_request(self, text: str, now: datetime, no: bool):
        """You asked for something else instead of answering."""
        return None if no or not self.understanding.plan(text) else self._new_request(text, now)

    @staticmethod
    def asks_a_name(p) -> bool:
        return forms.wants_a_name(forms.asks_for(p.options[1][0]))

    def _answer_box(self, p, text: str, norm: str):
        from emerus.assistant.engine import Reply
        win, left, offer = p.options
        if re.fullmatch(r"(?:stop|cancel|never ?mind|that'?s (?:all|it|enough)|i'?m done|done|quit)", norm, re.I):
            return Reply("Okay. Check the form, then submit it yourself or say click submit.", stop=True)
        if re.fullmatch(r"(?:skip|next|leave|no|nothing|pass)(?: (?:it|that|this|one|that one|this one|it blank|it empty|blank|empty))?", norm, re.I):
            return self._next_box(win, left[1:])
        front = self.control.d.front()
        if front is None or front.hwnd != win.hwnd or not self.control.d.bring(win.hwnd):
            return self._fail(f"{win.app} isn't in front any more, so I stopped filling it in.")
        e, answer = left[0], re.sub(r"[.\s]+$", "", text)
        if offer and rules.said_yes(norm) and len(norm.split()) <= 4:
            answer = offer
        elif e.kind != s.COMBO and re.search(r"e ?mail", forms.asks_for(e), re.I):
            answer = re.sub(r"\s+", "", re.sub(r"\s+dot\s+", ".", re.sub(r"\s+at\s+", "@", answer, flags=re.I), flags=re.I)).lower()
        if not self._put(win, e, answer):
            return self._next_box(win, left[1:], f"I couldn't fill in {s.short(forms.asks_for(e), 40)}, so do that one yourself.")
        return self._next_box(win, left[1:])

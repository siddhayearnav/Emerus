"""The "Emails and messages" card on the Features page: link Gmail, saved names, allowed apps."""

from __future__ import annotations

import threading

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QLineEdit, QMessageBox

from emerus.compose.mailer import HOST, MailError
from emerus.compose.talk import APPS
from emerus.ui.widgets import add_row, button, clear_layout, item_row, text


class _Done(QObject):
    done = Signal(str)  # "" or what went wrong


class MailCardMixin:
    def _feature_compose(self) -> None:
        b = self._feature("send", "Emails and messages", "Say “send an email to Maya” or “open WhatsApp and message Sam”, then just talk.",
                          "feature_compose").body(
            "Emerus writes down what you say, reads it back and sends it only after your yes. You can keep typing in another window meanwhile.")
        b.addWidget(text("Your Gmail", "label"))
        self.mail_state = text("", "body", wrap=True)
        self.mail_unlink = button("Unlink", self._unlink_mail)
        add_row(b, self.mail_state, self.mail_unlink, stretch=0)
        self.mail_from = QLineEdit()
        self.mail_from.setPlaceholderText("Your Gmail address")
        self.mail_from.setAccessibleName("Your Gmail address")
        self.mail_pass = QLineEdit()
        self.mail_pass.setEchoMode(QLineEdit.Password)
        self.mail_pass.setPlaceholderText("App password (16 letters)")
        self.mail_pass.setAccessibleName("App password")
        self.mail_go = button("Link…", self._link_mail, primary=True)
        row = add_row(b, self.mail_from, self.mail_pass, self.mail_go, stretch=0)
        row.setStretch(1, 1)
        self.mail_how = text("At myaccount.google.com/apppasswords, make a password called Emerus and paste its 16 letters here. It needs 2-Step "
                             "Verification. Not your normal Google password. Without a link, Emerus opens the finished email in Gmail and you press Send.",
                             "caption", wrap=True)
        b.addWidget(self.mail_how)
        self.mail_err = self._error(b)
        b.addWidget(text("Names it knows", "label"))
        self.mail_names = self._sublist(b)
        b.addWidget(text("Apps it may type and press Send in", "label"))
        self.mail_apps = self._sublist(b)
        self._mail_done = _Done(self)
        self._mail_done.done.connect(self._mail_linked)
        self._mail_busy = False

    def _mail_problem(self, message: str) -> None:
        self.mail_err.setText(message)
        self.mail_err.setVisible(bool(message))

    def _link_mail(self) -> None:
        mailer, a, p = self.hooks.mailer, self.mail_from.text(), self.mail_pass.text()
        if mailer is None or self._mail_busy:
            return
        self._mail_problem("")
        try:
            mailer.check(a, p)
        except MailError as e:
            self._mail_problem(str(e))
            return
        if QMessageBox.question(self, "Let Emerus go online to send your emails?",
                                f"Emerus will connect to {HOST} to test the password now, and after that only while it sends an email you "
                                "said yes to.\n\nGmail gets that email and who it's for. Your voice is never sent, and Emerus can't read "
                                "your inbox.\n\nWindows encrypts the password on this PC.") != QMessageBox.Yes:
            return
        self._mail_busy = True
        self.mail_go.setEnabled(False)
        self.mail_go.setText("Linking…")
        done = self._mail_done.done

        def run():
            try:
                mailer.link(a, p)
                problem = ""
            except MailError as e:
                problem = str(e)
            except Exception as e:
                problem = f"Linking failed ({type(e).__name__})."
            done.emit(problem)

        threading.Thread(target=run, name="emerus-mail-link", daemon=True).start()

    def _mail_linked(self, problem: str) -> None:
        self._mail_busy = False
        self.mail_go.setEnabled(True)
        self.mail_go.setText("Link…")
        self._mail_problem(problem)
        if not problem:
            self.mail_from.clear()
            self.mail_pass.clear()
        self.refresh()

    def _unlink_mail(self) -> None:
        if self.hooks.mailer is not None:
            self.hooks.mailer.unlink()
            self.refresh()

    def _mail_online(self) -> bool:
        return self.hooks.mailer is not None and self.hooks.mailer.linked() and bool(self.s.get("feature_compose"))

    def _forget(self, key: str, name: str) -> None:
        saved = self.s.get(key)
        self.s.set(key, {k: v for k, v in saved.items() if k != name} if isinstance(saved, dict) else [x for x in saved or [] if x != name])
        self._refresh_mail()

    def _refresh_mail(self) -> None:
        linked = self.hooks.mailer is not None and self.hooks.mailer.linked()
        self.mail_state.setText(f"Linked: {self.s.get('mail_address')}" if linked else "Not linked.")
        self.mail_unlink.setVisible(linked)
        for w in (self.mail_from, self.mail_pass, self.mail_go, self.mail_how):
            w.setVisible(not linked)
        clear_layout(self.mail_names)
        people = self.s.get("mail_contacts") or {}
        for name, a in sorted(people.items()):
            self.mail_names.addWidget(item_row(name.title(), a, lambda n=name: self._forget("mail_contacts", n)))
        chats = self.s.get("chat_names") or {}
        for name, chat in sorted(chats.items()):
            app, _, said = name.partition(":")
            self.mail_names.addWidget(item_row(said, f"{chat} in {APPS.get(app, app)}", lambda n=name: self._forget("chat_names", n)))
        if not people and not chats:
            self._empty(self.mail_names, "None yet. Say a name, spell the address once, and Emerus remembers it.")
        clear_layout(self.mail_apps)
        apps = self.s.get("message_apps") or []
        for a in apps:
            self.mail_apps.addWidget(item_row(APPS.get(a, a), "Emerus still asks before every message", lambda x=a: self._forget("message_apps", x)))
        if n := len((self.s.get("whatsapp_chats") or {}).get("names") or []):
            self.mail_apps.addWidget(item_row(f"{n} WhatsApp chat names", "Kept on this computer to match a misheard name. Read again the next time you send a message",
                                              lambda: (self.s.set("whatsapp_chats", {}), self._refresh_mail())))
        if not apps:
            self._empty(self.mail_apps, "None yet. Emerus asks the first time.")

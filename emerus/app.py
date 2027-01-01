"""Emerus entry point: wires storage, assistant, audio and UI together."""

from __future__ import annotations

import argparse
import logging
import os
import sys
from datetime import timedelta

from emerus import APP_NAME, __version__, netguard, paths, screenshot

log = logging.getLogger("emerus")


def _setup_logging(debug: bool) -> None:
    # Logs go to the console only, never to a file, and never include what you said.
    logging.basicConfig(
        level=logging.DEBUG if debug else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )


def _fix_windowless_streams() -> None:
    """pythonw.exe starts with sys.stdout/sys.stderr set to None; libraries that flush then crash."""
    import os

    for name in ("stdout", "stderr"):
        if getattr(sys, name) is None:
            setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))
        if getattr(sys, f"__{name}__") is None:
            setattr(sys, f"__{name}__", getattr(sys, name))


def _self_test(stt, tts) -> int:
    """Does everything that was bundled really work? Emerus says a sentence to itself, in memory: no microphone, no sound."""
    import importlib

    import numpy as np

    bad = 0
    for name in ("sounddevice", "mutagen", "recurring_ical_events", "comtypes.client", "winrt.windows.media.control", "PySide6.QtMultimedia", "PySide6.QtSvg"):
        try:
            importlib.import_module(name)
        except Exception as e:
            bad += 1
            print(f"[!!] {name}: {e!r}")
    try:
        import recurring_ical_events
        from zoneinfo import ZoneInfo

        ZoneInfo("Asia/Kolkata"), recurring_ical_events.of  # noqa: B018
        from emerus.control.windows import Windows

        Windows()._uia._run(lambda: True)
    except Exception as e:
        bad += 1
        print(f"[!!] calendar or app control: {e!r}")
    try:
        tts.load()
        stt.load()
        audio, rate = tts.render("Remind me to call Maya tomorrow at nine in the morning.")
        x = np.interp(np.arange(0, len(audio), rate / 16000), np.arange(len(audio)), audio.astype(np.float32) / 32768.0).astype(np.float32)
        heard = stt.transcribe(np.concatenate([np.zeros(8000, np.float32), x, np.zeros(8000, np.float32)]))
        good = "remind me to call" in heard.lower()
        bad += not good
        print(f"[{'ok' if good else '!!'}] Said a sentence and understood: {heard}")
        print(f"[{'ok' if stt._names else '!!'}] Second listen for names")
        bad += stt._names is None
    except Exception as e:
        bad += 1
        print(f"[!!] Speech: {e!r}")
    print("Everything works." if not bad else f"{bad} problem(s).")
    return 1 if bad else 0


def _self_test_recording() -> int:
    """Records a small window of its own with a quiet tone as laptop sound, checks the video and deletes it. No microphone."""
    import tempfile
    from datetime import datetime
    from pathlib import Path

    import numpy as np
    import sounddevice as sd
    from PySide6.QtCore import QEventLoop, Qt, QTimer, QUrl
    from PySide6.QtMultimedia import QAudioDecoder, QAudioFormat, QMediaPlayer, QVideoSink
    from PySide6.QtWidgets import QApplication, QWidget

    from emerus import screen_recorder, screen_sound

    app = QApplication(sys.argv[:1])

    def wait(ms, *signals):
        got, loop = [], QEventLoop()
        for s in signals:
            s.connect(lambda *a: (got.append(a), loop.quit()))
        QTimer.singleShot(ms, loop.quit)
        loop.exec()
        return got[0] if got else None

    window = QWidget(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus)
    window.setAttribute(Qt.WA_ShowWithoutActivating)
    window.setStyleSheet("background: rgb(30, 160, 60)")
    window.setGeometry(app.primaryScreen().availableGeometry().x() + 40, app.primaryScreen().availableGeometry().y() + 40, 320, 240)
    window.show()
    wait(500)
    scale = window.devicePixelRatioF()
    rect = tuple(round(v * scale) for v in window.geometry().getRect())
    good = {}
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        r = screen_recorder.ScreenRecorder()
        r.start(rect, Path(folder), datetime.now(), {screen_sound.LAPTOP})
        if wait(20_000, r.started, r.failed) != ():
            print("[!!] The recording didn't start")
            return 1
        t = np.arange(int(48_000 * 1.5)) / 48_000
        sd.play((0.01 * np.sin(2 * np.pi * 1000 * t)).astype(np.float32), 48_000)
        QTimer.singleShot(2500, r.stop)
        saved = wait(20_000, r.saved, r.failed)
        window.close()
        if not saved or len(saved) != 3:
            print(f"[!!] No video: {saved}")
            return 1
        path = saved[0]
        good[f"Saved a video of {saved[1]:.1f} seconds, {path.stat().st_size // 1024} KB"] = saved[1] > 1 and not saved[2]
        player, sink = QMediaPlayer(), QVideoSink()
        player.setVideoSink(sink)
        seen = []
        sink.videoFrameChanged.connect(lambda f: seen.append(f.toImage()) if f.isValid() else None)
        player.setSource(QUrl.fromLocalFile(str(path)))
        player.play()
        wait(1500)
        player.stop()
        player.setSource(QUrl())
        c = seen[-1].pixelColor(20, 20).getRgb()[:3] if seen else None
        good[f"It shows the test window (color {c})"] = c is not None and abs(c[0] - 30) < 25 and abs(c[1] - 160) < 25 and abs(c[2] - 60) < 25
        form = QAudioFormat()
        form.setSampleRate(48_000)
        form.setChannelCount(1)
        form.setSampleFormat(QAudioFormat.Int16)
        decoder, pieces = QAudioDecoder(), []
        decoder.setAudioFormat(form)
        decoder.setSource(QUrl.fromLocalFile(str(path)))
        decoder.bufferReady.connect(lambda: pieces.append(np.frombuffer(bytes(decoder.read().constData()), np.int16)))
        decoder.start()
        wait(10_000, decoder.finished)
        x = np.concatenate(pieces).astype(np.float64) if pieces else np.zeros(48_000)
        power = np.abs(np.fft.rfft(x))
        hz = np.fft.rfftfreq(len(x), 1 / 48_000)
        near = (hz > 990) & (hz < 1010)
        around = (hz > 800) & (hz < 1200) & ~near
        good[f"It has the laptop's sound (tone {power[near].max():.0f}, around it {np.median(power[around]):.0f})"] = power[near].max() > 20 * max(1.0, np.median(power[around]))
        decoder.setSource(QUrl())
        wait(200)
    for what, ok in good.items():
        print(f"[{'ok' if ok else '!!'}] {what}")
    return 0 if all(good.values()) else 1


def _quit_running() -> int:
    """Ask the running Emerus to quit and wait until it's gone, so its files can be replaced or removed."""
    from PySide6.QtCore import QCoreApplication
    from PySide6.QtNetwork import QLocalSocket

    _app = QCoreApplication(sys.argv[:1])  # noqa: F841 - Qt needs one
    sock = QLocalSocket()
    sock.connectToServer(paths.instance_name())
    if sock.waitForConnected(300):
        sock.write(b"quit")
        sock.waitForBytesWritten(1000)
        pid = bytes(sock.readAll()) if sock.waitForReadyRead(5000) else b""
        if not pid.isdigit():
            return 1  # an older Emerus, which can't be asked
        if sys.platform == "win32":
            import ctypes

            k = ctypes.windll.kernel32
            k.OpenProcess.restype, k.WaitForSingleObject.argtypes = ctypes.c_void_p, [ctypes.c_void_p, ctypes.c_ulong]
            running = k.OpenProcess(0x00100000, False, int(pid))  # SYNCHRONIZE
            if running and k.WaitForSingleObject(running, 20_000):
                return 1
        return 0
    if paths.db_path().is_file():  # it isn't running, but it may have crashed while it blocked sites
        from emerus.focus.siteblock import SiteBlocker
        from emerus.storage.db import Database
        from emerus.storage.settings import Settings

        db = Database(paths.db_path())
        settings = Settings(db)
        SiteBlocker(lambda d: settings.set("lockin_saved_proxy", d), lambda: settings.get("lockin_saved_proxy")).recover()
        db.close()
    return 0


FALLBACK_HOTKEYS = ["Ctrl+Alt+E", "Ctrl+Shift+Space", "Ctrl+Alt+J"]


def main(argv: list[str] | None = None) -> int:
    _fix_windowless_streams()
    ap = argparse.ArgumentParser(prog="emerus", description="Private local assistant")
    ap.add_argument("--debug", action="store_true")
    ap.add_argument("--text-only", action="store_true", help="Don't load voice components")
    ap.add_argument("--check", action="store_true", help="Print component status and exit")
    ap.add_argument("--self-test", action="store_true", help="Load everything, let Emerus listen to its own voice, and exit")
    ap.add_argument("--self-test-recording", action="store_true", help="Record a small test window with laptop sound, check the video, and exit")
    ap.add_argument("--quit", action="store_true", help="Close the running Emerus, for the installer")
    args = ap.parse_args(argv)
    _setup_logging(args.debug)

    # First thing: block any outbound network from this process.
    netguard.install()

    if args.quit:
        return _quit_running()
    if args.self_test_recording:
        return _self_test_recording()

    from emerus.assistant.engine import Engine
    from emerus.assistant.llm import OllamaClient
    from emerus.audio.load import stay_quick
    from emerus.audio.ownvoice import OwnVoice
    from emerus.audio.stt import SpeechToText
    from emerus.audio.tts import TextToSpeech
    from emerus.audio.wakeword import WakeWord
    from emerus.storage.db import Database
    from emerus.storage.migrate import merge_old_data
    from emerus.storage.settings import Settings

    db = Database(paths.db_path())
    merge_old_data(db, paths.old_data_dirs())
    settings = Settings(db)
    s = settings.get

    stay_quick()
    threads = min(int(s("whisper_threads")), max(2, (os.cpu_count() or 4) - 2))
    stt = SpeechToText(paths.models_dir() / "whisper" / s("whisper_model_file"), threads=threads)
    tts = TextToSpeech.from_settings(paths.models_dir(), s) if s("tts_enabled") else None
    from emerus.assistant.myphrases import MyPhrases

    mine = MyPhrases(lambda: s("my_phrases"))  # your own words for commands
    name = OwnVoice(paths.data_dir() / "anubhav_sound.npz")  # how you say it, once taught
    wake = None
    if s("wake_word_enabled"):
        if s("wake_word") == "hey_emerus":
            from emerus.audio.wakephrase import WakePhrase

            wake = WakePhrase(stt, float(s("wake_threshold")), mine=mine, alone=lambda: bool(s("phrases_without_wake")),
                              name=name)
        else:
            wake = WakeWord(s("wake_word"), float(s("wake_threshold")))
    llm = None
    llm_error = None
    if s("llm_enabled"):
        try:
            llm = OllamaClient(s("ollama_host"), s("ollama_model"))
        except ValueError as e:
            llm_error = str(e)

    if args.self_test:
        return _self_test(stt, tts or TextToSpeech.from_settings(paths.models_dir(), s))

    if args.check:
        print(f"{APP_NAME} {__version__}")
        print(f"Data: {paths.db_path()}")
        print(f"Models: {paths.models_dir()}")
        for name, comp in (("Speech recognition", stt), ("Voice", tts), ("Wake word", wake)):
            if comp is None:
                print(f"[off] {name}")
            else:
                ok, msg = comp.check()
                print(f"[{'ok' if ok else '!!'}] {name}: {msg}")
        if llm is not None:
            ok, msg = llm.check()
            print(f"[{'ok' if ok else '!!'}] Language model: {msg}")
        else:
            print(f"[off] Language model {llm_error or ''}")
        try:
            import sounddevice as sd

            print(f"[ok] Default microphone: {sd.query_devices(kind='input')['name']}")
        except Exception as e:
            print(f"[!!] Microphone: {e}")
        return 0

    from PySide6.QtCore import QEvent, QObject, QTimer
    from PySide6.QtNetwork import QLocalServer, QLocalSocket
    from PySide6.QtWidgets import QApplication, QMessageBox, QSystemTrayIcon

    from emerus.audio.pipeline import Components, VoicePipeline
    from emerus.music.player import LocalMusicLibraryLoader, LocalMusicPlayer, MusicLibrary
    from emerus.ui.hotkey import GlobalHotkey
    from emerus.ui.icons import app_icon, window_icon
    from emerus.ui.menu import OptionsMenu
    from emerus.ui.popup import Popup
    from emerus.ui.desktop_widgets import WidgetManager
    from emerus.ui.main_window import Hooks, MainWindow

    app = QApplication(sys.argv[:1])
    from emerus.ui import theme as ui_theme

    if not settings.get("outline_reset"):
        # The outline used to be white by default. Move that old default to the new one, once.
        if str(settings.get("outline_color")).lower() == "#ffffff":
            settings.set("outline_color", ui_theme.OUTLINE_DEFAULT)
        settings.set("outline_reset", True)
    ui_theme.set_outline(str(settings.get("outline_color")))
    app.setApplicationName(APP_NAME)
    if sys.platform == "win32":
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_NAME)  # else the taskbar shows Python's icon
    logo = window_icon()
    app.setWindowIcon(logo)
    app.setQuitOnLastWindowClosed(False)

    # Single instance via a local named pipe (no network). A second launch opens the popup.
    sock = QLocalSocket()
    sock.connectToServer(paths.instance_name())
    if sock.waitForConnected(300):
        sock.write(b"show")
        sock.flush()
        sock.waitForBytesWritten(300)
        return 0
    QLocalServer.removeServer(paths.instance_name())
    server = QLocalServer()
    server.listen(paths.instance_name())

    if not QSystemTrayIcon.isSystemTrayAvailable():
        QMessageBox.critical(None, APP_NAME, "No system tray is available on this desktop.")
        return 1

    library = MusicLibrary(s("music_folder"))
    music = LocalMusicPlayer(library, volume=float(s("music_volume")))
    LocalMusicLibraryLoader.scan_in_background(library)

    # ---- optional: plugins, file search index, phone handoff (each off until switched on)
    import threading

    from emerus.assistant import filesearch, pomodoro, recurrence, routines
    from emerus import handoff as handoff_mod
    from emerus.handoff import HandoffServer, new_token
    from emerus.assistant.closeapp import AppCloser
    from emerus.assistant.tidy import FileSorter
    from emerus.control.handlers import Control
    from emerus.assistant.understand import Understanding
    from emerus.music.spotify import Spotify
    from emerus.plugins import PluginManager
    from emerus.storage.db import now_local as _now

    plugins = PluginManager(paths.data_dir(), settings.get, settings.set, db=db, clock=_now)
    plugins.scan()
    search_index = filesearch.SearchIndex(paths.data_dir() / "search_index.db")
    handoff = HandoffServer(lambda: str(settings.get("handoff_token") or ""), port=int(settings.get("handoff_port")))

    from emerus.calendar.service import CalendarService

    calendar = CalendarService(settings.get, settings.set)  # stays offline until you link one

    from emerus.compose.files import Files
    from emerus.compose.mailer import Mailer
    from emerus.compose.session import Composer
    from emerus.compose.chats import ChatList
    from emerus.compose.whatsapp import WhatsApp

    mailer = Mailer(settings.get, settings.set)  # stays offline until you link Gmail, and between emails
    message_apps = {"whatsapp": WhatsApp(known=ChatList(settings.get, settings.set))} if sys.platform == "win32" else {}
    composer = Composer(mailer, settings.get, settings.set, chats=message_apps.get, files=Files(settings.get, search_index))

    from emerus import screen_recorder, screen_sound
    from emerus.ui.record_pill import RecordPill

    recorder = screen_recorder.ScreenRecorder()
    engine = Engine(db, music=music, llm=llm, setting=settings.get, set_setting=settings.set,
                    plugins=plugins, search=search_index,
                    understanding=Understanding(user_file=paths.data_dir() / "my_commands.json", mine=mine),
                    spotify=Spotify(note=paths.data_dir() / "last_song_request.json"), closer=AppCloser(),
                    files=FileSorter(paths.data_dir() / "last_file_move.json"),
                    calendar=calendar,
                    control=Control(), composer=composer, recording=lambda: recorder.on,
                    recorded=lambda: recorder.sound)
    if wake is not None:
        wake.recording, wake.ends_recording = engine.recording, engine.ends_recording
    stt.artists = engine.understanding.artists  # names to listen for after "play"
    if llm_error:
        engine.llm_status = llm_error

    popup = Popup()
    popup.winId()  # create the native window so the hotkey can target it
    tray = QSystemTrayIcon(app_icon("Processing"))
    tray.setToolTip(f"{APP_NAME}: starting")

    pipeline = VoicePipeline(
        engine,
        Components(stt=stt, tts=tts, wake=wake, name=name),
        settings.get,
    )
    pipeline.times.file = paths.data_dir() / "response_times.json"
    if args.text_only:
        pipeline.c.stt = None
        pipeline.c.tts = None
        pipeline.c.wake = None

    from emerus.assistant import features
    from emerus.storage.db import now_local

    state = {"state": "Processing", "mic": False}

    def refresh_tray():
        tray.setIcon(app_icon(state["state"], state["mic"]))
        mic = "microphone ON" if state["mic"] else "microphone off"
        extra = [x for x in (features.lockin_status(settings.get, now_local()),
                             features.dnd_status(settings.get, now_local()),
                             pomodoro.short_status(settings.get, now_local()) if pomodoro.active(settings.get) else "")
                 if x]
        tray.setToolTip(f"{APP_NAME}: {state['state']} ({mic})" + "".join(f"\n{x}" for x in extra))

    def on_state(st, detail):
        state["state"] = st
        popup.set_state(st, detail)
        if st == "Error" and guide.out:  # a problem has to be seen
            show_popup(focus=False)
        refresh_tray()

    def on_mic(on):
        state["mic"] = on
        popup.set_mic(on)
        refresh_tray()

    def toggle_pause():
        if pipeline.paused:
            pipeline.resume()
        else:
            pipeline.pause()

    def mic_button():
        """The microphone button on the Home page: off if it's on, on if it's off."""
        if pipeline.paused:
            pipeline.resume()
            pipeline.push_to_talk()  # you just reached for it, so listen now
        elif pipeline.wake_ok or state["mic"] or not pipeline.voice_ok:
            pipeline.pause()
        else:
            pipeline.push_to_talk()

    def hide_to_tray():
        """The X: stay in the tray, quiet, until the wake phrase (or a tray click)."""
        guide.stop()
        popup.hide()
        pipeline.dismiss()
        if pipeline.paused or not pipeline.wake_ok:
            tray.showMessage(APP_NAME, "Emerus is in the tray. The wake phrase is off right now, "
                             "so click the tray icon to bring it back.", logo, 5000)

    def on_paused(p):
        popup.set_paused(p)
        if p:
            music.duck(False)

    def on_reply(text):
        popup.show_reply(text)
        if corner.isVisible():
            corner.hide()
            popup.appear(focus=False)
        if not (asked["q"] and asked["q"] in text) and not writing["yes"]:
            asked["q"] = ""
            guide.finish(popup.picture)  # done, unless this is the question it is showing next to the box
        if not popup.isVisible() and not compose_card.isVisible() and not guide.out:  # those show it already
            tray.showMessage(APP_NAME, text, logo, 5000)

    # A question stays on screen until it's answered, also one about an email or message ("Should I send it?").
    popup.waiting = lambda: engine.has_pending or bool(engine.composer and engine.composer.asking)
    pipeline.state_changed.connect(on_state)
    pipeline.mic_active.connect(on_mic)
    pipeline.heard.connect(popup.show_heard)
    pipeline.replied.connect(on_reply)
    pipeline.working.connect(popup.show_reply)
    pipeline.component_status.connect(popup.set_component)
    pipeline.paused_changed.connect(on_paused)

    if llm is None:
        popup.set_component("Language model", False, llm_error or "Turned off in Settings. Built-in phrases still work.")

    # Duck music while Emerus listens or speaks.
    pipeline.state_changed.connect(lambda st, _d: music.duck(st in ("Speaking",) or (st == "Listening" and _d.startswith("I'm listening"))))

    popup.mute_clicked.connect(toggle_pause)  # stops listening and talking
    popup.hide_clicked.connect(hide_to_tray)  # the wake phrase still works while hidden
    popup.text_submitted.connect(pipeline.submit_text)

    def settings_saved():
        ok, msg = hotkey.register(settings.get("hotkey"))
        popup.set_component("Shortcut", ok, msg)
        from pathlib import Path

        f = settings.get("music_folder")
        library.folder = Path(f).expanduser() if f else None
        LocalMusicLibraryLoader.scan_in_background(library)

    # ---- dictation pad (optional feature)
    from emerus.ui.dictation_pad import DictationPad

    pad = DictationPad(start=pipeline.start_dictation, stop=pipeline.stop_dictation,
                       set_text=pipeline.dictation_set_text, clear=pipeline.dictation_clear,
                       answer=pipeline.submit_text)

    def open_pad():
        pad.show()
        pad.raise_()
        pad.activateWindow()

    def on_dictation(active):
        pad.set_active(active)
        if active:
            open_pad()

    pipeline.dictation_active.connect(on_dictation)
    pipeline.dictation_text.connect(pad.set_text)
    pipeline.dictation_saved.connect(pad.mark_saved)
    pipeline.dictation_prompt.connect(pad.show_prompt)
    pipeline.state_changed.connect(pad.set_state)

    # ---- the email or message you're dictating (optional feature)
    from emerus.ui.compose_card import ComposeCard

    from emerus.ui.shark_cursor import CornerShark, SharkCursor, Step, on_screen

    corner = CornerShark()
    guide = SharkCursor()  # the shark turns into this while something is filled in
    compose_card = ComposeCard(pipeline.compose, guide)
    writing = {"yes": False}
    asked = {"q": ""}  # about the box the fin is at

    def on_compose(d):
        was, writing["yes"] = writing["yes"], d["open"] and (d["listening"] or d["busy"])
        if writing["yes"] and not was:
            guide.begin(*(corner if corner.isVisible() else popup).picture())
            popup.hide()
        elif corner.isVisible():
            popup.appear(focus=False)
        corner.hide()
        compose_card.show_draft(d)
        if was and not writing["yes"]:
            guide.finish(popup.picture)

    def on_behind(text):
        """Looking for a chat in WhatsApp, say: there's nothing on screen to point at."""
        if not compose_card.isVisible() or not guide.out:
            popup.hide()
            corner.tell(text, compose_card.geometry() if compose_card.isVisible() else None)

    def on_pointing(rect, question, there):
        at, asked["q"] = on_screen(rect), ""
        if at is None or question and not (pipeline.voice_ok and not pipeline.paused):  # you'll type the answer, in the popup
            there()
            return
        if not guide.out or not writing["yes"]:
            guide.begin(*popup.picture(), quick=True)
            popup.hide()
        asked["q"] = question
        guide.visit(Step(lambda: at, click=not question, act=lambda t: t >= 1 and there(), note=question))

    def on_question_gone():
        if asked["q"] and not engine.has_pending and not writing["yes"]:
            asked["q"] = ""
            guide.finish(popup.picture)  # nobody answered

    question_timer = QTimer()
    question_timer.timeout.connect(on_question_gone)
    question_timer.start(1000)
    pipeline.behind.connect(on_behind)
    pipeline.pointing.connect(on_pointing)
    pipeline.compose_changed.connect(on_compose)
    guide.landed.connect(lambda: popup.appear(focus=False))
    pipeline.compose_copy.connect(app.clipboard().setText)

    # ---- floating music island (shows only while music is playing or paused, here or in Spotify)
    from emerus.music.now_playing import IslandPlayer, SpotifyNow
    from emerus.ui.music_island import MusicIsland

    spotify_now = SpotifyNow(engine.spotify, lambda: bool(settings.get("widget_music") and settings.get("feature_spotify")))
    spotify_now.start()
    island = MusicIsland(IslandPlayer(music, spotify_now), settings)
    popup.avoid = lambda: island.frameGeometry() if island.isVisible() else None  # both start at the top middle
    island.moved.connect(popup.place)

    # ---- numbers on what can be clicked (optional app control)
    from emerus.ui.marks import Marks

    marks = Marks(engine.control)
    pipeline.action_after.connect(lambda a: marks.show_marks() if a == "show_marks" else marks.hide() if a == "hide_marks" else None)

    # ---- "Anubhav"
    from emerus.ui.dogs import Dogs

    pack = Dogs()
    pipeline.action_after.connect(lambda a: pack.release() if a == "dogs" else None)

    # ---- lock-in mode (optional feature)
    from emerus.focus.siteblock import SiteBlocker
    from emerus.ui.focus_bar import FocusBar
    from emerus.ui.lockin_intro import LockInIntro

    blocker = SiteBlocker(save=lambda d: settings.set("lockin_saved_proxy", d or {}),
                          load=lambda: settings.get("lockin_saved_proxy"))
    blocker.recover()  # undo a block left behind if Emerus crashed last time
    intro = LockInIntro(style=lambda: settings.get("lockin_animation"))

    def lockin_ui_on(play=True):
        ok, msg = blocker.start(list(settings.get("lockin_blocked_sites") or []))
        if not ok:
            notify(APP_NAME, msg, speak=False)
        bar.show_bar()
        if play and settings.get("lockin_intro"):
            intro.play()
        refresh_tray()
        window.refresh()

    def lockin_ui_off():
        blocker.stop()
        if intro.isVisible():  # unlocked before the animation was over
            intro.finish()
        bar.hide()
        refresh_tray()
        window.refresh()

    def lockin_start(minutes):
        pipeline.submit_text(f"lock in for {minutes} minutes" if minutes else "lock in")

    def lockin_end():
        pipeline.submit_text("unlock")

    def lockin_sites_changed():
        if features.lockin_active(settings.get, now_local()):
            blocker.start(list(settings.get("lockin_blocked_sites") or []))
            bar.rebuild()

    bar = FocusBar(settings, on_unlock=lockin_end, on_add=lambda: open_window("Features"), clock=now_local)
    pipeline.action_after.connect(lambda a: lockin_ui_on() if a == "lockin" else (lockin_ui_off() if a == "unlock" else None))

    pipeline.action_after.connect(
        lambda a: island.set_tucked(a == "hide_island") if a in ("hide_island", "show_island") else None)

    # ---- background services for optional features
    index_job = {"thread": None, "stop": False}

    def reindex(force=False):
        if not settings.get("feature_file_search"):
            return
        t = index_job["thread"]
        if t is not None and t.is_alive():
            return
        folders = list(settings.get("search_folders") or [])

        def run():
            try:
                n = search_index.update(folders, stop=lambda: index_job["stop"])
                log.info("Search index updated (%d files read)", n)
            except Exception as e:  # never let indexing take Emerus down
                log.warning("Search indexing failed: %s", e)

        index_job["thread"] = threading.Thread(target=run, name="emerus-index", daemon=True)
        index_job["thread"].start()

    def delete_search_index():
        search_index.delete()
        if settings.get("feature_file_search"):
            QTimer.singleShot(2000, lambda: reindex(True))

    def sync_services():
        """Start or stop the optional background parts to match the feature switches."""
        if handoff_mod.AVAILABLE and settings.get("feature_phone_handoff"):
            if not settings.get("handoff_token"):
                settings.set("handoff_token", new_token())
            if not handoff.running:
                ok, msg = handoff.start()
                if not ok:
                    log.warning(msg)
        elif handoff.running:
            handoff.stop()
        if settings.get("feature_file_search"):
            if search_index.last_built is None and not search_index.building:
                reindex()
        elif search_index.exists():
            search_index.delete()  # off means no index is kept
        plugins.scan()
        calendar.sync()

    def handoff_test():
        handoff.push(APP_NAME, "Test from Emerus. If you can see this, phone handoff works.")

    pipeline.action_after.connect(lambda a: reindex() if a == "files_moved" else None)  # so search finds them
    index_timer = QTimer()
    index_timer.timeout.connect(lambda: reindex())
    index_timer.start(30 * 60 * 1000)
    QTimer.singleShot(20_000, sync_services)
    calendar_timer = QTimer()
    calendar_timer.timeout.connect(calendar.refresh_soon)  # does nothing unless a calendar is linked
    calendar_timer.start(10 * 60 * 1000)

    widgets = WidgetManager(settings, db, on_change=lambda: window.refresh())
    widgets.avoid = island.resting_place
    island.settled.connect(lambda: widgets.arrange())
    window = MainWindow(settings, db, Hooks(
        submit_text=pipeline.submit_text,
        toggle_mic=mic_button,
        push_to_talk=pipeline.push_to_talk,
        settings_saved=settings_saved,
        widgets_changed=lambda: (widgets.sync(), sync_services()),
        checklist_changed=widgets.refresh,
        open_dictation=open_pad,
        dnd_changed=refresh_tray,
        outline_changed=lambda c: apply_outline(c),
        lockin_start=lockin_start,
        lockin_end=lockin_end,
        lockin_sites_changed=lockin_sites_changed,
        lockin_preview=lambda: intro.play(),
        plugins=plugins,
        search=search_index,
        handoff=handoff,
        calendar=calendar,
        mailer=mailer,
        reindex=reindex,
        handoff_test=handoff_test,
        delete_search_index=delete_search_index,
        mic_access=lambda on: pipeline.resume() if on else pipeline.pause(),
        open_popup=lambda: show_popup(),
    ))
    if features.lockin_active(settings.get, now_local()):
        QTimer.singleShot(1000, lambda: lockin_ui_on(play=False))  # still locked in from before

    def apply_outline(color):
        ui_theme.set_outline(color)
        for w in [popup, window, pad, island, bar, compose_card] + list(widgets.windows()):
            ui_theme.restyle(w)
    pipeline.replied.connect(lambda _t: QTimer.singleShot(300, widgets.refresh))
    QTimer.singleShot(800, widgets.sync)
    pipeline.state_changed.connect(window.set_state)
    pipeline.mic_active.connect(window.set_mic)
    pipeline.paused_changed.connect(window.set_paused)
    pipeline.replied.connect(window.show_reply)

    def open_window(page="Home"):
        window.go(page)
        window.show()
        window.raise_()
        window.activateWindow()

    def show_popup(focus=True):
        """Opened by hand (focus) it has a box to type in. Otherwise it leaves your keyboard alone."""
        guide.stop()  # there is one shark
        corner.hide()
        popup.appear(focus)

    shown_by_wake = {"yes": False}

    def on_woken():
        shown_by_wake["yes"] = not popup.isVisible()
        if shown_by_wake["yes"]:
            show_popup(focus=False)  # don't take the keyboard from the app you're in

    def on_false_alarm():
        if shown_by_wake["yes"] and not popup.underMouse() and not popup.input.text().strip():
            popup.hide()

    pipeline.woken.connect(on_woken)
    pipeline.false_alarm.connect(on_false_alarm)

    def on_dismiss(what):
        if what == "dismiss":
            pipeline.dismiss()
            guide.stop()
            popup.hide()

    pipeline.action_after.connect(on_dismiss)

    def on_screenshot(what):
        if what != "screenshot":
            return
        popup.setWindowOpacity(0.0)  # keep Emerus itself out of the picture

        def take():
            try:
                path = screenshot.take(screenshot.folder(), now_local())
                popup.show_reply(f"Screenshot saved in {path.parent.parent.name} > {path.parent.name}, and copied so you can paste it.")
            except Exception as e:
                logging.getLogger("emerus").warning("Screenshot failed: %s", e)
                popup.show_reply(f"That didn't work: {e}.")
            finally:
                popup.setWindowOpacity(1.0)

        QTimer.singleShot(120, take)  # Windows needs a moment to redraw what was behind it

    pipeline.action_after.connect(on_screenshot)

    # ---- "record my screen"
    def show_recording(path=None):
        path = path or screen_recorder.latest(screen_recorder.folder())
        if path is None or not path.exists():
            popup.show_reply("I don't see any recordings yet. Say “record my screen” to make one.")
        else:
            filesearch.open_file(str(path), True)  # its folder, with the video selected

    def on_record(after):
        what, _, sound = after.partition(":")
        changes = [(x[1:], x[0] == "+") for x in sound.split(",") if x]  # "+mic,-laptop"
        if what == "record_start" and not recorder.on:
            on = {name for name, key in ((screen_sound.LAPTOP, "record_laptop_sound"), (screen_sound.MIC, "record_mic")) if settings.get(key)}
            for name, add in changes:
                (on.add if add else on.discard)(name)
            popup.hide()
            screen_recorder.keep_out_of_video(popup)
            try:
                recorder.start(screen_recorder.screen_under_mouse(), screen_recorder.folder(), now_local(), on, settings.get("input_device"))
                pill.show_sound(recorder.sound)
                pill.starting()
            except OSError as e:
                recording_over(f"I couldn't record: {e}.")
        elif what == "record_stop" and recorder.on:
            pill.saving()
            recorder.stop()
        elif what == "record_sound":
            for name, add in changes:
                recorder.switch(name, add)
        elif what == "record_show":
            show_recording()

    def recording_over(say, pill_too=True):
        screen_recorder.keep_out_of_video(popup, False)
        if pill_too:
            pill.over()
        show_popup(focus=False)
        popup.show_reply(say)

    def recording_saved(path, seconds, why):
        pill.saved(path, seconds)
        ended = f"The recording stopped because {why}. " if why else ""
        recording_over(f"{ended}Recording saved in {path.parent.parent.name} > {path.parent.name}.", pill_too=False)

    pill = RecordPill(lambda: recorder.seconds, lambda: on_record("record_stop"), show_recording, recorder.switch)
    recorder.started.connect(pill.recording)
    recorder.saved.connect(recording_saved)
    recorder.sound_changed.connect(lambda: pill.show_sound(recorder.sound))
    recorder.lost.connect(lambda name: (show_popup(focus=False), popup.show_reply(
        f"I couldn't record {screen_sound.NAMES[name]}, so I switched it off. The recording goes on.")))
    recorder.failed.connect(lambda why: recording_over(f"I couldn't record: {why}."))
    pipeline.action_after.connect(on_record)

    # ---- while the popup shows, you can just talk
    class Showing(QObject):
        def eventFilter(self, _popup, event):  # noqa: N802
            if event.type() in (QEvent.Show, QEvent.Hide):
                pipeline.set_showing(event.type() == QEvent.Show)
            return False

    showing = Showing(popup)
    popup.installEventFilter(showing)
    pipeline.set_showing(popup.isVisible())

    # ---- tuck the popup away when it's been quiet. "Hey Emerus" brings it back.
    from emerus.ui import autohide

    hidden_mid_recording = {"yes": False}

    def popup_status():
        if not pipeline.started or state["state"] == "Speaking" or menu.isVisible():
            return autohide.ACTIVE
        if state["state"] == "Processing" or pipeline.dictating or pipeline.expects_you:
            return autohide.WAIT
        return None

    def on_quiet():
        hidden_mid_recording["yes"] = pipeline.recording
        pipeline.end_conversation()
        popup.hide()

    def on_heard(_text):
        if hidden_mid_recording["yes"] and not popup.isVisible():
            show_popup(focus=False)  # it was a request after all, not noise
        hidden_mid_recording["yes"] = False

    hider = autohide.AutoHide(popup, lambda: settings.get("conversation_seconds"), popup_status, on_quiet)
    pipeline.heard.connect(on_heard)

    def toggle_popup():
        if popup.isVisible():
            hide_to_tray()
        else:
            show_popup()

    def on_hotkey():
        show_popup()
        if settings.get("hotkey_push_to_talk"):
            pipeline.push_to_talk()

    def listen_now():
        show_popup(focus=False)
        if pipeline.paused:
            pipeline.resume()
        pipeline.push_to_talk()

    menu = OptionsMenu(
        window, mute=toggle_pause, muted=lambda: pipeline.paused,
        listen=listen_now, can_listen=lambda: pipeline.voice_ok, type_request=lambda: show_popup(),
        open_page=open_window,
        dictation=lambda: open_pad() if settings.get("feature_dictation") else open_window("Features"),
        show_island=lambda: island.set_tucked(False), island_hidden=lambda: island.tucked,
        notes=popup.setup_notes, show_notes=lambda t: (show_popup(focus=False), popup.show_reply(t)),
        toggle=toggle_popup, showing=popup.isVisible, quit_app=app.quit)
    popup.menu_requested.connect(menu.popup)
    tray.setContextMenu(menu)
    tray.activated.connect(lambda reason: toggle_popup() if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick) else None)
    tray.show()

    def called():
        """Emerus was started a second time, or the installer needs it to close."""
        sock = server.nextPendingConnection()

        def read():
            if bytes(sock.readAll()) == b"quit":
                sock.write(str(os.getpid()).encode())
                sock.waitForBytesWritten(1000)
                app.quit()
            else:
                show_popup()

        sock.disconnected.connect(sock.deleteLater)
        sock.readyRead.connect(read)
        if sock.bytesAvailable():
            read()

    server.newConnection.connect(called)

    hotkey = GlobalHotkey(app, on_hotkey, hwnd=int(popup.winId()))
    ok, msg = hotkey.register(settings.get("hotkey"))
    if not ok and "already used" in msg and settings.get("hotkey") == "Ctrl+Alt+Space":
        for alt in FALLBACK_HOTKEYS:
            ok2, msg2 = hotkey.register(alt)
            if ok2:
                settings.set("hotkey", alt)
                ok, msg = True, f"Shortcut: {alt} (Ctrl+Alt+Space is used by another program)"
                break
    popup.set_component("Shortcut", ok, msg)

    # ---- reminder scheduler
    from emerus.assistant.timeparse import describe

    def fire(r, missed=False):
        now = now_local()
        if r.repeat:
            # Repeating: move it to the next time instead of finishing it. Missed ones fire once.
            from datetime import time as _time

            nxt = recurrence.next_occurrence(r.repeat, _time(r.due_at.hour, r.due_at.minute), max(now, r.due_at))
            if nxt is not None:
                db.reschedule_reminder(r.id, nxt)
            else:
                db.mark_fired(r.id)
        else:
            db.mark_fired(r.id)
        engine.note_fired(r)  # so "snooze" or "move that to 5pm" work right after
        when = f" (was due {describe(r.due_at, now)})" if missed else ""
        text = f"Reminder: {r.text}{when}"
        tray.showMessage(f"{APP_NAME} reminder", text, logo, 15000)
        popup.show_reply(text)
        pipeline.say(text)
        to_phone("reminders", f"{APP_NAME} reminder", text)

    def to_phone(kind, title, text):
        if handoff.running and (settings.get("handoff_events") or {}).get(kind):
            handoff.push(title, text)

    def notify(title, text, speak=True, kind=None):
        tray.showMessage(title, text, logo, 15000)
        popup.show_reply(text)
        if speak:
            pipeline.say(text)
        if kind:
            to_phone(kind, title, text)

    def check_due(startup=False):
        now = now_local()
        # Optional: do not disturb holds things back. Nothing is marked as done,
        # so held reminders and alerts are delivered as soon as it ends.
        # Optional: Pomodoro. Runs first, because it starts and ends its own lock-ins.
        for ev in pomodoro.tick(settings.get, settings.set, db, now):
            act = engine.apply_pomodoro_lock(ev, now)
            if act == "lockin":
                lockin_ui_on(play=False)
            elif act == "unlock":
                lockin_ui_off()
            notify(f"{APP_NAME} Pomodoro", ev.message, kind="pomodoro")
        dnd = features.holding_alerts(settings.get, now)  # do not disturb or lock-in
        refresh_tray()
        until = str(settings.get("lockin_until") or "")
        if until and not features.lockin_active(settings.get, now):
            settings.set("lockin_until", "")  # a timed lock-in ended, or the feature was switched off
            pomodoro.lockin_ended(settings.get, settings.set, db, now, until)  # focus stats
            owned = settings.get("pomodoro_owns_lockin")
            settings.set("pomodoro_owns_lockin", False)
            if blocker.active or bar.isVisible():
                lockin_ui_off()
                if not owned:
                    notify(APP_NAME, "Lock-in is over.", speak=True)
            dnd = features.holding_alerts(settings.get, now)
        if not dnd:
            if settings.get("dnd_until") not in ("", "on"):
                settings.set("dnd_until", "")  # a timed DND has ended
            for r in db.due_reminders(now):
                fire(r, missed=startup or (now - r.due_at).total_seconds() > 120)
            for r in db.reminders_between(now, now + timedelta(seconds=10)):  # a timer goes off on time, not at the next check
                QTimer.singleShot(max(0, int((r.due_at - now).total_seconds() * 1000)) + 50, check_due)
        db.purge_old(now)
        # Optional: deadline alerts
        if settings.get("feature_deadlines"):
            labels = list(settings.get("deadline_alerts") or [])
            for d, label, text in features.due_deadline_alerts(db, now, labels):
                if dnd and not (settings.get("dnd_allow_urgent") and features.is_urgent_alert(label)):
                    continue
                for lb in label.split(","):
                    db.mark_deadline_alert(d.id, lb, done=(lb == "due"))
                notify(f"{APP_NAME} deadline", text, kind="deadlines")
            db.purge_old_deadlines(now)
        # Optional: daily brief, once a day
        if not dnd and features.brief_is_due(settings.get, now):
            settings.set("daily_brief_last", now.date().isoformat())
            midnight = now.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
            events = calendar.known(now, midnight) if calendar.on() else None
            text = features.brief_text(db, now, bool(settings.get("feature_deadlines")), events)
            notify(f"{APP_NAME} daily brief", text, speak=bool(settings.get("daily_brief_speak")), kind="brief")
        # Optional: scheduled routines ("weekdays at 8:30")
        if settings.get("feature_routines"):
            rs = routines.load(settings.get("routines"))
            due = routines.due(rs, now)
            if due:
                for r in due:
                    r["last_run"] = now.date().isoformat()
                settings.set("routines", rs)
                for r in due:
                    pipeline.submit_text(f"run {r['name']}")
        # Optional: weekly focus report, Monday morning
        if not dnd and pomodoro.weekly_report_due(settings.get, now):
            settings.set("focus_report_last", pomodoro.week_start(now).date().isoformat())
            notify(f"{APP_NAME} focus report", pomodoro.report_text(db, now, weeks_back=1), speak=False)
        if startup:
            db.purge_old_focus(now)

    timer = QTimer()
    timer.timeout.connect(check_due)
    timer.start(10_000)
    QTimer.singleShot(1500, lambda: check_due(startup=True))
    # A timer of a few seconds must be noticed now, not at the next check.
    pipeline.replied.connect(lambda _t: QTimer.singleShot(0, check_due))

    def shutdown():
        recorder.close()  # finishes the video first
        pill.hide()
        index_job["stop"] = True
        index_timer.stop()
        calendar_timer.stop()
        handoff.stop()
        search_index.close()
        hider._timer.stop()
        # Stop UI timers before the database closes, so nothing reads it during quit.
        window._refresh_timer.stop()
        bar._tick.stop()
        island._timer.stop()
        spotify_now.close()
        widgets.hide_all()
        island.hide()
        compose_card.hide()
        guide.stop()
        corner.hide()
        question_timer.stop()
        marks.hide()
        bar.hide()
        blocker.stop()  # always put your Windows proxy setting back
        timer.stop()
        hotkey.unregister()
        pipeline.shutdown()
        music.stop()
        db.close()

    app.aboutToQuit.connect(shutdown)

    pipeline.start()
    if not settings.get("start_hidden"):
        show_popup(focus=False)
    else:
        tray.showMessage(APP_NAME, "Emerus is running in the tray.", logo, 3000)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())

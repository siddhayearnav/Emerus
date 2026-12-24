"""What the installed app and its installer count on."""
import json
import os
import subprocess
import sys
import time

import pytest

from emerus import paths
from emerus.audio.smaller import faster_copy, small_copy
from emerus.audio.stt import SpeechToText
from emerus.storage.db import Database

def test_the_small_speech_model_is_enough(tmp_path):
    model = tmp_path / "ggml-base.en.bin"
    assert not SpeechToText(model).check()[0]
    small_copy(model).write_bytes(b"x")
    assert SpeechToText(model).check()[0]
    assert faster_copy(model) == small_copy(model)


def test_separate_data_means_a_separate_emerus(monkeypatch, tmp_path):
    monkeypatch.delenv("EMERUS_DATA_DIR", raising=False)
    usual = paths.instance_name()
    assert usual == "emerus-single-instance"
    monkeypatch.setenv("EMERUS_DATA_DIR", str(tmp_path))
    assert paths.instance_name() != usual


@pytest.mark.skipif(sys.platform != "win32" or not os.environ.get("EMERUS_TEST_REAL"), reason="shows a real tray icon; set EMERUS_TEST_REAL=1")
def test_the_installer_can_close_it(tmp_path):
    """Starts a real Emerus with its own data, without voice, and closes it with --quit."""
    env = {**os.environ, "EMERUS_DATA_DIR": str(tmp_path), "PYTHONPATH": str(paths.PROJECT_DIR)}
    env.pop("QT_QPA_PLATFORM", None)  # it needs a tray
    db = Database(tmp_path / "emerus.db")
    for key, value in {"wake_word_enabled": False, "tts_enabled": False, "llm_enabled": False, "start_hidden": True, "hotkey": "Ctrl+Alt+Shift+F11"}.items():
        db.set_setting(key, value)
    db.close()
    run = [sys.executable, "-m", "emerus"]
    app = subprocess.Popen([*run, "--text-only"], env=env)
    try:
        end = time.monotonic() + 40
        while time.monotonic() < end and app.poll() is None:
            # with nothing to close, --quit also returns 0, so go by the app itself
            subprocess.run([*run, "--quit"], env=env, timeout=40, check=False)
            time.sleep(0.5)
        assert app.poll() == 0
    finally:
        if app.poll() is None:
            app.kill()
    assert json.loads(json.dumps(Database(tmp_path / "emerus.db").all_settings()))["start_hidden"] is True

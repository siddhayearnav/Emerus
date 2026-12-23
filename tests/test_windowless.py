import sys

from emerus import app


def test_windowless_streams_are_replaced(monkeypatch):
    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)
    app._fix_windowless_streams()
    sys.stdout.write("x")
    sys.stdout.flush()
    sys.stderr.flush()

import pytest

pytest.importorskip("PySide6")

from emerus.storage.settings import DEFAULTS
from emerus.ui import theme


@pytest.fixture(autouse=True)
def default_outline():
    yield
    theme.set_outline(theme.OUTLINE_DEFAULT)


def test_default_outline_leaves_the_design_alone():
    assert DEFAULTS["outline_color"] == theme.OUTLINE_DEFAULT
    theme.set_outline(theme.OUTLINE_DEFAULT)
    css = theme.controls_css("Inter")
    assert theme.outlined(css) == css


def test_custom_outline_changes_outlines_only():
    theme.set_outline("#7a7a7a")
    out = theme.outlined("QFrame { border: 1px solid #2a2a2a; background: #2a2a2a; } QPushButton { border: 1px solid #666666; }")
    assert out == "QFrame { border: 1px solid #7a7a7a; background: #2a2a2a; } QPushButton { border: 1px solid #666666; }"


def test_bad_color_falls_back_to_the_default():
    theme.set_outline("red; background: url(x)")
    assert theme.outline() == theme.OUTLINE_DEFAULT

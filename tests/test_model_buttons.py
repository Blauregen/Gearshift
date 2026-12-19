"""Known extra buttons are listed and named before they are pressed."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import pytest

pytest.importorskip("PySide6")
from gearshift.gui.pages import button_label, button_list

# what a G502 LIGHTSPEED's input node declares: 16 buttons, whatever the mouse has
ALL16 = ["BTN_LEFT", "BTN_RIGHT", "BTN_MIDDLE", "BTN_SIDE", "BTN_EXTRA", "BTN_FORWARD", "BTN_BACK",
         "BTN_TASK"] + [f"BTN_0x{c:03x}" for c in range(0x118, 0x120)]


def test_g502_buttons_listed_without_a_press():
    dev = {"name": "G502 LIGHTSPEED Wireless Gaming Mouse", "kind": "mouse", "button_names": ALL16}
    assert button_list(dev, set()) == ["BTN_LEFT", "BTN_RIGHT", "BTN_MIDDLE", "BTN_SIDE", "BTN_EXTRA",
                                       "BTN_FORWARD", "BTN_BACK", "BTN_TASK", "BTN_0x118", "BTN_0x119",
                                       "BTN_0x11a"]
    assert [button_label(dev, n) for n in ("BTN_FORWARD", "BTN_BACK", "BTN_TASK", "BTN_0x118",
                                           "BTN_0x119", "BTN_0x11a")] == \
        ["G6 · Sniper", "G7", "G8", "G9", "G10 · Wheel left", "G11 · Wheel right"]
    # a button nobody named yet still shows up once pressed, under its number
    dev["seen_buttons"] = ["BTN_0x11b"]
    assert button_list(dev, set())[-1] == "BTN_0x11b" and button_label(dev, "BTN_0x11b") == "Button 12"


def test_other_mice_unchanged():
    dev = {"name": "PRO X SUPERLIGHT", "kind": "mouse", "button_names": ALL16}
    assert button_list(dev, set()) == ["BTN_LEFT", "BTN_RIGHT", "BTN_MIDDLE", "BTN_SIDE", "BTN_EXTRA"]
    assert button_label(dev, "BTN_BACK") == "Button 7"

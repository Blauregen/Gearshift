import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from gearshift.evdev_lite import ecodes as e

import gearshift.remap as R


class FakeOut:
    def __init__(self):
        self.log = []

    def key(self, code, value):
        self.log.append((code, value))


def make(macros=None, specials=None):
    R.Output = FakeOut
    specials = specials if specials is not None else []
    r = R.Remapper((macros or {}).get, lambda uid, t, p: specials.append((uid, t, p)))
    return r, specials


def test_key_combo_and_passthrough():
    r, _ = make()
    r.configure("m", [], {"BTN_SIDE": {"type": "key", "keys": ["KEY_LEFTCTRL", "KEY_C"]}}, {})
    assert r.dispatch("m", "BTN_SIDE", 1)
    assert r.dispatch("m", "BTN_SIDE", 0)
    assert r.out.log == [(e.KEY_LEFTCTRL, 1), (e.KEY_C, 1), (e.KEY_C, 0), (e.KEY_LEFTCTRL, 0)]
    assert not r.dispatch("m", "BTN_LEFT", 1)          # unassigned -> passthrough


def test_gshift_release_uses_press_action():
    r, _ = make()
    r.configure("m", [], {"BTN_EXTRA": {"type": "gshift"},
                          "BTN_SIDE": {"type": "key", "keys": ["KEY_A"]}},
                {"BTN_SIDE": {"type": "key", "keys": ["KEY_B"]}})
    r.dispatch("m", "BTN_EXTRA", 1)
    r.dispatch("m", "BTN_SIDE", 1)
    r.dispatch("m", "BTN_EXTRA", 0)       # let go of shift before the button
    r.dispatch("m", "BTN_SIDE", 0)
    assert r.out.log == [(e.KEY_B, 1), (e.KEY_B, 0)]


def test_dpi_actions_go_to_daemon():
    r, sp = make()
    r.configure("m", [], {"BTN_TASK": {"type": "dpi_shift"}}, {})
    r.dispatch("m", "BTN_TASK", 1); r.dispatch("m", "BTN_TASK", 0)
    assert sp == [("m", "dpi_shift", True), ("m", "dpi_shift", False)]


def test_macro_while_held_loops_and_releases():
    macros = {"spam": {"mode": "while_held", "steps": [{"down": "KEY_R"}, {"delay": 20}, {"up": "KEY_R"}]}}
    r, _ = make(macros)
    r.configure("m", [], {"G1": {"type": "macro", "macro": "spam"}}, {})
    r.dispatch("m", "G1", 1)
    time.sleep(0.15)
    r.dispatch("m", "G1", 0)
    time.sleep(0.1)
    downs = [v for c, v in r.out.log if v == 1]
    assert len(downs) >= 3
    assert r.out.log[-1] == (e.KEY_R, 0)  # nothing left pressed


def test_aliased_names_list_or_tuple(monkeypatch):
    for container in (list, tuple):
        monkeypatch.setitem(e.BTN, e.BTN_LEFT, container(["BTN_LEFT", "BTN_MOUSE"]))
        monkeypatch.setitem(e.BTN, e.BTN_TRIGGER, container(["BTN_JOYSTICK", "BTN_TRIGGER"]))
        assert R.name_of(e.BTN_LEFT) == "BTN_LEFT"
        assert R.name_of(e.BTN_TRIGGER) == "BTN_TRIGGER"
        assert R.name_of(e.BTN_SIDE) == "BTN_SIDE"

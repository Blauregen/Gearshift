"""G915 M1-M3 and MR (issue #8): with the G-keys under software control the firmware
stops switching banks, so Gearshift does it, with its own G-key set per bank."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from gearshift.evdev_lite import ecodes as e
from gearshift.config import bank_key
from tests.test_keyboard import setup

UID = "sn-1234abcd"


def event(kb, feature, mask, width=2):
    idx = kb.features.index(feature)
    return bytes([0x11, 0x01, idx, 0x00]) + mask.to_bytes(width, "little") + bytes(16 - width)


def ready(monkeypatch, assignments=None):
    dm, kb, rx = setup(monkeypatch)
    rx.awake[1] = True
    if assignments is not None:
        dm.cfg.data["profiles"]["Desktop"]["devices"][UID] = {"assignments": assignments}
    dm.rescan(force=True)
    return dm, kb


def test_probe_and_leds(monkeypatch):
    dm, kb = ready(monkeypatch)
    g = dm.mgr.devices[UID]
    assert g.mkeys == 3 and g.mr_key
    assert kb.gkey_sw == 1 and kb.mkey_leds == 0b001          # we own the G-keys: M1 lit
    assert dm.status()["devices"][0]["mbank"] == 1
    dm._on_hidpp(event(kb, 0x8020, 0b010)); dm._on_hidpp(event(kb, 0x8020, 0))   # M2
    assert dm.mbank[UID] == 2 and kb.mkey_leds == 0b010
    dm.restore_devices()
    assert kb.mkey_leds == 0b001 and kb.gkey_sw == 0


def test_banks_have_their_own_gkeys(monkeypatch):
    dm, kb = ready(monkeypatch, {"G1": {"type": "media", "key": "KEY_PLAYPAUSE"},
                                 bank_key(2, "G1"): {"type": "media", "key": "KEY_MUTE"}})
    g1_down, g1_up = event(kb, 0x8010, 1, 4), event(kb, 0x8010, 0, 4)
    out = dm.remapper.out.log
    dm._on_hidpp(g1_down); dm._on_hidpp(g1_up)
    assert out[-2:] == [(e.KEY_PLAYPAUSE, 1), (e.KEY_PLAYPAUSE, 0)]
    dm._on_hidpp(event(kb, 0x8020, 0b010)); dm._on_hidpp(event(kb, 0x8020, 0))
    dm._on_hidpp(g1_down); dm._on_hidpp(g1_up)
    assert out[-2:] == [(e.KEY_MUTE, 1), (e.KEY_MUTE, 0)]
    assert dm.last_press["name"] == "G1"                       # the GUI selects the plain key
    dm._on_hidpp(event(kb, 0x8020, 0b100)); dm._on_hidpp(event(kb, 0x8020, 0))   # M3: nothing set
    dm._on_hidpp(g1_down); dm._on_hidpp(g1_up)
    assert out[-2:] == [(e.KEY_F1, 1), (e.KEY_F1, 0)]          # unassigned G1 acts as F1


def test_bank_switch_while_holding_releases_the_right_action(monkeypatch):
    dm, kb = ready(monkeypatch, {"G2": {"type": "key", "keys": ["KEY_A"]}})
    dm._on_hidpp(event(kb, 0x8010, 0b10, 4))                    # G2 down on M1
    dm._on_hidpp(event(kb, 0x8020, 0b010))                      # M2 while held
    dm._on_hidpp(event(kb, 0x8010, 0, 4))                       # G2 up
    assert dm.remapper.out.log == [(e.KEY_A, 1), (e.KEY_A, 0)]


def test_mr_key_is_assignable(monkeypatch):
    dm, kb = ready(monkeypatch, {"MR": {"type": "media", "key": "KEY_MUTE"}})
    dm._on_hidpp(event(kb, 0x8030, 1)); dm._on_hidpp(event(kb, 0x8030, 0))
    assert dm.remapper.out.log == [(e.KEY_MUTE, 1), (e.KEY_MUTE, 0)]
    assert dm.last_press["name"] == "MR"

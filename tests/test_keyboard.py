import os, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from gearshift.evdev_lite import ecodes as e

import gearshift.remap as R
from gearshift import config as C
from gearshift.daemon import Daemon
from gearshift.hidpp import manager as M
from gearshift.hidpp.transport import HidrawInfo
from tests.fake_device import FakeKeyboard, FakeReceiver
from tests.test_remap import FakeOut

RX = HidrawInfo("/dev/hidraw8", 0x46d, 0xc541, "Logitech USB Receiver", 2, "usb", True,
                "/sys/devices/x/usb1/1-3/1-3:1.2/0003:046D:C541.0008", "")


def setup(monkeypatch):
    d = tempfile.mkdtemp()
    monkeypatch.setattr(C.Config.__init__, "__defaults__", (os.path.join(d, "c.json"),))
    kb = FakeKeyboard(index=1)
    rx = FakeReceiver({1: kb})
    monkeypatch.setattr(M, "enumerate_hidraw", lambda: [RX])
    monkeypatch.setattr(M, "HidrawTransport", lambda path: rx)
    monkeypatch.setattr(M, "evdev_nodes_for", lambda p: [])
    R.Output = FakeOut
    dm = Daemon(remap=True)
    return dm, kb, rx


def test_sleeping_keyboard_appears_on_link_notification(monkeypatch):
    dm, kb, rx = setup(monkeypatch)
    dm.rescan(force=True)
    assert dm.mgr.devices == {}                       # asleep: receiver says "unknown device"
    assert "/dev/hidraw8" in dm.mgr.receivers
    assert any(w[2:4] == bytes([0x80, 0x00]) for w in rx.writes)   # link notifications enabled
    # keyboard wakes up: receiver sends 0x41 for slot 1, link established
    rx.awake[1] = True
    rx.notify(bytes([0x10, 0x01, 0x41, 0x04, 0x01, 0x41, 0xC3]))
    dm.handle_link(*dm.link_queue.get_nowait())
    g = dm.mgr.devices["sn-1234abcd"]
    assert g.name.startswith("G915") and g.kind == "keyboard" and g.gkeys == 5
    assert kb.gkey_sw == 1                            # G-keys under software control
    # goes to sleep
    rx.awake[1] = False
    rx.notify(bytes([0x10, 0x01, 0x41, 0x04, 0x41, 0x41, 0xC3]))
    dm.handle_link(*dm.link_queue.get_nowait())
    assert dm.mgr.devices == {}


def test_gkeys_default_to_fkeys_and_select(monkeypatch):
    dm, kb, rx = setup(monkeypatch)
    rx.awake[1] = True
    dm.rescan(force=True)
    g = dm.mgr.devices["sn-1234abcd"]
    gidx = g.features[0x8010]
    press = bytes([0x11, 0x01, gidx, 0x00, 0b100, 0, 0, 0]) + bytes(12)    # G3 down
    release = bytes([0x11, 0x01, gidx, 0x00, 0, 0, 0, 0]) + bytes(12)
    dm._on_hidpp(press); dm._on_hidpp(release)
    assert dm.remapper.out.log == [(e.KEY_F3, 1), (e.KEY_F3, 0)]
    assert dm.poll_button()["name"] == "G3"
    assert dm.status()["devices"][0]["seen_buttons"] == ["G3"]
    # assigned G-key does its action instead, and the keyboard is NOT grabbed for it
    dm.cfg.data["profiles"]["Desktop"]["devices"]["sn-1234abcd"] = {
        "assignments": {"G3": {"type": "media", "key": "KEY_PLAYPAUSE"}}}
    dm.apply_profile("Desktop")
    assert "sn-1234abcd" not in dm.remapper.hooks
    dm.remapper.out.log.clear()
    dm._on_hidpp(press); dm._on_hidpp(release)
    assert dm.remapper.out.log == [(e.KEY_PLAYPAUSE, 1), (e.KEY_PLAYPAUSE, 0)]


def test_unnamed_buttons_roundtrip():
    assert R.name_of(0x118) == "BTN_0x118"
    assert R.code_of("BTN_0x118") == 0x118
    assert R.name_of(e.BTN_SIDE) == "BTN_SIDE"

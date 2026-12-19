"""G502 extra buttons (G7/G8, sniper ...) that don't reach evdev in host mode:
detected from the button spy's mapping, then read through the spy (0x8110)."""
import os, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from gearshift.evdev_lite import ecodes as e

import gearshift.remap as R
from gearshift import config as C
from gearshift.daemon import Daemon
from gearshift.hidpp import features as F
from gearshift.hidpp import manager as M
from gearshift.hidpp.transport import HidrawInfo
from tests.fake_device import FakeG502, FakeReceiver
from tests.test_remap import FakeOut

RX = HidrawInfo("/dev/hidraw4", 0x46d, 0xc539, "Logitech USB Receiver", 2, "usb", True,
                "/sys/devices/x/usb1/1-2/1-2:1.2/0003:046D:C539.0004", "")
EVDEV_FIVE = ["BTN_LEFT", "BTN_RIGHT", "BTN_MIDDLE", "BTN_SIDE", "BTN_EXTRA"]
UID = "sn-502a0001"


class FakeHook:
    def __init__(self, uid, paths, remapper):
        self.uid = uid

    def close(self):
        pass


def setup(monkeypatch, host_map=None, evdev_names=EVDEV_FIVE):
    d = tempfile.mkdtemp()
    monkeypatch.setattr(C.Config.__init__, "__defaults__", (os.path.join(d, "c.json"),))
    mouse = FakeG502(index=1, host_map=host_map)
    rx = FakeReceiver({1: mouse}); rx.awake[1] = True
    monkeypatch.setattr(M, "enumerate_hidraw", lambda: [RX])
    monkeypatch.setattr(M, "HidrawTransport", lambda path: rx)
    monkeypatch.setattr(M, "evdev_nodes_for", lambda p: ["/dev/input/event99"])
    monkeypatch.setattr(R, "button_names_for", lambda paths: list(evdev_names))
    R.Output = FakeOut
    dm = Daemon(remap=True)
    monkeypatch.setattr(R, "DeviceHook", FakeHook)   # no real evdev grab
    return dm, mouse


def assign(dm, table, shifted=None):
    dm.cfg.data["profiles"]["Desktop"]["devices"][UID] = {
        "dpi_levels": [800, 1600], "assignments": table, "assignments_shift": shifted or {}}
    dm.apply_profile("Desktop")


def test_spy_only_buttons_from_mapping():
    five = EVDEV_FIVE
    # 0 = firmware default: button n sends HID button n
    assert F.spy_only_buttons([1, 2, 3, 4, 5, 0, 0], five) == ["SPY_6", "SPY_7"]
    assert F.spy_only_buttons([1, 2, 3, 4, 5, 0, 0], five + ["BTN_FORWARD", "BTN_BACK"]) == []
    # mapped to HID button 6 (BTN_FORWARD) but the input node has no such button
    assert F.spy_only_buttons([1, 2, 3, 4, 5, 6], five) == ["SPY_6"]
    assert F.spy_only_buttons([1, 2, 3, 4, 5, 6], five + ["BTN_FORWARD"]) == []
    assert F.spy_only_buttons([1, 2, 3, 4, 5, 9], five + ["BTN_0x118"]) == []
    assert F.spy_only_buttons([1, 2, 0], []) == []                # no input node to compare


def test_probe_is_read_only_and_host_mode_recheck(monkeypatch):
    dm, mouse = setup(monkeypatch)
    g = dm.mgr.scan()[0]
    assert g.uid == UID
    # probing reads the mapping but changes nothing: still onboard mode, spy off
    assert mouse.mode == 1 and not mouse.spy_on
    assert g.spy_only == ["SPY_6", "SPY_7", "SPY_8", "SPY_9", "SPY_10", "SPY_11"]
    mouse.host_map = [1, 2, 3, 4, 5, 6, 0, 0, 0, 0, 0]   # host mode: button 6 now sent as HID 6
    dm.apply_profile(only=g)                   # DPI -> host mode, then the buttons are checked again
    assert mouse.mode == 2
    assert g.spy_only == ["SPY_6", "SPY_7", "SPY_8", "SPY_9", "SPY_10", "SPY_11"]  # 6 still not in evdev
    assert dm.status()["devices"][0]["spy_buttons"] == g.spy_only
    assert not mouse.spy_on                    # nothing assigned: the spy stays off


def test_assigned_spy_button_runs_action_and_restores(monkeypatch):
    dm, mouse = setup(monkeypatch)
    dm.rescan(force=True)
    g = dm.mgr.devices[UID]
    assign(dm, {"SPY_7": {"type": "key", "keys": ["KEY_LEFTCTRL", "KEY_C"]},
                "SPY_6": {"type": "dpi_shift"}})
    assert mouse.spy_on and UID in dm.hw_spy
    dm._on_hidpp(mouse.spy_event(1 << 6))      # button 7 down
    dm._on_hidpp(mouse.spy_event(0))           # up
    assert dm.remapper.out.log == [(e.KEY_LEFTCTRL, 1), (e.KEY_C, 1), (e.KEY_C, 0), (e.KEY_LEFTCTRL, 0)]
    assert dm.last_press["name"] == "SPY_7" and "SPY_7" in dm.seen_buttons[UID]
    # sniper-style DPI shift while held
    before = mouse.dpi
    dm._on_hidpp(mouse.spy_event(1 << 5)); assert mouse.dpi == 400
    dm._on_hidpp(mouse.spy_event(0));      assert mouse.dpi == before
    # buttons evdev already delivers are ignored here, so they never fire twice
    dm.remapper.out.log.clear()
    assign(dm, {"BTN_SIDE": {"type": "key", "keys": ["KEY_A"]}, "SPY_7": {"type": "key", "keys": ["KEY_B"]}})
    dm._on_hidpp(mouse.spy_event(1 << 3)); dm._on_hidpp(mouse.spy_event(0))
    assert dm.remapper.out.log == []
    dm.restore_devices()
    assert not mouse.spy_on and mouse.mode == 1 and not dm.hw_spy


def test_spy_stops_when_unassigned_and_releases_held(monkeypatch):
    dm, mouse = setup(monkeypatch)
    dm.rescan(force=True)
    assign(dm, {"SPY_8": {"type": "key", "keys": ["KEY_F13"]}})
    dm._on_hidpp(mouse.spy_event(1 << 7))      # held down when the profile changes
    assign(dm, {})
    assert not mouse.spy_on and UID not in dm.hw_spy
    assert dm.remapper.out.log == [(e.KEY_F13, 1), (e.KEY_F13, 0)]   # never left stuck


def test_shifted_assignment_also_starts_spy(monkeypatch):
    dm, mouse = setup(monkeypatch)
    dm.rescan(force=True)
    assign(dm, {}, shifted={"SPY_9": {"type": "media", "key": "KEY_MUTE"}})
    assert mouse.spy_on


def test_press_to_select_uses_spy_while_page_open(monkeypatch):
    dm, mouse = setup(monkeypatch)
    dm.rescan(force=True)
    assert not mouse.spy_on
    dm.poll_button()                           # Assignments page open
    assert mouse.spy_on
    dm._on_hidpp(mouse.spy_event(1 << 8)); dm._on_hidpp(mouse.spy_event(0))
    assert dm.poll_button()["name"] == "SPY_9"
    assert dm.remapper.out.log == []           # unassigned: selecting does nothing else
    dm.spy_until = 0
    dm._expire_spy()
    assert not mouse.spy_on


def test_buttons_in_evdev_need_no_spy(monkeypatch):
    # firmware that maps the extra buttons to HID buttons 6-11 in host mode: evdev has them
    names = EVDEV_FIVE + ["BTN_FORWARD", "BTN_BACK", "BTN_TASK", "BTN_0x118", "BTN_0x119", "BTN_0x11a"]
    dm, mouse = setup(monkeypatch, host_map=list(range(1, 12)), evdev_names=names)
    dm.rescan(force=True)
    g = dm.mgr.devices[UID]
    assert g.spy_only == []
    dm.poll_button()
    assign(dm, {"BTN_FORWARD": {"type": "key", "keys": ["KEY_A"]}})
    assert not mouse.spy_on


def test_device_leaving_releases_spy_buttons(monkeypatch):
    dm, mouse = setup(monkeypatch)
    dm.rescan(force=True)
    assign(dm, {"SPY_7": {"type": "key", "keys": ["KEY_B"]}})
    dm._on_hidpp(mouse.spy_event(1 << 6))
    dm._forget_spy(UID)
    assert dm.remapper.out.log == [(e.KEY_B, 1), (e.KEY_B, 0)] and UID not in dm.hw_spy


def test_assignments_list_shows_spy_buttons():
    import pytest
    pytest.importorskip("PySide6")
    from gearshift.gui.pages import button_list
    dev = {"kind": "mouse", "button_names": EVDEV_FIVE, "spy_buttons": ["SPY_6", "SPY_7"],
           "seen_buttons": ["SPY_9"]}
    assert button_list(dev, set()) == EVDEV_FIVE + ["SPY_6", "SPY_7", "SPY_9"]
    from gearshift.gui.widgets import pretty_key
    assert pretty_key("SPY_7") == "Button 7"


def test_real_g502_needs_no_spy(monkeypatch):
    """Regression: a G502 LIGHTSPEED reads 0 (default) for buttons 6-11 yet sends them as
    HID buttons 6-11. Starting the spy for press-to-select silenced them in evdev."""
    all16 = EVDEV_FIVE + ["BTN_FORWARD", "BTN_BACK", "BTN_TASK"] + [f"BTN_0x{c:03x}" for c in range(0x118, 0x120)]
    dm, mouse = setup(monkeypatch, evdev_names=all16)
    dm.rescan(force=True)
    g = dm.mgr.devices[UID]
    assert mouse.mode == 2 and g.spy_only == []
    dm.poll_button()
    assert not mouse.spy_on


def test_assignments_from_spy_names_move_to_evdev_names(monkeypatch):
    """Settings made while 0.6.0-dev ran the spy on a G502 (Button 7 = SPY_7) move to G7
    (BTN_BACK) once evdev delivers the button, instead of showing as a second row."""
    all16 = EVDEV_FIVE + ["BTN_FORWARD", "BTN_BACK", "BTN_TASK"] + [f"BTN_0x{c:03x}" for c in range(0x118, 0x120)]
    dm, mouse = setup(monkeypatch, evdev_names=all16)
    dm.cfg.data["profiles"]["Desktop"]["devices"][UID] = {
        "assignments": {"SPY_7": {"type": "mouse", "button": "BTN_LEFT"},
                        "SPY_6": {"type": "key", "keys": ["KEY_SPACE"]},
                        "BTN_FORWARD": {"type": "key", "keys": ["KEY_E"]}},     # already set: wins
        "assignments_shift": {"SPY_8": {"type": "media", "key": "KEY_MUTE"}}}
    dm.seen_buttons[UID] = ["SPY_7", "BTN_SIDE"]
    dm.rescan(force=True)
    s = dm.cfg.data["profiles"]["Desktop"]["devices"][UID]
    assert s["assignments"] == {"BTN_BACK": {"type": "mouse", "button": "BTN_LEFT"},
                                "BTN_FORWARD": {"type": "key", "keys": ["KEY_E"]}}
    assert s["assignments_shift"] == {"BTN_TASK": {"type": "media", "key": "KEY_MUTE"}}
    assert dm.seen_buttons[UID] == ["BTN_SIDE"]
    assert not mouse.spy_on


def test_reset_device(monkeypatch):
    dm, mouse = setup(monkeypatch)
    dm.rescan(force=True)
    assign(dm, {"SPY_7": {"type": "key", "keys": ["KEY_B"]}})
    dm._on_press(UID, "SPY_7")
    assert mouse.spy_on
    dm.handle({"cmd": "reset_device", "args": {"uid": UID, "profile": "Desktop"}})
    assert UID not in dm.cfg.data["profiles"]["Desktop"]["devices"]
    assert UID not in dm.seen_buttons and not mouse.spy_on

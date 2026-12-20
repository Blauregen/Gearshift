"""Mice with the extended DPI feature (0x2202), such as the PRO X 2."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from gearshift.hidpp import features as F
from gearshift.hidpp.device import HidppDevice
from gearshift.hidpp.transport import HidrawInfo
from tests.fake_device import FakeKeyboard, FakeProX2, FakeReceiver
from tests.test_lighting import RX, daemon

NODE = HidrawInfo("/dev/hidraw12", 0x46d, 0xc09b, "Logitech PRO X 2", 2, "usb", True,
                  "/sys/y/0003:046D:C09B.0001", "")
UID, KB = "sn-0a1b2c3d", "sn-1234abcd"


def setup(monkeypatch):
    mouse, kb = FakeProX2(), FakeKeyboard(index=1)
    rx = FakeReceiver({1: kb}); rx.awake[1] = True
    dm = daemon(monkeypatch, [NODE, RX], {"/dev/hidraw12": mouse, "/dev/hidraw8": rx})
    dm.cfg.data["profiles"]["Desktop"]["devices"][UID] = {
        "dpi_levels": [400, 800, 1600], "dpi_index": 1, "dpi_shift": 200, "report_rate": 500}
    dm.rescan(force=True)
    return dm, mouse


def test_dpi_list_with_several_steps():
    caps = F.dpi_caps(HidppDevice(FakeProX2(), 0xFF))
    assert (caps.min, caps.max) == (100, 44000)
    assert caps.ranges[0] == [100, 200, 1] and caps.ranges[-1] == [32000, 44000, 200]
    assert [caps.clamp(d) for d in (50, 801, 1600, 10049, 20100, 99999)] == [100, 800, 1600, 10000, 20125, 44000]


def test_profile_and_buttons_switch_the_dpi(monkeypatch):
    dm, mouse = setup(monkeypatch)
    assert mouse.mode == 2 and mouse.rate == 2                     # host mode, 500 Hz
    assert (mouse.dpi, mouse.dpi_y, mouse.lod) == (800, 800, 2)    # lift-off distance untouched
    dm._special(UID, "dpi_cycle", True); assert mouse.dpi == 1600
    dm._special(UID, "dpi_cycle", True); assert mouse.dpi == 400
    dm._special(UID, "dpi_shift", True); assert mouse.dpi == 200
    dm._special(UID, "dpi_shift", False); assert mouse.dpi == 400
    assert F.get_dpi(dm.mgr.devices[UID].hid) == 400


def test_dpi_action_on_a_keyboard_key_switches_the_mouse(monkeypatch):
    dm, mouse = setup(monkeypatch)
    dm._special(KB, "dpi_up", True)
    assert mouse.dpi == 1600

"""Battery level: 1 % steps from the voltage, charging seen at once, a real level while charging."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from gearshift import config as C
from gearshift.daemon import Daemon
from gearshift.hidpp import features as F
from gearshift.hidpp.device import HidppDevice
from gearshift.hidpp.manager import GDevice
from gearshift.hidpp.transport import HidrawInfo
from tests.fake_device import FakeVoltageMouse


def test_voltage_gives_single_percent_steps():
    assert F._voltage_to_percent(4300) == 100 and F._voltage_to_percent(3400) == 0
    assert F._voltage_to_percent(3751) == 30 and F._voltage_to_percent(3778) == 40
    levels = {F._voltage_to_percent(mv) for mv in range(3751, 3779)}
    assert levels == set(range(30, 41))                       # 31, 34 ... not only 30 and 40
    assert all(F._voltage_to_percent(mv) <= F._voltage_to_percent(mv + 1) for mv in range(3400, 4300))


def test_voltage_flags():
    b = F.battery_voltage(bytes([0x0E, 0xA6, 0x00]))           # 3750 mV, on battery
    assert (b.charging, b.full, b.from_voltage) == (False, False, True) and b.percent == 30
    b = F.battery_voltage(bytes([0x10, 0x04, 0x80]))           # on the cable, charging
    assert b.charging and not b.full
    b = F.battery_voltage(bytes([0x10, 0x5A, 0x81]))           # on the cable, done
    assert b.full and not b.charging and b.percent == 100


def mouse_daemon(monkeypatch, tmp_path):
    monkeypatch.setattr(C.Config.__init__, "__defaults__", (str(tmp_path / "c.json"),))
    dm = Daemon(remap=False)
    fake = FakeVoltageMouse(index=1)
    hid = HidppDevice(fake, 1)
    g = GDevice("c539:01", "G502 LIGHTSPEED", "mouse", hid,
                HidrawInfo("/dev/null", 0x46d, 0xc539, "rx", 2, "usb", True), True)
    g.features = hid.list_features()
    dm.mgr.devices[g.uid] = g
    return dm, fake, g


def test_plugging_in_is_seen_at_once_and_keeps_the_real_level(monkeypatch, tmp_path):
    dm, fake, g = mouse_daemon(monkeypatch, tmp_path)
    fake.mv = 3717                                              # 20 %
    dm._poll_battery()
    assert dm.battery[g.uid] == {"percent": 20, "charging": False, "full": False}

    fake.mv, fake.flags = 4067, 0x80                            # cable in: voltage jumps to "90 %"
    dm._on_hidpp(fake.voltage_event(), fake)                    # the mouse's own event, no poll
    assert dm.battery[g.uid] == {"percent": 20, "charging": True, "full": False}
    assert dm.status()["devices"][0]["battery"]["charging"]

    seen = []
    for mv in (4080, 4075, 4130, 4199, 4205):                   # rises while charging, never drops
        fake.mv = mv
        dm._poll_battery()
        seen.append(dm.battery[g.uid]["percent"])
    assert seen == sorted(seen) and 20 < seen[0] < seen[2] < 99 and seen[-1] == 99

    fake.mv, fake.flags = 4190, 0x81
    dm._on_hidpp(fake.voltage_event(), fake)
    assert dm.battery[g.uid] == {"percent": 100, "charging": False, "full": True}

    fake.mv, fake.flags = 4150, 0x00                            # cable out
    dm._on_hidpp(fake.voltage_event(), fake)
    assert dm.battery[g.uid]["percent"] == 97 and not dm.battery[g.uid]["charging"]


def test_already_charging_at_start(monkeypatch, tmp_path):
    dm, fake, g = mouse_daemon(monkeypatch, tmp_path)
    fake.mv, fake.flags = 3900, 0x80                            # no level from before: a guess
    dm._poll_battery()
    assert 40 <= dm.battery[g.uid]["percent"] < F._voltage_to_percent(3900)


def test_voltage_noise_never_makes_the_level_climb(monkeypatch, tmp_path):
    dm, fake, g = mouse_daemon(monkeypatch, tmp_path)
    for mv, want in ((3770, 37), (3775, 37), (3760, 33), (3764, 33)):
        fake.mv = mv
        dm._poll_battery()
        assert dm.battery[g.uid]["percent"] == want

"""Battery level: 1 % steps from the voltage, charging seen at once, an estimate while charging."""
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


class Clock:
    def __init__(self, monkeypatch):
        self.t = 1000.0
        monkeypatch.setattr("gearshift.daemon.time.monotonic", lambda: self.t)


def test_plugging_in_is_seen_and_the_level_climbs_with_time(monkeypatch, tmp_path):
    """Numbers from a real G502 LIGHTSPEED: 56 % at 3841 mV, then on the cable the
    voltage sits at ~4.2 V within a minute, and reads ~3.9 V for minutes after unplugging."""
    dm, fake, g = mouse_daemon(monkeypatch, tmp_path)
    clock = Clock(monkeypatch)
    fake.mv = 3841
    dm._poll_battery()
    assert dm.battery[g.uid] == {"percent": 56, "charging": False, "full": False}

    fake.mv, fake.flags = 4163, 0x80                            # cable in
    dm._on_hidpp(fake.voltage_event(), fake)                    # the mouse's own event
    assert dm.battery[g.uid] == {"percent": 56, "charging": True, "full": False}
    fake.mv = 4218
    clock.t += 36
    dm._poll_battery(only_voltage=True)
    assert dm.battery[g.uid]["percent"] == 56                   # not 99
    clock.t += 10 * 60
    dm._poll_battery()
    assert dm.battery[g.uid]["percent"] == 64                   # 0.8 % a minute
    clock.t += 3 * 3600
    dm._poll_battery()
    assert dm.battery[g.uid]["percent"] == 99                   # 100 only once it says full

    fake.flags = 0x81
    dm._poll_battery()
    assert dm.battery[g.uid] == {"percent": 100, "charging": False, "full": True}


def unplugged_at_57(monkeypatch, tmp_path):
    dm, fake, g = mouse_daemon(monkeypatch, tmp_path)
    clock = Clock(monkeypatch)
    fake.mv = 3841
    dm._poll_battery()                                          # 56 %
    fake.mv, fake.flags = 4218, 0x80
    dm._poll_battery()
    clock.t += 120
    dm._poll_battery()
    assert dm.battery[g.uid]["percent"] == 57
    fake.flags = 0x00
    return dm, fake, g, clock


def test_after_unplugging_the_estimate_holds_until_the_voltage_stops_sinking(monkeypatch, tmp_path):
    dm, fake, g, clock = unplugged_at_57(monkeypatch, tmp_path)
    # sinks fast, then slower and slower (shaped like the real log: 3921, 3902, 3899 ...)
    for mv in (3921, 3910, 3902, 3899, 3896, 3893, 3891, 3889, 3887, 3886, 3885, 3884,
               3884, 3883, 3883, 3882, 3882, 3882, 3881, 3881, 3881, 3881, 3881):
        fake.mv = mv
        dm._poll_battery(only_voltage=True)
        if mv > 3884:
            assert dm.battery[g.uid] == {"percent": 57, "charging": False, "full": False}, mv
        clock.t += 30
    assert g.uid not in dm.unplugged                            # settled: the voltage again
    assert dm.battery[g.uid]["percent"] == F._voltage_to_percent(3881)


def test_a_voltage_that_never_settles_is_trusted_after_half_an_hour(monkeypatch, tmp_path):
    dm, fake, g, clock = unplugged_at_57(monkeypatch, tmp_path)
    fake.mv = 4000
    for _ in range(40):
        dm._poll_battery(only_voltage=True)
        assert dm.battery[g.uid]["percent"] == 57
        fake.mv -= 2
        clock.t += 30
    clock.t += 1800
    dm._poll_battery(only_voltage=True)
    assert dm.battery[g.uid]["percent"] == F._voltage_to_percent(fake.mv)


def test_already_charging_at_start(monkeypatch, tmp_path):
    dm, fake, g = mouse_daemon(monkeypatch, tmp_path)
    fake.mv, fake.flags = 4210, 0x80                            # no level from before
    dm._poll_battery()
    assert dm.battery[g.uid] == {"percent": None, "charging": True, "full": False}


def test_voltage_noise_never_makes_the_level_climb(monkeypatch, tmp_path):
    dm, fake, g = mouse_daemon(monkeypatch, tmp_path)
    for mv, want in ((3770, 37), (3775, 37), (3760, 33), (3764, 33)):
        fake.mv = mv
        dm._poll_battery()
        assert dm.battery[g.uid]["percent"] == want

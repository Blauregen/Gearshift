"""Headsets: battery (0x1F20), sidetone (0x8300), equalizer (0x8310), power-off timer."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from gearshift import config as C
from gearshift.daemon import Daemon
from gearshift.hidpp import features as F
from gearshift.hidpp import manager as M
from gearshift.hidpp.device import HidppDevice
from gearshift.hidpp.transport import HidrawInfo
from tests.fake_device import FakeHeadset

DONGLE = "/sys/devices/pci0000:00/usb1/1-3/1-3:1.3/0003:046D:0AB5.0007"


def scan(monkeypatch, fake):
    info = HidrawInfo("/dev/hidraw7", 0x46d, 0x0ab5, "G733 Gaming Headset", 3, "usb", True,
                      DONGLE, "", long_only=True)
    monkeypatch.setattr(M, "enumerate_hidraw", lambda: [info])
    monkeypatch.setattr(M, "HidrawTransport", lambda path: fake)
    monkeypatch.setattr(M, "evdev_nodes_for", lambda p: [])
    mgr = M.DeviceManager()
    mgr.scan()
    return mgr


def daemon(monkeypatch, tmp_path, mgr):
    monkeypatch.setattr(C.Config.__init__, "__defaults__", (str(tmp_path / "c.json"),))
    dm = Daemon(remap=False)
    dm.mgr = mgr
    return dm


def test_long_only_node_never_gets_short_reports():
    fake = FakeHeadset(); fake.long_only = True
    dev = HidppDevice(fake)
    assert dev.ping() == (4, 2)
    assert fake.short_writes == 0 and all(p[0] == 0x11 for p in fake.sent)


def test_probe_finds_headset_features(monkeypatch):
    fake = FakeHeadset()
    mgr = scan(monkeypatch, fake)
    [g] = mgr.devices.values()
    assert g.kind == "headset" and g.uid == "sn-0ab57330" and fake.short_writes == 0
    assert g.sidetone and g.auto_off and len(g.zones) == 2
    assert g.eq.bands == FakeHeadset.BANDS and (g.eq.db_min, g.eq.db_max) == (-12, 12)
    caps = g.caps_dict()["audio"]
    assert caps == {"sidetone": True, "auto_off": True,
                    "eq": {"bands": FakeHeadset.BANDS, "min": -12, "max": 12}}
    # probing only reads
    assert (fake.sidetone, fake.eq, fake.auto_off) == (40, [0] * 5, 10)


def test_battery_and_switched_off():
    fake = FakeHeadset(); fake.long_only = True
    dev = HidppDevice(fake)
    b = F.battery(dev)
    assert b.percent == 80 and not b.charging
    fake.charging = True
    assert F.battery(dev).charging
    assert F.adc_battery(bytes([0x0F, 0x00, 0x00])) is None     # off: no flags


def test_profile_sets_and_restores_audio(monkeypatch, tmp_path):
    fake = FakeHeadset()
    mgr = scan(monkeypatch, fake)
    [g] = mgr.devices.values()
    dm = daemon(monkeypatch, tmp_path, mgr)
    dm.apply_profile("Desktop")                       # nothing set: headset untouched
    assert (fake.sidetone, fake.eq, fake.auto_off) == (40, [0] * 5, 10)
    assert not any(p[2] == fake.features.index(0x8300) and p[3] >> 4 == 1 for p in fake.sent)

    dm.cfg.data["profiles"]["CS2"] = {"apps": ["steam_app_730"], "devices": {g.uid: {
        "sidetone": 75, "eq": [-3, 0, 2, 6, 99], "auto_off": 0}}}
    dm.on_window("steam_app_730", "Counter-Strike 2")
    assert fake.sidetone == 75 and fake.eq == [-3, 0, 2, 6, 12] and fake.auto_off == 0

    dm.on_window("firefox", "x")                      # back to a profile that sets nothing
    assert (fake.sidetone, fake.eq, fake.auto_off) == (40, [0] * 5, 10)

    dm.on_window("steam_app_730", "Counter-Strike 2")
    dm.restore_devices()                              # service stops: headset as we found it
    assert (fake.sidetone, fake.eq, fake.auto_off) == (40, [0] * 5, 10)


def test_headset_switched_off_and_on_again(monkeypatch, tmp_path):
    fake = FakeHeadset()
    mgr = scan(monkeypatch, fake)
    [g] = mgr.devices.values()
    dm = daemon(monkeypatch, tmp_path, mgr)
    dm.cfg.data["profiles"]["Desktop"]["devices"][g.uid] = {"sidetone": 60}
    dm.apply_profile("Desktop")
    assert fake.sidetone == 60

    fake.on = False
    dm._on_hidpp(fake.adc_event(), fake)
    assert g.uid in dm.asleep and g.uid not in dm.battery
    assert dm.status()["devices"][0]["asleep"]
    fake.sidetone = 0                                 # the headset forgot it while off

    fake.on = True
    started = []
    monkeypatch.setattr("threading.Thread.start", lambda self: started.append(self) or self.run())
    dm._on_hidpp(fake.adc_event(), fake)
    assert g.uid not in dm.asleep and dm.battery[g.uid]["percent"] == 80
    assert started and fake.sidetone == 60


def test_battery_poll_notices_headset_off(monkeypatch, tmp_path):
    fake = FakeHeadset()
    mgr = scan(monkeypatch, fake)
    [g] = mgr.devices.values()
    dm = daemon(monkeypatch, tmp_path, mgr)
    dm._poll_battery()
    assert dm.battery[g.uid]["percent"] == 80
    fake.on = False
    dm._poll_battery()
    assert g.uid in dm.asleep and g.uid not in dm.battery


def test_headset_off_at_startup_is_found_later(monkeypatch):
    fake = FakeHeadset()
    real = fake.handle
    fake.handle = lambda pkt: bytes([0x11, 0xFF, 0xFF, pkt[2], pkt[3], 0x05]) + bytes(14)
    mgr = scan(monkeypatch, fake)
    assert not mgr.devices
    fake.handle = real                                # switched on
    mgr.scan(probe_slots=False)
    assert not mgr.devices                            # only the periodic full scan asks again
    mgr.scan(probe_slots=True)
    assert [g.kind for g in mgr.devices.values()] == ["headset"]


def test_events_from_another_node_with_the_same_index_are_ignored(monkeypatch, tmp_path):
    fake = FakeHeadset()
    mgr = scan(monkeypatch, fake)
    [g] = mgr.devices.values()
    dm = daemon(monkeypatch, tmp_path, mgr)
    fake.on = False
    dm._on_hidpp(fake.adc_event(), object())          # e.g. a wired mouse, also 0xFF
    assert g.uid not in dm.asleep

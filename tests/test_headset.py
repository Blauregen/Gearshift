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
    info = HidrawInfo("/dev/hidraw7", 0x46d, 0x0a87, "G935 Gaming Headset", 3, "usb", True,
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
    from gearshift.softeq import SoftEq
    dm.softeq = SoftEq(which=lambda t: None)      # never the machine's real PipeWire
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


# ---------------------------------------------------------------- a real G733 (Daniel's trace)
from tests.fake_device import Replay

G733_TRACE = os.path.join(os.path.dirname(__file__), "data", "g733_probe.trace")
G733_BANDS = [32, 64, 125, 250, 500, 1000, 2000, 4000, 8000, 16000]


def scan_replay(monkeypatch, fake):
    info = HidrawInfo("/dev/hidraw0", 0x46d, 0x0ab5, "G733", 3, "usb", True, DONGLE, "", long_only=True)
    monkeypatch.setattr(M, "enumerate_hidraw", lambda: [info])
    monkeypatch.setattr(M, "HidrawTransport", lambda path: fake)
    monkeypatch.setattr(M, "evdev_nodes_for", lambda p: [])
    mgr = M.DeviceManager()
    mgr.scan()
    return mgr


def test_g733_trace(monkeypatch):
    mgr = scan_replay(monkeypatch, Replay(G733_TRACE))
    [g] = mgr.devices.values()
    assert (g.name, g.kind, g.incomplete) == ("G733 Gaming Headset", "headset", False)
    assert [(z.location, sorted(F.EFFECT_NAMES[e] for e in z.effects)) for z in g.zones] == [
        ("logo", ["breathing", "cycle", "fixed", "off"]), ("primary", ["breathing", "cycle", "fixed", "off"])]
    assert g.gkeys == 2 and g.sidetone and g.auto_off
    # it lists a 10-band equalizer, but the sound never changes: not offered
    assert g.eq is None and g.caps_dict()["audio"]["eq"] is None
    assert not any(p[2] == 6 for p in mgr.transports["/dev/hidraw0"].sent)


def test_g733_equalizer_reads_as_recorded():
    """The trace's equalizer answers still parse (32 Hz..16 kHz, +-12 dB)."""
    dev = HidppDevice(Replay(G733_TRACE))
    dev.list_features()
    eq = F.eq_info(dev)
    assert eq.bands == G733_BANDS and (eq.db_min, eq.db_max) == (-12, 12)


def test_half_answered_probe_is_finished_later(monkeypatch, tmp_path):
    """The service probed the G733 while it was switching on: name and feature list came
    back, the rest didn't, so only sidetone (known from the feature list) showed up."""
    fake = Replay(G733_TRACE)
    fake.mute = lambda pkt: pkt[2] in (4, 5, 6) or pkt[4:6] == b"\x1f\x20"
    mgr = scan_replay(monkeypatch, fake)
    [g] = mgr.devices.values()
    assert g.incomplete and g.sidetone and not g.zones and not g.auto_off
    dm = daemon(monkeypatch, tmp_path, mgr)
    dm._hidraw_snapshot = ("x",)
    monkeypatch.setattr("os.listdir", lambda p: ["x"])
    dm.rescan(force=False)                     # the quick 3 s scan doesn't ask again
    assert not g.zones
    fake.mute = lambda pkt: False              # the headset is up now
    dm.rescan(force=True)                      # the 30 s scan finishes the probe
    assert not g.incomplete and len(g.zones) == 2 and g.auto_off and g.gkeys == 2
    assert dm.status()["devices"][0]["audio"]["auto_off"]


def test_headset_gkeys_are_only_taken_while_assigned(monkeypatch, tmp_path):
    fake = Replay(G733_TRACE)
    mgr = scan_replay(monkeypatch, fake)
    [g] = mgr.devices.values()
    dm = daemon(monkeypatch, tmp_path, mgr)
    class Remap:                               # remapping available
        hooks = {}
        def configure(self, *a): pass
    dm.remapper = Remap()
    calls = []
    monkeypatch.setattr(F, "gkeys_software_control", lambda dev, on: calls.append(on))
    monkeypatch.setattr(F, "set_zone_effect", lambda *a, **k: None)
    dm._apply_device(g, {"assignments": {}, "assignments_shift": {}})
    assert calls == [False]                    # the headset's own G-key functions stay
    dm._apply_device(g, {"assignments": {"G1": {"type": "media", "key": "KEY_MUTE"}}})
    assert calls[-1] is True
    kb = M.GDevice("kb", "G915", "keyboard", None, None, True, gkeys=5)
    assert dm._own_gkeys(kb, {}, {})            # keyboards: always, unassigned send F1..F5


def test_g733_gets_the_software_equalizer(monkeypatch, tmp_path):
    from tests.test_softeq import softeq, HEADSET
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    mgr = scan_replay(monkeypatch, Replay(G733_TRACE))
    [g] = mgr.devices.values()
    dm = daemon(monkeypatch, tmp_path, mgr)
    pw, dm.softeq = softeq()
    eq = dm.status()["devices"][0]["audio"]["eq"]
    assert eq["software"] and eq["bands"] == G733_BANDS and (eq["min"], eq["max"]) == (-12, 12)
    dm.cfg.data["profiles"]["Desktop"]["devices"][g.uid] = {"eq": [6, 6, 6, 4, 1, 0, 0, 0, 0, 0]}
    dm.apply_profile("Desktop")
    assert len(pw.procs) == 1 and pw.default.startswith("gearshift_eq_")
    assert '"Gain" = 6.0' in pw.configs[0] and HEADSET in pw.configs[0]
    dm.restore_devices()                                    # service stops
    assert pw.procs[0].terminated and pw.default == HEADSET

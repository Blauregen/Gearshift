import os, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from gearshift import config as C
from gearshift.daemon import Daemon
from gearshift.hidpp import features as F
from gearshift.hidpp.device import HidppDevice
from gearshift.hidpp.manager import GDevice
from gearshift.hidpp.transport import HidrawInfo
from tests.fake_device import FakeMouse


def test_app_switch_applies_profile(monkeypatch):
    d = tempfile.mkdtemp()
    monkeypatch.setattr(C, "CONFIG_PATH", os.path.join(d, "c.json"))
    monkeypatch.setattr(C.Config.__init__, "__defaults__", (os.path.join(d, "c.json"),))
    dm = Daemon(remap=False)
    fake = FakeMouse(index=1)
    hid = HidppDevice(fake, 1)
    g = GDevice("c547:01", "G502 X PLUS", "mouse", hid,
                HidrawInfo("/dev/null", 0x46d, 0xc547, "rx", 2, "usb", True), True)
    g.features = hid.list_features(); g.dpi_caps = F.dpi_caps(hid)
    g.report_rates = F.report_rates(hid); g.zones = F.light_zones(hid)
    dm.mgr.devices[g.uid] = g
    dm.cfg.data["profiles"]["Desktop"]["devices"][g.uid] = {"dpi_levels": [1600, 3200], "dpi_index": 0}
    dm.cfg.data["profiles"]["Apex"] = {"apps": ["steam_app_1172470"], "devices": {g.uid: {
        "dpi_levels": [400, 800], "dpi_index": 1, "report_rate": 500, "dpi_shift": 200,
        "lighting": {"all": {"effect": "fixed", "color": "#FF0000"}}}}}
    dm.on_window("kitty", "zsh")
    dm.apply_profile("Desktop")
    assert fake.dpi == 1600 and fake.mode == 2
    dm.on_window("steam_app_1172470", "Apex Legends")
    assert dm.profile == "Apex"
    assert fake.dpi == 800 and fake.rate_ms == 2
    assert fake.effects_set[-1][2:5] == bytes([255, 0, 0])
    dm._special(g.uid, "dpi_shift", True);  assert fake.dpi == 200
    dm._special(g.uid, "dpi_shift", False); assert fake.dpi == 800
    dm._special(g.uid, "dpi_down", True);   assert fake.dpi == 400
    dm.on_window("firefox", "x")
    assert dm.profile == "Desktop" and fake.dpi == 1600

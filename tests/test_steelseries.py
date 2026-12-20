"""SteelSeries Arctis Nova Pro Wireless: the base station's own protocol, and ChatMix."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from gearshift import config as C
from gearshift import chatmix as CM
from gearshift import steelseries as SS
from gearshift.daemon import Daemon
from gearshift.hidpp.transport import HidrawInfo

INFO = HidrawInfo("/dev/hidraw9", 0x1038, 0x12E0, "SteelSeries Arctis Nova Pro Wireless", 4, "usb", False)


class FakeBase:
    """A base station: answers queries 0x20 / 0xB0 like the real one, keeps what is set."""

    def __init__(self):
        self.sent = []                      # every packet written
        self.closed = False
        self._listeners = []
        self.power = SS.POWER_ON
        self.level, self.spare = 6, 8
        self.anc, self.transparency, self.auto_off_i = 2, 5, 5
        self.sidetone, self.preset = 1, 0
        self.bands = [20] * 10              # 0 dB
        self.mix = (100, 70)
        self.chatmix = 0

    def add_listener(self, fn):
        self._listeners.append(fn)

    def push(self, *payload):
        pkt = bytes([SS.RX, *payload]).ljust(64, b"\0")
        for fn in self._listeners:
            fn(pkt)

    def write(self, pkt):
        assert len(pkt) == 64 and pkt[0] == SS.TX
        self.sent.append(bytes(pkt))
        cmd, v = pkt[1], pkt[2]
        if cmd == SS.C_SIDETONE: self.sidetone = v
        elif cmd == SS.C_ANC: self.anc = v
        elif cmd == SS.C_TRANSPARENCY: self.transparency = v
        elif cmd == SS.C_AUTO_OFF: self.auto_off_i = v
        elif cmd == SS.C_EQ_PRESET: self.preset = v
        elif cmd == SS.C_EQ: self.bands = list(pkt[2:12])
        elif cmd == SS.C_CHATMIX: self.chatmix = v

    def answer(self, cmd):
        a = bytearray(64); a[0], a[1] = SS.TX, cmd
        if cmd == SS.Q_WIRELESS:
            a[SS.W_HEADSET], a[SS.W_SPARE], a[SS.W_POWER] = self.level, self.spare, self.power
            a[SS.W_ANC], a[SS.W_TRANSPARENCY], a[SS.W_AUTO_OFF] = self.anc, self.transparency, self.auto_off_i
        elif cmd == SS.Q_AUDIO:
            a[SS.A_EQ_PRESET], a[SS.A_SIDETONE] = self.preset, self.sidetone
            a[SS.A_EQ_BANDS:SS.A_EQ_BANDS + 10] = bytes(self.bands)
            a[SS.A_MIX_GAME], a[SS.A_MIX_CHAT] = self.mix
        return bytes(a)

    def request(self, pkt, match, timeout=1.0):
        self.sent.append(bytes(pkt))
        r = self.answer(pkt[1])
        return r if match(r) else None

    def settings_written(self):
        return [p[:12] for p in self.sent if p[1] not in (SS.Q_AUDIO, SS.Q_WIRELESS)]

    def close(self):
        self.closed = True


def manager(fake, infos=(INFO,)):
    return SS.SteelSeriesManager(enumerate=lambda: list(infos), transport=lambda path: fake)


def no_gap(monkeypatch):
    monkeypatch.setattr(SS, "GAP", 0)


def test_finds_only_the_control_interface(monkeypatch):
    no_gap(monkeypatch)
    other = HidrawInfo("/dev/hidraw8", 0x1038, 0x12E0, "SteelSeries", 3, "usb", False)
    fake = FakeBase()
    m = manager(fake, (other, INFO))
    new, gone = m.scan()
    assert [d.uid for d in new] == ["ss-12e0"] and not gone
    d = new[0]
    assert d.name == "Arctis Nova Pro Wireless" and d.online
    assert (d.battery.percent, d.battery.spare, d.battery.charging) == (75, 100, False)
    # probing only asks
    assert fake.settings_written() == []


def test_headset_off_and_charging(monkeypatch):
    no_gap(monkeypatch)
    fake = FakeBase(); fake.power = SS.POWER_OFF
    d = SS.NovaProWireless(fake, INFO)
    assert d.refresh() is None and not d.online
    fake.power, fake.level = SS.POWER_CABLE, 8
    b = d.refresh()
    assert b.charging and b.full and b.percent == 100


def test_value_conversions():
    assert [SS.sidetone_step(p) for p in (0, 20, 33, 50, 67, 100)] == [0, 1, 1, 2, 2, 3]
    assert [SS.sidetone_percent(s) for s in range(4)] == [0, 33, 67, 100]
    assert [SS.auto_off_index(m) for m in (0, 1, 4, 10, 20, 30, 50, 90)] == [0, 1, 2, 3, 4, 5, 6, 6]
    assert [SS.eq_byte(x) for x in (-10, -12, 0, 3.5, 10)] == [0, 0, 20, 27, 40]
    assert SS.eq_db(27) == 3.5 and SS.eq_db(24) == 2


def test_settings_bytes(monkeypatch):
    no_gap(monkeypatch)
    fake = FakeBase()
    d = SS.NovaProWireless(fake, INFO)
    d.set_sidetone(100); d.set_anc("transparency"); d.set_transparency(8); d.set_auto_off(10)
    d.set_eq([3, -2, 0, 0, 0, 0, 0, 0, 0, 10])
    assert (fake.sidetone, fake.anc, fake.transparency, fake.auto_off_i) == (3, 1, 8, 3)
    assert fake.preset == SS.EQ_CUSTOM and fake.bands == [26, 16, 20, 20, 20, 20, 20, 20, 20, 40]
    # putting back what get_eq() read: the custom gains and the preset that was selected
    d.set_eq({"preset": 1, "gains": [0] * 10})
    assert fake.preset == 1 and fake.bands == [20] * 10
    # the save command (0x09) is never sent: nothing goes into the base station's memory
    assert not any(p[1] == 0x09 for p in fake.sent)


def test_events(monkeypatch):
    fake = FakeBase()
    d = SS.NovaProWireless(fake, INFO)
    seen = []
    d.on_event = lambda dev, kind, value: seen.append((kind, value))
    fake.push(SS.E_CHATMIX, 80, 100)
    fake.push(SS.E_BATTERY, 4, 8, SS.POWER_ON)
    fake.push(SS.E_BATTERY, 0, 7, SS.POWER_OFF)
    assert seen[0] == ("chatmix", (80, 100)) and d.mix == (80, 100)
    assert seen[1][1].percent == 50 and seen[1][1].spare == 100
    assert seen[2] == ("battery", None) and not d.online


# ---------------------------------------------------------------- daemon


class FakeChatMix:
    available = True

    def __init__(self):
        self.running, self.calls = {}, []

    def dump(self):
        return [{"id": 5, "type": "PipeWire:Interface:Device",
                 "info": {"props": {"device.vendor.id": "0x1038", "device.product.id": "0x12e0"}}},
                {"id": 6, "type": "PipeWire:Interface:Node",
                 "info": {"props": {"node.name": "alsa_output.usb-SteelSeries_Nova", "media.class": "Audio/Sink",
                                    "device.id": 5}}}]

    def start(self, uid, desc, target, mix=None):
        self.running[uid] = target
        self.calls.append(("start", target, mix))

    def set_mix(self, uid, game, chat):
        self.calls.append(("mix", game, chat))

    def stop(self, uid, restore_default=True):
        if self.running.pop(uid, None):
            self.calls.append(("stop",))


def daemon(monkeypatch, tmp_path, fake):
    no_gap(monkeypatch)
    monkeypatch.setattr(C.Config.__init__, "__defaults__", (str(tmp_path / "c.json"),))
    dm = Daemon(remap=False)
    dm.mgr.scan = lambda probe_slots=True: []
    dm.ss = manager(fake)
    dm.ss.on_event = dm._on_ss_event
    dm.chatmix = FakeChatMix()
    dm._rescan_steelseries()
    return dm


def settings(dm, **kw):
    dm.cfg.data["profiles"][dm.cfg.data["default_profile"]].setdefault("devices", {})["ss-12e0"] = kw
    dm.apply_profile()


def test_daemon_sets_and_restores(monkeypatch, tmp_path):
    fake = FakeBase()
    dm = daemon(monkeypatch, tmp_path, fake)
    assert fake.settings_written() == []                  # found: nothing changed
    st = dm.status()["devices"]
    [d] = [x for x in st if x["uid"] == "ss-12e0"]
    assert d["battery"]["percent"] == 75 and d["audio"]["anc"] and d["audio"]["sidetone_steps"] == 4

    settings(dm, anc="off", sidetone=67, auto_off=60)
    assert (fake.anc, fake.sidetone, fake.auto_off_i) == (0, 2, 6)
    # a profile without them: the headset's own values come back
    settings(dm)
    assert (fake.anc, fake.sidetone, fake.auto_off_i) == (2, 1, 5)

    settings(dm, eq=[5] * 10, transparency=3)
    assert fake.preset == SS.EQ_CUSTOM and fake.transparency == 3
    dm.restore_devices()
    assert fake.preset == 0 and fake.bands == [20] * 10 and fake.transparency == 5


def test_headset_off_waits_and_wakes(monkeypatch, tmp_path):
    fake = FakeBase(); fake.power = SS.POWER_OFF
    dm = daemon(monkeypatch, tmp_path, fake)
    assert "ss-12e0" in dm.asleep
    applied = []
    monkeypatch.setattr("threading.Thread", lambda target, daemon=True: type("T", (), {"start": lambda s: (applied.append(1), target())})())
    settings(dm, anc="on")
    assert fake.settings_written() == []                  # off: nothing sent yet
    fake.anc = 0
    fake.power = SS.POWER_ON
    fake.push(SS.E_BATTERY, 5, 8, SS.POWER_ON)
    assert applied and fake.anc == 2 and "ss-12e0" not in dm.asleep
    assert dm.status()["devices"][-1]["battery"]["percent"] == 62


def test_chatmix(monkeypatch, tmp_path):
    fake = FakeBase()
    dm = daemon(monkeypatch, tmp_path, fake)
    settings(dm, chatmix=True)
    assert fake.chatmix == 1
    assert dm.chatmix.calls == [("start", "alsa_output.usb-SteelSeries_Nova", (100, 70))]
    monkeypatch.setattr("threading.Thread", lambda target, daemon=True: type("T", (), {"start": lambda s: target()})())
    fake.push(SS.E_CHATMIX, 40, 100)
    assert dm.chatmix.calls[-1] == ("mix", 40, 100)
    settings(dm)
    assert fake.chatmix == 0 and dm.chatmix.calls[-1] == ("stop",)


def test_chatmix_without_pipewire_leaves_the_dial(monkeypatch, tmp_path):
    fake = FakeBase()
    dm = daemon(monkeypatch, tmp_path, fake)
    dm.chatmix.available = False
    settings(dm, chatmix=True)
    assert fake.chatmix == 0 and dm.chatmix.calls == []


# ---------------------------------------------------------------- PipeWire side


class Proc:
    def __init__(self):
        self.alive = True

    def poll(self):
        return None if self.alive else 0

    def terminate(self):
        self.alive = False

    def wait(self, timeout=None):
        return 0


def test_chatmix_outputs(monkeypatch):
    target = "alsa_output.usb-SteelSeries_Nova"
    runs, procs = [], []
    nodes = []

    def run(cmd, **kw):
        runs.append(cmd)
        import json
        if cmd[0] == "pw-dump":
            d = [{"id": 2, "type": "PipeWire:Interface:Metadata", "props": {"metadata.name": "default"},
                  "metadata": [{"key": "default.audio.sink", "value": {"name": target}}]}]
            d += [{"id": 70 + i, "type": "PipeWire:Interface:Node", "info": {"props": {"node.name": n}}}
                  for i, n in enumerate(nodes)]
            return type("R", (), {"stdout": json.dumps(d), "returncode": 0})()
        return type("R", (), {"stdout": "", "returncode": 0})()

    def popen(cmd, **kw):
        procs.append(cmd)
        nodes.append(cmd[2])
        return Proc()

    cm = CM.ChatMix(run=run, popen=popen, which=lambda t: "/usr/bin/" + t)
    cm.start("ss-12e0", "Arctis Nova Pro Wireless", target, (100, 50))
    assert [p[2] for p in procs] == ["gearshift_game_ss_12e0", "gearshift_chat_ss_12e0"]
    assert f"target.object={target}" in procs[0][-1] and 'node.description="Game (Arctis' in procs[0][-3]
    # the headset was the default output: Game takes its place
    assert any(c[0] == "pw-metadata" and "gearshift_game_ss_12e0" in c[5] for c in runs)
    vols = [c for c in runs if c[0] == "pw-cli"]
    assert vols[0][2:] == ["70", "Props", "{ channelVolumes = [ 1.0 1.0 ] }"]
    assert vols[1][2:] == ["71", "Props", "{ channelVolumes = [ 0.125 0.125 ] }"]
    runs.clear()
    cm.set_mix("ss-12e0", 100, 50)              # same position: nothing to do
    assert runs == []
    cm.set_mix("ss-12e0", 0, 100)
    assert [c[0] for c in runs] == ["pw-cli", "pw-cli"]        # node ids are remembered
    runs.clear()
    nodes_default = "gearshift_game_ss_12e0"
    target_backup = target

    def run2(cmd, **kw):
        runs.append(cmd)
        import json
        d = [{"id": 2, "type": "PipeWire:Interface:Metadata", "props": {"metadata.name": "default"},
              "metadata": [{"key": "default.audio.sink", "value": {"name": nodes_default}}]}]
        return type("R", (), {"stdout": json.dumps(d), "returncode": 0})()
    cm.run = run2
    cm.stop("ss-12e0")
    assert any(c[0] == "pw-metadata" and target_backup in c[5] for c in runs)
    assert cm.running == {}

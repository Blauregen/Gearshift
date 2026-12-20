"""Mixer: Game/Chat/Media/Aux/Mic channels in PipeWire, apps remembered per channel."""
import json
import math
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from gearshift import config as C
from gearshift import mixer as MX
from gearshift import steelseries as SS
from gearshift.daemon import Daemon
from tests.test_steelseries import FakeBase, FakeChatMix, manager, no_gap

HEADSET, MIC = "alsa_output.usb-Logitech_G733", "alsa_input.usb-Logitech_G733"


class Proc:
    def __init__(self):
        self.alive = True

    def poll(self):
        return None if self.alive else 0

    def terminate(self):
        self.alive = False

    def wait(self, timeout=None):
        return 0


class FakePW:
    """Just enough PipeWire: nodes, links, the default metadata and stream targets.
    Like WirePlumber, a stream plays into its target if it has one, else the default."""

    def __init__(self):
        self.nodes = {10: {"node.name": HEADSET, "media.class": "Audio/Sink", "node.description": "G733"},
                      11: {"node.name": MIC, "media.class": "Audio/Source", "node.description": "G733 Mic"},
                      12: {"node.name": "alsa_output.pci.analog-stereo", "media.class": "Audio/Sink",
                           "node.description": "Speakers"}}
        self.default = {"default.audio.sink": HEADSET, "default.audio.source": MIC}
        self.targets = {}            # stream id -> serial
        self.calls = []
        self.next_id = 50
        self.procs = {}              # channel -> Proc
        self.configs = {}            # channel -> config file

    def add_stream(self, binary, name):
        self.next_id += 1
        self.nodes[self.next_id] = {"node.name": name, "media.class": "Stream/Output/Audio",
                                    "application.name": name, "application.process.binary": binary}
        return self.next_id

    def by_name(self, name):
        return next((i for i, p in self.nodes.items() if p["node.name"] == name), None)

    def dest(self, sid):
        t = self.targets.get(sid)
        return t if t in self.nodes else self.by_name(self.default["default.audio.sink"])

    def dump(self):
        d = [{"id": 2, "type": "PipeWire:Interface:Metadata", "props": {"metadata.name": "default"},
              "metadata": [{"key": k, "value": {"name": v}} for k, v in self.default.items()]}]
        d += [{"id": i, "type": "PipeWire:Interface:Node", "info": {"props": dict(p, **{"object.serial": i})}}
              for i, p in self.nodes.items()]
        for i, p in self.nodes.items():
            if p["media.class"] == "Stream/Output/Audio":
                d.append({"id": 900 + i, "type": "PipeWire:Interface:Link",
                          "info": {"output-node-id": i, "input-node-id": self.dest(i)}})
        return d

    def run(self, cmd, **kw):
        self.calls.append(cmd)
        out = ""
        if cmd[0] == "pw-dump":
            out = json.dumps(self.dump())
        elif cmd[0] == "pw-metadata" and cmd[1] == "-n":
            key = cmd[4].replace(".configured", "")
            self.default[key] = json.loads(cmd[5])["name"]
        elif cmd[0] == "pw-metadata" and cmd[1] == "-d":
            self.targets.pop(int(cmd[2]), None)
        elif cmd[0] == "pw-metadata":
            self.targets[int(cmd[1])] = int(cmd[3])
        return type("R", (), {"stdout": out, "stderr": "", "returncode": 0})()

    def popen(self, cmd, **kw):
        assert cmd[:2] == ["pipewire", "-c"]
        text = open(cmd[2]).read()
        ch = re.search(r'node.name = "gearshift_mix_(\w+)"', text).group(1)
        self.configs[ch] = text
        self.nodes[100 + MX.CHANNELS.index(ch)] = {
            "node.name": MX.node_name(ch), "media.class": "Audio/Source" if ch == "mic" else "Audio/Sink"}
        self.procs[ch] = Proc()
        return self.procs[ch]

    def gone(self):
        for i in [i for i in self.nodes if i >= 100]:
            del self.nodes[i]

    def set_params(self, channel):
        """The values sent to a channel live, each set-param call's parts joined."""
        nid = self.by_name(MX.node_name(channel))
        return [c[4] for c in self.calls if c[0] == "pw-cli" and c[2] == str(nid)]

    def control(self, channel, name):
        """A control's latest value: sent live, else from the channel's config file."""
        for part in reversed(self.set_params(channel)):
            m = re.search(rf'"{re.escape(name)}" (\S+)', part)
            if m:
                return float(m.group(1))
        conf = self.configs[channel]
        if name.endswith(":Gain 1"):
            node = name.split(":")[0]
            return float(re.search(rf'name = {node} label = mixer control = {{ "Gain 1" = (\S+)', conf).group(1))
        node, key = name.split(":")
        return float(re.search(rf"name = {node} label = bq_raw .*? {key} = (\S+)", conf).group(1))

    def channel_of(self, sid):
        name = self.nodes[self.dest(sid)]["node.name"]
        return name[len(MX.PREFIX):] if MX.ours(name) else name


def mixer(pw):
    return MX.Mixer(run=pw.run, popen=pw.popen, which=lambda t: "/usr/bin/" + t)


def test_eq_math():
    flat = MX.flat_bands()
    assert all(abs(db) < 1e-6 for db in MX.response(flat, [30, 1000, 15000]))
    b = MX.flat_bands(); b[5]["gain"] = 12.0                       # +12 dB peak at 1 kHz
    one, far = MX.response(b, [1000, 100])
    assert abs(one - 12) < 0.01 and abs(far) < 0.5
    b[5]["on"] = False
    assert abs(MX.response(b, [1000])[0]) < 1e-6
    hp = MX.flat_bands(); hp[0].update(type="highpass", freq=100.0, q=0.707)
    low, cut, high = MX.response(hp, [20, 100, 5000])
    assert low < -25 and abs(cut + 3) < 0.2 and abs(high) < 0.1
    # old configs: plain gains per band
    assert [x["gain"] for x in MX.bands([3, -2])][:3] == [3, -2, 0]
    assert MX.bands([{"type": "bogus", "freq": 1e6, "q": 99}])[0] == dict(MX.flat_bands()[0], freq=20000.0, q=10.0)


def test_config_files():
    conf = MX.config("chat", HEADSET, MX.PRESETS["output"]["Bass boost"], 0.5)
    assert 'node.name = "gearshift_mix_chat"' in conf and f'target.object = "{HEADSET}"' in conf
    assert conf.count("label = bq_raw config = { coefficients = [ { rate = 48000") == 10
    assert '"Gain 1" = 0.5' in conf and "media.class = Audio/Sink" in conf
    mic = MX.config("mic", MIC, None, 1.0)
    assert "media.class = Audio/Source" in mic and f'target.object = "{MIC}"' in mic
    sp = MX.spatial_settings({"spatial": True})
    spatial = MX.config("game", HEADSET, None, 1.0, sp)
    assert "audio.position = [ FL FR FC LFE RL RR SL SR ]" in spatial and "Game (Gearshift, 7.1)" in spatial
    # 16 speaker->ear paths + 12 reflections; their shelves and dampers, and both ears' EQ
    assert spatial.count("label = delay") == 16 + 12 and spatial.count("label = bq_raw") == 16 + 12 + 4 + 20
    # pw-cli only takes about 1 KiB per value: the controls go in parts
    parts = MX.props_params(None, 0.5, sp)
    assert len(parts) > 1 and all(len(p) < 1000 for p in parts) and parts[-1].endswith('"volR:Gain 1" 0.5 ] }')
    assert MX.props_params(None, 0.5, sp, only_volume=True) == ['{ params = [ "volL:Gain 1" 0.5 "volR:Gain 1" 0.5 ] }']
    assert MX.gain(50) == 0.125 and MX.gain(80, mute=True) == 0 and MX.gain(100, factor=0.5) == 0.5
    assert MX.chatmix_split(0) == (100, 100) and MX.chatmix_split(40) == (60, 100) and MX.chatmix_split(-30) == (100, 70)
    assert all(MX.chatmix_pos(*MX.chatmix_split(p)) == p for p in (-100, -30, 0, 40, 100))


def test_spatial_model():
    assert MX.spatial_settings({"spatial": True})["on"] and not MX.spatial_settings({})["on"]
    sp = MX.spatial_settings({"spatial": {"on": True, "front": 5, "mode": "nope", "immersion": 400}})
    assert sp["front"] == 10 and sp["mode"] == "headphone" and sp["immersion"] == 100
    sp = MX.spatial_settings({"spatial": {"on": True, "immersion": 0, "distance": 0}})
    # far ear: later and duller than the near one; sides later than the front; rear duller
    assert MX.ear_path("FL", "L", sp)[0] == 0 and MX.ear_path("FL", "R", sp)[0] > 0
    assert MX.ear_path("SL", "R", sp)[0] > MX.ear_path("FL", "R", sp)[0]
    hf = lambda spk, ear, s=sp: abs(MX._at(MX.ear_path(spk, ear, s)[1], 8000))
    assert hf("RL", "L") < hf("FL", "L") and hf("FL", "R") < 0.2 * hf("FL", "L")
    # speaker positions move the sound: wider front speakers reach the far ear later
    wide = dict(sp, front=60)
    assert MX.ear_path("FL", "R", wide)[0] > MX.ear_path("FL", "R", sp)[0]
    # immersion: more of each speaker on the far ear, and the room
    imm = dict(sp, immersion=100)
    assert MX.ear_path("SL", "R", imm)[2] > MX.ear_path("SL", "R", sp)[2]
    assert abs(MX.spatial_controls(imm)["roomL:Gain 2"]) > abs(MX.spatial_controls(sp)["roomL:Gain 2"])
    # distance: quieter direct sound, later reflections
    far = dict(sp, distance=100)
    assert MX.spatial_controls(far)["roomL:Gain 1"] < 1 and \
        MX.spatial_controls(far)["tL0:Delay (s)"] > MX.spatial_controls(sp)["tL0:Delay (s)"]
    # a centred stereo sound keeps its tone (within 3 dB from 60 Hz to 16 kHz, no comb notch)
    for s in (sp, imm, far, dict(sp, front=60)):
        ctl = MX.spatial_controls(s)
        def centre(f):
            y = sum(ctl[f"mixL:Gain {k + 1}"] * MX._at(ctl[f"s{spk}L"], f) *
                    MX.cmath.exp(-2j * MX.math.pi * f * ctl[f"d{spk}L:Delay (s)"])
                    for k, spk in enumerate(MX.SPEAKERS) if spk in ("FL", "FR"))
            return 20 * MX.math.log10(abs(y * MX._at(ctl["tcL"], f) * MX._at(ctl["tpL"], f)))
        lv = [centre(60 * 1.2 ** i) for i in range(31)]
        assert max(lv) - min(lv) < 3 and max(lv) < 2, (s, lv)
    # the room stays well below the direct sound, even at full Immersion and Far
    assert MX.reflection_level(dict(sp, immersion=100, distance=100)) <= -9
    assert MX.reflection_level(sp) <= -28
    # speaker mode: no head delays, plain panning
    spk = dict(sp, mode="speaker")
    assert MX.ear_path("SL", "R", spk)[0] == 0 and MX.ear_path("FL", "L", spk)[2] > MX.ear_path("FL", "R", spk)[2]


def test_presets():
    cfg = {"presets": {"Mine": {"kind": "output", "bands": [5]}, "Mic thing": {"kind": "mic", "bands": []}}}
    assert "Mine" in MX.all_presets(cfg, "game") and "Mine" not in MX.all_presets(cfg, "mic")
    assert "Clear voice" in MX.all_presets(cfg, "mic") and "Footsteps" not in MX.all_presets(cfg, "mic")
    MX.save_preset(cfg, "Loud", "chat", [6] * 10)
    assert cfg["presets"]["Loud"]["kind"] == "output" and cfg["presets"]["Loud"]["bands"][9]["gain"] == 6


def test_app_names():
    assert MX.app_key({"application.process.binary": "Discord", "application.name": "WEBRTC VoiceEngine"}) == "discord"
    # Wine/Proton games all run as wine64-preloader: go by their name
    assert MX.app_key({"application.process.binary": "wine64-preloader", "application.name": "Game.exe"}) == "game.exe"
    assert MX.app_key({"node.name": "pw-play"}) == "pw-play"


def test_start_route_change_stop():
    pw = FakePW()
    ff = pw.add_stream("firefox", "Firefox")
    cs = pw.add_stream("cs2", "Counter-Strike 2")
    m = mixer(pw)
    cfg = {"enabled": True, "channels": {"chat": {"volume": 50}}, "apps": {"firefox": "media"}}
    m.apply(cfg)
    assert m.running and set(pw.procs) == set(MX.CHANNELS)
    assert {ch: m.target(ch) for ch in MX.CHANNELS} == {"game": HEADSET, "chat": HEADSET, "media": HEADSET,
                                                         "aux": HEADSET, "mic": MIC}
    # Game and Mic take over as defaults; unsorted apps land in Game, remembered ones move
    assert pw.default == {"default.audio.sink": "gearshift_mix_game", "default.audio.source": "gearshift_mix_mic"}
    assert pw.channel_of(ff) == "media" and pw.channel_of(cs) == "game"
    # chat at 50 %: in the config file already, nothing to set live
    assert pw.control("chat", "vol:Gain 1") == 0.125 and pw.set_params("chat") == []

    # live changes: only the channel that changed, the volume alone when only it changed
    cfg["channels"]["chat"] = {"volume": 50, "mute": True}
    cfg["channels"]["media"] = {"volume": 100, "eq": [{"type": "lowpass", "freq": 300, "q": 0.7}]}
    m.apply(cfg)
    assert pw.control("chat", "vol:Gain 1") == 0.0 and len(pw.set_params("chat")) == 1
    assert pw.control("media", "eq0:b0") == MX.biquad(MX.bands(cfg["channels"]["media"]["eq"])[0])[0]
    assert pw.set_params("game") == [] and len(pw.procs) == 5          # nothing restarted

    # master and the ChatMix slider scale the outputs, not the mic
    cfg["channels"]["master"] = {"volume": 50}
    cfg["chatmix"] = 50                                                # Chat stays, Game at 50 %
    m.apply(cfg)
    assert pw.control("game", "vol:Gain 1") == round(0.125 * 0.125, 5)
    assert pw.control("aux", "vol:Gain 1") == 0.125 and pw.set_params("mic") == []

    # a new app that was sorted before goes straight to its channel
    dc = pw.add_stream("Discord", "Discord")
    cfg["apps"]["discord"] = "chat"
    m.route(cfg["apps"])
    assert pw.channel_of(dc) == "chat"
    # moved somewhere else by hand (pavucontrol): left alone
    pw.targets[dc] = 12
    m.route(cfg["apps"])
    assert pw.channel_of(dc) == "alsa_output.pci.analog-stereo"
    st = m.status(cfg)
    assert {s["app"]: s["channel"] for s in st["streams"]} == {"firefox": "media", "cs2": "game", "discord": None}
    assert [d["name"] for d in st["outputs"]] == [HEADSET, "alsa_output.pci.analog-stereo"]
    assert st["devices"]["mic"] == MIC
    # forgotten: back to the default
    del cfg["apps"]["firefox"]
    m.route(cfg["apps"])
    assert pw.channel_of(ff) == "game"

    # Media to the speakers: only Media starts again, and its apps come back to it
    cfg["apps"]["firefox"] = "media"
    m.route(cfg["apps"])
    chat_proc = pw.procs["chat"]
    cfg["channels"]["media"]["device"] = "alsa_output.pci.analog-stereo"
    m.apply(cfg)
    assert 'target.object = "alsa_output.pci.analog-stereo"' in pw.configs["media"]
    assert pw.procs["chat"] is chat_proc and m.target("game") == HEADSET
    assert pw.channel_of(ff) == "media"
    # virtual surround: Game starts again as a 7.1 output; not on Chat
    cfg["channels"]["game"] = {"spatial": {"on": True}}
    cfg["channels"]["chat"]["spatial"] = {"on": True}
    game_proc, chat_proc = pw.procs["game"], pw.procs["chat"]
    m.apply(cfg)
    assert "audio.channels = 8" in pw.configs["game"] and m.procs["game"]["spatial"]
    assert pw.procs["chat"] is chat_proc and not m.procs["chat"]["spatial"]
    # its tuning changes live, without starting it again
    game_proc = pw.procs["game"]
    cfg["channels"]["game"] = {"volume": 50, "spatial": {"on": True, "distance": 100, "front": 45}}
    m.apply(cfg)
    assert pw.procs["game"] is game_proc
    assert pw.control("game", "volL:Gain 1") == pw.control("game", "volR:Gain 1") > 0
    assert pw.control("game", "tL0:Delay (s)") == MX.spatial_controls(MX.spatial_settings(cfg["channels"]["game"]))["tL0:Delay (s)"]

    # off: the old defaults come back, apps it moved are let go
    cfg["enabled"] = False
    m.apply(cfg)
    pw.gone()
    assert not m.running and all(p.poll() == 0 for p in pw.procs.values())
    assert pw.default == {"default.audio.sink": HEADSET, "default.audio.source": MIC}
    assert pw.targets == {dc: 12}


def test_dial_scales_game_and_chat():
    pw = FakePW()
    m = mixer(pw)
    cfg = {"enabled": True, "chatmix": -100}
    m.apply(cfg)
    assert pw.control("chat", "vol:Gain 1") == 0.0          # the slider: all Game
    m.set_dial(cfg, 100, 50)                                # the dial wins while it's there
    assert pw.control("chat", "vol:Gain 1") == 0.125 and pw.set_params("game") == []
    m.set_dial(cfg, None)
    assert pw.control("chat", "vol:Gain 1") == 0.0


def test_without_pipewire_nothing_runs():
    pw = FakePW()
    m = MX.Mixer(run=pw.run, popen=pw.popen, which=lambda t: None)
    m.apply({"enabled": True})
    assert not m.running and pw.calls == []


# ---------------------------------------------------------------- daemon


def test_daemon_mixer_and_chatmix_dial(monkeypatch, tmp_path):
    no_gap(monkeypatch)
    monkeypatch.setattr(C.Config.__init__, "__defaults__", (str(tmp_path / "c.json"),))
    monkeypatch.setattr("threading.Thread", lambda target, daemon=True: type("T", (), {"start": lambda s: target()})())
    pw = FakePW()
    fake = FakeBase()
    dm = Daemon(remap=False)
    dm.mgr.scan = lambda probe_slots=True: []
    dm.ss = manager(fake)
    dm.ss.on_event = dm._on_ss_event
    dm.chatmix = FakeChatMix()
    dm.mixer = mixer(pw)
    dm._rescan_steelseries()
    dm.cfg.data["profiles"]["Desktop"].setdefault("devices", {})["ss-12e0"] = {"chatmix": True}
    dm.apply_profile()
    assert dm.chatmix.calls[-1][0] == "start"           # mixer off: ChatMix's own outputs

    cfg = json.loads(json.dumps(dm.cfg.data))
    cfg["mixer"]["enabled"] = True
    dm.handle({"cmd": "set_config", "args": {"config": json.loads(json.dumps(cfg))}})
    assert dm.mixer.running and dm.chatmix.running == {}  # its outputs made way
    assert fake.chatmix == 1 and dm.mixer.dial == (100, 70)
    fake.push(SS.E_CHATMIX, 40, 100)
    assert dm.mixer.dial == (40, 100)
    assert pw.control("game", "vol:Gain 1") == MX.gain(40)
    assert dm.handle({"cmd": "mixer_status"})["dial"] == {"game": 40, "chat": 100}

    cfg["mixer"]["enabled"] = False
    dm.handle({"cmd": "set_config", "args": {"config": json.loads(json.dumps(cfg))}})
    assert not dm.mixer.running and dm.mixer.dial is None
    assert dm.chatmix.calls[-1][0] == "start" and fake.chatmix == 1

    cfg["mixer"]["enabled"] = True
    dm.handle({"cmd": "set_config", "args": {"config": json.loads(json.dumps(cfg))}})
    dm.restore_devices()
    assert not dm.mixer.running and fake.chatmix == 0


def test_daemon_brings_the_mixer_back(monkeypatch, tmp_path):
    monkeypatch.setattr(C.Config.__init__, "__defaults__", (str(tmp_path / "c.json"),))
    pw = FakePW()
    dm = Daemon(remap=False)
    dm.mixer = mixer(pw)
    dm.cfg.data["mixer"]["enabled"] = True
    dm.apply_mixer()
    first = pw.procs["chat"]
    first.alive = False                     # PipeWire restarted: our process went with it
    dm._mixer_tick()
    assert dm.mixer.running and pw.procs["chat"] is not first
    ff = pw.add_stream("firefox", "Firefox")
    dm.cfg.data["mixer"]["apps"] = {"firefox": "aux"}
    dm._mixer_tick()
    assert pw.channel_of(ff) == "aux"

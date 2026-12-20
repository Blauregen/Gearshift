"""Mixer: Game/Chat/Media/Aux/Mic channels in PipeWire, apps remembered per channel."""
import json
import os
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
        self.proc = None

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
        self.config = open(cmd[2]).read()
        for ch in MX.CHANNELS:
            self.nodes[100 + MX.CHANNELS.index(ch)] = {
                "node.name": MX.node_name(ch), "media.class": "Audio/Source" if ch == "mic" else "Audio/Sink"}
        self.proc = Proc()
        return self.proc

    def gone(self):
        for i in [i for i in self.nodes if i >= 100]:
            del self.nodes[i]

    def set_params(self, channel):
        nid = self.by_name(MX.node_name(channel))
        return [c[4] for c in self.calls if c[0] == "pw-cli" and c[2] == str(nid)]

    def channel_of(self, sid):
        name = self.nodes[self.dest(sid)]["node.name"]
        return name[len(MX.PREFIX):] if MX.ours(name) else name


def mixer(pw):
    return MX.Mixer(run=pw.run, popen=pw.popen, which=lambda t: "/usr/bin/" + t)


def test_config_has_every_channel():
    state = {ch: (MX.clamp([3] * 10), 0.5) for ch in MX.CHANNELS}
    conf = MX.config(HEADSET, MIC, state)
    for ch in MX.OUTPUTS:
        assert f'node.name = "gearshift_mix_{ch}"' in conf
    assert conf.count("media.class = Audio/Sink") == 4 and conf.count("media.class = Audio/Source") == 1
    assert conf.count(f'target.object = "{HEADSET}"') == 4 and conf.count(f'target.object = "{MIC}"') == 1
    assert conf.count('"Gain 1" = 0.5') == 5 and conf.count('"Gain" = 3.0') == 50
    assert MX.props_param([1] * 10, 0.25).endswith('"b9:Gain" 1.0 "vol:Gain 1" 0.25 ] }')
    assert MX.gain(50) == 0.125 and MX.gain(80, mute=True) == 0 and MX.gain(100, factor=0.5) == 0.5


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
    assert m.running and m.target == (HEADSET, MIC)
    assert f'target.object = "{HEADSET}"' in pw.config
    # Game and Mic take over as defaults; unsorted apps land in Game, remembered ones move
    assert pw.default == {"default.audio.sink": "gearshift_mix_game", "default.audio.source": "gearshift_mix_mic"}
    assert pw.channel_of(ff) == "media" and pw.channel_of(cs) == "game"
    # chat at 50 %: in the config file already, nothing to set live
    assert '"Gain 1" = 0.125' in pw.config and pw.set_params("chat") == []

    # live changes: only the channel that changed
    cfg["channels"]["chat"] = {"volume": 50, "mute": True}
    cfg["channels"]["media"] = {"volume": 100, "eq": [6] + [0] * 9}
    m.apply(cfg)
    assert pw.set_params("chat")[-1].endswith('"vol:Gain 1" 0.0 ] }')
    assert '"b0:Gain" 6.0' in pw.set_params("media")[-1]
    assert pw.set_params("game") == []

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
    # forgotten: back to the default
    del cfg["apps"]["firefox"]
    m.route(cfg["apps"])
    assert pw.channel_of(ff) == "game"

    # another output device: the mixer starts again playing into it
    cfg["output"] = "alsa_output.pci.analog-stereo"
    m.apply(cfg)
    assert 'target.object = "alsa_output.pci.analog-stereo"' in pw.config and m.target[0] == cfg["output"]

    # off: the old defaults come back, apps it moved are let go
    cfg["enabled"] = False
    m.apply(cfg)
    pw.gone()
    assert not m.running and pw.proc.poll() == 0
    assert pw.default == {"default.audio.sink": HEADSET, "default.audio.source": MIC}
    assert pw.targets == {dc: 12}


def test_dial_scales_game_and_chat():
    pw = FakePW()
    m = mixer(pw)
    cfg = {"enabled": True, "channels": {"game": {"volume": 100}, "chat": {"volume": 100}}}
    m.apply(cfg)
    m.set_dial(cfg, 100, 50)
    assert pw.set_params("chat")[-1].endswith('"vol:Gain 1" 0.125 ] }') and pw.set_params("game") == []
    m.set_dial(cfg, None)
    assert pw.set_params("chat")[-1].endswith('"vol:Gain 1" 1.0 ] }')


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
    assert pw.set_params("game")[-1].endswith(f'"vol:Gain 1" {MX.gain(40)} ] }}')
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
    first = pw.proc
    first.alive = False                     # PipeWire restarted: our process went with it
    dm._mixer_tick()
    assert dm.mixer.running and pw.proc is not first
    ff = pw.add_stream("firefox", "Firefox")
    dm.cfg.data["mixer"]["apps"] = {"firefox": "aux"}
    dm._mixer_tick()
    assert pw.channel_of(ff) == "aux"

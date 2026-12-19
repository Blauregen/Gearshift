"""Software equalizer (PipeWire filter-chain) for headsets whose own EQ does nothing."""
import json, os, sys, subprocess
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from gearshift import softeq as S

HEADSET = "alsa_output.usb-Logitech_G733_Gaming_Headset-00.analog-stereo"


def pw_dump(default=HEADSET, eq_node=None):
    d = [
        {"id": 50, "type": "PipeWire:Interface:Device",
         "info": {"props": {"device.vendor.id": "0x046d", "device.product.id": "0x0ab5"}}},
        {"id": 51, "type": "PipeWire:Interface:Device",
         "info": {"props": {"device.vendor.id": "0x10ec", "device.product.id": "0x0257"}}},
        {"id": 60, "type": "PipeWire:Interface:Node",
         "info": {"props": {"node.name": "alsa_output.pci-0000_00_1f.3.analog-stereo",
                            "media.class": "Audio/Sink", "device.id": 51}}},
        {"id": 61, "type": "PipeWire:Interface:Node",
         "info": {"props": {"node.name": "alsa_input.usb-Logitech_G733", "media.class": "Audio/Source",
                            "device.id": 50}}},
        {"id": 62, "type": "PipeWire:Interface:Node",
         "info": {"props": {"node.name": HEADSET, "media.class": "Audio/Sink", "device.id": 50}}},
        {"id": 2, "type": "PipeWire:Interface:Metadata", "props": {"metadata.name": "default"},
         "metadata": [{"subject": 0, "key": "default.audio.sink", "type": "Spa:String:JSON",
                       "value": {"name": default}}]},
    ]
    if eq_node:
        d.append({"id": 90, "type": "PipeWire:Interface:Node",
                  "info": {"props": {"node.name": eq_node, "media.class": "Audio/Sink"}}})
    return d


class Proc:
    def __init__(self):
        self.alive, self.terminated = True, False

    def poll(self):
        return None if self.alive else 0

    def terminate(self):
        self.alive, self.terminated = False, True

    def wait(self, timeout=None):
        return 0

    def kill(self):
        self.alive = False


class PipeWire:
    """Stands in for pw-dump / pw-cli / pw-metadata / pipewire."""

    def __init__(self):
        self.default = HEADSET
        self.eq_up = None          # node.name of the running EQ output
        self.calls, self.procs, self.configs = [], [], []

    def run(self, cmd, **kw):
        self.calls.append(cmd)
        out = ""
        if cmd[0] == "pw-dump":
            out = json.dumps(pw_dump(self.default, self.eq_up))
        elif cmd[0] == "pw-metadata":
            self.default = json.loads(cmd[5])["name"]
        return subprocess.CompletedProcess(cmd, 0, out, "")

    def popen(self, cmd, **kw):
        with open(cmd[2]) as f:
            self.configs.append(f.read())
        import re
        self.eq_up = re.search(r'node.name = "(gearshift_eq_[^".]+)"', self.configs[-1]).group(1)
        p = Proc(); self.procs.append(p)
        return p


def softeq():
    pw = PipeWire()
    return pw, S.SoftEq(run=pw.run, popen=pw.popen, which=lambda t: "/usr/bin/" + t)


def test_finds_the_headsets_output_not_its_mic_or_other_cards():
    assert S.find_sink(pw_dump(), 0x046d, 0x0ab5) == HEADSET
    assert S.find_sink(pw_dump(), 0x046d, 0xc539) is None
    assert S.default_sink(pw_dump()) == HEADSET


def test_config_is_a_ten_band_chain_into_the_headset():
    c = S.config("sn-0ab57330", "G733 Gaming Headset", HEADSET, [6, 0, 0, 0, 0, 0, 0, 0, 0, -99])
    assert c.count("type = builtin") == 10 and c.count("output = ") == 9
    assert 'label = bq_lowshelf control = { "Freq" = 32.0' in c and '"Gain" = 6.0' in c
    assert 'label = bq_highshelf control = { "Freq" = 16000.0' in c and '"Gain" = -12.0' in c
    assert f'target.object = "{HEADSET}"' in c and 'node.name = "gearshift_eq_sn_0ab57330"' in c
    assert "(Gearshift EQ)" in c


def test_start_change_live_and_stop_restores_default_output(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    pw, eq = softeq()
    target = eq.sink_for(0x046d, 0x0ab5)
    eq.apply("sn-0ab57330", "G733", target, [3] * 10)
    assert len(pw.procs) == 1 and pw.default == "gearshift_eq_sn_0ab57330"
    eq.apply("sn-0ab57330", "G733", target, [3] * 10)            # same: nothing to do
    assert not any(c[0] == "pw-cli" for c in pw.calls)
    eq.apply("sn-0ab57330", "G733", target, [-4] + [0] * 9)       # live, no restart
    cli = [c for c in pw.calls if c[0] == "pw-cli"]
    assert cli == [["pw-cli", "set-param", "90", "Props",
                    '{ params = [ "b0:Gain" -4.0 "b1:Gain" 0.0 "b2:Gain" 0.0 "b3:Gain" 0.0 "b4:Gain" 0.0 '
                    '"b5:Gain" 0.0 "b6:Gain" 0.0 "b7:Gain" 0.0 "b8:Gain" 0.0 "b9:Gain" 0.0 ] }']]
    assert len(pw.procs) == 1
    conf = eq.running["sn-0ab57330"]["path"]
    eq.apply("sn-0ab57330", "G733", target, None)                 # profile without EQ
    assert pw.procs[0].terminated and pw.default == HEADSET and not os.path.exists(conf)


def test_default_output_left_alone_when_it_wasnt_the_headset(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    pw, eq = softeq()
    pw.default = "alsa_output.pci-0000_00_1f.3.analog-stereo"
    eq.apply("sn-0ab57330", "G733", HEADSET, [0] * 10)
    eq.stop_all()
    assert not any(c[0] == "pw-metadata" for c in pw.calls)
    assert pw.default == "alsa_output.pci-0000_00_1f.3.analog-stereo"


def test_restarts_when_pipewire_killed_it(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    pw, eq = softeq()
    eq.apply("u", "G733", HEADSET, [1] * 10)
    pw.procs[0].alive = False
    eq.apply("u", "G733", HEADSET, [1] * 10)
    assert len(pw.procs) == 2


def test_without_pipewire_tools_nothing_runs():
    eq = S.SoftEq(run=None, popen=None, which=lambda t: None)
    assert not eq.available and eq.sink_for(0x046d, 0x0ab5) is None
    eq.apply("u", "G733", HEADSET, [1] * 10)                     # no crash, nothing started
    assert not eq.running

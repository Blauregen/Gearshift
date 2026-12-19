"""Software equalizer for headsets whose own EQ doesn't touch the sound (G733).

G Hub runs those headsets' EQ on the PC. Gearshift does the same with PipeWire: a
filter-chain (PipeWire's built-in biquad filters, no extra packages) runs as a child
process and shows up as an output called "<headset> (Gearshift EQ)" that plays into the
headset. Gains change live with pw-cli, without a gap in the sound.

If the headset was the default output when the EQ starts, the EQ output becomes the
default, so what you hear goes through it; when the EQ stops (switched off in the GUI,
a profile without it, the service exiting) the headset is made the default again.
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
import time

log = logging.getLogger(__name__)

BANDS = [32, 64, 125, 250, 500, 1000, 2000, 4000, 8000, 16000]   # Hz, octave apart
DB = 12                                                          # +-12 dB per band
Q = 1.41                                                         # one octave wide
TOOLS = ("pipewire", "pw-dump", "pw-cli", "pw-metadata")


def node_name(uid: str) -> str:
    return "gearshift_eq_" + re.sub(r"[^A-Za-z0-9]", "_", uid)


def band_filter(i: int, hz: int, gain: float) -> str:
    label = "bq_lowshelf" if i == 0 else "bq_highshelf" if i == len(BANDS) - 1 else "bq_peaking"
    q = 0.7 if label != "bq_peaking" else Q
    return (f'{{ type = builtin name = b{i} label = {label} '
            f'control = {{ "Freq" = {float(hz)} "Q" = {q} "Gain" = {float(gain)} }} }}')


def clamp(gains) -> list[float]:
    g = [float(x) for x in (gains or [])][:len(BANDS)]
    g += [0.0] * (len(BANDS) - len(g))
    return [max(-DB, min(DB, x)) for x in g]


def config(uid: str, description: str, target: str, gains) -> str:
    """A complete `pipewire -c` file: one filter-chain sink that plays into `target`."""
    gains = clamp(gains)
    nodes = "\n".join("                    " + band_filter(i, hz, gains[i]) for i, hz in enumerate(BANDS))
    links = "\n".join(f'                    {{ output = "b{i}:Out" input = "b{i + 1}:In" }}'
                      for i in range(len(BANDS) - 1))
    name = node_name(uid)
    desc = description.replace('"', "'")
    return f"""# written by gearshiftd: software equalizer for {desc}
context.properties = {{ log.level = 2 }}
context.spa-libs = {{
    audio.convert.* = audioconvert/libspa-audioconvert
    support.*       = support/libspa-support
}}
context.modules = [
    {{ name = libpipewire-module-rt flags = [ ifexists nofail ] }}
    {{ name = libpipewire-module-protocol-native }}
    {{ name = libpipewire-module-client-node }}
    {{ name = libpipewire-module-adapter }}
    {{ name = libpipewire-module-filter-chain
        args = {{
            node.description = "{desc} (Gearshift EQ)"
            media.name = "{desc} (Gearshift EQ)"
            filter.graph = {{
                nodes = [
{nodes}
                ]
                links = [
{links}
                ]
            }}
            audio.channels = 2
            audio.position = [ FL FR ]
            capture.props = {{
                node.name = "{name}"
                media.class = Audio/Sink
            }}
            playback.props = {{
                node.name = "{name}.output"
                node.passive = true
                target.object = "{target}"
                stream.dont-remix = true
            }}
        }}
    }}
]
"""


def gains_param(gains) -> str:
    """pw-cli set-param Props value that changes every band's gain."""
    pairs = " ".join(f'"b{i}:Gain" {g}' for i, g in enumerate(clamp(gains)))
    return f"{{ params = [ {pairs} ] }}"


def find_sink(dump: list, vid: int, pid: int) -> str | None:
    """node.name of the USB audio output of the device vid:pid in `pw-dump` output."""
    def ids(props):
        try:
            return int(str(props.get("device.vendor.id")), 16), int(str(props.get("device.product.id")), 16)
        except (TypeError, ValueError):
            return None
    devices = {o["id"] for o in dump if o.get("type", "").endswith(":Device")
               and ids(o.get("info", {}).get("props", {})) == (vid, pid)}
    for o in dump:
        p = o.get("info", {}).get("props", {}) if o.get("type", "").endswith(":Node") else {}
        if p.get("media.class") != "Audio/Sink" or str(p.get("node.name", "")).startswith("gearshift_eq_"):
            continue
        if p.get("device.id") in devices or ids(p) == (vid, pid):
            return p.get("node.name")
    return None


def default_sink(dump: list) -> str | None:
    for o in dump:
        if o.get("type", "").endswith(":Metadata") and o.get("props", {}).get("metadata.name") == "default":
            for m in o.get("metadata") or []:
                if m.get("key") == "default.audio.sink":
                    v = m.get("value")
                    return (v or {}).get("name") if isinstance(v, dict) else None
    return None


def node_id(dump: list, name: str) -> int | None:
    return next((o["id"] for o in dump if o.get("type", "").endswith(":Node")
                 and o.get("info", {}).get("props", {}).get("node.name") == name), None)


class SoftEq:
    def __init__(self, run=subprocess.run, popen=subprocess.Popen, which=shutil.which):
        self.run, self.popen = run, popen
        self.available = all(which(t) for t in TOOLS)
        self.running: dict[str, dict] = {}    # uid -> {proc, path, target, gains}
        self.made_default: set[str] = set()   # EQ outputs we made the default output
        self._sinks: dict[tuple, tuple[float, str | None]] = {}

    # ------------------------------------------------------------ pipewire queries
    def dump(self) -> list:
        try:
            r = self.run(["pw-dump"], capture_output=True, text=True, timeout=5)
            return json.loads(r.stdout or "[]")
        except (OSError, ValueError, subprocess.SubprocessError) as e:
            log.debug("pw-dump: %s", e)
            return []

    def sink_for(self, vid: int, pid: int, max_age: float = 10.0) -> str | None:
        """The headset's own audio output, if PipeWire has one (cached a few seconds,
        the GUI asks every 2 s)."""
        if not self.available:
            return None
        t, name = self._sinks.get((vid, pid), (0.0, None))
        if time.monotonic() - t > max_age:
            name = find_sink(self.dump(), vid, pid)
            self._sinks[(vid, pid)] = (time.monotonic(), name)
        return name

    def _set_default(self, name: str) -> None:
        self.run(["pw-metadata", "-n", "default", "0", "default.configured.audio.sink",
                  json.dumps({"name": name}), "Spa:String:JSON"],
                 capture_output=True, timeout=5)

    # ------------------------------------------------------------ control
    def apply(self, uid: str, description: str, target: str | None, gains) -> None:
        """gains None: no software EQ for this device (stop it if it runs)."""
        if gains is None or not target or not self.available:
            self.stop(uid)
            return
        gains = clamp(gains)
        cur = self.running.get(uid)
        if cur and cur["proc"].poll() is None and cur["target"] == target:
            if cur["gains"] != gains:
                node = node_id(self.dump(), node_name(uid))
                r = self.run(["pw-cli", "set-param", str(node), "Props", gains_param(gains)],
                             capture_output=True, timeout=5) if node is not None else None
                if r is None or r.returncode:
                    log.warning("%s: changing EQ live failed, restarting it", description)
                    self.stop(uid, restore_default=False)
                    return self.apply(uid, description, target, gains)
                cur["gains"] = gains
            return
        if cur:
            self.stop(uid, restore_default=False)
        fd, path = tempfile.mkstemp(prefix="gearshift-eq-", suffix=".conf",
                                    dir=os.environ.get("XDG_RUNTIME_DIR") or None)
        with os.fdopen(fd, "w") as f:
            f.write(config(uid, description, target, gains))
        proc = self.popen(["pipewire", "-c", path], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        self.running[uid] = {"proc": proc, "path": path, "target": target, "gains": gains}
        log.info("%s: software equalizer started (output %s)", description, node_name(uid))
        if uid not in self.made_default:
            dump = self._wait_for(node_name(uid))
            if default_sink(dump) == target:
                self._set_default(node_name(uid))
                self.made_default.add(uid)

    def _wait_for(self, name: str, timeout: float = 2.0) -> list:
        end = time.monotonic() + timeout
        while True:
            dump = self.dump()
            if node_id(dump, name) is not None or time.monotonic() > end:
                return dump
            time.sleep(0.1)

    def stop(self, uid: str, restore_default: bool = True) -> None:
        cur = self.running.pop(uid, None)
        if not cur:
            return
        if restore_default and uid in self.made_default:
            self.made_default.discard(uid)
            try:
                if default_sink(self.dump()) == node_name(uid):
                    self._set_default(cur["target"])
            except (OSError, subprocess.SubprocessError):
                pass
        proc = cur["proc"]
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
        try:
            os.unlink(cur["path"])
        except OSError:
            pass

    def stop_all(self) -> None:
        for uid in list(self.running):
            self.stop(uid)

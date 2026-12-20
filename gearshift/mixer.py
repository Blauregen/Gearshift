"""Mixer: Game, Chat, Media and Aux outputs and a Mic input, like a hardware mixer on the PC.

Works with any headset (or speakers): everything happens in PipeWire. A child
`pipewire -c` process runs one filter-chain per channel:

    app streams -> "Game" / "Chat" / "Media" / "Aux" (virtual outputs) -> EQ -> volume -> the output device
    microphone  -> EQ -> volume -> "Mic" (virtual input that apps record from)

While the mixer is on, Game is the default output and Mic the default input, so anything
you haven't sorted lands in Game. Moving an app to another channel is remembered by the
app's name: the next time it plays, Gearshift sends it to the same channel (PipeWire's
`target.object` metadata, which WirePlumber follows, the same thing pavucontrol does).

Volume and EQ change live (pw-cli set-param on the filter graph's controls), without a
gap in the sound. The Arctis Nova Pro's ChatMix dial, when the mixer is on, balances the
Game and Chat channels on top of their own volumes.

When the mixer stops (switched off, the service exiting), the previous default output and
input come back and apps fall back to them.
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import tempfile
import time

from .softeq import BANDS, DB, Q, clamp, default_sink, node_id

log = logging.getLogger(__name__)

OUTPUTS = ("game", "chat", "media", "aux")
CHANNELS = OUTPUTS + ("mic",)
LABELS = {"game": "Game", "chat": "Chat", "media": "Media", "aux": "Aux", "mic": "Mic"}
TOOLS = ("pipewire", "pw-dump", "pw-cli", "pw-metadata")
PREFIX = "gearshift_mix_"
# apps whose process name says nothing (Wine/Proton, interpreters): go by their app name
GENERIC_BINARIES = {"wine", "wine64", "wine-preloader", "wine64-preloader", "wineserver", "python", "python3",
                    "java", "electron", "node", "pw-play", "pw-cat", "paplay", "aplay", "ffplay", "mpv"}

def node_name(channel: str) -> str:
    return PREFIX + channel


def ours(name) -> bool:
    return str(name or "").startswith(PREFIX)


def usable(name) -> bool:
    """A device the mixer may play into or record from: not one of Gearshift's own
    in-between outputs (the software EQ is fine: it plays into the headset)."""
    name = str(name or "")
    return bool(name) and (not name.startswith("gearshift_") or name.startswith("gearshift_eq_"))


def gain(volume, mute=False, factor: float = 1.0) -> float:
    """Slider position (0..100) to a linear gain. Cubic, like pactl's percent, so half way
    sounds like half as loud."""
    if mute:
        return 0.0
    v = max(0, min(100, int(volume if volume is not None else 100))) / 100
    return round(v ** 3 * factor, 5)


def channel_settings(cfg: dict, channel: str) -> dict:
    c = dict((cfg.get("channels") or {}).get(channel) or {})
    c.setdefault("volume", 100)
    c.setdefault("mute", False)
    c.setdefault("eq", None)
    return c


def _graph(gains, vol: float, indent: str) -> tuple[str, str]:
    gains = clamp(gains)
    nodes = []
    for i, hz in enumerate(BANDS):
        lbl = "bq_lowshelf" if i == 0 else "bq_highshelf" if i == len(BANDS) - 1 else "bq_peaking"
        q = Q if lbl == "bq_peaking" else 0.7
        nodes.append(f'{{ type = builtin name = b{i} label = {lbl} '
                     f'control = {{ "Freq" = {float(hz)} "Q" = {q} "Gain" = {float(gains[i])} }} }}')
    nodes.append(f'{{ type = builtin name = vol label = mixer control = {{ "Gain 1" = {float(vol)} }} }}')
    links = [f'{{ output = "b{i}:Out" input = "b{i + 1}:In" }}' for i in range(len(BANDS) - 1)]
    links.append(f'{{ output = "b{len(BANDS) - 1}:Out" input = "vol:In 1" }}')
    return ("\n".join(indent + n for n in nodes), "\n".join(indent + x for x in links))


def _module(channel: str, target: str | None, gains, vol: float) -> str:
    nodes, links = _graph(gains, vol, " " * 20)
    name = node_name(channel)
    desc = LABELS[channel]
    target_prop = f'target.object = "{target}"' if target else ""
    if channel == "mic":
        streams = f"""            audio.channels = 1
            audio.position = [ MONO ]
            capture.props = {{
                node.name = "{name}.input"
                node.passive = true
                {target_prop}
            }}
            playback.props = {{
                node.name = "{name}"
                node.description = "Mic (Gearshift)"
                media.class = Audio/Source
            }}"""
    else:
        streams = f"""            audio.channels = 2
            audio.position = [ FL FR ]
            capture.props = {{
                node.name = "{name}"
                node.description = "{desc} (Gearshift)"
                media.class = Audio/Sink
            }}
            playback.props = {{
                node.name = "{name}.output"
                node.passive = true
                stream.dont-remix = true
                {target_prop}
            }}"""
    return f"""    {{ name = libpipewire-module-filter-chain
        args = {{
            node.description = "{desc} (Gearshift)"
            media.name = "{desc} (Gearshift)"
            filter.graph = {{
                nodes = [
{nodes}
                ]
                links = [
{links}
                ]
                inputs = [ "b0:In" ]
                outputs = [ "vol:Out" ]
            }}
{streams}
        }}
    }}"""


def config(output: str | None, mic: str | None, state: dict) -> str:
    """A complete `pipewire -c` file with every channel. state: channel -> (gains, gain)."""
    mods = "\n".join(_module(ch, mic if ch == "mic" else output, *state[ch]) for ch in CHANNELS)
    return f"""# written by gearshiftd: the mixer (Game, Chat, Media, Aux, Mic)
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
{mods}
]
"""


def props_param(gains, vol: float) -> str:
    """pw-cli set-param Props value for every control of one channel."""
    pairs = " ".join(f'"b{i}:Gain" {g}' for i, g in enumerate(clamp(gains)))
    return f'{{ params = [ {pairs} "vol:Gain 1" {vol} ] }}'


# ---------------------------------------------------------------- reading pw-dump

def _props(o: dict) -> dict:
    return o.get("info", {}).get("props", {}) or {}


def _nodes(dump: list):
    return (o for o in dump if o.get("type", "").endswith(":Node"))


def default_source(dump: list) -> str | None:
    for o in dump:
        if o.get("type", "").endswith(":Metadata") and o.get("props", {}).get("metadata.name") == "default":
            for m in o.get("metadata") or []:
                if m.get("key") == "default.audio.source":
                    v = m.get("value")
                    return (v or {}).get("name") if isinstance(v, dict) else None
    return None


def devices(dump: list, media_class: str) -> list[dict]:
    """Outputs (Audio/Sink) or inputs (Audio/Source) the mixer can use: not its own."""
    out = []
    for o in _nodes(dump):
        p = _props(o)
        if p.get("media.class") == media_class and usable(p.get("node.name")):
            if media_class == "Audio/Source" and str(p.get("node.name", "")).endswith(".monitor"):
                continue
            out.append({"name": p.get("node.name"),
                        "description": p.get("node.description") or p.get("node.nick") or p.get("node.name")})
    return out


def app_key(p: dict) -> str:
    """What a stream is remembered by: its program, or its app name for Wine and the like."""
    binary = str(p.get("application.process.binary") or "").strip()
    name = str(p.get("application.name") or "").strip()
    if binary and binary.lower() not in GENERIC_BINARIES and not binary.lower().endswith(".exe"):
        return binary.lower()
    return (name or binary or str(p.get("node.name") or "unknown")).lower()


def app_label(p: dict) -> str:
    return str(p.get("application.name") or p.get("application.process.binary") or p.get("node.name") or "?")


def streams(dump: list) -> list[dict]:
    """Apps playing sound, and which channel each one plays into (None: not the mixer)."""
    channel_of = {}
    for o in _nodes(dump):
        n = _props(o).get("node.name")
        if ours(n) and n[len(PREFIX):] in OUTPUTS:
            channel_of[o["id"]] = n[len(PREFIX):]
    names = {o["id"]: _props(o).get("node.description") or _props(o).get("node.name") for o in _nodes(dump)}
    linked: dict[int, int] = {}
    for o in dump:
        if o.get("type", "").endswith(":Link"):
            i = o.get("info", {})
            linked.setdefault(i.get("output-node-id"), i.get("input-node-id"))
    out = []
    for o in _nodes(dump):
        p = _props(o)
        if p.get("media.class") != "Stream/Output/Audio" or ours(p.get("node.name")) \
                or str(p.get("node.name", "")).startswith("gearshift_"):
            continue
        dest = linked.get(o["id"])
        out.append({"id": o["id"], "serial": p.get("object.serial", o["id"]), "app": app_key(p),
                    "label": app_label(p), "media": p.get("media.name") or "",
                    "icon": p.get("application.icon-name") or "",
                    "channel": channel_of.get(dest), "device": None if dest in channel_of else names.get(dest)})
    return out


# ---------------------------------------------------------------- the mixer


class Mixer:
    def __init__(self, run=subprocess.run, popen=subprocess.Popen, which=shutil.which):
        self.run, self.popen = run, popen
        self.available = all(which(t) for t in TOOLS)
        self.proc = None
        self.path = None
        self.target = (None, None)           # (output, mic) the process plays into
        self.output = None                   # the output device actually used
        self.applied: dict[str, tuple] = {}  # channel -> (gains, gain) last set
        self.nodes: dict[str, int] = {}      # channel -> PipeWire node id
        self.prev_sink = None                # default output/input before the mixer took them
        self.prev_source = None
        self.dial: tuple[int, int] | None = None     # ChatMix (game, chat) while a dial drives it
        self.routed: dict[int, str] = {}     # stream id -> channel we sent it to
        self._dump: tuple[float, list] = (0.0, [])

    @property
    def running(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    # ------------------------------------------------------------ pipewire
    def dump(self, max_age: float = 0.0) -> list:
        t, d = self._dump
        if max_age and time.monotonic() - t < max_age:
            return d
        try:
            r = self.run(["pw-dump"], capture_output=True, text=True, timeout=5)
            d = json.loads(r.stdout or "[]")
        except (OSError, ValueError, subprocess.SubprocessError) as e:
            log.debug("pw-dump: %s", e)
            d = []
        self._dump = (time.monotonic(), d)
        return d

    def _set_default(self, key: str, name: str) -> None:
        self.run(["pw-metadata", "-n", "default", "0", key, json.dumps({"name": name}), "Spa:String:JSON"],
                 capture_output=True, timeout=5)

    def _move(self, stream: dict, channel: str | None) -> None:
        """Send a stream to a channel (None: let it go back to the default output)."""
        if channel is None:
            self.run(["pw-metadata", "-d", str(stream["id"]), "target.object"], capture_output=True, timeout=5)
            self.run(["pw-metadata", "-d", str(stream["id"]), "target.node"], capture_output=True, timeout=5)
            return
        serial = self._serial(channel)
        if serial is None:
            return
        # pipewire-pulse (pavucontrol) does the same: the target's serial, as an Id
        self.run(["pw-metadata", str(stream["id"]), "target.object", str(serial), "Spa:Id"],
                 capture_output=True, timeout=5)

    def _serial(self, channel: str):
        for o in _nodes(self._dump[1]):
            if _props(o).get("node.name") == node_name(channel):
                return _props(o).get("object.serial", o["id"])
        return None

    # ------------------------------------------------------------ control
    def wanted(self, cfg: dict) -> dict:
        """channel -> (gains, gain) from the settings and the dial."""
        out = {}
        for ch in CHANNELS:
            c = channel_settings(cfg, ch)
            factor = 1.0
            if self.dial and ch in ("game", "chat"):
                factor = gain(self.dial[0] if ch == "game" else self.dial[1])
            out[ch] = (clamp(c["eq"]), gain(c["volume"], c["mute"], factor))
        return out

    def apply(self, cfg: dict) -> None:
        """Bring the mixer in line with its settings: start, stop, change live."""
        cfg = cfg or {}
        if not cfg.get("enabled") or not self.available:
            self.stop()
            return
        dump = self.dump()
        output = cfg.get("output") or self._fallback(dump, "Audio/Sink")
        mic = cfg.get("mic") or self._fallback(dump, "Audio/Source")
        want = self.wanted(cfg)
        if not self.running or self.target != (output, mic):
            self._start(output, mic, want, dump)
        else:
            self._update(want)
        self.route(cfg.get("apps") or {})

    def _fallback(self, dump: list, media_class: str) -> str | None:
        """The device to use when none is picked: the default one from before the mixer."""
        sink = media_class == "Audio/Sink"
        prev = self.prev_sink if sink else self.prev_source
        names = {d["name"] for d in devices(dump, media_class)}
        if prev in names:
            return prev
        cur = default_sink(dump) if sink else default_source(dump)
        if cur in names:
            return cur
        return next(iter(sorted(names)), None)

    def _start(self, output, mic, want: dict, dump: list) -> None:
        restart = self.running
        if restart:
            # apps in the channels lose them for a moment: send them back afterwards
            self.routed = {s["id"]: ch for s, ch in ((s, self.routed.get(s["id"], "new")) for s in streams(dump))
                           if not s["channel"] and ch != "new"}
            self._kill()
        if self.prev_sink is None:
            cur = default_sink(dump)
            self.prev_sink = cur if usable(cur) else None
        if self.prev_source is None:
            cur = default_source(dump)
            self.prev_source = cur if usable(cur) else None
        fd, path = tempfile.mkstemp(prefix="gearshift-mixer-", suffix=".conf",
                                    dir=os.environ.get("XDG_RUNTIME_DIR") or None)
        with os.fdopen(fd, "w") as f:
            f.write(config(output, mic, want))
        self.path = path
        self.proc = self.popen(["pipewire", "-c", path], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        self.target, self.output = (output, mic), output
        self.applied = dict(want)
        self.nodes = {}
        log.info("mixer %s (output %s, mic %s)", "restarted" if restart else "started", output, mic)
        dump = self._wait_for([node_name(ch) for ch in CHANNELS])
        self._find_nodes(dump)
        if not ours(default_sink(dump)):
            self._set_default("default.configured.audio.sink", node_name("game"))
        if not ours(default_source(dump)):
            self._set_default("default.configured.audio.source", node_name("mic"))

    def _wait_for(self, names, timeout: float = 3.0) -> list:
        end = time.monotonic() + timeout
        while True:
            dump = self.dump()
            if all(node_id(dump, n) is not None for n in names) or time.monotonic() > end:
                return dump
            time.sleep(0.1)

    def _find_nodes(self, dump) -> None:
        for ch in CHANNELS:
            nid = node_id(dump, node_name(ch))
            if nid is not None:
                self.nodes[ch] = nid

    def _update(self, want: dict) -> None:
        for ch, w in want.items():
            if self.applied.get(ch) == w:
                continue
            if ch not in self.nodes:
                self._find_nodes(self.dump())
            nid = self.nodes.get(ch)
            if nid is None:
                continue
            r = self.run(["pw-cli", "set-param", str(nid), "Props", props_param(*w)],
                         capture_output=True, timeout=5)
            if r.returncode:
                log.warning("mixer: changing %s failed: %s", ch, (r.stderr or "").strip())
                self.nodes.pop(ch, None)
                continue
            self.applied[ch] = w

    def set_dial(self, cfg: dict, game: int | None, chat: int | None = None) -> None:
        """The ChatMix dial moved (game None: no dial any more)."""
        self.dial = None if game is None else (game, chat)
        if self.running:
            self._update(self.wanted(cfg or {}))

    def route(self, apps: dict, dump: list | None = None) -> None:
        """Send apps to the channel remembered for them. A stream is only moved when it
        first shows up or its app's channel changes, so a move made elsewhere (pavucontrol)
        isn't fought over."""
        if not self.running:
            return
        dump = dump if dump is not None else self.dump()
        live = streams(dump)
        ids = {s["id"] for s in live}
        self.routed = {i: ch for i, ch in self.routed.items() if i in ids}
        for s in live:
            want = apps.get(s["app"])
            want = want if want in OUTPUTS else None
            before = self.routed.get(s["id"], "new")
            if before == want:
                continue
            if want is None:
                if before != "new":                 # forgotten: back to the default (Game)
                    self._move(s, None)
            elif s["channel"] != want:
                self._move(s, want)
            self.routed[s["id"]] = want

    def status(self, cfg: dict) -> dict:
        dump = self.dump(max_age=0.5)
        return {"available": self.available, "running": self.running,
                "output": self.target[0] if self.running else None,
                "mic": self.target[1] if self.running else None,
                "outputs": devices(dump, "Audio/Sink"), "inputs": devices(dump, "Audio/Source"),
                "streams": streams(dump) if self.running else [],
                "dial": {"game": self.dial[0], "chat": self.dial[1]} if self.dial else None}

    # ------------------------------------------------------------ stop
    def _kill(self) -> None:
        proc, self.proc = self.proc, None
        if proc and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
        if self.path:
            try:
                os.unlink(self.path)
            except OSError:
                pass
            self.path = None

    def stop(self) -> None:
        if self.proc is None:
            return
        try:
            dump = self.dump()
            for s in streams(dump):
                if s["id"] in self.routed and s["channel"]:     # not if moved elsewhere since
                    self._move(s, None)
            if ours(default_sink(dump)) and self.prev_sink:
                self._set_default("default.configured.audio.sink", self.prev_sink)
            if ours(default_source(dump)) and self.prev_source:
                self._set_default("default.configured.audio.source", self.prev_source)
        except (OSError, subprocess.SubprocessError):
            pass
        self._kill()
        self.prev_sink = self.prev_source = None
        self.target, self.output, self.nodes, self.routed, self.applied = (None, None), None, {}, {}, {}
        log.info("mixer stopped")

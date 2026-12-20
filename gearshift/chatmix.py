"""ChatMix: the Arctis Nova Pro's dial balances game against chat, mixed on the PC.

The Nova Pro Wireless gives Linux one audio output. Its ChatMix dial doesn't mix anything
itself: once ChatMix is switched on, it only reports where it stands (game 0..100,
chat 0..100) and the software does the mixing. Gearshift does that with two PipeWire
outputs, "Game" and "Chat", each a pw-loopback into the headset. Turning the dial sets
their volumes. Play games and music to Game (Gearshift makes it the default output if the
headset was) and pick Chat as the output in Discord, TeamSpeak and the like.

When ChatMix stops (switched off, a profile without it, the service exiting), the outputs
go away and the headset is the default output again.

With the mixer (mixer.py) on, these outputs aren't used: the dial balances the mixer's own
Game and Chat channels instead (Daemon._apply_chatmix).
"""
from __future__ import annotations

import logging
import re
import shutil
import subprocess

from .softeq import default_sink, node_id

log = logging.getLogger(__name__)

TOOLS = ("pw-loopback", "pw-dump", "pw-cli", "pw-metadata")
CHANNELS = ("game", "chat")
LABELS = {"game": "Game", "chat": "Chat"}


def node_name(uid: str, channel: str) -> str:
    return f"gearshift_{channel}_" + re.sub(r"[^A-Za-z0-9]", "_", uid)


def volume(percent: int) -> float:
    """Dial position (0..100) to a PipeWire channel volume. Cubic, like pactl's percent,
    so the middle of the dial sounds like half as loud, not nearly full."""
    return round((max(0, min(100, percent)) / 100) ** 3, 4)


def loopback_cmd(uid: str, channel: str, description: str, target: str) -> list[str]:
    name = node_name(uid, channel)
    desc = f"{LABELS[channel]} ({description})".replace('"', "'")
    return ["pw-loopback", "-n", name, "-m", "[ FL FR ]",
            "--capture-props", f'media.class=Audio/Sink node.name={name} node.description="{desc}"',
            "--playback-props", f"node.name={name}.output target.object={target} "
                                "node.passive=true node.dont-reconnect=true stream.dont-remix=true"]


class ChatMix:
    def __init__(self, run=subprocess.run, popen=subprocess.Popen, which=shutil.which):
        self.run, self.popen = run, popen
        self.available = all(which(t) for t in TOOLS)
        self.running: dict[str, dict] = {}    # uid -> {procs, target, mix}
        self.made_default: set[str] = set()

    def dump(self) -> list:
        import json
        try:
            r = self.run(["pw-dump"], capture_output=True, text=True, timeout=5)
            return json.loads(r.stdout or "[]")
        except (OSError, ValueError, subprocess.SubprocessError) as e:
            log.debug("pw-dump: %s", e)
            return []

    def _set_default(self, name: str) -> None:
        import json
        self.run(["pw-metadata", "-n", "default", "0", "default.configured.audio.sink",
                  json.dumps({"name": name}), "Spa:String:JSON"], capture_output=True, timeout=5)

    def start(self, uid: str, description: str, target: str | None, mix=None) -> bool:
        """Make the Game and Chat outputs (once). mix: the dial's (game, chat) now."""
        if not target or not self.available:
            return False
        cur = self.running.get(uid)
        if cur and cur["target"] == target and all(p.poll() is None for p in cur["procs"].values()):
            return True
        if cur:
            self.stop(uid, restore_default=False)
        procs = {ch: self.popen(loopback_cmd(uid, ch, description, target),
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) for ch in CHANNELS}
        self.running[uid] = {"procs": procs, "target": target, "mix": None}
        log.info("%s: ChatMix started (outputs %s)", description,
                 ", ".join(node_name(uid, ch) for ch in CHANNELS))
        dump = self._wait_for(node_name(uid, "game"))
        if uid not in self.made_default and default_sink(dump) == target:
            self._set_default(node_name(uid, "game"))
            self.made_default.add(uid)
        if mix:
            self.set_mix(uid, *mix, dump=dump)
        return True

    def _wait_for(self, name: str, timeout: float = 2.0) -> list:
        import time
        end = time.monotonic() + timeout
        while True:
            dump = self.dump()
            if node_id(dump, name) is not None or time.monotonic() > end:
                return dump
            time.sleep(0.1)

    def set_mix(self, uid: str, game: int, chat: int, dump=None) -> None:
        """The dial moved: set both outputs' volumes."""
        cur = self.running.get(uid)
        if not cur or cur["mix"] == (game, chat):
            return
        nodes = cur.setdefault("nodes", {})
        if len(nodes) < len(CHANNELS):          # pw-dump is slow: look the ids up once
            dump = dump if dump is not None else self.dump()
            for ch in CHANNELS:
                if node_id(dump, node_name(uid, ch)) is not None:
                    nodes[ch] = node_id(dump, node_name(uid, ch))
        for ch, pct in (("game", game), ("chat", chat)):
            node = nodes.get(ch)
            if node is None:
                continue
            v = volume(pct)
            self.run(["pw-cli", "set-param", str(node), "Props", f"{{ channelVolumes = [ {v} {v} ] }}"],
                     capture_output=True, timeout=5)
        cur["mix"] = (game, chat)

    def stop(self, uid: str, restore_default: bool = True) -> None:
        cur = self.running.pop(uid, None)
        if not cur:
            return
        if restore_default and uid in self.made_default:
            self.made_default.discard(uid)
            try:
                if default_sink(self.dump()) in {node_name(uid, ch) for ch in CHANNELS}:
                    self._set_default(cur["target"])
            except (OSError, subprocess.SubprocessError):
                pass
        for proc in cur["procs"].values():
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()
        log.info("ChatMix stopped for %s", uid)

    def stop_all(self) -> None:
        for uid in list(self.running):
            self.stop(uid)

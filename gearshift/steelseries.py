"""SteelSeries headsets: the second device backend, next to HID++.

Supported: the Arctis Nova Pro Wireless base station (and the Nova Pro Wireless X).
It speaks a simple vendor protocol on USB interface 4: 64-byte reports, 0x06 + command
to the base station, answers and events come back as 0x06 + command (answer to a query)
or 0x07 + command (pushed by the base station: dial turned, battery changed ...).

What Gearshift does with it: battery of the headset and of the spare battery in the base
station, sidetone (4 steps), noise cancelling / transparency, auto power-off, the base
station's 10-band equalizer, and the ChatMix dial (see chatmix.py).

The protocol is not documented by SteelSeries. These notes come from other open-source
projects, with thanks:
  * HeadsetControl, https://github.com/Sapd/HeadsetControl (GPL-3.0)
  * arctis-sound-manager, https://pypi.org/project/arctis-sound-manager/ (GPL-3.0)
  * nova-chatmix-linux, https://github.com/Dymstro/nova-chatmix-linux (0BSD)

Like the HID++ side: probing only asks (queries 0x20 and 0xB0), it never changes a setting.
Gearshift doesn't send the "save" command (0x09) either, so nothing it sets is written to
the base station's memory: values it changed go back when the service stops.
"""
from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass

from .hidpp.transport import HidrawInfo, HidrawTransport, enumerate_hidraw

log = logging.getLogger(__name__)

VID = 0x1038
NOVA_PRO = {0x12E0: "Arctis Nova Pro Wireless",
            0x12E5: "Arctis Nova Pro Wireless X",
            0x225D: "Arctis Nova Pro Wireless X"}
INTERFACE = 4
TX, RX = 0x06, 0x07          # to the base station / pushed by it
LENGTH = 64
GAP = 0.05                   # the base station wants ~50 ms between commands

# queries (answered with 0x06 + the same command)
Q_AUDIO = 0x20               # equalizer, sidetone, ChatMix ...
Q_WIRELESS = 0xB0            # battery, power, noise cancelling, auto-off ...
# settings
C_EQ_PRESET = 0x2E           # 0 flat, 1 bass boost, 2 focus, 3 smiley, 4 custom, then game presets
C_EQ = 0x33                  # the custom preset's 10 gains
C_SIDETONE = 0x39            # 0 off, 1 low, 2 medium, 3 high
C_CHATMIX = 0x49             # 1: the dial sends ChatMix (0x45) events instead of changing volume
C_SONAR = 0x8D               # "Sonar is running": GG sends it together with 0x49
C_TRANSPARENCY = 0xB9        # transparency level 1..10
C_ANC = 0xBD                 # 0 off, 1 transparency, 2 noise cancelling
C_AUTO_OFF = 0xC1            # index into AUTO_OFF_MINUTES
# events (0x07 + ...)
E_CHATMIX = 0x45             # game, chat: 0..100 each
E_BATTERY = 0xB7             # headset level, spare level, power state
E_ANC = 0xBD
E_TRANSPARENCY = 0xB9

# offsets in the answers (byte 0 is the report id)
A_EQ_PRESET, A_EQ_BANDS, A_SIDETONE, A_MIX_GAME, A_MIX_CHAT = 6, 7, 18, 20, 21
W_HEADSET, W_SPARE, W_TRANSPARENCY, W_ANC, W_AUTO_OFF, W_POWER = 6, 7, 8, 10, 12, 15

POWER_OFF, POWER_CABLE, POWER_ON = 0x01, 0x02, 0x08
ANC_MODES = {"off": 0, "transparency": 1, "on": 2}
AUTO_OFF_MINUTES = [0, 1, 5, 10, 15, 30, 60]
EQ_BANDS = [32, 64, 125, 250, 500, 1000, 2000, 4000, 8000, 16000]
EQ_DB = 10                   # +-10 dB, sent as 20 + 2 * dB
EQ_CUSTOM = 4
SIDETONE_STEPS = 4


def battery_percent(level: int) -> int:
    """The base station reports 0..8 (nine steps), not a percentage."""
    return max(0, min(100, round(level * 100 / 8)))


def sidetone_step(percent: int) -> int:
    """Gearshift's 0..100 % onto the headset's off/low/medium/high."""
    return max(0, min(SIDETONE_STEPS - 1, round(percent * (SIDETONE_STEPS - 1) / 100)))


def sidetone_percent(step: int) -> int:
    return round(min(step, SIDETONE_STEPS - 1) * 100 / (SIDETONE_STEPS - 1))


def auto_off_index(minutes: int) -> int:
    """The supported timer closest to `minutes` (0 = never)."""
    if minutes <= 0:
        return 0
    return min(range(1, len(AUTO_OFF_MINUTES)), key=lambda i: abs(AUTO_OFF_MINUTES[i] - minutes))


def eq_byte(db: float) -> int:
    return int(round(20 + 2 * max(-EQ_DB, min(EQ_DB, float(db)))))


def eq_db(b: int) -> float:
    v = (b - 20) / 2
    return int(v) if v == int(v) else v


@dataclass
class Battery:
    percent: int | None
    charging: bool
    full: bool = False
    spare: int | None = None          # the second battery, charging in the base station


class NovaProWireless:
    """One base station. `t` is its hidraw transport (interface 4)."""
    kind = "headset"

    def __init__(self, t, info: HidrawInfo):
        self.t = t
        self.info = info
        self.uid = f"ss-{info.pid:04x}"
        self.name = NOVA_PRO.get(info.pid, "Arctis Nova Pro Wireless")
        self.online = False                  # the headset itself (the base can be on alone)
        self.battery: Battery | None = None
        self.mix: tuple[int, int] | None = None     # last ChatMix dial position (game, chat)
        self.on_event = None                 # fn(dev, kind, value), set by the daemon
        self._last = 0.0
        self._io = threading.Lock()
        t.add_listener(self._on_packet)

    # ------------------------------------------------------------ io
    def _packet(self, *payload: int) -> bytes:
        return bytes([TX, *payload]).ljust(LENGTH, b"\0")

    def _pace(self) -> None:
        wait = self._last + GAP - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        self._last = time.monotonic()

    def send(self, *payload: int) -> None:
        with self._io:
            self._pace()
            self.t.write(self._packet(*payload))

    def query(self, cmd: int, timeout: float = 1.0) -> bytes:
        with self._io:
            self._pace()
            r = self.t.request(self._packet(cmd), lambda p: len(p) > 2 and p[0] == TX and p[1] == cmd, timeout)
        if r is None:
            raise TimeoutError(f"no answer to 0x{cmd:02X}")
        return r

    # ------------------------------------------------------------ reading
    def refresh(self) -> Battery | None:
        """Ask for battery and power state. None while the headset is off."""
        w = self.query(Q_WIRELESS)
        self.online = w[W_POWER] != POWER_OFF
        if not self.online:
            self.battery = None
            return None
        self.battery = Battery(battery_percent(w[W_HEADSET]), w[W_POWER] == POWER_CABLE,
                               spare=battery_percent(w[W_SPARE]))
        self.battery.full = self.battery.charging and w[W_HEADSET] >= 8
        return self.battery

    def get_sidetone(self) -> int:
        return sidetone_percent(self.query(Q_AUDIO)[A_SIDETONE])

    def get_eq(self) -> dict:
        """The selected preset and the custom preset's gains: both, so both can go back."""
        a = self.query(Q_AUDIO)
        return {"preset": a[A_EQ_PRESET], "gains": [eq_db(b) for b in a[A_EQ_BANDS:A_EQ_BANDS + 10]]}

    def get_anc(self) -> str:
        v = self.query(Q_WIRELESS)[W_ANC]
        return next((k for k, n in ANC_MODES.items() if n == v), "off")

    def get_transparency(self) -> int:
        return max(1, min(10, self.query(Q_WIRELESS)[W_TRANSPARENCY]))

    def get_auto_off(self) -> int:
        i = self.query(Q_WIRELESS)[W_AUTO_OFF]
        return AUTO_OFF_MINUTES[i] if i < len(AUTO_OFF_MINUTES) else 0

    def get_mix(self) -> tuple[int, int]:
        a = self.query(Q_AUDIO)
        return a[A_MIX_GAME], a[A_MIX_CHAT]

    # ------------------------------------------------------------ writing
    def set_sidetone(self, percent: int) -> None:
        self.send(C_SIDETONE, sidetone_step(int(percent)))

    def set_eq(self, value) -> None:
        """value: a list of gains (dB) for the custom preset, or what get_eq() returned."""
        if isinstance(value, dict):
            gains, preset = value.get("gains") or [0] * 10, int(value.get("preset", EQ_CUSTOM))
        else:
            gains, preset = value, EQ_CUSTOM
        gains = (list(gains) + [0] * 10)[:10]
        self.send(C_EQ_PRESET, EQ_CUSTOM)
        self.send(C_EQ, *[eq_byte(g) for g in gains])
        if preset != EQ_CUSTOM:
            self.send(C_EQ_PRESET, preset)

    def set_anc(self, mode: str) -> None:
        self.send(C_ANC, ANC_MODES.get(mode, 0))

    def set_transparency(self, level: int) -> None:
        self.send(C_TRANSPARENCY, max(1, min(10, int(level))))

    def set_auto_off(self, minutes: int) -> None:
        self.send(C_AUTO_OFF, auto_off_index(int(minutes)))

    def set_chatmix(self, on: bool) -> None:
        """On: the dial sends its position (event 0x45) and the PC mixes game and chat.
        Off: the dial is a plain volume knob again."""
        if on:
            self.send(C_SONAR, 1)
            self.send(C_CHATMIX, 1)
        else:
            self.send(C_CHATMIX, 0)
            self.send(C_SONAR, 0)

    def ops(self) -> dict:
        """setting name -> (read, write), like the daemon's HID++ headsets."""
        return {"sidetone": (self.get_sidetone, self.set_sidetone),
                "eq": (self.get_eq, self.set_eq),
                "anc": (self.get_anc, self.set_anc),
                "transparency": (self.get_transparency, self.set_transparency),
                "auto_off": (self.get_auto_off, self.set_auto_off)}

    # ------------------------------------------------------------ events
    def _on_packet(self, pkt: bytes) -> None:
        if len(pkt) < 3 or pkt[0] != RX:
            return
        cmd = pkt[1]
        if cmd == E_CHATMIX:
            self.mix = (pkt[2], pkt[3])
            self._emit("chatmix", self.mix)
        elif cmd == E_BATTERY:
            power = pkt[4] if len(pkt) > 4 else POWER_ON
            self.online = power != POWER_OFF
            self.battery = None if not self.online else Battery(
                battery_percent(pkt[2]), power == POWER_CABLE, spare=battery_percent(pkt[3]))
            if self.battery:
                self.battery.full = self.battery.charging and pkt[2] >= 8
            self._emit("battery", self.battery)
        elif cmd in (E_ANC, E_TRANSPARENCY):
            log.debug("%s: %s changed on the headset: %d", self.name,
                      "noise cancelling" if cmd == E_ANC else "transparency", pkt[2])

    def _emit(self, kind: str, value) -> None:
        if self.on_event:
            try:
                self.on_event(self, kind, value)
            except Exception:
                log.exception("%s: %s event", self.name, kind)

    # ------------------------------------------------------------ for the GUI
    def caps_dict(self) -> dict:
        return {
            "uid": self.uid, "name": self.name, "kind": "headset", "vendor": "steelseries",
            "model": {"ids": [], "ext": 0}, "wireless": True, "features": [],
            "dpi": None, "report_rates": [], "zones": [], "gkeys": 0, "mkeys": 0, "mr_key": False,
            "perkey": [], "button_names": [], "spy_buttons": [], "buttons": False,
            "audio": {"sidetone": True, "sidetone_steps": SIDETONE_STEPS, "auto_off": True,
                      "auto_off_choices": AUTO_OFF_MINUTES, "anc": True, "chatmix": True,
                      "eq": {"bands": EQ_BANDS, "min": -EQ_DB, "max": EQ_DB}},
            "chatmix": {"game": self.mix[0], "chat": self.mix[1]} if self.mix else None,
        }


class SteelSeriesManager:
    """Finds SteelSeries base stations; like hidpp.manager.DeviceManager, much smaller."""

    def __init__(self, enumerate=None, transport=None):
        self._enumerate = enumerate or (lambda: enumerate_hidraw(VID))
        self._transport = transport or (lambda path: HidrawTransport(path, report_ids=(TX, RX)))
        self.devices: dict[str, NovaProWireless] = {}
        self.on_event = None

    def candidates(self) -> list[HidrawInfo]:
        return [i for i in self._enumerate() if i.pid in NOVA_PRO and i.interface == INTERFACE]

    def scan(self) -> tuple[list[NovaProWireless], list[NovaProWireless]]:
        """Returns (new devices, devices that are gone)."""
        found = {i.path: i for i in self.candidates()}
        gone = [d for d in self.devices.values() if d.info.path not in found or d.t.closed]
        for d in gone:
            log.info("device gone: %s", d.name)
            del self.devices[d.uid]
            if not d.t.closed:
                d.t.close()
        new = []
        known = {d.info.path for d in self.devices.values()}
        for path, info in found.items():
            if path in known:
                continue
            try:
                t = self._transport(path)
            except PermissionError:
                log.warning("no permission for %s - is the udev rule installed?", path)
                continue
            except OSError as e:
                log.warning("cannot open %s: %s", path, e)
                continue
            d = NovaProWireless(t, info)
            d.on_event = self.on_event
            try:
                d.refresh()             # read only: battery and whether the headset is on
            except (TimeoutError, OSError) as e:
                log.warning("%s: no answer yet (%s)", d.name, e)
            self.devices[d.uid] = d
            new.append(d)
        return new, gone

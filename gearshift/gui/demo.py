"""Fake daemon for `gearshift --demo` and screenshots."""
import copy

from ..config import DEFAULT_CONFIG
from ..hidpp.features import PERKEY_NAMES

MOUSE = {
    "uid": "c547:01", "name": "G502 X PLUS", "kind": "mouse", "wireless": True,
    "features": [], "dpi": {"values": [], "min": 100, "max": 25600, "step": 50},
    "report_rates": [125, 250, 500, 1000],
    "zones": [{"index": 0, "location": "primary", "effects": ["off", "fixed", "cycle", "breathing"]},
              {"index": 1, "location": "logo", "effects": ["off", "fixed", "cycle", "breathing"]}],
    "battery": {"percent": 78, "charging": False, "full": False}, "dpi_index": 1, "gkeys": 0,
    "button_names": ["BTN_LEFT", "BTN_RIGHT", "BTN_MIDDLE", "BTN_SIDE", "BTN_EXTRA", "BTN_FORWARD", "BTN_BACK",
                     "BTN_TASK", "BTN_0", "BTN_0x118", "BTN_0x119"],
    "seen_buttons": ["BTN_FORWARD", "BTN_BACK"],
}
KEYBOARD = {
    "uid": "c33e:ff", "name": "G915 TKL", "kind": "keyboard", "wireless": False, "features": [], "dpi": None,
    "report_rates": [], "zones": [{"index": 0, "location": "primary", "effects": ["off", "fixed", "breathing"]},
                                  {"index": 1, "location": "logo", "effects": ["off", "fixed", "breathing"]}],
    "battery": {"percent": 41, "charging": True, "full": False}, "dpi_index": 0, "gkeys": 5, "mkeys": 3, "mr_key": True,
    "mbank": 1, "button_names": [],
    "perkey": [n for n in dict.fromkeys(PERKEY_NAMES.values()) if "_KP" not in n and n != "KEY_NUMLOCK"],
}
HEADSET = {
    "uid": "sn-0ab57330", "name": "G733", "kind": "headset", "wireless": True, "features": [], "dpi": None,
    "report_rates": [], "zones": [{"index": 0, "location": "primary", "effects": ["off", "fixed", "cycle", "breathing"]},
                                  {"index": 1, "location": "logo", "effects": ["off", "fixed", "cycle", "breathing"]}],
    "battery": {"percent": 63, "charging": False, "full": False},
    "dpi_index": 0, "gkeys": 0, "button_names": [],
    "audio": {"sidetone": True, "auto_off": True,
              "eq": {"bands": [32, 64, 125, 250, 500, 1000, 2000, 4000, 8000, 16000], "min": -12, "max": 12,
                     "software": True}},
}


class DemoClient:
    def __init__(self):
        self.config = copy.deepcopy(DEFAULT_CONFIG)
        self.config["profiles"]["Counter-Strike 2"] = {"apps": ["steam_app_730", "cs2"], "devices": {
            "c547:01": {"dpi_levels": [400, 800, 1600], "dpi_index": 0, "dpi_shift": 200,
                        "lighting": {"all": {"effect": "fixed", "color": "#FF3D5A", "period": 3000,
                                             "brightness": 100}},
                        "assignments": {"BTN_SIDE": {"type": "key", "keys": ["KEY_V"]},
                                        "BTN_FORWARD": {"type": "dpi_shift"}}},
            "c33e:ff": {"lighting": {"all": {"effect": "fixed", "color": "#FF3D5A", "period": 3000,
                                             "brightness": 100},
                                     "keys": {k: "#FFFFFF" for k in ("KEY_W", "KEY_A", "KEY_S", "KEY_D")}}}}}
        self.config["profiles"]["Blender"] = {"apps": ["blender"], "devices": {}}
        self.config["macros"] = {"Quick build": {"mode": "once", "steps": [{"tap": "KEY_Q"}, {"delay": 30},
                                                                            {"tap": "KEY_E"}]}}
        self.status = {"profile": "Desktop", "locked": None, "window": {"class": "kitty", "title": "zsh"},
                       "devices": [MOUSE, KEYBOARD, HEADSET], "remap": True,
                       "app_detection": "kwin", "errors": []}

    press = {"seq": 0, "uid": None, "name": None}

    def fake_press(self, uid, name):
        self.press = {"seq": self.press["seq"] + 1, "uid": uid, "name": name}

    def call(self, cmd, **a):
        if cmd == "status":
            st = copy.deepcopy(self.status)
            st["locked"] = self.config.get("locked_profile")
            return st
        if cmd == "get_config":
            return copy.deepcopy(self.config)
        if cmd == "set_config":
            self.config = copy.deepcopy(a["config"])
            return {"ok": True}
        if cmd == "list_windows":
            return {"windows": [{"class": "kitty", "title": "zsh"},
                                {"class": "cs2", "title": "Counter-Strike 2"},
                                {"class": "firefox", "title": "Mozilla Firefox"}]}
        if cmd == "poll_button":
            return self.press
        if cmd == "record_start":
            return {"ok": False, "reason": "demo mode, no real keyboards"}
        if cmd == "reset_device":
            self.config["profiles"].get(a.get("profile"), {}).get("devices", {}).pop(a["uid"], None)
            for d in self.status["devices"]:
                if d["uid"] == a["uid"]:
                    d["seen_buttons"] = []
            return {"ok": True}
        return {"ok": True}

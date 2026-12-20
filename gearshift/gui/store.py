"""GUI state: daemon status + editable config, saved back with a short debounce."""
from __future__ import annotations

import copy

from PySide6.QtCore import QObject, QTimer, Signal

from ..config import DEFAULT_DEVICE


class Store(QObject):
    status_changed = Signal()
    config_changed = Signal()
    offline_changed = Signal(bool)

    def __init__(self, client):
        super().__init__()
        self.client = client
        self.status: dict = {"devices": [], "profile": "Desktop"}
        self.config: dict = {"profiles": {"Desktop": {"apps": [], "devices": {}}},
                             "default_profile": "Desktop", "macros": {}}
        self.edit_profile: str | None = None      # None = follow the active profile
        self.offline = None
        self._save = QTimer(self, singleShot=True, interval=250)
        self._save.timeout.connect(self._flush)
        self._poll = QTimer(self, interval=2000)
        self._poll.timeout.connect(self.refresh_status)

    def start(self):
        self.reload_config()
        self.refresh_status()
        self._poll.start()

    def _set_offline(self, off: bool):
        if off != self.offline:
            self.offline = off
            self.offline_changed.emit(off)

    def refresh_status(self):
        try:
            st = self.client.call("status")
        except Exception:
            self._set_offline(True)
            return
        was_offline = self.offline
        self._set_offline(False)
        if was_offline:
            self.reload_config()
        if st != self.status:
            self.status = st
            self.status_changed.emit()

    def reload_config(self):
        try:
            self.config = self.client.call("get_config")
        except Exception:
            self._set_offline(True)
            return
        self.config_changed.emit()

    # ------------------------------------------------------------------ edit helpers
    @property
    def profile(self) -> str:
        p = self.edit_profile or self.status.get("profile") or self.config.get("default_profile", "Desktop")
        return p if p in self.config["profiles"] else self.config.get("default_profile", "Desktop")

    def device(self, uid: str) -> dict | None:
        return next((d for d in self.status.get("devices", []) if d["uid"] == uid), None)

    def settings(self, uid: str, profile: str | None = None) -> dict:
        """Mutable settings dict for uid in the edited profile (created on first edit)."""
        profile = profile or self.profile
        prof = self.config["profiles"].setdefault(profile, {"apps": [], "devices": {}})
        devs = prof.setdefault("devices", {})
        if uid not in devs:
            base = self.config["profiles"].get(self.config["default_profile"], {}).get("devices", {}).get(uid)
            s = copy.deepcopy(DEFAULT_DEVICE)
            s.update(copy.deepcopy(base or {}))
            dev = self.device(uid)
            if dev and dev.get("dpi") and not base:
                d = dev["dpi"]
                if d["values"]:
                    s["dpi_levels"] = d["values"][:3]
            devs[uid] = s
        s = devs[uid]
        for k, v in DEFAULT_DEVICE.items():
            s.setdefault(k, copy.deepcopy(v))
        return s

    def commit(self):
        self.config_changed.emit()
        self._save.start()

    def save_later(self):
        """Save soon without telling the pages (for sliders that move a lot)."""
        self._save.start()

    def discard_pending(self):
        """Drop a save that hasn't gone out yet (the daemon changed the config itself)."""
        self._save.stop()

    def _flush(self):
        try:
            self.client.call("set_config", config=self.config)
        except Exception:
            self._set_offline(True)

    def call(self, cmd, **args):
        try:
            return self.client.call(cmd, **args)
        except Exception:
            return None

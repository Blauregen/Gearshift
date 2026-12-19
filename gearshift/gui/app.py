"""gearshift - the GUI."""
from __future__ import annotations

import sys

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (QApplication, QHBoxLayout, QLabel, QMainWindow, QMenu, QPushButton,
                               QStackedWidget, QVBoxLayout, QWidget)

from .pages import DevicePage, HomePage, ProfilesPage, label
from .store import Store
from .theme import QSS
from .widgets import icon


class MainWindow(QMainWindow):
    def __init__(self, client):
        super().__init__()
        self.setWindowTitle("Gearshift")
        self.resize(1280, 800)
        self.store = Store(client)
        root = QWidget(); root.setObjectName("root"); self.setCentralWidget(root)
        v = QVBoxLayout(root); v.setContentsMargins(0, 0, 0, 0); v.setSpacing(0)

        top = QWidget(); top.setObjectName("topbar"); top.setFixedHeight(64)
        t = QHBoxLayout(top); t.setContentsMargins(18, 0, 18, 0)
        logo = QPushButton(); logo.setObjectName("railbtn"); logo.setIcon(icon("logo", size=30))
        logo.setIconSize(QSize(30, 30)); logo.clicked.connect(self.go_home); logo.setToolTip("Home")
        brand = label("GEARSHIFT", "h2"); brand.setStyleSheet("color:#E8E9EB; letter-spacing:4px;")
        self.profile_btn = QPushButton(); self.profile_btn.setObjectName("profile")
        self.profile_btn.setIcon(icon("chevron")); self.profile_btn.setLayoutDirection(Qt.RightToLeft)
        self.profile_btn.clicked.connect(self.go_profiles)
        self.sub = label("", "muted"); self.sub.setAlignment(Qt.AlignCenter)
        mid = QWidget(); ml = QVBoxLayout(mid); ml.setContentsMargins(0, 6, 0, 6); ml.setSpacing(0)
        ml.addWidget(self.profile_btn, 0, Qt.AlignCenter); ml.addWidget(self.sub)
        gear = QPushButton(); gear.setObjectName("railbtn"); gear.setIcon(icon("gear")); gear.setIconSize(QSize(24, 24))
        menu = QMenu(self)
        a = QAction("Rescan devices", self); a.triggered.connect(lambda: self.store.call("rescan")); menu.addAction(a)
        a = QAction("Follow active app", self); a.triggered.connect(self.follow_active); menu.addAction(a)
        gear.clicked.connect(lambda: menu.exec(gear.mapToGlobal(gear.rect().bottomLeft())))
        t.addWidget(logo); t.addWidget(brand); t.addStretch(1); t.addWidget(mid); t.addStretch(1); t.addWidget(gear)
        v.addWidget(top)

        self.banner = QLabel("Can't reach the Gearshift service. See why with:  systemctl --user status gearshiftd   "
                             "(start it with:  systemctl --user enable --now gearshiftd)")
        self.banner.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.banner.setObjectName("offline"); self.banner.setAlignment(Qt.AlignCenter); self.banner.hide()
        v.addWidget(self.banner)

        self.errbar = QLabel(); self.errbar.setWordWrap(True); self.errbar.hide()
        self.errbar.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.errbar.setStyleSheet("background:#3A2F14; color:#FFD58A; padding:8px;")
        v.addWidget(self.errbar)
        self.stack = QStackedWidget(); v.addWidget(self.stack, 1)
        self.home = HomePage(self.store); self.device = DevicePage(self.store); self.profiles = ProfilesPage(self.store)
        for w in (self.home, self.device, self.profiles):
            self.stack.addWidget(w)
        self.home.open_device.connect(self.open_device)
        self.device.back.connect(self.go_home)
        self.profiles.back.connect(self.back_from_profiles)
        self._return_to = self.home

        self.store.offline_changed.connect(self.banner.setVisible)
        self.store.status_changed.connect(self.update_header)
        self.store.config_changed.connect(self.update_header)
        self.store.start()
        self.update_header()

    def update_header(self):
        st = self.store.status
        errs = st.get("errors") or []
        self.errbar.setVisible(bool(errs) and not self.store.offline)
        if errs:
            self.errbar.setText("The service hit a problem (it keeps running): " + errs[-1] +
                                "\nFull log:  journalctl --user -u gearshiftd -n 50")
        editing = self.store.profile
        active = st.get("profile")
        self.profile_btn.setText(f"{editing.upper()}  ")
        win = st.get("window", {}).get("class") or "desktop"
        if self.store.edit_profile and self.store.edit_profile != active:
            self.sub.setText(f"editing · active: {active}")
        elif st.get("locked"):
            self.sub.setText("persistent profile")
        else:
            self.sub.setText(f"active · {win}")
        if self.stack.currentWidget() is self.device and self.device.uid:
            if not self.store.device(self.device.uid):
                self.go_home()

    def follow_active(self):
        self.store.edit_profile = None
        self.store.commit()
        if self.stack.currentWidget() is self.device:
            self.device.open(self.device.uid)

    def open_device(self, uid):
        self.device.open(uid)
        self.stack.setCurrentWidget(self.device)

    def go_home(self):
        self.stack.setCurrentWidget(self.home)

    def go_profiles(self):
        self._return_to = self.stack.currentWidget()
        self.profiles.refresh()
        self.stack.setCurrentWidget(self.profiles)

    def back_from_profiles(self):
        self.stack.setCurrentWidget(self._return_to)
        if self._return_to is self.device:
            self.device.open(self.device.uid)
        self.update_header()


def main():
    import argparse
    ap = argparse.ArgumentParser(prog="gearshift")
    ap.add_argument("--demo", action="store_true", help="run against fake devices (no daemon needed)")
    args, rest = ap.parse_known_args()
    app = QApplication([sys.argv[0]] + rest)
    app.setApplicationName("Gearshift")
    app.setDesktopFileName("gearshift")
    app.setStyleSheet(QSS)
    if args.demo:
        from .demo import DemoClient
        client = DemoClient()
    else:
        from ..ipc import Client
        client = Client()
    w = MainWindow(client)
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()

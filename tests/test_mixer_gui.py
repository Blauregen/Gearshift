"""Mixer page: channels, apps dragged between them, volume, mute and EQ."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import pytest

pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QMimeData, QPointF, Qt
from PySide6.QtGui import QDropEvent
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QSystemTrayIcon

from gearshift.gui import app as A
from gearshift.gui import mixer as M
from gearshift.gui.demo import DemoClient


@pytest.fixture
def window(tmp_path, monkeypatch):
    QSettings.setPath(QSettings.NativeFormat, QSettings.UserScope, str(tmp_path))
    qa = QApplication.instance() or QApplication([])
    qa.setQuitOnLastWindowClosed(False)
    monkeypatch.setattr(QSystemTrayIcon, "isSystemTrayAvailable", staticmethod(lambda: False))
    client = DemoClient()
    w = A.MainWindow(client)
    w.show()
    w.go_mixer()
    w.mixer.refresh()
    return w, client


def apps_in(page, ch):
    lst = page.strips[ch].apps
    return [lst.item(i).data(Qt.UserRole) for i in range(lst.count())]


def test_channels_and_apps(window):
    w, client = window
    p = w.mixer
    assert w.stack.currentWidget() is p and w.mixer_btn.isChecked()
    assert apps_in(p, "game") == ["cs2"] and apps_in(p, "chat") == ["discord"]
    assert apps_in(p, "media") == ["firefox", "spotify"] and apps_in(p, "aux") == ["obs"]   # obs isn't playing
    assert p.other_box.isVisibleTo(p) and p.other.count() == 1
    assert p.output.currentText() == "Default (G733 Gaming Headset)"
    assert p.strips["chat"].dial.text() == "ChatMix dial 64%"
    assert p.strips["aux"].mute.isChecked() and p.strips["chat"].eq.text() == "EQ \u2022"


def test_drop_sends_and_remembers(window):
    w, client = window
    p = w.mixer
    lst = p.strips["aux"].apps
    md = QMimeData(); md.setData(M.MIME, b"cs2")
    ev = QDropEvent(QPointF(5, 5), Qt.CopyAction, md, Qt.LeftButton, Qt.NoModifier)
    lst.dropEvent(ev)
    assert w.store.config["mixer"]["apps"]["cs2"] == "aux"
    w.store._flush()
    p.refresh()
    assert "cs2" in apps_in(p, "aux") and apps_in(p, "game") == []
    assert client.config["mixer"]["apps"]["cs2"] == "aux"
    p.move("cs2", None)                     # forget: back to Game
    assert "cs2" not in w.store.config["mixer"]["apps"]


def test_volume_mute_eq_and_switch(window):
    w, client = window
    p = w.mixer
    p.strips["media"].slider.setValue(30)
    p.strips["game"].mute.setChecked(True)
    m = w.store.config["mixer"]
    assert m["channels"]["media"]["volume"] == 30 and m["channels"]["game"]["mute"] is True
    p.strips["game"].eq.click()
    assert p.eq_panel.isVisibleTo(p) and p.eq_panel.title.text().endswith("GAME")
    p.eq_panel.on.setChecked(True)
    p.eq_panel.sliders[0].setValue(5)
    assert m["channels"]["game"]["eq"][0] == 5
    p.strips["game"].eq.click()
    assert not p.eq_panel.isVisibleTo(p)
    p.output.setCurrentIndex(3); p.output.activated.emit(3)
    assert m["output"] == "alsa_output.pci-0000_0c_00.4.analog-stereo"
    p.enabled.setChecked(False)
    assert m["enabled"] is False and not p.strip_box.isEnabled()

"""Audio page for the Arctis Nova Pro Wireless: sidetone steps, noise cancelling, ChatMix."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import pytest

pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QSystemTrayIcon

from gearshift.gui import app as A
from gearshift.gui.demo import DemoClient


@pytest.fixture
def qapp(tmp_path):
    QSettings.setPath(QSettings.NativeFormat, QSettings.UserScope, str(tmp_path))
    qa = QApplication.instance() or QApplication([])
    qa.setQuitOnLastWindowClosed(False)
    return qa


def test_arctis_audio_page(qapp, monkeypatch):
    monkeypatch.setattr(QSystemTrayIcon, "isSystemTrayAvailable", staticmethod(lambda: False))
    w = A.MainWindow(DemoClient())
    uid = "ss-12e0"
    w.open_device(uid)
    d = w.device
    assert d.stack.currentWidget() is d.views["audio"]
    v = d.views["audio"]
    s = w.store.settings(uid)
    assert all(s[k] is None for k in ("sidetone", "anc", "transparency", "chatmix", "eq", "auto_off"))
    # sidetone: four steps instead of a slider
    assert v.side_steps.isVisibleTo(v) and not v.side_row.isVisibleTo(v)
    assert [v.side_steps.itemText(i) for i in range(4)] == ["Off", "Low", "Medium", "High"]
    v.side_on.setChecked(True); v.side_steps.setCurrentIndex(2)
    assert s["sidetone"] == 67
    # noise cancelling, and the transparency level only in transparency mode
    assert v.anc_box.isVisibleTo(v) and not v.transp_row.isVisibleTo(v)
    v.anc.setCurrentIndex(v.anc.findData("transparency"))
    assert s["anc"] == "transparency" and s["transparency"] == 5 and v.transp_row.isVisibleTo(v)
    v.transp.setValue(8)
    assert s["transparency"] == 8
    v.anc.setCurrentIndex(v.anc.findData("on"))
    assert s["anc"] == "on" and s["transparency"] is None and not v.transp_row.isVisibleTo(v)
    # ChatMix
    assert v.mix_box.isVisibleTo(v)
    v.mix_on.setChecked(True)
    assert s["chatmix"] is True
    # this headset's power-off timer has 1 minute too; EQ is +-10 dB
    assert v.auto_off.findData(1) >= 0
    assert v.sliders[0][0].maximum() == 10
    # a Logitech headset shows none of the new parts
    w.open_device("sn-0ab57330")
    v = w.device.views["audio"]
    assert not v.anc_box.isVisibleTo(v) and not v.mix_box.isVisibleTo(v) and not v.side_steps.isVisibleTo(v)
    assert v.side_row.isVisibleTo(v) and v.auto_off.findData(1) < 0

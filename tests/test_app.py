"""Main window: app icon (issue #2) and tray icon (issue #1)."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import pytest

pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QSettings
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import QApplication, QSystemTrayIcon

from gearshift.gui import app as A
from gearshift.gui.demo import DemoClient


@pytest.fixture
def qapp(tmp_path):
    QSettings.setPath(QSettings.NativeFormat, QSettings.UserScope, str(tmp_path))
    qa = QApplication.instance() or QApplication([])
    qa.setQuitOnLastWindowClosed(False)
    return qa


def window(monkeypatch, tray: bool):
    monkeypatch.setattr(QSystemTrayIcon, "isSystemTrayAvailable", staticmethod(lambda: tray))
    quits = []
    monkeypatch.setattr(QApplication, "quit", staticmethod(lambda: quits.append(1)))
    w = A.MainWindow(DemoClient())
    w.settings.clear()
    w.tray_action.setChecked(True)
    return w, quits


def test_icon_ships_with_the_package():
    assert os.path.isfile(A.ICON_FILE)
    assert not A.app_icon().isNull()


def test_close_hides_to_tray(qapp, monkeypatch):
    w, quits = window(monkeypatch, tray=True)
    w.show()
    assert w.tray and w.tray.icon().cacheKey() and "Profile:" in w.tray.toolTip()
    ev = QCloseEvent(); w.closeEvent(ev)
    assert not ev.isAccepted() and not w.isVisible() and quits == []
    w.toggle_window()                                  # tray click brings it back
    assert w.isVisible()
    w._refresh_tray_menu(); assert w.tray_toggle.text() in ("Hide Gearshift", "Show Gearshift")
    w.quit()
    assert quits == [1]


def test_close_quits_when_tray_option_off(qapp, monkeypatch):
    w, quits = window(monkeypatch, tray=True)
    w.tray_action.setChecked(False)
    assert QSettings("gearshift", "gearshift").value("close_to_tray", type=bool) is False
    w.show()
    ev = QCloseEvent(); w.closeEvent(ev)
    assert ev.isAccepted() and quits == [1]


def test_without_tray_host_close_quits(qapp, monkeypatch):
    w, quits = window(monkeypatch, tray=False)
    assert w.tray is None and not w.tray_action.isVisible()
    ev = QCloseEvent(); w.closeEvent(ev)
    assert ev.isAccepted() and quits == [1]


def test_reset_device_button(qapp, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    w, _ = window(monkeypatch, tray=False)
    client = w.store.client
    w.open_device("c547:01")
    w.store.edit_profile = "Counter-Strike 2"
    assert "c547:01" in w.store.config["profiles"]["Counter-Strike 2"]["devices"]
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.No))
    w.device.reset_device()
    assert "c547:01" in client.config["profiles"]["Counter-Strike 2"]["devices"]     # cancelled
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.Yes))
    w.device.reset_device()
    assert "c547:01" not in client.config["profiles"]["Counter-Strike 2"]["devices"]
    assert w.store.device("c547:01")["seen_buttons"] == []


def assign_view(monkeypatch):
    w, _ = window(monkeypatch, tray=False)
    w.open_device("c547:01")
    v = w.device.views["assign"]
    v.select("BTN_SIDE")
    return w, v


def test_recorded_keys_wait_for_assign_then_clear(qapp, monkeypatch):
    w, v = assign_view(monkeypatch)
    before = v._table().get("BTN_SIDE")
    v.cap._combo = ["KEY_LEFTCTRL", "KEY_K"]; v.cap.setText("Ctrl + K")
    v.cap.captured.emit(["KEY_LEFTCTRL", "KEY_K"])
    assert v._table().get("BTN_SIDE") == before and v.cap_assign.isEnabled()   # not yet
    v.cap_assign.click()
    assert v._table()["BTN_SIDE"] == {"type": "key", "keys": ["KEY_LEFTCTRL", "KEY_K"]}
    assert v.cap.text() == "" and v.cap.keys() == [] and not v.cap_assign.isEnabled()


def test_macro_can_be_edited_after_creating(qapp, monkeypatch):
    from gearshift.gui import pages as P
    w, v = assign_view(monkeypatch)

    class FakeEditor:
        result = {"name": "Spam", "macro": {"mode": "once", "steps": [{"tap": "KEY_R"}]}, "deleted": False}

        def __init__(self, parent, name, macro):
            self.opened_with = (name, macro)
            FakeEditor.last = self
            self.name, self.macro, self.deleted = (FakeEditor.result[k] for k in ("name", "macro", "deleted"))

        def exec(self):
            return True
    monkeypatch.setattr(P, "MacroEditor", FakeEditor)
    v.new_macro()
    assert v._table()["BTN_SIDE"] == {"type": "macro", "macro": "Spam"}
    FakeEditor.result = {"name": "Spam 2", "macro": {"mode": "toggle", "steps": []}, "deleted": False}
    v.edit_macro()                                   # used to do nothing: the list lost its selection
    assert FakeEditor.last.opened_with[0] == "Spam"
    macros = w.store.config["macros"]
    assert "Spam" not in macros and macros["Spam 2"]["mode"] == "toggle"
    assert v._table()["BTN_SIDE"] == {"type": "macro", "macro": "Spam 2"}   # follows the rename
    v.macro_list.clearSelection(); v.macro_list.setCurrentRow(-1)
    v.edit_macro()                                   # falls back to the selected button's macro
    assert FakeEditor.last.opened_with[0] == "Spam 2"


class FakeService:
    """Stands in for the service's record_* commands."""
    def __init__(self, ok=True):
        self.ok, self.calls, self.queue = ok, [], []

    def __call__(self, cmd, **a):
        self.calls.append(cmd)
        if cmd == "record_start":
            return {"ok": self.ok}
        if cmd == "record_poll":
            out, self.queue = self.queue, []
            return {"events": out, "recording": True}
        return {"ok": True}


def test_key_capture_records_through_service(qapp):
    from gearshift.gui.widgets import KeyCapture
    svc = FakeService()
    cap = KeyCapture(); cap.use_service(svc)
    got = []; cap.captured.connect(got.append)
    cap.start()
    assert cap.armed and cap.service_recording
    svc.queue = [{"name": "KEY_LEFTALT", "down": True, "t": 1.0}, {"name": "KEY_F4", "down": True, "t": 1.1},
                 {"name": "KEY_F4", "down": False, "t": 1.2}, {"name": "KEY_LEFTALT", "down": False, "t": 1.3}]
    cap._poll_service()
    assert got == [["KEY_LEFTALT", "KEY_F4"]] and "F4" in cap.text()
    cap.stop()
    assert svc.calls[-1] == "record_stop" and not cap.service_recording


def test_key_capture_falls_back_to_qt_without_service_keyboard(qapp):
    from gearshift.gui.widgets import KeyCapture
    svc = FakeService(ok=False)
    cap = KeyCapture(); cap.use_service(svc)
    assert not cap.start_service()
    cap.stop()
    assert "record_stop" not in svc.calls


def test_macro_recorder_uses_kernel_timestamps(qapp):
    from gearshift.gui.pages import KeyRecorder
    svc = FakeService()
    rec = KeyRecorder(); rec.use_service(svc)
    steps = []; rec.step.connect(steps.append)
    rec.start()
    svc.queue = [{"name": "KEY_LEFTALT", "down": True, "t": 10.0}, {"name": "KEY_F4", "down": True, "t": 10.12},
                 {"name": "KEY_F4", "down": False, "t": 10.2}]
    rec._poll_service()
    assert steps == [{"down": "KEY_LEFTALT"}, {"delay": 120}, {"down": "KEY_F4"}, {"delay": 80}, {"up": "KEY_F4"}]
    rec.stop()


def test_macro_editor_records_through_the_store(qapp, monkeypatch):
    from gearshift.gui.pages import MacroEditor
    w, v = assign_view(monkeypatch)
    dlg = MacroEditor(v, "", {"mode": "once", "steps": []})
    assert dlg.rec._call == v.store.call and v.cap._call == v.store.call


def test_update_banner_and_quiet_restart_from_tray(qapp, monkeypatch):
    from gearshift import updates as U
    w, _ = window(monkeypatch, tray=True)
    execs = []
    monkeypatch.setattr(U, "restart_self", lambda extra=None, drop=None: execs.append(extra or []))
    w.show()
    w.updates.check = lambda: True
    w._check_update()
    assert w.updbar.isVisibleTo(w) and execs == []      # window open: ask first
    w.restart()
    assert execs == [[]]
    w2, _ = window(monkeypatch, tray=True)               # hidden in the tray: restart right away
    w2.hide(); w2.updates.check = lambda: True
    w2._check_update()
    assert execs[-1] == ["--hidden"]


def test_mkey_bank_tabs(qapp, monkeypatch):
    w, _ = window(monkeypatch, tray=False)
    w.open_device("c33e:ff")
    v = w.device.views["assign"]
    assert [b.isVisibleTo(v) for b in v.bank_btns] == [True, True, True]
    assert "MR" in v.names
    v.select("G1"); v.assign({"type": "media", "key": "KEY_MUTE"})
    v.bank_btns[1].click()                                    # M2
    assert v.mbank == 2
    v.assign({"type": "media", "key": "KEY_PLAYPAUSE"})
    t = v._table()
    assert t["G1"] == {"type": "media", "key": "KEY_MUTE"}
    assert t["M2/G1"] == {"type": "media", "key": "KEY_PLAYPAUSE"}
    row = next(r for r in v.rowgroup.buttons() if r.name == "G1")
    assert "Play" in row.text()                               # shows the M2 assignment
    v.bank_btns[0].click()
    assert "Mute" in row.text()
    w.open_device("c547:01")                                  # a mouse: no bank tabs
    assert not any(b.isVisibleTo(v) for b in v.bank_btns)


def test_key_capture_says_why_shortcuts_still_fire(qapp):
    from gearshift.gui.widgets import KeyCapture
    cap = KeyCapture(); cap.use_service(lambda cmd, **a: {"ok": False, "reason": "no Logitech keyboard is connected"})
    assert not cap.start_service() and "no Logitech keyboard" in cap.placeholderText()
    old = KeyCapture(); old.use_service(lambda cmd, **a: {"error": "unknown command record_start"})
    assert not old.start_service() and "restart" in old.placeholderText()


def test_super_l_without_pressing_super(qapp, monkeypatch):
    """Switch SUPER on and press only L: Super+L gets assigned, the desktop never sees it."""
    w, v = assign_view(monkeypatch)
    v.cap_mods.buttons["KEY_LEFTMETA"].click()
    v.cap._down("KEY_L", None); v.cap._up("KEY_L", None)
    assert v.cap.keys() == ["KEY_LEFTMETA", "KEY_L"] and v.cap_assign.isEnabled()
    assert v.cap.text() == "Super + L"
    v.cap_assign.click()
    assert v._table()["BTN_SIDE"] == {"type": "key", "keys": ["KEY_LEFTMETA", "KEY_L"]}
    assert v.cap_mods.mods() == [] and v.cap.keys() == []          # cleared for the next one


def test_macro_recorder_wraps_keys_in_switched_on_modifiers(qapp):
    from gearshift.gui.pages import KeyRecorder
    from gearshift.gui.widgets import ModifierBar
    rec = KeyRecorder(); rec.record_delays = False
    bar = ModifierBar(rec)
    steps = []; rec.step.connect(steps.append)
    bar.buttons["KEY_LEFTMETA"].click()
    rec._down("KEY_L", None); rec._up("KEY_L", None)
    assert steps == [{"down": "KEY_LEFTMETA"}, {"down": "KEY_L"}, {"up": "KEY_L"}, {"up": "KEY_LEFTMETA"}]


def test_reopening_after_update_starts_the_new_version(qapp, monkeypatch):
    """makepkg -si, then click the launcher or the tray icon: no old window comes back."""
    from gearshift import updates as U
    w, _ = window(monkeypatch, tray=True)
    calls = []
    monkeypatch.setattr(U, "restart_self", lambda extra=None, drop=None: calls.append((extra, drop)))
    w.hide()
    w.updates.changed = lambda: False
    w.bring_up()
    assert w.isVisible() and calls == []                 # nothing new: just show it
    w.hide()
    w.updates.changed = lambda: True
    w.bring_up()
    assert not w.isVisible() and calls == [(None, ["--hidden"])]   # restarts, shown this time


def _click_twice(qapp, lw, button):
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    vp = lw.viewport()
    for t in (QEvent.MouseButtonPress, QEvent.MouseButtonRelease, QEvent.MouseButtonDblClick,
              QEvent.MouseButtonRelease):
        p = QPointF(lw.visualItemRect(lw.item(0)).center())
        QApplication.sendEvent(vp, QMouseEvent(t, p, vp.mapToGlobal(p), button,
                                               Qt.NoButton if t == QEvent.MouseButtonRelease else button,
                                               Qt.NoModifier))
        qapp.processEvents()


def test_left_double_click_opens_the_macro(qapp, monkeypatch):
    """The first click assigns the macro and saves; that must not rebuild the list under the
    second click (it did, so only a double right-click opened the editor)."""
    from PySide6.QtCore import Qt
    from gearshift.gui import pages as P
    w, v = assign_view(monkeypatch)
    w.show(); w.device.show_view("assign"); v.tabgroup.button(3).click(); qapp.processEvents()
    opened = []
    monkeypatch.setattr(P.MacroEditor, "exec", lambda self: opened.append(self.name) or 0)
    _click_twice(qapp, v.macro_list, Qt.LeftButton)
    assert opened == ["Quick build"]
    assert v._table()["BTN_SIDE"] == {"type": "macro", "macro": "Quick build"}


def test_macro_list_still_follows_renames(qapp, monkeypatch):
    w, v = assign_view(monkeypatch)
    v.store.config["macros"]["Other"] = {"mode": "once", "steps": []}
    v.store.commit()
    assert [v.macro_list.item(i).text() for i in range(v.macro_list.count())] == ["Quick build", "Other"]


def test_record_button_starts_and_stops_and_esc_is_recorded(qapp):
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QKeyEvent
    from gearshift.gui.pages import KeyRecorder
    from gearshift.gui.widgets import record_button
    svc = FakeService()
    rec = KeyRecorder(); rec.use_service(svc)
    btn = record_button(rec)
    steps = []; rec.step.connect(steps.append)
    esc = QKeyEvent(QEvent.KeyPress, Qt.Key_Escape, Qt.NoModifier, 9, 0, 0)    # scan code 9 = Esc (X11/xkb)
    rec.keyPressEvent(esc)
    assert steps == [] and not esc.isAccepted()          # not recording: Esc goes to the dialog
    btn.click()
    assert rec.armed and btn.text() == "■ STOP" and "record_start" in svc.calls
    svc.queue = [{"name": "KEY_ESC", "down": True, "t": 1.0}, {"name": "KEY_ESC", "down": False, "t": 1.1}]
    rec._poll_service()
    assert {"down": "KEY_ESC"} in steps and rec.armed    # Esc is a step, recording goes on
    btn.click()
    assert not rec.armed and btn.text() == "● RECORD" and svc.calls[-1] == "record_stop"


def test_keys_tab_stops_after_one_combination(qapp, monkeypatch):
    w, v = assign_view(monkeypatch)
    svc = FakeService(); v.cap.use_service(svc)
    v.cap_rec.click()
    assert v.cap.armed
    svc.queue = [{"name": "KEY_LEFTCTRL", "down": True, "t": 1.0}, {"name": "KEY_K", "down": True, "t": 1.1},
                 {"name": "KEY_K", "down": False, "t": 1.2}, {"name": "KEY_LEFTCTRL", "down": False, "t": 1.3},
                 {"name": "KEY_A", "down": True, "t": 2.0}]           # after the combo: not recorded
    v.cap._poll_service()
    assert not v.cap.armed and v.cap.keys() == ["KEY_LEFTCTRL", "KEY_K"] and v.cap_assign.isEnabled()
    assert svc.calls.count("record_stop") == 1 and v.cap_rec.text() == "● RECORD"


def test_headset_audio_page(qapp, monkeypatch):
    w, _ = window(monkeypatch, tray=False)
    uid = "sn-0ab57330"
    w.open_device(uid)
    d = w.device
    assert d.stack.currentWidget() is d.views["audio"]
    assert d.buttons["audio"].isVisibleTo(d) and d.buttons["light"].isVisibleTo(d)
    assert not d.buttons["assign"].isVisibleTo(d) and not d.buttons["dpi"].isVisibleTo(d)
    v = d.views["audio"]
    s = w.store.settings(uid)
    assert s["sidetone"] is None and s["eq"] is None and s["auto_off"] is None   # untouched
    assert not v.side.isEnabled() and len(v.sliders) == 10 and not v.sliders[0][0].isEnabled()
    assert v.soft_note.isVisibleTo(v) and "Gearshift EQ" in v.soft_note.text()
    v.side_on.setChecked(True); v.side.setValue(35)
    assert s["sidetone"] == 35
    v.eq_on.setChecked(True)
    assert s["eq"] == [0] * 10
    v.preset.setCurrentIndex(v.preset.findData("Bass boost")); v._preset(0)
    assert s["eq"] == [6, 6, 6, 4, 1, 0, 0, 0, 0, 0] and v.sliders[0][0].value() == 6
    v.sliders[9][0].setValue(-20)                          # clamped by the slider range
    assert s["eq"][9] == -12
    v.auto_off.setCurrentIndex(v.auto_off.findData(30))
    assert s["auto_off"] == 30
    v.side_on.setChecked(False); v.eq_on.setChecked(False)
    assert s["sidetone"] is None and s["eq"] is None
    w.open_device("c547:01")                               # a mouse: no audio button
    assert not d.buttons["audio"].isVisibleTo(d)


def test_device_pictures_are_off_until_the_warning_is_accepted(qapp, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    from gearshift.gui import pictures
    monkeypatch.setattr(pictures, "_library", None)
    w, _ = window(monkeypatch, tray=True)
    assert not w.pictures_action.isChecked() and not pictures.library().enabled     # opt-in

    answers = []
    monkeypatch.setattr(QMessageBox, "warning", staticmethod(lambda *a: answers.pop(0)))
    answers.append(QMessageBox.Cancel)
    w.pictures_action.setChecked(True)                    # declined: stays off, nothing saved
    assert not w.pictures_action.isChecked() and not pictures.library().enabled
    assert not w.settings.value("device_pictures", False, type=bool)

    answers.append(QMessageBox.Yes)
    w.pictures_action.setChecked(True)
    assert pictures.library().enabled and w.settings.value("device_pictures", False, type=bool)

    w.pictures_action.setChecked(False)                   # switching off needs no warning
    assert not pictures.library().enabled and not answers

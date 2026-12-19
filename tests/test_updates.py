"""After an update the service (and a GUI left in the tray) must not keep running old code."""
import os, sys, time
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from gearshift import updates as U


def touch(path, t):
    with open(path, "a"):
        pass
    os.utime(path, (t, t))


def test_watch_waits_until_the_install_settled(tmp_path):
    f = tmp_path / "a.py"; touch(f, 1000)
    (tmp_path / "__pycache__").mkdir(); touch(tmp_path / "__pycache__" / "x.py", 5000)   # ignored
    w = U.UpdateWatch(str(tmp_path))
    assert w.started == 1000 and not w.check()
    touch(f, 2000)
    assert not w.check()              # changed: wait one more round in case files still arrive
    touch(tmp_path / "b.py", 2500)
    assert not w.check()              # still changing
    assert w.check()                  # settled: restart now


def test_daemon_restores_devices_then_restarts(monkeypatch, tmp_path):
    from gearshift import config as C
    from gearshift.daemon import Daemon
    monkeypatch.setattr(C.Config.__init__, "__defaults__", (str(tmp_path / "c.json"),))
    dm = Daemon(remap=False)
    calls = []
    monkeypatch.setattr(dm, "restore_devices", lambda: calls.append("restore"))
    monkeypatch.setattr(U, "restart_self", lambda *a: calls.append("exec"))
    dm.updates.check = lambda: False
    dm.restart_if_updated()
    assert calls == []
    dm.updates.check = lambda: True
    dm.restart_if_updated()
    assert calls == ["restore", "exec"]


def test_changed_needs_no_settling(tmp_path):
    f = tmp_path / "a.py"; f.write_text("x")
    w = U.UpdateWatch(str(tmp_path))
    assert not w.changed()
    os.utime(f, (1e9, 2e9))
    assert w.changed()

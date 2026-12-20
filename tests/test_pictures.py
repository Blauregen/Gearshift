"""Device pictures: download, cache, and clicking on them. No network: a fake asset server."""
import hashlib, json, os, sys, time
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import pytest

pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QBuffer, Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from gearshift.gui import pictures
from gearshift.gui.art import DeviceArt
from gearshift.hidpp import features as F
from gearshift.hidpp.device import HidppDevice
from tests.fake_device import FakeMouse


def png(color: str) -> bytes:
    """A picture with a see-through window over the W key, like a legend."""
    img = QImage(200, 100, QImage.Format_ARGB32); img.fill(QColor(color))
    for x in range(20, 40):
        for y in range(20, 40):
            img.setPixelColor(x, y, QColor(0, 0, 0, 0))
    buf = QBuffer(); buf.open(QBuffer.WriteOnly); img.save(buf, "PNG")
    return bytes(buf.data())


def rect(ident, x):
    return {"id": ident, "renderings": [{"type": "rect", "rect": {"x": str(x), "y": 40, "width": 40, "height": 40}}]}


def mark(n, x):
    return {"slotId": f"model_g{n}_m1", "marker": {"x": x, "y": 100}}


KEYS = {"images": [{"key": "device_image", "origin": {"width": 400, "height": 200}, "zones": [
    {"id": "PERKEY_KEYBOARD", "components": [rect(26, 40), rect(40, 200), rect(224, 300)]},
    {"id": "PERKEY_CONSUMER", "components": [rect(205, 120)]}]}]}
BUTTONS = {"images": [
    {"key": "device_image", "origin": {"width": 400, "height": 200}, "assignments": [mark(1, 100), mark(2, 200)]},
    {"key": "device_side", "origin": {"width": 400, "height": 200}, "assignments": [mark(4, 100), mark(9, 300)]}]}


class Server:
    def __init__(self, metadata, **files):
        self.files = {"front.png": png("#222222"), "white.png": png("#EEEEEE"), "side.png": png("#333333"),
                      "metadata.json": json.dumps(metadata).encode(), **files}
        res = lambda img: [{"key": "device_image", "src": img}, {"key": "device_side", "src": "side.png"},
                           {"key": "image_metadata", "src": "metadata.json"}]
        self.files["manifest.json"] = json.dumps({"devices": [
            {"modelId": "model", "resources": res("front.png")},
            {"modelId": "model_ext1", "resources": res("white.png")}]}).encode()
        self.index = {"devices": {"model": {"modelIds": ["c35b"], "asset_path": "v1/devices/model/", "files": [
            {"name": n, "sha256": hashlib.sha256(d).hexdigest()} for n, d in self.files.items()]}}}
        self.asked = []
        self.offline = False

    def __call__(self, url):
        self.asked.append(url)
        if self.offline:
            raise OSError("offline")
        name = url.removeprefix(pictures.BASE_URL)
        return json.dumps(self.index).encode() if name == "index.json" else \
            self.files[name.removeprefix("v1/devices/model/")]


@pytest.fixture
def library(tmp_path, monkeypatch):
    QApplication.instance() or QApplication([])

    def make(server):
        lib = pictures.Pictures(str(tmp_path), server)
        monkeypatch.setattr(pictures, "_library", lib)
        return lib
    return make


def dev(kind="keyboard", ext=0, **more):
    return {"uid": "x", "name": "MODEL", "kind": kind, "model": {"ids": ["c35b"], "ext": ext}, **more}


def wait(lib, d):
    end = time.time() + 5
    while time.time() < end and not lib.views(d):
        QApplication.processEvents(); time.sleep(0.01)
    return lib.views(d)


def settle(server, lib, d, requests):
    """Ask until the server has seen that many requests, then a little longer."""
    end = time.time() + 5
    while time.time() < end and len(server.asked) < requests:
        lib.views(d); time.sleep(0.01)
    for _ in range(20):
        assert not lib.views(d); time.sleep(0.01)


def test_downloads_once_then_uses_the_cache(library):
    s = Server(KEYS); lib = library(s)
    assert lib.views(dev()) == {}                     # the drawing, until it has arrived
    v = wait(lib, dev())["front"]
    assert set(v.keys) == {"KEY_W", "KEY_ENTER", "KEY_LEFTCTRL", "KEY_PLAYPAUSE"}
    n = len(s.asked)
    again = library(s)
    assert again.views(dev())["front"].keys.keys() == v.keys.keys() and len(s.asked) == n


def test_colour_variant_has_its_own_picture(library):
    lib = library(Server(KEYS))
    shade = lambda ext: wait(lib, dev(ext=ext))["front"].pixmap.toImage().pixelColor(0, 0).name()
    assert (shade(0), shade(1), shade(7)) == ("#222222", "#eeeeee", "#222222")


def test_offline_is_retried_later_not_constantly(library, monkeypatch):
    s = Server(KEYS); s.offline = True; lib = library(s)
    settle(s, lib, dev(), 1)
    assert len(s.asked) == 1
    s.offline = False; lib._next.clear()              # the time has passed
    assert wait(lib, dev())


def test_damaged_unknown_and_hostile_answers_show_the_drawing(library):
    s = Server(KEYS); s.files["front.png"] += b"x"; lib = library(s)      # checksum
    settle(s, lib, dev(), 3)
    unknown = {**dev(), "model": {"ids": ["ffee"], "ext": 0}}
    settle(s, lib, unknown, 3)
    s = Server(KEYS); s.index["devices"]["model"]["asset_path"] = "../../x/"; s.index["devices"]["model"]["modelIds"] = ["beef"]
    lib = library(s); os.remove(os.path.join(lib.cache, "index.json"))
    settle(s, lib, {**dev(), "model": {"ids": ["beef"], "ext": 0}}, 1)
    assert s.asked == [pictures.BASE_URL + "index.json"]


def test_no_requests_when_off_or_without_a_model(library):
    s = Server(KEYS); lib = library(s)
    lib.views({"name": "DEMO", "kind": "mouse"}); lib.set_enabled(False); lib.views(dev())
    time.sleep(0.05)
    assert s.asked == []


def test_twins_are_told_apart_by_name():
    e = {"modelIds": ["6b0c343"], "displayName": "G915 TKL"}
    idx = {"devices": {"g913_tkl": e, "g915_tkl": e}}
    assert pictures.find_model(idx, ["c343"], "G915 TKL LIGHTSPEED")[0] == "g915_tkl"
    assert pictures.find_model(idx, ["c343"], "G913 TKL")[0] == "g913_tkl"


def shown(art):
    art.resize(600, 400); art.show(); QApplication.processEvents()
    return art.grab().toImage()


def test_keys_on_the_picture_light_up_and_can_be_picked(library):
    d = dev(perkey=["KEY_W", "KEY_ENTER"], zones=[])
    wait(library(Server(KEYS)), d)
    art = DeviceArt(); art.layout_name = "us"; art.set_device(d); art.set_selectable(d["perkey"])
    art.set_lighting({"all": {"effect": "fixed", "color": "#0000FF"}, "keys": {"KEY_W": "#FF0000"}})
    img = shown(art)
    at = art.anchors["KEY_W"].toPoint()
    assert img.pixelColor(at * img.devicePixelRatio()).name() == "#ff0000"      # through the legend
    QTest.mouseClick(art, Qt.LeftButton, Qt.NoModifier, at)
    assert art.selection == {"KEY_W"}
    art.layout_name = "de"; shown(art)
    assert "KEY_102ND" in art.anchors                 # the drawing: the picture lacks this key


def test_mouse_buttons_on_front_and_side_can_be_clicked(library):
    d = dev("mouse", spy_buttons=["SPY_9"])
    wait(library(Server(BUTTONS)), d)
    art = DeviceArt(interactive=True); art.set_device(d); shown(art)
    assert set(art.anchors) == {"BTN_LEFT", "BTN_RIGHT", "BTN_SIDE", "SPY_9"}
    clicked = []; art.clicked.connect(clicked.append)
    QTest.mouseClick(art, Qt.LeftButton, Qt.NoModifier, art.anchors["BTN_SIDE"].toPoint())
    assert clicked == ["BTN_SIDE"]


def test_picture_without_places_is_only_for_looking_at(library):
    d = dev("mouse")
    wait(library(Server({})), d)
    art = DeviceArt(); art.set_device(d); shown(art)
    assert art.anchors == {}                          # home page: the picture
    art = DeviceArt(interactive=True); art.set_device(d); shown(art)
    assert "BTN_LEFT" in art.anchors                  # assignments: the drawing


def test_model_ids_are_read_from_the_device():
    class Fake(FakeMouse):
        def __init__(self):
            super().__init__()
            self.features = [0x0000, 0x0001, 0x0003]
    h = HidppDevice(Fake(), 255)
    answer = bytearray.fromhex("02000000" "00000c40a9c09b0000000100")     # a PRO X 2, without its serial
    h.call = lambda *a, **k: bytes(answer)
    assert F.model_ids(h) == (["40a9", "c09b"], 0)
    answer[13] = 2
    assert F.model_ids(h) == (["40a9", "c09b"], 2)


def test_top_key_numbers_differ_between_keyboards():
    assert F.perkey_names([150, 152, 153, 154, 155]) == {
        150: "KEY_KBDILLUMTOGGLE", 152: "KEY_PLAYPAUSE", 153: "KEY_MUTE", 154: "KEY_NEXTSONG", 155: "KEY_PREVIOUSSONG"}
    assert F.perkey_names([153, 155, 156, 157, 158])[153] == "KEY_KBDILLUMTOGGLE"

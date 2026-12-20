"""Lighting page: pick keys on the drawing and give them a colour."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import pytest

pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from gearshift.gui.demo import DemoClient
from gearshift.gui.pages import DevicePage
from gearshift.gui.store import Store

UID = "c33e:ff"


@pytest.fixture
def view():
    qa = QApplication.instance() or QApplication([])
    store = Store(DemoClient()); store.reload_config(); store.refresh_status()
    page = DevicePage(store); page.resize(1280, 800); page.open(UID); page.show()
    qa.processEvents(); page.grab()
    v = page.views["light"]
    v.page = page
    yield v
    page.close()


def click(view, key, mod=Qt.NoModifier):
    view.grab()
    QTest.mouseClick(view.art, Qt.LeftButton, mod, view.art.anchors[key].toPoint())


def lighting(view):
    return view.store.settings(UID)["lighting"]


def set_effect(view, effect):
    view.effect.setCurrentIndex(view.effect.findData(effect))


def test_click_ctrl_click_and_drag_select(view):
    click(view, "KEY_W")
    assert view.art.selection == {"KEY_W"}
    click(view, "KEY_A", Qt.ControlModifier); click(view, "KEY_S", Qt.ControlModifier)
    assert view.art.selection == {"KEY_W", "KEY_A", "KEY_S"}
    click(view, "KEY_A", Qt.ControlModifier)
    assert view.art.selection == {"KEY_W", "KEY_S"}
    a, b = view.art.anchors["KEY_1"].toPoint(), view.art.anchors["KEY_3"].toPoint()
    QTest.mousePress(view.art, Qt.LeftButton, Qt.NoModifier, a)
    QTest.mouseMove(view.art, b)
    QTest.mouseRelease(view.art, Qt.LeftButton, Qt.NoModifier, b)
    assert view.art.selection == {"KEY_1", "KEY_2", "KEY_3"}
    QTest.mouseClick(view.art, Qt.LeftButton, Qt.NoModifier, QPoint(2, 2))     # beside the keyboard
    assert view.art.selection == set()


def test_color_goes_to_the_selected_keys_only(view):
    set_effect(view, "fixed"); view._swatch(QColor("#3D5AFE"))
    click(view, "KEY_W")
    assert "keys" not in lighting(view)                     # selecting alone changes nothing
    view._swatch(QColor("#FF2A2A"))
    assert lighting(view)["keys"] == {"KEY_W": "#FF2A2A"} and lighting(view)["all"]["color"] == "#3D5AFE"
    assert view.art.key_colors["KEY_W"] == QColor("#FF2A2A")
    view.art.select_keys(())
    view._swatch(QColor("#FFD400"))                         # base colour: key colours stay
    assert lighting(view)["keys"] == {"KEY_W": "#FF2A2A"} and lighting(view)["all"]["color"] == "#FFD400"
    click(view, "KEY_W"); view.unpaint.click()
    assert "keys" not in lighting(view)


@pytest.mark.parametrize("before, after", [("onboard", "off"), ("breathing", "fixed")])
def test_painting_needs_a_still_base(view, before, after):
    set_effect(view, before)
    click(view, "KEY_W"); view._swatch(QColor("#FF2A2A"))
    assert lighting(view)["all"]["effect"] == after and lighting(view)["keys"] == {"KEY_W": "#FF2A2A"}


def test_group_buttons_and_other_devices(view):
    groups = {b.text(): b for b, _ in view.group_btns}
    groups["ARROWS"].click()
    assert view.art.selection == {"KEY_UP", "KEY_DOWN", "KEY_LEFT", "KEY_RIGHT"}
    assert not groups["NUMPAD"].isVisible()                 # a TKL has none
    view.page.open("c547:01"); view.page.show_view("light")  # a mouse: nothing to pick
    assert view.art.selection == set() and not view.keys_bar.isVisible() and view.base_box.isVisible()


def test_click_on_a_home_card_drawing_opens_the_device():
    from gearshift.gui.pages import DeviceCard
    from gearshift.gui.demo import KEYBOARD
    qa = QApplication.instance() or QApplication([])
    card = DeviceCard(KEYBOARD, {}); card.show(); qa.processEvents()
    opened = []; card.clicked.connect(opened.append)
    # through the window, so the event travels from the drawing up to the card like a real click
    QTest.mouseClick(card.windowHandle(), Qt.LeftButton, Qt.NoModifier, card.art.geometry().center())
    card.close()
    assert opened == [UID]

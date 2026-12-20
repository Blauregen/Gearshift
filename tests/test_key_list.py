"""Assignments > KEYS: pick a key the keyboard doesn't have from a list."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import pytest

pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from gearshift import remap as R
from gearshift.gui.demo import DemoClient
from gearshift.gui.pages import DevicePage
from gearshift.gui.store import Store

UID = "c33e:ff"


@pytest.fixture
def view():
    qa = QApplication.instance() or QApplication([])
    store = Store(DemoClient()); store.reload_config(); store.refresh_status()
    page = DevicePage(store); page.resize(1280, 800); page.open(UID); page.show_view("assign"); page.show()
    v = page.views["assign"]
    v.tabgroup.button(1).click(); v.select("G1")
    qa.processEvents()
    yield v
    page.close()


def rows(view):
    lst = view.key_list.list
    return {i.data(Qt.UserRole): i for i in map(lst.item, range(lst.count())) if i.data(Qt.UserRole)}


def click(view, key, fn=QTest.mouseClick):
    lst, it = view.key_list.list, rows(view)[key]
    lst.scrollToItem(it)
    fn(lst.viewport(), Qt.LeftButton, Qt.NoModifier, lst.visualItemRect(it).center())


def assigned(view):
    return view.store.settings(UID)["assignments"].get("G1")


def test_pick_then_assign(view):
    click(view, "KEY_KP5")
    assert view.cap.text() == "Num 5" and assigned(view) is None      # waits for ASSIGN
    view.cap_assign.click()
    assert assigned(view) == {"type": "key", "keys": ["KEY_KP5"]}
    assert not view.cap_assign.isEnabled() and not view.key_list.list.selectedItems()


def test_modifiers_combine_with_the_picked_key(view):
    view.cap_mods.buttons["KEY_LEFTCTRL"].click()
    click(view, "KEY_HOME")
    view.cap_mods.buttons["KEY_LEFTSHIFT"].click()                     # after picking works too
    view.cap_assign.click()
    assert assigned(view) == {"type": "key", "keys": ["KEY_LEFTCTRL", "KEY_LEFTSHIFT", "KEY_HOME"]}


def test_double_click_assigns(view):
    click(view, "KEY_F13")
    click(view, "KEY_F13", QTest.mouseDClick)
    assert assigned(view) == {"type": "key", "keys": ["KEY_F13"]}
    assert view.cap.text() == "" and not view.cap_assign.isEnabled()   # nothing left waiting


def test_search_by_name_or_group(view):
    def visible():
        return {k for k, i in rows(view).items() if not i.isHidden()}
    view.key_list.search.setText("page")
    assert visible() == {"KEY_PAGEUP", "KEY_PAGEDOWN"}
    view.key_list.search.setText("number pad")
    assert "KEY_KP0" in visible() and "KEY_HOME" not in visible()
    view.key_list.search.setText("")
    assert visible() == set(rows(view))


def test_every_listed_key_can_be_sent(view):
    labels = [i.text() for i in rows(view).values()]
    assert len(labels) == len(set(labels))
    assert all(R.code_of(k) in R.ALL_KEYS for k in rows(view))

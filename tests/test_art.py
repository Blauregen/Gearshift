import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import pytest

pytest.importorskip("PySide6")          # GUI tests only where Qt is installed
from gearshift.gui.art import keyboard_layout, legend, LEGENDS_DE
from gearshift.remap import code_of


@pytest.mark.parametrize("iso", [True, False])
@pytest.mark.parametrize("numpad", [True, False])
def test_keyboard_layout_is_sane(iso, numpad):
    keys = keyboard_layout(iso, numpad, gkeys=5)
    names = [k[0] for k in keys]
    assert len(names) == len(set(names)), "duplicate keys"
    for n in names:
        if n == "ISO_ENTER" or n.startswith("G"):
            continue
        code_of(n)                                  # every key is a real evdev key
    # no two keys overlap
    rects = [(n, x, y, x + w, y + h) for n, x, y, w, h in keys]
    for i, a in enumerate(rects):
        for b in rects[i + 1:]:
            overlap = min(a[3], b[3]) - max(a[1], b[1]) > 0.01 and min(a[4], b[4]) - max(a[2], b[2]) > 0.01
            assert not overlap, f"{a[0]} overlaps {b[0]}"
    # main block rows end at 15 units, like a real board
    for y in (1.5, 4.5, 5.5):
        assert max(x + w for n, x, yy, w, h in keys if yy == y and x < 15.2) == pytest.approx(15)
    assert ("KEY_102ND" in names) == iso
    assert ("KEY_KP5" in names) == numpad


def test_german_legends():
    assert legend("KEY_Y", LEGENDS_DE) == "Z" and legend("KEY_SEMICOLON", LEGENDS_DE) == "Ö"
    assert legend("G3", LEGENDS_DE) == "G3"

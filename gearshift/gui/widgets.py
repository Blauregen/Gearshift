"""Custom painted widgets: device art, icons, DPI track, colour picker, key capture."""
from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (QBrush, QColor, QConicalGradient, QFont, QIcon, QLinearGradient,
                           QPainter, QPainterPath, QPen, QPixmap, QRadialGradient)
from PySide6.QtWidgets import QLineEdit, QSizePolicy, QWidget

from .theme import ACCENT, LINE, MUTED, PANEL_2, TEXT

# ------------------------------------------------------------------ device art


def _mouse_path(r: QRectF) -> QPainterPath:
    w, h = r.width(), r.height()
    x, y = r.x(), r.y()
    p = QPainterPath()
    p.moveTo(x + w * 0.5, y)
    p.cubicTo(x + w * 0.95, y, x + w, y + h * 0.25, x + w * 0.98, y + h * 0.55)
    p.cubicTo(x + w * 0.96, y + h * 0.85, x + w * 0.8, y + h, x + w * 0.5, y + h)
    p.cubicTo(x + w * 0.2, y + h, x + w * 0.02, y + h * 0.85, x + w * 0.02, y + h * 0.55)
    p.cubicTo(x, y + h * 0.25, x + w * 0.05, y, x + w * 0.5, y)
    return p


def paint_device(p: QPainter, r: QRectF, kind: str, glow: QColor | None = None) -> dict[str, QPointF]:
    """Draws a stylised top view; returns anchor points for button markers."""
    p.setRenderHint(QPainter.Antialiasing)
    glow = glow or QColor(ACCENT)
    # light pool under the device
    pool_w = r.width() * (0.5 if kind in ("keyboard", "numpad", "headset") else 0.42)
    pc = r.center() + QPointF(0, r.height() * (0.42 if kind not in ("keyboard", "numpad") else 0.3))
    g = QRadialGradient(pc, pool_w)
    c = QColor(glow); c.setAlpha(90)
    g.setColorAt(0, c); g.setColorAt(1, QColor(0, 0, 0, 0))
    p.setPen(Qt.NoPen); p.setBrush(g)
    p.drawEllipse(pc, pool_w, r.height() * 0.08)

    body = QLinearGradient(r.topLeft(), r.bottomRight())
    body.setColorAt(0, QColor("#2E3138")); body.setColorAt(1, QColor("#121316"))
    edge = QPen(QColor("#3B3F47"), 1.5)
    anchors: dict[str, QPointF] = {}

    if kind in ("keyboard", "numpad"):
        kr = QRectF(r.x(), r.center().y() - r.width() * 0.17, r.width(), r.width() * 0.34)
        p.setPen(edge); p.setBrush(body); p.drawRoundedRect(kr, 10, 10)
        cols, rows = 18, 6
        kw = (kr.width() - 24) / cols
        kh = (kr.height() - 20) / rows
        for row in range(rows):
            for col in range(cols):
                kx = kr.x() + 12 + col * kw
                ky = kr.y() + 10 + row * kh
                key = QRectF(kx + 1.5, ky + 1.5, kw - 3, kh - 3)
                p.setPen(Qt.NoPen); p.setBrush(QColor("#202328"))
                p.drawRoundedRect(key, 2, 2)
                lit = QColor(glow); lit.setAlpha(70 + (rows - row) * 18)   # backlight under the caps
                p.setPen(QPen(lit, 1.4)); p.setBrush(Qt.NoBrush)
                p.drawRoundedRect(key.adjusted(0.5, 0.5, -0.5, -0.5), 2, 2)
        for i in range(5):
            anchors[f"G{i + 1}"] = QPointF(kr.x() + 6, kr.y() + 10 + (i + 0.5) * kh)
        return anchors

    if kind == "headset":
        cx, cy = r.center().x(), r.center().y()
        band = QPainterPath()
        band.addEllipse(QPointF(cx, cy), r.width() * 0.38, r.height() * 0.42)
        p.setPen(QPen(QColor("#2E3138"), r.width() * 0.06, Qt.SolidLine, Qt.RoundCap))
        p.setBrush(Qt.NoBrush)
        p.drawArc(QRectF(cx - r.width() * 0.36, cy - r.height() * 0.42, r.width() * 0.72, r.height() * 0.7),
                  20 * 16, 140 * 16)
        for sx in (-1, 1):
            cup = QRectF(cx + sx * r.width() * 0.34 - r.width() * 0.13, cy - r.height() * 0.05,
                         r.width() * 0.26, r.height() * 0.42)
            p.setPen(edge); p.setBrush(body); p.drawRoundedRect(cup, 30, 30)
            ring = QColor(glow); ring.setAlpha(200)
            p.setPen(QPen(ring, 3)); p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(cup.adjusted(8, 8, -8, -8), 24, 24)
        return anchors

    # mouse (default)
    mw = min(r.width() * 0.55, r.height() * 0.55)
    mr = QRectF(r.center().x() - mw / 2, r.y() + r.height() * 0.04, mw, r.height() * 0.88)
    path = _mouse_path(mr)
    p.setPen(edge); p.setBrush(body); p.drawPath(path)
    # button split + wheel
    p.setPen(QPen(QColor("#0B0C0E"), 2))
    p.drawLine(QPointF(mr.center().x(), mr.y() + 2), QPointF(mr.center().x(), mr.y() + mr.height() * 0.36))
    p.drawLine(QPointF(mr.x() + mw * 0.06, mr.y() + mr.height() * 0.36),
               QPointF(mr.right() - mw * 0.06, mr.y() + mr.height() * 0.36))
    wheel = QRectF(mr.center().x() - mw * 0.06, mr.y() + mr.height() * 0.1, mw * 0.12, mr.height() * 0.16)
    p.setPen(Qt.NoPen); p.setBrush(QColor("#0B0C0E")); p.drawRoundedRect(wheel, 6, 6)
    ring = QColor(glow)
    p.setBrush(ring); p.drawRoundedRect(wheel.adjusted(3, 4, -3, -4), 3, 3)
    # side buttons
    p.setBrush(QColor("#1A1C20")); p.setPen(edge)
    for i in range(2):
        sb = QRectF(mr.x() - 4, mr.y() + mr.height() * (0.42 + i * 0.1), 10, mr.height() * 0.08)
        p.drawRoundedRect(sb, 3, 3)
    # logo glow
    logo = QRadialGradient(mr.center() + QPointF(0, mr.height() * 0.2), mw * 0.14)
    lc = QColor(glow); logo.setColorAt(0, lc); lc2 = QColor(glow); lc2.setAlpha(0); logo.setColorAt(1, lc2)
    p.setPen(Qt.NoPen); p.setBrush(logo)
    p.drawEllipse(mr.center() + QPointF(0, mr.height() * 0.2), mw * 0.14, mw * 0.14)

    anchors.update({
        "BTN_LEFT": QPointF(mr.x() + mw * 0.25, mr.y() + mr.height() * 0.18),
        "BTN_RIGHT": QPointF(mr.right() - mw * 0.25, mr.y() + mr.height() * 0.18),
        "BTN_MIDDLE": wheel.center(),
        "BTN_SIDE": QPointF(mr.x(), mr.y() + mr.height() * 0.56),
        "BTN_EXTRA": QPointF(mr.x(), mr.y() + mr.height() * 0.46),
        "BTN_FORWARD": QPointF(mr.x() + mw * 0.12, mr.y() + mr.height() * 0.32),
        "BTN_BACK": QPointF(mr.x() + mw * 0.12, mr.y() + mr.height() * 0.40),
        "BTN_TASK": QPointF(mr.center().x(), mr.y() + mr.height() * 0.30),
    })
    return anchors


class DeviceArt(QWidget):
    def __init__(self, kind="mouse", parent=None):
        super().__init__(parent)
        self.kind = kind
        self.glow = QColor(ACCENT)
        self.setMinimumSize(160, 160)
        self.anchors: dict[str, QPointF] = {}

    def set_glow(self, color: str):
        self.glow = QColor(color)
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        wide = self.kind in ("keyboard", "numpad")
        side = min(self.width() - 20, self.height() * (1.9 if wide else 1.0), 720 if wide else 460)
        h = min(side, self.height())
        r = QRectF((self.width() - side) / 2, (self.height() - h) / 2, side, h)
        self.anchors = paint_device(p, r, self.kind, self.glow)


# ------------------------------------------------------------------ icons


def icon(name: str, color: str = TEXT, size: int = 26) -> QIcon:
    pm = QPixmap(size * 2, size * 2)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.scale(2, 2)
    pen = QPen(QColor(color), 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    p.setPen(pen); p.setBrush(Qt.NoBrush)
    s = size
    c = QPointF(s / 2, s / 2)
    if name == "light":      # bulb
        p.drawEllipse(QPointF(s / 2, s * 0.4), s * 0.24, s * 0.24)
        p.drawLine(QPointF(s * 0.4, s * 0.7), QPointF(s * 0.6, s * 0.7))
        p.drawLine(QPointF(s * 0.42, s * 0.82), QPointF(s * 0.58, s * 0.82))
    elif name == "assign":   # plus in a square
        p.drawRoundedRect(QRectF(s * 0.18, s * 0.18, s * 0.64, s * 0.64), 4, 4)
        p.drawLine(QPointF(s / 2, s * 0.32), QPointF(s / 2, s * 0.68))
        p.drawLine(QPointF(s * 0.32, s / 2), QPointF(s * 0.68, s / 2))
    elif name == "dpi":      # crosshair
        p.drawEllipse(c, s * 0.28, s * 0.28)
        for a in range(4):
            ang = a * math.pi / 2
            p.drawLine(c + QPointF(math.cos(ang) * s * 0.18, math.sin(ang) * s * 0.18),
                       c + QPointF(math.cos(ang) * s * 0.42, math.sin(ang) * s * 0.42))
    elif name == "back":
        p.drawLine(QPointF(s * 0.62, s * 0.25), QPointF(s * 0.38, s / 2))
        p.drawLine(QPointF(s * 0.38, s / 2), QPointF(s * 0.62, s * 0.75))
    elif name == "gear":
        p.drawEllipse(c, s * 0.14, s * 0.14)
        for a in range(8):
            ang = a * math.pi / 4
            p.drawLine(c + QPointF(math.cos(ang) * s * 0.24, math.sin(ang) * s * 0.24),
                       c + QPointF(math.cos(ang) * s * 0.36, math.sin(ang) * s * 0.36))
        p.drawEllipse(c, s * 0.26, s * 0.26)
    elif name == "menu":
        for y in (0.3, 0.5, 0.7):
            p.drawLine(QPointF(s * 0.22, s * y), QPointF(s * 0.78, s * y))
    elif name == "chevron":
        p.drawLine(QPointF(s * 0.3, s * 0.4), QPointF(s / 2, s * 0.6))
        p.drawLine(QPointF(s / 2, s * 0.6), QPointF(s * 0.7, s * 0.4))
    elif name == "logo":     # Gearshift mark: a gear-tooth ring with a shift arrow
        p.setPen(QPen(QColor(ACCENT), 2.2))
        p.drawArc(QRectF(s * 0.15, s * 0.15, s * 0.7, s * 0.7), 60 * 16, 300 * 16)
        p.drawLine(QPointF(s * 0.5, s * 0.5), QPointF(s * 0.82, s * 0.18))
        p.drawLine(QPointF(s * 0.82, s * 0.18), QPointF(s * 0.62, s * 0.2))
        p.drawLine(QPointF(s * 0.82, s * 0.18), QPointF(s * 0.8, s * 0.38))
    p.end()
    return QIcon(pm)


# ------------------------------------------------------------------ battery


class BatteryBadge(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.info = None
        self.setFixedSize(64, 18)

    def set_info(self, info):
        self.info = info
        self.setVisible(bool(info and info.get("percent") is not None))
        self.update()

    def paintEvent(self, _):
        if not self.info:
            return
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        pct = self.info.get("percent") or 0
        col = QColor("#FF5A5A") if pct <= 15 else QColor(TEXT)
        p.setPen(QPen(QColor(MUTED), 1.2)); p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(QRectF(1, 4, 22, 11), 2, 2)
        p.fillRect(QRectF(23, 7, 2, 5), QColor(MUTED))
        p.fillRect(QRectF(3, 6, 18 * pct / 100, 7), col)
        p.setPen(col)
        f = QFont(self.font()); f.setPointSizeF(8.5); p.setFont(f)
        label = f"{pct}%" + (" ⚡" if self.info.get("charging") else "")
        p.drawText(QRectF(29, 0, 40, 18), Qt.AlignVCenter, label)


# ------------------------------------------------------------------ DPI track


class DpiTrack(QWidget):
    """Horizontal DPI scale with draggable level markers; click a marker to make it the default."""
    changed = Signal(list, int)     # levels, default index
    dragging = Signal(int)          # live dpi while dragging

    def __init__(self, parent=None):
        super().__init__(parent)
        self.lo, self.hi, self.step = 100, 25600, 50
        self.levels: list[int] = [800, 1600, 3200]
        self.default = 1
        self.shift: int | None = None
        self._drag = None
        self.setMinimumHeight(110)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setMouseTracking(True)

    def set_range(self, lo, hi, step):
        self.lo, self.hi, self.step = lo, hi, max(1, step)
        self.update()

    def set_levels(self, levels, default, shift=None):
        self.levels, self.default, self.shift = list(levels), default, shift
        self.update()

    # square-root scale: low DPI values (where people actually play) get more room
    def _x(self, dpi):
        f = ((max(dpi, self.lo) - self.lo) / max(1, self.hi - self.lo)) ** 0.5
        return 30 + (self.width() - 60) * f

    def _dpi(self, x):
        f = max(0.0, min(1.0, (x - 30) / max(1, self.width() - 60)))
        v = self.lo + f * f * (self.hi - self.lo)
        v = round(v / self.step) * self.step
        return int(max(self.lo, min(self.hi, v)))

    def paintEvent(self, _):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        y = 60
        p.setPen(QPen(QColor(LINE), 4, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(30, y), QPointF(self.width() - 30, y))
        f = QFont(self.font()); f.setPointSizeF(8); p.setFont(f)
        p.setPen(QColor(MUTED))
        for dpi in [self.lo] + [t for t in (800, 1600, 3200, 6400, 12800, 25600) if self.lo < t < self.hi] + [self.hi]:
            x = self._x(dpi)
            p.drawLine(QPointF(x, y + 10), QPointF(x, y + 14))
            p.drawText(QRectF(x - 30, y + 16, 60, 14), Qt.AlignCenter, f"{int(dpi):,}")
        if self.shift:
            x = self._x(self.shift)
            p.setPen(QPen(QColor("#FFB020"), 2)); p.setBrush(QColor("#FFB020"))
            p.drawPolygon([QPointF(x, y + 6), QPointF(x - 6, y + 16), QPointF(x + 6, y + 16)])
        for i, dpi in enumerate(self.levels):
            x = self._x(dpi)
            is_def = i == self.default
            col = QColor(ACCENT) if is_def else QColor(TEXT)
            p.setPen(QPen(QColor("#0E0F11"), 2)); p.setBrush(col)
            p.drawEllipse(QPointF(x, y), 9 if is_def else 7, 9 if is_def else 7)
            p.setPen(col)
            f.setPointSizeF(9); f.setBold(is_def); p.setFont(f)
            p.drawText(QRectF(x - 40, y - 38, 80, 16), Qt.AlignCenter, f"{dpi:,}")
            f.setBold(False)

    def _hit(self, pos):
        for i, dpi in enumerate(self.levels):
            if abs(pos.x() - self._x(dpi)) < 11 and abs(pos.y() - 60) < 14:
                return i
        return None

    def mousePressEvent(self, ev):
        i = self._hit(ev.position())
        if i is not None:
            self._drag = (i, ev.position().x(), False)

    def mouseMoveEvent(self, ev):
        self.setCursor(Qt.PointingHandCursor if self._hit(ev.position()) is not None else Qt.ArrowCursor)
        if self._drag:
            i, x0, moved = self._drag
            if moved or abs(ev.position().x() - x0) > 3:
                self.levels[i] = self._dpi(ev.position().x())
                self._drag = (i, x0, True)
                self.dragging.emit(self.levels[i])
                self.update()

    def mouseReleaseEvent(self, ev):
        if self._drag:
            i, _, moved = self._drag
            self._drag = None
            if not moved:
                self.default = i
            # keep the default pointing at the same marker after sorting
            val = self.levels[self.default]
            order = sorted(range(len(self.levels)), key=lambda k: self.levels[k])
            self.levels = [self.levels[k] for k in order]
            self.default = self.levels.index(val)
            self.update()
            self.changed.emit(self.levels, self.default)


# ------------------------------------------------------------------ colour picker


class ColorField(QWidget):
    """Hue (x) / saturation (y) spectrum, like a lighting colour field."""
    picked = Signal(QColor)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.color = QColor(ACCENT)
        self.setMinimumSize(240, 150)
        self._cache = None

    def set_color(self, c: QColor):
        self.color = QColor(c); self.update()

    def resizeEvent(self, _):
        self._cache = None

    def _render(self):
        pm = QPixmap(self.size()); pm.fill(Qt.transparent)
        p = QPainter(pm); p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(0, 0, self.width(), self.height())
        hue = QLinearGradient(r.topLeft(), r.topRight())
        for i in range(7):
            hue.setColorAt(i / 6, QColor.fromHsvF((i / 6) % 1.0, 1, 1))
        path = QPainterPath(); path.addRoundedRect(r, 6, 6)
        p.setClipPath(path)
        p.fillRect(r, hue)
        white = QLinearGradient(r.topLeft(), r.bottomLeft())
        white.setColorAt(0, QColor(255, 255, 255, 0)); white.setColorAt(1, QColor(255, 255, 255, 255))
        p.fillRect(r, white)
        p.end()
        return pm

    def paintEvent(self, _):
        if self._cache is None or self._cache.size() != self.size():
            self._cache = self._render()
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        p.drawPixmap(0, 0, self._cache)
        h, s, _, _ = self.color.getHsvF()
        x = max(0.0, h) * self.width(); y = (1 - s) * self.height()
        p.setPen(QPen(Qt.white, 2.5)); p.setBrush(self.color)
        p.drawEllipse(QPointF(x, y), 8, 8)

    def _pick(self, pos):
        h = max(0.0, min(0.999, pos.x() / max(1, self.width())))
        s = max(0.0, min(1.0, 1 - pos.y() / max(1, self.height())))
        self.color = QColor.fromHsvF(h, s, 1.0)
        self.update(); self.picked.emit(self.color)

    def mousePressEvent(self, ev):
        self._pick(ev.position())

    def mouseMoveEvent(self, ev):
        if ev.buttons():
            self._pick(ev.position())


class Swatch(QWidget):
    clicked = Signal(QColor)

    def __init__(self, color: str, parent=None):
        super().__init__(parent)
        self.color = QColor(color)
        self.setFixedSize(26, 26)
        self.setCursor(Qt.PointingHandCursor)

    def paintEvent(self, _):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor(LINE), 1)); p.setBrush(self.color)
        p.drawEllipse(QRectF(2, 2, 22, 22))

    def mousePressEvent(self, _):
        self.clicked.emit(self.color)


# ------------------------------------------------------------------ key capture


def evdev_name(scancode: int) -> str | None:
    """Qt on Linux reports nativeScanCode = evdev keycode + 8 (XKB), layout-independent."""
    from ..evdev_lite import ecodes as e
    n = e.KEY.get(scancode - 8)
    return n[0] if isinstance(n, (list, tuple)) else n


def pretty_key(name: str) -> str:
    if "_0x" in name:                                   # no Linux name: mouse button number
        code = int(name.split("_0x", 1)[1], 16)
        if 0x110 <= code <= 0x11F:
            return f"Button {code - 0x110 + 1}"
        return f"Button {code:#x}"
    btn_n = {"BTN_FORWARD": 6, "BTN_BACK": 7, "BTN_TASK": 8}
    if name in btn_n:
        return f"Button {btn_n[name]}"
    if name.startswith("BTN_") and name[4:].isdigit():  # BTN_0..BTN_9
        return f"Extra button {int(name[4:]) + 1}"
    n = name.replace("KEY_", "").replace("BTN_", "")
    return {"LEFTCTRL": "Ctrl", "RIGHTCTRL": "RCtrl", "LEFTSHIFT": "Shift", "RIGHTSHIFT": "RShift",
            "LEFTALT": "Alt", "RIGHTALT": "AltGr", "LEFTMETA": "Super", "PLAYPAUSE": "Play/Pause",
            "NEXTSONG": "Next track", "PREVIOUSSONG": "Previous track", "VOLUMEUP": "Volume up",
            "VOLUMEDOWN": "Volume down", "MUTE": "Mute", "SIDE": "Back", "EXTRA": "Forward",
            "LEFT": "Left", "RIGHT": "Right", "MIDDLE": "Middle"}.get(n, n.title() if len(n) > 1 else n)


class KeyCapture(QLineEdit):
    """Press a key combo; shows e.g. 'Ctrl + Shift + S', emits evdev names."""
    captured = Signal(list)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setPlaceholderText("Click here and press a key combination")
        self.setReadOnly(True)
        self._held: list[str] = []
        self._combo: list[str] = []

    def keyPressEvent(self, ev):
        if ev.isAutoRepeat():
            return
        n = evdev_name(ev.nativeScanCode())
        if n and n not in self._held:
            if not self._held:
                self._combo = []
            self._held.append(n)
            self._combo.append(n)
            self.setText(" + ".join(pretty_key(k) for k in self._combo))

    def keyReleaseEvent(self, ev):
        if ev.isAutoRepeat():
            return
        n = evdev_name(ev.nativeScanCode())
        if n in self._held:
            self._held.remove(n)
        if not self._held and self._combo:
            self.captured.emit(list(self._combo))

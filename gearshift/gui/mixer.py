"""The Mixer page: Game, Chat, Media, Aux and Mic channels, apps dragged between them."""
from __future__ import annotations

import copy

from PySide6.QtCore import QMimeData, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QHBoxLayout, QLabel, QListWidget,
                               QListWidgetItem, QMenu, QPushButton, QSlider, QVBoxLayout, QWidget)

from ..config import DEFAULT_CONFIG
from ..softeq import BANDS, DB
from .theme import LINE, MUTED, TEXT

OUTPUTS = ("game", "chat", "media", "aux")
LABELS = {"game": "GAME", "chat": "CHAT", "media": "MEDIA", "aux": "AUX", "mic": "MIC"}
COLORS = {"game": "#00B4FF", "chat": "#3DFF6E", "media": "#FF8A00", "aux": "#B14DFF", "mic": "#FF3DAE"}
HINTS = {"game": "Everything you haven't sorted plays here", "chat": "Voice chat: Discord, TeamSpeak, Mumble",
         "media": "Music, videos, browser", "aux": "Anything else you want on its own slider"}
MIME = "application/x-gearshift-app"


def _label(text, obj=None):
    l = QLabel(text)
    if obj:
        l.setObjectName(obj)
    return l


def mixer_settings(config: dict) -> dict:
    m = config.setdefault("mixer", copy.deepcopy(DEFAULT_CONFIG["mixer"]))
    for k, v in DEFAULT_CONFIG["mixer"].items():
        m.setdefault(k, copy.deepcopy(v))
    return m


def channel(config: dict, ch: str) -> dict:
    c = mixer_settings(config)["channels"].setdefault(ch, {})
    c.setdefault("volume", 100)
    c.setdefault("mute", False)
    c.setdefault("eq", None)
    return c


class AppList(QListWidget):
    """Apps in one channel. Drag an app onto another channel to send it there."""
    dropped = Signal(str, str)           # app, channel
    menu_wanted = Signal(str, object)    # app, global position

    def __init__(self, ch: str | None):
        super().__init__()
        self.channel = ch
        self.setDragEnabled(True)
        self.setAcceptDrops(ch is not None)
        self.setDropIndicatorShown(False)
        self.setDragDropMode(QAbstractItemView.DragDrop if ch else QAbstractItemView.DragOnly)
        self.setDefaultDropAction(Qt.CopyAction)
        self.setSelectionMode(QAbstractItemView.SingleSelection)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._menu)
        self.setStyleSheet(f"QListWidget {{ background: transparent; border: 1px dashed {LINE}; border-radius: 4px; }}"
                           "QListWidget::item { padding: 6px 4px; }")

    def mimeTypes(self):
        return [MIME]

    def mimeData(self, items):
        md = QMimeData()
        if items:
            md.setData(MIME, items[0].data(Qt.UserRole).encode())
        return md

    def supportedDropActions(self):
        return Qt.CopyAction | Qt.MoveAction

    def dragEnterEvent(self, e):
        if self.channel and e.mimeData().hasFormat(MIME):
            e.acceptProposedAction()
        else:
            e.ignore()

    def dragMoveEvent(self, e):
        self.dragEnterEvent(e)

    def dropEvent(self, e):
        if not (self.channel and e.mimeData().hasFormat(MIME)):
            e.ignore()
            return
        app = bytes(e.mimeData().data(MIME)).decode()
        e.setDropAction(Qt.CopyAction)
        e.accept()
        self.dropped.emit(app, self.channel)

    def _menu(self, pos):
        item = self.itemAt(pos)
        if item:
            self.menu_wanted.emit(item.data(Qt.UserRole), self.viewport().mapToGlobal(pos))


class Strip(QWidget):
    """One channel: volume, mute, EQ button and (outputs) the apps in it."""

    def __init__(self, ch: str):
        super().__init__()
        self.ch = ch
        self.setObjectName("panel")
        self.setMinimumWidth(190)
        l = QVBoxLayout(self); l.setContentsMargins(16, 16, 16, 16); l.setSpacing(10)
        name = _label(LABELS[ch], "h1"); name.setStyleSheet(f"font-size:18px; color:{COLORS[ch]};")
        l.addWidget(name)
        self.hint = _label(HINTS.get(ch, "Your microphone, as apps hear it"), "muted")
        self.hint.setWordWrap(True); self.hint.setMinimumHeight(34)
        l.addWidget(self.hint)
        row = QHBoxLayout(); row.setSpacing(14)
        self.slider = QSlider(Qt.Vertical); self.slider.setRange(0, 100); self.slider.setFixedHeight(170)
        self.slider.setStyleSheet(f"QSlider::sub-page:vertical {{ background: {LINE}; }}"
                                  f"QSlider::add-page:vertical {{ background: {COLORS[ch]}; border-radius: 2px; }}")
        side = QVBoxLayout(); side.setSpacing(8)
        self.value = _label("100%", "big"); self.value.setStyleSheet("font-size:30px;")
        self.dial = _label("", "muted")
        self.mute = QPushButton("MUTE"); self.mute.setCheckable(True)
        self.eq = QPushButton("EQ"); self.eq.setCheckable(True)
        self.eq.setToolTip("Equalizer for this channel")
        side.addWidget(self.value); side.addWidget(self.dial); side.addStretch(1)
        side.addWidget(self.mute); side.addWidget(self.eq)
        row.addWidget(self.slider); row.addLayout(side, 1)
        l.addLayout(row)
        if ch in OUTPUTS:
            l.addWidget(_label("APPS", "h2"))
            self.apps = AppList(ch)
            self.apps.setMinimumHeight(150)
            l.addWidget(self.apps, 1)
        else:
            self.apps = None
            l.addWidget(_label("DEVICE", "h2"))
            self.device = _label("", "muted"); self.device.setWordWrap(True)
            l.addWidget(self.device)
            note = _label("Apps that record from \u201cMic (Gearshift)\u201d hear it with this volume and EQ. "
                          "It is the default input while the mixer is on.", "muted")
            note.setWordWrap(True)
            l.addWidget(note)
            l.addStretch(1)

    def show_volume(self, c: dict, dial: int | None):
        self.slider.blockSignals(True); self.slider.setValue(int(c["volume"])); self.slider.blockSignals(False)
        self.value.setText(f"{int(c['volume'])}%")
        self.mute.blockSignals(True); self.mute.setChecked(bool(c["mute"])); self.mute.blockSignals(False)
        self.value.setStyleSheet(f"font-size:30px; color:{MUTED if c['mute'] else TEXT};")
        self.eq.setText("EQ \u2022" if c.get("eq") is not None else "EQ")
        self.dial.setText(f"ChatMix dial {dial}%" if dial is not None else "")


class EqPanel(QWidget):
    """The equalizer of the channel whose EQ button is down."""
    changed = Signal()

    def __init__(self):
        super().__init__()
        from .pages import EQ_PRESETS, hz_label
        self.presets = EQ_PRESETS
        self.setObjectName("panel")
        l = QVBoxLayout(self); l.setContentsMargins(20, 14, 20, 14); l.setSpacing(8)
        top = QHBoxLayout()
        self.title = _label("", "h2")
        self.on = QCheckBox("Use the equalizer")
        self.preset = QComboBox(); self.preset.addItem("Preset…", None)
        for name in EQ_PRESETS:
            self.preset.addItem(name, name)
        top.addWidget(self.title); top.addSpacing(20); top.addWidget(self.on); top.addWidget(self.preset); top.addStretch(1)
        l.addLayout(top)
        bands = QHBoxLayout(); bands.setSpacing(18)
        self.sliders = []
        for hz in BANDS:
            sl = QSlider(Qt.Vertical); sl.setRange(-DB, DB); sl.setFixedHeight(120)
            val = _label("0 dB", "muted"); val.setAlignment(Qt.AlignCenter)
            name = _label(hz_label(hz), "h2"); name.setAlignment(Qt.AlignCenter)
            col = QVBoxLayout(); col.setSpacing(4)
            col.addWidget(val); col.addWidget(sl, 0, Qt.AlignHCenter); col.addWidget(name)
            bands.addLayout(col)
            sl.valueChanged.connect(lambda v, lab=val: lab.setText(f"{v:+d} dB" if v else "0 dB"))
            sl.valueChanged.connect(self._moved)
            self.sliders.append(sl)
        bands.addStretch(1)
        l.addLayout(bands)
        self.c = None
        self._loading = False
        self.on.toggled.connect(self._toggled)
        self.preset.activated.connect(self._preset)

    def load(self, ch: str, c: dict):
        self.c = c
        self.title.setText(f"EQUALIZER \u00b7 {LABELS[ch]}")
        self.title.setStyleSheet(f"color:{COLORS[ch]};")
        self._loading = True
        self.on.setChecked(c.get("eq") is not None)
        self._show(c.get("eq"))
        self._loading = False

    def _show(self, gains):
        was, self._loading = self._loading, True
        g = list(gains or [])
        for i, sl in enumerate(self.sliders):
            sl.setValue(int(g[i]) if i < len(g) else 0)
            sl.setEnabled(gains is not None)
        self.preset.setEnabled(gains is not None)
        self._loading = was

    def _toggled(self, on):
        if self._loading or self.c is None:
            return
        self.c["eq"] = [sl.value() for sl in self.sliders] if on else None
        self._show(self.c["eq"])
        self.changed.emit()

    def _preset(self, _i):
        name = self.preset.currentData()
        if not name or self.c is None:
            return
        self.c["eq"] = [max(-DB, min(DB, self.presets[name](hz))) for hz in BANDS]
        self._show(self.c["eq"])
        self.preset.setCurrentIndex(0)
        self.changed.emit()

    def _moved(self, _v):
        if self._loading or self.c is None or self.c.get("eq") is None:
            return
        self.c["eq"] = [sl.value() for sl in self.sliders]
        self.changed.emit()


class MixerPage(QWidget):
    def __init__(self, store):
        super().__init__()
        self.store = store
        self.st: dict = {}
        self._sig = None
        self._eq_ch = None
        l = QVBoxLayout(self); l.setContentsMargins(40, 24, 40, 24); l.setSpacing(14)

        head = QHBoxLayout(); head.setSpacing(16)
        head.addWidget(_label("MIXER", "h1"))
        self.enabled = QCheckBox("Use the mixer"); self.enabled.toggled.connect(self._enable)
        head.addWidget(self.enabled)
        head.addStretch(1)
        head.addWidget(_label("OUTPUT", "h2"))
        self.output = QComboBox(); self.output.setMinimumWidth(240); self.output.activated.connect(self._device)
        head.addWidget(self.output)
        head.addSpacing(10)
        head.addWidget(_label("MICROPHONE", "h2"))
        self.mic = QComboBox(); self.mic.setMinimumWidth(240); self.mic.activated.connect(self._device)
        head.addWidget(self.mic)
        l.addLayout(head)
        self.note = _label("", "muted"); self.note.setWordWrap(True)
        l.addWidget(self.note)

        strips = QHBoxLayout(); strips.setSpacing(12)
        self.strips: dict[str, Strip] = {}
        for ch in OUTPUTS + ("mic",):
            s = Strip(ch)
            s.slider.valueChanged.connect(lambda v, c=ch: self._volume(c, v))
            s.mute.toggled.connect(lambda on, c=ch: self._mute(c, on))
            s.eq.clicked.connect(lambda _=False, c=ch: self._eq_open(c))
            if s.apps:
                s.apps.dropped.connect(self.move)
                s.apps.menu_wanted.connect(self._app_menu)
            strips.addWidget(s, 1)
            self.strips[ch] = s
        self.strip_box = QWidget(); self.strip_box.setLayout(strips)
        l.addWidget(self.strip_box, 1)

        self.eq_panel = EqPanel(); self.eq_panel.hide()
        self.eq_panel.changed.connect(self._eq_changed)
        l.addWidget(self.eq_panel)

        self.other_box = QWidget()
        ol = QHBoxLayout(self.other_box); ol.setContentsMargins(0, 0, 0, 0); ol.setSpacing(12)
        ol.addWidget(_label("PLAYING ELSEWHERE", "h2"))
        self.other = AppList(None); self.other.setFlow(QListWidget.LeftToRight); self.other.setFixedHeight(44)
        self.other.menu_wanted.connect(self._app_menu)
        ol.addWidget(self.other, 1)
        l.addWidget(self.other_box)
        self.other_box.setToolTip("Apps that picked an output themselves. Drag one onto a channel to bring it in.")

        self.timer = QTimer(self, interval=1000)
        self.timer.timeout.connect(self.refresh)
        store.config_changed.connect(self.load)

    # ------------------------------------------------------------------ lifecycle
    def showEvent(self, ev):
        super().showEvent(ev)
        self.load()
        self.refresh()
        self.timer.start()

    def hideEvent(self, ev):
        super().hideEvent(ev)
        self.timer.stop()

    def refresh(self):
        st = self.store.call("mixer_status")
        if isinstance(st, dict) and "outputs" in st:
            self.st = st
            self._show_status()

    @property
    def m(self) -> dict:
        return mixer_settings(self.store.config)

    def load(self):
        m = self.m
        self.enabled.blockSignals(True); self.enabled.setChecked(bool(m["enabled"])); self.enabled.blockSignals(False)
        dial = (self.st or {}).get("dial") or {}
        for ch, s in self.strips.items():
            s.show_volume(channel(self.store.config, ch), dial.get(ch) if ch in ("game", "chat") else None)
        if self._eq_ch:
            self.eq_panel.load(self._eq_ch, channel(self.store.config, self._eq_ch))
        self._show_status(force=True)

    # ------------------------------------------------------------------ status
    def _fill(self, combo: QComboBox, devs: list, chosen, used):
        names = {d["name"]: d["description"] for d in devs}
        default_text = "Default"
        if used and not chosen and used in names:
            default_text = f"Default ({names[used]})"
        items = [(default_text, None)] + [(d["description"], d["name"]) for d in devs]
        if chosen and chosen not in names:
            items.append((f"{chosen} (not connected)", chosen))
        if [(combo.itemText(i), combo.itemData(i)) for i in range(combo.count())] != items:
            combo.blockSignals(True)
            combo.clear()
            for text, data in items:
                combo.addItem(text, data)
            combo.blockSignals(False)
        combo.setCurrentIndex(max(0, combo.findData(chosen)) if chosen else 0)

    def _show_status(self, force=False):
        st, m = self.st or {}, self.m
        avail = st.get("available", True)
        self._fill(self.output, st.get("outputs") or [], m.get("output"), st.get("output"))
        self._fill(self.mic, st.get("inputs") or [], m.get("mic"), st.get("mic"))
        on = bool(m["enabled"]) and avail
        self.enabled.setEnabled(avail)
        if not avail:
            self.note.setText("The mixer needs PipeWire (pipewire, pw-dump, pw-cli and pw-metadata).")
        elif not m["enabled"]:
            self.note.setText("Switch the mixer on to get Game, Chat, Media and Aux outputs and a Mic input, each "
                              "with its own volume and equalizer. Works with any headset or speakers.")
        else:
            self.note.setText("Drag apps between channels; Gearshift remembers where each app goes. "
                              "Right-click an app for more. Apps you haven't sorted play in Game.")
        self.strip_box.setEnabled(on)
        self.eq_panel.setEnabled(on)
        dial = st.get("dial") or {}
        for ch in ("game", "chat"):
            self.strips[ch].dial.setText(f"ChatMix dial {dial[ch]}%" if ch in dial else "")
        mic = self.mic.currentText() if m.get("mic") else (st.get("mic") or "")
        names = {d["name"]: d["description"] for d in st.get("inputs") or []}
        self.strips["mic"].device.setText(names.get(st.get("mic"), mic) or "-")
        streams = st.get("streams") or []
        apps = m["apps"]
        sig = (tuple((s["app"], s["label"], s.get("channel"), s.get("device")) for s in streams),
               tuple(sorted(apps.items())), on)
        if sig == self._sig and not force:
            return
        self._sig = sig
        playing = {}
        for s in streams:
            playing.setdefault(s["app"], s)
        for ch in OUTPUTS:
            lst = self.strips[ch].apps
            lst.clear()
            for app, s in playing.items():
                if s.get("channel") == ch:
                    self._add(lst, app, s["label"], s.get("media") or "")
            for app, want in sorted(apps.items()):
                if want == ch and app not in playing:
                    self._add(lst, app, app, "", idle=True)
        self.other.clear()
        for app, s in playing.items():
            if s.get("channel") is None:
                self._add(self.other, app, f"{s['label']}  \u2192  {s.get('device') or '?'}", "")
        self.other_box.setVisible(self.other.count() > 0)

    @staticmethod
    def _add(lst: QListWidget, app: str, text: str, tip: str, idle=False):
        it = QListWidgetItem(text + ("  (not playing)" if idle else ""))
        it.setData(Qt.UserRole, app)
        it.setToolTip(tip or app)
        if idle:
            f = QFont(); f.setItalic(True); it.setFont(f)
            it.setForeground(QColor(MUTED))
        lst.addItem(it)

    # ------------------------------------------------------------------ edits
    def _commit(self):
        self.store.commit()

    def _enable(self, on):
        self.m["enabled"] = bool(on)
        self._commit()

    def _device(self, _i):
        self.m["output"] = self.output.currentData()
        self.m["mic"] = self.mic.currentData()
        self._commit()

    def _volume(self, ch, v):
        channel(self.store.config, ch)["volume"] = int(v)
        self.strips[ch].value.setText(f"{v}%")
        self.store.save_later()          # live: no need to redraw the page for every step

    def _mute(self, ch, on):
        channel(self.store.config, ch)["mute"] = bool(on)
        self._commit()

    def _eq_open(self, ch):
        if self._eq_ch == ch:
            self._eq_ch = None
        else:
            self._eq_ch = ch
            self.eq_panel.load(ch, channel(self.store.config, ch))
        for c, s in self.strips.items():
            s.eq.blockSignals(True); s.eq.setChecked(c == self._eq_ch); s.eq.blockSignals(False)
        self.eq_panel.setVisible(self._eq_ch is not None)

    def _eq_changed(self):
        ch = self._eq_ch
        if ch:
            self.strips[ch].eq.setText("EQ \u2022" if channel(self.store.config, ch).get("eq") is not None else "EQ")
        self.store.save_later()

    def move(self, app: str, ch: str | None):
        """Send an app to a channel (None: back to the default, Game) and remember it."""
        apps = self.m["apps"]
        if ch is None:
            apps.pop(app, None)
        else:
            apps[app] = ch
        for s in (self.st or {}).get("streams") or []:     # show it there right away
            if s["app"] == app:
                s["channel"] = ch or "game"
        self._commit()

    def _app_menu(self, app, pos):
        menu = QMenu(self)
        for ch in OUTPUTS:
            a = menu.addAction(f"Send to {LABELS[ch].title()}")
            a.triggered.connect(lambda _=False, c=ch: self.move(app, c))
        if app in self.m["apps"]:
            menu.addSeparator()
            a = menu.addAction("Forget (play in Game)")
            a.triggered.connect(lambda: self.move(app, None))
        menu.exec(pos)

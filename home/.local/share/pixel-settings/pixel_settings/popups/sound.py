"""sound: output volume + mute, output device, microphone level + mute, input device."""
import json
import threading
import time

from gi.repository import GLib, Gtk

from .. import ui
from ..core import run_out, spawn, which

TITLE = "sound"
ICON = 0xF057E
WIDTH = 360

I_VOL = 0xF057E
I_VOL_OFF = 0xF0581
I_MIC = 0xF036C
I_MIC_OFF = 0xF036D
I_MIXER = 0xF0493
STEPS = list(range(0, 101, 5))
COALESCE_MS = 80
QUIET_S = 0.5

ui.add_css("""
.snd-row { padding: 2px 6px; }
.snd-mute { min-width: 0; padding: 2px 6px; }
.snd-mute.off .icon { color: @textFaint; }
""")


def _pct(vol):
    try:
        return round(sum(int(c["value_percent"].rstrip("%")) for c in vol.values()) / len(vol))
    except (AttributeError, ValueError, ZeroDivisionError, KeyError):
        return 0


def _short(desc):
    """'500 Series ... (HD Audio) HDMI / DisplayPort 3 Output' -> 'hdmi / displayport 3 output'."""
    d = desc.lower()
    tail = d.split(")", 1)[1].strip() if "(hd audio)" in d else ""
    return tail or d


def _is_monitor(src):
    return src.get("name", "").endswith(".monitor") or src.get("monitor_of_sink") not in (None, "", "n/a")


def read_state():
    """All sound state from pactl (tens of ms: call it from a thread)."""
    def lst(kind):
        try:
            return json.loads(run_out(["pactl", "-f", "json", "list", kind]) or "[]")
        except ValueError:
            return []
    sinks = lst("sinks")
    sources = [s for s in lst("sources") if not _is_monitor(s)]
    dsink = run_out(["pactl", "get-default-sink"]).strip()
    dsrc = run_out(["pactl", "get-default-source"]).strip()

    def find(items, name):
        return next((d for d in items if d.get("name") == name), {})
    s, m = find(sinks, dsink), find(sources, dsrc)
    return {
        "sinks": [(d["name"], d.get("description") or d["name"]) for d in sinks],
        "sources": [(d["name"], d.get("description") or d["name"]) for d in sources],
        "sink": dsink, "source": dsrc,
        "sink_desc": s.get("description") or dsink or "no output",
        "vol": _pct(s.get("volume", {})), "mute": bool(s.get("mute")),
        "mic": _pct(m.get("volume", {})), "mic_mute": bool(m.get("mute")),
    }


def set_volume(target, pct):
    run_out(["pactl", f"set-{target}-volume", f"@DEFAULT_{target.upper()}@", f"{int(pct)}%"])


def toggle_mute(target):
    run_out(["pactl", f"set-{target}-mute", f"@DEFAULT_{target.upper()}@", "toggle"])


def _bg(fn, then=None):
    def run():
        r = fn()
        if then:
            GLib.idle_add(lambda: (then(r), False)[1])
    threading.Thread(target=run, daemon=True).start()


class Level:
    """Mute button + meter for the default sink/source; drag writes are coalesced."""

    def __init__(self, ctx, target, text, cp_on, cp_off, busy):
        self.target, self.cp_on, self.cp_off, self.busy = target, cp_on, cp_off, busy
        self.dragging = False
        self.pending = None
        self.timer = 0
        self.muted = False
        self.mute_btn = Gtk.Button(valign=Gtk.Align.END)
        self.mute_btn.add_css_class("btn")
        self.mute_btn.add_css_class("snd-mute")
        self.mute_icon = ui.icon(cp_on)
        self.mute_btn.set_child(self.mute_icon)
        self.mute_btn.set_tooltip_text("mute")
        self.mute_btn.connect("clicked", self._mute)
        self.meter = ui.Meter(ctx, text, STEPS, 0, fmt=lambda v: f"{v}%", on_change=self._changed)
        self.meter.set_hexpand(True)
        drag = Gtk.GestureDrag()
        drag.connect("drag-begin", lambda *a: setattr(self, "dragging", True))
        drag.connect("drag-end", self._released)
        self.meter.area.add_controller(drag)
        self.widget = ui.hbox(self.mute_btn, self.meter)

    def show(self, pct, muted):
        self.meter.set_value(pct)
        self.muted = muted
        self.mute_icon.set_label(chr(self.cp_off if muted else self.cp_on))
        (self.mute_btn.add_css_class if muted else self.mute_btn.remove_css_class)("off")

    def _mute(self, _b):
        self.busy()
        self.show(self.meter.value, not self.muted)
        _bg(lambda: toggle_mute(self.target))

    def _changed(self, v):
        self.busy()
        self.pending = v
        if not self.timer:  # first change goes out now, the rest at most every COALESCE_MS
            self._flush()
            self.timer = GLib.timeout_add(COALESCE_MS, self._tick)

    def _tick(self):
        if self.pending is None:
            self.timer = 0
            return False
        self._flush()
        return True

    def _flush(self):
        v, self.pending = self.pending, None
        if v is not None:
            _bg(lambda: set_volume(self.target, v))

    def _released(self, *_a):
        self.dragging = False
        self.busy()
        self.pending = self.meter.value  # final value on release
        self._flush()


class DeviceList:
    """One row per device; the default is accent-filled. Click -> pactl set-default-<kind>."""

    def __init__(self, kind, refresh):
        self.kind, self.refresh = kind, refresh
        self.box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.shown = None

    def show(self, items, current):
        key = (tuple(items), current)
        if key == self.shown:
            return
        self.shown = key
        while (c := self.box.get_first_child()):
            self.box.remove(c)
        if not items:
            self.box.append(ui.hint(f"no {self.kind}s"))
        for name, desc in items:
            b = Gtk.Button()
            b.add_css_class("btn")
            b.add_css_class("snd-row")
            if name == current:
                b.add_css_class("primary")
            lbl = ui.label(_short(desc), ellipsize=True)
            lbl.set_max_width_chars(1)  # take the card's width, never widen it
            lbl.set_hexpand(True)
            b.set_child(lbl)
            b.set_tooltip_text(name)
            b.connect("clicked", self._pick, name)
            self.box.append(b)

    def _pick(self, _b, name):
        _bg(lambda: run_out(["pactl", f"set-default-{self.kind}", name]), lambda _r: self.refresh())


def build(ctx, popup):
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
    last = [0.0]
    loading = [False]

    def busy():
        last[0] = time.monotonic()

    out = Level(ctx, "sink", "volume", I_VOL, I_VOL_OFF, busy)
    mic = Level(ctx, "source", "microphone", I_MIC, I_MIC_OFF, busy)

    def apply(st):
        loading[0] = False
        if out.dragging or mic.dragging or time.monotonic() - last[0] < QUIET_S:
            return
        popup.set_subtitle(_short(st["sink_desc"]))
        out.show(st["vol"], st["mute"])
        mic.show(st["mic"], st["mic_mute"])
        sinks.show(st["sinks"], st["sink"])
        sources.show(st["sources"], st["source"])

    def refresh():
        if not loading[0]:
            loading[0] = True
            _bg(read_state, apply)
        return True

    sinks = DeviceList("sink", refresh)
    sources = DeviceList("source", refresh)

    box.append(out.widget)
    box.append(ui.section("output"))
    box.append(sinks.box)
    box.append(ui.section("input"))
    box.append(mic.widget)
    box.append(sources.box)

    mixer = ui.button("mixer", None, I_MIXER)
    mixer.set_hexpand(True)
    mixer.set_margin_top(4)
    if not which("pavucontrol"):
        mixer.set_sensitive(False)
        mixer.set_tooltip_text("pavucontrol is not installed")
    mixer.connect("clicked", lambda _b: (popup.close(), spawn("pavucontrol")))
    box.append(mixer)

    apply(read_state())  # first paint inline (a few pactl calls) so the card opens filled
    popup.every(1000, refresh)
    return box

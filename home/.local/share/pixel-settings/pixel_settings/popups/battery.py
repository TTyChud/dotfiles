"""battery: charge, time left, health, power draw, cycles; screen brightness."""
import re
import threading

from gi.repository import GLib, Gtk

from .. import ui
from ..core import run_out, which

TITLE = "battery"
ICON = 0xF0079
WIDTH = 340

I_SUN = 0xF00E0
CELLS = 20
BRIGHT_STEPS = list(range(5, 101, 5))
COALESCE_MS = 80
STATES = {"charging": "charging", "discharging": "discharging", "fully-charged": "full",
          "pending-charge": "on ac", "pending-discharge": "on ac"}

ui.add_css("""
.bat-pct { color: @accent; font-size: 1.6em; }
.bat-time { color: @textFaint; }
""")


def _num(text):
    m = re.search(r"[-\d.]+", text or "")
    try:
        return float(m.group()) if m else None
    except ValueError:
        return None


def read_battery():
    """upower's view of the first battery as {key: value} ({} when there is none)."""
    dev = next((d for d in run_out(["upower", "-e"]).split() if "BAT" in d), None)
    if not dev:
        return {}
    info = {}
    for line in run_out(["upower", "-i", dev]).splitlines():
        k, sep, v = line.partition(":")
        if sep and v.strip():
            info.setdefault(k.strip(), v.strip())
    return info if info.get("present", "yes") == "yes" and "percentage" in info else {}


def read_brightness():
    """Current backlight percent, or None without a backlight."""
    if not which("brightnessctl"):
        return None
    parts = run_out(["brightnessctl", "-m", "--class=backlight"]).strip().splitlines()
    parts = parts[0].split(",") if parts else []
    return int(parts[3].rstrip("%")) if len(parts) > 3 and parts[3].rstrip("%").isdigit() else None


def set_brightness(pct):
    run_out(["brightnessctl", "--class=backlight", "set", f"{int(pct)}%"])


def _bg(fn, then=None):
    def run():
        r = fn()
        if then:
            GLib.idle_add(lambda: (then(r), False)[1])
    threading.Thread(target=run, daemon=True).start()


class Cells(Gtk.DrawingArea):
    """Read-only cell meter, drawn like ui.Meter."""

    def __init__(self, ctx, n):
        super().__init__(content_height=10, hexpand=True)
        self.ctx, self.n, self.frac = ctx, n, 0.0
        self.set_draw_func(self._draw)
        ctx.on_palette(self.queue_draw)

    def set_fraction(self, frac):
        self.frac = max(0.0, min(1.0, frac))
        self.queue_draw()

    def _draw(self, area, cr, w, h):
        gap = 3
        cw = (w - gap * (self.n - 1)) / self.n
        lit = round(self.frac * self.n)
        for i in range(self.n):
            cr.set_source_rgba(*self.ctx.color("accent" if i < lit else "surfaceHi"))
            x = round(i * (cw + gap))
            cr.rectangle(x, 0, round((i + 1) * (cw + gap) - gap) - x, h)
            cr.fill()


def build(ctx, popup):
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)

    # battery block
    bat = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
    pct = ui.label("", "bat-pct")
    left = ui.label("", "bat-time", xalign=1.0)
    left.set_hexpand(True)
    left.set_valign(Gtk.Align.END)
    bat.append(ui.hbox(pct, left))
    cells = Cells(ctx, CELLS)
    bat.append(cells)
    grid, vals = ui.kv_grid([("health", ""), ("power draw", ""), ("cycles", "")])
    grid.set_margin_top(4)
    bat.append(grid)
    box.append(bat)

    # brightness block
    light = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
    light.append(ui.section("screen"))
    state = {"pending": None, "timer": 0, "dragging": False}

    def flush():
        v, state["pending"] = state["pending"], None
        if v is not None:
            _bg(lambda: set_brightness(v))

    def tick():
        if state["pending"] is None:
            state["timer"] = 0
            return False
        flush()
        return True

    def changed(v):
        state["pending"] = v
        if not state["timer"]:
            flush()
            state["timer"] = GLib.timeout_add(COALESCE_MS, tick)

    meter = ui.Meter(ctx, "brightness", BRIGHT_STEPS, 50, fmt=lambda v: f"{v}%", on_change=changed)
    drag = Gtk.GestureDrag()
    drag.connect("drag-begin", lambda *a: state.update(dragging=True))
    drag.connect("drag-end", lambda *a: (state.update(dragging=False, pending=meter.value), flush()))
    meter.area.add_controller(drag)
    light.append(ui.hbox(ui.icon(I_SUN), meter))
    box.append(light)

    def apply(res):
        info, bright = res
        bat.set_visible(bool(info))
        light.set_visible(bright is not None)
        if bright is not None and not state["dragging"] and state["pending"] is None:
            meter.set_value(bright)
        if not info:
            popup.set_subtitle("no battery")
            return
        p = _num(info.get("percentage")) or 0
        st = info.get("state", "")
        popup.set_subtitle(STATES.get(st, st or "unknown"))
        pct.set_label(f"{p:.0f}%")
        cells.set_fraction(p / 100)
        if "time to empty" in info:
            left.set_label(f"{info['time to empty']} left")
        elif "time to full" in info:
            left.set_label(f"{info['time to full']} to full")
        else:
            left.set_label("")
        full, design = _num(info.get("energy-full")), _num(info.get("energy-full-design"))
        vals["health"].set_label(f"{full / design * 100:.0f}%  ({full:.1f} / {design:.1f} wh)"
                                 if full and design else "-")
        rate = _num(info.get("energy-rate"))
        vals["power draw"].set_label(f"{rate:.1f} w" if rate is not None else "-")
        vals["cycles"].set_label(info.get("charge-cycles") if _num(info.get("charge-cycles")) else "-")

    def read():
        return read_battery(), read_brightness()

    def refresh():
        _bg(read, apply)
        return True

    apply(read())  # first paint inline so the card opens filled
    popup.every(5000, refresh)
    return box

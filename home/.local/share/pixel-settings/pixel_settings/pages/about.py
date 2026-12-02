"""about: what this is, live numbers about the session, a RAM meter like yami's bottom bar."""
import json
import threading

from gi.repository import GLib, Gtk

from .. import ui
from ..core import run_out, theme

CELLS = 24
REFRESH_S = 2

ui.add_css("""
.about-title { margin-bottom: -4px; }
.about-ram { margin-top: 10px; }
""")


def rss():
    try:
        with open("/proc/self/status") as f:
            for line in f:
                if line.startswith("VmRSS:"):
                    return f"{int(line.split()[1]) / 1024:.1f} MB"
    except (OSError, ValueError, IndexError):
        pass
    return "?"


def uptime():
    try:
        with open("/proc/uptime") as f:
            sec = int(float(f.read().split()[0]))
    except (OSError, ValueError, IndexError):
        return "?"
    return f"{sec // 3600}h {sec % 3600 // 60}m"


def ram_used():
    """System RAM in use, 0..1, from /proc/meminfo (total - available)."""
    info = {}
    try:
        with open("/proc/meminfo") as f:
            for line in f:
                k, v = line.split(":", 1)
                info[k] = int(v.split()[0])
    except (OSError, ValueError):
        return 0.0
    total = info.get("MemTotal", 0)
    return (total - info.get("MemAvailable", total)) / total if total else 0.0


def slow_values():
    """The two subprocess calls of a refresh; runs off the main thread."""
    try:
        wins = str(len(json.loads(run_out(["niri", "msg", "-j", "windows"], timeout=1) or "x")))
    except ValueError:
        wins = "?"
    notifs = run_out(["swaync-client", "-sw", "-c"], timeout=1).strip() or "?"
    return wins, notifs


class RamBar(Gtk.DrawingArea):
    """24 cells, accent for the used share of RAM, surfaceHi for the rest. Not interactive."""

    def __init__(self, ctx):
        super().__init__(content_height=10, hexpand=True)
        self.ctx = ctx
        self.used = 0.0
        self.set_draw_func(self._draw)
        ctx.on_palette(self.queue_draw)

    def set_used(self, used):
        self.used = used
        self.queue_draw()

    def _draw(self, area, cr, w, h):
        gap = 3
        cw = (w - gap * (CELLS - 1)) / CELLS
        lit = round(self.used * CELLS)
        for i in range(CELLS):
            cr.set_source_rgba(*self.ctx.color("accent" if i < lit else "surfaceHi"))
            x = round(i * (cw + gap))
            cr.rectangle(x, 0, round((i + 1) * (cw + gap) - gap) - x, h)
            cr.fill()


def build(ctx):
    pg = ui.page()
    title = ui.label("PIXEL", "big", "accent", "about-title")
    pg.append(title)
    pg.append(ui.label("pixel-settings — the control panel of this pixel rice", "faint"))

    niri_v = run_out(["niri", "--version"], timeout=1).strip() or "not found"
    grid, vals = ui.kv_grid([
        ("settings memory", ""),
        ("uptime", ""),
        ("niri", niri_v),
        ("windows", "…"),
        ("notifications in history", "…"),
        ("palette", ""),
        ("settings", "~/.config/pixel/settings.json"),
        ("commands", "pixel-theme · pixel-settings"),
    ])
    grid.set_margin_top(10)
    pg.append(grid)

    bar = RamBar(ctx)
    ram = ui.label("", "meter-val", xalign=1.0)
    ram.set_size_request(70, -1)
    ram_row = ui.hbox(bar, ram, spacing=10)
    ram_row.add_css_class("about-ram")
    pg.append(ram_row)

    pg.append(ui.section("keyboard"))
    keys, _ = ui.kv_grid([
        ("tab / shift+tab", "next / previous control"),
        ("enter / space", "press the focused control"),
        ("arrows", "sliders, lists, grids, bar modules, screens"),
        ("↑ ↓ in the sidebar", "previous / next page"),
        ("ctrl+tab / ctrl+pgdn", "next page (with shift / pgup: previous)"),
        ("alt+1 … alt+0", "go to page 1 … 10"),
        ("esc / ctrl+w", "close"),
    ])
    pg.append(keys)

    state = {"timer": 0, "busy": False}

    def show_slow(res):
        state["busy"] = False
        vals["windows"].set_label(res[0])
        vals["notifications in history"].set_label(res[1])
        return False

    def show_palette():
        acc = ctx.settings["accent"]
        name = acc if acc in theme.PRESETS else "custom"
        vals["palette"].set_label(f"{name} {ctx.palette.get('accent', '')}")

    def refresh():
        vals["settings memory"].set_label(rss())
        vals["uptime"].set_label(uptime())
        show_palette()
        used = ram_used()
        bar.set_used(used)
        ram.set_label(f"ram {round(used * 100)}%")
        if not state["busy"]:
            state["busy"] = True
            threading.Thread(target=lambda: GLib.idle_add(show_slow, slow_values()), daemon=True).start()
        return True

    def start(*_a):
        if not state["timer"]:
            refresh()
            state["timer"] = GLib.timeout_add_seconds(REFRESH_S, refresh)

    def stop(*_a):
        if state["timer"]:
            GLib.source_remove(state["timer"])
            state["timer"] = 0

    pg.connect("map", start)
    pg.connect("unmap", stop)
    pg.connect("unrealize", stop)
    ctx.on_palette(show_palette)
    return pg

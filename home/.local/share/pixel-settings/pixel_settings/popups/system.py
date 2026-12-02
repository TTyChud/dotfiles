"""system: live cpu, memory and temperature graphs, the root disk, a process viewer launcher."""
import os
from collections import deque
from pathlib import Path

from gi.repository import GLib, Gtk

from .. import ui
from ..core import spawn, which

TITLE = "system"
ICON = 0xF035B
WIDTH = 360

SAMPLE_MS = 1000
GRAPH_H = 60
BAR_W, BAR_GAP = 3, 1   # history bar cells
DISK_CELLS = 24
HISTORY = 400           # samples kept; more than a graph this wide shows

I_CPU = 0xF0EE0         # cpu-64-bit
I_MEM = 0xF035B         # memory
I_TEMP = 0xF050F        # thermometer
I_DISK = 0xF02CA        # harddisk
I_PROC = 0xF0128        # chart-line

ui.add_css("""
.sys-sec { padding-bottom: 8px; border-bottom: 1px solid @border; }
.sys-sec .icon, .sys-name { color: @textFaint; }
.sys-val { color: @accent; }
.sys-disk { margin-top: 2px; }
""")


# ── readings (cheap /proc and /sys reads: fine on the main loop) ────────────
def cpu_times():
    """(busy, total) jiffies from the first line of /proc/stat."""
    try:
        with open("/proc/stat") as f:
            v = [int(x) for x in f.readline().split()[1:]]
    except (OSError, ValueError):
        return None
    idle = v[3] + (v[4] if len(v) > 4 else 0)  # idle + iowait
    total = sum(v[:8])                          # guest time is already in user/nice
    return total - idle, total


def memory():
    """(used, total) in kB: total - available."""
    info = {}
    try:
        with open("/proc/meminfo") as f:
            for line in f:
                k, v = line.split(":", 1)
                info[k] = int(v.split()[0])
    except (OSError, ValueError):
        return None
    total = info.get("MemTotal", 0)
    return (total - info.get("MemAvailable", total), total) if total else None


def temp_sensor():
    """The CPU package sensor (coretemp/k10temp/zenpower temp1), else thermal_zone0."""
    for hw in sorted(Path("/sys/class/hwmon").glob("hwmon*")):
        try:
            name = (hw / "name").read_text().strip()
        except OSError:
            continue
        if name in ("coretemp", "k10temp", "zenpower") and (hw / "temp1_input").exists():
            return hw / "temp1_input"
    zone = Path("/sys/class/thermal/thermal_zone0/temp")
    return zone if zone.exists() else None


def read_temp(path):
    try:
        return int(path.read_text()) / 1000
    except (OSError, ValueError, AttributeError):
        return None


def disk_used(mount="/"):
    """Used share of the filesystem as df counts it (reserved blocks excluded)."""
    try:
        st = os.statvfs(mount)
    except OSError:
        return None
    used = st.f_blocks - st.f_bfree
    room = used + st.f_bavail
    return used / room if room else None


def uptime():
    try:
        with open("/proc/uptime") as f:
            sec = int(float(f.read().split()[0]))
    except (OSError, ValueError, IndexError):
        return ""
    return f"up {sec // 3600}h {sec % 3600 // 60}m"


# ── history: recorded by the resident app, so the graphs are full the moment the popup opens ──
_hist = {"cpu": deque(maxlen=HISTORY), "mem": deque(maxlen=HISTORY), "temp": deque(maxlen=HISTORY)}
_rec = {"timer": 0, "cpu": None, "sensor": None, "text": {}}


def start_recording():
    """Sample cpu/memory/temperature once a second from now on (three tiny file reads)."""
    if _rec["timer"]:
        return
    _rec["sensor"] = temp_sensor()
    _rec["cpu"] = cpu_times()
    _record()
    _rec["timer"] = GLib.timeout_add(SAMPLE_MS, _record)


def _record():
    now = cpu_times()
    prev, _rec["cpu"] = _rec["cpu"], now
    if now and prev and now[1] > prev[1]:
        share = (now[0] - prev[0]) / (now[1] - prev[1])
        _hist["cpu"].append(max(0.0, min(1.0, share)))
        _rec["text"]["cpu"] = f"{round(share * 100)}%"
    mem = memory()
    if mem:
        used, total = mem
        _hist["mem"].append(used / total)
        _rec["text"]["mem"] = f"{used / 1048576:.1f} / {total / 1048576:.1f} GB"
    t = read_temp(_rec["sensor"])
    if t is None:
        _rec["text"]["temp"] = "n/a"
    else:
        _hist["temp"].append(max(0.0, min(1.0, t / 100)))
        _rec["text"]["temp"] = f"{round(t)}°C"
    return True


# ── widgets ─────────────────────────────────────────────────────────────────
class Graph(Gtk.DrawingArea):
    """History of 0..1 samples as thin bar cells, newest on the right; a surfaceHi baseline."""

    def __init__(self, ctx, history=None):
        super().__init__(content_height=GRAPH_H, hexpand=True)
        self.ctx = ctx
        self.history = history if history is not None else deque(maxlen=HISTORY)
        self.set_draw_func(self._draw)
        ctx.on_palette(self.queue_draw)

    def push(self, value):
        self.history.append(max(0.0, min(1.0, value)))
        self.queue_draw()

    def _draw(self, area, cr, w, h):
        step = BAR_W + BAR_GAP
        slots = (w + BAR_GAP) // step
        cr.set_source_rgba(*self.ctx.color("surfaceHi"))
        for k in range(slots):
            cr.rectangle(w - (k + 1) * step + BAR_GAP, h - 1, BAR_W, 1)
        cr.fill()
        cr.set_source_rgba(*self.ctx.color("accent"))
        for k, v in enumerate(reversed(self.history)):
            if k >= slots:
                break
            bar = round(v * (h - 2))
            if bar:
                cr.rectangle(w - (k + 1) * step + BAR_GAP, h - 2 - bar, BAR_W, bar)
        cr.fill()


class Cells(Gtk.DrawingArea):
    """DISK_CELLS cells, accent for the used share, surfaceHi for the rest. Not interactive."""

    def __init__(self, ctx):
        super().__init__(content_height=10, hexpand=True, valign=Gtk.Align.CENTER)
        self.ctx = ctx
        self.used = 0.0
        self.set_draw_func(self._draw)
        ctx.on_palette(self.queue_draw)

    def set_used(self, used):
        self.used = used
        self.queue_draw()

    def _draw(self, area, cr, w, h):
        gap = 2
        cw = (w - gap * (DISK_CELLS - 1)) / DISK_CELLS
        lit = round(self.used * DISK_CELLS)
        for i in range(DISK_CELLS):
            cr.set_source_rgba(*self.ctx.color("accent" if i < lit else "surfaceHi"))
            x = round(i * (cw + gap))
            cr.rectangle(x, 0, round((i + 1) * (cw + gap) - gap) - x, h)
            cr.fill()


def section(ctx, cp, name):
    """`icon name ........ value` over a graph; returns (box, value label, graph)."""
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
    box.add_css_class("sys-sec")
    val = ui.label("…", "sys-val", xalign=1.0)
    val.set_hexpand(True)
    box.append(ui.hbox(ui.icon(cp), ui.label(name, "sys-name"), val, spacing=6))
    graph = Graph(ctx)
    box.append(graph)
    return box, val, graph


def viewer():
    """kitty running the best process viewer installed."""
    for prog in ("btop", "htop", "top"):
        if which(prog):
            return ["kitty", "-e", prog]
    return None


def build(ctx, popup):
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
    popup.set_subtitle(uptime())

    cpu_box, cpu_val, cpu_graph = section(ctx, I_CPU, "cpu")
    mem_box, mem_val, mem_graph = section(ctx, I_MEM, "memory")
    tmp_box, tmp_val, tmp_graph = section(ctx, I_TEMP, "temperature")
    for b in (cpu_box, mem_box, tmp_box):
        box.append(b)

    cells = Cells(ctx)
    disk_val = ui.label("", "sys-val", xalign=1.0)
    disk_val.set_size_request(36, -1)
    disk = ui.hbox(ui.label("disk /", "sys-name"), cells, disk_val, spacing=10)
    disk.add_css_class("sys-disk")
    box.append(disk)

    argv = viewer()
    procs = ui.button("processes", None, I_PROC)
    procs.set_hexpand(True)
    if not which("kitty") or argv is None:
        procs.set_sensitive(False)
        procs.set_tooltip_text("kitty is not installed")

    def open_viewer(_b):
        popup.close()
        spawn(*argv)

    procs.connect("clicked", open_viewer)
    box.append(procs)

    start_recording()
    for key, g in (("cpu", cpu_graph), ("mem", mem_graph), ("temp", tmp_graph)):
        g.history = _hist[key]
    n = {"i": 0}

    def refresh():
        txt = _rec["text"]
        cpu_val.set_label(txt.get("cpu", "…"))
        mem_val.set_label(txt.get("mem", "…"))
        tmp_val.set_label(txt.get("temp", "…"))
        for g in (cpu_graph, mem_graph, tmp_graph):
            g.queue_draw()
        if n["i"] % 10 == 0:  # disk and uptime move slowly: every 10 s
            d = disk_used()
            cells.set_used(d or 0.0)
            disk_val.set_label("?" if d is None else f"{round(d * 100)}%")
            popup.set_subtitle(uptime())
        n["i"] += 1
        return True

    refresh()
    popup.every(SAMPLE_MS, refresh)
    return box

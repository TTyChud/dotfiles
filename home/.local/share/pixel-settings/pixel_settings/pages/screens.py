"""screens: arrange the outputs, pick mode / scale / rotation / VRR.

Apply runs `niri msg output …` for what changed, then a timed confirm bar reverts unless kept.
Keep writes ~/.config/niri/outputs.kdl (included at the end of config.kdl; niri reloads it).
The layout, snapping, diff and KDL helpers are pure functions; the GTK page is `Screens`.
"""
import copy
import math
import os
import re
import subprocess
import threading
from pathlib import Path

from gi.repository import Gdk, GLib, Gtk, PangoCairo

from .. import ui
from ..core import niri_json

OUTPUTS_KDL = Path.home() / ".config/niri/outputs.kdl"
HEADER = "// written by pixel-settings → screens"
CONFIRM_S = 15
I_MONITOR = 0xF0379

SCALES = [1.0, 1.25, 1.5, 1.75, 2.0, 2.5, 3.0]
TRANSFORMS = ["normal", "90", "180", "270", "flipped", "flipped-90", "flipped-180", "flipped-270"]
ROTATED = {"90", "270", "flipped-90", "flipped-270"}
VRR = [("off", "off"), ("on", "on"), ("ondemand", "on demand")]
FIELDS = ("mode", "scale", "transform", "position", "vrr")

ui.add_css("""
button.scr-tab {
  all: unset;
  padding: 3px 10px;
  color: @textDim;
  border: 1px solid transparent;
}
button.scr-tab:hover { background: @surfaceHi; color: @text; }
button.scr-tab.active { background: @accent; border-color: @accent; color: @onAccent; }
.scr-editor button.row:disabled { opacity: 0.4; }
.scr-confirm { background: @surface; border: 1px solid @accent; padding: 4px 4px 4px 10px; }
""")


# ── pure helpers (no GTK) ───────────────────────────────────────────────────
def norm_transform(t):
    """niri IPC transform name (Normal, _90, Flipped90, …) -> CLI/KDL name (normal, 90, flipped-90)."""
    t = str(t or "normal").lower().replace("-", "").lstrip("_")
    if t.startswith("flipped") and len(t) > 7:
        return "flipped-" + t[7:]
    return t


def logical_size(st):
    """Logical size niri gives an output: mode size, rotated, divided by the scale."""
    w, h = st["w"], st["h"]
    if st["transform"] in ROTATED:
        w, h = h, w
    return round(w / st["scale"]), round(h / st["scale"])


def parse_outputs(data, ondemand=()):
    """niri `outputs` JSON -> ({name: info}, {name: state}). A state is what apply/keep act on."""
    infos, states = {}, {}
    for name in sorted(data or {}):
        o = data[name]
        modes = []
        for m in o.get("modes") or []:
            k = (m["width"], m["height"], m["refresh_rate"])
            if k not in modes:
                modes.append(k)
        pref = next(((m["width"], m["height"], m["refresh_rate"]) for m in o.get("modes") or [] if m.get("is_preferred")),
                    modes[0] if modes else (1920, 1080, 60000))
        infos[name] = {"make": o.get("make") or "", "model": o.get("model") or "",
                       "phys": o.get("physical_size"), "modes": modes, "preferred": pref,
                       "vrr_supported": bool(o.get("vrr_supported"))}
        lg = o.get("logical")
        cm = o.get("current_mode")
        if lg and cm is not None and 0 <= cm < len(o["modes"]):
            m = o["modes"][cm]
            vrr = "ondemand" if name in ondemand else ("on" if o.get("vrr_enabled") else "off")
            states[name] = {"enabled": True, "w": m["width"], "h": m["height"], "r": m["refresh_rate"],
                            "scale": float(lg["scale"]), "transform": norm_transform(lg["transform"]),
                            "x": int(lg["x"]), "y": int(lg["y"]), "vrr": vrr}
        else:
            states[name] = {"enabled": False, "w": pref[0], "h": pref[1], "r": pref[2], "scale": 1.0,
                            "transform": "normal", "x": 0, "y": 0, "vrr": "off"}
    return infos, states


def fmt_scale(s):
    return f"{s:g}"


def fmt_rate(r):
    return f"{r / 1000:.3f}"


def field_args(st, field):
    if field == "mode":
        return ["mode", f"{st['w']}x{st['h']}@{fmt_rate(st['r'])}"]
    if field == "scale":
        return ["scale", fmt_scale(st["scale"])]
    if field == "transform":
        return ["transform", st["transform"]]
    if field == "position":
        return ["position", "set", str(st["x"]), str(st["y"])]
    if st["vrr"] == "ondemand":
        return ["vrr", "on", "--on-demand"]
    return ["vrr", st["vrr"]]


def commands(a, b):
    """`niri msg output NAME …` argument lists that take an output from state a to state b."""
    if not b["enabled"]:
        return [["off"]] if a["enabled"] else []
    out = [] if a["enabled"] else [["on"]]
    for f in FIELDS:
        if not a["enabled"] or field_args(a, f) != field_args(b, f):
            out.append(field_args(b, f))
    return out


def rects_of(states):
    """{name: (x, y, w, h)} in logical pixels for the enabled outputs."""
    return {n: (st["x"], st["y"], *logical_size(st)) for n, st in states.items() if st["enabled"]}


def overlaps(a, b):
    return a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3]


def _slide(v, o, olen, length, thr):
    """Free coordinate along a shared edge: keep some edge in common, snap to aligned ends/centre."""
    m = max(1, min(length, olen) // 8)
    v = max(o - length + m, min(o + olen - m, v))
    t = min((o, o + olen - length, o + (olen - length) // 2), key=lambda t: abs(v - t))
    return t if abs(v - t) <= thr else v


def snap(rects, name, x, y):
    """Nearest position to (x, y) where `name` sits flush against another output without overlapping any.
    With no other output (or no free spot) it stays where it was."""
    w, h = rects[name][2:]
    others = [r for n, r in rects.items() if n != name]
    if not others:
        return rects[name][:2]
    thr = max(32, min(w, h) // 8)
    cands = []
    for ox, oy, ow, oh in others:
        ty = _slide(y, oy, oh, h, thr)
        cands += [(ox - w, ty), (ox + ow, ty)]
        tx = _slide(x, ox, ow, w, thr)
        cands += [(tx, oy - h), (tx, oy + oh)]
    free = [c for c in cands if not any(overlaps((c[0], c[1], w, h), r) for r in others)]
    if not free:
        return rects[name][:2]
    return min(free, key=lambda c: (c[0] - x) ** 2 + (c[1] - y) ** 2)


def layout(rects, width, height, margin=16, max_scale=1 / 12):
    """(scale, ox, oy): canvas = ox + logical_x * scale, everything centred and fitting."""
    if not rects:
        return max_scale, width / 2, height / 2
    x0 = min(r[0] for r in rects.values())
    y0 = min(r[1] for r in rects.values())
    x1 = max(r[0] + r[2] for r in rects.values())
    y1 = max(r[1] + r[3] for r in rects.values())
    s = min(max_scale, (width - 2 * margin) / max(1, x1 - x0), (height - 2 * margin) / max(1, y1 - y0))
    return s, (width - (x1 - x0) * s) / 2 - x0 * s, (height - (y1 - y0) * s) / 2 - y0 * s


def kdl_blocks(text):
    """{name: block_text} for every top-level `output "NAME" { … }` in a KDL file."""
    out = {}
    for m in re.finditer(r'(?m)^[ \t]*output\s+"((?:[^"\\]|\\.)*)"\s*\{', text):
        depth, i = 1, m.end()
        while i < len(text) and depth:
            depth += {"{": 1, "}": -1}.get(text[i], 0)
            i += 1
        out[m.group(1).replace('\\"', '"').replace("\\\\", "\\")] = text[m.start():i].strip()
    return out


def read_ondemand(path=OUTPUTS_KDL):
    try:
        text = path.read_text()
    except OSError:
        return set()
    return {n for n, b in kdl_blocks(text).items() if re.search(r"variable-refresh-rate[^\n]*on-demand=true", b)}


def kdl_quote(s):
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def kdl_block(name, st):
    if not st["enabled"]:
        return f"output {kdl_quote(name)} {{\n    off\n}}"
    lines = [f'mode "{st["w"]}x{st["h"]}@{fmt_rate(st["r"])}"', f"scale {fmt_scale(st['scale'])}",
             f'transform "{st["transform"]}"', f"position x={st['x']} y={st['y']}"]
    if st["vrr"] == "on":
        lines.append("variable-refresh-rate")
    elif st["vrr"] == "ondemand":
        lines.append("variable-refresh-rate on-demand=true")
    return f"output {kdl_quote(name)} {{\n" + "".join(f"    {ln}\n" for ln in lines) + "}"


def kdl_text(states, old_text=""):
    """outputs.kdl for `states`; blocks of outputs that are not connected now are kept."""
    blocks = [kdl_block(n, st) for n, st in states.items()]
    blocks += [b for n, b in kdl_blocks(old_text).items() if n not in states]
    return HEADER + "\n// niri reloads this file by itself (it is included at the end of config.kdl)\n\n" \
        + "\n\n".join(blocks) + "\n"


def write_atomic(path, text):
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(text)
    os.replace(tmp, path)


def diagonal_in(phys):
    try:
        w, h = phys
        return round(math.hypot(w, h) / 25.4) if w and h else None
    except (TypeError, ValueError):
        return None


def niri_output(name, args):
    try:
        r = subprocess.run(["niri", "msg", "output", name, *args], capture_output=True, text=True, timeout=5)
        return None if r.returncode == 0 else (r.stderr or r.stdout).strip() or f"{name}: failed"
    except (OSError, subprocess.TimeoutExpired) as e:
        return str(e)


def first_error(text):
    """The most specific message of a miette report from `niri validate` (its last `× …` line)."""
    text = re.sub(r"\x1b\[[0-9;]*m", "", text or "")
    found = re.findall(r"×\s*(.+)", text)
    if found:
        return found[-1].strip()[:200]
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    return lines[-1][:200] if lines else "niri validate failed"


# ── page ────────────────────────────────────────────────────────────────────
class Screens:
    def __init__(self, ctx):
        self.ctx = ctx
        self.infos, self.cur, self.pending = {}, {}, {}
        self.ondemand = read_ondemand()
        self.sel = None
        self.busy = False
        self.confirm = None      # (states before apply, ondemand before apply) while the bar counts down
        self.countdown = 0
        self.timer = 0
        self.drag = None         # (name, x0, y0) while dragging
        self.view = None         # layout frozen during a drag
        self.tabs = {}
        self.root = self._build()
        self.load(niri_json("outputs"))
        if ctx.window is not None:
            ctx.window.connect("close-request", self._closing)

    # ── widgets ──
    def _build(self):
        pg = ui.page()
        pg.append(ui.section("screens — drag them (or arrow keys) to arrange", first=True))

        self.area = Gtk.DrawingArea(content_height=148, hexpand=True, focusable=True)
        self.area.set_draw_func(self._draw)
        drag = Gtk.GestureDrag()
        drag.connect("drag-begin", self._drag_begin)
        drag.connect("drag-update", self._drag_update)
        drag.connect("drag-end", self._drag_end)
        self.area.add_controller(drag)
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self._key)
        self.area.add_controller(keys)
        self.ctx.on_palette(self.area.queue_draw)
        frame = Gtk.Box()
        frame.add_css_class("frame")
        frame.append(self.area)
        pg.append(frame)

        self.editor = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.editor.add_css_class("scr-editor")
        self.tabbox = Gtk.Box(spacing=6)
        self.editor.append(self.tabbox)
        self.info = ui.label("", "faint", ellipsize=True)
        self.editor.append(self.info)

        self.c_res = ui.Chooser("resolution", [], None, self._pick_res)
        self.c_rate = ui.Chooser("refresh rate", [], None, self._pick_rate)
        self.c_scale = ui.Chooser("scale", [], None, lambda v: self._set(scale=v))
        self.c_rot = ui.Chooser("rotation", [(t, "none" if t == "normal" else t) for t in TRANSFORMS],
                                "normal", lambda v: self._set(transform=v))
        self.t_on = ui.Toggle("enabled", True, self._toggle_on)
        self.t_on.set_valign(Gtk.Align.CENTER)
        self.c_vrr = ui.Chooser("VRR", VRR, "off", lambda v: self._set(vrr=v))
        self.no_vrr = ui.label("VRR: not supported", "faint")
        vrr_slot = Gtk.Box()
        vrr_slot.append(self.c_vrr)
        vrr_slot.append(self.no_vrr)
        self.c_vrr.set_hexpand(True)
        self.editor.append(ui.grid2(self.c_res, self.c_rate, self.c_scale, self.c_rot, self.t_on, vrr_slot))
        self.hint = ui.hint("")
        self.editor.append(self.hint)
        pg.append(self.editor)

        self.msg = ui.label("", "faint", wrap=True)
        pg.append(self.msg)
        pg.append(Gtk.Box(vexpand=True))

        self.bar = Gtk.Box(spacing=6)
        self.bar.add_css_class("scr-confirm")
        self.bar_lbl = ui.label("")
        self.bar_lbl.set_hexpand(True)
        self.bar.append(self.bar_lbl)
        self.bar.append(ui.button("keep", self.keep, ui.I_CHECK, primary=True))
        self.bar.append(ui.button("revert", self.revert, ui.I_RELOAD))
        self.bar.set_visible(False)
        pg.append(self.bar)

        self.b_reset = ui.button("reset", self.reset, ui.I_RELOAD)
        self.b_apply = ui.button("apply", self.apply, ui.I_CHECK, primary=True)
        for b in (self.b_reset, self.b_apply):
            b.set_size_request(120, -1)
        row = ui.hbox(self.b_reset, self.b_apply)
        row.set_halign(Gtk.Align.END)
        pg.append(row)
        return pg

    def _tab(self, name):
        b = Gtk.Button()
        b.add_css_class("scr-tab")
        b.set_size_request(180, -1)
        ic = ui.icon(I_MONITOR)
        inner = ui.hbox(ic, ui.label(name), spacing=6)
        inner.set_halign(Gtk.Align.CENTER)
        b.set_child(inner)
        b.connect("clicked", lambda _b: self.select(name))
        self.tabbox.append(b)
        self.tabs[name] = (b, ic)

    # ── state ──
    def load(self, data):
        self.infos, self.cur = parse_outputs(data, self.ondemand)
        self.pending = copy.deepcopy(self.cur)
        if self.sel not in self.cur:
            self.sel = next((n for n, st in self.cur.items() if st["enabled"]), next(iter(self.cur), None))
        while (child := self.tabbox.get_first_child()) is not None:
            self.tabbox.remove(child)
        self.tabs = {}
        for name in self.cur:
            self._tab(name)
        self.sync()

    def changed(self):
        return any(commands(self.cur[n], self.pending[n]) for n in self.cur)

    def select(self, name):
        self.sel = name
        self.sync()

    def sync(self):
        self.area.queue_draw()
        frozen = self.busy or self.confirm is not None
        self.editor.set_sensitive(not frozen)
        dirty = not frozen and self.changed()
        self.b_apply.set_sensitive(dirty)
        self.b_reset.set_sensitive(dirty)
        for n, (b, ic) in self.tabs.items():
            (b.add_css_class if n == self.sel else b.remove_css_class)("active")
            ic.set_label(chr(I_MONITOR if self.pending[n]["enabled"] else ui.I_CLOSE))
        if self.sel is None:
            self.info.set_label("niri reports no outputs")
            for w in (self.c_res, self.c_rate, self.c_scale, self.c_rot, self.t_on, self.c_vrr):
                w.set_sensitive(False)
            return
        info, st = self.infos[self.sel], self.pending[self.sel]
        diag = diagonal_in(info["phys"])
        self.info.set_label(" ".join(x for x in (info["make"], info["model"]) if x) + (f' · {diag}"' if diag else ""))

        sizes = sorted({(w, h) for w, h, _ in info["modes"]} | {(st["w"], st["h"])},
                       key=lambda m: (m[0] * m[1], m[0]), reverse=True)
        self.c_res.set_options([(m, f"{m[0]}×{m[1]}") for m in sizes], (st["w"], st["h"]))
        rates = sorted({r for w, h, r in info["modes"] if (w, h) == (st["w"], st["h"])} | {st["r"]}, reverse=True)
        rounded = [round(r / 1000) for r in rates]
        self.c_rate.set_options([(r, f"{round(r / 1000)} Hz" if rounded.count(round(r / 1000)) == 1
                                  else f"{r / 1000:.2f} Hz") for r in rates], st["r"])
        scales = sorted(set(SCALES) | {st["scale"]})
        self.c_scale.set_options([(s, fmt_scale(s)) for s in scales], st["scale"])
        self.c_rot.set_value(st["transform"])
        self.t_on.set_active(st["enabled"])
        self.t_on.set_sensitive(True)
        self.c_vrr.set_value(st["vrr"])
        self.c_vrr.set_visible(info["vrr_supported"])
        self.no_vrr.set_visible(not info["vrr_supported"])
        for w in (self.c_res, self.c_rate, self.c_scale, self.c_rot, self.c_vrr):
            w.set_sensitive(st["enabled"])
        if not st["enabled"]:
            self.hint.set_label("off — turn it on to pick a mode")
        elif float(st["scale"]).is_integer():
            self.hint.set_label("integer scale — crisp pixels")
        else:
            self.hint.set_label("fractional scale — pixel fonts get blurry")

    def say(self, text, warn=False):
        self.msg.set_label(text)
        (self.msg.add_css_class if warn else self.msg.remove_css_class)("warn")
        (self.msg.remove_css_class if warn else self.msg.add_css_class)("faint")

    def _set(self, **kw):
        st = self.pending[self.sel]
        size = logical_size(st)
        st.update(kw)
        if st["enabled"] and logical_size(st) != size:
            st["x"], st["y"] = snap(rects_of(self.pending), self.sel, st["x"], st["y"])
        self.sync()

    def _pick_res(self, m):
        st = self.pending[self.sel]
        rates = [r for w, h, r in self.infos[self.sel]["modes"] if (w, h) == m]
        r = min(rates, key=lambda r: (abs(r - st["r"]), -r)) if rates else st["r"]
        self._set(w=m[0], h=m[1], r=r)

    def _pick_rate(self, r):
        self._set(r=r)

    def _toggle_on(self, on):
        st = self.pending[self.sel]
        if not on and not any(s["enabled"] for n, s in self.pending.items() if n != self.sel):
            self.t_on.set_active(True)
            self.say("the last enabled screen stays on", warn=True)
            return
        if on and not st["enabled"]:
            others = rects_of(self.pending)
            st.update(enabled=True)
            st["x"] = max((r[0] + r[2] for r in others.values()), default=0)
            st["y"] = min((r[1] for r in others.values()), default=0)
        else:
            st["enabled"] = on
        self.say("")
        self.sync()

    def reset(self):
        self.pending = copy.deepcopy(self.cur)
        self.say("")
        self.sync()

    # ── canvas ──
    def _draw(self, area, cr, width, height):
        rects = rects_of(self.pending)
        s, ox, oy = self.view or layout(rects, width, height)
        order = sorted(rects, key=lambda n: n == self.sel)
        for name in order:
            x, y, w, h = rects[name]
            rx, ry = round(ox + x * s), round(oy + y * s)
            rw, rh = max(2, round(w * s)), max(2, round(h * s))
            sel = name == self.sel
            cr.set_source_rgba(*self.ctx.color("accent", 0.55 if sel else 0.25))
            cr.rectangle(rx, ry, rw, rh)
            cr.fill()
            cr.set_source_rgba(*self.ctx.color("accent" if sel else "border"))
            cr.set_line_width(1)
            cr.rectangle(rx + 0.5, ry + 0.5, rw - 1, rh - 1)
            cr.stroke()
            st = self.pending[name]
            lines = [(name, "text"), (f"{st['w']}×{st['h']}", "textDim" if sel else "textFaint")]
            lays = [(area.create_pango_layout(t), c) for t, c in lines]
            sizes = [lay.get_pixel_size() for lay, _ in lays]
            if sum(h for _, h in sizes) + 2 > rh - 4:
                lays, sizes = lays[:1], sizes[:1]
            ty = ry + (rh - sum(h for _, h in sizes) - 2 * (len(sizes) - 1)) / 2
            for (lay, c), (tw, th) in zip(lays, sizes):
                cr.set_source_rgba(*self.ctx.color(c))
                cr.move_to(round(rx + (rw - tw) / 2), round(ty))
                PangoCairo.show_layout(cr, lay)
                ty += th + 2

    def _hit(self, px, py):
        rects = rects_of(self.pending)
        s, ox, oy = layout(rects, self.area.get_width(), self.area.get_height())
        for name in sorted(rects, key=lambda n: n != self.sel):
            x, y, w, h = rects[name]
            if ox + x * s <= px <= ox + (x + w) * s and oy + y * s <= py <= oy + (y + h) * s:
                return name
        return None

    def _drag_begin(self, g, x, y):
        if self.busy or self.confirm is not None:
            return
        name = self._hit(x, y)
        if name is None:
            return
        self.sel = name
        st = self.pending[name]
        self.view = layout(rects_of(self.pending), self.area.get_width(), self.area.get_height())
        self.drag = (name, st["x"], st["y"])
        self.sync()

    def _drag_update(self, g, dx, dy):
        if self.drag is None:
            return
        name, x0, y0 = self.drag
        s = self.view[0]
        self.pending[name]["x"] = x0 + round(dx / s)
        self.pending[name]["y"] = y0 + round(dy / s)
        self.area.queue_draw()

    def _drag_end(self, g, dx, dy):
        if self.drag is None:
            return
        name, x0, y0 = self.drag
        self.drag = self.view = None
        st = self.pending[name]
        if (st["x"], st["y"]) != (x0, y0):
            st["x"], st["y"] = x0, y0
            rects = rects_of(self.pending)
            s = layout(rects, self.area.get_width(), self.area.get_height())[0]
            st["x"], st["y"] = snap(rects, name, x0 + round(dx / s), y0 + round(dy / s))
        self.sync()

    def _key(self, _ctrl, keyval, _code, state):
        """Arrows move the selected screen: along the edge it shares, or over to that side of the others."""
        d = {Gdk.KEY_Left: (-1, 0), Gdk.KEY_Right: (1, 0), Gdk.KEY_Up: (0, -1), Gdk.KEY_Down: (0, 1)}.get(keyval)
        if d is None or state & (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.ALT_MASK | Gdk.ModifierType.SUPER_MASK):
            return False
        rects = rects_of(self.pending)
        if self.busy or self.confirm is not None or self.sel not in rects:
            return True
        others = [r for n, r in rects.items() if n != self.sel]
        if not others:
            return True
        x, y, w, h = rects[self.sel]
        step = max(32, min(w, h) // 4)
        pos = tuple(snap(rects, self.sel, x + d[0] * step, y + d[1] * step))
        if pos == (x, y):  # no room that way along this edge: jump to that side of the others
            tx = (min(o[0] for o in others) - w if d[0] < 0 else
                  max(o[0] + o[2] for o in others) if d[0] > 0 else x)
            ty = (min(o[1] for o in others) - h if d[1] < 0 else
                  max(o[1] + o[3] for o in others) if d[1] > 0 else y)
            pos = tuple(snap(rects, self.sel, tx, ty))
        self.pending[self.sel]["x"], self.pending[self.sel]["y"] = pos
        self.sync()
        return True

    # ── apply / confirm / keep ──
    def _run(self, cmds, done):
        """Run [(name, args), …] off the main loop, re-read the outputs, then done(errors) on it."""
        self.busy = True
        self.sync()

        def work():
            errs = [e for name, args in cmds if (e := niri_output(name, args))]
            data = niri_json("outputs")
            GLib.idle_add(finish, errs, data)

        def finish(errs, data):
            self.busy = False
            if data is not None:
                self.load(data)
            done(errs)
            self.sync()
            return False

        threading.Thread(target=work, daemon=True).start()

    def _diff(self, a, b):
        return [(n, args) for n in b if n in a for args in commands(a[n], b[n])]

    def apply(self):
        cmds = self._diff(self.cur, self.pending)
        if not cmds:
            return
        before = (copy.deepcopy(self.cur), set(self.ondemand))
        self.ondemand = {n for n, st in self.pending.items() if st["enabled"] and st["vrr"] == "ondemand"}

        def done(errs):
            self.confirm = before
            self.countdown = CONFIRM_S
            self._tick_label()
            self.bar.set_visible(True)
            self.timer = GLib.timeout_add_seconds(1, self._tick)
            self.say("; ".join(errs), warn=True) if errs else self.say("")

        self._run(cmds, done)

    def _tick_label(self):
        self.bar_lbl.set_label(f"keep these settings? reverting in {self.countdown} s")

    def _tick(self):
        self.countdown -= 1
        if self.countdown <= 0:
            self.timer = 0
            self.revert()
            return False
        self._tick_label()
        return True

    def _end_confirm(self):
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = 0
        self.bar.set_visible(False)
        before, self.confirm = self.confirm, None
        return before

    def revert(self):
        if self.confirm is None:
            return
        (old, old_od) = self._end_confirm()
        cmds = self._diff(self.cur, old)
        self.ondemand = old_od
        self._run(cmds, lambda errs: self.say("; ".join(errs), warn=True) if errs else self.say("reverted"))

    def keep(self):
        if self.confirm is None:
            return
        self._end_confirm()
        states = copy.deepcopy(self.cur)
        self.busy = True
        self.sync()

        def work():
            GLib.idle_add(kept, self._persist(states))

        def kept(err):
            self.busy = False
            self.say(err, warn=True) if err else self.say(f"saved to {OUTPUTS_KDL.name}")
            self.sync()
            return False

        threading.Thread(target=work, daemon=True).start()

    def _persist(self, states):
        """Write outputs.kdl; on a failed `niri validate` put the previous file back. -> error text or None."""
        try:
            old = OUTPUTS_KDL.read_text() if OUTPUTS_KDL.exists() else None
            bak = OUTPUTS_KDL.with_name(OUTPUTS_KDL.name + ".bak")
            if old is not None and not old.startswith(HEADER) and not bak.exists():
                write_atomic(bak, old)
            write_atomic(OUTPUTS_KDL, kdl_text(states, old or ""))
        except OSError as e:
            return f"could not write {OUTPUTS_KDL}: {e}"
        try:
            r = subprocess.run(["niri", "validate"], capture_output=True, text=True, timeout=10)
            ok, err = r.returncode == 0, r.stderr + r.stdout
        except (OSError, subprocess.TimeoutExpired) as e:
            ok, err = False, str(e)
        if ok:
            return None
        try:
            if old is None:
                OUTPUTS_KDL.unlink()
            else:
                write_atomic(OUTPUTS_KDL, old)
        except OSError:
            pass
        return "niri validate: " + first_error(err) + " — outputs.kdl restored"

    def _closing(self, _w):
        """Closing the window mid-confirm reverts, as the timeout would."""
        if self.confirm is not None:
            old, self.ondemand = self._end_confirm()
            for name, args in self._diff(self.cur, old):
                niri_output(name, args)
        return False


def build(ctx):
    return Screens(ctx).root

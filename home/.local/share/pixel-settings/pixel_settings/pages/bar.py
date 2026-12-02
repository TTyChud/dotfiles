"""bar: which waybar modules sit in the left / center / right zones (drag and drop), and how they look."""
from gi.repository import Gdk, GLib, GObject, Gtk

from .. import ui
from ..core import theme

ZONES = ("left", "center", "right")

NAMES = {
    "logo": "app menu", "workspaces": "workspaces", "window": "window title", "tray": "tray", "cpu": "cpu",
    "memory": "memory", "temperature": "temperature", "disk": "disk", "network": "network", "clock": "clock",
    "battery": "battery", "backlight": "backlight", "sound": "sound", "notifications": "notifications",
    "settings": "settings", "power": "power",
}

ui.add_css("""
.zone {
  background: @bg;
  border: 1px solid @border;
  padding: 4px;
  min-height: 22px;
}
.zone.drop { border-color: @accent; }
.zone-name { color: @accent; margin-top: 7px; }
.chip {
  background: @surface;
  border: 1px solid @border;
  padding: 0 2px 0 5px;
  min-height: 20px;
}
.chip .icon { font-size: 16px; }
.chip .grip { color: @textFaint; }
.chip.dragging { opacity: 0.35; }
button.chip { all: unset; background: @surface; border: 1px solid @border; padding: 0 3px 0 5px; min-height: 20px; }
button.chip:hover { background: @surfaceHi; border-color: @dim; }
button.chip:hover .plus { color: @accent; }
button.chip-x { all: unset; color: @textDim; padding: 0 1px; }
button.chip-x:hover { color: @accent; }
.chip .plus { color: @textDim; }
""")


class WrapBox(Gtk.Widget):
    """Children flow left to right and wrap like words (a FlowBox would align them into columns).
    Remembers where each child went so drops can find their insertion index."""

    def __init__(self, spacing=4):
        super().__init__()
        self.spacing = spacing
        self.kids = []
        self._rects = []

    def add(self, w):
        w.set_parent(self)
        self.kids.append(w)
        self.queue_resize()

    def clear(self):
        for w in self.kids:
            w.unparent()
        self.kids, self._rects = [], []
        self.queue_resize()

    def do_dispose(self):
        self.clear()
        super().do_dispose()

    def do_get_request_mode(self):
        return Gtk.SizeRequestMode.HEIGHT_FOR_WIDTH

    def _layout(self, width):
        rects, x, y, line_h = [], 0, 0, 0
        for k in self.kids:
            w = min(k.measure(Gtk.Orientation.HORIZONTAL, -1)[1], width)
            h = k.measure(Gtk.Orientation.VERTICAL, w)[1]
            if x > 0 and x + w > width:
                x, y, line_h = 0, y + line_h + self.spacing, 0
            rects.append((x, y, w, h))
            x += w + self.spacing
            line_h = max(line_h, h)
        return rects, (y + line_h if rects else 0)

    def do_measure(self, orientation, for_size):
        if orientation == Gtk.Orientation.HORIZONTAL:
            widths = [k.measure(orientation, -1) for k in self.kids]
            mn = max((m[0] for m in widths), default=0)
            nat = sum(m[1] for m in widths) + self.spacing * max(0, len(widths) - 1)
            return mn, nat, -1, -1
        _, h = self._layout(for_size if for_size >= 0 else 1 << 30)
        return h, h, -1, -1

    def do_size_allocate(self, width, height, baseline):
        self._rects, _ = self._layout(width)
        for k, (x, y, w, h) in zip(self.kids, self._rects):
            r = Gdk.Rectangle()
            r.x, r.y, r.width, r.height = x, y, w, h
            k.size_allocate(r, -1)

    def index_at(self, px, py):
        """Insertion index for a drop at (px, py), in reading order."""
        for i, (x, y, w, h) in enumerate(self._rects):
            if py < y or (py < y + h and px < x + w / 2):
                return i
        return len(self._rects)


def build(ctx):
    s = ctx.settings
    b = s["bar"]
    pg = ui.page()

    # ── zones ──
    pg.append(ui.section("bar modules — drag or use the arrow keys, × or delete removes", first=True))
    grid = Gtk.Grid(column_spacing=14, row_spacing=6)
    zones = {}
    for row, zone in enumerate(ZONES):
        name = ui.label(zone, "zone-name")
        name.set_valign(Gtk.Align.START)
        name.set_size_request(58, -1)
        grid.attach(name, 0, row, 1, 1)
        box = WrapBox()
        box.add_css_class("zone")
        box.set_hexpand(True)
        drop_target(box, lambda key, i, z=zone: move(key, z, i))
        grid.attach(box, 1, row, 1, 1)
        zones[zone] = box
    pg.append(grid)

    pg.append(ui.label("add — drag into the bar or click:", "faint"))
    spare = WrapBox()
    drop_target(spare, lambda key, _i: move(key, None, 0))  # dropping a chip here takes it out of the bar
    pg.append(spare)
    none_left = ui.hint("every module is in the bar")
    pg.append(none_left)

    # ── look ──
    pg.append(ui.section("look"))
    pg.append(ui.grid2(
        ui.Chooser("position", [("top", "top"), ("bottom", "bottom")], b["position"],
                   lambda v: set_key("position", v)),
        ui.Chooser("cpu/memory", [("blocks", "blocks"), ("numbers", "numbers")], b["meters"],
                   lambda v: set_key("meters", v)),
        ui.Toggle("clock with seconds", b["seconds"], lambda v: set_key("seconds", v)),
        ui.Toggle("date in the clock", b["date"], lambda v: set_key("date", v)),
    ))

    def set_key(key, v):
        b[key] = v
        ctx.apply("waybar")

    # ── chips ──
    widgets = {}           # module -> its chip (in a zone) or add chip (spare), rebuilt by refresh()
    focus = {"key": None}  # the module whose widget takes the focus after the next rebuild

    def chip(key):
        box = ui.FocusBox(spacing=5)
        box.add_css_class("chip")
        box.set_focusable(True)  # arrows move it, Delete removes it
        box.append(grip())
        box.append(ui.label(NAMES.get(key, key)))
        x = Gtk.Button(valign=Gtk.Align.CENTER, tooltip_text="remove", focusable=False)
        x.add_css_class("chip-x")
        x.set_child(ui.icon(ui.I_CLOSE))
        x.connect("clicked", lambda _b: move(key, None, 0, keep_focus=True))
        box.append(x)
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", chip_key, key)
        box.add_controller(keys)
        drag_source(box, key)
        return box

    def chip_key(_ctrl, keyval, _code, state, key):
        if state & (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.ALT_MASK | Gdk.ModifierType.SUPER_MASK):
            return False
        zone = next(z for z in ZONES if key in b[z])
        i = b[zone].index(key)
        if keyval == Gdk.KEY_Left:
            if i > 0:
                move(key, zone, i - 1, keep_focus=True)
        elif keyval == Gdk.KEY_Right:
            if i < len(b[zone]) - 1:
                move(key, zone, i + 2, keep_focus=True)  # move() counts the index before taking it out
        elif keyval in (Gdk.KEY_Up, Gdk.KEY_Down):
            zi = ZONES.index(zone) + (-1 if keyval == Gdk.KEY_Up else 1)
            if 0 <= zi < len(ZONES):
                move(key, ZONES[zi], min(i, len(b[ZONES[zi]])), keep_focus=True)
        elif keyval in (Gdk.KEY_Delete, Gdk.KEY_BackSpace):
            move(key, None, 0, keep_focus=True)
        else:
            return False
        return True

    def add_chip(key):
        btn = Gtk.Button(tooltip_text="add to the right zone")
        btn.add_css_class("chip")
        box = Gtk.Box(spacing=5)
        box.append(grip())
        box.append(ui.label(NAMES.get(key, key)))
        box.append(ui.icon(ui.I_PLUS, "plus"))
        btn.set_child(box)
        btn.connect("clicked", lambda _b: move(key, "right", len(b["right"]), keep_focus=True))
        drag_source(btn, key)
        return btn

    def refresh():
        widgets.clear()
        for zone, box in zones.items():
            box.clear()
            for key in b[zone]:
                widgets[key] = chip(key)
                box.add(widgets[key])
        spare.clear()
        used = set(b["left"] + b["center"] + b["right"])
        rest = [m for m in theme.BAR_MODULES if m not in used]
        for key in rest:
            widgets[key] = add_chip(key)
            spare.add(widgets[key])
        spare.set_visible(bool(rest))
        none_left.set_visible(not rest)
        if focus["key"] in widgets:
            widgets[focus["key"]].grab_focus()
        focus["key"] = None
        return False

    def move(key, zone, index, keep_focus=False):
        """Put `key` at `index` of `zone` (None: out of the bar), wherever it was before.
        keep_focus: the module's new widget takes the focus (keyboard and button moves)."""
        before = {z: list(b[z]) for z in ZONES}
        for z in ZONES:
            if key in b[z]:
                i = b[z].index(key)
                if z == zone and i < index:
                    index -= 1
                b[z] = [m for m in b[z] if m != key]
        if zone is not None:
            b[zone] = b[zone][:index] + [key] + b[zone][index:]
        if keep_focus:
            focus["key"] = key
        # rebuild after the drag finished with the old chip widgets
        GLib.idle_add(refresh)
        if any(b[z] != before[z] for z in ZONES):
            ctx.apply("waybar")

    refresh()
    return pg


def grip():
    """Six 2 px dots, the drag handle of a chip (CSS colour, so palette changes repaint it)."""
    area = Gtk.DrawingArea(content_width=6, content_height=10, valign=Gtk.Align.CENTER)
    area.add_css_class("grip")

    def draw(a, cr, _w, _h):
        c = a.get_color()
        cr.set_source_rgba(c.red, c.green, c.blue, c.alpha)
        for x in (0, 4):
            for y in (0, 4, 8):
                cr.rectangle(x, y, 2, 2)
        cr.fill()

    area.set_draw_func(draw)
    return area


def drag_source(widget, key):
    src = Gtk.DragSource(actions=Gdk.DragAction.MOVE)
    hot = [0, 0]

    def prepare(_s, x, y):
        hot[:] = [int(x), int(y)]
        return Gdk.ContentProvider.new_for_value(GObject.Value(GObject.TYPE_STRING, key))

    def begin(source, _drag):
        source.set_icon(Gtk.WidgetPaintable.new(widget), *hot)
        widget.add_css_class("dragging")

    src.connect("prepare", prepare)
    src.connect("drag-begin", begin)
    src.connect("drag-end", lambda *_a: widget.remove_css_class("dragging"))
    widget.add_controller(src)


def drop_target(box, on_drop):
    """on_drop(key, index) when a chip is dropped on `box`."""
    tgt = Gtk.DropTarget.new(GObject.TYPE_STRING, Gdk.DragAction.MOVE)

    def dropped(_t, value, x, y):
        box.remove_css_class("drop")
        if value not in theme.BAR_MODULES:
            return False
        on_drop(value, box.index_at(x, y))
        return True

    def enter(*_a):
        box.add_css_class("drop")
        return Gdk.DragAction.MOVE

    tgt.connect("drop", dropped)
    tgt.connect("enter", enter)
    tgt.connect("leave", lambda *_a: box.remove_css_class("drop"))
    box.add_controller(tgt)

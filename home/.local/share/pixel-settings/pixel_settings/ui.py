"""Pixel widgets: every page is built only from these, so the whole window looks the same.

Glyphs: Tiny5 has no icons, so icons are Nerd Font (Material Design) glyphs drawn in
Terminess Nerd Font Mono via the `.icon` CSS class. Use `icon(codepoint)` to make one.
"""
from gi.repository import Gdk, GLib, Gtk, Pango

# Nerd Font (Material Design) codepoints, all present in Terminess Nerd Font Mono
I_ARROW = 0xF0054      # arrow-right
I_CHECK = 0xF012C
I_CLOSE = 0xF0156
I_RELOAD = 0xF0450
I_PLUS = 0xF0415
I_MINUS = 0xF0374
I_COG = 0xF0493


def icon(codepoint, *classes):
    lbl = Gtk.Label(label=chr(codepoint))
    lbl.add_css_class("icon")
    for c in classes:
        lbl.add_css_class(c)
    return lbl


def label(text, *classes, xalign=0.0, wrap=False, ellipsize=False):
    lbl = Gtk.Label(label=text, xalign=xalign)
    for c in classes:
        lbl.add_css_class(c)
    if wrap:
        lbl.set_wrap(True)
        lbl.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
    if ellipsize:
        lbl.set_ellipsize(Pango.EllipsizeMode.END)
    return lbl


def hint(text):
    """Faint explanatory line(s) under a group of controls."""
    return label(text, "hint", wrap=True)


def page():
    """Vertical container for a page's content; return it from build(ctx)."""
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
    box.add_css_class("page")
    return box


def section(title, first=False):
    """Section header: accent square, title, a line under it."""
    box = Gtk.Box(spacing=8)
    box.add_css_class("section")
    if first:
        box.add_css_class("first")
    mark = Gtk.Box(valign=Gtk.Align.CENTER)
    mark.add_css_class("mark")
    box.append(mark)
    box.append(label(title, "section-title"))
    return box


def grid2(*widgets):
    """Two equal columns, filled row by row (like yami's paired toggles/rows)."""
    g = Gtk.Grid(column_spacing=14, row_spacing=6, column_homogeneous=True)
    for i, w in enumerate(widgets):
        if w is not None:
            w.set_hexpand(True)
            g.attach(w, i % 2, i // 2, 1, 1)
    return g


def hbox(*widgets, spacing=8):
    box = Gtk.Box(spacing=spacing)
    for w in widgets:
        box.append(w)
    return box


class FocusBox(Gtk.Box):
    """A Box that takes the keyboard focus itself (set_focusable(True)); a plain Gtk.Box only ever
    passes the focus on to its children, so Tab skips it and grab_focus() does nothing."""

    def do_focus(self, direction):
        return Gtk.Widget.do_focus(self, direction)

    def do_grab_focus(self):
        return Gtk.Widget.do_grab_focus(self)


# ── toggle ──────────────────────────────────────────────────────────────────
class Toggle(Gtk.Button):
    """Square check + label (+ faint sub line). on_change(bool)."""

    def __init__(self, text, active=False, on_change=None, sub=None):
        super().__init__()
        self.add_css_class("toggle")
        self._on_change = on_change
        self._check = Gtk.Box(valign=Gtk.Align.START)
        self._check.add_css_class("check")
        texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        texts.append(label(text, "toggle-label"))
        if sub:
            texts.append(label(sub, "sub", ellipsize=True))
        row = Gtk.Box(spacing=10)
        row.append(self._check)
        row.append(texts)
        self.set_child(row)
        self.active = bool(active)
        self._sync()
        self.connect("clicked", self._clicked)

    def _sync(self):
        if self.active:
            self._check.add_css_class("on")
        else:
            self._check.remove_css_class("on")

    def _clicked(self, _b):
        self.set_active(not self.active, notify=True)

    def set_active(self, value, notify=False):
        self.active = bool(value)
        self._sync()
        if notify and self._on_change:
            self._on_change(self.active)


# ── chooser row ─────────────────────────────────────────────────────────────
class Chooser(Gtk.Button):
    """`key ............ value →`; click opens a list of options. on_change(value).

    options: list of (value, text). The current value shows its text.
    """

    def __init__(self, key, options, value, on_change=None):
        super().__init__()
        self.add_css_class("row")
        self._options = list(options)
        self._on_change = on_change
        self.value = value
        box = Gtk.Box(spacing=8)
        box.append(label(key, "key"))
        self._val = label("", "val", xalign=1.0, ellipsize=True)
        self._val.set_hexpand(True)
        box.append(self._val)
        box.append(icon(I_ARROW, "arrow"))
        self.set_child(box)
        self._sync()
        self.connect("clicked", self._open)

    def _sync(self):
        self._val.set_label(next((t for v, t in self._options if v == self.value), str(self.value)))

    def set_options(self, options, value=None):
        self._options = list(options)
        if value is not None:
            self.value = value
        self._sync()

    def set_value(self, value):
        self.value = value
        self._sync()

    def _open(self, _b):
        pop = Gtk.Popover(has_arrow=False, position=Gtk.PositionType.BOTTOM)
        pop.add_css_class("menu-pop")
        lst = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        current = None
        for v, t in self._options:
            b = Gtk.Button(label=t)
            b.add_css_class("opt")
            if v == self.value:
                b.add_css_class("selected")
                current = b
            b.connect("clicked", self._pick, pop, v)
            lst.append(b)
        if len(self._options) > 12:
            sc = Gtk.ScrolledWindow(propagate_natural_width=True, max_content_height=320, propagate_natural_height=True)
            sc.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
            sc.set_child(lst)
            pop.set_child(sc)
        else:
            pop.set_child(lst)
        pop.set_parent(self)
        pop.connect("closed", lambda p: GLib.idle_add(p.unparent))
        w = self.get_width()
        pop.set_size_request(max(w, 140), -1)
        pop.popup()
        if current is not None:  # arrows start from the current value
            current.grab_focus()

    def _pick(self, _b, pop, v):
        pop.popdown()
        if v != self.value:
            self.value = v
            self._sync()
            if self._on_change:
                self._on_change(v)


# ── meter (discrete slider) ─────────────────────────────────────────────────
class Meter(FocusBox):
    """Label + value on top, a row of cells under it; click or drag picks a cell.

    values: the selectable values, one cell each (keep it <= ~24).
    fmt(value) -> text shown on the right. on_change(value) fires on release
    and while dragging (pages coalesce through ctx.apply's delay).
    """

    def __init__(self, ctx, text, values, value, fmt=str, on_change=None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.add_css_class("meter")
        self.set_focusable(True)  # arrows step it, Home/End jump to the ends
        self.ctx = ctx
        self.values = list(values)
        self.fmt = fmt
        self._on_change = on_change
        self.index = self._nearest(value)
        head = Gtk.Box()
        head.append(label(text, "meter-label"))
        self._val = label("", "meter-val", xalign=1.0)
        self._val.set_hexpand(True)
        head.append(self._val)
        self.append(head)
        self.area = Gtk.DrawingArea(content_height=10, hexpand=True)
        self.area.set_draw_func(self._draw)
        self.append(self.area)
        click = Gtk.GestureClick()
        click.connect("pressed", lambda g, n, x, y: (self.grab_focus(), self._pick(x)))
        self.area.add_controller(click)
        drag = Gtk.GestureDrag()
        drag.connect("drag-update", self._drag)
        self.area.add_controller(drag)
        self._drag_x = 0
        drag.connect("drag-begin", lambda g, x, y: setattr(self, "_drag_x", x))
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self._key)
        self.add_controller(keys)
        ctx.on_palette(self.area.queue_draw)
        self._sync()

    def _nearest(self, value):
        try:
            return self.values.index(value)
        except ValueError:
            try:
                return min(range(len(self.values)), key=lambda i: abs(float(self.values[i]) - float(value)))
            except (TypeError, ValueError):
                return 0

    @property
    def value(self):
        return self.values[self.index]

    def set_value(self, value):
        self.index = self._nearest(value)
        self._sync()

    def _sync(self):
        self._val.set_label(self.fmt(self.value))
        self.area.queue_draw()

    def _drag(self, g, dx, dy):
        self._pick(self._drag_x + dx)

    def _pick(self, x):
        w = self.area.get_width()
        self._set_index(int(x / max(1, w) * len(self.values)))

    def _set_index(self, i):
        i = max(0, min(len(self.values) - 1, i))
        if i != self.index:
            self.index = i
            self._sync()
            if self._on_change:
                self._on_change(self.value)

    def _key(self, _ctrl, keyval, _code, state):
        if state & (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.ALT_MASK | Gdk.ModifierType.SUPER_MASK):
            return False
        n = len(self.values)
        big = max(1, n // 5)
        step = {Gdk.KEY_Left: -1, Gdk.KEY_Down: -1, Gdk.KEY_Right: 1, Gdk.KEY_Up: 1,
                Gdk.KEY_Page_Down: -big, Gdk.KEY_Page_Up: big}.get(keyval)
        if keyval == Gdk.KEY_Home:
            self._set_index(0)
        elif keyval == Gdk.KEY_End:
            self._set_index(n - 1)
        elif step is not None:
            self._set_index(self.index + step)
        else:
            return False
        return True

    def _draw(self, area, cr, w, h):
        n = len(self.values)
        gap = 3
        cw = (w - gap * (n - 1)) / n
        for i in range(n):
            cr.set_source_rgba(*self.ctx.color("accent" if i <= self.index else "surfaceHi"))
            x = round(i * (cw + gap))
            cr.rectangle(x, 0, round((i + 1) * (cw + gap) - gap) - x, h)
            cr.fill()


# ── buttons, fields, tabs, swatches ─────────────────────────────────────────
def button(text, on_click=None, icon_cp=None, primary=False):
    b = Gtk.Button()
    b.add_css_class("btn")
    if primary:
        b.add_css_class("primary")
    box = Gtk.Box(spacing=6, halign=Gtk.Align.CENTER)
    if icon_cp:
        box.append(icon(icon_cp))
    box.append(label(text, xalign=0.5))
    b.set_child(box)
    if on_click:
        b.connect("clicked", lambda _b: on_click())
    return b


def entry(text="", placeholder=""):
    e = Gtk.Entry(text=text, placeholder_text=placeholder, hexpand=True)
    e.add_css_class("field")
    return e


def _click_cell(_flow, cell):
    cell.get_child().emit("clicked")


def button_flow(**props):
    """A FlowBox of buttons that works from the keyboard: Tab stops once per cell, arrows move between
    cells, Enter/Space clicks the button in the focused cell. Add the buttons with flow_add()."""
    flow = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, activate_on_single_click=False, **props)
    flow.connect("child-activated", _click_cell)
    return flow


def flow_add(flow, btn):
    btn.set_focusable(False)  # the cell around it takes the focus (one stop, arrow navigation)
    flow.append(btn)


class Tabs(Gtk.FlowBox):
    """A grid of tab buttons; the active one is filled with the accent. on_change(value)."""

    def __init__(self, options, value, on_change=None, per_line=5):
        super().__init__(selection_mode=Gtk.SelectionMode.NONE, activate_on_single_click=False, homogeneous=True,
                         max_children_per_line=per_line, min_children_per_line=min(per_line, len(options)),
                         column_spacing=6, row_spacing=6)
        self.add_css_class("tabs")
        self.connect("child-activated", _click_cell)
        self._on_change = on_change
        self._btns = {}
        self.value = value
        for v, t in options:
            b = Gtk.Button(label=t)
            b.add_css_class("tab")
            b.connect("clicked", self._click, v)
            self._btns[v] = b
            flow_add(self, b)
        self._sync()

    def _sync(self):
        for v, b in self._btns.items():
            (b.add_css_class if v == self.value else b.remove_css_class)("active")

    def _click(self, _b, v):
        self.value = v
        self._sync()
        if self._on_change:
            self._on_change(v)


class Swatch(Gtk.DrawingArea):
    """A flat colour cell. color: palette key or '#rrggbb'. Optional frame when selected."""

    def __init__(self, ctx, color, w=24, h=24):
        super().__init__(content_width=w, content_height=h)
        self.ctx = ctx
        self.color = color
        self.selected = False
        self.set_draw_func(self._draw)
        ctx.on_palette(self.queue_draw)

    def set_color(self, color):
        self.color = color
        self.queue_draw()

    def _draw(self, area, cr, w, h):
        c = self.color
        if c.startswith("#"):
            rgb = tuple(int(c[i : i + 2], 16) / 255 for i in (1, 3, 5))
        else:
            rgb = self.ctx.color(c)[:3]
        cr.set_source_rgb(*rgb)
        cr.rectangle(0, 0, w, h)
        cr.fill()


def kv_grid(rows):
    """Faint keys, normal values: [(key, value_text_or_widget), ...]. Returns (grid, {key: value_label})."""
    g = Gtk.Grid(column_spacing=24, row_spacing=6)
    labels = {}
    for i, (k, v) in enumerate(rows):
        g.attach(label(k, "key"), 0, i, 1, 1)
        if isinstance(v, Gtk.Widget):
            g.attach(v, 1, i, 1, 1)
        else:
            lbl = label(str(v), "val", ellipsize=True)
            lbl.set_hexpand(True)
            labels[k] = lbl
            g.attach(lbl, 1, i, 1, 1)
    return g, labels


# ── stylesheet ──────────────────────────────────────────────────────────────
_EXTRA_CSS = []


def add_css(text):
    """Page-specific CSS (call at import time). Use palette names: @accent, @surface, …
    The window reloads its stylesheet after a page module is imported."""
    if text not in _EXTRA_CSS:
        _EXTRA_CSS.append(text)


def stylesheet(pal, font, size):
    colors = "".join(f"@define-color {k} {v};\n" for k, v in pal.items())
    return colors + _base_css(font, size) + "".join(_EXTRA_CSS)


def _base_css(font, size):
    return f"""
* {{
  font-family: "{font}", "Terminess Nerd Font Mono";
  font-size: {size}px;
  -gtk-icon-shadow: none;
  text-shadow: none;
  box-shadow: none;
  outline: none;
}}
/* keyboard focus, drawn only while the keyboard is in use (:focus-visible alone also matches every ancestor) */
*:focus:focus-visible {{ outline: 1px solid @accent; outline-offset: 1px; }}
text:focus:focus-visible {{ outline: none; }}  /* entries show focus with their border */
button.nav:focus:focus-visible, popover.menu-pop button.opt:focus:focus-visible {{ outline-offset: -1px; }}
window.pixel {{
  background: @panel;
  color: @text;
  border: 1px solid @border;
}}
.icon {{ font-family: "JetBrainsMono Nerd Font Propo", "Terminess Nerd Font Mono"; font-size: 15px; }}
.accent {{ color: @accent; }}
.faint, .hint, .sub {{ color: @textFaint; }}
.dim {{ color: @textDim; }}
.ok {{ color: @ok; }}
.warn {{ color: @warn; }}
.big {{ font-size: {size * 2}px; }}

/* ── frame ── */
.titlebar {{
  min-height: 30px;
  padding: 0 4px 0 12px;
  background: @bg;
  border-bottom: 1px solid @border;
}}
.titlebar .subtitle {{ color: @textFaint; }}
.titlebar .busy {{ color: @accent; }}
.sidebar {{
  background: @bg;
  border-right: 1px solid @border;
  padding: 8px 0 0 0;
}}
.navrow {{ min-height: 28px; }}
.navbar {{ min-width: 3px; background: transparent; }}
.navrow.selected .navbar {{ background: @accent; }}
button.nav {{
  all: unset;
  margin: 1px 8px 1px 5px;
  padding: 3px 0;
  color: @textDim;
}}
button.nav:hover {{ background: @surfaceHi; color: @text; }}
.navrow.selected button.nav {{ background: @dim; color: @text; }}
.footer {{ color: @textFaint; padding: 8px 12px; }}
.content {{ background: @panel; }}
.page {{ padding: 16px 20px 20px 20px; }}

/* ── sections ── */
.section {{
  margin-top: 10px;
  padding-bottom: 6px;
  border-bottom: 1px solid @border;
  margin-bottom: 4px;
}}
.section.first {{ margin-top: 0; }}
.section .mark {{ min-width: 6px; min-height: 6px; background: @accent; }}

/* ── rows, toggles, meters ── */
button.row {{
  all: unset;
  background: @surface;
  border: 1px solid @border;
  padding: 2px 6px 2px 8px;
  min-height: 22px;
}}
button.row:hover {{ border-color: @dim; background: @surfaceHi; }}
.row .key, .key {{ color: @textFaint; }}
.row .val, .val {{ color: @text; }}
.row .arrow {{ color: @accent; }}
button.toggle {{ all: unset; padding: 2px 0; }}
button.toggle:hover .toggle-label {{ color: @text; }}
.toggle-label {{ color: @text; }}
.check {{
  min-width: 10px;
  min-height: 10px;
  margin-top: 4px;
  background: @bg;
  border: 1px solid @dim;
}}
.check.on {{ background: @accent; border-color: @accent; }}
.meter-val {{ color: @accent; }}

/* ── buttons, fields, tabs ── */
button.btn {{
  all: unset;
  background: @surface;
  border: 1px solid @border;
  color: @text;
  padding: 3px 12px;
  min-height: 20px;
}}
button.btn:hover {{ background: @surfaceHi; border-color: @dim; }}
button.btn.primary {{ background: @accent; border-color: @accent; color: @onAccent; }}
button.btn.primary:hover {{ background: @bright; border-color: @bright; }}
button.btn:disabled {{ opacity: 0.4; }}
button.btn.danger {{ color: @bright; }}
entry.field {{
  all: unset;
  background: @bg;
  border: 1px solid @border;
  color: @text;
  min-height: 22px;
  padding: 1px 8px;
  caret-color: @accent;
}}
entry.field:focus-within {{ border-color: @accent; }}
entry.field placeholder {{ color: @textFaint; }}
entry.field selection {{ background: @selection; color: #ffffff; }}
button.tab {{
  all: unset;
  background: @surface;
  border: 1px solid @border;
  color: @text;
  padding: 3px 8px;
}}
button.tab:hover {{ background: @surfaceHi; }}
button.tab.active {{ background: @accent; border-color: @accent; color: @onAccent; }}
button.card {{
  all: unset;
  background: @surface;
  border: 1px solid @border;
  padding: 6px 4px 4px 4px;
}}
button.card:hover {{ background: @surfaceHi; border-color: @dim; }}
button.card.selected {{ background: @dim; border-color: @accent; }}
.card-label {{ color: @textDim; }}
button.card.selected .card-label {{ color: @text; }}
.strip .frame {{ padding: 8px; }}
flowboxchild {{ padding: 0; }}

/* ── popovers ── */
popover.menu-pop > contents {{
  background: @panel;
  border: 1px solid @accent;
  border-radius: 0;
  padding: 3px;
}}
popover.menu-pop button.opt {{
  all: unset;
  padding: 3px 10px;
  color: @textDim;
}}
popover.menu-pop button.opt:hover {{ background: @surfaceHi; color: @text; }}
popover.menu-pop button.opt.selected {{ background: @accent; color: @onAccent; }}

/* ── misc ── */
scrollbar {{ background: transparent; border: none; }}
scrollbar slider {{ min-width: 3px; min-height: 3px; background: @dim; border-radius: 0; border: none; }}
scrollbar slider:hover {{ background: @accent; }}
tooltip {{ background: @panel; border: 1px solid @accent; border-radius: 0; }}
tooltip label {{ color: @text; }}
.frame {{ background: @bg; border: 1px solid @border; }}
.log {{ background: @bg; border: 1px solid @border; padding: 6px 8px; }}
"""

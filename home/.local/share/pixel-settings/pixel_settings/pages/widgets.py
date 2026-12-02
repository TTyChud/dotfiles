"""widgets: the desktop widgets (waybar bars under the windows, one per screen corner, widgets stacked)."""
import json
import threading
import urllib.error
import urllib.parse
import urllib.request

from gi.repository import GLib, Gtk

from .. import ui
from ..core import theme

KINDS = list(theme.WIDGET_TEMPLATES)  # clock graph music calendar weather script
I_UP = 0xF005D
I_DOWN = 0xF0045
I_DELETE = 0xF01B4
I_FIND = 0xF0349
COLS = list(range(16, 49, 4))
ROWS = list(range(2, 7))
SIZES = [(64, "small · 64 px"), (96, "medium · 96 px"), (128, "large · 128 px")]
GEOCODE = "https://geocoding-api.open-meteo.com/v1/search?name={}&count=1"

# preview geometry, in screen pixels: Terminess 16 px cells, the bar, the margins pixel-theme uses
CELL_W, LINE_H = 8, 17
PREVIEW_W = 320

ui.add_css("""
button.wrow { all: unset; padding: 3px 8px; color: @textDim; }
button.wrow:hover { background: @surfaceHi; color: @text; }
button.wrow.selected { background: @dim; color: @text; }
.wrow .wdot { min-width: 4px; min-height: 4px; background: @ok; }
.desk-preview { background: @bg; border: 1px solid @border; }
""")


def label_of(it):
    kind = it["type"]
    if kind == "graph":
        return f"graph · {it.get('source', 'cpu')}"
    if kind == "script":
        return f"script · {it.get('title') or 'untitled'}"
    return kind


def box_size(it):
    """Approximate (width, height) in screen pixels of a widget as waybar draws it, or None if empty."""
    kind = it["type"]
    if kind == "clock":
        size = int(it.get("size", 96))
        parts = [(size * 2.9, size * 1.15)] if it.get("time", True) else []
        parts += [(190, LINE_H)] if it.get("date") else []
        parts += [(240, LINE_H)] if it.get("day") else []
        if not parts:
            return None
        w, h = max(p[0] for p in parts), sum(p[1] for p in parts)
    else:
        cols = {"calendar": 20}.get(kind, int(it.get("cols", 32)))
        rows = {"graph": int(it.get("rows", 4)) + 1, "music": 5, "calendar": 8, "weather": 4, "script": 2}.get(kind, 2)
        w, h = cols * CELL_W, rows * LINE_H
    pad_w, pad_h = (22, 18) if it.get("frame", True) else (4, 0)
    return w + pad_w, h + pad_h


def build(ctx):
    s = ctx.settings
    W = s["widgets"]
    items = W["items"]
    state = {"sel": items[0]["id"] if items else None, "screen": (1920, 1080), "hits": []}

    def selected():
        return next((it for it in items if it["id"] == state["sel"]), None)

    pg = ui.page()
    pg.append(ui.section("desktop widgets", first=True))

    # ── left: the list + add ──
    left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
    left.set_size_request(200, -1)
    left.set_hexpand(False)  # the add grid's buttons expand; the column must not
    rows_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
    left.append(rows_box)
    left.append(ui.label("add:", "faint"))
    add_btns = {k: ui.button(k, lambda k=k: add(k)) for k in KINDS}
    left.append(ui.grid2(*add_btns.values()))

    # ── right: the editor of the selected widget ──
    right = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, hexpand=True)
    pg.append(ui.hbox(left, right, spacing=18))

    # ── where they sit ──
    pg.append(ui.section("on the desktop — click one to edit it"))
    preview = Gtk.DrawingArea(content_width=PREVIEW_W, content_height=PREVIEW_W * 9 // 16, valign=Gtk.Align.START)
    preview.add_css_class("desk-preview")
    preview.set_cursor_from_name("pointer")
    preview.set_draw_func(lambda a, cr, pw, ph: draw(cr, pw, ph))
    preview.connect("map", lambda a: a.queue_draw())  # the bar page may have moved the bar
    ctx.on_palette(preview.queue_draw)
    click = Gtk.GestureClick()
    click.connect("released", lambda g, n, x, y: pick_at(x, y))
    preview.add_controller(click)
    note = ui.hint("widgets sit under your windows: they show on an empty workspace. "
                   "Graphs: click opens btop; music: click the source tabs on top to switch players; "
                   "on the player, click goes back, right click skips, middle click plays/pauses.")
    note.set_valign(Gtk.Align.START)
    note.set_hexpand(True)
    pg.append(ui.hbox(preview, note, spacing=18))

    # ── list ──
    def refresh_list():
        while (c := rows_box.get_first_child()) is not None:
            rows_box.remove(c)
        for it in items:
            b = Gtk.Button()
            b.add_css_class("wrow")
            if it["id"] == state["sel"]:
                b.add_css_class("selected")
            row = Gtk.Box(spacing=8)
            dot = Gtk.Box(valign=Gtk.Align.CENTER)
            dot.add_css_class("wdot")
            row.append(dot)
            row.append(ui.label(label_of(it), ellipsize=True))
            b.set_child(row)
            b.connect("clicked", lambda _b, i=it["id"]: select(i))
            rows_box.append(b)
        if not items:
            rows_box.append(ui.hint("no widgets yet"))
        add_btns["clock"].set_sensitive(not any(it["type"] == "clock" for it in items))

    def refresh(editor=True):
        refresh_list()
        if editor:
            GLib.idle_add(show_editor)  # not while a chooser popover that triggered this is closing
        preview.queue_draw()

    def select(wid):
        if wid != state["sel"]:
            state["sel"] = wid
            refresh()

    # ── list edits ──
    def add(kind):
        if kind == "clock" and any(it["type"] == "clock" for it in items):
            return  # waybar module names are global: one clock
        it = theme.new_widget(s, kind)
        items.append(it)
        state["sel"] = it["id"]
        refresh()
        ctx.apply("waybar")

    def remove(it):
        i = items.index(it)
        items.remove(it)
        state["sel"] = items[min(i, len(items) - 1)]["id"] if items else None
        refresh()
        ctx.apply("waybar")

    def same_corner(it):
        return [i for i, x in enumerate(items) if x["corner"] == it["corner"]]

    def move(it, step):
        """Swap with the previous/next widget in the same corner (the stack order)."""
        idx = same_corner(it)
        k = idx.index(items.index(it)) + step
        if 0 <= k < len(idx):
            a, b = items.index(it), idx[k]
            items[a], items[b] = items[b], items[a]
            refresh()
            ctx.apply("waybar")

    def set_corner(it, v):
        if v == it["corner"]:
            return
        items.remove(it)  # it joins the end of its new corner's stack
        it["corner"] = v
        items.append(it)
        refresh()
        ctx.apply("waybar")

    def set_field(it, key, v, delay_ms=250):
        it[key] = v
        refresh(editor=False)
        ctx.apply("waybar", delay_ms=delay_ms)

    # ── editor ──
    def show_editor():
        while (c := right.get_first_child()) is not None:
            right.remove(c)
        it = selected()
        if it is None:
            right.append(ui.hint("add a widget on the left"))
            return False
        kind = it["type"]
        right.append(ui.Chooser("corner", [(c, c) for c in theme.CORNERS], it["corner"],
                                lambda v: set_corner(it, v)))
        panel = ui.Toggle("panel", it.get("frame", True), lambda v: set_field(it, "frame", v),
                          sub="a framed panel behind it")

        if kind == "clock":
            right.append(ui.Chooser("size", SIZES, int(it.get("size", 96)), lambda v: set_field(it, "size", v)))
            right.append(ui.grid2(
                ui.Toggle("time", it.get("time", True), lambda v: set_field(it, "time", v), sub="the big hh:mm"),
                ui.Toggle("date", it.get("date", True), lambda v: set_field(it, "date", v), sub="weekday · day month"),
                ui.Toggle("day progress", it.get("day", True), lambda v: set_field(it, "day", v),
                          sub="a cell per hour"),
                panel))
        else:
            if kind == "graph":
                right.append(ui.Chooser("source", [(x, x) for x in theme.GRAPH_SOURCES], it.get("source", "cpu"),
                                        lambda v: set_field(it, "source", v)))
                right.append(ui.Chooser("style", [("blocks", "blocks"), ("dots", "braille dots")],
                                        it.get("style", "blocks"), lambda v: set_field(it, "style", v)))
                right.append(ui.grid2(width_meter(it), ui.Meter(
                    ctx, "height", ROWS, int(it.get("rows", 4)), lambda v: f"{v} rows",
                    lambda v: set_field(it, "rows", v, 400))))
            elif kind in ("music", "weather", "script"):
                right.append(width_meter(it))
            if kind == "script":
                script_fields(it)
            right.append(panel)
            if kind == "weather":
                weather_place()

        idx = same_corner(it)
        k = idx.index(items.index(it))
        up = ui.button("up", lambda: move(it, -1), I_UP)
        down = ui.button("down", lambda: move(it, 1), I_DOWN)
        rm = ui.button("remove", lambda: remove(it), I_DELETE)
        rm.add_css_class("danger")
        up.set_sensitive(k > 0)
        down.set_sensitive(k < len(idx) - 1)
        btns = Gtk.Box(spacing=8, homogeneous=True, margin_top=4)
        for b in (up, down, rm):
            btns.append(b)
        right.append(btns)
        return False

    def width_meter(it):
        return ui.Meter(ctx, "width", COLS, int(it.get("cols", 32)), lambda v: f"{v} cols",
                        lambda v: set_field(it, "cols", v, 400))

    def script_fields(it):
        title = ui.entry(it.get("title", ""), "title")
        command = ui.entry(it.get("command", ""), "shell command")
        interval = ui.entry(str(it.get("interval", 60)), "seconds")
        interval.set_hexpand(False)
        interval.set_width_chars(5)
        interval.set_max_width_chars(5)
        note = ui.label("", "warn")

        def save():
            try:
                secs = int(interval.get_text().strip())
                if secs < 1:
                    raise ValueError
            except ValueError:
                note.set_label("interval: whole seconds, 1 or more")
                return
            note.set_label("")
            it["title"] = title.get_text().strip()
            it["command"] = command.get_text().strip()
            it["interval"] = secs
            refresh(editor=False)
            ctx.apply("waybar")

        g = Gtk.Grid(column_spacing=10, row_spacing=6)
        for r, (key, field) in enumerate((("title", title), ("command", command))):
            g.attach(ui.label(key, "key"), 0, r, 1, 1)
            g.attach(field, 1, r, 1, 1)
        g.attach(ui.label("every", "key"), 0, 2, 1, 1)
        g.attach(ui.hbox(interval, ui.label("s", "faint"), ui.button("apply", save, ui.I_CHECK, primary=True), note),
                 1, 2, 1, 1)
        for field in (title, command, interval):
            field.connect("activate", lambda _e: save())
        right.append(g)

    def weather_place():
        wt = W["weather"]
        right.append(ui.label("place — shared by every weather widget", "faint"))
        city = ui.entry(wt.get("city", ""), "city")
        status = ui.label("", "faint", ellipsize=True)

        def show_place():
            status.remove_css_class("warn")
            if wt.get("lat") is None:
                status.set_label("no place yet")
            else:
                status.set_label(f"{wt['city']} · {wt['lat']:.2f}, {wt['lon']:.2f}")

        def find():
            name = city.get_text().strip()
            if not name:
                return
            find_btn.set_sensitive(False)
            status.set_label("looking…")
            threading.Thread(target=lookup, args=(name,), daemon=True).start()

        def lookup(name):
            try:
                with urllib.request.urlopen(GEOCODE.format(urllib.parse.quote(name)), timeout=8) as r:
                    hits = json.loads(r.read().decode()).get("results") or []
                res = hits[0] if hits else "not found"
            except (OSError, ValueError):
                res = "offline"
            GLib.idle_add(found, res)

        def found(res):
            find_btn.set_sensitive(True)
            if isinstance(res, str):
                status.set_label(res)
                status.add_css_class("warn")
                return False
            wt["city"] = ", ".join(x for x in (res.get("name"), res.get("country")) if x)
            wt["lat"], wt["lon"] = round(res["latitude"], 4), round(res["longitude"], 4)
            city.set_text(wt["city"])
            show_place()
            ctx.apply("waybar")
            return False

        def set_units(v):
            wt["units"] = v
            ctx.apply("waybar")

        find_btn = ui.button("find", find, I_FIND)
        city.connect("activate", lambda _e: find())
        right.append(ui.hbox(city, find_btn))
        right.append(status)
        right.append(ui.Chooser("units", [("celsius", "celsius"), ("fahrenheit", "fahrenheit")],
                                wt.get("units", "celsius"), set_units))
        show_place()

    # ── preview ──
    def layout():
        """[(item, x, y, w, h)] in screen pixels, the way pixel-theme stacks them."""
        sw, sh = state["screen"]
        bar_top = s["bar"]["position"] == "top"
        out = []
        for corner in theme.CORNERS:
            stack = [(it, box_size(it)) for it in items if it["corner"] == corner]
            stack = [(it, sz) for it, sz in stack if sz]
            if not stack:
                continue
            top, right_side = corner.startswith("top"), corner.endswith("right")
            width = max(sz[0] for _, sz in stack)
            total = sum(sz[1] + 8 for _, sz in stack)
            edge = 8 + (25 if bar_top == top else 0)
            y = edge if top else sh - edge - total
            x = sw - 16 - width if right_side else 16
            for it, (_, h) in stack:
                out.append((it, x, y + 4, width, h))
                y += h + 8
        return out

    def draw(cr, pw, ph):
        sw, sh = state["screen"]
        k = pw / sw
        bar_top = s["bar"]["position"] == "top"
        cr.set_source_rgba(*ctx.color("surface"))
        cr.rectangle(0, 0 if bar_top else ph - round(24 * k), pw, round(24 * k))
        cr.fill()
        state["hits"] = []
        for it, x, y, w, h in layout():
            rx, ry, rw, rh = round(x * k), round(y * k), max(3, round(w * k)), max(3, round(h * k))
            sel = it["id"] == state["sel"]
            if sel or it.get("frame", True):
                cr.set_source_rgba(*ctx.color("dim" if sel else "surface"))
                cr.rectangle(rx, ry, rw, rh)
                cr.fill()
            cr.set_source_rgba(*ctx.color("accent", 1.0 if sel else 0.45))
            cr.set_line_width(1)
            cr.rectangle(rx + 0.5, ry + 0.5, rw - 1, rh - 1)
            cr.stroke()
            state["hits"].append((it["id"], rx, ry, rw, rh))

    def pick_at(px, py):
        for wid, x, y, w, h in state["hits"]:
            if x <= px < x + w and y <= py < y + h:
                select(wid)
                return

    def measure_screen():
        _, size = theme.main_output()  # niri msg; off the main loop
        GLib.idle_add(got_screen, size)

    def got_screen(size):
        state["screen"] = size
        preview.set_content_height(round(PREVIEW_W * size[1] / max(1, size[0])))
        preview.queue_draw()
        return False

    threading.Thread(target=measure_screen, daemon=True).start()
    refresh_list()
    show_editor()
    return pg

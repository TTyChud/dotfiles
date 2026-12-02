"""look: niri animations, window gaps/borders/corners/opacity, the cursor."""
import struct

import cairo
from gi.repository import Gtk

from .. import ui
from ..core import theme

SLOWDOWNS = [0.25, 0.5, 0.75, 1.0, 1.25, 1.5, 2.0, 3.0]


def build(ctx):
    lk = ctx.settings["look"]
    pg = ui.page()

    def put(key, v, delay=250):
        lk[key] = v
        ctx.apply("niri", delay_ms=delay)

    # ── animations ──
    pg.append(ui.section("animations and windows", first=True))
    dither = ui.Toggle("pixel dissolve", lk["dither"], lambda v: put("dither", v),
                       sub="windows open and close cell by cell")
    dither.set_sensitive(bool(lk["animations"]))

    def anim(v):
        dither.set_sensitive(v)
        speed.set_sensitive(v)
        put("animations", v)

    pg.append(ui.grid2(ui.Toggle("animations", lk["animations"], anim, sub="niri's window and workspace motion"),
                       dither))
    speed = ui.Meter(ctx, "animation speed (lower — faster)", SLOWDOWNS, float(lk["slowdown"]),
                     lambda v: f"×{v:.2f}".rstrip("0").rstrip(".") if v % 0.5 else f"×{v:.1f}",
                     lambda v: put("slowdown", v, 400))
    speed.set_sensitive(bool(lk["animations"]))
    pg.append(ui.grid2(speed, None))

    # ── windows ──
    pg.append(ui.section("windows"))
    gaps = ui.Meter(ctx, "gaps", list(range(0, 33, 4)), int(lk["gaps"]), lambda v: f"{v} px",
                    lambda v: put("gaps", v, 400))
    border = ui.Meter(ctx, "border", list(range(0, 7)), int(lk["border"]), lambda v: f"{v} px",
                      lambda v: put("border", v, 400))
    radius = ui.Meter(ctx, "corner radius", list(range(0, 17, 2)), int(lk["radius"]), lambda v: f"{v} px",
                      lambda v: put("radius", v, 400))
    opac = ui.Meter(ctx, "inactive window opacity", [round(p / 100, 2) for p in range(50, 101, 5)],
                    float(lk["inactiveOpacity"]), lambda v: f"{round(v * 100)}%",
                    lambda v: put("inactiveOpacity", v, 400))
    pg.append(ui.grid2(gaps, border, radius, opac))
    pg.append(ui.hint("0 keeps pixel corners square"))

    # ── cursor ──
    pg.append(ui.section("cursor"))

    def cur(key, v):
        lk[key] = v
        preview.set_visible(lk.get("cursorTheme", "pixel") == "pixel")
        ctx.apply("niri", "cursor")

    style = ui.Chooser("theme", [("pixel", "pixel — in the palette colour"), ("system", "system — Adwaita")],
                       lk.get("cursorTheme", "pixel"), lambda v: cur("cursorTheme", v))
    sizes = [(16, "16 px · fine (1×)"), (24, "24 px · bold (2×)"), (48, "48 px · big (3×)"), (64, "64 px · huge (4×)")]
    if int(lk["cursorSize"]) not in dict(sizes):
        sizes.append((int(lk["cursorSize"]), f"{lk['cursorSize']} px"))
    size = ui.Chooser("size", sizes, int(lk["cursorSize"]), lambda v: cur("cursorSize", v))
    rows = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, hexpand=True)
    rows.append(style)
    rows.append(size)
    preview = CursorPreview(ctx)
    preview.set_visible(lk.get("cursorTheme", "pixel") == "pixel")
    pg.append(ui.hbox(rows, preview, spacing=14))
    pg.append(ui.hint("drawn pixel by pixel in the accent colour; it follows every palette change. "
                      "Apps already open pick it up when they are restarted."))
    return pg


class CursorPreview(Gtk.DrawingArea):
    """The pixel cursors exactly as pixel-theme renders them, at 2× (the default size 24)."""

    KINDS = ["default", "pointer", "text", "wait", "move"]

    def __init__(self, ctx):
        super().__init__(content_width=300, content_height=64)
        self.ctx = ctx
        self.add_css_class("frame")
        self.set_draw_func(self._draw)
        ctx.on_palette(self.queue_draw)

    def _draw(self, area, cr, w, h):
        cr.set_source_rgba(*self.ctx.color("bg"))
        cr.paint()
        colors = theme.cursor_colors(self.ctx.palette)
        x0 = 8
        for kind in self.KINDS:
            iw, ih, _, _, px = theme.cursor_image(kind, 2, colors)
            data = bytearray(struct.pack(f"={iw * ih}I", *px))  # premultiplied ARGB32, like cairo's
            img = cairo.ImageSurface.create_for_data(data, cairo.FORMAT_ARGB32, iw, ih, iw * 4)
            cr.set_source_surface(img, x0, (h - ih) // 2)
            cr.paint()
            x0 += iw + 6

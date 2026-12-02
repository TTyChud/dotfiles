"""color: palette presets, a custom accent, the tones derived from it."""
from gi.repository import Gtk

from .. import ui
from ..core import theme

STRIP = ["bg", "panel", "surface", "surfaceHi", "border", "dim", "deep", "glow", "accent", "bright", "textDim", "text"]


def build(ctx):
    s = ctx.settings
    pg = ui.page()

    # ── presets ──
    pg.append(ui.section("palette — the whole rice is recolored at once", first=True))
    presets = ui.button_flow(homogeneous=True, min_children_per_line=7, max_children_per_line=7,
                             column_spacing=6, row_spacing=6)
    cards = {}
    for name, hexv in theme.PRESETS.items():
        card = Gtk.Button()
        card.add_css_class("card")
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        sw = ui.Swatch(ctx, hexv, 56, 22)
        sw.set_halign(Gtk.Align.CENTER)
        box.append(sw)
        box.append(ui.label(name, "card-label", xalign=0.5))
        card.set_child(box)
        card.connect("clicked", lambda _b, n=name: pick(n))
        cards[name] = card
        ui.flow_add(presets, card)
    pg.append(presets)

    # ── custom ──
    pg.append(ui.section("custom color"))
    field = ui.entry(theme.accent_hex(s["accent"]), "#rrggbb")
    field.set_max_length(7)
    field.set_size_request(180, -1)
    field.set_hexpand(False)
    preview = ui.Swatch(ctx, theme.accent_hex(s["accent"]), 28, 24)
    preview.set_valign(Gtk.Align.CENTER)
    now = ui.label("", "faint")

    def valid(text):
        try:
            return theme.accent_hex(text.strip().lower())
        except (ValueError, TypeError):
            return None

    apply_btn = ui.button("apply", lambda: pick(valid(field.get_text())), ui.I_CHECK, primary=True)

    def typed(_e):
        h = valid(field.get_text())
        apply_btn.set_sensitive(h is not None)
        if h:
            preview.set_color(h)

    field.connect("changed", typed)
    field.connect("activate", lambda _e: valid(field.get_text()) and pick(valid(field.get_text())))
    pg.append(ui.hbox(field, preview, apply_btn, now))

    # ── tones ──
    pg.append(ui.section("tones"))
    tint = ui.Meter(ctx, "background tint", [round(i * 0.2, 1) for i in range(11)], float(s["tint"]),
                    lambda v: f"{v:.1f}", lambda v: tone("tint", v))
    lift = ui.Meter(ctx, "panel brightness", [round(i * 0.1, 1) for i in range(11)], float(s["lift"]),
                    lambda v: f"{round(v * 100)}%", lambda v: tone("lift", v))
    pg.append(ui.grid2(tint, lift))

    strip = Gtk.Box(spacing=4)
    strip.add_css_class("frame")
    for key in STRIP:
        sw = ui.Swatch(ctx, key, 26, 34)
        sw.set_tooltip_text(key)
        strip.append(sw)
    strip_wrap = Gtk.Box()
    strip_wrap.add_css_class("strip")
    strip_wrap.append(strip)
    pg.append(strip_wrap)
    pg.append(ui.hint("everything above comes from one accent: the bar, launcher, notifications, terminal, "
                      "prompt, fastfetch, lock screen, niri borders and the wallpaper. "
                      "In a terminal: pixel-theme <preset|#hex>"))

    def sync():
        acc = s["accent"]
        for n, c in cards.items():
            (c.add_css_class if n == acc else c.remove_css_class)("selected")
        now.set_label("now: preset" if acc in theme.PRESETS else "now: custom")

    def pick(accent):
        if not accent:
            return
        s["accent"] = accent
        h = theme.accent_hex(accent)
        if field.get_text().lower() != h:
            field.set_text(h)
        preview.set_color(h)
        sync()
        ctx.preview_palette()
        ctx.apply()

    def tone(key, v):
        s[key] = v
        ctx.preview_palette()
        ctx.apply(delay_ms=500)

    sync()
    return pg

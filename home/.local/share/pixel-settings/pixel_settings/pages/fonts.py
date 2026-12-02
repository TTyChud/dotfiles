"""fonts: the shell font (bar, launcher, notifications, this window) and kitty's font."""
from gi.repository import Pango

from .. import ui
from ..core import theme, run_out

SHELL_LABELS = {"Tiny5": "Tiny5 (pixel)", "DotGothic16": "DotGothic16 (pixel)",
                "Terminess Nerd Font Mono": "Terminess (pixel mono)", "Noto Sans": "Noto Sans (smooth)"}
TERMINAL = ["Terminess Nerd Font Mono", "JetBrainsMono Nerd Font", "CaskaydiaCove Nerd Font Mono"]
SIZES = [9.0, 10.5, 12.0, 13.5, 15.0, 16.5, 18.0]
PREVIEW = "the quick pixel fox 0123 {}[]"


def _installed():
    have = set()
    for line in run_out(["fc-list", ":", "family"]).splitlines():
        have.update(f.strip() for f in line.split(","))
    return [f for f in TERMINAL if f in have]


def _cls(family):
    return "fprev-" + "".join(c for c in family.lower() if c.isalnum())


for _f in list(theme.SHELL_FONTS) + TERMINAL:
    ui.add_css(f'label.{_cls(_f)} {{ font-family: "{_f}"; }}')
ui.add_css(".fprev { padding: 8px 10px; color: @text; }")


def _preview(family, size_px=16):
    lbl = ui.label(PREVIEW, ellipsize=True)
    box = ui.hbox(lbl)
    box.add_css_class("frame")
    box.add_css_class("fprev")

    def show(fam, px):
        for c in list(lbl.get_css_classes()):
            if c.startswith("fprev-"):
                lbl.remove_css_class(c)
        lbl.add_css_class(_cls(fam))
        lbl.set_label(PREVIEW)
        al = Pango.AttrList()
        al.insert(Pango.attr_size_new_absolute(int(px * Pango.SCALE)))
        lbl.set_attributes(al)

    show(family, size_px)
    box.show_font = show
    return box


def build(ctx):
    f = ctx.settings["fonts"]
    pg = ui.page()

    # ── shell ──
    pg.append(ui.section("shell — bar, launcher, notifications, this window", first=True))
    shell_prev = _preview(f["shell"], theme.SHELL_FONTS.get(f["shell"], 16))

    def shell(v):
        f["shell"] = v
        shell_prev.show_font(v, theme.SHELL_FONTS.get(v, 16))
        ctx.preview_palette()
        ctx.apply("waybar", "rofi", "swaync", "swaylock", "dolphin")

    pg.append(ui.grid2(ui.Chooser("font", [(k, SHELL_LABELS.get(k, k)) for k in theme.SHELL_FONTS],
                                  f["shell"], shell), None))
    pg.append(shell_prev)

    # ── terminal ──
    pg.append(ui.section("terminal — kitty"))
    fams = _installed()
    if f["terminal"] not in fams:
        fams.insert(0, f["terminal"])
    term_prev = _preview(f["terminal"], float(f["terminalSize"]) * 4 / 3)

    def fam(v):
        f["terminal"] = v
        term_prev.show_font(v, float(f["terminalSize"]) * 4 / 3)
        ctx.apply("kitty")

    def size(v):
        f["terminalSize"] = v
        term_prev.show_font(f["terminal"], v * 4 / 3)
        ctx.apply("kitty", delay_ms=400)

    pg.append(ui.grid2(
        ui.Chooser("family", [(x, x) for x in fams], f["terminal"], fam),
        ui.Meter(ctx, "size", SIZES, float(f["terminalSize"]),
                 lambda v: f"{v:g} pt · {round(v * 4 / 3)} px", size)))
    pg.append(term_prev)
    pg.append(ui.hint("these sizes are whole pixels at 96 dpi, so Terminess stays crisp"))
    return pg

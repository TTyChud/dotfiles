"""wallpaper: pick the generated pixel wallpaper or any picture in ~/Pictures/Wallpapers."""
import hashlib
import os
import threading
from pathlib import Path

from gi.repository import Gdk, GdkPixbuf, GLib, Gtk

from .. import ui
from ..core import spawn

DIR = Path.home() / "Pictures/Wallpapers"
PIXEL = DIR / "pixel.png"
THUMBS = Path.home() / ".cache/pixel-settings/thumbs"
EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
TW, TH = 144, 81

ui.add_css("""
button.card.wall { padding: 3px; }
.wall-pic { background: @bg; }
""")


def _thumb(path):
    """Cached PNG thumbnail path for `path` (built if missing); None if unreadable."""
    try:
        st = path.stat()
    except OSError:
        return None
    key = hashlib.sha1(f"{path}:{st.st_mtime_ns}:{st.st_size}".encode()).hexdigest()
    out = THUMBS / f"{key}.png"
    if out.exists():
        return out
    try:
        pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(path), TW * 2, TH * 2, True)
        THUMBS.mkdir(parents=True, exist_ok=True)
        tmp = out.with_suffix(".tmp")
        pb.savev(str(tmp), "png", [], [])
        os.replace(tmp, out)
        return out
    except GLib.Error:
        return None


def _images():
    items = [("pixel", PIXEL, "pixel (generated)")]
    try:
        files = sorted(p for p in DIR.iterdir() if p.suffix.lower() in EXTS and p.name != PIXEL.name)
    except OSError:
        files = []
    return items + [(str(p), p, p.stem) for p in files]


def build(ctx):
    s = ctx.settings
    pg = ui.page()

    pg.append(ui.section("wallpaper", first=True))
    grid = ui.button_flow(homogeneous=True, min_children_per_line=3, max_children_per_line=4,
                          column_spacing=6, row_spacing=6)
    pg.append(grid)
    cards = {}

    def current():
        w = s["wallpaper"]
        return "pixel" if w == "pixel" else str(Path(os.path.expanduser(w)))

    def sync():
        cur = current()
        for k, c in cards.items():
            (c.add_css_class if k == cur else c.remove_css_class)("selected")

    def pick(key):
        s["wallpaper"] = key
        sync()
        ctx.apply("wallpaper")

    def load():
        cards.clear()
        while (child := grid.get_first_child()) is not None:
            grid.remove(child)
        items = _images()
        pics = {}
        for key, path, name in items:
            card = Gtk.Button()
            card.add_css_class("card")
            card.add_css_class("wall")
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            pic = Gtk.Picture(content_fit=Gtk.ContentFit.COVER, can_shrink=True)
            pic.add_css_class("wall-pic")
            pic.set_size_request(132, 74)
            box.append(pic)
            box.append(ui.label(name, "card-label", xalign=0.5, ellipsize=True))
            card.set_child(box)
            card.set_tooltip_text(str(path))
            card.connect("clicked", lambda _b, k=key: pick(k))
            cards[key] = card
            pics[key] = pic
            ui.flow_add(grid, card)
        sync()

        def work():
            for key, path, _n in items:
                t = _thumb(path)
                if t:
                    GLib.idle_add(show, pics[key], t)

        threading.Thread(target=work, daemon=True).start()

    def show(pic, t):
        try:
            pic.set_paintable(Gdk.Texture.new_from_filename(str(t)))
        except GLib.Error:
            pass
        return False

    load()

    fit = ui.Chooser("fit", [("crop", "crop — fill the screen"), ("fit", "fit — keep it whole"),
                             ("no", "no — real size")], s["wallpaperFit"],
                     lambda v: (s.__setitem__("wallpaperFit", v), ctx.apply("wallpaper")))
    crisp = ui.Toggle("crisp pixels", s["wallpaperCrisp"],
                      lambda v: (s.__setitem__("wallpaperCrisp", v), ctx.apply("wallpaper")),
                      sub="nearest-neighbour scaling")
    pg.append(ui.grid2(fit, crisp))
    pg.append(ui.hbox(ui.button("open folder", lambda: spawn("xdg-open", str(DIR))),
                      ui.button("refresh", load, ui.I_RELOAD)))
    pg.append(ui.hint("the generated one follows the palette; the lock screen uses the same picture"))
    return pg

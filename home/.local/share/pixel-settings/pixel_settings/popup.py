"""Bar popups: a transparent full-screen overlay (layer shell) holding one pixel card.

The card opens under the pointer (just below the bar), and the overlay closes it on a click
outside, on Escape, or when the same popup is toggled again from the bar. A popup's content is
the module `pixel_settings/popups/<kind>.py` exposing:

    TITLE = "sound"                    header title
    ICON = 0xF057E                     Nerd Font codepoint for the header
    WIDTH = 360                        card width in px
    def build(ctx, popup) -> Gtk.Widget
        popup.set_subtitle(text)       faint text after the title (e.g. the current output)
        popup.close()                  close the card (after an action that leaves it)
        popup.every(ms, fn)            call fn() every ms while the popup is open (fn -> keep?)
"""
import importlib

import gi

gi.require_version("Gtk4LayerShell", "1.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402
from gi.repository import Gtk4LayerShell as Layer  # noqa: E402

from . import ui  # noqa: E402

KINDS = ["sound", "clock", "system", "network", "battery", "power"]
BAR_H = 25   # waybar height + its 1 px edge
GAP = 4      # between the bar and the card
EDGE = 8     # minimum distance from the screen edge

ui.add_css("""
window.pixel-popup { background: transparent; }
.popup-card {
  background: @panel;
  border: 1px solid @border;
  padding: 10px 12px 12px 12px;
}
.popup-head { padding-bottom: 6px; border-bottom: 1px solid @border; margin-bottom: 4px; }
.popup-head .icon { color: @accent; }
.popup-head .subtitle { color: @textFaint; }
""")


class Popup(Gtk.ApplicationWindow):
    def __init__(self, app, kind, ctx):
        super().__init__(application=app, decorated=False)
        self.kind = kind
        self.ctx = ctx
        ctx.window = self
        self._timers = []
        self._placed = False
        self.add_css_class("pixel-popup")

        Layer.init_for_window(self)
        Layer.set_namespace(self, "pixel-popup")
        Layer.set_layer(self, Layer.Layer.OVERLAY)
        for edge in (Layer.Edge.TOP, Layer.Edge.BOTTOM, Layer.Edge.LEFT, Layer.Edge.RIGHT):
            Layer.set_anchor(self, edge, True)
        Layer.set_exclusive_zone(self, -1)  # over the bar too: clicking the bar item again closes it
        Layer.set_keyboard_mode(self, Layer.KeyboardMode.EXCLUSIVE)  # keys work at once, no click first

        mod = importlib.import_module(f"pixel_settings.popups.{kind}")
        app.apply_style(ctx)
        ctx.on_palette(lambda: app.apply_style(ctx))

        top = ctx.settings["bar"]["position"] == "top"
        self.card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6,
                            halign=Gtk.Align.START, valign=Gtk.Align.START if top else Gtk.Align.END)
        self.card.add_css_class("popup-card")
        self.card.set_size_request(getattr(mod, "WIDTH", 340), -1)
        if top:
            self.card.set_margin_top(BAR_H + GAP)
        else:
            self.card.set_margin_bottom(BAR_H + GAP)
        self.card.set_opacity(0)  # shown once it is placed under the pointer

        head = Gtk.Box(spacing=8)
        head.add_css_class("popup-head")
        head.append(ui.icon(getattr(mod, "ICON", ui.I_COG)))
        head.append(ui.label(getattr(mod, "TITLE", kind)))
        self._subtitle = ui.label("", "subtitle", ellipsize=True)
        self._subtitle.set_hexpand(True)
        head.append(self._subtitle)
        self.card.append(head)
        self.card.append(mod.build(ctx, self))

        root = Gtk.Box()
        root.append(self.card)
        self.set_child(root)

        click = Gtk.GestureClick(button=0)
        click.connect("pressed", self._pressed)
        root.add_controller(click)
        motion = Gtk.EventControllerMotion()
        motion.connect("enter", lambda _c, x, y: self._place(x))
        root.add_controller(motion)
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self._key)
        self.add_controller(keys)
        self.connect("close-request", self._stop_timers)
        # if the pointer is not over this output, fall back to the right edge
        GLib.timeout_add(150, lambda: self._place(None) or False)

    # ── page API ──
    def set_subtitle(self, text):
        self._subtitle.set_label(text)

    def every(self, ms, fn):
        """Call fn() every `ms` while the popup is open; fn returning False stops it."""
        box = {}

        def tick():
            if fn() is False:
                self._timers.remove(box["id"])
                return False
            return True

        box["id"] = GLib.timeout_add(ms, tick)
        self._timers.append(box["id"])

    # ── placement and closing ──
    def _place(self, x):
        if self._placed:
            return
        w = self.get_width() or 1920
        cw = max(self.card.get_width(), self.card.get_size_request()[0])
        if x is None:
            left = w - cw - EDGE
        else:
            left = int(x - cw / 2)
        left = max(EDGE, min(w - cw - EDGE, left))
        self.card.set_margin_start(left)
        self.card.set_opacity(1)
        self._placed = True

    def _pressed(self, gesture, n, x, y):
        ok, bounds = self.card.compute_bounds(self.get_child())
        inside = ok and bounds.contains_point(_point(x, y))
        if not inside:
            gesture.set_state(Gtk.EventSequenceState.CLAIMED)
            self.close()

    def _key(self, ctrl, keyval, code, state):
        if keyval == Gdk.KEY_Escape and not getattr(self, "capturing_keys", False):
            self.close()
            return True
        return False

    def _stop_timers(self, *_):
        for t in self._timers:
            GLib.source_remove(t)
        self._timers.clear()
        return False

    # ── screenshot for checks: --popup KIND --shot FILE ──
    def shoot(self, path, app):
        def go():
            self._place(None)
            paintable = Gtk.WidgetPaintable.new(self.card)
            w, h = self.card.get_width(), self.card.get_height()
            snap = Gtk.Snapshot()
            paintable.snapshot(snap, w, h)
            tex = self.get_native().get_renderer().render_texture(snap.to_node(), None)
            tex.save_to_png(path)
            print(path)
            app.quit()
            return False

        GLib.timeout_add(700, go)


def _point(x, y):
    gi.require_version("Graphene", "1.0")
    from gi.repository import Graphene

    p = Graphene.Point()
    p.init(x, y)
    return p

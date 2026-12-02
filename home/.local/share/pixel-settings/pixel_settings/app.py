"""The settings window: pixel titlebar, sidebar of pages, one page at a time."""
import argparse
import importlib
import sys

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Gsk", "4.0")
from gi.repository import Gdk, Gio, GLib, Gsk, Gtk  # noqa: E402

from . import ui  # noqa: E402
from .core import Ctx, theme  # noqa: E402

APP_ID = "io.pixel.settings"

# (module in pixel_settings/pages, sidebar label, Nerd Font codepoint)
PAGES = [
    ("color", "color", 0xF03D8),
    ("wallpaper", "wallpaper", 0xF02E9),
    ("look", "look", 0xF0208),
    ("fonts", "fonts", 0xF0276),
    ("bar", "bar", 0xF035C),
    ("widgets", "widgets", 0xF056E),
    ("keys", "keys", 0xF030C),
    ("screens", "screens", 0xF0379),
    ("system", "system", 0xF0493),
    ("about", "about", 0xF02FD),
]


def rss_mb():
    try:
        with open("/proc/self/status") as f:
            for line in f:
                if line.startswith("VmRSS:"):
                    return int(line.split()[1]) // 1024
    except OSError:
        pass
    return 0


class Window(Gtk.ApplicationWindow):
    def __init__(self, app, ctx, page):
        super().__init__(application=app, title="settings", decorated=False)
        self.ctx = ctx
        ctx.window = self
        self.add_css_class("pixel")
        self.set_default_size(820, 580)
        self.restyle()
        ctx.on_palette(self.restyle)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        root.append(self._titlebar())
        body = Gtk.Box(vexpand=True)
        body.append(self._sidebar())
        self.stack = Gtk.Stack(hexpand=True, vexpand=True, transition_type=Gtk.StackTransitionType.NONE)
        self.stack.add_css_class("content")
        body.append(self.stack)
        root.append(body)
        self.set_child(root)

        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self._key)
        self.add_controller(keys)
        # window shortcuts run in the capture phase so a focused control cannot swallow them
        shortcuts = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        shortcuts.connect("key-pressed", self._shortcut)
        self.add_controller(shortcuts)
        self.show_page(page if page in self._rows else PAGES[0][0])
        self._btns[self.stack.get_visible_child_name()].grab_focus()
        GLib.timeout_add_seconds(2, self._tick)

    # ── look ──
    def restyle(self):
        self.get_application().apply_style(self.ctx)

    # ── frame ──
    def _titlebar(self):
        bar = Gtk.Box(spacing=8)
        bar.add_css_class("titlebar")
        bar.append(ui.icon(ui.I_COG, "accent"))
        bar.append(ui.label("settings"))
        bar.append(ui.label("pixel-shell", "subtitle"))
        self._busy = ui.label("", "busy")
        self._busy.set_hexpand(True)
        self._busy.set_xalign(1.0)
        bar.append(self._busy)
        close = Gtk.Button()
        close.add_css_class("nav")
        close.set_child(ui.icon(ui.I_CLOSE))
        close.connect("clicked", lambda _b: self.close())
        bar.append(close)
        self.ctx.on_busy(lambda b: self._busy.set_label("applying…" if b else ""))
        handle = Gtk.WindowHandle()
        handle.set_child(bar)
        return handle

    def _sidebar(self):
        side = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        side.add_css_class("sidebar")
        side.set_size_request(160, -1)
        side.set_hexpand(False)
        self._rows = {}
        self._btns = {}
        for mod, title, cp in PAGES:
            if importlib.util.find_spec(f"pixel_settings.pages.{mod}") is None:
                continue
            row = Gtk.Box()
            row.add_css_class("navrow")
            bar = Gtk.Box()
            bar.add_css_class("navbar")
            row.append(bar)
            btn = Gtk.Button(hexpand=True)
            btn.add_css_class("nav")
            inner = Gtk.Box(spacing=6, halign=Gtk.Align.CENTER)
            inner.append(ui.icon(cp))
            inner.append(ui.label(title))
            btn.set_child(inner)
            btn.connect("clicked", lambda _b, m=mod: self.show_page(m))
            row.append(btn)
            side.append(row)
            self._rows[mod] = row
            self._btns[mod] = btn
        spacer = Gtk.Box(vexpand=True)
        side.append(spacer)
        self._mem = ui.label("", "footer")
        side.append(self._mem)
        self._tick()
        return side

    def show_page(self, mod):
        if self.stack.get_child_by_name(mod) is None:
            n_css = len(ui._EXTRA_CSS)
            module = importlib.import_module(f"pixel_settings.pages.{mod}")
            if len(ui._EXTRA_CSS) != n_css:
                self.restyle()
            content = module.build(self.ctx)
            sc = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
            sc.set_child(content)
            self.stack.add_named(sc, mod)
        self.stack.set_visible_child_name(mod)
        for m, row in self._rows.items():
            (row.add_css_class if m == mod else row.remove_css_class)("selected")
            # only the current page's entry is a tab stop: Tab goes on into the page, ↑/↓ switch pages
            self._btns[m].set_focusable(m == mod)

    def _go(self, mod):
        self.show_page(mod)
        self._btns[mod].grab_focus()

    def _step(self, d):
        mods = list(self._rows)
        self._go(mods[(mods.index(self.stack.get_visible_child_name()) + d) % len(mods)])

    def _tick(self):
        self._mem.set_label(f"{rss_mb()} MB of memory")
        return True

    def _key(self, ctrl, keyval, code, state):
        if keyval == Gdk.KEY_Escape and not getattr(self, "capturing_keys", False):
            self.close()
            return True
        return False

    def _shortcut(self, ctrl, keyval, code, state):
        if getattr(self, "capturing_keys", False):  # the keys page is recording a shortcut
            return False
        mods = state & (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.SHIFT_MASK
                        | Gdk.ModifierType.ALT_MASK | Gdk.ModifierType.SUPER_MASK)
        ctl, shift, alt = Gdk.ModifierType.CONTROL_MASK, Gdk.ModifierType.SHIFT_MASK, Gdk.ModifierType.ALT_MASK
        key = Gdk.keyval_to_lower(keyval)
        if mods == ctl and key in (Gdk.KEY_w, Gdk.KEY_q):
            self.close()
        elif mods in (ctl, ctl | shift) and key in (Gdk.KEY_Tab, Gdk.KEY_ISO_Left_Tab):
            self._step(-1 if mods & shift else 1)
        elif mods == ctl and key in (Gdk.KEY_Page_Down, Gdk.KEY_Page_Up):
            self._step(1 if key == Gdk.KEY_Page_Down else -1)
        elif mods == alt and Gdk.KEY_0 <= key <= Gdk.KEY_9:
            pages = list(self._rows)
            i = (key - Gdk.KEY_1) % 10  # 1 … 9, then 0 for the tenth
            if i < len(pages):
                self._go(pages[i])
        elif not mods and key in (Gdk.KEY_Up, Gdk.KEY_Down) and self.get_focus() in self._btns.values():
            self._step(-1 if key == Gdk.KEY_Up else 1)
        else:
            return False
        return True

    # ── screenshot for checks: --shot FILE ──
    def shoot(self, path, app):
        def go():
            paintable = Gtk.WidgetPaintable.new(self)
            w, h = self.get_width(), self.get_height()
            snap = Gtk.Snapshot()
            paintable.snapshot(snap, w, h)
            node = snap.to_node()
            renderer = self.get_native().get_renderer()
            tex = renderer.render_texture(node, None)
            tex.save_to_png(path)
            print(path)
            app.quit()
            return False

        GLib.timeout_add(700, go)


class App(Gtk.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
        self.win = None
        self.popup = None
        self.css = None
        self._held = False

    def do_startup(self):
        Gtk.Application.do_startup(self)
        self.css = Gtk.CssProvider()
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), self.css,
                                                  Gtk.STYLE_PROVIDER_PRIORITY_USER)
        # `gdbus call ... org.gtk.Actions.Activate popup "[<'sound'>]" {}` (pixel-popup) lands here
        act = Gio.SimpleAction.new("popup", GLib.VariantType.new("s"))
        act.connect("activate", lambda _a, v: self.toggle_popup(v.get_string()))
        self.add_action(act)

    def apply_style(self, ctx):
        """One stylesheet for the settings window and every popup."""
        font = ctx.settings["fonts"]["shell"]
        size = theme.SHELL_FONTS.get(font, 16)
        pixel = font != "Noto Sans"
        st = Gtk.Settings.get_default()
        # pixel fonts: whole pixels, no smoothing; a regular sans gets its smoothing back
        st.set_property("gtk-font-rendering", Gtk.FontRendering.MANUAL)
        st.set_property("gtk-xft-antialias", 0 if pixel else 1)
        st.set_property("gtk-xft-hinting", 0 if pixel else 1)
        st.set_property("gtk-hint-font-metrics", True)
        self.css.load_from_string(ui.stylesheet(ctx.palette, font, size))

    def stay_resident(self):
        """Keep running without windows so the next popup opens instantly."""
        if not self._held:
            self.hold()
            self._held = True

    def toggle_popup(self, kind, shot=None):
        from .popup import Popup, KINDS

        if kind not in KINDS:
            print(f"pixel-settings: unknown popup {kind!r} (popups: {' '.join(KINDS)})")
            return
        if not shot:
            self.stay_resident()
        same = self.popup is not None and self.popup.kind == kind
        if self.popup is not None:
            self.popup.close()
        if same and not shot:
            return
        self.popup = Popup(self, kind, Ctx())
        self.popup.connect("close-request", self._popup_closed)
        self.popup.present()
        if shot:
            self.popup.shoot(shot, self)

    def _popup_closed(self, w):
        if self.popup is w:
            self.popup = None
        return False

    def do_command_line(self, cmdline):
        p = argparse.ArgumentParser(prog="pixel-settings")
        p.add_argument("--page", default=None, help="open this page: " + " ".join(m for m, _, _ in PAGES))
        p.add_argument("--popup", default=None, help="toggle a bar popup (sound, clock, system, network, battery, power)")
        p.add_argument("--daemon", action="store_true", help="stay resident without a window (fast popups)")
        p.add_argument("--shot", default=None, help="save a PNG of the window/popup and quit (for checks)")
        try:
            args = p.parse_args(cmdline.get_arguments()[1:])
        except SystemExit:
            return 1
        if args.daemon:
            self.stay_resident()
            from .popups import system  # graphs in the system popup start with history

            system.start_recording()
            return 0
        if args.popup:
            self.toggle_popup(args.popup, args.shot)
            return 0
        if self.win is None:
            self.win = Window(self, Ctx(), args.page)  # fresh from disk: the CLI may have changed settings
            self.win.connect("close-request", self._closed)
        elif args.page:
            self.win.show_page(args.page)
        self.win.present()
        if args.shot:
            self.win.shoot(args.shot, self)
        return 0

    def _closed(self, _w):
        self.win = None
        return False


def main():
    app = App()
    if "--shot" in sys.argv:
        # a screenshot run never joins (or blocks) an instance that is already running
        app.set_flags(Gio.ApplicationFlags.HANDLES_COMMAND_LINE | Gio.ApplicationFlags.NON_UNIQUE)
    return app.run(sys.argv)

"""power: lock, suspend, log out, reboot, power off (the last two ask twice)."""
from gi.repository import GLib, Gtk

from .. import ui
from ..core import spawn, which

TITLE = "power"
ICON = 0xF0425
WIDTH = 300

ACTIONS = [
    # (label, icon, argv, confirm)
    ("lock", 0xF033E, ["swaylock", "-f"], False),
    ("suspend", 0xF04B2, ["systemctl", "suspend"], False),
    ("log out", 0xF0343, ["niri", "msg", "action", "quit"], False),
    ("reboot", 0xF0709, ["systemctl", "reboot"], True),
    ("power off", 0xF0425, ["systemctl", "poweroff"], True),
]


def build(ctx, popup):
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
    popup.set_subtitle("session")
    for text, cp, argv, confirm in ACTIONS:
        btn = ui.button(text, None, cp)
        btn.set_hexpand(True)
        if not which(argv[0]):
            btn.set_sensitive(False)
            btn.set_tooltip_text(f"{argv[0]} is not installed")
        btn.connect("clicked", _clicked, popup, text, argv, confirm)
        box.append(btn)
    box.append(ui.hint("reboot and power off want a second click"))
    return box


def _clicked(btn, popup, text, argv, confirm):
    if confirm and not getattr(btn, "_armed", False):
        btn._armed = True
        lbl = _label(btn)
        lbl.set_label("sure?")
        btn.add_css_class("primary")

        def disarm():
            btn._armed = False
            lbl.set_label(text)
            btn.remove_css_class("primary")
            return False

        GLib.timeout_add_seconds(3, disarm)
        return
    popup.close()
    spawn(*argv)


def _label(btn):
    child = btn.get_child().get_last_child()
    return child

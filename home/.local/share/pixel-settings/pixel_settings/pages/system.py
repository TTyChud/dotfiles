"""system: idle (swayidle), notifications (swaync), quick launchers, the session."""
import shutil
import threading
from pathlib import Path

from gi.repository import GLib, Gtk

from .. import ui
from ..core import run_out, spawn, which

IDLE_STEPS = [0, 1, 2, 5, 10, 12, 15, 20, 30, 45, 60]
SETTINGS_FILE = Path.home() / ".config/pixel/settings.json"

I_LOCK = 0xF033E
I_MIXER = 0xF057E
I_PROCS = 0xF0423
I_EDIT = 0xF03EB
I_LOGOUT = 0xF0343
I_SLEEP = 0xF04B2
I_REBOOT = 0xF0709
I_POWER = 0xF0425

ui.add_css("""
.page .hint.warn { color: @warn; }
.quick button.btn { padding: 3px 6px; }
""")


def minutes(v):
    return "never" if not v else f"{v} min"


def in_thread(work, done):
    """work() in a thread, then done(result) on the GTK main loop."""
    threading.Thread(target=lambda: GLib.idle_add(done, work()), daemon=True).start()


def dnd_state(out):
    out = out.strip().lower()
    return out == "true" if out in ("true", "false") else None


def row(*widgets):
    """Equal-width buttons filling the content width."""
    box = Gtk.Box(spacing=8, homogeneous=True)
    box.add_css_class("quick")
    for w in widgets:
        w.set_hexpand(True)
        box.append(w)
    return box


def confirm_button(text, icon_cp, argv):
    """First click arms the button ("sure?") for 3 s; a second click runs argv."""
    b = ui.button(text, None, icon_cp)
    lbl = b.get_child().get_last_child()
    state = {"timer": 0}

    def disarm():
        state["timer"] = 0
        lbl.set_label(text)
        b.remove_css_class("danger")
        return False

    def clicked(_b):
        if state["timer"]:
            GLib.source_remove(state["timer"])
            disarm()
            spawn(*argv)
            return
        lbl.set_label("sure?")
        b.add_css_class("danger")
        state["timer"] = GLib.timeout_add_seconds(3, disarm)

    b.connect("clicked", clicked)
    return b


def build(ctx):
    s = ctx.settings
    sy = s["system"]
    pg = ui.page()

    # ── idle ──
    pg.append(ui.section("idle", first=True))
    lock_m = ui.Meter(ctx, "lock after", IDLE_STEPS, int(sy["lockAfter"]), minutes,
                      lambda v: idle("lockAfter", v))
    off_m = ui.Meter(ctx, "screen off after", IDLE_STEPS, int(sy["screenOffAfter"]), minutes,
                     lambda v: idle("screenOffAfter", v))
    pg.append(lock_m)
    pg.append(off_m)
    no_idle = ui.hint("swayidle is not installed — sudo pacman -S swayidle")
    no_idle.add_css_class("warn")
    no_idle.set_visible(not which("swayidle"))
    pg.append(no_idle)
    no_lock = ui.hint("swaylock is not installed — sudo pacman -S swaylock")
    no_lock.add_css_class("warn")
    pg.append(no_lock)

    def sync_lock_hint():
        no_lock.set_visible(int(sy["lockAfter"]) > 0 and not which("swaylock"))

    def idle(key, v):
        sy[key] = v
        sync_lock_hint()
        ctx.apply("idle", delay_ms=400)

    sync_lock_hint()

    # ── notifications ──
    pg.append(ui.section("notifications"))
    dnd = ui.Toggle("do not disturb", False, lambda on: set_dnd(on),
                    sub="notifications wait in the history (click ntf in the bar)")
    dnd.set_sensitive(False)  # until swaync answers
    pg.append(dnd)

    def got_dnd(out):
        st = dnd_state(out)
        dnd.set_sensitive(st is not None)
        if st is not None:
            dnd.set_active(st)
        return False

    def set_dnd(on):
        in_thread(lambda: run_out(["swaync-client", "-sw", "-dn" if on else "-df"], timeout=2), got_dnd)

    def read_dnd(*_a):
        in_thread(lambda: run_out(["swaync-client", "-sw", "-D"], timeout=2), got_dnd)

    pg.connect("map", read_dnd)  # DND can change from the bar while the window is open

    tmo = ui.Meter(ctx, "notification timeout", list(range(1, 16)), int(sy["notifTimeout"]),
                   lambda v: f"{v} s", lambda v: notif_timeout(v))

    def notif_timeout(v):
        sy["notifTimeout"] = v
        ctx.apply("swaync", delay_ms=400)

    pg.append(tmo)
    pg.append(ui.hbox(ui.button("clear history", lambda: spawn("swaync-client", "-sw", "-C"), ui.I_CLOSE)))

    # ── quick ──
    pg.append(ui.section("quick"))
    lock_b = ui.button("lock", lambda: spawn("swaylock", "-f"), I_LOCK)
    lock_b.set_sensitive(which("swaylock"))
    if not which("swaylock"):
        lock_b.set_tooltip_text("swaylock is not installed")
    mixer_b = ui.button("mixer", lambda: spawn("pavucontrol"), I_MIXER)
    mixer_b.set_sensitive(which("pavucontrol"))
    top = next((t for t in ("btop", "htop", "top") if shutil.which(t)), None)
    procs_b = ui.button("processes", lambda: spawn("kitty", "-e", top), I_PROCS)
    procs_b.set_sensitive(top is not None and which("kitty"))
    pg.append(row(lock_b, mixer_b, procs_b, ui.button("reload", lambda: ctx.apply(), ui.I_RELOAD)))

    edit_b = ui.button("settings file", lambda: spawn("kitty", "-e", "sh", "-c", 'exec "${EDITOR:-nvim}" "$1"',
                                                      "sh", str(SETTINGS_FILE)), I_EDIT)
    edit_b.set_sensitive(which("kitty"))
    edit_b.set_size_request(282, -1)
    pg.append(ui.hbox(edit_b, ui.label("or: pixel-theme --help", "faint")))

    # ── session ──
    pg.append(ui.section("session"))
    pg.append(row(
        ui.button("log out", lambda: spawn("niri", "msg", "action", "quit"), I_LOGOUT),
        ui.button("suspend", lambda: spawn("systemctl", "suspend"), I_SLEEP),
        confirm_button("reboot", I_REBOOT, ["systemctl", "reboot"]),
        confirm_button("power off", I_POWER, ["systemctl", "poweroff"]),
    ))
    pg.append(ui.hint("log out asks niri first; reboot and power off want a second click"))
    return pg
